"""The panel builder's clarity pass: no font glyph used as an icon (static), a left palette of types (click adds, a drop
places), the header's fixed-size reason and the Touchmouse line, Properties showing only what a type draws, handles and
frames, the clean preview, the success mark as a CSS class, and an old layout loading and saving unchanged (the sweep's
house plus two TVs, a real page at 1280x800)."""
import asyncio
import json
import pathlib
import re
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
from test_glyphs import ALLOWED, _shown  # noqa: E402

CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
BUILDER = ROOT / "plugins" / "devices" / "panels" / "static" / "builder.html"
NET = ["up", "down", "left", "right", "ok", "back", "home", "menu", "exit", "info", "vol_up", "vol_down", "ch_up", "ch_down"]
BASE = ["clock", "date", "sensor", "label", "toggle", "dimmer", "ac", "remote", "touchmouse", "button", "weather"]


def _cut(src, start, end):
    i = src.index(start)
    return src[:i] + src[re.compile(end, re.M).search(src, i).end():]


def test_no_glyph_icons():
    """Every sign above ASCII left in the markup and the script is one the fonts have (test_glyphs ALLOWED): the panel's own
    sample texts (what the panel draws, mirrored from the view) are the only ones left out."""
    rest = BUILDER.read_text(encoding="utf-8")
    for start in ("function sampleText(", "function previewText(", "function camLabel("):
        rest = _cut(rest, start, r"^}$")
    rest = _cut(rest, "const DEFAULTS = () => ({", r"^\}\);$")
    rest = re.sub(r"const PAGE_LETTERS=.*\n", "", rest)
    bad = sorted({f"U+{ord(c):04X}" for c in _shown(rest) if ord(c) > 0x7F and ord(c) not in ALLOWED})
    assert bad == []


def test_type_table_still_parsed():
    src = BUILDER.read_text(encoding="utf-8")
    block = src[src.index("const TYPES = ["):src.index("];", src.index("const TYPES = ["))]
    icons = src[src.index("const ICONS = {"):src.index("};", src.index("const ICONS = {"))]
    keys = set(re.findall(r"^  (\w+): '", icons, re.M))
    rows = re.findall(r"\['([a-z]+)', '(\w+)', '[^']+'\]", block)
    me = sys.modules["yashome_plugins.panels"] if "yashome_plugins.panels" in sys.modules else None
    assert len(rows) == 14 and all(k in keys for _, k in rows), rows
    if me is not None:
        assert {t for t, _ in rows} == me._WIDGET_TYPES - me._LEGACY_TYPES


def _tv(did):
    keys = [{"kind": "tv_key", "code": "key_" + k, "key": k, "label": k} for k in NET]
    return {"id": did, "name": did.upper(), "category": "tv", "transport": "mqtt", "controls": [
        {"kind": "switch", "code": "power", "label": "Power", "state_topic": f"{did}/power", "command_topic": f"{did}/power/set"},
        {"kind": "switch", "code": "mute", "label": "Mute", "state_topic": f"{did}/mute", "command_topic": f"{did}/mute/set"},
        {"kind": "setting_enum", "code": "input", "label": "Input", "range": ["HDMI 1", "HDMI 2"], "command_topic": f"{did}/input/set"},
        {"kind": "setting_enum", "code": "media", "label": "Media", "range": ["play", "pause"], "command_topic": f"{did}/media/set"}] + keys}


PUT = "const put = (name, body) => Home.api('/api/panels/' + name + '/layout', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});"
OLD = {"hw": "waveshare7", "pages": [{"id": "p1", "name": "Main"}, {"id": "p2", "name": "Clock"}], "widgets": [
    {"id": "tg1", "type": "toggle", "page": "p1", "x": 40, "y": 60, "w": 175, "h": 90, "text": "Lamp", "icon": "bulb", "bg": "#232a36",
     "cmd_payload": "toggle", "fit": False, "size": 26, "pad": 8, "font": "text", "align": "center"},
    {"id": "wx1", "type": "weather", "page": "p1", "x": 300, "y": 60, "w": 440, "h": 330, "bg": "#232a36", "mode": "auto", "pad": 0},
    {"id": "ck1", "type": "clock", "page": "p2", "x": 0, "y": 80, "w": 800, "h": 200, "font": "clock", "align": "center", "fit": True, "pad": 10}]}
RC = {"hw": "waveshare7", "widgets": [{"id": "rc_1", "type": "remote", "x": 40, "y": 40, "w": 270, "h": 440, "text": "TV_ONE",
      "device": "tv_one", "cmd_topic": "home/cmd/tv_one/ir_on_key", "buttons": [{"id": "power", "label": "Power"}]}]}
SETUP = """(async () => { %s
  await put('kitchen-esp', %s); await put('esp7', %s);
  return JSON.stringify((await Home.api('/api/panels/kitchen-esp/layout')).widgets); })()""" % (PUT, json.dumps(OLD), json.dumps(RC))
READY = """(async () => { const sleep = ms => new Promise(r => setTimeout(r, ms));
  for(let i = 0; i < 80 && !(typeof layout !== 'undefined' && curPanel && document.querySelector('#typePal .ptype')); i++) await sleep(100);
  await sleep(500); return '{}'; })()"""
# the header and the left palette on the android tablet at 1280x800 (nothing added yet)
HEADER = """(() => { const b = id => document.getElementById(id), vis = id => !!b(id).offsetParent, r = id => b(id).getBoundingClientRect(),
  inHeader = id => !!b(id).closest('header');
  return JSON.stringify({why: vis('sizeWhy'), roW: b('panelW').readOnly, roH: b('panelH').readOnly, dy: Math.abs(r('sizeWhy').top + r('sizeWhy').height / 2 - r('panelW').top - r('panelW').height / 2),
    header: document.querySelector('header').offsetHeight, save: r('save').height, cleanIn: inHeader('cleanPv'), tmIn: inHeader('tmHelp'),
    tmShown: vis('tmHelp'), clean: vis('cleanPv'), page: document.documentElement.scrollHeight, inner: innerHeight, why_title: b('sizeWhy').title,
    pal: [...document.querySelectorAll('.ptype')].map(x => x.dataset.type),
    opts: [...document.querySelectorAll('#ptype option')].map(o => o.value)}); })()"""
# a click on each palette button adds one widget of its type, below the status bar and out of the corner; Undo takes it away
CLICKS = """(() => { const out = []; for(const t of [...document.querySelectorAll('.ptype')].map(x => x.dataset.type)){
  const n = layout.length, d = undoStack.length; document.querySelector('.ptype[data-type="' + t + '"]').click();
  const w = layout[layout.length - 1]; out.push({t, add: layout.length - n, type: w && w.type, y: w && w.y, ok: !!w && w.y >= statusTop() && !inCornerBox(w.x, w.y, w.w, w.h),
    steps: undoStack.length - d, sel: sel === (w && w.id)}); while(undoStack.length > d) undo(); out[out.length - 1].back = layout.length === n; }
  return JSON.stringify(out); })()"""
ALLOW = """(() => { panelCan[curPanel] = ['camera', 'voice'].concat(%s); fillTypes();
  return JSON.stringify({pal: [...document.querySelectorAll('.ptype')].map(x => x.dataset.type)}); })()""" % json.dumps(BASE)
KNOB = """(() => { const was = panelHw[curPanel]; panelHw[curPanel] = 'knob128'; fillTypes();
  const pal = [...document.querySelectorAll('.ptype')].map(x => x.dataset.type); panelHw[curPanel] = was; fillTypes(); return JSON.stringify({pal}); })()"""
DROP = """(() => { const r = stage.getBoundingClientRect(), x = r.left + r.width * 0.5, y = r.top + r.height * 0.6, d = undoStack.length, n = layout.length;
  const dt = new DataTransfer(); dt.setData('text/plain', 'sensor');
  stage.dispatchEvent(new DragEvent('drop', {clientX: x, clientY: y, dataTransfer: dt, bubbles: true, cancelable: true}));
  const w = layout[layout.length - 1], steps = undoStack.length - d; undo();
  return JSON.stringify({back: layout.length === n, wasAdded: !!w && w.type === 'sensor', cx: w.x + w.w / 2, cy: w.y + w.h / 2,
    px: (x - r.left) / SCALE, py: (y - r.top) / SCALE, top: statusTop(), y: w.y, steps, step: gridStep()}); })()"""
# Properties of the selected type: offsetParent null = hidden
PROPS = """(() => { const out = {}, ids = ['ptext', 'picon', 'pfit', 'psize', 'ppad', 'palign', 'pton', 'ptoff', 'bindTtl', 'pfontGrid', 'pdev'];
  for(const t of %s){
    document.querySelector('.ptype[data-type="' + t + '"]').click();
    const o = {}; for(const id of ids) o[id] = !!document.getElementById(id).offsetParent;
    o.lbl = document.getElementById('ptextLbl').textContent; out[t] = o; undo(); selectWidget(null); }
  out.title = T('Title'); return JSON.stringify(out); })()"""
SELECT = """(() => { selectWidget('%s'); const o = {}; for(const id of ['ptext', 'picon', 'pfit', 'psize', 'ppad', 'palign', 'pton', 'ptoff', 'bindTtl'])
  o[id] = !!document.getElementById(id).offsetParent; return JSON.stringify(o); })()"""
FIXED = """(() => { const b = id => document.getElementById(id), r = {};
  const read = () => ({roW: b('panelW').readOnly, roH: b('panelH').readOnly, why: !!b('sizeWhy').offsetParent, tm: !!b('tmHelp').offsetParent, title: b('sizeWhy').title});
  r.esp = read(); const was = panelHw[curPanel]; panelHw[curPanel] = 'nohw'; applyHwProfile(); r.none = read(); panelHw[curPanel] = was; applyHwProfile();
  return JSON.stringify(r); })()"""
KEYS = """(async () => { const sleep = ms => new Promise(r => setTimeout(r, ms)); selectWidget('rc_1');
  for(let i = 0; i < 60 && !document.querySelector('#pkeys input[data-g]'); i++) await sleep(100);
  for(const d of document.querySelectorAll('#pkeys details')) d.open = true; await sleep(300);
  const k = document.getElementById('pkeys'); return JSON.stringify({scroll: k.scrollHeight, client: k.clientHeight, page: document.documentElement.scrollHeight, inner: innerHeight,
    props: document.getElementById('props').scrollHeight}); })()"""
# three widgets, one selected; a press on an unselected widget's bottom-right corner moves it
THREE = """(() => { layout = []; usePages([]); render(); for(let i = 0; i < 3; i++) addWidget('label'); selectWidget(layout[2].id);
  const hs = [...stage.querySelectorAll('.handle')].filter(h => getComputedStyle(h).display !== 'none');
  const w0 = layout[0], el = stage.querySelector('[data-id="' + w0.id + '"]'), b = el.getBoundingClientRect();
  return JSON.stringify({visible: hs.length, inSel: hs.length === 1 && hs[0].closest('.w').dataset.id === layout[2].id, id: w0.id,
    at: [b.right - 4, b.bottom - 4], x: w0.x, y: w0.y, w: w0.w, h: w0.h}); })()"""
AFTER = """(() => { const w = layout.find(o => o.id === '%s'); return JSON.stringify({x: w.x, y: w.y, w: w.w, h: w.h}); })()"""
FRAMES = """(() => { const g = document.getElementById('gridOn'), el = stage.querySelector('.w:not(.sel)'), out = {};
  g.checked = true; g.dispatchEvent(new Event('change', {bubbles: true}));
  out.on = stage.classList.contains('gridon'); out.style = getComputedStyle(el).borderStyle;
  g.checked = false; g.dispatchEvent(new Event('change', {bubbles: true}));
  out.off = stage.classList.contains('gridon'); out.styleOff = getComputedStyle(el).borderStyle;
  g.checked = true; g.dispatchEvent(new Event('change', {bubbles: true})); return JSON.stringify(out); })()"""
CLEAN = """(() => { const b = document.getElementById('cleanPv'), snap = () => ({ser: serialize(), depth: undoStack.length}), before = snap(), out = {};
  const state = () => ({clean: stage.classList.contains('clean'), bg: getComputedStyle(stage).backgroundImage, band: getComputedStyle(document.getElementById('statusBand')).display,
    handles: [...stage.querySelectorAll('.handle')].map(h => getComputedStyle(h).display), pressed: b.getAttribute('aria-pressed')});
  out.off = state(); b.click(); out.on = state(); b.click(); out.again = state();
  out.same = JSON.stringify(snap()) === JSON.stringify(before); return JSON.stringify(out); })()"""
STATUS = """(() => { const s = document.getElementById('status'); return JSON.stringify({ok: s.classList.contains('ok'), text: s.textContent,
  err: s.style.color === 'rgb(255, 107, 107)'}); })()"""
OPEN = """(() => { try { dirty = false; } catch(e) {} return '{}'; })()"""
STORED = """(async () => JSON.stringify((await api('GET', '/api/panels/kitchen-esp/layout')).widgets))()"""
BODY = """(() => JSON.stringify(layoutBody().widgets))()"""


NARROW = """(() => { const p = document.querySelector('.palette').getBoundingClientRect(), st = document.getElementById('stage').getBoundingClientRect();
  const add = document.getElementById('addWidget').getBoundingClientRect();
  return JSON.stringify({pal: p.height, stage: st.top, scrolls: document.querySelector('.palette').scrollWidth > document.querySelector('.palette').clientWidth,
    addIn: add.right <= innerWidth + 1}); })()"""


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

        async def open_panel(name):
            await ev(OPEN)
            await call("Page.navigate", url=url.split("?")[0].rstrip("/") + "/panel-builder?panel=" + name)
            await asyncio.sleep(3)
            await ev(READY)

        async def press_save():
            b = await ev("JSON.stringify((() => { const r = document.getElementById('save').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })())")
            await click(*b)
            await asyncio.sleep(1)
            return await ev(STATUS)

        await call("Page.addScriptToEvaluateOnNewDocument", source="localStorage.setItem('help.tip', '1')")
        await call("Emulation.setDeviceMetricsOverride", width=1280, height=800, deviceScaleFactor=1, mobile=False)
        await call("Page.navigate", url=url)                                  # the dashboard keeps the token for the builder
        await asyncio.sleep(5)
        out["ref"] = await ev(SETUP)
        await open_panel("hall")
        out["header"] = await ev(HEADER)
        out["clicks"] = await ev(CLICKS)
        out["drop"] = await ev(DROP)
        out["knob"] = await ev(KNOB)
        out["allow"] = await ev(ALLOW)
        out["props"] = await ev(PROPS % json.dumps(["weather", "camera", "ac", "label", "voice"]))
        await open_panel("esp7")
        out["keys"] = await ev(KEYS)
        await open_panel("kitchen-esp")
        out["fixed"] = await ev(FIXED)
        out["clock"] = await ev(SELECT % "ck1")
        out["loaded"] = await ev(BODY)
        out["saved_old"] = await press_save()
        out["stored"] = await ev(STORED)
        await ev("(() => { usePages([]); return '{}'; })()")
        three = await ev(THREE)
        out["three"] = three
        out["frames"] = await ev(FRAMES)
        out["clean"] = await ev(CLEAN)
        x, y = three["at"]
        for t, px, py in (("mousePressed", x, y), ("mouseMoved", x + 40, y), ("mouseMoved", x + 60, y), ("mouseReleased", x + 60, y)):
            await call("Input.dispatchMouseEvent", type=t, x=px, y=py, button="left", buttons=0 if t == "mouseReleased" else 1, clickCount=1)
        await asyncio.sleep(0.5)
        out["moved"] = await ev(AFTER % three["id"])
        out["saved_new"] = await press_save()
        await ev("(() => { setStatus('x', true); return '{}'; })()")
        out["cleared"] = await ev(STATUS)
        await ev("(() => { layout[0].y = 0; render(); commit(); return '{}'; })()")   # above the status row: a Save with a warning
        out["warned"] = await press_save()
        await ev(OPEN)
        await call("Emulation.setDeviceMetricsOverride", width=360, height=740, deviceScaleFactor=2, mobile=True)
        await asyncio.sleep(1)
        out["narrow"] = await ev(NARROW)
    return out


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_the_builder_clarity_pass(monkeypatch, tmp_path):
    import ui_sweep
    house = tmp_path / "house"
    shutil.copytree(ROOT / "tests" / "fixtures", house, ignore=shutil.ignore_patterns(".git", "esphome", "voice", "*.db"))
    shutil.copytree(ROOT / "tests" / "ui_sweep_house", house, dirs_exist_ok=True)
    devs = json.loads((house / "mqtt_devices.json").read_text()) + [_tv("tv_one")]
    (house / "mqtt_devices.json").write_text(json.dumps(devs))
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    r = ui_sweep.sweep(house)
    h = r["header"]
    # the header: Size read-only with its reason on the same row, two rows, nothing new inside it, no page scrollbar
    assert h["why"] and h["roW"] and h["roH"] and h["dy"] <= 8 and h["why_title"], h
    assert h["header"] < 2 * h["save"] + 60 and not h["cleanIn"] and not h["tmIn"] and h["tmShown"] and h["clean"], h
    assert h["page"] <= h["inner"] + 1, h
    # the palette offers what the Type select offers; a click adds one widget of that type; Undo takes it away
    assert h["pal"] == h["opts"] and len(h["pal"]) >= 8 and "camera" not in h["pal"], h
    for c in r["clicks"]:
        assert c["add"] == 1 and c["type"] == c["t"] and c["ok"] and c["steps"] >= 1 and c["sel"] and c["back"], c
    assert [c["t"] for c in r["clicks"]] == h["pal"]
    assert "camera" in r["allow"]["pal"] and "voice" in r["allow"]["pal"], r["allow"]
    assert r["knob"]["pal"] == ["toggle", "dimmer", "climate"], r["knob"]
    d = r["drop"]                                                            # a drop: centred near the release point, one step
    assert d["wasAdded"] and d["back"] and d["steps"] == 1 and d["y"] >= d["top"], d
    assert abs(d["cx"] - d["px"]) <= d["step"] and abs(d["cy"] - d["py"]) <= d["step"] * 2, d
    # Properties show what a type draws
    p = r["props"]
    for t in ("weather", "camera"):
        assert not any(p[t][k] for k in ("ptext", "picon", "pfit", "pfontGrid", "palign", "pton", "ptoff", "bindTtl")), (t, p[t])
    assert not any(p["ac"][k] for k in ("picon", "pfit", "pfontGrid", "palign", "pton", "ptoff")), p["ac"]
    assert p["ac"]["ptext"] and p["ac"]["lbl"] == p["title"], p["ac"]
    assert all(p["label"][k] for k in ("ptext", "pfit", "psize", "ppad", "palign")), p["label"]
    assert p["voice"]["ptext"], p["voice"]
    c = r["clock"]
    assert not any(c[k] for k in ("ptext", "pton", "ptoff", "bindTtl", "picon")), c
    assert all(c[k] for k in ("pfit", "psize", "ppad", "palign")), c
    k = r["keys"]                                                            # the key list scrolls in its own box
    assert k["scroll"] > k["client"] and k["page"] <= k["inner"] + 1, k
    # a fixed-size panel: Size read-only with the reason; an unknown board is editable
    f = r["fixed"]
    assert f["esp"]["roW"] and f["esp"]["roH"] and f["esp"]["why"] and not f["esp"]["tm"], f
    assert not f["none"]["roW"] and not f["none"]["roH"] and not f["none"]["why"], f
    # handles on the selected widget only; a press on another one's corner moves it and does not resize it
    t3 = r["three"]
    assert t3["visible"] == 1 and t3["inSel"], t3
    mv = r["moved"]
    assert (mv["x"], mv["y"]) != (t3["x"], t3["y"]) and (mv["w"], mv["h"]) == (t3["w"], t3["h"]), (t3, mv)
    fr = r["frames"]
    assert fr["on"] and fr["style"] == "dotted" and not fr["off"], fr
    cl = r["clean"]
    assert cl["off"]["clean"] is False and cl["off"]["pressed"] == "false" and cl["off"]["bg"] != "none", cl
    assert cl["on"]["clean"] and cl["on"]["bg"] == "none" and cl["on"]["band"] == "none" and cl["on"]["pressed"] == "true", cl
    assert set(cl["on"]["handles"]) == {"none"} and cl["again"] == cl["off"] and cl["same"], cl
    # the success mark: a class, no font glyph; a Save with a warning is red without it
    assert r["saved_new"]["ok"] and not r["saved_new"]["err"], r["saved_new"]
    assert all(ord(ch) <= 0x7F or ord(ch) in ALLOWED for ch in r["saved_new"]["text"]), r["saved_new"]
    assert r["cleared"]["ok"] is False and r["cleared"]["err"] is True, r["cleared"]
    assert r["warned"]["ok"] is False and r["warned"]["err"] is True and "status" in r["warned"]["text"].lower(), r["warned"]
    # a phone: the palette is one short strip, the canvas starts in the upper part of the screen
    nr = r["narrow"]
    assert nr["pal"] <= 60 and nr["stage"] <= 500 and nr["scrolls"] and nr["addIn"], nr
    # an old layout loads as stored, and Save with no edit stores the same widgets
    assert r["loaded"] == r["ref"] and r["saved_old"]["ok"] and r["stored"] == r["ref"], (r["ref"], r["loaded"], r["stored"])
