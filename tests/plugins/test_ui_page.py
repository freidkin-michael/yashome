"""The page waits of tests/ui_page.py in headless Chrome, on tiny pages of a local server: a request and a short timer are
waited for, a condition that never comes is named, and the document before a reload is never taken for the new one."""
import asyncio
import http.server
import json
import pathlib
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
import ui_page  # noqa: E402
import ui_sweep  # noqa: E402

PAGE = b"""<!doctype html><title>t</title><body><div id="bd"></div><iframe id="in" src="/inner"></iframe>
<script>document.getElementById('bd').onclick = () => {}; addEventListener('resize', () => setTimeout(() => window.packed = 1, 500));</script>"""
INNER = b"<!doctype html><title>i</title><body>inner"


class Handler(http.server.BaseHTTPRequestHandler):
    def _answer(self, body=b"ok", status=200):
        self.send_response(status)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/slow"):
            time.sleep(float(self.path.split("=")[1]))
        self._answer(INNER if self.path == "/inner" else PAGE if self.path.startswith("/page") else b"ok")

    def do_PUT(self):
        time.sleep(0.3)
        self._answer(status=403 if self.path == "/refused" else 200)

    def log_message(self, *a):
        pass


async def _checks(ws_url, url):
    import websockets
    out = {}
    async with websockets.connect(ws_url, max_size=None) as ws:
        n = 0

        async def call(method, **params):
            nonlocal n
            n += 1
            await ws.send(json.dumps({"id": n, "method": method, "params": params}))
            while True:
                m = json.loads(await asyncio.wait_for(ws.recv(), 30))
                if m.get("id") == n:
                    return m.get("result", {})

        async def ev(expr):
            r = await call("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
            return (r.get("result") or {}).get("value")

        async def timed(expr):
            """[what the expression answered, ms it took]"""
            return await ev("(async () => { const t = performance.now(); const v = await (%s); return [v, performance.now() - t]; })()" % expr)

        await ui_page.install(call)
        await call("Emulation.setDeviceMetricsOverride", width=800, height=600, deviceScaleFactor=1, mobile=False)
        await ui_page.goto(call, url, "DASH", quiet_max=1)
        out["slow"] = await timed("(fetch('/slow?s=0.4').then(r => r.text()).then(() => window.got = 1), __ui.settled({max: 10000}).then(v => [v, window.got]))")
        out["idle"] = await timed("__ui.settled({quiet: 200})")
        await call("Emulation.setDeviceMetricsOverride", width=600, height=600, deviceScaleFactor=1, mobile=False)
        await ui_page.settled(call, quiet=100)
        out["packed"] = await ev("window.packed")
        out["short"] = await timed("(setTimeout(() => window.late = 1, 500), __ui.settled({quiet: 100}).then(v => [v, window.late]))")
        out["cleared"] = await timed("(clearTimeout(setTimeout(() => 1, 600)), __ui.settled({quiet: 100, max: 2000}))")
        out["long"] = await timed("(window.long = setTimeout(() => 1, 5000), __ui.settled({quiet: 100, max: 2000}))")
        await ev("(clearTimeout(window.long), 1)")
        await ev("(window.old = fetch('/slow?s=1.5'), 1)")
        out["older"] = await timed("__ui.settled({max: 500})")
        out["since"] = await timed("__ui.settled({since: __ui.mark(), max: 500})")
        out["newer"] = await timed("(() => { const m = __ui.mark(); fetch('/slow?s=1.0'); return __ui.settled({since: m, max: 400}); })()")
        await ev("old.then(() => 1)")
        out["sent0"] = await ui_page.sent(call)
        m = await ui_page.mark(call)
        out["done"] = await ev("(async () => { await fetch('/x'); const p = fetch('/thing', {method: 'PUT'}); const early = __ui.done('PUT', '/thing', %d); "
                               "await (await p).text(); await __ui.settled(); return [early, __ui.done('PUT', '/thing', %d), __ui.sent()]; })()" % (m, m))
        m = await ui_page.mark(call)
        out["refused"] = await ev("(async () => { await (await fetch('/refused', {method: 'PUT'})).text(); await __ui.settled(); "
                                  "return __ui.done('PUT', '/refused', %d); })()" % m)
        try:
            await ui_page.wait(call, "window.never", "the thing that never comes", timeout=0.3)
        except AssertionError as e:
            out["hard"] = str(e)
        out["soft"] = await ui_page.wait(call, "window.never", "a soft thing", timeout=0.2, soft=True)
        out["soft_until"] = await ev("__ui.until(() => window.never, 'x', {ms: 200, soft: true})")
        out["until"] = await ev("__ui.until(() => window.never, 'the row', {ms: 200}).catch(e => e.message)")
        await ev("(fetch('/slow?s=1.5'), 1)")
        out["synced"] = await timed("__ui.synced({max: 300})")
        await ev("(window.marker = 1, document.getElementById('in').contentWindow.marker = 1, 1)")

        async def late_reload(method, **params):
            """A reload that is acknowledged while the old document still answers, for longer than the waits after it."""
            if method != "Page.reload":
                return await call(method, **params)
            await ev("(setTimeout(() => location.reload(), 1500), 1)")
            return {}

        await ui_page.goto(late_reload, url, "DASH", quiet_max=0.2, reload=True)
        out["fresh"] = await ev("[window.marker || 0, document.getElementById('in').contentWindow.marker || 0, "
                                "typeof document.getElementById('in').contentWindow.__ui]")
    return out


@pytest.fixture(scope="module")
def got():
    if not ui_sweep.CHROME:
        pytest.skip("no Chrome here")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="yashome-uipage-"))
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    dbg = s.getsockname()[1]
    s.close()
    chrome = subprocess.Popen([ui_sweep.CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", f"--remote-debugging-port={dbg}",
                               f"--user-data-dir={tmp / 'chrome'}", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        ui_sweep._wait(f"http://127.0.0.1:{dbg}/json/version")
        page = next(t for t in json.loads(ui_sweep._wait(f"http://127.0.0.1:{dbg}/json/list")) if t.get("type") == "page")
        yield asyncio.run(_checks(page["webSocketDebuggerUrl"], f"http://127.0.0.1:{server.server_port}/page?token=secret-key"))
    finally:
        chrome.terminate()
        chrome.wait(10)
        server.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)


def test_a_request_is_waited_for_and_the_wait_ends_at_once_after_it(got):
    (ok, seen), ms = got["slow"]
    assert ok is True and seen == 1 and 400 <= ms < 5000, got["slow"]


def test_a_quiet_page_still_waits_the_quiet_time_and_a_resize_timer(got):
    assert got["idle"][0] is True and got["idle"][1] >= 200, got["idle"]
    assert got["packed"] == 1


def test_a_short_timer_is_waited_for_but_not_a_cleared_or_a_long_one(got):
    (ok, late), ms = got["short"]
    assert ok is True and late == 1 and ms >= 500, got["short"]
    assert got["cleared"][0] is True, got["cleared"]        # False at `max` when either kind is counted
    assert got["long"][0] is True, got["long"]


def test_since_leaves_out_older_work_only(got):
    assert got["older"][0] is False and got["older"][1] >= 500, got["older"]
    assert got["since"][0] is True, got["since"]
    assert got["newer"][0] is False, got["newer"]


def test_sent_counts_changes_and_done_counts_answers(got):
    assert got["sent0"] == 0 and got["done"] == [0, 1, 1], got
    assert got["refused"] == 0, got["refused"]              # an error answer is not done


def test_what_never_came_is_named_without_the_key(got):
    assert got["hard"].startswith("never came: the thing that never comes (/page |") and "secret-key" not in got["hard"], got["hard"]
    assert got["soft"] is False and got["soft_until"] is False
    assert got["until"] == "never came: the row at /page"
    assert got["synced"][0] is False and 300 <= got["synced"][1] < 1400, got["synced"]


def test_the_document_before_a_reload_is_not_taken_for_the_new_one(got):
    assert got["fresh"] == [0, 0, "object"], got["fresh"]
