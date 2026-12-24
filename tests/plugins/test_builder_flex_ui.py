"""The panel builder's flexibility pass: Shift+click and a lasso select several widgets, a group moves, is nudged,
deleted and duplicated in one Undo step each, align and distribute work relative to each other, mixed values show and
mass edit, guide lines snap (Alt and a toggle turn them off), copy and paste style keep each widget's binding, the
canvas zooms with correct hit-testing, and the test states change nothing that is saved. Fixtures only; real mouse
and touch input through the browser (skipped without Chrome)."""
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
HERE = ROOT / "plugins" / "devices" / "panels"


def _lab(i, x, y, w, h, **kw):
    return {"id": i, "type": "label", "x": x, "y": y, "w": w, "h": h, "text": i.upper() + " text", "font": "text", "align": "center",
            "fit": False, "size": 26 if i == "a" else 30, "pad": 8, **kw}


# a (40,80,100x50) b (200,120,80x60) c (400,60,120x40) d (600,300,100x50), a bound toggle t and a weather tile wx
FIX = [_lab("a", 40, 80, 100, 50, bg="#112233"), _lab("b", 200, 120, 80, 60), _lab("c", 400, 60, 120, 40), _lab("d", 600, 300, 100, 50),
       {"id": "t", "type": "toggle", "x": 40, "y": 350, "w": 175, "h": 90, "text": "Lamp", "font": "text", "align": "center", "bg": "#232a36",
        "state_topic": "home/lamp_1/power/state", "cmd_topic": "home/lamp_1/power/set", "cmd_on": "ON", "cmd_off": "OFF", "state_on": "ON", "fit": False, "size": 26, "pad": 8},
       {"id": "wx", "type": "weather", "x": 300, "y": 330, "w": 260, "h": 140, "bg": "#232a36", "mode": "auto", "pad": 0}]
OLD = {"hw": "waveshare7", "pages": [{"id": "p1", "name": "Main"}, {"id": "p2", "name": "Clock"}], "widgets": [
    {"id": "tg1", "type": "toggle", "page": "p1", "x": 40, "y": 60, "w": 175, "h": 90, "text": "Lamp", "icon": "bulb", "bg": "#232a36",
     "cmd_payload": "toggle", "fit": False, "size": 26, "pad": 8, "font": "text", "align": "center"},
    {"id": "wx1", "type": "weather", "page": "p1", "x": 300, "y": 60, "w": 440, "h": 330, "bg": "#232a36", "mode": "auto", "pad": 0},
    {"id": "ck1", "type": "clock", "page": "p2", "x": 0, "y": 80, "w": 800, "h": 200, "font": "clock", "align": "center", "fit": True, "pad": 10}]}
PUT = "const put = (name, body) => Home.api('/api/panels/' + name + '/layout', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});"
SETUP = """(async () => { %s
  await put('esp7', %s); await put('kitchen-esp', %s);
  await Home.api('/api/panels/builder-settings', {method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({snap_px: 10})});
  return JSON.stringify({esp: (await Home.api('/api/panels/esp7/layout')).widgets, old: (await Home.api('/api/panels/kitchen-esp/layout')).widgets}); })()""" % (
    PUT, json.dumps({"hw": "waveshare7", "widgets": FIX}), json.dumps(OLD))
# helpers inside the page: load a fixture, screen points of a widget, a state snapshot
HELP = """(() => { window.T40 = {
  fix: %s,
  load(ids){ layout = JSON.parse(JSON.stringify(T40.fix.filter(w => !ids || ids.includes(w.id)))); usePages([]); render(); selectWidget(null); resetHistory(); },
  el(id){ return stage.querySelector('.w[data-id="' + id + '"]'); },
  rect(id){ const r = T40.el(id).getBoundingClientRect(); return {x: r.left, y: r.top, w: r.width, h: r.height}; },
  rel(id){ const r = T40.rect(id), s = stage.getBoundingClientRect(); return {x: r.x - s.left, y: r.y - s.top, w: r.w, h: r.h}; },
  at(id, fx, fy){ const r = T40.rect(id); return [r.x + r.w * (fx === undefined ? .5 : fx), r.y + r.h * (fy === undefined ? .5 : fy)]; },
  W(id){ return layout.find(w => w.id === id); },
  geo(){ return Object.fromEntries(layout.map(w => [w.id, [w.x, w.y, w.w, w.h]])); },
  state(){ return {ids: selIds().sort(), sel, depth: undoStack.length, dirty, ser: serialize(), body: JSON.stringify(layoutBody().widgets)}; },
  key(k, o){ document.dispatchEvent(new KeyboardEvent('keydown', Object.assign({key: k, bubbles: true}, o || {}))); },
  fire(id, type){ const f = document.getElementById(id); f.dispatchEvent(new Event(type, {bubbles: true})); },
}; return '{}'; })()""" % json.dumps(FIX)
J = lambda js: "(() => JSON.stringify(%s))()" % js  # noqa: E731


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
            if r.get("exceptionDetails"):
                raise AssertionError(json.dumps(r["exceptionDetails"])[:600] + " IN " + expr[:200])
            return json.loads((r.get("result") or {}).get("value") or "{}")

        async def mouse(t, x, y, mod=0, down=False):
            await call("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left", buttons=1 if down else 0, clickCount=1, modifiers=mod)

        async def click(x, y, mod=0):
            await mouse("mousePressed", x, y, mod, True)
            await mouse("mouseReleased", x, y, mod)
            await ui_page.frames(call)

        async def drag(p0, p1, mod=0, hold=False, steps=6):
            await mouse("mousePressed", p0[0], p0[1], mod, True)
            for k in range(1, steps + 1):
                await mouse("mouseMoved", p0[0] + (p1[0] - p0[0]) * k / steps, p0[1] + (p1[1] - p0[1]) * k / steps, mod, True)
            if not hold:
                await mouse("mouseReleased", p1[0], p1[1], mod)
                await ui_page.frames(call)

        async def release(p, mod=0):
            await mouse("mouseReleased", p[0], p[1], mod)
            await ui_page.frames(call)

        async def committed():                                # the history takes a key or an input 400 ms later
            await ui_page.wait(call, "histTimer === null", "the history commit", timeout=10)

        async def open_panel(name, width=1280, height=900):
            await ev("(() => { try { dirty = false; } catch(e) {} return '{}'; })()")
            await call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=width < 700)
            await ui_page.goto(call, url.split("?")[0].rstrip("/") + "/panel-builder?panel=" + name, "BUILDER")
            await ev("(() => { sessionStorage.setItem('builder.narrow', 'ok'); narrowCheck(); return '{}'; })()")
            await ev(HELP)

        def pt(x, y):          # a panel point on the screen (the stage's rectangle, as the builder reads it)
            return ev(J("(() => { const r = stage.getBoundingClientRect(); return [r.left + %s * SCALE, r.top + %s * SCALE]; })()" % (x, y)))

        await ui_page.install(call)
        await call("Page.addScriptToEvaluateOnNewDocument", source="localStorage.setItem('help.tip', '1'); sessionStorage.setItem('builder.narrow', 'ok')")
        await call("Emulation.setDeviceMetricsOverride", width=1280, height=900, deviceScaleFactor=1, mobile=False)
        await ui_page.goto(call, url, "DASH")                                 # the dashboard keeps the token for the builder
        ref = await ev(SETUP)
        out["ref"] = ref
        await open_panel("esp7")
        await ev("(() => { document.getElementById('snapOn').checked = false; return '{}'; })()")   # off but where a part tests it
        out["cfg"] = await ev(J("BCFG"))

        # ---- Shift+click
        await ev("(() => { T40.load(); return '{}'; })()")
        s = {}
        await click(*await ev(J("T40.at('a')")))
        await click(*await ev(J("T40.at('c')")), mod=8)
        s["ac"] = await ev(J("(() => { const b = document.getElementById('selBox'), B = bbox(selection()); return {ids: selIds().sort(), prim: sel, cprim: T40.el('c').classList.contains('prim'), aprim: T40.el('a').classList.contains('prim'), "
                              "boxL: parseFloat(b.style.left) - B.x * SCALE, boxW: parseFloat(b.style.width) - (B.r - B.x) * SCALE, boxHidden: b.hidden, note: document.getElementById('multiNote').textContent, noteHidden: document.getElementById('multiNote').hidden}; })()"))
        await click(*await ev(J("T40.at('a')")), mod=8)
        s["c"] = await ev(J("({ids: selIds(), box: document.getElementById('selBox').hidden})"))
        await click(*await ev(J("T40.at('b')")))
        s["b"] = await ev(J("({ids: selIds()})"))
        out["shift"] = s

        # ---- lasso
        await ev("(() => { T40.load(); return '{}'; })()")
        L = {}
        await drag(await pt(20, 45), await pt(300, 200))
        L["ab"] = await ev(J("({ids: selIds().sort(), prim: sel, lasso: document.getElementById('lasso').hidden})"))
        await drag(await pt(580, 280), await pt(720, 370), mod=8)
        L["plus_d"] = await ev(J("({ids: selIds().sort(), prim: sel})"))
        await click(*await pt(20, 45))
        L["still"] = await ev(J("({ids: selIds()})"))
        await ev("(() => { document.getElementById('zoom100').click(); document.getElementById('stageView').scrollLeft = 40; return '{}'; })()")
        L["scrolled"] = await ev(J("({sl: document.getElementById('stageView').scrollLeft, scale: SCALE})"))
        await drag(await pt(60, 45), await pt(300, 200))
        L["ab100"] = await ev(J("({ids: selIds().sort(), prim: sel})"))
        await ev("(() => { document.getElementById('zoomFit').click(); return '{}'; })()")
        out["lasso"] = L

        # ---- touch pans the canvas and never lassos
        tc = {}
        await call("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=2)
        for width in (1280, 360):
            await open_panel("esp7", width=width, height=900 if width == 1280 else 740)
            await ev("(() => { T40.load(); document.getElementById('zoom100').click(); selectWidget('a'); return '{}'; })()")
            p = await pt(150, 230)
            before = await ev(J("({sl: document.getElementById('stageView').scrollLeft, ids: selIds()})"))
            await call("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": p[0], "y": p[1]}])
            for k in range(1, 8):
                await call("Input.dispatchTouchEvent", type="touchMove", touchPoints=[{"x": p[0] - 15 * k, "y": p[1]}])
            await call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
            await asyncio.sleep(0.6)  # fixed wait: the pan must draw no lasso and keep the selection
            after = await ev(J("({sl: document.getElementById('stageView').scrollLeft, ids: selIds(), lasso: !!document.getElementById('lasso') && !document.getElementById('lasso').hidden})"))
            await ev("(() => { document.getElementById('stageView').scrollLeft = 0; return '{}'; })()")
            p = await pt(150, 230)
            await call("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": p[0], "y": p[1]}])
            await call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
            await ui_page.wait(call, "!selIds().length", "the selection cleared by the tap", timeout=5, soft=True)
            tc[str(width)] = {"before": before, "after": after, "tap": await ev(J("({ids: selIds()})"))}
        await call("Emulation.setTouchEmulationEnabled", enabled=False)
        out["touch"] = tc
        await open_panel("esp7")
        await ev("(() => { document.getElementById('snapOn').checked = false; return '{}'; })()")

        # ---- group drag: both move, each on its own node, one step; Undo restores both and keeps the group
        await ev("(() => { T40.load(); selectMany(['a', 'b'], 'b'); return '{}'; })()")
        g = {"before": await ev(J("({geo: T40.geo(), b: T40.rel('b'), a: T40.rel('a'), depth: undoStack.length, scale: SCALE})"))}
        pa = await ev(J("T40.at('a')"))
        await drag(pa, [pa[0] + 50, pa[1] + 30], hold=True)
        g["during"] = await ev(J("({geo: T40.geo(), b: T40.rel('b'), a: T40.rel('a'), note: document.getElementById('multiNote').hidden})"))
        await release([pa[0] + 50, pa[1] + 30])
        g["after"] = await ev(J("({geo: T40.geo(), b: T40.rel('b'), a: T40.rel('a'), depth: undoStack.length, ids: selIds().sort(), note: document.getElementById('multiNote').hidden})"))
        await ev("(() => { undo(); return '{}'; })()")
        g["undo"] = await ev(J("({geo: T40.geo(), ids: selIds().sort()})"))
        out["group"] = g

        # ---- group nudge, delete, duplicate
        k = {}
        await ev("(() => { T40.load(); selectMany(['a', 'b'], 'b'); T40.key('ArrowDown'); return '{}'; })()")
        await committed()
        k["down"] = await ev(J("({geo: T40.geo(), depth: undoStack.length})"))
        await ev("(() => { T40.load(); T40.W('a').y = 36; T40.W('b').y = 60; render(); resetHistory(); selectMany(['a', 'b'], 'b'); T40.key('ArrowUp'); return '{}'; })()")
        await committed()
        k["up"] = await ev(J("({geo: T40.geo(), depth: undoStack.length})"))
        await ev("(() => { T40.load(); selectMany(['a', 'b'], 'b'); document.getElementById('del').click(); return '{}'; })()")
        k["del"] = await ev(J("({n: layout.length, ids: layout.map(w => w.id), depth: undoStack.length})"))
        await ev("(() => { undo(); return '{}'; })()")
        k["undel"] = await ev(J("({n: layout.length})"))
        await ev("(() => { T40.load(); selectMany(['a', 'b'], 'b'); T40.key('d', {ctrlKey: true}); return '{}'; })()")
        k["dup"] = await ev(J("({n: layout.length, depth: undoStack.length, ids: selIds().length, clones: layout.slice(6).map(w => [w.x, w.y]), sel: selIds().every(i => layout.findIndex(w => w.id === i) >= 6)})"))
        out["keys"] = k

        # ---- align and distribute: the fixture each time, one step each
        al = {}
        for name, btn in (("l", "alL"), ("r", "alR"), ("c", "alC"), ("t", "alT"), ("b", "alB"), ("m", "alM"), ("sw", "alSW"), ("sh", "alSH"), ("dh", "alDH"), ("dv", "alDV")):
            await ev("(() => { T40.load(); selectMany(['a', 'b', 'c'], 'c'); document.getElementById('%s').click(); return '{}'; })()" % btn)
            al[name] = await ev(J("({geo: T40.geo(), depth: undoStack.length})"))
        await ev("(() => { T40.load(); selectMany(['a', 'b'], 'b'); return '{}'; })()")
        al["two"] = await ev(J("({dh: document.getElementById('alDH').disabled, dv: document.getElementById('alDV').disabled, sw: document.getElementById('alSW').disabled, title: document.getElementById('alL').title})"))
        await ev("(() => { T40.load(); selectWidget('a'); return '{}'; })()")
        al["one_title"] = await ev(J("({title: document.getElementById('alL').title, sw: document.getElementById('alSW').disabled})"))
        await ev("(() => { document.getElementById('alL').click(); return '{}'; })()")
        al["one"] = await ev(J("({x: T40.W('a').x})"))
        out["align"] = al

        # ---- mass edit with a mixed state
        me = {}
        await ev("(() => { T40.load(); selectMany(['a', 'b'], 'b'); return '{}'; })()")
        me["mixed"] = await ev(J("({size: document.getElementById('psize').value, sizeCls: document.getElementById('psize').classList.contains('mixed'), ph: document.getElementById('psize').placeholder, "
                                 "bg: document.getElementById('pbg').closest('.cpair').classList.contains('mixed'), fg: document.getElementById('pfg').closest('.cpair').classList.contains('mixed'), "
                                 "w: document.getElementById('pw').classList.contains('mixed'), h: document.getElementById('ph').classList.contains('mixed'), "
                                 "type: !!document.getElementById('ptype').closest('.fld').offsetParent, text: !!document.getElementById('ptext').closest('.fld').offsetParent, bind: !!document.getElementById('bindTtl').offsetParent, "
                                 "note: document.getElementById('multiNote').textContent, noteShown: !!document.getElementById('multiNote').offsetParent, mixedWord: T('mixed')})"))
        await ev("(() => { document.getElementById('psize').value = 20; T40.fire('psize', 'input'); return '{}'; })()")
        await committed()
        me["size20"] = await ev(J("({a: T40.W('a').size, b: T40.W('b').size, depth: undoStack.length})"))
        await ev("(() => { T40.load(); selectMany(['a', 'b', 'wx'], 'b'); document.getElementById('psize').value = 22; T40.fire('psize', 'input'); return '{}'; })()")
        await committed()
        me["with_wx"] = await ev(J("({a: T40.W('a').size, wx: 'size' in T40.W('wx')})"))
        await ev("(() => { T40.load(); selectMany(['a', 'b'], 'b'); document.getElementById('px').value = 100; T40.fire('px', 'input'); T40.fire('px', 'change'); return '{}'; })()")
        await committed()
        me["x100"] = await ev(J("({geo: T40.geo(), left: bbox(selection()).x})"))
        await ev("(() => { T40.load(); selectMany(['a', 'b'], 'b'); document.getElementById('ph').value = 470; T40.fire('ph', 'input'); T40.fire('ph', 'change'); return '{}'; })()")
        await committed()
        me["h470"] = await ev(J("({geo: T40.geo(), top: statusTop(), curH})"))
        await ev("(() => { T40.load(); selectMany(['a', 'b'], 'b'); return '{}'; })()")
        pa = await ev(J("T40.at('a')"))
        await drag(pa, [pa[0] + 40, pa[1] + 20])
        me["after_drag"] = await ev(J("({noteShown: !!document.getElementById('multiNote').offsetParent})"))
        pa = await ev(J("T40.at('a')"))
        await click(*pa)
        me["collapsed"] = await ev(J("({ids: selIds(), multi: document.getElementById('props').classList.contains('multi'), type: !!document.getElementById('ptype').closest('.fld').offsetParent, "
                                     "text: !!document.getElementById('ptext').closest('.fld').offsetParent, note: document.getElementById('multiNote').hidden})"))
        out["mass"] = me

        # ---- snap guides (the setting is 10; grid step 5 with the grid off)
        sn = {}
        await ev("(() => { const g = document.getElementById('gridOn'); g.checked = false; T40.fire('gridOn', 'change'); document.getElementById('snapOn').checked = true; T40.load(); return '{}'; })()")
        sn["tol"] = await ev(J("({snap: BCFG.snap_px, scale: SCALE, tol: BCFG.snap_px / SCALE})"))
        tol = sn["tol"]["tol"]
        scale = sn["tol"]["scale"]

        async def move_b(dx_panel, mod=0, dy_panel=0, hold=False):
            await ev("(() => { T40.load(); return '{}'; })()")
            pb = await ev(J("T40.at('b', .5, .5)"))
            await drag(pb, [pb[0] + dx_panel * scale, pb[1] + dy_panel * scale], mod=mod, hold=hold)
            return pb, [pb[0] + dx_panel * scale, pb[1] + dy_panel * scale]

        gx = "({x: T40.W('b').x, gx: !document.getElementById('guideX').hidden, left: parseFloat(document.getElementById('guideX').style.left), scale: SCALE})"
        _, p1 = await move_b(-57, hold=True)               # b's left edge 3 px right of a's right edge (140)
        sn["edge_during"] = await ev(J(gx))
        await release(p1)
        sn["edge"] = await ev(J(gx))
        _, p1 = await move_b(-57, mod=1, hold=True)
        sn["alt_during"] = await ev(J(gx))
        await release(p1, mod=1)
        sn["alt"] = await ev(J(gx))
        await ev("(() => { document.getElementById('snapOn').checked = false; return '{}'; })()")
        await move_b(-57)
        sn["off"] = await ev(J(gx))
        await ev("(() => { document.getElementById('snapOn').checked = true; return '{}'; })()")
        _, p1 = await move_b(round(-60 + tol + 4), hold=True)    # farther than the distance from every edge and centre
        sn["far_during"] = await ev(J(gx))
        await release(p1)
        sn["far"] = await ev(J(gx))
        await ev("(() => { document.getElementById('gridOn').checked = true; document.getElementById('gridStep').value = 7; return '{}'; })()")
        await move_b(-150)                                  # centre to centre with a (90): the grid alone gives 49
        sn["centre"] = await ev(J("({x: T40.W('b').x})"))
        await ev("(() => { document.getElementById('gridOn').checked = false; T40.fire('gridOn', 'change'); T40.load(); selectWidget('b'); return '{}'; })()")
        hb = await ev(J("(() => { const r = stage.querySelector('.w[data-id=\"b\"] .handle').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()"))
        await drag(hb, [hb[0] + 123 * scale, hb[1]])
        sn["resize"] = await ev(J("({w: T40.W('b').w, right: T40.W('b').x + T40.W('b').w})"))
        await ev("(() => { T40.load(); selectMany(['a', 'b'], 'b'); return '{}'; })()")
        pa = await ev(J("T40.at('a')"))
        await drag(pa, [pa[0] + 117 * scale, pa[1]])
        sn["group"] = await ev(J("({geo: T40.geo()})"))
        await ev("(() => { document.getElementById('gridOn').checked = true; T40.fire('gridOn', 'change'); return '{}'; })()")
        out["snap"] = sn

        # ---- copy and paste style
        cs = {}
        await ev("(() => { T40.load(); Object.assign(T40.W('a'), {bg: '#112233', fg: '#ffeeaa', accent: '#445566', font: 'text', size: 30, fit: false, pad: 4, align: 'left', state_topic: 'home/state/lamp_x/state'}); "
                 "T40.W('b').cmd_topic = 'home/cmd/lamp_y/state'; render(); selectWidget('a'); T40.key('c', {ctrlKey: true, altKey: true, code: 'KeyC'}); return '{}'; })()")
        cs["pasteOn"] = await ev(J("({dis: document.getElementById('pasteStyle').disabled, clip: styleClip && Object.keys(styleClip.keys).sort()})"))
        await ev("(() => { window.__before = JSON.stringify(['b', 'c'].map(i => { const w = Object.assign({}, T40.W(i)); for(const k of ['bg', 'fg', 'accent', 'font', 'size', 'fit', 'pad', 'align']) delete w[k]; return w; })); "
                 "selectMany(['b', 'c'], 'c'); resetHistory(); T40.key('\\u043c', {ctrlKey: true, altKey: true, code: 'KeyV'}); return '{}'; })()")  # i18n: a Russian key
        cs["pasted"] = await ev(J("({same: ['b', 'c'].map(i => ['bg', 'fg', 'accent', 'font', 'size', 'fit', 'pad', 'align'].every(k => T40.W(i)[k] === T40.W('a')[k])), "
                                  "keep: JSON.stringify(['b', 'c'].map(i => { const w = Object.assign({}, T40.W(i)); for(const k of ['bg', 'fg', 'accent', 'font', 'size', 'fit', 'pad', 'align']) delete w[k]; return w; })) === window.__before, "
                                  "depth: undoStack.length, bcmd: T40.W('b').cmd_topic})"))
        await ev("(() => { selectWidget('wx'); resetHistory(); selectMany(['wx', 'd'], 'wx'); T40.key('v', {ctrlKey: true, altKey: true, code: 'KeyV'}); return '{}'; })()")
        cs["wx"] = await ev(J("({keys: Object.keys(T40.W('wx')).filter(k => ['font', 'size', 'fit', 'pad', 'align'].includes(k)), pad: T40.W('wx').pad, bg: T40.W('wx').bg, d: T40.W('d').size})"))
        out["style"] = cs

        # ---- zoom: scale, scrolling, hit-testing at every zoom
        zm = {}
        await ev("(() => { T40.load(); return '{}'; })()")
        base = await ev(J("T40.state()"))
        for name, btn in (("z50", "zoom50"), ("z100", "zoom100"), ("fit", "zoomFit")):
            await ev("(() => { document.getElementById('%s').click(); selectWidget(null); T40.el('b').scrollIntoView({block: 'center', inline: 'center'}); return '{}'; })()" % btn)
            await ui_page.frames(call)
            r = await ev(J("({scale: SCALE, fit: fitScale(), stageW: stage.getBoundingClientRect().width, scrolls: document.getElementById('stageView').scrollWidth > document.getElementById('stageView').clientWidth + 1, "
                           "scrollsY: document.getElementById('stageView').scrollHeight > document.getElementById('stageView').clientHeight + 1, bottom: stage.getBoundingClientRect().bottom, inner: innerHeight, "
                           "pressed: ['zoom50', 'zoom100', 'zoomFit'].map(i => document.getElementById(i).getAttribute('aria-pressed')), pct: document.getElementById('zoomPct').textContent})"))
            await click(*await ev(J("T40.at('b')")))
            r["hit"] = await ev(J("(() => { const p = T40.at('b'), e = document.elementFromPoint(p[0], p[1]); return {sel: sel, el: e && e.closest('.w') && e.closest('.w').dataset.id}; })()"))
            zm[name] = r
        await ev("(() => { document.getElementById('zoom100').click(); selectWidget(null); T40.el('b').scrollIntoView({block: 'center', inline: 'center'}); return '{}'; })()")
        await ui_page.frames(call)
        s0 = (await ev(J("({scale: SCALE})")))["scale"]
        c = await ev(J("T40.at('b')"))
        await call("Input.dispatchMouseEvent", type="mouseWheel", x=c[0], y=c[1], deltaX=0, deltaY=-100, modifiers=2)
        await ui_page.wait(call, f"SCALE !== {s0}", "the zoom by the wheel", timeout=5, soft=True)
        await ui_page.frames(call)
        zm["wheel"] = await ev(J("({scale: SCALE, mode: zoomMode, pointKept: Math.abs(T40.at('b')[0] - %s) < 12})" % c[0]))
        zm["wheel"]["from"] = s0
        zm["same"] = (await ev(J("T40.state()")))["ser"] == base["ser"]
        await ev("(() => { document.getElementById('zoomFit').click(); return '{}'; })()")
        out["zoom"] = zm

        # ---- test states change nothing that is saved
        ts = {}
        await open_panel("esp7")
        ts["ref"] = await ev(J("T40.state()"))
        ts["live"] = await ev(J("({t: T40.el('t').classList.contains('sel-on'), a: T40.el('a').querySelector('.lbl').textContent, tDev: T40.el('t').classList.contains('dev-off')})"))
        for st in ("on", "off", "offline", "long"):
            await ev("(() => { const s = document.getElementById('testState'); s.value = '%s'; T40.fire('testState', 'change'); return '{}'; })()" % st)
            await ui_page.frames(call)
            ts[st] = await ev(J("({st: T40.state(), t: T40.el('t').classList.contains('sel-on'), tDev: T40.el('t').classList.contains('dev-off'), aDev: T40.el('a').classList.contains('dev-off'), "
                                "a: T40.el('a').querySelector('.lbl').textContent})"))
        await ev("(() => { const s = document.getElementById('testState'); s.value = ''; T40.fire('testState', 'change'); return '{}'; })()")
        ts["back"] = await ev(J("({st: T40.state(), a: T40.el('a').querySelector('.lbl').textContent})"))
        await ev("(() => { const s = document.getElementById('testState'); s.value = 'long'; T40.fire('testState', 'change'); return '{}'; })()")
        await ev("(async () => { await document.getElementById('save').onclick(); return '{}'; })()")
        await ui_page.settled(call)
        ts["saved"] = await ev("(async () => JSON.stringify((await api('GET', '/api/panels/esp7/layout')).widgets))()")
        out["states"] = ts

        # ---- an old layout: all of it, then back; Save with no edit stores the same
        await open_panel("kitchen-esp")
        ol = {"loaded": await ev(J("layoutBody().widgets"))}
        await drag(await pt(5, 40), await pt(795, 475))
        ol["lasso"] = await ev(J("({ids: selIds().sort()})"))
        await ev("(() => { document.getElementById('zoom50').click(); const s = document.getElementById('testState'); s.value = 'long'; T40.fire('testState', 'change'); document.getElementById('snapOn').checked = false; "
                 "s.value = ''; T40.fire('testState', 'change'); document.getElementById('zoomFit').click(); selectWidget(null); return '{}'; })()")
        ol["body"] = await ev(J("layoutBody().widgets"))
        ol["depth"] = await ev(J("({depth: undoStack.length, dirty})"))
        await ev("(async () => { await document.getElementById('save').onclick(); return '{}'; })()")
        await ui_page.settled(call)
        ol["stored"] = await ev("(async () => JSON.stringify((await api('GET', '/api/panels/kitchen-esp/layout')).widgets))()")
        out["old"] = ol
    return out


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_the_builder_flexibility_pass(monkeypatch, tmp_path):
    import ui_sweep
    house = tmp_path / "house"
    shutil.copytree(ROOT / "tests" / "fixtures", house, ignore=shutil.ignore_patterns(".git", "esphome", "voice", "*.db"))
    shutil.copytree(ROOT / "tests" / "ui_sweep_house", house, dirs_exist_ok=True)
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    r = ui_sweep.sweep(house)
    assert r["cfg"]["snap_px"] == 10, r["cfg"]
    # Shift+click: a then c -> both, c is the primary with the thick frame; Shift on a takes it out; a plain click picks one
    s = r["shift"]
    assert s["ac"]["ids"] == ["a", "c"] and s["ac"]["prim"] == "c" and s["ac"]["cprim"] and not s["ac"]["aprim"], s
    assert abs(s["ac"]["boxL"]) < 1 and abs(s["ac"]["boxW"]) < 1 and not s["ac"]["boxHidden"], s
    assert "2" in s["ac"]["note"] and "C text" in s["ac"]["note"] and not s["ac"]["noteHidden"], s
    assert s["c"]["ids"] == ["c"] and s["c"]["box"] and s["b"]["ids"] == ["b"], s
    # the lasso: the front-most hit is the primary; Shift adds and keeps it; a still click clears; a scrolled view picks the same
    lo = r["lasso"]
    assert lo["ab"]["ids"] == ["a", "b"] and lo["ab"]["prim"] == "b" and lo["ab"]["lasso"], lo
    assert lo["plus_d"]["ids"] == ["a", "b", "d"] and lo["plus_d"]["prim"] == "b", lo
    assert lo["still"]["ids"] == [], lo
    assert lo["scrolled"]["scale"] == 1 and lo["scrolled"]["sl"] > 0, lo
    assert lo["ab100"]["ids"] == ["a", "b"] and lo["ab100"]["prim"] == "b", lo
    # a finger pans the canvas and never lassos; a tap on the empty canvas clears the selection
    for width, t in r["touch"].items():
        assert t["after"]["sl"] > t["before"]["sl"] and t["after"]["ids"] == ["a"] and not t["after"]["lasso"], (width, t)
        assert t["tap"]["ids"] == [], (width, t)
    # a group drag: both move by the same panel step, each on its own node, one Undo step; Undo keeps the group
    g = r["group"]
    sc = g["before"]["scale"]
    da = [g["after"]["geo"]["a"][i] - g["before"]["geo"]["a"][i] for i in (0, 1)]
    db = [g["after"]["geo"]["b"][i] - g["before"]["geo"]["b"][i] for i in (0, 1)]
    assert da == db and da != [0, 0], g
    for part in ("during", "after"):
        for i in "ab":
            dom = [g[part][i]["x"] - g["before"][i]["x"], g[part][i]["y"] - g["before"][i]["y"]]
            geo = [g[part]["geo"][i][0] - g["before"]["geo"][i][0], g[part]["geo"][i][1] - g["before"]["geo"][i][1]]
            assert all(abs(dom[k] - geo[k] * sc) < 1.5 for k in (0, 1)) and dom != [0, 0], (part, i, dom, geo, sc)
    assert g["after"]["depth"] == g["before"]["depth"] + 1 and g["after"]["ids"] == ["a", "b"], g
    assert g["during"]["note"] is False and g["after"]["note"] is False, g
    assert g["undo"]["geo"] == g["before"]["geo"] and g["undo"]["ids"] == ["a", "b"], g
    # nudge, delete, duplicate
    k = r["keys"]
    assert k["down"]["geo"]["a"][1] == 81 and k["down"]["geo"]["b"][1] == 121 and k["down"]["depth"] == 1, k
    assert k["up"]["geo"]["a"][1] == 36 and k["up"]["geo"]["b"][1] == 60 and k["up"]["depth"] == 0, k
    assert k["del"]["n"] == 4 and "a" not in k["del"]["ids"] and k["del"]["depth"] == 1 and k["undel"]["n"] == 6, k
    assert k["dup"]["n"] == 8 and k["dup"]["depth"] == 1 and k["dup"]["ids"] == 2 and k["dup"]["sel"], k
    assert k["dup"]["clones"] == [[50, 90], [210, 130]], k
    # align and distribute on a b c with c primary (a 40,80,100x50; b 200,120,80x60; c 400,60,120x40)
    al = r["align"]
    for name, want in {"l": {"a": 40, "b": 40, "c": 40}, "r": {"a": 420, "b": 440, "c": 400}, "c": {"a": 230, "b": 240, "c": 220},
                       "dh": {"a": 40, "b": 230, "c": 400}}.items():
        assert {i: al[name]["geo"][i][0] for i in "abc"} == want and al[name]["depth"] == 1, (name, al[name])
    for name, want in {"t": {"a": 60, "b": 60, "c": 60}, "b": {"a": 130, "b": 120, "c": 140}, "m": {"a": 95, "b": 90, "c": 100},
                       "dv": {"c": 60, "a": 85, "b": 120}}.items():
        assert {i: al[name]["geo"][i][1] for i in want} == want and al[name]["depth"] == 1, (name, al[name])
    assert {i: al["sw"]["geo"][i][2] for i in "abc"} == {"a": 120, "b": 120, "c": 120} and al["sw"]["depth"] == 1, al["sw"]
    assert {i: al["sh"]["geo"][i][3] for i in "abc"} == {"a": 40, "b": 40, "c": 40} and al["sh"]["depth"] == 1, al["sh"]
    assert al["two"]["dh"] and al["two"]["dv"] and not al["two"]["sw"] and al["two"]["title"] != al["one_title"]["title"], al
    assert al["one_title"]["sw"] and al["one"]["x"] == 0, al
    # mass edit: mixed values, one field one step, the primary's note, single-only rows hidden and back after a click
    m = r["mass"]
    x = m["mixed"]
    assert x["size"] == "" and x["sizeCls"] and x["ph"] == x["mixedWord"] and x["bg"] and x["w"] and x["h"], x
    assert not x["type"] and not x["text"] and not x["bind"] and x["noteShown"] and "2" in x["note"] and "B text" in x["note"], x
    assert m["size20"] == {"a": 20, "b": 20, "depth": 1}, m
    assert m["with_wx"] == {"a": 22, "wx": False}, m
    assert m["x100"]["left"] == 100 and m["x100"]["geo"]["a"][2] == 100 and m["x100"]["geo"]["b"][2] == 80, m
    assert all(v[1] + v[3] <= 480 and v[1] >= 36 for i, v in m["h470"]["geo"].items() if i in "ab"), m
    assert m["after_drag"]["noteShown"], m
    cl = m["collapsed"]
    assert cl["ids"] == ["a"] and not cl["multi"] and cl["type"] and cl["text"] and cl["note"], cl
    # snap guides within the setting (10 screen px), Alt and the toggle turn them off, resize and a group snap too
    sn = r["snap"]
    assert sn["edge_during"]["gx"] and abs(sn["edge_during"]["left"] - 140 * sn["edge_during"]["scale"]) < 1.5, sn
    assert sn["edge"]["x"] == 140 and not sn["edge"]["gx"], sn
    assert sn["alt_during"]["x"] == 145 and not sn["alt_during"]["gx"] and sn["alt"]["x"] == 145, sn
    assert sn["off"]["x"] == 145, sn
    assert not sn["far_during"]["gx"] and abs(sn["far"]["x"] - 140) > sn["tol"]["tol"], sn
    assert sn["centre"]["x"] == 50, sn
    assert sn["resize"] == {"w": 200, "right": 400}, sn
    assert sn["group"]["geo"]["a"][0] == 160 and sn["group"]["geo"]["b"][0] + 80 == 400, sn
    # copy and paste style: 8 keys, bindings and geometry stay, one step, the ru layout key works, a weather tile keeps its own font keys
    cs = r["style"]
    assert not cs["pasteOn"]["dis"] and cs["pasteOn"]["clip"] == sorted(["bg", "fg", "accent", "font", "size", "fit", "pad", "align"]), cs
    assert cs["pasted"]["same"] == [True, True] and cs["pasted"]["keep"] and cs["pasted"]["depth"] == 1 and cs["pasted"]["bcmd"] == "home/cmd/lamp_y/state", cs
    assert cs["wx"]["keys"] == ["pad"] and cs["wx"]["bg"] == "#112233" and cs["wx"]["pad"] == 0, cs
    # zoom: the scale, the scroll, the Fit scale, Ctrl+wheel, and a click lands on the widget at every zoom
    z = r["zoom"]
    assert z["z50"]["scale"] == 0.5 and abs(z["z50"]["stageW"] - 400) < 1 and z["z50"]["pressed"] == ["true", "false", "false"], z["z50"]
    assert z["z100"]["scale"] == 1 and z["z100"]["scrolls"] and z["z100"]["pressed"] == ["false", "true", "false"], z["z100"]
    assert z["fit"]["scale"] == z["fit"]["fit"] and not z["fit"]["scrolls"] and not z["fit"]["scrollsY"] and z["fit"]["bottom"] <= z["fit"]["inner"], z["fit"]
    for name in ("z50", "z100", "fit"):
        assert z[name]["hit"] == {"sel": "b", "el": "b"}, (name, z[name])
    assert abs(z["wheel"]["scale"] - z["wheel"]["from"] * 1.1) < 1e-6 and z["wheel"]["pointKept"], z["wheel"]
    assert z["same"], z
    # test states: nothing saved changes, the canvas shows each state
    ts = r["states"]
    for st in ("on", "off", "offline", "long"):
        for key in ("ser", "body", "depth", "dirty"):
            assert ts[st]["st"][key] == ts["ref"][key], (st, key)
    assert ts["on"]["t"] and not ts["off"]["t"] and ts["offline"]["tDev"] and not ts["offline"]["aDev"], ts
    assert len(ts["long"]["a"]) > len(ts["live"]["a"]) and ts["back"]["a"] == ts["live"]["a"], ts
    assert ts["back"]["st"] == ts["ref"], ts
    assert ts["saved"] == r["ref"]["esp"], ts["saved"]
    # an old layout loads as stored; lasso, zoom, a test state and the snap toggle change nothing; Save stores the same
    o = r["old"]
    assert o["lasso"]["ids"] == ["tg1", "wx1"] and o["body"] == o["loaded"] and o["depth"] == {"depth": 0, "dirty": False}, o
    assert o["loaded"] == r["ref"]["old"] and o["stored"] == r["ref"]["old"], o


def test_new_texts_have_russian():
    ru = json.loads((HERE / "i18n.json").read_text(encoding="utf-8"))["ru"]
    src = (HERE / "static" / "builder.html").read_text(encoding="utf-8")
    for key in ("Snap guides", "Zoom", "Fit", "Test state", "Live values", "All on", "All off", "Offline", "Long text", "Living room by the window",
                "{0} selected, size from \"{1}\"", "mixed", "Values differ", "Align left edges", "Align horizontal centres", "Align right edges",
                "Align top edges", "Align vertical centres", "Align bottom edges", "Style copied from \"{0}\"", "Style pasted to {0} widgets",
                "Copy style (Ctrl+Alt+C)", "Paste style (Ctrl+Alt+V)", "Same width as the primary (the one with the thick frame)",
                "Same height as the primary (the one with the thick frame)", "Equal horizontal gaps (3 or more)", "Equal vertical gaps (3 or more)",
                "Shift+click, or drag on an empty spot: select several", "Alt while dragging: no snapping", "Ctrl+wheel: zoom",
                "Ctrl+Alt+C / Ctrl+Alt+V: copy and paste style", "Snap distance", "Builder settings",
                "Only on the canvas: not saved and not sent to the panel",
                "Snap to the edges and centres of other widgets while dragging; hold Alt to drag freely"):
        assert ru.get(key), key
        assert key in src, key
    assert "\u00ab" in ru['{0} selected, size from "{1}"']
