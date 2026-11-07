"""Names as drawn, in a real (headless) Chrome on the sweep's house, every plug-in on: Russian as this screen's language and a dictionary
that knows every name of the house. A real house draws them as stored; then the page is told it is a restricted house that opened ru
(the server stays open, so every window can load): each surface draws the dictionary's word, the search finds both, what is stored and
what is sent stays the English name. "RU " and the name backwards stand in for the Russian."""
import asyncio
import json
import pathlib
import re
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
PREP = """(async () => {
  const post = (u, b, m) => Home.api(u, {method: m || 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)});
  const r = await post('/api/rooms', {name: 'Kitchen'}), dev = Home.devices().find(d => (d.controls || []).some(c => c.kind === 'switch'));
  await post('/api/rooms/' + encodeURIComponent(r.room.id), {devices: [dev.id]}, 'PUT');
  const m = await Home.api('/api/map');
  const poly = [{x: .1, y: .1}, {x: .9, y: .1}, {x: .9, y: .9}, {x: .1, y: .9}];
  await post('/api/map', {rev: m.rev, rooms: [{id: 'z1', name: 'Kitchen', house_room: r.room.id, poly}], walls: m.walls || [], openings: m.openings || [], links: [],
    items: [{id: 'i1', kind: 'device', dev: dev.id, name: '', type: '', x: .3, y: .3, room: ''}, {id: 'i2', kind: 'load', dev: '', name: 'Star lamp', type: 'lamp', x: .7, y: .7, room: ''}]}, 'PUT');
  await post('/api/favorites/lamp_1/' + encodeURIComponent(Home.devices().find(d => d.id === 'lamp_1').controls[0].code), {alias: 'Lamp 1 \\u00b7 Zed'}, 'PUT');
  await Home.reloadDevices(); await Home.refreshTabs();
  window.__sent = []; const was = window.fetch;
  window.fetch = (u, o) => { if(o && o.method && o.method !== 'GET') window.__sent.push(String(u) + ' ' + String(o.body || '')); return was(u, o); };
  const ir = await Home.api('/api/ir/remotes').catch(() => []);
  window.__names = [...Home.devices().map(d => d.name), ...Home.rooms().map(x => x.name), 'Star lamp', ...(ir.remotes || ir || []).map(x => x.name)];
  for(const n of window.__names) I18N.ru[n] = 'RU ' + [...n].reverse().join('');
  Home.openTab('room:' + r.room.id);
  return JSON.stringify({room: r.room.id, dev: dev.id, name: dev.name, lang: I18N_LANG}); })()"""
HELP = """window.__leaks = el => window.__names.filter(n => (el ? el.innerText : '').includes(n));       // a name of the house drawn as stored
  window.__wait = ms => new Promise(r => setTimeout(r, ms)); '{}'"""
DRAWN = """((dev, room) => { const c = document.querySelector('#c_' + CSS.escape(dev));
  return JSON.stringify({card: c.querySelector('.name').textContent.trim(), label: c.getAttribute('aria-label'), meta: c.querySelector('.meta').textContent,
    tab: document.querySelector('[data-tab="room:' + room + '"]').firstChild.textContent, show: Home.showName('Kitchen')}); })"""
RESTRICT = "(() => { window.RESTRICTED = true; window.RESTRICTED_LANGS = ['ru']; Home.refresh(); return '{}'; })()"
SEARCH = """(async () => { const f = document.getElementById('navsearch'), hits = async s => { f.value = s; f.dispatchEvent(new Event('input', {bubbles: true})); await __wait(400);
    return document.querySelectorAll('#app .card').length; };
  const shown = await hits('ru nehctik'), stored = await hits('kitchen'), none = await hits('zzzz'); await hits('');
  return JSON.stringify({shown, stored, none}); })()"""
MODAL = """(async dev => { Home.openDevice(dev); await __wait(500); const q = s => document.querySelector(s), room = q('#m_room');
  const out = {title: q('#m_name_txt').textContent, room: [...room.options].find(o => o.selected).textContent, value: room.value};
  q('#m_ren_dev').click(); await __wait(300);
  out.rename = q('#ask .askin').value; q('#ask [data-ask="cancel"]').click(); await __wait(200);
  q('#m_fav').click(); await __wait(400); Home.closeModal();
  return JSON.stringify(out); })"""
FAV = """(async () => { Home.openTab('fav'); await __wait(500); return JSON.stringify({alias: [...document.querySelectorAll('#app .alias')].map(a => a.textContent.trim()).sort()}); })()"""
RULE = """(() => { const r = {id: 'x', kind: 'inching', enabled: true, when: [{type: 'state', device: 'relay_1', device_name: 'Relay 1', label: 'on'}], conditions: [],
    then: [{type: 'device', device: 'lamp_1', device_name: 'Lamp 1', action: 'on', after: 5}]};
  const c = Home.ruleCard(r); document.body.append(c); const t = c.innerText; c.remove(); return JSON.stringify({text: t}); })()"""
MAP = """(async () => { Home.openTab('p:map'); await __wait(3000); const a = document.getElementById('app');
  return JSON.stringify({zones: [...a.querySelectorAll('svg text[data-z]')].map(t => t.textContent), leaks: __leaks(a), lamp: (a.querySelector('[data-id="i2"]') || {}).textContent.trim()}); })()"""
PAGE = "(async id => { openSettings(id); await __wait(1500); const b = document.querySelector('#stx .stx-body'); return JSON.stringify({leaks: __leaks(b), rows: b.querySelectorAll('.row').length}); })"
FILTER = """(async () => { const b = document.querySelector('#stx .stx-body'), f = b.querySelector('.stx-dq'), rows = async s => { f.value = s; f.dispatchEvent(new Event('input', {bubbles: true})); await __wait(300);
    return b.querySelectorAll('.stx-dev').length; };
  const out = {shown: await rows('1 yaler'), stored: await rows('relay 1'), none: await rows('zzzz')}; await rows(''); return JSON.stringify(out); })()"""
HISTORY = """(async () => { const b = document.querySelector('#stx .stx-body'), o = [...b.querySelectorAll('[data-h="room"] option')].find(x => x.value === 'Kitchen');
  const seen = []; const was = Home.api; const f = window.fetch; window.fetch = (u, x) => { seen.push(String(u)); return f(u, x); };
  const q = b.querySelector('[data-h="q"]'); q.value = 'RU nehctiK'; q.dispatchEvent(new Event('input', {bubbles: true})); await __wait(900); window.fetch = f;
  return JSON.stringify({text: o && o.textContent, value: o && o.value, device: [...b.querySelectorAll('[data-h="device"] option')].map(x => x.textContent).filter(Boolean)[1],
    asked: seen.filter(u => u.includes('/api/history')).pop() || ''}); })()"""
IR = """(async () => { Home.openTab('p:ir'); await __wait(1500); const a = document.getElementById('app'); const out = {leaks: __leaks(a), remote: (a.querySelector('[data-ir] .name') || {}).textContent};
  a.querySelector('[data-act="ren-blaster"]').click(); await __wait(300); const f = document.querySelector('#ask .askin'); out.rename = f.value;
  document.querySelector('#ask [data-ask="cancel"]').click(); return JSON.stringify(out); })()"""
KEEP = "(dev => JSON.stringify({stored: Home.devices().find(d => d.id === dev).name, roomOf: Home.roomOf(dev), rooms: Home.rooms().map(r => r.name), sent: window.__sent}))"


async def _run(ws_url: str, url: str, safe: bool = False) -> dict:
    import websockets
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
            if "exceptionDetails" in r:
                raise AssertionError(json.dumps(r["exceptionDetails"])[:600])
            v = (r.get("result") or {}).get("value")
            return json.loads(v) if isinstance(v, str) else {}

        await call("Emulation.setDeviceMetricsOverride", width=1280, height=800, deviceScaleFactor=1, mobile=False)
        await call("Page.navigate", url=url + "&lang=ru")
        await asyncio.sleep(5)
        p = await ev(PREP)
        await ev(HELP)
        await asyncio.sleep(0.5)
        dev, args = json.dumps(p["dev"]), f"({json.dumps(p['dev'])}, {json.dumps(p['room'])})"
        out = {"prep": p, "real": await ev(DRAWN + args), "real_rule": await ev(RULE)}
        await ev(RESTRICT)
        await asyncio.sleep(0.5)
        out["drawn"] = await ev(DRAWN + args)
        out["search"] = await ev(SEARCH)
        await ev(f"(() => {{ Home.openTab('room:' + {json.dumps(p['room'])}); return '{{}}'; }})()")
        out["modal"] = await ev(MODAL + f"({dev})")
        out["fav"] = await ev(FAV)
        out["rule"] = await ev(RULE)
        out["map"] = await ev(MAP)
        out["ir"] = await ev(IR)
        out["devices"] = await ev(PAGE + "('devices')")
        out["filter"] = await ev(FILTER)
        out["history_page"] = await ev(PAGE + "('history')")
        out["history"] = await ev(HISTORY)
        out["keep"] = await ev(KEEP + f"({dev})")
        return out


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_names_are_drawn_in_the_language_and_stay_english_underneath(monkeypatch):
    sys.path.insert(0, str(ROOT / "tests"))
    import ui_sweep
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    r = ui_sweep.sweep()
    assert r["prep"]["lang"] == "ru" and r["prep"]["name"] == "Relay 1", r
    assert r["real"] == {"card": "Relay 1", "label": r["real"]["label"], "meta": "Kitchen", "tab": "Kitchen", "show": "Kitchen"}, r      # a real house: the key is there, unused
    assert r["real"]["label"].startswith("Relay 1") and "Relay 1" in r["real_rule"]["text"] and "RU" not in r["real_rule"]["text"], r
    assert r["drawn"]["card"] == "RU 1 yaleR" and r["drawn"]["label"].startswith("RU 1 yaleR") and r["drawn"]["meta"] == r["drawn"]["tab"] == r["drawn"]["show"] == "RU nehctiK", r
    assert r["search"] == {"shown": 1, "stored": 1, "none": 0} and r["filter"] == {"shown": 1, "stored": 1, "none": 0}, r
    assert r["modal"] == {"title": "RU 1 yaleR", "room": "RU nehctiK", "value": r["prep"]["room"], "rename": "Relay 1"}, r      # a rename starts from the name itself
    assert r["fav"]["alias"] == ["RU 1 pmaL \u00b7 Zed", "RU 1 yaleR"], r                   # "device \u00b7 channel": the parts on their own
    assert r["rule"]["text"].count("RU 1 pmaL") == 2 and "RU 1 yaleR" in r["rule"]["text"] and not re.search("Relay 1|Lamp 1", r["rule"]["text"]), r      # the title and the chips
    assert r["map"] == {"zones": ["RU nehctiK"], "leaks": [], "lamp": "RU pmal ratS"}, r
    assert r["ir"]["leaks"] == [] and r["ir"]["remote"].startswith("RU ") and r["ir"]["rename"] == "Living room IR blaster", r
    assert r["devices"]["leaks"] == [] and r["devices"]["rows"] > 3 and r["history_page"]["leaks"] == [], r
    assert r["history"]["text"] == "RU nehctiK" and r["history"]["value"] == "Kitchen", r     # the filter asks for the stored room
    assert r["history"]["device"].startswith("RU ") and "q=Kitchen" in r["history"]["asked"], r
    assert r["keep"]["stored"] == "Relay 1" and r["keep"]["roomOf"] == "Kitchen" and r["keep"]["rooms"] == ["Kitchen"], r
    assert any('"alias":"Relay 1"' in x for x in r["keep"]["sent"]) and not any("RU " in x for x in r["keep"]["sent"]), r      # the shared house gets the English name
