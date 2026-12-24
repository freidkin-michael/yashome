"""Every window of the dashboard and its plug-ins, classified: (a) edits saved by a button -> Apply and Exit at the top; (b) instant
controls or information -> Exit only; (c) a step flow -> its own step buttons, Exit at the top. A new window must be put in the table.
In a real page (the sweep's temp house, fixtures only, a room and a favourite added): each window that opens here shows its class;
Apply off on open, on with a change, off when reverted, saves as the old Save and stays; Exit, Esc and the backdrop ask
Save / Don't save / Cancel while something is unsaved; a refused save keeps the window; 1280 and 390 wide. No real device."""
import asyncio
import json
import pathlib
import re
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
import ui_page  # noqa: E402
import ui_sweep  # noqa: E402

# file -> [(window id, class, what it is)]; the device window (80-modal.js) is opened from many places and is checked at run time
INVENTORY = {
    "web/js/55-rooms.js": [("__room_picker__", "a", "the devices of a room: Save")],
    "web/js/70-controls.js": [("__fav_editor__", "a", "a favourite's name and source: Save"),
                              ("__picker__", "b", "add to favourites: a tap adds and closes")],
    "web/js/60-rules.js": [("__rule_builder__", "a", "the automation editor")],
    "web/js/85-add-device.js": [("__add_device__", "b", "the Add menu: each row opens its way"),
                                ("__esphome_add__", "c", "Wi-Fi devices found: Add per device")],
    "web/js/45-tabs.js": [("__room_sensors__", "b", "a room's thermometer: a tap saves")],
    "plugins/transports/matter/ui.js": [("matter-pair", "c", "pairing by code")],
    "plugins/transports/thread/ui.js": [("thread-pair", "c", "pairing by PSKd")],
    "plugins/transports/zigbee/ui.js": [("__zigbee_pair__", "c", "joining open while the window is")],
    "plugins/transports/ir/ui.js": [("__ir_remote__", "b", "learn, rename, delete: each acts at once"),
                                    ("__ir_appliance__", "b", "its pickers save on change")],
    "plugins/tools/provision/ui.js": [("__provision__", "c", "send the Wi-Fi to a found device")],
    "plugins/tools/touchmouse/ui.js": [("__touchmouse__", "b", "add / delete a receiver at once")],
    "plugins/tools/player/ui.js": [("__player_film__", "b", "pick and watch")],
    "plugins/tools/radar/ui.js": [("radar-cal", "c", "the calibration steps in its footer")],
    "plugins/tools/watchdog/ui.js": [("__watchdog__", "b", "the health report")],
    "plugins/tools/pair/ui.js": [("__pair__", "c", "pair by network and code")],
    "plugins/tools/history/ui.js": [("__history__", "b", "the event log")],
    "plugins/tools/connect/ui.js": [("__connect__", "c", "every way a device joins")],
    "plugins/tools/voice/ui.js": [("__voice_ask__", "b", "the chat with the house"), ("__voice_rec__", "b", "why recording cannot start"),
                                  ("__voice_rec__", "c", "recording samples")],
    "plugins/tools/family/ui.js": [("__family__phone", "b", "a phone: its actions and presence pick act at once"),
                                   ("__family__log", "b", "a log"), ("__family__qr", "b", "a QR"),
                                   ("__family__rights", "a", "a phone's rights: Save"),
                                   ("__family__screen", "a", "the app's Main screen and rooms of a phone")],
    "plugins/devices/switchbot/ui.js": [("__switchbot__", "b", "add / delete a lock at once")],
    "plugins/devices/panels/ui.js": [("__panels_pair_kind__", "b", "which kind of panel"), ("__panels_esp__", "c", "first firmware"),
                                     ("__panels_pair__", "c", "bind a tablet by its code")],
}
# where a window starts: a core window sets openModalId, a plug-in calls Home.openModal (the files that only open a device are left out)
NOT_WINDOWS = {"web/js/25-plugins.js", "web/js/75-cards.js", "web/js/35-settings.js", "web/js/80-modal.js"}
# windows the sweep's house cannot open: the reason
NOT_OPENED = {"__add_device__": "the connect plug-in's window replaces the Add menu here",
              "__ir_remote__": "no learned remote in the house", "__ir_appliance__": "no IR tile in the house",
              "__player_film__": "no film source", "__history__": "opened from its page only", "__voice_rec__": "no microphone",
              "__family__phone": "no paired phone", "__family__log": "no paired phone", "__family__qr": "no Firebase or pairing here",
              "__family__rights": "no paired phone: test_a_plugin_form covers Home.form", "__family__screen": "no paired phone: test_family_screen_ui covers it", "radar-cal": "test_radar_ui covers it",
              "__panels_pair__": "test_panels covers its pairing", "__room_sensors__": "the room has no sensor",
              "__fav_editor__": "opened by a long press: test_favourite_editor"}
OPEN = {
    "__room_picker__": "await T.roomPicker()",
    "__picker__": "(await T.tab('fav', '#fav-add')).click()",
    "__rule_builder__": "Home.newRule()",
    "__esphome_add__": "Home.openEsphomeAdd()",
    "__connect__": "HomePlugins.addFlow[0]()",
    "__voice_ask__": "HomePlugins.ask[0].open('')",
    "__watchdog__": "document.querySelector('[data-w=badge]').click()",
    "__switchbot__": "T.add('SwitchBot lock')", "__touchmouse__": "T.add('Touchmouse')", "matter-pair": "T.add('Matter')",
    "thread-pair": "T.add('Thread')", "__zigbee_pair__": "T.add('Zigbee')", "__provision__": "T.add('A device lost its Wi-Fi')",
    "__pair__": "T.add('Pair a device')", "__panels_esp__": "T.add('ESP screen: its first firmware over USB')",
    "__panels_pair_kind__": "await T.tab('p:panels', '#app button'); (await __ui.until(() => [...document.querySelectorAll('#app button')].find(b => /Pair a panel/.test(b.textContent)), 'Pair a panel')).click()",
    "device": "Home.openDevice('relay_1')", "device+later": "Home.openDevice('sweep_ac')",
}

HELPER = """(() => {
  const of = window.fetch.bind(window);
  window.fetch = (u, o) => {
    const m = ((o && o.method) || 'GET').toUpperCase();
    if(m !== 'GET' && /\\/api\\/(rooms|favorites|devices|t49)/.test(String(u))){
      T.log.push(m + ' ' + String(u).split('?')[0]);
      if(T.fail) return Promise.resolve(new Response(JSON.stringify({detail: 'refused by the test'}), {status: 400}));
    }
    return of(u, o);
  };
  const T = window.T = {
    log: [], fail: false,
    sleep: ms => new Promise(r => setTimeout(r, ms)),
    take(){ const l = T.log.slice(); T.log.length = 0; return l; },
    add(label){ HomePlugins.addMenu.find(e => e.label === label).onClick(); },
    // the window `id` is drawn, and the work begun after the mark `m` is over
    async opened(id, m){
      const md = document.getElementById('md');
      await __ui.until(() => Home.modalId() === id && document.getElementById('bd').classList.contains('show') && md.querySelector('.closebtn') && md.dataset.wclass,
                       'the window ' + id);
      await __ui.settled({since: m, max: 1500});
    },
    // a tab drawn, then its control
    async tab(id, sel){
      const m = __ui.mark(); Home.openTab(id); await __ui.settled({since: m});
      return __ui.until(() => document.querySelector(sel), sel + ' on the tab ' + id);
    },
    async roomPicker(){
      (await T.tab('room:' + Home.rooms()[0].id, '[data-tb^=more]')).click();
      const item = await __ui.until(() => document.querySelector('[data-mi="Devices of the room"]'), 'the room menu');
      const m = __ui.mark(); item.click(); await T.opened('__room_picker__', m);
    },
    seen: e => { if(!e) return false; const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden'; },
    // the window as a person sees it
    probe(){
      const md = document.getElementById('md'), a = md.querySelector('.applybtn'), x = md.querySelector('.closebtn');
      const r = e => { const b = e.getBoundingClientRect(); return [b.left, b.top, b.right, b.bottom]; };
      const hit = (p, q) => p[0] < q[2] && q[0] < p[2] && p[1] < q[3] && q[1] < p[3];
      const t = md.querySelector(':scope > .head h2, h2'), m = r(md);
      return {id: Home.modalId(), cls: md.dataset.wclass, open: document.getElementById('bd').classList.contains('show'),
              apply: T.seen(a) ? (a.disabled ? 'off' : 'on') : null, exit: T.seen(x) ? x.textContent : null,
              exits: [...md.querySelectorAll('.closebtn')].filter(T.seen).length, top: x ? Math.round(r(x)[1] - m[1]) : null,
              xs: [...md.querySelectorAll('button')].filter(b => T.seen(b) && /^(\\u00d7|x|\\u2715)$/i.test(b.textContent.trim())).length,
              foot: [...md.querySelectorAll('.mfoot button')].filter(T.seen).map(b => b.textContent.trim()),
              closers: [...md.querySelectorAll('button')].filter(b => T.seen(b) && /^(OK|Accept|Close|Save|Cancel)$/.test(b.textContent.trim())).length,
              overlap: !!t && [a, x].some(e => T.seen(e) && hit(r(e), r(t))), inside: [a, x].filter(T.seen).every(e => { const q = r(e); return q[0] >= m[0] - 1 && q[2] <= m[2] + 1; }),
              hscroll: md.scrollWidth > md.clientWidth + 1 || document.documentElement.scrollWidth > innerWidth,
              msg: (md.querySelector('.mfmsg') || {}).textContent || '', ask: document.querySelectorAll('.askbd').length};
    },
    async exit(how){
      if(how === 'esc') document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
      else if(how === 'backdrop') document.getElementById('bd').click();
      else document.querySelector('#md .closebtn').click();
      await __ui.until(() => document.querySelector('.askbd') || !document.getElementById('bd').classList.contains('show'),
                       'the question or a closed window', {ms: 5000, soft: true});
      await __ui.synced();
    },
    async answer(a){
      const m = __ui.mark(); document.querySelector('.askbd [data-ask="' + a + '"]').click();
      if(a === 'drop') await T.sleep(900);   /* # fixed wait: nothing may be sent */
      await __ui.settled({since: m});
    },
    async apply(){ const m = __ui.mark(); document.querySelector('#md .applybtn').click(); await __ui.settled({since: m}); },
  };
  return 1;
})()"""


async def _run(ws_url, url, safe=False):
    import websockets
    out = {}
    async with websockets.connect(ws_url, max_size=None) as ws:
        n = 0

        async def call(method, **params):
            nonlocal n
            n += 1
            await ws.send(json.dumps({"id": n, "method": method, "params": params}))
            while True:
                m = json.loads(await asyncio.wait_for(ws.recv(), 60))
                if m.get("id") == n:
                    return m.get("result", {})

        async def ev(expr):
            r = await call("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
            if r.get("exceptionDetails"):
                return {"js_error": json.dumps(r["exceptionDetails"])[:400]}
            v = (r.get("result") or {}).get("value")
            return json.loads(v) if isinstance(v, str) else v

        def js(body):
            return "(async () => JSON.stringify(await (async () => {" + body + "})()))()"

        async def page(w=1280):
            await call("Emulation.setDeviceMetricsOverride", width=w, height=860, deviceScaleFactor=1, mobile=w < 600)
            await ui_page.goto(call, url, "DASH")
            await call("Runtime.evaluate", expression=HELPER)
        await ui_page.install(call)
        await call("Page.addScriptToEvaluateOnNewDocument", source="localStorage.setItem('help.tip', '1')")
        await page()
        out["setup"] = await ev(js("""
          await Home.api('/api/rooms', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({name: 'Hall'})});
          const d = Home.devices().find(x => x.id === 'relay_1'), c = (d.controls || []).find(x => x.kind === 'switch');
          await Home.api('/api/favorites/relay_1/' + c.code, {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({alias: 'Relay'})});
          return c.code;"""))
        for w in (1280, 390):
            await page(w)
            for wid, opener in OPEN.items():
                modal = {"device": "relay_1", "device+later": "sweep_ac"}.get(wid, wid)
                out[f"open:{wid}@{w}"] = await ev(js(f"""
                  Home.closeModal(); await __ui.synced(); const m = __ui.mark(); {opener}; await T.opened('{modal}', m); T.take(); return T.probe();"""))
            await ev("Home.closeModal(); 1")

        await page()
        # the room picker: Apply follows the picks, saves as Save did (one PUT), stays; Esc / backdrop / Exit ask while unsaved
        out["room"] = await ev(js("""
          Home.closeModal(); await T.roomPicker(); const r = {open: T.probe()};
          const pick = () => document.querySelector('#md [data-dev]').click();
          pick(); await __ui.synced(); r.changed = T.probe().apply; pick(); await __ui.synced(); r.reverted = T.probe().apply;
          pick(); await __ui.synced();
          await T.exit('esc'); r.escAsk = T.probe().ask; await T.answer('cancel'); r.cancelled = T.probe();
          T.take(); await T.apply(); r.applied = T.probe(); r.log = T.take(); r.devices = Home.rooms().length;
          pick(); await __ui.synced(); await T.exit('backdrop'); r.bdAsk = T.probe().ask; await T.answer('drop'); r.dropped = T.probe(); r.dropLog = T.take();
          await T.roomPicker(); r.reopened = T.probe(); pick(); await __ui.synced();
          await T.exit('exit'); await T.answer('save'); r.saved = T.probe(); r.saveLog = T.take();
          await T.roomPicker(); await T.exit('exit'); r.plainExit = T.probe(); return r;"""))
        # the device window of an AC: its room thermometer is saved by Apply (the climate section's deferred save)
        out["device"] = await ev(js("""
          Home.closeModal(); await __ui.synced(); const m = __ui.mark(); Home.openDevice('sweep_ac'); await T.opened('sweep_ac', m);
          const s = await __ui.until(() => document.querySelector('#md [data-ac=src]'), "the AC's thermometer pick"), was = s.value, to = [...s.options].find(o => o.value !== was && !o.disabled).value;
          const set = v => { s.value = v; s.dispatchEvent(new Event('change', {bubbles: true})); };
          const r = {open: T.probe()};
          set(to); await __ui.synced(); r.changed = T.probe().apply; set(was); await __ui.synced(); r.reverted = T.probe().apply;
          set(to); await __ui.synced(); T.fail = true; T.take(); await T.apply(); r.refused = T.probe(); r.refusedLog = T.take();
          await T.exit('exit'); r.ask = T.probe().ask; await T.answer('save'); r.refusedAgain = T.probe(); T.fail = false; T.take();
          await T.apply(); r.applied = T.probe(); r.log = T.take(); r.note = document.querySelector('#md [data-ac=note]').textContent;
          set(was); await __ui.synced(); await T.exit('exit'); await T.answer('drop'); r.dropped = T.probe(); r.dropLog = T.take();
          return r;"""))
        # a favourite's window: its name and source, Apply renames as Save did
        out["fav"] = await ev(js("""
          Home.closeModal(); const c = await T.tab('fav', '#app .fav-card');
          const m = __ui.mark(); c.dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true})); await T.opened('__fav_editor__', m);
          const r = {open: T.probe()}, a = document.getElementById('fav-edit-alias'), was = a.value;
          const type = v => { a.value = v; a.dispatchEvent(new Event('input', {bubbles: true})); };
          type(was + ' 2'); await __ui.synced(); r.changed = T.probe().apply; type(was); await __ui.synced(); r.reverted = T.probe().apply;
          type(was + ' 2'); await __ui.synced(); T.take(); await T.apply(); r.applied = T.probe(); r.log = T.take();
          await T.exit('exit'); r.closed = T.probe(); return r;"""))
        # a plug-in's own form (Home.form): its save throws the reason; a window replaced by another is not asked about
        out["plugin"] = await ev(js("""
          Home.closeModal(); await __ui.synced();
          Home.openModal('<div class="head"><button class="closebtn" onclick="Home.closeModal()">x</button><h2>Form</h2></div><div class="body"><input id="t-in" value="a"><button id="t-save">Save</button></div>', 't49-form');
          document.getElementById('t-save').remove();
          let saved = 0, refuse = false;
          Home.form({save: async () => { if(refuse) throw new Error('not now'); saved++; }});
          await __ui.synced(); const i = document.getElementById('t-in'), r = {open: T.probe()};
          i.value = 'b'; i.dispatchEvent(new Event('input', {bubbles: true})); await __ui.synced(); r.changed = T.probe().apply;
          refuse = true; await T.apply(); r.refused = T.probe(); refuse = false; await T.apply(); r.applied = T.probe(); r.saved = saved;
          i.value = 'c'; i.dispatchEvent(new Event('input', {bubbles: true})); await __ui.synced();
          const m = __ui.mark(); Home.openDevice('relay_1'); await T.opened('relay_1', m); r.replaced = T.probe(); Home.closeModal(); return r;"""))
    return out


def _house(tmp):
    house = tmp / "house"
    shutil.copytree(ROOT / "tests" / "fixtures", house, ignore=shutil.ignore_patterns(".git", "esphome", "voice", "*.db"))
    shutil.copytree(ROOT / "tests" / "ui_sweep_house", house, dirs_exist_ok=True)
    return house


@pytest.fixture(scope="module")
def got(tmp_path_factory):
    if not ui_sweep.CHROME:
        pytest.skip("no Chrome")
    mp = pytest.MonkeyPatch()
    mp.setattr(ui_sweep, "_cdp", _run)
    try:
        return ui_sweep.sweep(_house(tmp_path_factory.mktemp("win")))
    finally:
        mp.undo()


def test_every_window_is_in_the_inventory():
    """A window a file starts that the table does not name fails here: classify it (a, b or c) and give it its top bar."""
    files = sorted({p.relative_to(ROOT).as_posix() for p in list((ROOT / "web" / "js").glob("*.js")) + list((ROOT / "plugins").rglob("*.js"))})
    starts = {}
    for f in files:
        if f in NOT_WINDOWS or "/static/" in f:
            continue
        t = (ROOT / f).read_text(encoding="utf-8")
        k = len(re.findall(r"\bopenModal\(", t)) + len(re.findall(r"openModalId = '", t))
        if k:
            starts[f] = k
    assert starts == {f: len(v) for f, v in INVENTORY.items()}, starts
    for f, ws in INVENTORY.items():
        src = (ROOT / f).read_text(encoding="utf-8")
        for wid, cls, _what in ws:
            assert cls in "abc" and (wid.split("__")[1] if wid.startswith("__family__") else wid) in src.replace("MID + '", "__family__"), (f, wid)
            if cls == "a":                         # it declares its form; it has no Save / OK of its own
                assert "modalForm(" in src or "Home.form(" in src, (f, wid)
    every = {w for ws in INVENTORY.values() for w, _c, _x in ws}
    assert not set(NOT_OPENED) - every and not set(OPEN) - every - {"device", "device+later"}, (set(NOT_OPENED) - every, set(OPEN) - every)
    assert not every - set(OPEN) - set(NOT_OPENED), every - set(OPEN) - set(NOT_OPENED)     # each window is opened here, or says why not


def test_every_window_opens_with_its_class(got):
    cls = {w: c for ws in INVENTORY.values() for w, c, _x in ws}
    cls.update({"device": "b", "device+later": "a"})
    for key, v in got.items():
        if not key.startswith("open:"):
            continue
        wid = key[5:].split("@")[0]
        assert isinstance(v, dict) and v.get("open") and v["id"] == {"device": "relay_1", "device+later": "sweep_ac"}.get(wid, wid), (key, v)
        want = cls[wid]
        assert (v["cls"] == "a") == (want == "a"), (key, v)
        assert v["exit"] == "Exit" and v["exits"] == 1 and v["xs"] == 0 and v["top"] is not None and v["top"] < 70, (key, v)
        assert (v["apply"] is not None) == (want == "a"), (key, v)            # (a) Apply and Exit; (b), (c) Exit only
        assert v["closers"] == 0 and (want == "c" or v["foot"] == []), (key, v)   # no OK / Accept / Close / Save below; a footer only for steps
        assert v["inside"] and not v["overlap"] and not v["hscroll"], (key, v)
        if want == "a":
            assert v["apply"] == "off", (key, v)                               # nothing changed yet


def test_room_picker_apply_and_the_question(got):
    r = got["room"]
    assert "js_error" not in r, r
    assert r["open"]["apply"] == "off" and r["changed"] == "on" and r["reverted"] == "off", r
    assert r["escAsk"] == 1 and r["cancelled"]["open"] and r["cancelled"]["ask"] == 0, r           # Esc asks; Cancel: back to the window
    assert len(r["log"]) == 1 and r["log"][0].startswith("PUT /api/rooms/"), r                      # the same request as Save
    assert r["applied"]["open"] and r["applied"]["apply"] == "off" and r["applied"]["id"] == "__room_picker__", r
    assert r["bdAsk"] == 1 and not r["dropped"]["open"] and r["dropLog"] == [], r                    # backdrop asks; Don't save drops
    assert r["reopened"]["apply"] == "off", r
    assert not r["saved"]["open"] and len(r["saveLog"]) == 1 and r["saveLog"][0].startswith("PUT /api/rooms/"), r   # Save in the question: Apply, then closed
    assert not r["plainExit"]["open"] and r["plainExit"]["ask"] == 0, r                              # nothing changed: Exit closes at once


def test_device_window_apply_runs_the_deferred_save_and_a_refusal_keeps_it(got):
    r = got["device"]
    assert "js_error" not in r, r
    assert r["open"]["cls"] == "a" and r["open"]["apply"] == "off" and r["changed"] == "on" and r["reverted"] == "off", r
    assert r["refused"]["open"] and r["refused"]["msg"].startswith("Not saved: ") and r["refused"]["apply"] == "on", r
    assert r["refusedLog"] == ["POST /api/devices/sweep_ac/room-temp-from"], r
    assert r["ask"] == 1 and r["refusedAgain"]["open"] and r["refusedAgain"]["ask"] == 0 and r["refusedAgain"]["msg"], r   # Save in the question, refused: stays
    assert r["applied"]["open"] and r["applied"]["apply"] == "off" and r["applied"]["msg"] == "" and r["note"] == "", r
    assert r["log"] == ["POST /api/devices/sweep_ac/room-temp-from"], r
    assert not r["dropped"]["open"] and r["dropLog"] == [], r


def test_favourite_editor(got):
    r = got["fav"]
    assert "js_error" not in r, r
    assert r["open"]["id"] == "__fav_editor__" and r["open"]["cls"] == "a" and r["open"]["apply"] == "off", r
    assert r["changed"] == "on" and r["reverted"] == "off", r
    assert r["applied"]["open"] and r["applied"]["apply"] == "off" and len(r["log"]) >= 1 and r["log"][0].startswith("PUT /api/favorites/"), r
    assert not r["closed"]["open"] and r["closed"]["ask"] == 0, r


def test_a_plugin_form(got):
    r = got["plugin"]
    assert "js_error" not in r, r
    assert r["open"]["cls"] == "a" and r["open"]["apply"] == "off" and r["open"]["exits"] == 1 and r["open"]["xs"] == 0 and r["changed"] == "on", r
    assert r["refused"]["open"] and r["refused"]["msg"] == "Not saved: not now" and r["refused"]["apply"] == "on", r
    assert r["applied"]["apply"] == "off" and r["applied"]["msg"] == "" and r["saved"] == 1, r
    assert r["replaced"]["id"] == "relay_1" and r["replaced"]["ask"] == 0 and r["replaced"]["cls"] == "b", r   # replaced by another window: no question
