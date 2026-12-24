"""Family -> phone in a real page (the sweep's temp house, one paired phone, a room): the app's settings act at once (prefs, the log
request); Screen... is a window with Apply and Exit: Apply off until something changes and again when it is reverted, add / move /
remove, the rooms the phone shows, the PUT as the app's screen reads it; 1280 and 390 wide. Nothing reaches a real phone."""
import asyncio
import base64
import hashlib
import json
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
import ui_sweep  # noqa: E402

HELPER = """(() => {
  const of = window.fetch.bind(window);
  window.fetch = (u, o) => {
    const m = ((o && o.method) || 'GET').toUpperCase();
    if(m !== 'GET' && /\\/api\\/family\\//.test(String(u))) T.log.push([m, String(u).split('?')[0], o && o.body ? JSON.parse(o.body) : null]);
    return of(u, o);
  };
  const T = window.T = {
    log: [], sleep: ms => new Promise(r => setTimeout(r, ms)),
    take(){ const l = T.log.slice(); T.log.length = 0; return l; },
    q: s => document.querySelector('#md ' + s),
    seen: e => { if(!e) return false; const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.display !== 'none'; },
    apply(){ const a = T.q('.applybtn'); return T.seen(a) ? (a.disabled ? 'off' : 'on') : null; },
    rows: () => [...document.querySelectorAll('#md [data-sc="list"] .sc-item .rlabel')].map(e => e.textContent),
    async phone(){
      Home.closeModal(); openSettings('family'); await T.sleep(1500);
      document.querySelector('[data-member="kid"] [data-fm="card"]').click(); await T.sleep(700);
    },
    fits(){
      const md = document.getElementById('md'), m = md.getBoundingClientRect(), h = md.querySelector('.head h2').getBoundingClientRect();
      const bs = [...md.querySelectorAll('.mbtns button')].filter(T.seen).map(e => e.getBoundingClientRect());
      return {inside: bs.every(b => b.left >= m.left - 1 && b.right <= m.right + 1), clear: bs.every(b => b.bottom <= h.top + 1 || b.right <= h.left || b.left >= h.right),
              hscroll: md.scrollWidth > md.clientWidth + 1 || document.documentElement.scrollWidth > innerWidth};
    },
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

        async def ev(body):
            r = await call("Runtime.evaluate", expression="(async () => JSON.stringify(await (async () => {" + body + "})()))()",
                           awaitPromise=True, returnByValue=True)
            if r.get("exceptionDetails"):
                return {"js_error": json.dumps(r["exceptionDetails"])[:500]}
            v = (r.get("result") or {}).get("value")
            return json.loads(v) if isinstance(v, str) else v

        async def page(w):
            await call("Emulation.setDeviceMetricsOverride", width=w, height=860, deviceScaleFactor=1, mobile=w < 600)
            await call("Page.navigate", url=url)
            await asyncio.sleep(6)
            await call("Runtime.evaluate", expression=HELPER)
        await call("Page.addScriptToEvaluateOnNewDocument", source="localStorage.setItem('help.tip', '1')")
        await page(1280)
        out["setup"] = await ev("""
          const r = await Home.api('/api/rooms', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({name: 'Hall'})});
          await Home.api('/api/rooms/' + r.room.id, {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({devices: ['relay_1']})});
          return r.room.id;""")
        await page(1280)
        out["phone"] = await ev("""
          await T.phone(); const r = {id: Home.modalId(), screen: !!T.q('[data-screen]'), prefs: !!T.q('[data-prefs]')};
          T.q('[data-prefs]').open = true;
          const d = T.q('[data-pref="debug"]'); d.checked = true; d.dispatchEvent(new Event('change', {bubbles: true})); await T.sleep(500);
          const l = T.q('[data-pref="lang"]'); l.value = 'ru'; l.dispatchEvent(new Event('change', {bubbles: true})); await T.sleep(500);
          T.q('[data-logreq]').click(); await T.sleep(500);
          r.log = T.take(); r.wait = T.q('[data-logwait]').textContent;
          r.kept = (await Home.api('/api/family/kid/screen/options')).devices.length > 0;
          return r;""")
        out["screen"] = await ev("""
          T.q('[data-screen]').click(); await T.sleep(900);
          const r = {id: Home.modalId(), cls: document.getElementById('md').dataset.wclass, open: T.apply(), empty: T.q('[data-sc="list"]').textContent.trim()};
          const add = (dev, code) => T.q(`[data-add="${dev}"][data-code="${code}"]`).click();
          add('relay_1', ''); await T.sleep(100); r.added = T.apply(); r.rows1 = T.rows();
          r.disabled = T.q('[data-add="relay_1"][data-code=""]').disabled;
          T.q('[data-del="0"]').click(); await T.sleep(100); r.reverted = T.apply();
          add('relay_1', ''); const ch = T.q('[data-add="sensor_1"]:not([data-code=""])'); ch.click(); add('lamp_1', ''); await T.sleep(100);
          T.q('[data-down="0"]').click(); await T.sleep(100); r.moved = T.rows();
          const f = T.q('[data-sc="find"]'); f.value = 'lamp'; f.dispatchEvent(new Event('input', {bubbles: true})); await T.sleep(100);
          r.found = [...document.querySelectorAll('#md [data-sc="pick"] .rlabel')].map(e => e.textContent);
          f.value = ''; f.dispatchEvent(new Event('input', {bubbles: true}));
          document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})); await T.sleep(200);
          r.ask = document.querySelectorAll('.askbd').length; document.querySelector('.askbd [data-ask="cancel"]').click(); await T.sleep(100);
          T.take(); T.q('.applybtn').click(); await T.sleep(900);
          r.put = T.take(); r.after = T.apply(); r.stay = Home.modalId();
          const all = T.q('[data-sc="all"]'); all.click(); await T.sleep(100); r.roomsOn = T.apply();
          r.boxes = [...document.querySelectorAll('#md [data-room]')].map(c => [c.dataset.room, c.checked, c.disabled]);
          T.q('[data-room]').click(); await T.sleep(100);
          T.take(); T.q('.applybtn').click(); await T.sleep(900); r.put2 = T.take();
          r.ui = await (await fetch('/api/family/kid/screen', {headers: Home.authHeaders({})})).json();
          T.q('.closebtn').click(); await T.sleep(300); r.closed = Home.modalId(); r.asked = document.querySelectorAll('.askbd').length;
          return r;""")
        await page(390)
        out["phone390"] = await ev("""await T.phone(); const r = T.fits(); T.q('[data-screen]').click(); await T.sleep(900);
          r.screen = T.fits(); r.rows = T.rows(); return r;""")
    return out


def _house(tmp):
    house = tmp / "house"
    shutil.copytree(ROOT / "tests" / "fixtures", house, ignore=shutil.ignore_patterns(".git", "esphome", "voice", "*.db"))
    shutil.copytree(ROOT / "tests" / "ui_sweep_house", house, dirs_exist_ok=True)
    (house / "plugin-state" / "family").mkdir(parents=True, exist_ok=True)
    (house / "plugin-state" / "family" / "family_devices.json").write_text(json.dumps({"kid": {"name": "Kid", "sha256": "0" * 64}}))
    return house


@pytest.fixture(scope="module")
def got(tmp_path_factory):
    if not ui_sweep.CHROME:
        pytest.skip("no Chrome")
    mp = pytest.MonkeyPatch()
    mp.setattr(ui_sweep, "_cdp", _run)
    try:
        return ui_sweep.sweep(_house(tmp_path_factory.mktemp("fam")))
    finally:
        mp.undo()


def test_the_phone_s_app_settings_act_at_once(got):
    r = got["phone"]
    assert "js_error" not in r, r
    assert r["id"] == "__family__phone" and r["screen"] and r["prefs"] and r["kept"], r
    assert r["log"] == [["PUT", "/api/family/kid/prefs", {"debug": True}], ["PUT", "/api/family/kid/prefs", {"lang": "ru"}],
                        ["POST", "/api/family/kid/logrequest", None]], r
    assert r["wait"].startswith("Asked:"), r


def test_the_screen_window_applies_and_asks(got):
    r = got["screen"]
    assert "js_error" not in r, r
    assert r["id"] == "__family__screen" and r["cls"] == "a" and r["open"] == "off" and r["empty"].startswith("Nothing chosen"), r
    assert r["added"] == "on" and r["rows1"] == ["Relay 1 \u00b7 whole card"] and r["disabled"] is True and r["reverted"] == "off", r
    assert len(r["moved"]) == 3 and r["moved"][1] == "Relay 1 \u00b7 whole card" and r["moved"][2].startswith("Lamp"), r
    assert r["found"] and all("lamp" in x.lower() for x in r["found"]), r
    assert r["ask"] == 1, r                                                                       # Esc with changes asks
    (put,) = r["put"]
    assert put[0] == "PUT" and put[1] == "/api/family/kid/screen" and put[2]["rooms"] is None, r
    assert [i["dev"] for i in put[2]["items"]] == ["sensor_1", "relay_1", "lamp_1"] and put[2]["items"][1]["code"] == "", r
    assert r["after"] == "off" and r["stay"] == "__family__screen", r                            # saved: stays, nothing left to apply
    assert r["roomsOn"] == "on" and r["boxes"] and all(on and not dis for _id, on, dis in r["boxes"]), r
    (put2,) = r["put2"]
    assert isinstance(put2[2]["rooms"], list) and r["boxes"][0][0] not in put2[2]["rooms"], r    # the unticked room is not shown
    assert r["ui"]["rooms"] == put2[2]["rooms"] and [i["dev"] for i in r["ui"]["items"]] == ["sensor_1", "relay_1", "lamp_1"], r
    assert r["closed"] is None and r["asked"] == 0, r


# ---- a plug-in's tab as a page of the app: /?app=<tab id>, the key handed over by window.yashApp ----
PHONE_KEY = "yfd_page-test-key-0000000000000000000000"
GONE, LOST = "This phone may not see this page.", "No connection, reconnecting"
REFUSED, START = "The house no longer accepts this phone. Connect it again with a new QR.", "This page opens from the house app."
# before the page's scripts: every address asked, the service workers, and requests that fail while sessionStorage says so
PAGE_SPY = """(() => {
  const S = window.S = {ws: [], sw: 0, asked: []}, of = window.fetch, WS = window.WebSocket;
  window.WebSocket = function(u, p){ S.ws.push([String(u), p]); return S.sock = p === undefined ? new WS(u) : new WS(u, p); };
  window.WebSocket.prototype = WS.prototype;
  window.fetch = function(u, o){
    const path = String((u && u.url) || u).split('?')[0]; S.asked.push(String((u && u.url) || u));
    const bad = sessionStorage.getItem('t.fail');
    return bad && path === bad ? Promise.reject(new TypeError('no network')) : of.apply(this, arguments);
  };
  if(navigator.serviceWorker) navigator.serviceWorker.register = () => { S.sw++; return Promise.resolve(); };
  S.say = () => { const e = document.querySelector('#app [data-app]'); return e ? e.dataset.app + ': ' + e.firstChild.textContent : ''; };
  S.shows = e => !!e && e.getClientRects().length > 0;
  // whatever would let a person leave the tab or sign in: none may show
  S.more = () => ['#gearbtn', '#helpbtn', '#add-device-btn', '#navsearch', '.navblock', '#brandtitle', '#stx', '#hqsheet', '.hq-pop', '#si-code', '.signin']
    .filter(q => [...document.querySelectorAll(q)].some(S.shows));
})()"""


async def _pages_run(ws_url, url, safe=False):
    import ui_page
    import websockets
    out = {}
    origin, house_key = url.split("/?token=")
    async with websockets.connect(ws_url, max_size=None) as ws:
        n = 0
        bad_scripts = []                         # parts of the addresses of scripts that do not load now

        async def answer(m):
            nonlocal n
            if m.get("method") == "Fetch.requestPaused":
                p, n = m["params"], n + 1
                drop = any(x in p["request"]["url"] for x in bad_scripts)
                await ws.send(json.dumps({"id": n, "method": "Fetch.failRequest" if drop else "Fetch.continueRequest",
                                          "params": {"requestId": p["requestId"], **({"errorReason": "Failed"} if drop else {})}}))

        async def call(method, **params):
            nonlocal n
            n += 1
            mine = n
            await ws.send(json.dumps({"id": mine, "method": method, "params": params}))
            while True:
                m = json.loads(await asyncio.wait_for(ws.recv(), 60))
                if m.get("id") == mine:
                    return m.get("result", {})
                await answer(m)

        async def ev(js):
            r = await call("Runtime.evaluate", expression="(async () => JSON.stringify(await (async () => {" + js + "})()))()",
                           awaitPromise=True, returnByValue=True)
            assert not r.get("exceptionDetails"), json.dumps(r["exceptionDetails"])[:600]
            v = (r.get("result") or {}).get("value")
            return json.loads(v) if isinstance(v, str) else v

        async def wait(js, what, timeout=ui_page.HARD_S):
            await ui_page.wait(call, js, what, timeout)

        async def load(app, key=PHONE_KEY, theme="dark"):
            await ui_page._eval(call, "window.__uiStale = true")
            await call("Page.navigate", url=f"{origin}/?app={app}&lang=en")
            await wait("!window.__uiStale && document.readyState === 'complete' && window.yashApp && S.say()", "the page before its key")
            if key:
                await give(key, theme)

        async def give(key=PHONE_KEY, theme="dark"):
            await ev("return window.yashApp(" + json.dumps({"key": key, "theme": theme}) + ")")

        async def stored():
            return await ev("return [localStorage, sessionStorage].flatMap(s => Object.entries(s)).flat()")
        await ui_page.install(call)
        await call("Page.addScriptToEvaluateOnNewDocument", source=PAGE_SPY)
        await call("Emulation.setDeviceMetricsOverride", width=390, height=800, deviceScaleFactor=1, mobile=True)

        # 1. before the key: a sentence, no field, also with a key of the dashboard, a wall and View only stored in this browser
        await load("pagetest", key=None)
        await ev("for(const [k, v] of Object.entries({hs_token: " + json.dumps(house_key) + ", 'screen.wall': '1', 'view.only': '1'})) localStorage.setItem(k, v); return 1")
        await load("pagetest&token=" + house_key, key=None)
        await ui_page.settled(call)
        out["start"] = await ev("return {say: S.say(), inputs: document.querySelectorAll('#app input').length, more: S.more(), asked: S.asked.filter(u => u.includes('/api/')), "
                                "ws: S.ws.length, href: location.href, stored: localStorage.getItem('hs_token')}")
        out["house_key"] = house_key
        # 2. the key: the tab alone, no help tip over it, the focus stays in its field
        await give()
        await wait("document.activeElement === document.getElementById('pt-text')", "the tab with the focus in its field")
        tip = {"pop": False, "blur": False}
        t0 = await ev("return performance.now()")
        while await ev("return performance.now()") < t0 + 1500:
            now = await ev("return {pop: !!document.querySelector('.hq-pop'), blur: document.activeElement !== document.getElementById('pt-text')}")
            tip = {k: tip[k] or now[k] for k in tip}
            if any(tip.values()):
                break
            await asyncio.sleep(0.1)
        out["tip"] = {**tip, "stored": await ev("return localStorage.getItem('help.tip')"),
                      "asked": await ev("return Home.help.pop('header.settings')")}
        await wait("document.getElementById('conn').classList.contains('live')", "the live link")
        out["shown"] = await ev("""openSettings(); location.hash = '#settings/lang'; openHelp(); await __ui.frames(); const r = {more: S.more()};
          history.replaceState(null, '', location.pathname + location.search);
          Home.openTab('fav'); await __ui.frames();
          return Object.assign(r, {box: S.shows(document.getElementById('pt-box')), more2: S.more(), kids: document.getElementById('app').children.length, wall: document.body.classList.contains('wallpanel'),
            locked: document.body.classList.contains('viewonly'), href: location.href, title: document.title, sw: S.sw, ws: S.ws, asked: S.asked})""")
        out["stored"] = await stored()
        # 3. Back closes the window first, then says there is nothing left; an unsaved question is cancelled first
        out["back"] = await ev("""document.getElementById('pt-open').click(); const r = [Home.modalId(), yashAppBack(), Home.modalId(), yashAppBack()];
          document.getElementById('pt-open').click(); Home.form({save: async () => {}}); document.getElementById('pt-in').value = 'x';
          r.push(yashAppBack()); await __ui.frames(); r.push(document.querySelectorAll('.askbd').length, yashAppBack());
          r.push(document.querySelectorAll('.askbd').length, Home.modalId()); Home.closeModal();
          const q = document.createElement('div'); q.className = 'askbd'; document.body.append(q); r.push(yashAppBack(), yashAppBack()); q.remove(); return r""")
        # 4. the theme, also changed later
        out["theme"] = await ev("""const bg = () => getComputedStyle(document.body).backgroundColor, r = [bg()];
          yashApp({theme: 'light'}); r.push(bg()); yashApp({theme: 'dark'}); r.push(bg()); return r""")
        # 5. the tab goes while it is open, the sentence stays; it comes back; a typed text outlives a soft reload
        soft = "(window.dispatchEvent(new Event('focus')), %s)"
        await wait("(document.getElementById('pt-text').value = 'typed', true)", "a typed text")
        await ev("S.asked.length = 0; return 1")
        await wait(soft % "S.asked.filter(u => u.includes('/api/pagetest')).length > 0", "a soft reload")
        await ui_page.settled(call)
        out["typed"] = await ev("return document.getElementById('pt-text').value")
        await ev("window.__pageOff = true; return 1")
        await wait(soft % "S.say()", "the sentence of a tab that went")
        out["went"] = [await ev("return S.say()"), await ev("Home.refresh(); Home.openTab('fav'); await Home.reloadDevices(); await __ui.frames(); return S.say()")]
        await ev("window.__pageOff = false; return 1")
        await wait(soft % "document.getElementById('pt-box')", "the tab back")
        # 6. a reload waits for the key again
        await ev("window.__uiStale = true; location.reload(); return 1")
        await wait("!window.__uiStale && document.readyState === 'complete' && window.yashApp && S.say()", "the reloaded page")
        out["reloaded"] = [await ev("return S.say()"), await ev("return location.search")]
        # 7. a tab that is a grid of devices; pages this phone may not see
        await load("pagegrid")
        await wait("document.querySelector('#app .card[data-dev]') && __ui.messages > 0", "the grid with its states")
        out["grid"] = await ev("return {cards: document.querySelectorAll('#app .card[data-dev]').length, more: S.more()}")
        for app in ("map", "nosuchtab", "", "Bad%20id"):
            await load(app)
            await wait("/^gone/.test(S.say())", f"the sentence of ?app={app}")
            out["not:" + app] = await ev("return {say: S.say(), more: S.more(), inputs: document.querySelectorAll('#app input').length}")
        # 8. lost is not refused: the device list, the plug-in list and the plug-in's script fail for a while, then come
        for what in ("/api/devices", "/api/plugins"):
            await load("pagetest", key=None)
            await ev("sessionStorage.setItem('t.fail', " + json.dumps(what) + "); return 1")
            await give()
            await wait("/^(lost|gone)/.test(S.say())", what + " fails")
            out["lost:" + what] = await ev("const say = S.say(); sessionStorage.removeItem('t.fail'); return say")
            if what == "/api/plugins":           # the page loads itself anew and waits for the key
                await wait("/^start/.test(S.say())", "the page to load itself anew")
                await give()
            await wait("document.getElementById('pt-box')", "the tab after " + what)
        await load("pagetest", key=None)
        await call("Fetch.enable", patterns=[{"urlPattern": "*/plugins/pagetest/ui.js*"}])
        bad_scripts.append("/plugins/pagetest/ui.js")
        await give()
        await wait("/^(lost|gone)/.test(S.say())", "the script fails")
        out["lost:script"] = [await ev("return S.say()")]
        await wait("/^start/.test(S.say())", "the page to load itself anew")
        out["tries"] = await ev("return sessionStorage.getItem('app.tries')")
        await ev("sessionStorage.setItem('app.tries', '5'); return 1")       # after the fifth time it stops and says so
        await give()
        await wait("/^failed/.test(S.say())", "the end of the tries")
        out["lost:script"].append(await ev("return S.say()"))
        bad_scripts.clear()
        await ev("window.__uiStale = true; document.querySelector('#app [data-app] button').click(); return 1")
        await wait("!window.__uiStale && window.yashApp && /^start/.test(S.say())", "Try again")
        await give()
        await wait("document.getElementById('pt-box')", "the tab after its script")
        out["tries2"] = await ev("return sessionStorage.getItem('app.tries')")
        await call("Fetch.disable")
        # 9. the phone is revoked while the page is open
        await wait("document.getElementById('conn').classList.contains('live')", "the live link")
        out["revoke"] = await ev("const r = await fetch('/api/family/revoke', {method: 'POST', headers: {'Content-Type': 'application/json', Authorization: 'Bearer "
                                 + house_key + "'}, body: JSON.stringify({name: 'page'})}); return r.status")
        # the link is cut too: its next try is due in 1-1.5 s, and the refusal comes before it
        await ev("""document.getElementById('pt-open').click(); const cut = new Promise(r => S.sock.addEventListener('close', r)); S.sock.close(); await cut;
          await Home.api('/api/devices').catch(() => {}); return 1""")
        await wait("/^refused/.test(S.say())", "the refusal")
        out["refused"] = await ev("Home.refresh(); await __ui.frames(); return {say: S.say(), more: S.more(), inputs: document.querySelectorAll('#app input').length, "
                                  "modal: Home.modalId(), conn: S.shows(document.getElementById('conn'))}")
        tried = await ev("return S.ws.length")
        t0 = await ev("return performance.now()")
        while await ev("return performance.now()") < t0 + 2000 and await ev("return S.ws.length") == tried:
            await asyncio.sleep(0.1)
        await ev("S.asked.length = 0; Home.refresh(); await __ui.frames(); return 1")
        out["quiet"] = [await ev("return S.ws.length") - tried, await ev("return S.asked")]
        out["stored_end"] = await stored()
        # 10. the ordinary dashboard in the same browser: its first-visit tip shows, and the switch of the pages is there
        await ev("localStorage.removeItem('screen.wall'); localStorage.removeItem('view.only'); return 1")
        await call("Emulation.setDeviceMetricsOverride", width=1280, height=860, deviceScaleFactor=1, mobile=False)
        await ui_page.goto(call, url, "DASH")
        await wait("document.querySelector('.hq-pop[data-hq=\"help.tip\"]')", "the first-visit tip of the dashboard")
        out["dash_ws"] = await ev("return S.ws.map(w => w[1] === undefined)")
        await ev("openSettings('family', 'app'); return 1")
        await wait("document.getElementById('fam-pages') && document.getElementById('fam-pages').onchange", "the switch")
        m = await ui_page.mark(call)
        was = await ev("const c = document.getElementById('fam-pages'), was = c.checked; c.click(); return was")
        await wait(f"__ui.done('PUT', '/api/family/settings', {m}) > 0", "the switch saved")
        await ui_page.goto(call, url, "DASH")
        await ev("openSettings('family', 'app'); return 1")
        await wait("document.getElementById('fam-pages') && document.getElementById('fam-pages').onchange", "the switch again")
        out["switch"] = [was, await ev("return document.getElementById('fam-pages').checked"),
                         await ev("return (await Home.api('/api/family/settings')).app_pages")]
    return out


@pytest.fixture(scope="module")
def paged(tmp_path_factory):
    if not ui_sweep.CHROME:
        pytest.skip("no Chrome")
    house = _house(tmp_path_factory.mktemp("page"))
    (house / "plugin-state" / "family" / "family_devices.json").write_text(json.dumps(
        {"page": {"name": "Page", "sha256": hashlib.sha256(PHONE_KEY.encode()).hexdigest()}}))
    mp = pytest.MonkeyPatch()
    mp.setattr(ui_sweep, "_cdp", _pages_run)
    try:
        return ui_sweep.sweep(house, extra=ROOT / "tests" / "page_plugin" / "pagetest")
    finally:
        mp.undo()


def test_a_page_of_the_app_waits_for_its_key_and_asks_for_none(paged):
    r = paged["start"]
    assert r["say"] == "start: " + START and r["inputs"] == 0 and r["more"] == [], r
    assert r["asked"] == [] and r["ws"] == 0 and paged["house_key"] not in r["href"] and "app=pagetest" in r["href"], r
    assert r["stored"] == paged["house_key"], r                              # the dashboard's own key: neither used nor touched
    assert paged["reloaded"] == ["start: " + START, "?app=pagetest"]


def test_a_page_of_the_app_draws_its_tab_and_nothing_else(paged):
    r = paged["shown"]
    assert r["box"] and r["kids"] == 1 and r["more"] == [] and r["more2"] == [] and not r["wall"] and not r["locked"], r
    assert paged["grid"]["cards"] > 0 and paged["grid"]["more"] == [], paged["grid"]


def test_no_help_tip_in_a_page_of_the_app_and_the_dashboard_keeps_its_own(paged):
    assert paged["tip"] == {"pop": False, "blur": False, "stored": None, "asked": False}, paged["tip"]     # the control: step 10 waits for the tip


def test_the_key_of_a_page_stays_in_its_memory(paged):
    r = paged["shown"]
    coded = base64.urlsafe_b64encode(PHONE_KEY.encode()).decode().rstrip("=")
    for text in (r["href"], r["title"], *r["asked"], *[u for u, _p in r["ws"]], *paged["stored"], *paged["stored_end"]):
        assert PHONE_KEY not in text and coded not in text, text
    assert r["ws"] and all("?" not in u and p == ["yash", "yash.key." + coded] for u, p in r["ws"]), r["ws"]
    assert r["sw"] == 0
    assert paged["dash_ws"] and all(paged["dash_ws"])                       # the dashboard's link is as it was: no subprotocol


def test_back_closes_what_is_open_in_the_page_first(paged):
    assert paged["back"] == ["__pagetest__", True, None, False, True, 1, True, 0, "__pagetest__", True, False], paged["back"]


def test_a_page_follows_the_light_and_dark_of_the_phone(paged):
    dark, light, again = paged["theme"]
    assert dark == again == "rgb(14, 17, 22)" and light == "rgb(255, 255, 255)", paged["theme"]


def test_a_page_the_phone_may_not_see_says_so_and_keeps_saying_it(paged):
    assert paged["went"] == ["gone: " + GONE] * 2 and paged["typed"] == "typed", paged["went"]
    for app in ("map", "nosuchtab", "", "Bad%20id"):
        assert paged["not:" + app] == {"say": "gone: " + GONE, "more": [], "inputs": 0}, app


def test_a_lost_connection_is_not_told_as_a_missing_right(paged):
    assert paged["lost:/api/devices"] == paged["lost:/api/plugins"] == "lost: " + LOST, paged
    assert paged["lost:script"] == ["lost: " + LOST, "failed: This page did not load."], paged["lost:script"]
    assert paged["tries"] == "1" and paged["tries2"] == "0", paged


def test_a_revoked_phone_is_told_and_nothing_tries_again(paged):
    r = paged["refused"]
    assert paged["revoke"] == 200 and r["say"] == "refused: " + REFUSED, r
    assert r["inputs"] == 0 and r["more"] == [] and r["modal"] is None and r["conn"] is False, r
    assert paged["quiet"] == [0, []], paged["quiet"]


def test_the_switch_of_the_pages_is_saved(paged):
    assert paged["switch"] == [True, False, False], paged["switch"]


def test_the_phone_window_and_the_screen_fit_a_phone(got):
    r = got["phone390"]
    assert "js_error" not in r, r
    for k in (r, r["screen"]):
        assert k["inside"] and k["clear"] and not k["hscroll"], r
    assert len(r["rows"]) == 3, r                                                                 # the saved screen comes back
