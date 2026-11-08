"""The panel builder's Layer row (the sweep's house, a real page): its position counts the widgets of the page only,
one up / one down swap with the neighbour, to front / to back go to the ends, a move that cannot act is off, each move is
one Undo step; the selection never lifts a widget (one sent to the back is drawn under the other), and a second click on
the selected widget selects the one under it. The panel view draws in the layout's order, a kept tile (weather) too."""
import asyncio
import json
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")


def _w(wid, x, y, w, h, page="p1"):
    return {"id": wid, "type": "label", "text": wid, "x": x, "y": y, "w": w, "h": h, "page": page}


SETUP = """(async () => {
  const put = (name, body) => Home.api('/api/panels/' + name + '/layout', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  await put('esp7', {hw: 'waveshare7', widgets: []}); return '{}'; })()"""
# a, b overlap; c apart; d on the other page (not counted)
LOAD = """(async () => { const sleep = ms => new Promise(r => setTimeout(r, ms));
  for(let i = 0; i < 80 && typeof layout === 'undefined'; i++) await sleep(100);
  layout = %s; usePages([{id: 'p1', name: 'One'}, {id: 'p2', name: 'Two'}]); resetHistory(); render(); selectWidget('a');
  return '{}'; })()""" % json.dumps([_w("a", 40, 80, 300, 200), _w("b", 140, 160, 300, 200), _w("c", 560, 300, 100, 60), _w("d", 40, 80, 300, 200, "p2")])
# the order on the page, the position text, which moves are on, the widget drawn at a point where a and b overlap
STATE = """JSON.stringify((() => { const r = stage.getBoundingClientRect(), at = document.elementFromPoint(r.left + 200 * SCALE, r.top + 200 * SCALE);
  return {order: shown().map(w => w.id), pos: document.getElementById('zPos').textContent, sel,
    on: ['zTop', 'zUp', 'zDown', 'zBot'].filter(id => !document.getElementById(id).disabled),
    top: at && at.closest('.w') ? at.closest('.w').dataset.id : null,
    shown: document.getElementById('layerRow').style.display !== 'none'}; })())"""
VIEW_PUT = """(async () => { await api('PUT', '/api/panels/esp7/layout', {hw: 'waveshare7', widgets: [
  {id: 'wx', type: 'weather', x: 40, y: 80, w: 300, h: 200}, {id: 'lab', type: 'label', text: 'LAB', x: 140, y: 160, w: 300, h: 200}]});
  return '{}'; })()"""
# where the weather tile and the label are among the view's nodes; then the order reversed and drawn again
VIEW = """JSON.stringify((() => { const at = () => { const k = [...stage.children];
    return [k.findIndex(n => n.classList.contains('wx')), k.findIndex(n => !n.classList.contains('wx') && n.textContent.includes('LAB'))]; };
  const before = at(); layout.reverse(); render(); return {before, after: at()}; })())"""
PRESS = """(() => { document.getElementById('%s').click(); return '{}'; })()"""
AT = """JSON.stringify((() => { const r = stage.getBoundingClientRect(); return [r.left + 200 * SCALE, r.top + 200 * SCALE]; })())"""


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
                m = json.loads(await asyncio.wait_for(ws.recv(), 20))
                if m.get("id") == n:
                    return m.get("result", {})

        async def ev(expr):
            r = await call("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
            return json.loads((r.get("result") or {}).get("value") or "{}")

        async def click(x, y):
            for t in ("mousePressed", "mouseReleased"):
                await call("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left", clickCount=1)
            await asyncio.sleep(0.3)

        await call("Page.addScriptToEvaluateOnNewDocument", source="localStorage.setItem('help.tip', '1')")
        await call("Emulation.setDeviceMetricsOverride", width=1280, height=900, deviceScaleFactor=1, mobile=False)
        await call("Page.navigate", url=url)
        await asyncio.sleep(5)
        await ev(SETUP)
        await call("Page.navigate", url=url.split("?")[0].rstrip("/") + "/panel-builder?panel=esp7")
        await asyncio.sleep(3)
        await ev(LOAD)
        out["a0"] = await ev(STATE)
        for name, btn in (("up", "zUp"), ("top", "zTop"), ("back", "zBot")):
            await ev(PRESS % btn)
            out[name] = await ev(STATE)
        await ev(PRESS % "undo")
        out["undo1"] = await ev(STATE)
        await ev(PRESS % "undo")
        out["undo2"] = await ev(STATE)
        await ev("(() => { selectWidget(null); return '{}'; })()")
        x, y = await ev(AT)
        await click(x, y)
        out["click1"] = await ev(STATE)
        await click(x, y)
        out["click2"] = await ev(STATE)
        await ev("(() => { dirty = false; return '{}'; })()")
        await ev(VIEW_PUT)
        await call("Page.navigate", url=url.split("?")[0].rstrip("/") + "/panel-view?panel=esp7")
        await asyncio.sleep(3)
        out["view"] = await ev(VIEW)
    return out


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_the_layer_row_moves_counts_undoes_and_the_selection_never_lifts(monkeypatch):
    sys.path.insert(0, str(ROOT / "tests"))
    import ui_sweep
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    r = ui_sweep.sweep()
    a0, up, top, back = r["a0"], r["up"], r["top"], r["back"]
    assert a0["shown"] and a0["pos"] == "3 of 3" and a0["on"] == ["zTop", "zUp"] and a0["top"] == "b", a0   # d is on page Two
    assert up["order"] == ["b", "a", "c"] and up["pos"] == "2 of 3" and up["top"] == "a", up
    assert up["on"] == ["zTop", "zUp", "zDown", "zBot"], up
    assert top["order"] == ["b", "c", "a"] and top["pos"] == "1 of 3" and top["on"] == ["zDown", "zBot"], top
    assert back["order"] == ["a", "b", "c"] and back["pos"] == "3 of 3" and back["sel"] == "a", back
    assert back["top"] == "b", back                                  # the bug: the selected widget covered the others
    assert r["undo1"]["order"] == top["order"] and r["undo2"]["order"] == up["order"], (r["undo1"], r["undo2"])   # one step each
    c1, c2 = r["click1"], r["click2"]
    assert c1["sel"] == "a" and c2["sel"] == "b", (c1, c2)          # the second click: the widget under the selected one
    v = r["view"]
    assert -1 < v["before"][0] < v["before"][1] and v["after"][0] > v["after"][1] > -1, v    # weather moved over the label
