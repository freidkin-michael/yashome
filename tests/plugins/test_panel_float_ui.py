"""A panel beside the dashboard (the sweep's house, a real page): a large pane at the side, half the window and its full
height, with the live view inside; its edge widens it (the arrows too), it minimizes to a chip and comes back, Esc minimizes;
a press on a toggle inside sends the device's control; a phone gets a tall bottom sheet. The builder opens it: its Open beside
closes the builder and shows the panel being edited at the side."""
import asyncio
import json
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
SETUP = """(async () => {
  const d = Home.devices().find(x => (x.controls || []).some(c => c.kind === 'switch')), code = d.controls.find(c => c.kind === 'switch').code;
  await Home.api('/api/panels/kitchen-esp/layout', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({hw: 'waveshare7',
    widgets: [{id: 't1', type: 'toggle', x: 20, y: 20, w: 400, h: 300, text: 'Lamp', state_topic: 'home/state/' + d.id + '/' + code, cmd_topic: 'home/cmd/' + d.id + '/' + code}]})});
  localStorage.removeItem('panels.float');
  await PanelFloat.open('kitchen-esp');
  return JSON.stringify({dev: d.id}); })()"""
BOX = """JSON.stringify((() => { const p = document.querySelector('.pf'), c = document.querySelector('.pf-chip');
  const r = p && !p.hidden ? p.getBoundingClientRect() : null, h = p && p.querySelector('.pf-head').getBoundingClientRect(), g = p && p.querySelector('.pf-grip').getBoundingClientRect();
  return {open: !!r, chip: !!c, sheet: !!p && p.classList.contains('sheet'), x: r && Math.round(r.x), y: r && Math.round(r.y), w: r && Math.round(r.width), h: r && Math.round(r.height),
          head: h && [h.x + h.width / 3, h.y + h.height / 2], grip: g && [g.x + g.width / 2, g.y + g.height / 2], label: p && p.getAttribute('aria-label'),
          saved: JSON.parse(localStorage.getItem('panels.float') || '{}')}; })())"""
SPY = """(async () => { const f = document.querySelector('.pf iframe'); for(let i = 0; i < 60 && !(f.contentDocument && f.contentDocument.querySelector('[data-wid="t1"]')); i++) await new Promise(r => setTimeout(r, 100));
  const w = f.contentWindow; w.__sent = []; const o = w.fetch; w.fetch = (u, opt) => { w.__sent.push(String(u)); return o(u, opt); };
  const el = f.contentDocument.querySelector('[data-wid="t1"]'), fr = f.getBoundingClientRect(), b = (el.closest('.w') || el).getBoundingClientRect();
  return JSON.stringify({at: [fr.x + b.x + b.width / 2, fr.y + b.y + b.height / 2]}); })()"""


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

        async def drag(a, b):
            await call("Input.dispatchMouseEvent", type="mousePressed", x=a[0], y=a[1], button="left", clickCount=1)
            for k in range(1, 6):
                await call("Input.dispatchMouseEvent", type="mouseMoved", x=a[0] + (b[0] - a[0]) * k / 5, y=a[1] + (b[1] - a[1]) * k / 5, button="left", buttons=1)
            await call("Input.dispatchMouseEvent", type="mouseReleased", x=b[0], y=b[1], button="left", clickCount=1)
            await asyncio.sleep(0.3)

        async def key(k, code, vk):
            await call("Input.dispatchKeyEvent", type="rawKeyDown", key=k, code=code, windowsVirtualKeyCode=vk)
            await call("Input.dispatchKeyEvent", type="keyUp", key=k, code=code, windowsVirtualKeyCode=vk)
            await asyncio.sleep(0.2)

        await call("Page.addScriptToEvaluateOnNewDocument", source="localStorage.setItem('help.tip', '1')")
        await call("Emulation.setDeviceMetricsOverride", width=1280, height=800, deviceScaleFactor=1, mobile=False)
        await call("Page.navigate", url=url)
        await asyncio.sleep(6)
        out["setup"] = await ev(SETUP)
        await asyncio.sleep(2)
        out["opened"] = b = await ev(BOX)
        await drag(b["grip"], [b["grip"][0] - 200, b["grip"][1]])
        out["widened"] = await ev(BOX)
        await ev("(() => { document.querySelector('.pf [data-pf=min]').click(); return '{}'; })()")
        out["minimized"] = await ev(BOX)
        await ev("(() => { document.querySelector('.pf-chip').click(); return '{}'; })()")
        await asyncio.sleep(0.5)
        out["restored"] = b3 = await ev(BOX)
        await ev("(() => { document.querySelector('.pf-head').focus(); return '{}'; })()")
        await key("ArrowLeft", "ArrowLeft", 37)
        out["arrow"] = await ev(BOX)
        await key("ArrowRight", "ArrowRight", 39)
        out["arrowBack"] = await ev(BOX)
        await asyncio.sleep(2)
        spy = await ev(SPY)
        await call("Input.dispatchMouseEvent", type="mousePressed", x=spy["at"][0], y=spy["at"][1], button="left", clickCount=1)
        await call("Input.dispatchMouseEvent", type="mouseReleased", x=spy["at"][0], y=spy["at"][1], button="left", clickCount=1)
        await asyncio.sleep(1.5)
        out["sent"] = await ev("JSON.stringify(document.querySelector('.pf iframe').contentWindow.__sent)")
        await ev("(() => { document.querySelector('.pf-head').focus(); return '{}'; })()")
        await key("Escape", "Escape", 27)
        out["esc"] = await ev(BOX)
        await call("Emulation.setDeviceMetricsOverride", width=360, height=800, deviceScaleFactor=1, mobile=True)
        await ev("(async () => { await PanelFloat.open('kitchen-esp'); return '{}'; })()")
        await asyncio.sleep(0.5)
        out["phone"] = await ev(BOX)
        # the builder's Open beside: the builder goes, the panel it edits opens at the side
        await call("Emulation.setDeviceMetricsOverride", width=1280, height=800, deviceScaleFactor=1, mobile=False)
        await ev("(() => { PanelFloat.close(); Home.openTab('p:panels'); return '{}'; })()")
        await ev("""(async () => { for(let i = 0; i < 60 && !document.querySelector('#app .pnl-card[data-name="kitchen-esp"]'); i++) await new Promise(r => setTimeout(r, 100));
            document.querySelector('#app .pnl-card[data-name="kitchen-esp"] .pnl-foot').click(); return '{}'; })()""")
        await asyncio.sleep(4)
        out["builder"] = await ev("""JSON.stringify((() => { const f = document.getElementById('pnl-builder'), d = f && f.contentDocument, b = d && d.getElementById('beside');
            return {open: !!f, src: f ? f.src : '', beside: !!b && !b.hidden && b.getBoundingClientRect().width > 0, words: b ? b.textContent.trim() : null, title: b ? b.title : null}; })())""")
        await ev("(() => { document.getElementById('pnl-builder').contentDocument.getElementById('beside').click(); return '{}'; })()")
        await asyncio.sleep(1)
        out["beside"] = await ev(BOX)
        out["beside"]["builder"] = await ev("JSON.stringify(!!document.getElementById('pnl-builder'))")
        out["beside"]["src"] = await ev("JSON.stringify((document.querySelector('.pf iframe') || {}).src || '')")
        out["b3"] = b3
    return out


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_a_panel_floats_over_the_dashboard_and_works(monkeypatch):
    sys.path.insert(0, str(ROOT / "tests"))
    import ui_sweep
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    r = ui_sweep.sweep()
    o, w = r["opened"], r["widened"]
    # a pane at the side: half the window wide, its full height, at the right edge; never a small window
    assert o["open"] and not o["sheet"] and "Kitchen screen" in (o["label"] or ""), r
    assert (o["x"], o["y"], o["w"], o["h"]) == (640, 0, 640, 800), o
    assert (w["x"], w["w"], w["h"]) == (440, 840, 800) and w["saved"]["w"] == 840, w          # its edge widens it, kept
    assert not r["minimized"]["open"] and r["minimized"]["chip"] and r["restored"]["open"] and not r["restored"]["chip"], r
    assert r["restored"]["w"] == 840, r["restored"]
    assert r["arrow"]["w"] == 856 and r["arrow"]["x"] == 424 and r["arrowBack"]["w"] == 840, r
    assert any("/api/devices/" + r["setup"]["dev"] in u and u.endswith("/control") for u in r["sent"]), r
    assert not r["esc"]["open"] and r["esc"]["chip"], r
    p = r["phone"]
    assert p["open"] and p["sheet"] and p["w"] == 360 and p["h"] >= 640 and p["y"] + p["h"] == 800, p   # a tall sheet
    assert p["saved"]["w"] == r["esc"]["saved"]["w"], r      # the sheet keeps the desktop width
    bl, bs = r["builder"], r["beside"]
    assert bl["open"] and "panel=kitchen-esp" in bl["src"] and bl["beside"] and bl["words"] == "" and bl["title"] == "Open beside", bl   # an icon
    assert bs["open"] and bs["builder"] is False and "panel=kitchen-esp" in bs["src"] and bs["w"] == 840, bs
