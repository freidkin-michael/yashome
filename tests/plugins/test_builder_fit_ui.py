"""The builder canvas and the panel view draw a widget's text, icon and caption at the boxes of the server's content fit plan
when the panel's fit is on (ESP 800x480 and 480x320, Android tab and phone, the view and the ESP preview, the Panels page
cards: the page's one switch and the builder's tunables), the same boxes as the engine; with it off, or on a legacy panel,
both draw as before. The builder's toggle, its
Undo and its Save. Fixtures only (the ui_sweep house); skipped without Chrome."""
import asyncio
import json
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
HERE = ROOT / "plugins" / "devices" / "panels"
sys.path.insert(0, str(HERE / "firmware"))
import fit_engine as fit  # noqa: E402
import gen  # noqa: E402
import ui_page  # noqa: E402

CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
DATE = gen.sample_text({"type": "date"})
DEG_C = chr(0xB0) + "C"   # the degree sign
LONG60 = "Kitchen ceiling light over the island and the long dining ta"
LONG_SUFFIX = " Living room by the window"
LONG_TYPES = ("label", "toggle", "button", "dimmer", "sensor", "voice")
TOL = 1.01        # px of the panel: a rect is rounded by the browser


def _w(i, t, w, h, **kw):
    return {"id": i, "type": t, "x": 10, "y": 40, "w": w, "h": h, "font": "text", "align": "center", **kw}


# every widget type with a plan and every one without; with and without icon; caption kept and dropped
PLANNED = [
    _w("t1", "label", 200, 54, text="TV", fit=True),
    _w("t2", "label", 200, 54, text=LONG60, fit=True),
    _w("t3", "label", 200, 54, text="   ", fit=True),                  # blank: no plan, drawn as before
    _w("g1", "toggle", 175, 90, text="Living room ceiling light", fit=False, size=26),
    _w("g2", "toggle", 175, 90, text="Lamp", fit=True, icon="bulb"),   # icon over the text
    _w("g3", "toggle", 220, 54, text="Lamp", fit=True, icon="bulb"),   # icon left of the text
    _w("b1", "button", 175, 90, text="Scene", fit=True),
    _w("m1", "dimmer", 220, 54, text="Kitchen", fit=True),
    _w("m2", "dimmer", 116, 90, text="Living room ceiling", fit=True),         # B: the value under the name
    _w("m3", "dimmer", 60, 30, text="Living room ceiling light", fit=True),    # C: the value alone
    _w("m4", "dimmer", 175, 90, text="Kitchen", fit=True, icon="bulb"),
    _w("s1", "sensor", 220, 54, text="Kitchen", fit=True, suffix=DEG_C),
    _w("s2", "sensor", 240, 160, text="Temp", fit=True, suffix=DEG_C, icon="thermo"),
    _w("s3", "sensor", 80, 40, text="Temp", fit=True, suffix=DEG_C, icon="thermo"),
    _w("s4", "sensor", 220, 54, text="Door", fit=True, text_on="open", text_off="closed"),
    _w("c1", "clock", 400, 120, fit=True, font="big"),
    _w("d1", "date", 300, 54, fit=True),
]
ANDROID_ICON = [_w("t4", "label", 200, 90, text="TV", fit=True, icon="tv"),
                _w("d2", "date", 300, 90, fit=True, icon="drop")]          # an icon on Android only
NONE = [{"id": "wx", "type": "weather", "x": 10, "y": 300, "w": 300, "h": 160},
        {"id": "rm", "type": "remote", "x": 320, "y": 300, "w": 200, "h": 160, "text": "TV", "buttons": [{"id": "p1", "label": "Power"}]},
        {"id": "vo", "type": "voice", "x": 530, "y": 300, "w": 120, "h": 60, "text": "Voice"}]
ESP_WS = PLANNED + NONE
ANDROID_WS = PLANNED + ANDROID_ICON + NONE

PUT = "const put = (name, body) => Home.api('/api/panels/' + name + '/layout', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});"
SETUP = """(async () => { %s
  const J = (m, u, b) => Home.api(u, {method: m, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)});
  await J('POST', '/api/rooms', {name: 'Salon', devices: ['relay_1', 'lamp_1', 'relay_2', 'sensor_1']});
  const out = {};
  const tryPut = async (n, b) => { try { await put(n, b); out[n] = 'ok'; } catch(e) { out[n] = String(e.message || e); } };
  await tryPut('esp7', {hw: 'waveshare7', w: 800, h: 480, widgets: []});
  await tryPut('onx', {hw: 'onx35', w: 480, h: 320, widgets: []});
  await tryPut('espv', {hw: 'waveshare7', w: 800, h: 480, widgets: %s});
  await tryPut('knob1', {hw: 'knob128', w: 240, h: 240, widgets: []});
  const hall = await Home.api('/api/panels/hall/layout');
  out.hallSize = [hall.w, hall.h]; out.hallKey = 'fit_content' in hall;
  await tryPut('hall', {w: hall.w, h: hall.h, widgets: %s, fit_content: true});
  await tryPut('tv1', {w: 1920, h: 1080, widgets: %s, fit_content: true});
  await tryPut('phone1', {w: 390, h: 844, widgets: %s, fit_content: true});
  const kit = await Home.api('/api/panels/kitchen-esp/layout');
  out.kitSize = [kit.w, kit.h]; out.kitKey = 'fit_content' in kit;
  await tryPut('kitchen-esp', {w: kit.w, h: kit.h, widgets: [], pages: kit.pages});
  const k2 = await Home.api('/api/panels/kitchen-esp/layout');
  out.kitAfter = {key: 'fit_content' in k2, fit: 'fit' in k2};
  const h2 = await Home.api('/api/panels/hall/layout');
  out.hallAfter = {on: h2.fit_content, n: Object.keys(h2.fit || {}).length};
  for(const n of ['tv1', 'phone1']){ try { const o = await Home.api('/api/panels/' + n + '/layout'); out[n + 'Fit'] = Object.keys(o.fit || {}).length; } catch(e){ out[n + 'Fit'] = -1; } }
  out.cfg = await Home.api('/api/panels/fit-settings');
  return JSON.stringify(out); })()"""
# every request of the page that plans or saves is counted (before any page script runs)
SPY = """window.__fitPosts = []; window.__puts = [];
(function(){ const of = window.fetch; window.fetch = function(u, o){ try { const m = (o && o.method) || 'GET', s = String(u);
  if(m === 'POST' && s.indexOf('/api/panels/fit') >= 0 && s.indexOf('fit-settings') < 0) window.__fitPosts.push(JSON.parse(o.body));
  if(m === 'PUT' && s.indexOf('/layout') >= 0) window.__puts.push(JSON.parse(o.body)); } catch(e){} return of.apply(this, arguments); }; })();
localStorage.setItem('help.tip', '1'); sessionStorage.setItem('builder.narrow', 'ok');
// the clock and the date read new Date() at each draw: pin that instant so two draws a minute apart match; Date.now stays real
(function(){ const R = Date, t0 = new R(2026, 0, 15, 10, 20, 30).getTime();
  function D(...a){ if(!new.target) return new R(t0).toString(); return a.length ? new R(...a) : new R(t0); }
  D.prototype = R.prototype; D.now = R.now; D.parse = R.parse; D.UTC = R.UTC; window.Date = D; })();"""
# the builder's helpers inside the page
HELP = """(() => { window.TF = {
  sleep(ms){ return new Promise(r => setTimeout(r, ms)); },
  // `quiet` ms more where the requests are counted: no further one may come
  async settle(quiet){ for(let i = 0; i < 120; i++){ await TF.sleep(60); if(!fitQueue.size && !planTimer && !fitAsked.size) break; }  /* # fixed wait: a poll step, in ms */
    if(quiet) await TF.sleep(quiet); else await __ui.frames(); return 1; },   /* # fixed wait: no further request may come */
  set(ws){ layout = JSON.parse(JSON.stringify(ws)); usePages([]); selectWidget(null); render(); resetHistory(); },
  fresh(){ layout = []; usePages([]); render(); selectWidget(null); resetHistory(); cancelFill(); },
  sim(w, h){ panelHw[curPanel] = 'android'; panelCan[curPanel] = []; curW = w; curH = h; applyHwProfile(); fitStage(); },
  rect(n, e, S){ const r = n.getBoundingClientRect(); return [(r.left - e.left) / S, (r.top - e.top) / S, r.width / S, r.height / S]; },
  one(el, w){
    const e = el.getBoundingClientRect(), S = SCALE, l = el.querySelector('.lbl'), i = el.querySelector('.ticon'), c = el.querySelector('.tcap');
    // weather, ac and remote are drawn by their own branch and never asked: no plan
    const own = ['weather', 'ac', 'remote'].indexOf(w.type) >= 0;
    const fw = fitWidget(w), k = fitKey(fw), p = fitPlans.has(k) ? fitPlans.get(k) : own ? null : 'miss';
    return {w: fw, plan: p, html: el.outerHTML, S, lbl: l ? TF.rect(l, e, S) : null, icon: i ? TF.rect(i, e, S) : null, cap: c ? TF.rect(c, e, S) : null,
      fs: l ? parseFloat(l.style.fontSize) : null, fit: !!(l && l.dataset.fit), pos: l ? getComputedStyle(l).position : null,
      elpos: getComputedStyle(el).position, text: l ? l.textContent : null, capText: c ? c.textContent : null,
      exp: p && p !== 'miss' ? PW.fitText(p, fitValue(w, p)) : null};
  },
  measure(){ const out = {};
    for(const w of layout){ const el = stage.querySelector('.w[data-id="' + CSS.escape(w.id) + '"]'); if(el) out[w.id] = TF.one(el, w); }
    return out; },
  off(){ fitOn = false; byId('panelFit').checked = false; render(); const o = TF.measure(); fitOn = true; byId('panelFit').checked = true; render(); return o; },
  open(id){ byId(id === 'room' ? 'fillRoomBtn' : 'tplBtn').click(); if(id !== 'room'){ byId('tplSel').value = id; byId('tplSel').dispatchEvent(new Event('change')); }
    if(id === 'room'){ byId('fillRoom').value = ROOMS.find(r => r.name === 'Salon').id; byId('fillRoom').dispatchEvent(new Event('change')); } },
  inside(){ const bad = [];   // every fitted node inside its widget (the .pv previews too)
    for(const el of stage.querySelectorAll('.w')){ const e = el.getBoundingClientRect();
      for(const n of el.querySelectorAll('[data-fit], .ticon')){ const r = n.getBoundingClientRect();
        if(r.left < e.left - 1 || r.top < e.top - 1 || r.right > e.right + 1 || r.bottom > e.bottom + 1) bad.push((el.dataset.id || 'pv') + ' ' + n.className); } }
    return bad; },
  posts(){ return window.__fitPosts.length; },
}; return '{}'; })()"""
# the view's helpers: the same numbers, by the stage's scale
VIEWM = """(() => { const S = stage.getBoundingClientRect().width / W, out = {};
  const rect = (n, e) => { const r = n.getBoundingClientRect(); return [(r.left - e.left) / S, (r.top - e.top) / S, r.width / S, r.height / S]; };
  for(const w of layout){ const l = stage.querySelector('.lbl[data-wid="' + w.id + '"]'); const el = l ? l.parentElement : null;
    if(!el){ continue; }
    const e = el.getBoundingClientRect(), i = el.querySelector('.ticon'), c = el.querySelector('.tcap'), p = FITS[w.id] || null;
    // S of the font: the view draws in panel px and the whole stage is scaled by a transform
    out[w.id] = {w, plan: p, S: 1, html: el.outerHTML, lbl: rect(l, e), icon: i ? rect(i, e) : null, cap: c ? rect(c, e) : null,
      fs: parseFloat(l.style.fontSize), fit: !!l.dataset.fit, pos: getComputedStyle(l).position, elpos: getComputedStyle(el).position,
      text: l.textContent, capText: c ? c.textContent : null, exp: p ? PW.fitText(p, fitValue(w, p)) : null}; }
  out._rest = [...stage.querySelectorAll('.w')].filter(e => !e.querySelector('.lbl[data-wid]')).map(e => e.outerHTML);
  return JSON.stringify(out); })()"""
J = lambda js: "(() => JSON.stringify(%s))()" % js  # noqa: E731


async def _run(ws_url: str, url: str, safe: bool = False) -> dict:
    import websockets
    out = {}
    base = url.split("?")[0].rstrip("/")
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
            if r.get("exceptionDetails"):
                raise AssertionError(json.dumps(r["exceptionDetails"])[:800] + " IN " + expr[:200])
            return json.loads((r.get("result") or {}).get("value") or "{}")

        async def counted():                                  # settled, and no further plan request follows
            await ev("TF.settle(200).then(() => '{}')")  # fixed wait: the requests are counted after this

        async def open_panel(name, lang="en", width=1280, height=900, count=False):
            await ev("(() => { try { dirty = false; } catch(e) {} return '{}'; })()")
            await call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=False)
            await ui_page.goto(call, base + "/panel-builder?lang=" + lang + "&panel=" + name, "BUILDER")
            await ev("(() => { sessionStorage.setItem('builder.narrow', 'ok'); narrowCheck(); return '{}'; })()")
            await ev(HELP)
            spy = await ev(J("[typeof window.__fitPosts, typeof window.__puts]"))
            assert spy == ["object", "object"], ("the request counter is missing", spy)
            await (counted() if count else ev("TF.settle().then(() => '{}')"))

        async def open_view(name, width=1280, height=800):
            await call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=False)
            await ui_page.goto(call, base + "/panel-view?panel=" + name, "VIEW")
            return await ev(VIEWM)

        await ui_page.install(call)
        await call("Page.addScriptToEvaluateOnNewDocument", source=SPY)
        await call("Emulation.setDeviceMetricsOverride", width=1280, height=900, deviceScaleFactor=1, mobile=False)
        await ui_page.goto(call, url, "DASH")
        out["setup"] = await ev(SETUP % (PUT, json.dumps([_w("tp1", "temp", 220, 54, text="Room", suffix=DEG_C, fit=True),
                                                          _w("lb1", "label", 200, 54, text="TV", fit=True),
                                                          _w("dt1", "date", 300, 54, fit=True)]),
                                         json.dumps(ANDROID_WS), json.dumps(ANDROID_WS), json.dumps(ANDROID_WS)))

        # ---- the canvas on every panel kind, fit on (with the off drawing of the same widgets), and its toggle
        out["canvas"] = {}
        for name, sim in (("esp7", None), ("onx", None), ("tab", (1920, 1080)), ("phone", (390, 844)), ("hall", None)):
            await open_panel(name if sim is None else "esp7")
            if sim:
                await ev("(() => { TF.sim(%d, %d); return '{}'; })()" % sim)
            wl = ANDROID_WS if sim or name == "hall" else ESP_WS
            await ev("(() => { TF.set(%s); return '{}'; })()" % json.dumps(wl))
            await ev("TF.settle().then(() => '{}')")
            c = {"on": await ev(J("TF.measure()")), "fitOn": await ev(J("fitOn")), "hw": await ev(J("fitHw()")),
                 "inside": await ev(J("TF.inside()"))}
            c["off"] = await ev(J("TF.off()"))
            c["serOff"] = await ev(J("(() => { fitOn = false; const s = serialize(); fitOn = true; return s; })()"))
            await ev("TF.settle().then(() => '{}')")
            out["canvas"][name] = c

        # ---- legacy: a panel never saved with the switch draws, serialises and saves as before; zero plan requests
        await open_panel("kitchen-esp")
        await ev("(() => { TF.set(%s); return '{}'; })()" % json.dumps(ESP_WS))
        await counted()
        out["legacy"] = await ev(J("({html: stage.innerHTML, posts: TF.posts(), fitted: stage.querySelectorAll('[data-fit]').length, ser: serialize(), "
                                   "body: 'fit_content' in layoutBody(), fitOn, checked: byId('panelFit').checked})"))
        await open_panel("esp7")
        await ev("(() => { TF.set(%s); byId('panelFit').click(); return '{}'; })()" % json.dumps(ESP_WS))
        out["esp7off"] = await ev(J("({html: stage.innerHTML, fitted: stage.querySelectorAll('[data-fit]').length})"))

        # ---- the toggle: one Undo step, Save on and off, a legacy panel never gets the key, hidden on the knob
        tg = {}
        for lang in ("en", "ru"):
            await open_panel("esp7", lang)
            tg["bar_" + lang] = await ev(J("(() => { const b = byId('fitBox'); return {inBar: !!b.closest('#canvasBar'), shown: !b.hidden && b.getBoundingClientRect().width > 0, "
                                         "h: byId('canvasBar').getBoundingClientRect().height, label: b.textContent.trim(), title: b.title}; })()"))
        await open_panel("esp7")
        tg["start"] = await ev(J("({on: fitOn, checked: byId('panelFit').checked, depth: undoStack.length, f: JSON.parse(serialize()).f})"))
        await ev("(() => { byId('panelFit').click(); return '{}'; })()")
        tg["off"] = await ev(J("({on: fitOn, checked: byId('panelFit').checked, depth: undoStack.length, f: JSON.parse(serialize()).f, dirty})"))
        await ev("(() => { undo(); return '{}'; })()")
        tg["undo"] = await ev(J("({on: fitOn, checked: byId('panelFit').checked, redo: redoStack.length})"))
        await ev("(() => { redo(); return '{}'; })()")
        tg["redo"] = await ev(J("({on: fitOn, checked: byId('panelFit').checked})"))
        get = "(async () => { const o = await api('GET', '/api/panels/%s/layout'); return JSON.stringify({key: 'fit_content' in o, on: o.fit_content, fit: 'fit' in o}); })()"
        save = "(async () => { await byId('save').onclick(); await __ui.settled(); return JSON.stringify(window.__puts[window.__puts.length - 1] || null); })()"
        await ev("(() => { if(!byId('panelFit').checked) byId('panelFit').click(); return '{}'; })()")
        tg["save_on"] = {"body": (await ev(save)).get("fit_content", "absent"), "got": await ev(get % "esp7")}
        await ev("(() => { byId('panelFit').click(); return '{}'; })()")
        tg["save_off"] = {"body": (await ev(save)).get("fit_content", "absent"), "got": await ev(get % "esp7")}
        await ev("(() => { byId('panelFit').click(); return '{}'; })()")
        tg["save_on2"] = {"body": (await ev(save)).get("fit_content", "absent"), "got": await ev(get % "esp7")}
        await open_panel("kitchen-esp")
        tg["kit_plain"] = {"body": (await ev(save)).get("fit_content", "absent"), "got": await ev(get % "kitchen-esp")}
        await ev("(() => { byId('panelFit').click(); byId('panelFit').click(); return '{}'; })()")
        tg["kit_onoff"] = {"body": (await ev(save)).get("fit_content", "absent"), "got": await ev(get % "kitchen-esp")}
        await open_panel("knob1", count=True)
        tg["knob"] = await ev(J("({box: byId('fitBox').hidden, sep: byId('fitSep').hidden, body: 'fit_content' in layoutBody(), on: fitOn, posts: TF.posts()})"))
        out["toggle"] = tg

        # ---- flows on esp7: load (a migrated temp), add, resize, a reply during a drag, the timer, edit text, states
        fl = {}
        await ev("""(async () => { await api('PUT', '/api/panels/esp7/layout', {w: 800, h: 480, fit_content: true, widgets: [
            {id: 'tp1', type: 'temp', x: 10, y: 40, w: 220, h: 54, text: 'Room', suffix: '\\u00b0C', fit: true, font: 'text', align: 'center'},
            {id: 'c1', type: 'clock', x: 10, y: 120, w: 400, h: 120, fit: true, font: 'big', align: 'center'}]}); return '{}'; })()""")
        await open_panel("esp7", count=True)
        fl["load"] = await ev(J("({posts: window.__fitPosts, m: TF.measure(), types: layout.map(w => w.type)})"))
        fl["getTemp"] = await ev("(async () => JSON.stringify((await api('GET', '/api/panels/esp7/layout')).fit.tp1))()")
        await ev("(() => { addWidget('dimmer'); return '{}'; })()")
        await ev("TF.settle().then(() => '{}')")
        fl["add"] = await ev(J("(() => { const w = layout[layout.length - 1]; return TF.measure()[w.id]; })()"))
        await ev("""(() => { const w = layout.find(o => o.id === 'tp1'), el = stage.querySelector('.w[data-id="tp1"]');
            drag = {w, el, resize: true, again: false, sx: 0, sy: 0, ox: w.x, oy: w.y, ow: w.w, oh: w.h}; w.w = 260; w.h = 100; endDrag({}); return '{}'; })()""")
        await counted()
        fl["resize"] = await ev(J("TF.measure().tp1"))
        p0 = await ev(J("TF.posts()"))
        await ev("""(() => { const w = layout.find(o => o.id === 'c1'), el = stage.querySelector('.w[data-id="c1"]');
            drag = {w, el, resize: false, again: false, sx: 0, sy: 0, ox: w.x, oy: w.y, ow: w.w, oh: w.h};
            const t = layout.find(o => o.id === 'tp1'); t.text = 'Room two'; render(); return '{}'; })()""")
        await counted()
        fl["during"] = await ev(J("({stale: fitStale, fit: TF.measure().tp1.fit, posts: TF.posts()})"))
        await ev("(() => { endDrag({}); return '{}'; })()")
        fl["after"] = await ev(J("({stale: fitStale, m: TF.measure().tp1})"))
        await ev("(() => { layout.find(o => o.id === 'tp1').text = 'Room three'; render(); return '{}'; })()")
        await counted()
        await ev("(() => { layout.find(o => o.id === 'tp1').text = 'Room four'; render(); return '{}'; })()")
        await counted()
        fl["rearm"] = {"p0": p0, "p": await ev(J("TF.posts()")), "fit": await ev(J("TF.measure().tp1.fit"))}
        await ev("(() => { selectWidget('tp1'); ptext.value = 'Hall light'; ptext.oninput(); return '{}'; })()")
        await ev("TF.settle().then(() => '{}')")
        fl["edit"] = await ev(J("TF.measure().tp1"))
        st = {}
        await ev("(() => { TF.set(%s); return '{}'; })()" % json.dumps(ESP_WS))
        for s in ("", "on", "off", "offline", "long"):
            await ev("(() => { byId('testState').value = '%s'; byId('testState').dispatchEvent(new Event('change')); return '{}'; })()" % s)
            await ev("TF.settle().then(() => '{}')")
            st[s or "live"] = {"m": await ev(J("TF.measure()")), "inside": await ev(J("TF.inside()"))}
        await ev("(() => { byId('testState').value = ''; byId('testState').dispatchEvent(new Event('change')); return '{}'; })()")
        fl["states"] = st
        # fill and template previews, then applied: the same plans, no new request on apply
        fill = {}
        for tid in ("room", "clock_weather_4"):
            await ev("(() => { TF.fresh(); TF.open('%s'); return '{}'; })()" % tid)
            await counted()
            fill[tid] = {"pv": await ev(J("({n: stage.querySelectorAll('.w.pv').length, lbl: stage.querySelectorAll('.w.pv .lbl').length, "
                                          "fit: stage.querySelectorAll('.w.pv .lbl[data-fit]').length, ids: stage.querySelectorAll('.w.pv[data-id]').length})")),
                         "inside": await ev(J("TF.inside()")), "posts": await ev(J("TF.posts()"))}
            await ev("(() => { byId('fillApply').click(); return '{}'; })()")
            await counted()
            fill[tid].update({"applied": await ev(J("TF.measure()")), "postsAfter": await ev(J("TF.posts()")),
                              "pvLeft": await ev(J("stage.querySelectorAll('.w.pv').length"))})
        await ev("(() => { TF.fresh(); TF.open('clock_weather_4'); cancelFill(); return '{}'; })()")
        fill["cancel"] = await ev(J("stage.querySelectorAll('.w.pv').length"))
        fl["fill"] = fill
        # batches of 200 and the tunables changing between replies
        await ev("(() => { window.__fitPosts.length = 0; const ws = []; for(let i = 0; i < 250; i++) ws.push({id: 'q' + i, type: 'label', x: 10, y: 40, w: 200, h: 54, text: 'Name ' + i, fit: true, font: 'text', align: 'center'}); TF.set(ws); return '{}'; })()")
        await counted()
        fl["batch"] = await ev(J("window.__fitPosts.map(b => ({n: b.widgets.length, hw: b.hw, ids: b.widgets.map(w => w.id)}))"))
        await ev("(async () => { await api('PATCH', '/api/panels/fit-settings', {min_px: 14}); window.__fitPosts.length = 0; layout[0].text = 'Changed'; render(); return '{}'; })()")
        await counted()
        await counted()
        fl["cfg"] = await ev(J("({sizes: window.__fitPosts.map(b => b.widgets.length), cfg: fitCfg})"))
        await ev("(async () => { await TF.sleep(500); return '{}'; })()")  # fixed wait: no fourth request may follow
        fl["cfgQuiet"] = await ev(J("window.__fitPosts.length"))
        await ev("(async () => { await api('PATCH', '/api/panels/fit-settings', {min_px: 12}); return '{}'; })()")
        out["flows"] = fl

        # ---- the view: tab (hall), TV and phone; the ESP preview; fit off on the same panel draws as before
        vw = {}
        for name, size in (("hall", (1280, 800)), ("tv1", (1280, 720)), ("phone1", (390, 844)), ("espv", (800, 480))):
            v = {"on": await open_view(name, *size)}
            await ev("(async () => { await new Promise(r => setTimeout(r, 1300)); return '{}'; })()")  # fixed wait: one 1 s clock tick must pass
            v["tick"] = await ev(J("(() => { const out = {}; for(const w of layout){ if(w.type !== 'date' && w.type !== 'clock') continue; "
                                   "const l = stage.querySelector('.lbl[data-wid=\"' + w.id + '\"]'); if(l && FITS[w.id]) out[w.id] = [l.textContent, PW.fitText(FITS[w.id], textOf(w)), parseFloat(l.style.fontSize)]; } return out; })()"))
            await ev("(async () => { await fetch('/api/panels/%s/fit', {method: 'PUT', headers: {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + (localStorage.getItem('hs_token') || '')}, body: JSON.stringify({on: false})}); return '{}'; })()" % name)
            v["off"] = await open_view(name, *size)
            await ev("(async () => { await fetch('/api/panels/%s/fit', {method: 'PUT', headers: {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + (localStorage.getItem('hs_token') || '')}, body: JSON.stringify({on: true})}); return '{}'; })()" % name)
            vw[name] = v
        out["view"] = vw
        # the builder of the same Android panels at their own size (canvas = view)
        out["canvasOf"] = {}
        for name in ("tv1", "phone1"):
            await open_panel(name)
            out["canvasOf"][name] = await ev(J("TF.measure()"))

        # ---- the Panels page: the ESP card preview draws by plan, follows its switch and the tunables
        await call("Emulation.setDeviceMetricsOverride", width=1280, height=900, deviceScaleFactor=1, mobile=False)
        await ui_page.goto(call, url, "DASH")
        pg = {}
        frame = "[...document.querySelectorAll('#app .pnl-screen iframe')].find(f => f.src.indexOf('panel=espv') >= 0)"
        # the espv preview is drawn, by a document that was not marked old
        inview = "(() => { const f = %s, w = f && f.contentWindow; return !!(w && w.__ui && !f.contentDocument.__old && w.__ui.ready('VIEW')); })()" % frame
        builder = "(() => { const f = document.getElementById('pnl-builder'), w = f && f.contentWindow; return !!(w && w.__ui && w.__ui.ready('BUILDER')); })()"

        async def scroll_to_preview():
            await ui_page.wait(call, frame, "the espv card's preview")
            await ev("(() => { (%s).scrollIntoView(); return '{}'; })()" % frame)

        await ev("(() => { Home.openTab('p:panels'); return '{}'; })()")
        await scroll_to_preview()                                             # it is lazy
        await ui_page.wait(call, inview, "the espv preview drawn")
        await ui_page.settled(call)
        pg["start"] = await ev(J("(() => { const f = %s; return {has: !!f, fit: f ? f.contentDocument.querySelectorAll('[data-fit]').length : -1, n: document.querySelectorAll('#app .pnl-screen iframe').length}; })()" % frame))
        # the one switch over the cards (mixed here: a legacy panel is off): a click turns all on, the next all off
        checked = "JSON.stringify(document.querySelector('#app .pn-fitall').getAttribute('aria-checked'))"

        async def flip(want):
            for _ in range(3):
                was = await ev(checked)
                if was == want:
                    break
                await ev("(() => { const f = %s; f.contentDocument.__old = 1; window.__n = window.__loads; window.__m = __ui.mark(); "
                         "document.querySelector('#app .pn-fitall').click(); return '{}'; })()" % frame)
                await ui_page.wait(call, "document.querySelector('#app .pn-fitall').getAttribute('aria-checked') !== '%s'" % was,
                                   "the switch flipped", timeout=10, soft=True)
                await ui_page.wait(call, "window.__loads > window.__n && " + inview, "the espv preview loaded again", timeout=10, soft=True)
                await ui_page.settled(call)
            return await ev(checked)

        await ev("(() => { const f = %s; window.__loads = 0; f.addEventListener('load', () => window.__loads++); return '{}'; })()" % frame)
        pg["fitStart"] = await ev("JSON.stringify(document.querySelector('#app .pn-fitall').getAttribute('aria-checked'))")
        pg["flipOff"] = await flip("false")
        pg["off"] = await ev(J("(() => { const f = %s; return {loads: window.__loads, fit: f.contentDocument.querySelectorAll('[data-fit]').length, lbl: f.contentDocument.querySelectorAll('.lbl').length}; })()" % frame))
        pg["flipOn"] = await flip("true")
        # the tunables are the builder's: set there, the cards drawn again after All panels follow them
        await ev("(async () => { const f = %s; f.closest('.pnl-card').querySelector('.pnl-foot').click(); return '{}'; })()" % frame)
        await ui_page.wait(call, builder, "the builder of the card")
        await ui_page.settled(call)
        await ev("""(() => { const w = document.getElementById('pnl-builder').contentWindow, d = w.document; window.__m = w.__ui.mark();
            d.getElementById('bsBtn').click(); const s = d.getElementById('bsFitMin'); s.value = '16'; s.dispatchEvent(new Event('change')); return '{}'; })()""")
        await ui_page.wait(call, "document.getElementById('pnl-builder').contentWindow.__ui.done('PATCH', '/fit-settings', window.__m) >= 1",
                           "the saved tunable")
        await ev("(() => { (%s).__old = 1; document.getElementById('pnl-builder').contentDocument.getElementById('backAll').click(); return '{}'; })()" % frame)
        await ui_page.wait(call, "!document.getElementById('pnl-builder') && (%s) && !(%s).__old" % (frame, frame), "the cards drawn again")
        await scroll_to_preview()
        await ui_page.wait(call, "[...document.querySelectorAll('#app .pnl-screen iframe')].filter(x => { const b = x.getBoundingClientRect(); return b.bottom > 0 && b.top < innerHeight; })"
                                 ".every(x => x.contentWindow.location.href.indexOf('panel-view') >= 0 && x.contentWindow.__ui && x.contentWindow.__ui.ready('VIEW'))",
                           "every preview in view drawn", timeout=15, soft=True)
        await ui_page.wait(call, inview, "the espv preview drawn")
        await ui_page.settled(call)
        pg["tun"] = await ev(J("(() => { const f = %s, fs = [...document.querySelectorAll('#app .pnl-screen iframe')].filter(x => { const b = x.getBoundingClientRect(); return b.bottom > 0 && b.top < innerHeight; }); "
                               "const ok = fs.filter(x => { try { return x.contentWindow.location.href.indexOf('panel-view') >= 0 && x.contentDocument.readyState === 'complete'; } catch(e){ return false; } }); "
                               "return {all: ok.length, n: fs.length, builder: !!document.getElementById('pnl-builder'), "
                               "px: Object.fromEntries([...f.contentDocument.querySelectorAll('.lbl[data-fit]')].map(l => [l.dataset.wid, parseFloat(l.style.fontSize)]))}; })()" % frame))
        pg["layout"] = await ev("(async () => JSON.stringify((await Home.api('/api/panels/espv/layout')).widgets))()")
        pg["cfg"] = await ev("(async () => JSON.stringify(await Home.api('/api/panels/fit-settings')))()")
        await ev("(async () => { await Home.api('/api/panels/fit-settings', {method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({min_px: 12})}); return '{}'; })()")
        out["page"] = pg

        # ---- the page helpers against the engine's pre() and join()
        await open_panel("esp7")
        out["helpers"] = {}
        for kname, c in out["canvas"].items():
            plans = {i: r["plan"] for i, r in c["on"].items() if isinstance(r["plan"], dict)}
            out["helpers"][kname] = await ev(J("(() => { const P = %s, o = {}; for(const k in P){ const p = P[k]; o[k] = {pre: PW.fitPre(p), j: PW.fitJoin(p, '42%%'), e: PW.fitJoin(p, ''), one: p.variant === 'one' ? PW.fitText(p, '') : null}; } return o; })()" % json.dumps(plans)))
            out["helpers"][kname + "_plans"] = plans
    return out


def _kind(name):
    return "esp" if name in ("esp7", "onx", "espv") else "android"


def _plan(w, kind, cfg):
    p = fit.plan(json.loads(json.dumps(w)), kind, cfg, DATE)
    return json.loads(json.dumps(p))


def _near(a, b, tol=TOL):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def _check_drawn(where, wid, r, cfg, kind):
    """One widget of the canvas or the view: the plan is the engine's, and its nodes are at the plan's boxes."""
    p = _plan(r["w"], kind, cfg)
    assert r["plan"] == p, (where, wid, r["plan"], p)
    if p is None:
        assert not r["fit"] and "data-fit" not in r["html"], (where, wid)
        return
    t = p["text"]
    assert r["fit"] and r["pos"] == "absolute" and r["elpos"] != "static", (where, wid, r["pos"], r["elpos"])
    assert _near(r["lbl"], [t["x"], t["y"], t["w"], t["h"]]), (where, wid, r["lbl"], t)
    assert abs(r["fs"] - p["px"] * r["S"]) < 0.01, (where, wid, r["fs"], p["px"], r["S"])
    assert r["text"] == r["exp"], (where, wid, r["text"], r["exp"])
    if p["variant"] == "one":
        assert r["text"] == "\n".join(t["lines"]), (where, wid, r["text"])
    if p["icon"]:
        i = p["icon"]
        assert r["icon"] and _near(r["icon"], [i["x"], i["y"], i["s"], i["s"]]), (where, wid, r["icon"], i)
    else:
        assert r["icon"] is None, (where, wid, "an icon the plan has not")
    if p["cap"]:
        c = p["cap"]
        assert r["cap"] and _near(r["cap"], [c["x"], c["y"], c["w"], c["h"]]) and r["capText"] == c["lines"][0], (where, wid, r["cap"], c)
    else:
        assert r["cap"] is None, (where, wid, "a caption the plan dropped")
    W, H = r["w"]["w"], r["w"]["h"]
    for box in (r["lbl"], r["icon"], r["cap"]):
        if box:
            assert box[0] >= -TOL and box[1] >= -TOL and box[0] + box[2] <= W + TOL and box[1] + box[3] <= H + TOL, (where, wid, box, W, H)


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_canvas_and_view_draw_by_the_fit_plan(monkeypatch, tmp_path):
    import ui_sweep
    house = tmp_path / "house"
    shutil.copytree(ROOT / "tests" / "fixtures", house, ignore=shutil.ignore_patterns(".git", "esphome", "voice", "*.db"))
    shutil.copytree(ROOT / "tests" / "ui_sweep_house", house, dirs_exist_ok=True)
    # an Android panel is made by pairing a tablet, not by PUT: the TV and the phone are in the house's copy
    lay = house / "plugin-data" / "panels" / "layouts.json"
    stored = json.loads(lay.read_text(encoding="utf-8"))
    stored["tv1"] = {"w": 1920, "h": 1080, "widgets": [], "title": "TV", "hw": "android"}
    stored["phone1"] = {"w": 390, "h": 844, "widgets": [], "title": "Phone", "hw": "android"}
    lay.write_text(json.dumps(stored, indent=1), encoding="utf-8")
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    r = ui_sweep.sweep(house)
    s = r["setup"]
    bad = {n: s[n] for n in ("esp7", "onx", "espv", "knob1", "hall", "tv1", "phone1", "kitchen-esp") if s[n] != "ok"}
    assert bad == {}, bad
    assert not s["hallKey"] and s["hallAfter"]["on"] is True and s["hallAfter"]["n"] > 0, s
    assert s["tv1Fit"] > 0 and s["phone1Fit"] > 0, s
    assert not s["kitKey"] and s["kitAfter"] == {"key": False, "fit": False}, s
    cfg = s["cfg"]

    # the canvas: every widget at the engine's boxes; no plan or a None type: the same node as with the switch off
    seen = {"cap": 0, "nocap": 0, "row": 0, "col": 0, "variants": set()}
    for name, c in r["canvas"].items():
        kind = _kind(name if name in ("esp7", "onx") else "x")
        assert c["fitOn"] is True and (c["hw"] == "android") == (kind == "android"), (name, c["hw"])
        assert c["inside"] == [], (name, c["inside"])
        ids = {w["id"] for w in (ANDROID_WS if kind == "android" else ESP_WS)}
        assert set(c["on"]) == ids, (name, sorted(set(c["on"]) ^ ids))
        for wid, d in c["on"].items():
            _check_drawn("canvas " + name, wid, d, cfg, kind)
            p = d["plan"]
            if p is None:
                assert d["html"] == c["off"][wid]["html"], (name, wid)
                continue
            seen["variants"].add(p["variant"])
            if d["w"]["type"] == "sensor" and d["w"].get("icon"):
                seen["cap" if p["cap"] else "nocap"] += 1
            if p["icon"]:
                row = p["text"]["x"] >= p["icon"]["x"] + p["icon"]["s"]
                seen["row" if row else "col"] += 1
                if row:
                    assert abs(p["icon"]["x"] - 8) <= 1 and d["lbl"][0] >= d["icon"][0] + d["icon"][2] - TOL, (name, wid)
                else:
                    assert d["lbl"][1] >= d["icon"][1] + d["icon"][3] - TOL, (name, wid)
            assert not c["off"][wid]["fit"] and "data-fit" not in c["off"][wid]["html"], (name, wid)
        assert all(d["plan"] is None for wid, d in c["on"].items() if wid in ("t3", "wx", "rm", "vo")), name
        if kind == "esp":
            assert c["on"]["t1"]["plan"]["icon"] is None and c["on"]["t1"]["icon"] is None, name
        else:
            assert c["on"]["t4"]["plan"]["icon"] and c["on"]["d2"]["plan"]["icon"], name
        assert '"f":' not in c["serOff"], name
    assert seen["cap"] and seen["nocap"] and seen["row"] and seen["col"], seen
    assert {"one", "A", "B", "C", "value", "clock", "date"} <= seen["variants"], seen["variants"]
    # the same widget gets the same boxes on the ESP and with the icon dropped there: an Android label with an icon has one
    tab, esp = r["canvas"]["tab"]["on"], r["canvas"]["esp7"]["on"]
    assert tab["t4"]["icon"] and esp["s2"]["cap"] and esp["s3"]["cap"] is None, (tab["t4"], esp["s3"])

    # legacy and off: as before, byte for byte; zero plan requests on a legacy panel
    lg = r["legacy"]
    assert lg["posts"] == 0 and lg["fitted"] == 0 and not lg["body"] and not lg["fitOn"] and not lg["checked"], lg
    assert '"f":' not in lg["ser"], lg["ser"][:80]
    assert r["esp7off"]["fitted"] == 0 and r["esp7off"]["html"] == lg["html"]

    # the toggle
    tg = r["toggle"]
    for lang in ("en", "ru"):
        b = tg["bar_" + lang]
        assert b["inBar"] and b["shown"] and b["h"] == 30, (lang, b)
    assert tg["bar_en"]["label"] == "Fit content to widgets" and tg["bar_ru"]["label"] != tg["bar_en"]["label"], tg
    assert tg["bar_ru"]["title"] != tg["bar_en"]["title"], tg
    assert tg["start"] == {"on": True, "checked": True, "depth": 0, "f": True}, tg["start"]
    assert tg["off"]["on"] is False and not tg["off"]["checked"] and tg["off"]["depth"] == 1 and tg["off"].get("f") is None and tg["off"]["dirty"], tg["off"]
    assert tg["undo"]["on"] is True and tg["undo"]["checked"] and tg["undo"]["redo"] == 1, tg["undo"]
    assert tg["redo"] == {"on": False, "checked": False}, tg["redo"]
    assert tg["save_on"]["body"] is True and tg["save_on"]["got"]["on"] is True and tg["save_on"]["got"]["fit"], tg["save_on"]
    assert tg["save_off"]["body"] is False and tg["save_off"]["got"] == {"key": True, "on": False, "fit": False}, tg["save_off"]
    assert tg["save_on2"]["body"] is True and tg["save_on2"]["got"]["on"] is True, tg["save_on2"]
    assert tg["kit_plain"]["body"] == "absent" and not tg["kit_plain"]["got"]["key"], tg["kit_plain"]
    assert tg["kit_onoff"]["body"] == "absent" and not tg["kit_onoff"]["got"]["key"], tg["kit_onoff"]
    assert tg["knob"] == {"box": True, "sep": True, "body": False, "on": False, "posts": 0}, tg["knob"]

    # the flows
    fl = r["flows"]
    ld = fl["load"]
    assert ld["types"] == ["sensor", "clock"], ld["types"]
    assert len(ld["posts"]) == 1 and [w["type"] for w in ld["posts"][0]["widgets"]] == ["sensor"], ld["posts"]
    assert ld["posts"][0]["hw"] == "waveshare7" and ld["posts"][0]["widgets"][0]["id"] == "k0", ld["posts"]
    _check_drawn("load", "tp1", ld["m"]["tp1"], cfg, "esp")
    _check_drawn("load", "c1", ld["m"]["c1"], cfg, "esp")
    assert ld["m"]["tp1"]["plan"] != fl["getTemp"] and ld["m"]["tp1"]["text"].startswith("Room"), (ld["m"]["tp1"]["text"], fl["getTemp"])
    assert fl["add"]["fit"], fl["add"]
    _check_drawn("add", "new", fl["add"], cfg, "esp")
    assert (fl["resize"]["w"]["w"], fl["resize"]["w"]["h"]) == (260, 100), fl["resize"]["w"]
    _check_drawn("resize", "tp1", fl["resize"], cfg, "esp")
    assert fl["during"]["stale"] is True and fl["during"]["fit"] is False, fl["during"]
    assert fl["after"]["stale"] is False and fl["after"]["m"]["fit"], fl["after"]
    _check_drawn("after drag", "tp1", fl["after"]["m"], cfg, "esp")
    assert fl["rearm"]["p"] == fl["rearm"]["p0"] + 3 and fl["rearm"]["fit"], fl["rearm"]
    assert fl["edit"]["w"]["text"] == "Hall light", fl["edit"]["w"]
    _check_drawn("edit", "tp1", fl["edit"], cfg, "esp")
    for stn, sv in fl["states"].items():
        assert sv["inside"] == [], (stn, sv["inside"])
        for wid, d in sv["m"].items():
            _check_drawn("state " + stn, wid, d, cfg, "esp")
            if stn == "long" and d["w"]["type"] in LONG_TYPES and str(d["w"].get("text") or "").strip():
                assert d["w"]["text"].endswith(LONG_SUFFIX), (wid, d["w"]["text"])
    long_date = fl["states"]["long"]["m"]["d1"]
    assert long_date["text"] == "\n".join(long_date["plan"]["text"]["lines"]), long_date["text"]
    for tid in ("room", "clock_weather_4"):
        f = fl["fill"][tid]
        assert f["pv"]["n"] > 0 and f["pv"]["fit"] > 0 and f["pv"]["ids"] == 0 and f["inside"] == [], (tid, f["pv"], f["inside"])
        assert f["postsAfter"] == f["posts"] and f["pvLeft"] == 0, (tid, f["posts"], f["postsAfter"])
        assert sum(1 for d in f["applied"].values() if d["fit"]) == f["pv"]["fit"], tid
        for wid, d in f["applied"].items():
            _check_drawn("fill " + tid, wid, d, cfg, "esp")
    assert fl["fill"]["cancel"] == 0
    assert [b["n"] for b in fl["batch"]] == [200, 50], fl["batch"]
    for b in fl["batch"]:
        assert b["ids"] == ["k%d" % i for i in range(b["n"])] and b["hw"] == "waveshare7", b["ids"][:3]
    # the reply that brought the new tunables keeps its own plan; the other 249 are asked again, once
    assert fl["cfg"]["sizes"] == [1, 200, 49] and fl["cfg"]["cfg"]["min_px"] == 14, fl["cfg"]
    assert fl["cfgQuiet"] == 3, fl["cfgQuiet"]

    # the view: the same boxes as the engine and the canvas; off draws as before; tick keeps the planned text
    for name, v in r["view"].items():
        kind = _kind(name)
        on, off = dict(v["on"]), dict(v["off"])
        rest_on, rest_off = on.pop("_rest"), off.pop("_rest")
        # the widgets that never have a plan (weather, remote, voice ...): the same nodes with the switch on and off
        assert len(rest_on) == len(rest_off) and "data-fit" not in "".join(rest_on), name
        if name == "tv1":
            assert len(rest_on) >= 2 and [h for h in rest_on if "weather" not in h] == [h for h in rest_off if "weather" not in h], name
        assert on and set(on) == set(off), (name, sorted(on), sorted(off))
        for wid, d in on.items():
            _check_drawn("view " + name, wid, d, cfg, kind)
            if d["plan"] is None:
                assert d["html"] == off[wid]["html"] or d["w"]["type"] in ("clock", "date"), (name, wid)
            assert not off[wid]["fit"] and "data-fit" not in off[wid]["html"], (name, wid)
        for wid, (shown, want, px) in v["tick"].items():
            assert shown == want and abs(px - on[wid]["fs"]) < 0.01, (name, wid, shown, want)
        assert v["tick"], name
    hall_canvas = r["canvas"]["hall"]["on"]
    for name, cv in (("hall", hall_canvas), ("tv1", r["canvasOf"]["tv1"]), ("phone1", r["canvasOf"]["phone1"])):
        for wid, d in r["view"][name]["on"].items():
            if wid != "_rest" and d["plan"]:
                b = cv[wid]
                assert b["plan"] == d["plan"] and _near(b["lbl"], d["lbl"], 1.5), (name, wid, b["lbl"], d["lbl"])
                assert (b["icon"] is None) == (d["icon"] is None) and (b["cap"] is None) == (d["cap"] is None), (name, wid)
    t4 = r["view"]["hall"]["on"]["t4"]
    assert t4["icon"] is not None, t4
    ev = r["view"]["espv"]["on"]
    assert not ev["tp1"]["text"].startswith("Room") and ev["tp1"]["plan"]["head"] == [], ev["tp1"]["text"]
    assert r["view"]["hall"]["on"]["s1"]["text"].startswith("Kitchen")

    # the Panels page card
    pg = r["page"]
    assert pg["start"]["has"] and pg["start"]["fit"] > 0, pg["start"]
    assert pg["off"]["loads"] >= 1 and pg["off"]["fit"] == 0 and pg["off"]["lbl"] > 0, pg["off"]
    assert pg["fitStart"] == "mixed" and pg["flipOff"] == "false" and pg["flipOn"] == "true", pg
    assert pg["tun"]["all"] == pg["tun"]["n"] and pg["tun"]["n"] >= 2 and pg["tun"]["builder"] is False, pg["tun"]
    tun_cfg = dict(cfg, min_px=16)
    assert pg["cfg"]["min_px"] == 16
    want = {w["id"]: _plan(w, "esp", tun_cfg) for w in pg["layout"]}
    assert pg["tun"]["px"] == {k: v["px"] for k, v in want.items() if v is not None}, (pg["tun"]["px"], want)
    assert any(v and v["lo"] >= 16 for v in want.values()), want

    # the page's text helpers equal the engine's pre() and join()
    for kname in r["canvas"]:
        got, plans = r["helpers"][kname], r["helpers"][kname + "_plans"]
        for wid, p in plans.items():
            g = got[wid]
            assert g["pre"] == fit.pre(p) and g["j"] == fit.join(p, "42%") and g["e"] == fit.join(p, ""), (kname, wid, g)
            if p["variant"] == "one":
                assert g["one"] == "\n".join(p["text"]["lines"]), (kname, wid)
