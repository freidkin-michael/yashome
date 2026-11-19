"""Every dialog of the dashboard (the sweep's house, a real page): Exit at the top right, no corner x, no footer button that only closes,
and the content as wide as the dialog (no empty band beside it), at 1280 and 360. Shots: DIALOG_SHOTS=<dir>."""
import asyncio
import base64
import json
import os
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import ui_sweep  # noqa: E402

PROBE = """JSON.stringify((() => { const md = document.getElementById('md'), cs = getComputedStyle(md);
  const seen = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden'; };
  const xs = [...md.querySelectorAll('button')].filter(b => seen(b) && /^(\\u00d7|x|\\u2715)$/i.test(b.textContent.trim()));
  const top = [...md.querySelectorAll('.closebtn')].filter(b => seen(b) && b.textContent.trim() === 'Exit' && b.getBoundingClientRect().top < md.getBoundingClientRect().top + 80);
  const ex = top[0], inner = md.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
  const kids = [...md.children].filter(e => !e.classList.contains('mfoot') && seen(e));
  const sel = [...md.querySelectorAll('select')].filter(seen).map(e => [Math.round(e.getBoundingClientRect().height), getComputedStyle(e).backgroundColor]);
  return {open: document.getElementById('bd').classList.contains('show'), xs: xs.length, topClose: top.length, sel, cls: md.dataset.wclass,
          foot: [...md.querySelectorAll('.mfoot button')].filter(seen).map(b => b.textContent.trim()),
          apply: [...md.querySelectorAll('.applybtn')].filter(seen).length,
          exRight: ex ? Math.round(md.getBoundingClientRect().right - ex.getBoundingClientRect().right) : null,
          dead: Math.max(0, ...kids.map(e => Math.round(inner - e.getBoundingClientRect().width)))}; })())"""
OPENERS = {"device": "Home.openDevice(Home.devices().find(d => (d.controls || []).length).id)",
           "health": "document.querySelector('[data-w=badge]').click()",
           "ask": "HomePlugins.ask[0].open('')"}


async def _run(ws_url, url, safe=False):
    import websockets
    out, shots = {}, os.environ.get("DIALOG_SHOTS")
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
            return (r.get("result") or {}).get("value")
        for w, h in ((1280, 800), (360, 760)):
            await call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=w < 600)
            await call("Page.navigate", url=url)
            await asyncio.sleep(3)
            await ev("localStorage.setItem('help.tip', '1'); 1")
            for name, js in OPENERS.items():
                await ev("Home.closeModal(); 1")
                await asyncio.sleep(0.3)
                await ev(f"(() => {{ try {{ {js}; }} catch(e) {{}} }})(); 1")
                await asyncio.sleep(1.2)
                out[f"{name}@{w}"] = json.loads(await ev(PROBE))
                if shots:
                    d = await call("Page.captureScreenshot", format="png")
                    Path(shots, f"dialog-{name}-{w}.png").write_bytes(base64.b64decode(d["data"]))
            await ev("Home.closeModal(); 1")
            await ev("document.getElementById('bd').classList.contains('show') ? 0 : 1")
    return out


@pytest.mark.skipif(not ui_sweep.CHROME, reason="no Chrome")
def test_every_dialog_has_exit_at_the_top_no_corner_x_no_footer_and_no_empty_band(monkeypatch):
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    got = ui_sweep.sweep()
    bad = {k: v for k, v in got.items() if v["open"] and (v["xs"] or v["topClose"] != 1 or v["foot"] or v["apply"] or v["cls"] != "b" or v["dead"] > 2
                                                       or v["exRight"] is None or v["exRight"] > 40 or any(h < 40 for h, _bg in v["sel"]))}
    # a plain device window, Health and Ask save nothing by a button: Exit alone, at the top right
    assert all(v["open"] for v in got.values()), got                         # every dialog did open
    assert bad == {}, bad


# a dialog with a footer of its own, as the radar's calibration window draws it: a corner x in the head, Cancel below and
# the step's own buttons beside it (none while it only measures)
OWN_FOOT = """<div class="head"><button class="closebtn" onclick="closeModal()">\\u00d7</button><h2>Calibrate presence</h2></div>
  <div class="body"><section><div data-rstep>Keep the room empty.</div></section></div>
  <div class="mfoot"><button class="dlg-btn" data-rcancel>%s</button><span data-rfoot style="display:contents">%s</span></div>"""
STEPS = '<button class="dlg-btn" data-ragain>Measure again</button><button class="dlg-btn primary" data-rapply>Apply</button>'
OWN_PROBE = """JSON.stringify((() => { const md = document.getElementById('md');
  const seen = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden'; };
  const top = md.getBoundingClientRect().top;
  return {xs: [...md.querySelectorAll('button')].filter(b => seen(b) && /^(\\u00d7|x|\\u2715)$/i.test(b.textContent.trim())).length,
          topClose: [...md.querySelectorAll('button')].filter(b => seen(b) && b.textContent.trim() === 'Exit' && b.getBoundingClientRect().top < top + 80).length,
          closes: [...md.querySelectorAll('button')].filter(b => seen(b) && /^(Close|Cancel|Exit)$/.test(b.textContent.trim())).length,
          foot: [...md.querySelectorAll('.mfoot button')].filter(seen).map(b => b.textContent.trim()),
          confirms: [...md.querySelectorAll('.mfoot button')].filter(b => seen(b) && (b.classList.contains('primary') || b.dataset.mf === 'ok')).length,
          footers: md.querySelectorAll('.mfoot').length}; })())"""


async def _own_run(ws_url, url, safe=False):
    import websockets
    out = {}
    async with websockets.connect(ws_url, max_size=None) as ws:
        n = 0

        async def ev(expr):
            nonlocal n
            n += 1
            await ws.send(json.dumps({"id": n, "method": "Runtime.evaluate",
                                      "params": {"expression": expr, "awaitPromise": True, "returnByValue": True}}))
            while True:
                m = json.loads(await asyncio.wait_for(ws.recv(), 20))
                if m.get("id") == n:
                    return ((m.get("result") or {}).get("result") or {}).get("value")
        await ws.send(json.dumps({"id": 0, "method": "Page.navigate", "params": {"url": url}}))
        await asyncio.sleep(3)
        for name, label, extra in (("measuring", "Cancel", ""), ("own", "Cancel", STEPS)):
            await ev(f"Home.closeModal(); Home.openModal({json.dumps(OWN_FOOT % (label, extra))}, 'radar-cal'); 1")
            await asyncio.sleep(0.6)
            out[name] = json.loads(await ev(OWN_PROBE))
        # the next step puts its buttons in the footer of the open window: the window's OK goes
        await ev("document.querySelector('[data-rfoot]').innerHTML = " + json.dumps(STEPS) + "; 1")
        await asyncio.sleep(0.4)
        out["step"] = json.loads(await ev(OWN_PROBE))
        # the failed step relabels Cancel as Close: still hidden below, one Close at the top
        await ev("Home.closeModal(); Home.openModal(" + json.dumps(OWN_FOOT % ("Cancel", "")) + ", 'radar-cal'); 1")
        await asyncio.sleep(0.4)
        await ev("document.querySelector('[data-rcancel]').textContent = 'Close'; 1")
        await asyncio.sleep(0.4)
        out["failed"] = json.loads(await ev(OWN_PROBE))
        await ev("document.querySelectorAll('.hq-pop, #hqsheet').forEach(e => e.remove()); 1")   # a first-run help tip takes Esc first
        await ev("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})); 1")
        await asyncio.sleep(0.3)
        out["escClosed"] = await ev("document.getElementById('bd').classList.contains('show') ? 0 : 1")
    return out


@pytest.mark.skipif(not ui_sweep.CHROME, reason="no Chrome")
def test_a_dialog_with_its_own_footer_gets_one_top_close_and_one_confirm(monkeypatch):
    monkeypatch.setattr(ui_sweep, "_cdp", _own_run)
    got = ui_sweep.sweep()
    for k in ("measuring", "failed"):                  # its Cancel / Close is Exit at the top: hidden; no step button: no footer at all
        v = got[k]
        assert v["xs"] == 0 and v["topClose"] == 1 and v["closes"] == 1 and v["foot"] == [] and v["confirms"] == 0, got
    for k in ("own", "step"):                          # the step's own buttons stay below: its Apply is the one confirm
        v = got[k]
        assert v["xs"] == 0 and v["topClose"] == 1 and v["closes"] == 1 and v["foot"] == ["Measure again", "Apply"], got
        assert v["confirms"] == 1 and v["footers"] == 1, got
    assert got["escClosed"] == 1, got                  # Esc closes like Exit (nothing unsaved)


# the rule editor: Apply and Exit in the head, no footer, no corner x, at both widths
EDITOR_PROBE = """JSON.stringify((() => { const md = document.getElementById('md'), h = md.querySelector(':scope > .head'), a = md.querySelector('.applybtn');
  const seen = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden'; };
  return {open: document.getElementById('bd').classList.contains('show'), topClose: [...md.querySelectorAll('.closebtn')].filter(b => seen(b) && b.textContent.trim() === 'Exit').length,
          foot: md.querySelectorAll('.mfoot').length, ok: md.querySelectorAll('[data-mf=ok]').length, accept: !!(a && h && h.contains(a) && seen(a)),
          xs: [...md.querySelectorAll('button')].filter(b => seen(b) && /^(\\u00d7|x|\\u2715)$/i.test(b.textContent.trim())).length}; })())"""


async def _editor_run(ws_url, url, safe=False):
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
            return (r.get("result") or {}).get("value")
        for w, h in ((1280, 800), (360, 760)):
            await call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=w < 600)
            await call("Page.navigate", url=url)
            await asyncio.sleep(3)
            await ev("localStorage.setItem('help.tip', '1'); 1")
            await ev("Home.closeModal(); Home.newRule(); 1")
            await asyncio.sleep(1.2)
            out[f"editor@{w}"] = json.loads(await ev(EDITOR_PROBE))
    return out


@pytest.mark.skipif(not ui_sweep.CHROME, reason="no Chrome")
def test_the_rule_editor_has_no_footer_and_apply_and_exit_at_the_top(monkeypatch):
    monkeypatch.setattr(ui_sweep, "_cdp", _editor_run)
    got = ui_sweep.sweep()
    for k, v in got.items():
        assert v["open"] and v["topClose"] == 1 and v["foot"] == 0 and v["ok"] == 0 and v["accept"] and v["xs"] == 0, (k, v)
