"""The panel builder: its palette offers every widget kind of the registry (but legacy names); a deployment can add
layout checks and limit what the builder offers; with touch a widget is added and dragged; on a phone the builder says
it is best on a wider screen until "Try anyway" (the sweep's house, a real page with touch emulation)."""
import asyncio
import json
import os
import pathlib
import re
import shutil
import sys

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import app as core

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
import ui_page  # noqa: E402

me = sys.modules["yashome_plugins.panels"]
HOUSE = {"Authorization": "Bearer " + os.environ["DASHBOARD_TOKEN"]}
CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")


def test_the_palette_offers_every_kind_of_the_registry():
    src = (ROOT / "plugins/devices/panels/static/builder.html").read_text(encoding="utf-8")
    block = src[src.index("const TYPES = ["):src.index("];", src.index("const TYPES = ["))]
    offered = set(re.findall(r"\['([a-z]+)',", block))
    assert offered == me._WIDGET_TYPES - me._LEGACY_TYPES and not offered & me._LEGACY_TYPES


def test_a_layout_check_and_the_limits(monkeypatch):
    monkeypatch.setattr(me, "_layouts", {})
    monkeypatch.setattr(me, "_save_layouts", lambda: None)
    monkeypatch.setattr(me, "_publish", lambda name: None)

    def only_play(name, body):
        if name != "play":
            raise HTTPException(403, "only the playground")
    monkeypatch.setattr(me, "LAYOUT_CHECKS", [only_play])
    monkeypatch.setattr(me, "BUILDER_LIMITS", {"only": "play", "hide": ["flash"]})
    c = TestClient(core.app)
    body = {"hw": "waveshare7", "widgets": []}
    assert c.put("/api/panels/other/layout", headers=HOUSE, json=body).status_code == 403
    assert c.put("/api/panels/play/layout", headers=HOUSE, json=body).status_code == 200
    assert c.get("/api/panels/limits", headers=HOUSE).json() == {"only": "play", "hide": ["flash"]}


PROBE = """(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  for(let i = 0; i < 50 && !(typeof layout !== 'undefined' && document.querySelector('#panelSel option')); i++) await sleep(100);
  const r = el => { const b = el.getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; };
  return JSON.stringify({n: layout.length, narrow: !document.getElementById('narrow').hidden,
                         add: r(document.getElementById('addWidget')), go: r(document.getElementById('narrowGo')), w: innerWidth}); })()"""
LAST = """(() => { const w = layout[layout.length - 1], el = document.querySelector('#stage [data-id="' + w.id + '"]') || [...document.querySelectorAll('#stage > *')].pop();
  const b = el.getBoundingClientRect(); return JSON.stringify({n: layout.length, id: w.id, x: w.x, y: w.y, at: [b.x + 10, b.y + 10]}); })()"""

PAGE_STATE = """(() => { const c = el => { if(!el) return null; const b = el.getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; };
  return JSON.stringify({pages: pages.map(p => p.name), cur: (pages.find(p => p.id === curPage) || {}).name || null, ids: pages.map(p => p.id),
    of: Object.fromEntries(layout.map(w => [w.id, w.page ?? null])), n: layout.length, drawn: stage.querySelectorAll('.w').length,
    tabs: [...document.querySelectorAll('.ptab')].map(c), add: c(document.getElementById('pageAdd')), empty: c(document.getElementById('pageAddEmpty')),
    clock: c(document.getElementById('pageAddClock')), del: c(document.getElementById('pageDel')),
    hidden: document.getElementById('pageTabs').hidden, field: !!document.querySelector('#pageTabs input'),
    fits: stage.getBoundingClientRect().bottom <= innerHeight + 1, sent: layoutBody().pages}); })()"""
PAGE_RENAME = """(() => { render(); const f = document.querySelector('#pageTabs input'); if(!f) return '{"left": false}';
  f.value = '  Kitchen  '; f.blur(); return '{"left": true}'; })()"""


async def _pages(ev, press, swipe):
    """Tabs by touch on the panel that is open: the limit comes from the page, a reorder moves no widget, undo brings a page back."""
    tap = press
    st = lambda: ev(PAGE_STATE)                                               # noqa: E731
    await ev("(() => { panelPagesMax[curPanel] = 1; renderTabs(); return '{}'; })()")
    r = {"at_limit_1": await st()}
    await asyncio.sleep(2.5)  # fixed wait: Chrome gives no click for a tap right after a swipe
    await ev("(() => { panelPagesMax[curPanel] = 3; renderTabs(); return '{}'; })()")
    one = await st()
    await tap(*one["add"])                                                    # + asks: an empty page or a clock
    r["asked"] = await st()
    await tap(*r["asked"]["empty"])
    two = await st()
    r["two"] = {**two, "first_of": two["of"], "one": one["n"]}
    await ev("(() => { addWidget('label'); return '{}'; })()")
    mine = await st()
    r["new_page_of"] = [mine["of"][k] for k in mine["of"] if k not in two["of"]] == [two["ids"][1]] and mine["drawn"] == 1
    await tap(*mine["add"])
    await tap(*(await st())["empty"])
    three = await st()
    r["three"] = three
    x, y = three["tabs"][2]
    await swipe(x, y, three["tabs"][0][0] - x - 30, 0)
    await asyncio.sleep(2.5)  # fixed wait: Chrome gives no click for a tap right after a swipe
    moved = await st()
    r["moved"] = {"pages": moved["pages"], "same_widgets": moved["of"] == three["of"], "sent": [p["name"] for p in moved["sent"]]}
    await tap(*moved["tabs"][1])
    r["opened"] = (await st())["cur"]
    await tap(*(await st())["tabs"][1])
    r["field"] = (await st())["field"]
    r["rename_kept_by_render"] = (await ev(PAGE_RENAME))["left"]
    r["renamed"] = (await st())["pages"]
    kept = await st()
    await tap(*kept["tabs"][1])                                               # a press on another tab with the field open opens it
    await tap(*kept["tabs"][0])
    through = await st()
    r["tab_through_field"] = {"cur": through["cur"], "field": through["field"]}
    await tap(*kept["tabs"][1])
    await tap(*kept["tabs"][1])                                               # and the bin answers too: this tap arms it
    await tap(*kept["del"])
    r["bin_through_field"] = (await st())["field"]
    r["one_tap_keeps"] = (await st())["pages"] == kept["pages"]
    await tap(*(await st())["del"])
    gone = await st()
    r["deleted"] = {"pages": gone["pages"], "n": kept["n"] - gone["n"]}
    await ev("(() => { undo(); return '{}'; })()")
    back = await st()
    r["undone"] = {"pages": back["pages"], "n": back["n"] - kept["n"], "cur": back["cur"]}
    for _ in range(2):                                                        # down to one page: stored as no pages, no `page` left
        s = await st()
        await tap(*s["del"])
        await tap(*(await st())["del"])
    r["last"] = await st()
    r["next_name_free"] = await ev("""(() => { const was = pages, low = T('Page {0}', 2).toLowerCase(); pages = [{name: low}];
      const n = pageName(2); pages = was; return JSON.stringify({free: n.toLowerCase() !== low}); })()""")
    r["body"] = await ev("(() => JSON.stringify(layoutBody()))()")
    r["corner"] = await ev("""(() => { const was = layout, hw = panelHw[curPanel], a = {x: 10, y: 10, w: 50, h: 50};
      layout = [a, {...a, x: 300}, {...a, y: 200}]; panelHw[curPanel] = 'android'; const android = inCorner();
      panelHw[curPanel] = 'onx35'; const esp = inCorner(); layout = was; panelHw[curPanel] = hw; return JSON.stringify({android, esp}); })()""")
    r["corner_keep"] = await ev("""(() => { const was = layout, hw = panelHw[curPanel], wasH = curH, wasW = curW;
      panelHw[curPanel] = 'android'; layout = []; paintBand();
      const band = document.getElementById('cornerBand'), bb = band.getBoundingClientRect();
      const drawn = {hidden: band.hidden, w: Math.round(bb.width / SCALE), h: Math.round(bb.height / SCALE), left: Math.round(bb.left - document.getElementById('statusBand').getBoundingClientRect().left)};   // the stage's border: as the band
      const a = {x: 10, y: 50, w: 100, h: 40}; belowStatus(a);
      const tall = {x: 10, y: 50, w: 100, h: curH - 60}; clearCorner(tall);
      const right = {x: 300, y: 50, w: 100, h: 40}; belowStatus(right); const top = statusTop();
      const spot = freeSpot(100, 40);
      const near = {id: 'nz', type: 'label', x: 10, y: 120, w: 100, h: 40}, side = {id: 'sz', type: 'label', x: 240, y: 80, w: 100, h: 40};
      layout = [near, side]; const key = (id, k) => { sel = id; document.dispatchEvent(new KeyboardEvent('keydown', {key: k, bubbles: true})); };
      key('nz', 'ArrowUp'); key('sz', 'ArrowLeft'); key('nz', 'ArrowDown');
      const nudged = [near.y, side.x];
      const typed = {id: 'tz', type: 'label', x: 10, y: 300, w: 100, h: 40}; layout = [typed]; selectWidget('tz');
      const fx = document.getElementById('px'), fy = document.getElementById('py'), seen = [];
      for (const v of ['3', '30']) { fy.value = v; fy.dispatchEvent(new Event('input')); seen.push([typed.x, typed.y]); }
      fy.value = '50'; fy.dispatchEvent(new Event('input')); seen.push([typed.x, typed.y]);
      fy.dispatchEvent(new Event('change')); const changed = [typed.x, typed.y, +fy.value];
      typed.y = 300; selectWidget('tz'); fx.value = '300'; fx.dispatchEvent(new Event('input')); fy.value = '50'; fy.dispatchEvent(new Event('input'));
      fy.dispatchEvent(new Event('change')); const clear = [typed.x, typed.y];
      panelHw[curPanel] = 'onx35'; paintBand(); const espHidden = document.getElementById('cornerBand').hidden;
      const e = {x: 10, y: 50, w: 100, h: 40}; belowStatus(e);
      layout = was; panelHw[curPanel] = hw; sel = null; paintBand();
      return JSON.stringify({drawn, a: [a.x, a.y], tall: [tall.x, tall.y], right: [right.x, right.y], top, spot, seen, changed, clear, nudged, espHidden, esp: [e.x, e.y]}); })()""")
    return r


VIEW_SAVE = """(async () => { const u = '/api/panels/' + encodeURIComponent(curPanel) + '/layout', o = await api('GET', u);
  sessionStorage.setItem('kept', JSON.stringify({u, o}));
  const l = (id, page, x) => ({id, type: 'label', text: id, x, y: 100, w: 300, h: 80, page});
  const pages = [{id: 'a', name: 'Home'}, {id: 'b', name: 'Watch'}, {id: 'c', name: 'A very long name'}];
  const widgets = [l('one', 'a', 20), l('two', 'b', 20), {id: 'cam', type: 'camera', cam_id: 'sim', x: 400, y: 100, w: 300, h: 200, page: 'b'},
                   {id: 'mic', type: 'voice', x: 20, y: 300, w: 200, h: 100, page: 'b'}, l('three', 'c', 20)];
  const r = await api('PUT', u, {w: o.w, h: o.h, widgets, pages});
  return JSON.stringify({ok: r.ok, url: '/panel-view?panel=' + encodeURIComponent(curPanel)}); })()"""
VIEW_STATE = """(() => { const c = el => { const b = el.getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; };
  const names = [...document.querySelectorAll('#stPages i')];
  return JSON.stringify({names: names.map(n => n.textContent), on: (names.find(n => n.className === 'on') || {}).textContent, at: names.map(c),
    left: names.length ? Math.min(...names.map(n => n.getBoundingClientRect().left)) : null, dpr: devicePixelRatio,
    inside: names.every(n => n.getBoundingClientRect().right <= innerWidth + 1),
    labels: [...document.querySelectorAll('#stage .lbl')].map(l => l.textContent).filter(t => /one|two|three/.test(t)),
    cams: Object.keys(camNodes), stopped: window.__stopped || 0}); })()"""
VIEW_MIC = """(() => { let busy = false, base = window.Panel || {};
  window.Panel = Object.assign({}, base, {voiceStart() { busy = true; }, voiceBusy() { return busy; },
                                          voiceStop() { busy = false; window.__stopped = (window.__stopped || 0) + 1; }});
  voiceTap(layout.find(w => w.id === 'mic')); return JSON.stringify({busy}); })()"""
VIEW_RENAME = """(async () => { const u = JSON.parse(sessionStorage.getItem('kept')).u, h = {Authorization: 'Bearer ' + localStorage.getItem('hs_token')};
  const o = await (await fetch(u, {headers: h})).json();
  const r = await fetch(u, {method: 'PUT', headers: Object.assign({'content-type': 'application/json'}, h), body: JSON.stringify(
    {w: o.w, h: o.h, widgets: o.widgets, pages: o.pages.map(p => p.id === 'a' ? {id: 'a', name: 'Renamed'} : p)})});
  await refreshLayout(); return JSON.stringify({status: r.status}); })()"""
VIEW_RESTORE = """(async () => { const {u, o} = JSON.parse(sessionStorage.getItem('kept'));
  const r = await fetch(u, {method: 'PUT', headers: {'content-type': 'application/json', Authorization: 'Bearer ' + localStorage.getItem('hs_token')},
                            body: JSON.stringify({w: o.w, h: o.h, widgets: o.widgets, pages: []})});
  return JSON.stringify({status: r.status}); })()"""


VIEW_FREE = """((side) => { const st = document.getElementById('stage'), s = st.getBoundingClientRect();
  for (let fy = 0.95; fy > 0.3; fy -= 0.05) for (let fx = 0.05; fx < 0.5; fx += 0.05) {
    const x = s.left + s.width * (side === 'left' ? 1 - fx : fx), y = s.top + s.height * fy;
    if (document.elementFromPoint(x, y) === st) return JSON.stringify({at: [x, y], d: Math.round(innerWidth * 0.3)});
  } return '{}'; })('%s')"""
VIEW_CAM = """(() => { const b = document.querySelector('#stage .nosw').getBoundingClientRect();
  return JSON.stringify({at: [b.x + b.width / 2, b.y + b.height / 2]}); })()"""


CLOCK_STATE = """(() => { const on = layout.filter(w => w.page === curPage);
  return JSON.stringify({pages: pages.map(p => p.name), cur: (pages.find(p => p.id === curPage) || {}).name || null, W: curW, H: curH,
    on: on.map(w => ({type: w.type, x: w.x, y: w.y, w: w.w, h: w.h, font: w.font, fit: w.fit, px: fontPx(w)})),
    drawn: stage.querySelectorAll('.w').length, top: Math.max(statusTop(), panelHw[curPanel] === 'android' ? 120 : 40)}); })()"""
CLOCK_SAVE = """(async () => { const u = '/api/panels/' + encodeURIComponent(curPanel) + '/layout', o = await api('GET', u);
  let ok = false, err = '';
  try { ok = !!(await api('PUT', u, layoutBody())); } catch (e) { err = e.message; }
  const back = await api('GET', u);
  await api('PUT', u, {w: o.w, h: o.h, widgets: o.widgets, pages: o.pages || []});
  return JSON.stringify({ok, err, pages: (back.pages || []).map(p => p.name), types: back.widgets.filter(w => w.page === (back.pages || [{}])[1].id).map(w => w.type)}); })()"""

CLOCK_RACE = """(async () => { panelPagesMax[curPanel] = 3;
  await Promise.all([addPage('clock'), addPage('clock')]); const twice = pages.map(p => p.name); undo();
  const mine = curPanel, a = addPage('clock'); curPanel = mine + '-other'; await a; curPanel = mine;
  return JSON.stringify({twice, switched: pages.map(p => p.name)}); })()"""


async def _clock(ev, press):
    """+ then Clock: a page named Clock with a big clock and the date under it, inside the panel and below its top; Save takes it."""
    tap = press
    s = await ev(PAGE_STATE)
    await tap(*s["add"])
    await tap(*(await ev(PAGE_STATE))["clock"])
    r = await ev(CLOCK_STATE)
    r["engine"] = await ev("""(async () => JSON.stringify(await api('GET', '/api/panels/clock-page?hw=' + encodeURIComponent(panelHw[curPanel])
      + '&w=' + curW + '&h=' + curH + '&top=' + statusTop() + '&date_chars=' + sampleText({type: 'date'}).length)))()""")
    r["saved"] = await ev(CLOCK_SAVE)
    await ev("(() => { undo(); return '{}'; })()")
    r["undone"] = json.loads(await ev("(() => JSON.stringify(JSON.stringify(pages.map(p => p.name))))()") or "[]")
    r["race"] = await ev(CLOCK_RACE)
    return r


async def _view(call, ev, press, nav, swipe):
    """The real path: pages saved through the server, then the page a tablet opens: one page at a time, a tap on a name, a swipe,
    what stops on a hidden page, the way back by itself."""
    tap = press
    st = lambda: ev(VIEW_STATE)                                               # noqa: E731
    saved = await ev(VIEW_SAVE)
    await nav(saved["url"])
    r = {"saved": saved["ok"], "first": await st()}

    async def on_page(name):
        await ui_page.wait(call, f"[...document.querySelectorAll('#stPages i')].some(i => i.className === 'on' && i.textContent === '{name}')",
                           "the page " + name, timeout=10, soft=True)
        await ui_page.settled(call, quiet=100)

    async def across(side, dy=0, at=None, to=None):                           # a finger across the stage's empty part, a third wide
        f = await ev(VIEW_FREE % side)
        await swipe(*(at or f["at"]), -f["d"] if side == "left" else f["d"], dy * f["d"])
        if to:
            await on_page(to)
        else:
            await asyncio.sleep(0.5)  # fixed wait: the page may not turn, and a tap may follow the swipe
        return (await st())["on"]
    r["right_on_first"] = await across("right", to="A very long name")        # wraps: the first's right is the last
    r["left_on_last_first"] = await across("left", to="Home")                 # and the last's left the first
    r["slanted"] = await across("left", dy=-1)                                # as far up as across: no page
    r["swiped"] = await across("left", to="Watch")
    r["second"] = await st()
    r["mic"] = await ev(VIEW_MIC)
    r["from_cam"] = await across("left", at=(await ev(VIEW_CAM))["at"])       # a camera keeps its touches
    await tap(*r["second"]["at"][2])
    r["third"] = await st()
    r["left_on_last"] = await across("left", to="Home")                       # wraps to the first
    r["back"] = await across("right")
    await tap(*r["third"]["at"][1])
    await ev("(() => { lastTouch -= 121000; return '{}'; })()")
    await on_page("Home")
    r["idle"] = await st()
    await ev(VIEW_RENAME)                                                     # a kiosk picks up a page's new name by itself
    r["renamed"] = await st()
    r["restored"] = await ev(VIEW_RESTORE)
    await nav(saved["url"])
    r["one_page"] = await st()
    r["no_names"] = await ev("(() => JSON.stringify({v: !document.getElementById('stPages') && document.getElementById('st').style.left === ''}))()")
    return r


STATUS = """(() => { const o = panelHw[curPanel], top = hw => { panelHw[curPanel] = hw; return statusTop(); }, H = curH;
  const r = {height: curH, top: statusTop(), band: document.getElementById('statusBand').offsetHeight, scale: SCALE, esp: top('waveshare7'), knob: top('knob128')};
  curH = 1440; r.android1440 = top('android'); curH = 600; r.android600 = top('android'); curH = H; panelHw[curPanel] = o;
  const t = statusTop(), input = id => document.getElementById(id).dispatchEvent(new Event('input'));
  addWidget('label'); const w = cur(); w.h = 40;
  w.y = t + 50; alignWidget('t'); r.alignT = w.y;
  w.h = curH; alignWidget('b'); r.alignB = [w.y, w.h]; w.h = 40;
  w.y = t - 20; duplicateWidget(); r.dup = cur().y; selectWidget(w.id);
  w.y = t; document.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowUp', bubbles: true})); r.nudge = w.y;
  py.value = 0; input('py'); r.typed = w.y;
  w.y = 1; syncProps(); input('px'); r.kept = w.y;                     // saved there earlier: stays until it is moved
  curH = 200; addWidget('remote'); r.tall = [cur().y, cur().h, statusTop()]; curH = H;
  return JSON.stringify(r); })()"""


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

        async def tap(x, y):
            n_clicks = await ev("(() => JSON.stringify(__ui.clicks))()")      # read before the touch: a fast click is counted
            for t in ("touchStart", "touchEnd"):
                await call("Input.dispatchTouchEvent", type=t, touchPoints=[{"x": x, "y": y}] if t == "touchStart" else [])
            await ui_page.wait(call, f"__ui.clicks > {n_clicks or 0}", "the click of a tap", timeout=2, soft=True)
            await ui_page.settled(call, quiet=100)

        async def swipe(x, y, dx, dy):
            await call("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": x, "y": y}])
            for k in range(1, 6):
                await call("Input.dispatchTouchEvent", type="touchMove", touchPoints=[{"x": x + dx * k / 5, "y": y + dy * k / 5}])
            await call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
            await asyncio.sleep(0.3)  # fixed wait: Chrome gives no click for a tap right after a swipe
        base = url.split("?")[0].rstrip("/")
        await ui_page.install(call)
        await call("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=2)
        await ui_page.goto(call, url, "DASH")                                 # the dashboard keeps the token for the builder
        for width in (1280, 360):
            await ev("(() => { try { dirty = false; } catch(e) {} return '{}'; })()")   # unsaved test edits: no leave-page prompt
            await call("Emulation.setDeviceMetricsOverride", width=width, height=800, deviceScaleFactor=1, mobile=width < 700)
            await ui_page.goto(call, base + "/panel-builder", "BUILDER")
            s = await ev(PROBE)
            out[f"narrow{width}"] = s["narrow"]
            if s["narrow"]:
                await tap(*s["go"])
                s = await ev(PROBE)
                out[f"after_go{width}"] = s["narrow"]
            await tap(*s["add"])
            a = await ev(LAST)
            out[f"added{width}"] = a["n"] - s["n"]
            await swipe(*a["at"], 80, 40)
            b = await ev(LAST)
            out[f"moved{width}"] = (b["x"], b["y"]) != (a["x"], a["y"]) and b["id"] == a["id"]
            await swipe(*b["at"], 0, -500)                                    # up, past the top of the panel
            c = await ev(LAST)
            out[f"status{width}"] = {"added": a["y"], "dragged": c["y"], **await ev(STATUS)}
            out[f"pages{width}"] = await _pages(ev, tap, swipe)
            out[f"clock{width}"] = await _clock(ev, tap)
            await ev("(() => { dirty = false; return '{}'; })()")
            out[f"view{width}"] = await _view(call, ev, tap, lambda path: ui_page.goto(call, base + path, "VIEW"), swipe)
    return out


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_touch_adds_and_drags_and_a_phone_hears_it_is_cramped(monkeypatch):
    sys.path.insert(0, str(ROOT / "tests"))
    import ui_sweep
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    r = ui_sweep.sweep()
    assert r["narrow1280"] is False and r["narrow360"] is True and r["after_go360"] is False, r
    assert r["added1280"] == 1 and r["added360"] == 1, r
    assert r["moved1280"] and r["moved360"], r
    gen = (ROOT / "plugins/devices/panels/firmware/gen.py").read_text(encoding="utf-8")
    for width in (1280, 360):                                                  # the panel's status bar is no place for a widget
        s = r[f"status{width}"]
        assert s["top"] > 0 and s["added"] >= s["top"] and s["dragged"] == s["top"], r
        assert abs(s["band"] - s["top"] * s["scale"]) <= 1, r
        assert s["android600"] == 41 and s["android1440"] == 93 and s["knob"] == 0, r     # view.html: the icon and its margin
        assert s["esp"] == int(re.search(r"^RESET_BTN = \(0, 0, \d+, (\d+)\)", gen, re.M)[1]), r
        assert s["alignT"] == s["top"] and s["alignB"][0] == s["top"] and sum(s["alignB"]) == s["height"], r
        assert s["dup"] == s["nudge"] == s["typed"] == s["top"] and s["kept"] == 1, r
        assert s["tall"][0] >= s["tall"][2] and s["tall"][0] + s["tall"][1] <= 200, r
        p = r[f"pages{width}"]
        assert p["asked"]["add"] is None and p["asked"]["empty"] and p["asked"]["clock"], p
        c = r[f"clock{width}"]
        assert c["pages"] == ["Page 1", "Clock"] and c["cur"] == "Clock" and c["drawn"] == 2, c
        clock, date = c["on"]
        assert clock["type"] == "clock" and date["type"] == "date" and clock["font"] == "clock" and clock["fit"] and date["fit"], c
        assert c["top"] <= clock["y"] and clock["y"] + clock["h"] < date["y"] and date["y"] + date["h"] <= c["H"], c
        for w in (clock, date):                                                # centred, inside
            assert w["x"] >= 0 and w["x"] + w["w"] <= c["W"] and abs(w["x"] * 2 + w["w"] - c["W"]) <= 1, c
        assert clock["px"] > 2 * date["px"] > 0, c
        geo = lambda w: [w[k] for k in ("type", "x", "y", "w", "h")]           # noqa: E731  the page engine's layout, as served
        assert [geo(w) for w in c["on"]] == [geo(w) for w in c["engine"]], c
        assert c["saved"]["ok"] is True and c["saved"]["pages"] == ["Page 1", "Clock"] and c["saved"]["types"] == ["clock", "date"], c
        assert c["undone"] == [], c
        assert c["race"]["twice"] == ["Page 1", "Clock"] and c["race"]["switched"] == [], c   # one add in flight; a switch drops it
        assert p["at_limit_1"]["hidden"] and p["at_limit_1"]["sent"] == [] and not p["at_limit_1"]["tabs"], p   # one page: nothing shows
        assert len(p["two"]["pages"]) == 2 and p["two"]["drawn"] == 0 and p["two"]["n"] == p["two"]["one"], p
        assert set(p["two"]["first_of"].values()) == {p["two"]["ids"][0]}, p   # every widget now says its page
        assert p["new_page_of"] is True, p
        assert len(p["three"]["pages"]) == 3 and p["three"]["add"] is None, p  # the limit: no + left
        names = p["three"]["pages"]
        assert p["moved"]["pages"] == [names[2], names[0], names[1]] == p["moved"]["sent"] and p["moved"]["same_widgets"], p
        assert p["opened"] == names[0] and p["field"] and p["rename_kept_by_render"] is True, p
        assert p["renamed"] == [names[2], "Kitchen", names[1]], p
        assert p["one_tap_keeps"] is True, p
        assert p["tab_through_field"] == {"cur": names[2], "field": False} and p["bin_through_field"] is False, p
        assert p["next_name_free"]["free"] is True, p
        assert p["corner"] == {"android": 1, "esp": 0}, p
        k = p["corner_keep"]                                                   # the launcher's corner is part of the top band
        assert k["drawn"] == {"hidden": False, "w": 240, "h": 120, "left": 0} and k["espHidden"] is True, k
        assert k["a"] == [10, 120] and k["tall"][0] == 240 and k["right"] == [300, max(50, k["top"])], k
        assert not (k["spot"][0] < 240 and k["spot"][1] < 120) and k["nudged"] == [121, 240] and k["esp"] == [10, 50], k
        t = k["top"]                                                          # typing moves it nowhere but below the status row
        assert k["seen"] == [[10, max(3, t)], [10, max(30, t)], [10, max(50, t)]] and k["changed"] == [10, 120, 120], k
        assert k["clear"] == [300, max(50, t)], k                              # right of the corner: stays where it was typed
        assert p["deleted"]["pages"] == [names[2], names[1]] and p["deleted"]["n"] > 0, p
        assert p["undone"] == {"pages": [names[2], "Kitchen", names[1]], "n": 0, "cur": "Kitchen"}, p
        assert p["last"]["pages"] == [] and p["last"]["sent"] == [] and not any(p["last"]["of"].values()), p
        assert p["body"]["pages"] == [] and not any("page" in w for w in p["body"]["widgets"]), p
        v = r[f"view{width}"]
        assert v["saved"] is True and v["first"]["names"] == ["Home", "Watch", "A very long name"], v
        assert v["first"]["on"] == "Home" and v["first"]["labels"] == ["one"] and v["first"]["cams"] == [], v
        assert v["first"]["inside"] and v["first"]["left"] >= 240 / v["first"]["dpr"] - 1, v          # clear of the launcher's corner
        assert v["second"]["on"] == "Watch" and v["second"]["labels"] == ["two"] and v["second"]["cams"] == ["cam"], v
        assert v["mic"]["busy"] is True, v
        assert v["right_on_first"] == "A very long name" and v["left_on_last_first"] == "Home", v
        assert v["slanted"] == "Home" and v["swiped"] == "Watch" and v["from_cam"] == "Watch", v
        assert v["left_on_last"] == "Home" and v["back"] == "A very long name", v
        assert v["third"]["labels"] == ["three"] and v["third"]["cams"] == [] and v["third"]["stopped"] == 1, v
        assert v["idle"]["on"] == "Home" and v["idle"]["labels"] == ["one"], v
        assert v["renamed"]["names"][0] == "Renamed", v
        assert v["restored"]["status"] == 200 and v["no_names"]["v"] is True and v["one_page"]["names"] == [], v
