"""The corner handle of a tile in a real page (the sweep's house) at 1280 px. Right to left (he) it sits bottom-left: dragged
outward (to the left) the tile grows one column wider, inward (to the right) it narrows back; the ghost keeps the tile's right
edge and grows to the left, as wide as the tile is then drawn; the height is not touched; a release on the tile itself opens no
device window. Left to right (en) the same drags, mirrored. A double click on the handle (auto size) draws one column at once."""
import asyncio
import json
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
import ui_page  # noqa: E402

CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
DEVS = ["relay_1", "lamp_1", "relay_2", "sensor_1"]
TILE = "relay_1"
BOXES = """JSON.stringify((() => { const g = document.querySelector('#app .grid.packed');
  const cd = document.querySelector('#app .card[data-dev="%s"]'), rz = cd && cd.querySelector('.resizer');
  const gh = document.querySelector('.rzghost');
  const box = e => { if(!e) return null; const r = e.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; };
  return {card: box(cd), rz: box(rz), ghost: box(gh), dir: document.documentElement.dir,
          modal: !!document.querySelector('.backdrop.show')}; })())""" % TILE


def _send(path, body, method="POST"):
    return ("Home.api(%s, {method: '%s', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(%s)}).then(r => JSON.stringify(r))"
            % (json.dumps(path), method, json.dumps(body)))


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
                m = json.loads(await asyncio.wait_for(ws.recv(), 30))
                if m.get("id") == n:
                    return m.get("result", {})

        async def ev(expr):
            r = await call("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
            return json.loads((r.get("result") or {}).get("value") or "{}")

        async def mouse(kind, x, y):
            await call("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", buttons=0 if kind == "mouseReleased" else 1, clickCount=1)

        async def load(rid):
            await ui_page.goto(call, url, "DASH")
            await mouse("mousePressed", 2, 2)
            await mouse("mouseReleased", 2, 2)
            await ui_page.wait(call, "document.hasFocus()", "the focus of the window")
            await ui_page.settled(call, quiet=300)
            await ev(f"Home.refreshTabs().then(() => {{ document.querySelector('.tab[data-tab=\"room:{rid}\"]').click(); return '{{}}'; }})")
            tiles = " && ".join(f"document.querySelector('#app .grid.packed .card[data-dev=\"{d}\"]')" for d in DEVS)
            await ui_page.wait(call, tiles, "the tiles of the room: " + ", ".join(DEVS))
            await ui_page.settled(call)
            await ev("(() => { document.querySelector('[data-tb=\"order\"]').click(); return '{}'; })()")
            await ui_page.wait(call, f"document.querySelector('#app .card.editing[data-dev=\"{TILE}\"] .resizer')", "the corner handle")
            await ui_page.settled(call)
            # the sweep's devices are offline: the house lets an offline card's handle be grabbed (no page patch here)

        async def resize(dx):
            """the handle pressed in its middle and moved dx px sideways; the boxes before, halfway (the ghost) and after"""
            b0 = await ev(BOXES)
            x, y = b0["rz"][0] + b0["rz"][2] / 2, b0["rz"][1] + b0["rz"][3] / 2
            await mouse("mousePressed", x, y)
            for i in range(1, 11):
                await mouse("mouseMoved", x + dx * i / 10, y)
                await asyncio.sleep(0.03)
            mid = await ev(BOXES)
            n_sent = await ui_page.sent(call)
            await mouse("mouseReleased", x + dx, y)
            await ui_page.wait(call, f"__ui.sent() > {n_sent}", "the save of the new size", timeout=10, soft=True)
            await asyncio.sleep(1.5)  # fixed wait: the release must open no device window
            await ui_page.settled(call)
            return {"before": b0, "mid": mid, "after": await ev(BOXES), "stored": await stored()}

        async def stored():
            return await ev("Home.api('/api/tile_sizes').then(S => JSON.stringify((S['room:%s'] || {})['%s'] || {}))" % (rid, TILE))

        async def dblclick():
            """a real double click on the handle: the boxes at once (no repack after it) and once the saves are done; the
            first reads of the sizes answer late, so a save started by an earlier press would land after the auto size's"""
            b = await ev(BOXES)
            await ev("""(() => { const f = window.fetch; let k = 0; window.__fetch = f;
              window.fetch = (u, o) => { if(!String(u).includes('/api/tile_sizes') || (o && o.method)) return f(u, o);
                const d = [800, 500][k++] || 0; return new Promise(r => setTimeout(r, d)).then(() => f(u, o)); };
              return '{}'; })()""")
            x, y = b["rz"][0] + b["rz"][2] / 2, b["rz"][1] + b["rz"][3] / 2
            for k in (1, 2):
                await call("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", buttons=1, clickCount=k)
                await call("Input.dispatchMouseEvent", type="mouseReleased", x=x, y=y, button="left", buttons=0, clickCount=k)
            now = await ev(BOXES)
            await asyncio.sleep(2.5)  # fixed wait: no late save of an earlier press may land after the auto size
            await ui_page.settled(call)
            await ev("(() => { window.fetch = window.__fetch; return '{}'; })()")
            return {"before": b, "now": now, "later": await ev(BOXES), "stored": await stored()}

        await ui_page.install(call)
        await call("Page.addScriptToEvaluateOnNewDocument", source="localStorage.setItem('help.tip', '1')")
        await call("Emulation.setDeviceMetricsOverride", width=1280, height=900, deviceScaleFactor=1, mobile=False)
        await ui_page.goto(call, url, "DASH")
        for lang, out_sign in (("he", -1), ("en", 1)):
            rid = (await ev(_send("/api/rooms", {"name": "Resize " + lang, "devices": DEVS})))["room"]["id"]
            await ev("(() => { localStorage.setItem('lang', '%s'); return '{}'; })()" % lang)
            await load(rid)
            step = (await ev(BOXES))["card"][2] + 10
            r = out[lang] = {}
            r["wider"] = await resize(out_sign * step)
            r["narrower"] = await resize(-out_sign * step)
            r["again"] = await resize(out_sign * step)
            r["auto"] = await dblclick()
    return out


@pytest.fixture(scope="module")
def run():
    if CHROME is None:
        pytest.skip("no Chrome here")
    sys.path.insert(0, str(ROOT / "tests"))
    import ui_sweep
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(ui_sweep, "_cdp", _run)
        return ui_sweep.sweep()


def _check(r, rtl):
    wide, narrow = r["wider"], r["narrower"]
    b0, b1 = wide["before"], wide["after"]
    one = b0["card"][2]
    assert b0["dir"] == ("rtl" if rtl else "ltr"), r
    assert wide["stored"]["w"] == 2 and not wide["stored"].get("h"), r          # wider, the height not fixed
    assert abs(b1["card"][2] - (2 * one + 10)) <= 1, r
    assert abs(b1["card"][3] - b0["card"][3]) <= 1, r
    g, c = wide["mid"]["ghost"], b0["card"]                                     # the ghost: the tile as it will be drawn
    assert g and abs(g[2] - b1["card"][2]) <= 1 and abs(g[1] - c[1]) <= 1, r
    if rtl:
        assert abs(g[0] + g[2] - (c[0] + c[2])) <= 1 and g[0] < c[0] - one / 2, r
    else:
        assert abs(g[0] - c[0]) <= 1, r
    assert narrow["stored"]["w"] == 1 and not narrow["stored"].get("h"), r     # and back
    g, c = narrow["mid"]["ghost"], narrow["before"]["card"]
    assert g and abs(g[2] - one) <= 1, r
    assert abs((g[0] + g[2] - (c[0] + c[2])) if rtl else (g[0] - c[0])) <= 1, r
    assert abs(narrow["after"]["card"][2] - one) <= 1, r
    assert not wide["after"]["modal"] and not narrow["after"]["modal"] and not r["again"]["after"]["modal"], r   # no device window
    a = r["auto"]                                                               # a double click: auto size, drawn at once
    assert abs(a["before"]["card"][2] - (2 * one + 10)) <= 1, r
    assert abs(a["now"]["card"][2] - one) <= 1 and abs(a["later"]["card"][2] - one) <= 1, r
    assert not a["stored"].get("w") and not a["stored"].get("h") and not a["later"]["modal"], r


def test_right_to_left_the_handle_widens_outward_and_narrows_inward(run):
    _check(run["he"], True)


def test_left_to_right_unchanged(run):
    _check(run["en"], False)
