"""The panel builder's Icon field (the sweep's house, a real page): an ESP screen takes no icon, so the field is not
offered there and a layout that still carries one saves without it, while an Android panel keeps its icon; after a
refused Save a real click on the header's Undo steps back and takes the stale error away, and Save passes again."""
import asyncio
import json
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
WID = "value_icon1"
SETUP = """(async () => {
  const put = (name, body) => Home.api('/api/panels/' + name + '/layout', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  await put('kitchen-esp', {hw: 'waveshare7', pages: [{id: 'p1', name: 'Main'}, {id: 'p2', name: 'Clock'}],
    widgets: [{id: '%s', type: 'sensor', page: 'p1', x: 40, y: 80, w: 220, h: 54, text: 'Temp', suffix: ' C'},
              {id: 'c1', type: 'clock', page: 'p2', x: 0, y: 80, w: 800, h: 200}]});
  await put('hall', {widgets: [{id: '%s', type: 'sensor', x: 300, y: 300, w: 220, h: 54, text: 'Temp'}]});
  return '{}'; })()""" % (WID, WID)
READY = """(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  for(let i = 0; i < 80 && !(typeof layout !== 'undefined' && layout.some(w => w.id === '%s')); i++) await sleep(100);
  const el = document.querySelector('#stage [data-id="%s"]'); if(!el) return JSON.stringify({el: false});
  const b = el.getBoundingClientRect(); return JSON.stringify({el: true, at: [b.x + b.width / 2, b.y + b.height / 2]}); })()""" % (WID, WID)
STATE = """JSON.stringify((() => { const w = layout.find(x => x.id === '%s') || {}, f = document.getElementById('picon'), s = document.getElementById('status');
  return {icon: w.icon ?? null, bg: w.bg ?? null, field: f.value, shown: !!f.offsetParent, sel: sel, status: s.textContent,
          err: s.style.color === 'rgb(255, 107, 107)', depth: undoStack.length}; })())""" % WID
PICK = """(() => { const f = document.getElementById('picon'); f.value = 'thermo'; f.dispatchEvent(new Event('change', {bubbles: true}));
  return '{}'; })()"""
CARRY = """(() => { cur().icon = 'thermo'; commit(); return '{}'; })()"""                 # as a session from before this check left it
BAD = """(() => { cur().bg = 'red'; render(); commit(); return '{}'; })()"""             # any change the server refuses
STORED = """(async () => JSON.stringify((await api('GET', '/api/panels/' + curPanel + '/layout')).widgets.find(w => w.id === '%s')))()""" % WID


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

        async def at(el):
            return await ev("JSON.stringify((() => { const b = document.getElementById('%s').getBoundingClientRect(); "
                            "return [b.x + b.width / 2, b.y + b.height / 2]; })())" % el)

        async def click(x, y):
            for t in ("mousePressed", "mouseReleased"):
                await call("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left", clickCount=1)
            await asyncio.sleep(0.8)

        async def save():
            await click(*await at("save"))
            await asyncio.sleep(1)
            return await ev(STATE)

        async def open_panel(name):
            await ev("(() => { try { dirty = false; } catch(e) {} return '{}'; })()")   # no leave-page prompt
            await call("Page.navigate", url=url.split("?")[0].rstrip("/") + "/panel-builder?panel=" + name)
            await asyncio.sleep(3)
            p = await ev(READY)
            if p.get("el"):
                await click(*p["at"])                                         # selected by a real click on the canvas
            return bool(p.get("el"))

        await call("Page.addScriptToEvaluateOnNewDocument", source="localStorage.setItem('help.tip', '1')")
        await call("Emulation.setDeviceMetricsOverride", width=1280, height=900, deviceScaleFactor=1, mobile=False)
        await call("Page.navigate", url=url)                                  # the dashboard keeps the token for the builder
        await asyncio.sleep(5)
        await ev(SETUP)
        out["esp_ready"] = await open_panel("kitchen-esp")
        out["esp"] = await ev(STATE)
        await ev(CARRY)
        out["carried"] = await save()
        out["carried_stored"] = await ev(STORED)
        await ev(BAD)
        out["refused"] = await save()
        await click(*await at("undo"))                                        # where it is now: a long error wraps the header
        out["undone"] = await ev(STATE)
        out["saved_again"] = await save()
        out["android_ready"] = await open_panel("hall")
        out["android"] = await ev(STATE)
        await ev(PICK)                                                        # the field as a person changes it
        out["android_saved"] = await save()
        out["android_stored"] = await ev(STORED)
        await ev("(() => { dirty = false; return '{}'; })()")
    return out


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_an_esp_panel_takes_no_icon_and_undo_clears_a_refused_save(monkeypatch):
    sys.path.insert(0, str(ROOT / "tests"))
    import ui_sweep
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    r = ui_sweep.sweep()
    assert r["esp_ready"] and r["esp"]["sel"] == WID and r["esp"]["shown"] is False, r          # no Icon field on an ESP panel
    assert r["carried"]["err"] is False and r["carried"]["status"].startswith("\u2713"), r     # one Save, no icon sent
    assert "icon" not in r["carried_stored"], r
    assert r["refused"]["err"] is True and r["refused"]["depth"] > 0, r
    u = r["undone"]
    assert u["bg"] is None and u["depth"] == r["refused"]["depth"] - 1 and u["status"] == "", r
    assert r["saved_again"]["err"] is False and r["saved_again"]["status"].startswith("\u2713"), r
    assert r["android_ready"] and r["android"]["shown"] is True, r                              # an Android tile keeps it
    assert r["android_saved"]["err"] is False and r["android_stored"].get("icon") == "thermo", r
