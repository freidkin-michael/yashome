"""The panel builder's remote widget (the sweep's house plus two TVs, a real page): bound to another TV it draws that TV's
one remote within a second and its title follows the device; no Channel field (the keys say what they send); the Keys
field picks power and volume only, the tile may shrink to what they need and no less, Save stores the pick; a typed
title stays and the pick carries over to the next TV."""
import asyncio
import json
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
WID = "rc_1"
NET = ["up", "down", "left", "right", "ok", "back", "home", "menu", "exit", "info", "vol_up", "vol_down", "ch_up", "ch_down"]


def _tv(did, inputs):
    keys = [{"kind": "tv_key", "code": "key_" + k, "key": k, "label": k} for k in NET]
    return {"id": did, "name": did.upper(), "category": "tv", "transport": "mqtt", "controls": [
        {"kind": "switch", "code": "power", "label": "Power", "state_topic": f"{did}/power", "command_topic": f"{did}/power/set"},
        {"kind": "switch", "code": "mute", "label": "Mute", "state_topic": f"{did}/mute", "command_topic": f"{did}/mute/set"},
        {"kind": "setting_enum", "code": "input", "label": "Input", "range": inputs, "command_topic": f"{did}/input/set"},
        {"kind": "setting_enum", "code": "media", "label": "Media", "range": ["play", "pause"], "command_topic": f"{did}/media/set"}]
        + keys + [{"kind": "ir_press", "code": "ir_on_key", "button": "on_key", "label": "On", "icon": "power"}][:1 if did == "tv_one" else 0]}


SETUP = """(async () => {
  const put = (name, body) => Home.api('/api/panels/' + name + '/layout', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  await put('esp7', {hw: 'waveshare7', widgets: [{id: '%s', type: 'remote', x: 40, y: 40, w: 270, h: 440, text: 'TV_ONE', device: 'tv_one',
    cmd_topic: 'home/cmd/tv_one/ir_on_key', buttons: [{id: 'on_key', label: 'On'}]}]});
  return '{}'; })()""" % WID
READY = """(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  for(let i = 0; i < 80 && !(typeof layout !== 'undefined' && layout.some(w => w.id === '%s')); i++) await sleep(100);
  const el = document.querySelector('#stage [data-id="%s"]'); if(!el) return JSON.stringify({el: false});
  const b = el.getBoundingClientRect(); return JSON.stringify({el: true, at: [b.x + b.width / 2, b.y + 20]}); })()""" % (WID, WID)
STATE = """JSON.stringify((() => { const w = layout.find(x => x.id === '%s') || {}, el = document.querySelector('#stage [data-id="%s"]');
  return {text: w.text, device: w.device, ids: (w.buttons || []).map(b => b.id), keys: w.keys ?? null, w: w.w, h: w.h,
          min: PW.rmMin(w), drawn: el ? el.querySelectorAll('button[data-code]').length : -1, status: document.getElementById('status').textContent,
          shown: document.getElementById('pkeysRow').style.display !== 'none',
          ok: document.getElementById('status').classList.contains('ok'),
          chan: document.getElementById('pcode').parentElement.style.display !== 'none',
          groups: [...document.querySelectorAll('#pkeys input[data-g]')].map(i => i.dataset.g), sel: sel}; })())""" % (WID, WID)
WAIT = """(async () => { const sleep = ms => new Promise(r => setTimeout(r, ms));
  for(let i = 0; i < 50 && !document.querySelector('#pkeys input[data-g]'); i++) await sleep(100); await sleep(300); return '{}'; })()"""
TIMED = """(async () => { const s = document.getElementById('pdev'), t0 = performance.now(); let d = 0;
  s.value = '%s'; s.dispatchEvent(new Event('change', {bubbles: true}));
  for(let i = 0; i < 300; i++){ const w = layout.find(x => x.id === '%s'), e = document.querySelector('#stage [data-id="%s"]');
    d = e ? e.querySelectorAll('button[data-code]').length : 0;
    if(w.device === s.value && d > 1 && d === (w.buttons || []).length) break;
    await new Promise(r => setTimeout(r, 10)); }
  return JSON.stringify({ms: Math.round(performance.now() - t0), drawn: d}); })()"""
TOGGLE = """(() => { const t = document.getElementById('ptype'); t.value = 'toggle'; t.dispatchEvent(new Event('change', {bubbles: true}));
  return JSON.stringify({chan: document.getElementById('pcode').parentElement.style.display !== 'none'}); })()"""
BIND = """(() => { const s = document.getElementById('pdev'); s.value = '%s'; s.dispatchEvent(new Event('change', {bubbles: true})); return '{}'; })()"""
ONLY = """(async () => { const sleep = ms => new Promise(r => setTimeout(r, ms));   // one box at a time, as a person ticks them
  const off = async el => { el.checked = false; el.dispatchEvent(new Event('change', {bubbles: true})); await sleep(300); };
  for(const g of ['nav', 'menu', 'inputs', 'player']) await off(document.querySelector('#pkeys input[data-g="' + g + '"]'));
  await off(document.querySelector('#pkeys input[data-k="mute"]'));
  return '{}'; })()"""
SHRINK = """(() => { const f = document.getElementById('ph'); f.value = 20; f.dispatchEvent(new Event('input', {bubbles: true}));
  f.dispatchEvent(new Event('change', {bubbles: true})); return '{}'; })()"""
TITLE = """(() => { const f = document.getElementById('ptext'); f.value = 'Bedroom'; f.dispatchEvent(new Event('input', {bubbles: true}));
  f.dispatchEvent(new Event('change', {bubbles: true})); return '{}'; })()"""
STORED = """(async () => JSON.stringify((await api('GET', '/api/panels/esp7/layout')).widgets.find(w => w.id === '%s')))()""" % WID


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

        async def click(x, y):
            for t in ("mousePressed", "mouseReleased"):
                await call("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left", clickCount=1)
            await asyncio.sleep(0.8)

        async def step(js):
            await ev(js)
            await ev(WAIT)
            return await ev(STATE)

        await call("Page.addScriptToEvaluateOnNewDocument", source="localStorage.setItem('help.tip', '1')")
        await call("Emulation.setDeviceMetricsOverride", width=1280, height=900, deviceScaleFactor=1, mobile=False)
        await call("Page.navigate", url=url)                                  # the dashboard keeps the token for the builder
        await asyncio.sleep(5)
        await ev(SETUP)
        await call("Page.navigate", url=url.split("?")[0].rstrip("/") + "/panel-builder?panel=esp7")
        await asyncio.sleep(3)
        p = await ev(READY)
        out["ready"] = bool(p.get("el"))
        if p.get("el"):
            await click(*p["at"])                                             # selected by a real click on the canvas
        out["before"] = await step("'{}'")
        out["timed"] = await ev(TIMED % ("tv_two", WID, WID))                  # the pick to the keys drawn
        out["two"] = await step("'{}'")
        box = "JSON.stringify((() => { const i = document.querySelector('#pkeys input[data-g=\"channels\"]'), b = i.getBoundingClientRect(); " \
              "return {at: [b.x + b.width / 2, b.y + b.height / 2], on: i.checked, open: i.closest('details').open}; })())"
        out["box_before"] = await ev(box)
        await click(*out["box_before"]["at"])                                 # a real click on a group's box: only the box changes
        await ev(WAIT)
        out["box_after"] = await ev(box)
        out["only"] = await step(ONLY)
        out["shrunk"] = await step(SHRINK)
        await click(*(await ev("JSON.stringify((() => { const b = document.getElementById('save').getBoundingClientRect(); "
                                "return [b.x + b.width / 2, b.y + b.height / 2]; })())")))
        await asyncio.sleep(1)
        out["saved"] = await ev(STATE)
        out["stored"] = await ev(STORED)
        await ev(TITLE)
        out["back"] = await step(BIND % "tv_one")
        out["toggle"] = await ev(TOGGLE)
        await ev("(() => { dirty = false; return '{}'; })()")
    return out


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_a_remote_follows_its_tv_and_draws_only_the_picked_keys(monkeypatch, tmp_path):
    sys.path.insert(0, str(ROOT / "tests"))
    import ui_sweep
    house = tmp_path / "house"
    shutil.copytree(ROOT / "tests" / "fixtures", house, ignore=shutil.ignore_patterns(".git", "esphome", "voice", "*.db"))
    shutil.copytree(ROOT / "tests" / "ui_sweep_house", house, dirs_exist_ok=True)
    devs = json.loads((house / "mqtt_devices.json").read_text()) + [_tv("tv_one", ["HDMI 1"]), _tv("tv_two", ["HDMI 1", "HDMI 2"])]
    (house / "mqtt_devices.json").write_text(json.dumps(devs))
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    r = ui_sweep.sweep(house)
    b, two, only, shrunk = r["before"], r["two"], r["only"], r["shrunk"]
    assert r["ready"] and b["sel"] == WID and b["shown"] and b["ids"] == ["on_key"], r                   # the bug: one IR key
    head = ["power", "mute"] + NET + ["play", "pause"]
    ins = [sys.modules["yashome_plugins.panels"]._rm_vid("input", v) for v in ("HDMI 1", "HDMI 2")]
    assert two["device"] == "tv_two" and two["ids"] == two["keys"] == head + ins, two   # its one remote, exact
    assert two["text"] == "TV_TWO" and two["drawn"] == len(two["ids"]), two          # the title followed; all keys drawn
    assert r["timed"]["ms"] < 1000 and r["timed"]["drawn"] == len(two["ids"]), r["timed"]     # drawn at once, not at a later refresh
    assert b["chan"] is two["chan"] is False and r["toggle"]["chan"] is True, (b, r["toggle"])   # no Channel for a remote only
    bb, ba = r["box_before"], r["box_after"]
    assert bb["on"] and not ba["on"] and bb["open"] is ba["open"] is False, (bb, ba)
    assert only["ids"] == ["power", "vol_up", "vol_down"] and only["keys"] == ["power", "vol_up", "vol_down"], only
    assert only["drawn"] == 3 and only["groups"] == ["power", "nav", "volume", "channels", "menu", "inputs", "player"], only
    assert shrunk["h"] == shrunk["min"]["h"] < 150 and shrunk["w"] == 270, shrunk     # as small as its keys need, not less
    assert r["saved"]["ok"] is True, r["saved"]            # the success mark is a CSS class now
    st = r["stored"]
    assert st["keys"] == only["keys"] and [b2.get("code") for b2 in st["buttons"]] == ["power", "key_vol_up", "key_vol_down"], st
    assert st["buttons"][0]["value"] == "toggle" and "group" not in st["buttons"][0], st
    back = r["back"]
    assert back["device"] == "tv_one" and back["text"] == "Bedroom" and back["ids"] == only["ids"], back   # typed title, same pick
