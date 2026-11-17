"""The builder's Fill from a room and the starter templates: a preview first, one Undo step, tidy grids that never overlap or
touch a protected zone on several panel sizes, overflow to new pages or a list, templates as data, a replace that asks.
Fixtures only (the ui_sweep house); skipped without Chrome."""
import asyncio
import json
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))

CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
HERE = ROOT / "plugins" / "devices" / "panels"
PANELS = {"esp7": {"hw": "waveshare7"}, "onx": {"hw": "onx35"}}
SIM = {"tab": (1920, 1080), "phone": (390, 844)}     # an Android panel needs a paired tablet: the builder is told it is one
BIG = 200      # switches in the overflow room: more than two pages even on the 1920x1080 tablet
PUT = "const put = (name, body) => Home.api('/api/panels/' + name + '/layout', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});"
SETUP = """(async () => { %s
  const J = (m, u, b) => Home.api(u, {method: m, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)});
  await J('POST', '/api/rooms', {name: 'Salon', devices: ['relay_1', 'lamp_1', 'relay_2', 'sensor_1', 'sweep_ac']});
  const P = %s;
  for(const n in P) await put(n, Object.assign({widgets: []}, P[n]));
  return JSON.stringify({rooms: (await Home.api('/api/rooms')).map(r => r.name)}); })()""" % (PUT, json.dumps(PANELS))
READY = """(async () => { const sleep = ms => new Promise(r => setTimeout(r, ms));
  for(let i = 0; i < 80 && !(typeof layout !== 'undefined' && curPanel && document.querySelector('#typePal .ptype')); i++) await sleep(100);
  await sleep(500); return '{}'; })()"""
# helpers inside the page
HELP = """(() => { window.TF = {
  sleep(ms){ return new Promise(r => setTimeout(r, ms)); },
  state(){ return {depth: undoStack.length, dirty, ser: serialize(), pv: stage.querySelectorAll('.w.pv').length, n: layout.length, pages: pages.length}; },
  bad(ws){          // overlaps and protected zones of a list of widgets
    const out = [];
    for(let i = 0; i < ws.length; i++){
      const a = ws[i];
      if(a.y < statusTop() || a.x < 0 || a.x + a.w > curW || a.y + a.h > curH || inCornerBox(a.x, a.y, a.w, a.h)) out.push('zone ' + a.id);
      for(let j = i + 1; j < ws.length; j++){ const b = ws[j];
        if(a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h) out.push('overlap ' + a.id + ' ' + b.id); }
    }
    return out;
  },
  open(id){ byId(id === 'room' ? 'fillRoomBtn' : 'tplBtn').click(); if(id !== 'room'){ byId('tplSel').value = id; byId('tplSel').dispatchEvent(new Event('change')); }
    if(id === 'room'){ byId('fillRoom').value = ROOMS.find(r => r.name === 'Salon').id; byId('fillRoom').dispatchEvent(new Event('change')); } },
  plan(){ return fillPlan; },
  fresh(){ layout = []; usePages([]); render(); selectWidget(null); resetHistory(); cancelFill(); },
  async put(name){  // the body Save sends (but the title of the open panel), to a panel of that kind; the count the server kept
    const b = layoutBody(); delete b.title;
    await api('PUT', '/api/panels/' + name + '/layout', b);
    return (await api('GET', '/api/panels/' + name + '/layout')).widgets.length; },
}; return '{}'; })()"""
ANDROID = "hall"   # the paired Android panel of the ui_sweep house: the server checks a tab or phone layout there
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
                m = json.loads(await asyncio.wait_for(ws.recv(), 20))
                if m.get("id") == n:
                    return m.get("result", {})

        async def ev(expr):
            r = await call("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
            if r.get("exceptionDetails"):
                raise AssertionError(json.dumps(r["exceptionDetails"])[:600] + " IN " + expr[:200])
            return json.loads((r.get("result") or {}).get("value") or "{}")

        async def open_panel(name, width=1280, height=900):
            await ev("(() => { try { dirty = false; } catch(e) {} return '{}'; })()")
            await call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=False)
            await call("Page.navigate", url=url.split("?")[0].rstrip("/") + "/panel-builder?panel=" + name)
            await asyncio.sleep(3)
            await ev(READY)
            await ev("(() => { sessionStorage.setItem('builder.narrow', 'ok'); narrowCheck(); return '{}'; })()")
            await ev(HELP)

        await call("Page.addScriptToEvaluateOnNewDocument", source="localStorage.setItem('help.tip', '1'); sessionStorage.setItem('builder.narrow', 'ok')")
        await call("Emulation.setDeviceMetricsOverride", width=1280, height=900, deviceScaleFactor=1, mobile=False)
        await call("Page.navigate", url=url)
        await asyncio.sleep(5)
        out["setup"] = await ev(SETUP)

        # ---- a fill and every template on each panel size
        per = {}
        for name in [*PANELS, *SIM]:
            await open_panel(name if name in PANELS else "esp7")
            if name in SIM:
                await ev("(() => { panelHw[curPanel] = 'android'; panelCan[curPanel] = []; curW = %d; curH = %d; applyHwProfile(); fitStage(); TF.fresh(); return '{}'; })()" % SIM[name])
            r = {"size": await ev(J("[curW, curH]"))}
            before = await ev(J("TF.state()"))
            await ev("(() => { TF.open('room'); return '{}'; })()")
            r["pv"] = await ev(J("(() => { const p = fillPlan; return {pages: p.pages.length, widgets: p.pages.map(pg => pg.map(w => ({t: w.type, text: w.text, st: w.state_topic, cmd: w.cmd_topic, dim: w.dim_topic, bad: 0}))), bad: TF.bad(p.pages[0]), left: p.left.length, skipped: p.skipped.length, sum: byId('fillSum').textContent, st: TF.state()}; })()"))
            r["unchanged"] = (await ev(J("TF.state()")))["ser"] == before["ser"]
            r["cmp"] = await ev(J("(() => { const p = fillPlan.pages[0]; const t = p.find(w => w.type === 'toggle'); const h = Object.assign({id: 'h1', type: 'toggle'}, DEFAULTS().toggle); "
                                  "bindWidget(h, deviceById('relay_1'), 'power'); return {t: t.cmd_topic === h.cmd_topic && t.state_topic === h.state_topic, htopic: h.cmd_topic}; })()"))
            await ev("(() => { byId('fillApply').click(); return '{}'; })()")
            r["after"] = await ev(J("TF.state()"))
            r["boxHidden"] = await ev(J("byId('fillBox').hidden"))
            r["bad"] = await ev(J("TF.bad(layout)"))
            if name in PANELS:
                await ev("(async () => { await byId('save').onclick(); await TF.sleep(600); return '{}'; })()")
                r["saved"] = await ev("(async () => JSON.stringify((await api('GET', '/api/panels/" + name + "/layout')).widgets.length))()")
            else:
                r["saved"] = await ev("(async () => JSON.stringify(await TF.put('%s')))()" % ANDROID)
            await ev("(() => { undo(); return '{}'; })()")
            r["undone"] = await ev(J("TF.state()"))
            tp = {}
            for tid in ("clock_weather_4", "tv_remote", "room"):
                await ev("(() => { TF.fresh(); window.tmReceivers = %s; TF.open('%s'); return '{}'; })()" % (json.dumps([{"id": "rx1", "name": "Rx"}]), tid))
                tp[tid] = await ev(J("(() => { const p = fillPlan; return {types: p.pages.length ? p.pages[0].map(w => w.type) : [], bad: p.pages.length ? TF.bad(p.pages[0]) : [], sum: byId('fillSum').textContent, g: p.pages.length ? p.pages[0].map(w => [w.x, w.y, w.w, w.h]) : []}; })()"))
                await ev("(async () => { if(!byId('fillApply').hidden && !byId('fillApply').disabled) byId('fillApply').click(); if(panelHw[curPanel] !== 'android'){ await byId('save').onclick(); await TF.sleep(500); } return '{}'; })()")
                tp[tid]["n"] = await ev(J("layout.length"))
                tp[tid]["body"] = await ev(J("layoutBody().widgets"))
                tp[tid]["saved"] = await ev("(async () => JSON.stringify(panelHw[curPanel] === 'android' ? await TF.put('%s') : (await api('GET', '/api/panels/%s/layout')).widgets.length))()" % (ANDROID, name))
                tp[tid]["sel"] = await ev(J("({sel: sel && cur() && cur().type, bind: byId('topicPreview').textContent})"))
            r["tpl"] = tp
            per[name] = r
        out["per"] = per

        # ---- overflow and the non-empty page on both ESP sizes and both Android sizes (launcher corner on every page)
        out["ov"], out["nonempty"] = {}, {}
        for name in (*PANELS, *SIM):
            await open_panel(name if name in PANELS else "esp7")
            if name in SIM:
                await ev("(() => { panelHw[curPanel] = 'android'; panelCan[curPanel] = []; curW = %d; curH = %d; applyHwProfile(); fitStage(); TF.fresh(); return '{}'; })()" % SIM[name])
            ov = {"corner": await ev(J("cornerOn()"))}
            await ev("""(() => { for(let i = 0; i < %d; i++) devices.push({id: 'fx' + i, name: 'Fx ' + i, category: 'switch', controls: [{kind: 'switch', code: 'power', label: 'Power'}]});
              ROOMS.push({id: 'r_big', name: 'Big', serves: devices.filter(d => d.id.startsWith('fx')).map(d => d.id), sensors: {}}); TF.fresh(); return '{}'; })()""" % BIG)
            ov["pages3"] = await ev(J("""(() => { panelPagesMax[curPanel] = 3; TF.open('room'); byId('fillRoom').value = 'r_big'; byId('fillRoom').dispatchEvent(new Event('change'));
              const p = fillPlan; const n = p.pages.reduce((a, x) => a + x.length, 0) - 1; return {pages: p.pages.length, left: p.left.length, placed: n, sum: byId('fillSum').textContent, skipped: p.skipped.length, bad: p.pages.map(pg => TF.bad(pg))}; })()"""))
            await ev("(() => { byId('fillApply').click(); return '{}'; })()")
            ov["applied"] = await ev(J("({pages: pages.length, n: layout.length, shown: shown().length, cur: !!curPage, st: byId('status').textContent, "
                                       "bad: pages.map(pg => TF.bad(layout.filter(w => w.page === pg.id))), each: pages.map(pg => layout.filter(w => w.page === pg.id).length)})"))
            await ev("(() => { undo(); return '{}'; })()")
            ov["undone"] = await ev(J("({pages: pages.length, n: layout.length})"))
            ov["pages1"] = await ev(J("""(() => { TF.fresh(); panelPagesMax[curPanel] = 1; TF.open('room'); byId('fillRoom').value = 'r_big'; byId('fillRoom').dispatchEvent(new Event('change'));
              const p = fillPlan; return {pages: p.pages.length, left: p.left.length, placed: p.pages[0].length - 1, newHidden: byId('fillNewPage').hidden, sum: byId('fillSum').textContent, bad: TF.bad(p.pages[0])}; })()"""))
            out["ov"][name] = ov
            # one widget on the page: the box asks; Cancel changes nothing; Replace and a new page differ
            await ev("""(() => { TF.fresh(); panelPagesMax[curPanel] = 3; layout.push({id: 'old1', type: 'label', x: 260, y: 130, w: 100, h: 54, text: 'Old', font: 'text', align: 'center', fit: true, pad: 6}); render(); resetHistory(); return '{}'; })()""")
            ne = {"start": await ev(J("TF.state()")), "inside": await ev(J("TF.bad(layout)"))}
            await ev("(() => { TF.open('clock_weather_4'); return '{}'; })()")
            ne["ask"] = await ev(J("({ask: !byId('fillAsk').hidden, apply: byId('fillApply').hidden, same: TF.state().ser === " + json.dumps(ne["start"]["ser"]) + "})"))
            await ev("(() => { byId('fillCancel').click(); return '{}'; })()")
            ne["cancel"] = await ev(J("({st: TF.state(), box: byId('fillBox').hidden})"))
            await ev("(() => { TF.open('clock_weather_4'); byId('fillReplace').click(); return '{}'; })()")
            ne["replace"] = await ev(J("({st: TF.state(), old: layout.some(w => w.id === 'old1'), bad: TF.bad(layout)})"))
            await ev("(() => { undo(); return '{}'; })()")
            ne["undo"] = await ev(J("({old: layout.some(w => w.id === 'old1'), n: layout.length})"))
            await ev("(() => { TF.open('clock_weather_4'); byId('fillNewPage').click(); return '{}'; })()")
            ne["newpage"] = await ev(J("({pages: pages.length, cur: pages.findIndex(p => p.id === curPage), oldOn: layout.find(w => w.id === 'old1').page === pages[0].id, "
                                       "n: layout.length, depth: undoStack.length, bad: TF.bad(layout.filter(w => w.page === curPage))})"))
            out["nonempty"][name] = ne
        await open_panel("esp7")
        # Escape with focus in the selects
        await ev("(() => { TF.fresh(); TF.open('room'); return '{}'; })()")
        es = {"st": await ev(J("TF.state()"))}
        for sel in ("tplSel", "fillRoom"):
            await ev("(() => { TF.open('room'); byId('%s').focus(); byId('%s').dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})); return '{}'; })()" % (sel, sel))
            es[sel] = await ev(J("({box: byId('fillBox').hidden, st: TF.state(), plan: fillPlan})"))
        out["esc"] = es
        # the gap setting
        await ev("(async () => { FCFG = await api('PATCH', '/api/panels/fill-settings', {gap_px: 20}); TF.fresh(); TF.open('clock_weather_4'); return '{}'; })()")
        out["gap"] = await ev(J("(() => { const g = fillPlan.pages[0].map(w => [w.x, w.y, w.w, w.h]); return {g, ax: fillArea().x}; })()"))
        await ev("(async () => { FCFG = await api('PATCH', '/api/panels/fill-settings', {gap_px: 10}); return '{}'; })()")
        # knob buttons, portrait cells
        out["portrait"] = await ev(J("(() => { TF.fresh(); return 1; })()"))
        await open_panel("esp7")
        await ev("(() => { panelHw[curPanel] = 'android'; panelCan[curPanel] = []; curW = 390; curH = 844; applyHwProfile(); fitStage(); TF.fresh(); return '{}'; })()")
        await ev("(() => { TF.open('clock_weather_4'); return '{}'; })()")
        out["portrait"] = await ev(J("(() => { const p = fillPlan.pages[0]; return {t: p.map(w => w.type), clockY: p[0].y, wxY: p[1].y, w: curW, h: curH}; })()"))
        # lasso and group drag still work on filled widgets (selection API)
        await open_panel("esp7")
        await ev("(() => { TF.fresh(); TF.open('room'); byId('fillApply').click(); return '{}'; })()")
        out["multi"] = await ev(J("(() => { const ids = layout.slice(1, 3).map(w => w.id); selectMany(ids, ids[0]); return {sel: selIds().length, nodes: ids.every(i => !!stage.querySelector('.w[data-id=\"' + i + '\"]')), pvLeft: stage.querySelectorAll('.w.pv').length}; })()"))
        # a narrow window: the open box stays in the palette's flow, never over the canvas or its preview
        out["narrow"] = {}
        for wd in (700, 979):
            await open_panel("esp7", wd, 700)
            await ev("(() => { TF.fresh(); TF.open('room'); return '{}'; })()")
            out["narrow"][wd] = await ev(J("""(() => { const box = byId('fillBox').getBoundingClientRect(), st = stage.getBoundingClientRect();
              const cut = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
              const pv = [...stage.querySelectorAll('.w.pv')].map(e => e.getBoundingClientRect());
              return {pos: getComputedStyle(byId('fillBox')).position, h: box.height, w: innerWidth, overStage: cut(box, st), overPv: pv.filter(r => cut(box, r)).length,
                      pv: pv.length, apply: byId('fillApply').getBoundingClientRect().height > 0}; })()"""))
    return out


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_fill_from_a_room_and_templates(monkeypatch, tmp_path):
    import ui_sweep
    house = tmp_path / "house"
    shutil.copytree(ROOT / "tests" / "fixtures", house, ignore=shutil.ignore_patterns(".git", "esphome", "voice", "*.db"))
    shutil.copytree(ROOT / "tests" / "ui_sweep_house", house, dirs_exist_ok=True)
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    r = ui_sweep.sweep(house)
    assert "Salon" in r["setup"]["rooms"], r["setup"]
    for name, p in r["per"].items():
        pv = p["pv"]
        texts = [w["text"] for w in pv["widgets"][0]]
        assert texts[0] == "Salon", (name, texts)
        assert "Relay 1" in texts and "Lamp 1" in texts and "Relay 2" in texts, (name, texts)
        assert "Temperature" in texts and "Humidity" in texts, (name, texts)
        assert not any("sweep" in str(t).lower() for t in texts), (name, texts)
        assert pv["bad"] == [], (name, pv["bad"])
        # a plan that did not fit is named, never dropped
        assert sum(len(x) for x in pv["widgets"]) + pv["left"] + pv["skipped"] >= 6, (name, pv)
        assert pv["st"]["pv"] > 0 and p["unchanged"] and p["cmp"]["t"], (name, p["cmp"])
        assert p["after"]["depth"] == pv["st"]["depth"] + 1 and p["boxHidden"] and p["bad"] == [], (name, p)
        assert p["undone"]["depth"] == pv["st"]["depth"] and p["undone"]["n"] == 0, (name, p["undone"])
        assert str(p["saved"]) == str(p["after"]["n"]), (name, p["saved"], p["after"])
        for tid, t in p["tpl"].items():
            assert t["bad"] == [], (name, tid, t)
            if tid == "tv_remote":
                assert "remote" in t["types"], (name, t)
                assert ("touchmouse" in t["types"]) == (name in ("tab", "phone")), (name, t)
                if name in ("esp7", "onx"):
                    assert "touchmouse" not in t["types"] and "Touchmouse" in t["sum"], (name, t)
                assert t["sel"]["sel"] == "remote" and "TV" in t["sel"]["bind"], (name, t)
            # the server (and so the validator) kept exactly what the template put on the page, on every kind of panel
            assert t["n"] > 0 and str(t["saved"]) == str(t["n"]) and len(t["body"]) == t["n"], (name, tid, t)
            if name in SIM and tid == "tv_remote":
                assert any(w["type"] == "touchmouse" and w.get("receiver") == "rx1" for w in t["body"]), (name, t["body"])
    # overflow: pages while allowed, the rest named; none dropped; every page clear of the status bar and the launcher corner
    assert set(r["ov"]) == {*PANELS, *SIM} and set(r["nonempty"]) == {*PANELS, *SIM}, list(r["ov"])
    for name, ov in r["ov"].items():
        assert ov["corner"] == (name in SIM), (name, ov["corner"])
        assert ov["pages3"]["pages"] >= 2 and ov["pages3"]["pages"] <= 3 and all(b == [] for b in ov["pages3"]["bad"]), (name, ov)
        assert ov["pages3"]["placed"] + ov["pages3"]["left"] + ov["pages3"]["skipped"] == BIG, (name, ov)
        assert ov["applied"]["cur"] and ov["applied"]["shown"] > 0, (name, ov)
        assert ov["applied"]["pages"] == ov["pages3"]["pages"] and ov["undone"] == {"pages": 0, "n": 0}, (name, ov)
        assert all(b == [] for b in ov["applied"]["bad"]) and all(k > 0 for k in ov["applied"]["each"]), (name, ov["applied"])
        assert ov["pages1"]["pages"] == 1 and ov["pages1"]["newHidden"] and ov["pages1"]["left"] > 0 and ov["pages1"]["bad"] == [], (name, ov)
        assert ov["pages1"]["placed"] + ov["pages1"]["left"] == BIG and "Not placed" in ov["pages1"]["sum"], (name, ov)
    for name, o in r["nonempty"].items():
        assert o["inside"] == [], (name, o["inside"])     # the old widget lies on the screen of every size
        assert o["ask"] == {"ask": True, "apply": True, "same": True}, (name, o)
        assert o["cancel"]["box"] and o["cancel"]["st"]["ser"] == o["start"]["ser"] and o["cancel"]["st"]["depth"] == 0, (name, o)
        assert not o["replace"]["old"] and o["replace"]["st"]["depth"] == 1 and o["replace"]["bad"] == [], (name, o)
        assert o["undo"]["old"] and o["undo"]["n"] == 1, (name, o)
        assert o["newpage"]["pages"] == 2 and o["newpage"]["cur"] == 1 and o["newpage"]["oldOn"] and o["newpage"]["depth"] == 1, (name, o)
        assert o["newpage"]["bad"] == [], (name, o)
    for k, v in r["esc"].items():
        if k == "st":
            continue
        assert v["box"] and v["plan"] is None and v["st"]["pv"] == 0 and v["st"]["ser"] == r["esc"]["st"]["ser"] and v["st"]["depth"] == r["esc"]["st"]["depth"], (k, v)
    g = r["gap"]["g"]
    assert g[0][0] == r["gap"]["ax"] + 10 and g[2][0] - (g[1][0] + g[1][2]) == 20, r["gap"]
    assert r["portrait"]["t"][:2] == ["clock", "weather"] and r["portrait"]["wxY"] > r["portrait"]["clockY"], r["portrait"]
    assert r["multi"]["sel"] == 2 and r["multi"]["nodes"] and r["multi"]["pvLeft"] == 0, r["multi"]
    for wd, nb in r["narrow"].items():
        assert nb["w"] == int(wd) and nb["pos"] != "fixed" and nb["h"] > 0 and nb["apply"], (wd, nb)
        assert nb["pv"] > 0 and not nb["overStage"] and nb["overPv"] == 0, (wd, nb)


def test_new_texts_have_russian():
    ru = json.loads((HERE / "i18n.json").read_text(encoding="utf-8"))["ru"]
    src = (HERE / "static" / "builder.html").read_text(encoding="utf-8")
    for key in ("Fill from a room...", "Templates...", "Template", "Clock + weather + 4 buttons", "Remote + touchpad for TV", "Room switches",
                "{0} widgets on this page", "{0} more on new pages", "Not placed: {0}", "Not on this panel: {0}", "Nothing to add",
                "This page has {0} widgets.", "Replace them", "On a new page", "Apply", "Cancel", "Pick the TV for the remote",
                "Added {0} widgets", "no touchmouse receiver", "- no rooms -", "Temperature", "Humidity",
                "Fill from a room or a template: preview first, one Undo step"):
        assert ru.get(key), key
        assert key in src or key in ("Clock + weather + 4 buttons", "Remote + touchpad for TV", "Room switches"), key
    mine = src[src.index("// ---- Fill from a room and templates"):src.index("document.getElementById('del').onclick")]
    assert mine.isascii()
