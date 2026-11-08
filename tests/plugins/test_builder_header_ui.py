"""The panel builder's header (the sweep's house, a real page): a long status ("Saved", an error) never wraps the header
to another line or moves its buttons, at a desktop and a phone width; the status stays one line, cut with an ellipsis,
its full text in the tooltip."""
import asyncio
import json
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
LONG = "Error: " + "the layout could not be saved because the server refused it " * 3

MEASURE = """(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  for(let i = 0; i < 50 && !(typeof layout !== 'undefined' && document.querySelector('#panelSel option')); i++) await sleep(100);
  const box = id => { const b = document.getElementById(id).getBoundingClientRect(); return [Math.round(b.x), Math.round(b.y), Math.round(b.width), Math.round(b.height)]; };
  const at = () => { const s = document.getElementById('status');
    return {header: document.querySelector('header').offsetHeight, save: box('save'), undo: box('undo'), status: box('status'),
            line: parseFloat(getComputedStyle(s).lineHeight) || 20, cut: s.scrollWidth > s.clientWidth, tip: s.title}; };
  const r = {w: innerWidth, empty: at()};
  setStatus(%s, true); await sleep(100); r.long = at();
  setStatus('\\u2713 Saved'); await sleep(100); r.saved = at();
  setStatus(''); return JSON.stringify(r); })()""" % json.dumps(LONG)


async def _run(ws_url: str, url: str, safe: bool = False) -> dict:
    import websockets
    out = {}
    async with websockets.connect(ws_url, max_size=None) as ws:
        n = 0

        async def call(method, **params):
            nonlocal n
            n += 1
            await ws.send(json.dumps({"id": n, "method": method, "params": params}))
            while True:
                m = json.loads(await asyncio.wait_for(ws.recv(), 20))          # a hung call fails the test, never the run
                if m.get("id") == n:
                    return m.get("result", {})

        async def ev(expr):
            r = await call("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
            return json.loads((r.get("result") or {}).get("value") or "{}")

        await call("Page.addScriptToEvaluateOnNewDocument", source="localStorage.setItem('help.tip', '1'); sessionStorage.setItem('builder.narrow', 'ok')")
        await call("Page.navigate", url=url)                                  # the dashboard keeps the token for the builder
        await asyncio.sleep(5)
        for width in (1280, 390):
            await call("Emulation.setDeviceMetricsOverride", width=width, height=800, deviceScaleFactor=1, mobile=width < 700)
            await call("Page.navigate", url=url.split("?")[0].rstrip("/") + "/panel-builder")
            await asyncio.sleep(3)
            out[width] = await ev(MEASURE)
            await ev("(() => { try { dirty = false; } catch(e) {} return '{}'; })()")
    return out


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_a_long_status_keeps_the_header_on_its_lines(monkeypatch):
    sys.path.insert(0, str(ROOT / "tests"))
    import ui_sweep
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    r = ui_sweep.sweep()
    for width in (1280, 390):
        m = r[width]
        e, lg, sv = m["empty"], m["long"], m["saved"]
        assert m["w"] == width if width > 700 else m["w"] < 700, m            # a phone's page grows to the canvas a little
        for s in (lg, sv):                                                    # nothing moves, the header does not grow
            assert s["header"] == e["header"] and s["save"] == e["save"] and s["undo"] == e["undo"], m
            assert s["status"][3] <= 1.5 * s["line"] and s["status"][2] > 0, m          # one line, shown
        assert lg["cut"] and lg["tip"] == LONG, m                             # cut, the whole text in the tooltip
    assert r[1280]["empty"]["header"] < 2 * r[1280]["empty"]["save"][3] + 60, r[1280]   # a desktop header: the two rows
