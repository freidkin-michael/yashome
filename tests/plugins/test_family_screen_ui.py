"""Family -> phone in a real page (the sweep's temp house, one paired phone, a room): the app's settings act at once (prefs, the log
request); Screen... is a window with Apply and Exit: Apply off until something changes and again when it is reverted, add / move /
remove, the rooms the phone shows, the PUT as the app's screen reads it; 1280 and 390 wide. Nothing reaches a real phone."""
import asyncio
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


def test_the_phone_window_and_the_screen_fit_a_phone(got):
    r = got["phone390"]
    assert "js_error" not in r, r
    for k in (r, r["screen"]):
        assert k["inside"] and k["clear"] and not k["hscroll"], r
    assert len(r["rows"]) == 3, r                                                                 # the saved screen comes back
