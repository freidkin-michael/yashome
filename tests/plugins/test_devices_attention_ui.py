"""Settings -> All devices -> Attention on a real page of the sweep's house, /api/devices/attention answered by a fake in the
page: the 4th tab after Forgotten, its count on it (red while something is gone, amber else); the house's radios on top in
their own group; each device a red or amber dot, its name (a click opens its card), its room, its reasons in short words with
"since HH:MM" or "N days"; the icons pair (POST /api/zigbee/reach/pair), Names (that tab) and the card; nothing to look at:
one line and no count. At 1280 and at 390 px (no sideways scroll), in English, Russian and Hebrew."""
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
PROBE = """(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms)), sent = [], opened = [], toasts = [], now = Date.now() / 1000;
  const DATA = {items: [
    {id: 'gone', name: 'Thread bedroom', room: 'Bedroom', transport: 'thread', level: 'bad', why: ['offline'], args: {}, since: now - 12 * 86400 - 60, actions: []},
    {id: 'mute', name: 'Porch plug', room: 'Porch', transport: 'z2m', level: 'bad', why: ['no_reply', 'battery'], args: {battery: [10]}, since: now - 3600, actions: ['pair']},
    {id: '0x0000000029aabbcc', name: '0x0000000029aabbcc', room: 'Hall', transport: 'z2m', level: 'warn', why: ['no_name', 'signal'], args: {signal: [20]}, since: null, actions: ['names']},
    {id: 'lost', name: 'Spare lamp', room: '', transport: 'z2m', level: 'warn', why: ['no_room'], args: {}, since: null, actions: ['card']}],
    infra: [{id: 'thread:dell', state: 'warn', title: 'Thread border router {0}', detail: '', fix: '', args: ['Dell'], link: '', cmd: ''}]};
  let answer = DATA;
  const orig = Home.api;
  Home.api = async (path, opts) => {
    if(path.startsWith('/api/devices/attention')) return JSON.parse(JSON.stringify(answer));
    if(path.startsWith('/api/zigbee/reach/pair')){ sent.push([path, opts && opts.method, JSON.parse(opts.body)]); return {open: true, remaining: 60}; }
    return orig(path, opts);
  };
  Home.openDevice = id => opened.push(id);
  Home.toast = t => toasts.push(t);
  const T = (k, ...a) => Home.i18n(k, ...a), q = s => document.querySelector('#stx ' + s), qa = s => [...document.querySelectorAll('#stx ' + s)];
  const colorOf = v => { const s = document.createElement('span'); s.style.color = v; document.body.append(s); const c = getComputedStyle(s).color; s.remove(); return c; };
  const out = {red: colorOf('var(--bad)'), amber: colorOf('var(--on)'), words: {}};
  // the next step's condition; when it never comes the assertions on what was read report it
  const soon = (fn, what) => __ui.until(fn, what, {soft: true}), calm = m => __ui.settled({since: m});
  const tab = () => q('.stx-own [data-t="attention"]');
  let m = __ui.mark(); openSettings('devices', 'main'); await soon(() => tab() && tab().dataset.n, 'the count on the tab'); await calm(m);
  out.tabs = qa('.stx-own [data-t]').map(b => b.dataset.t);
  out.countOnList = tab() ? [tab().dataset.n || '', getComputedStyle(tab(), '::after').content, getComputedStyle(tab(), '::after').backgroundColor] : null;
  out.tabText = tab() ? tab().textContent : null;
  m = __ui.mark(); openSettings('devices', 'attention'); await soon(() => q('.stx-attn-row'), 'the rows'); await calm(m);
  out.countOnTab = tab() ? tab().dataset.n || '' : null;
  out.help = !!q('#st-attn');
  const rows = qa('.stx-attn-row');
  out.rows = rows.map(r => ({id: r.dataset.id || r.dataset.hid, infra: r.classList.contains('stx-attn-infra'), text: r.textContent.replace(/\\s+/g, ' ').trim(),
    dot: getComputedStyle(r.querySelector('.stx-attn-dot')).color, acts: [...r.querySelectorAll('[data-act]')].map(b => [b.dataset.act, !!b.querySelector('svg'), b.textContent.trim(), b.title])}));
  out.groups = qa('.stx-attn h3').map(h => h.textContent);
  const hm = t => { const d = new Date(t * 1000); return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0'); };
  out.want = {since: T('since {0}', hm(now - 3600)), days: T('{0} days', 12), offline: T('offline'), noreply: T('not answering'), battery: T('battery {0}%', 10),
    signal: T('weak signal'), noname: T('no name'), noroom: T('no room'), attention: T('Attention'), none: T('Nothing needs attention'),
    pair: T('Open for pairing'), names: T('Names'), card: T('Open the card'), radios: T('Radios and bridges'), devices: T('Devices')};
  for(const k of ['since {0}', '{0} days', 'battery {0}%', 'weak signal', 'no name', 'Attention', 'Nothing needs attention', 'Open for pairing', 'Open the card', 'Radios and bridges'])
    out.words[k] = T(k, '1');
  out.lang = window.I18N_LANG;
  const page = q('.stx-page');
  out.sideways = [document.documentElement.scrollWidth - innerWidth, page ? page.scrollWidth - page.clientWidth : 0, ...rows.map(r => r.getBoundingClientRect().right - innerWidth)];
  out.width = innerWidth;
  const name = q('.stx-attn-row[data-id="gone"] [data-open]'); if(name) name.click(); await __ui.frames();
  const pair = q('.stx-attn-row[data-id="mute"] [data-act="pair"]'); if(pair) pair.click(); await sleep(400);   /* # fixed wait: no second request or toast */
  const card = q('.stx-attn-row[data-id="lost"] [data-act="card"]'); if(card) card.click(); await __ui.frames();
  out.opened = opened.slice(); out.sent = sent; out.toasts = toasts.slice();
  m = __ui.mark(); const names = q('.stx-attn-row[data-id="0x0000000029aabbcc"] [data-act="names"]'); if(names) names.click();
  await soon(() => location.hash === '#settings/devices/names', 'the Names tab'); await calm(m);
  out.hashAfterNames = location.hash;
  answer = {items: [], infra: []};
  m = __ui.mark(); openSettings('devices', 'attention');
  await soon(() => q('.stx-attn-none') && !(tab() && tab().dataset.n), 'the empty list with no count'); await calm(m);
  out.empty = [qa('.stx-attn-row').length, (q('.stx-attn-none') || {}).textContent || '', tab() ? tab().dataset.n || '' : null,
               tab() ? getComputedStyle(tab(), '::after').content : null];
  return JSON.stringify(out); })()"""
RUNS = (("en", 1280), ("en", 390), ("ru", 1280), ("he", 390))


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
                m = json.loads(await asyncio.wait_for(ws.recv(), 30))
                if m.get("id") == n:
                    return m.get("result", {})
        await ui_page.install(call)
        for lang, width in RUNS:
            await call("Emulation.setDeviceMetricsOverride", width=width, height=900, deviceScaleFactor=1, mobile=width < 700)
            await call("Page.navigate", url=url)
            await ui_page.wait(call, "location.protocol === 'http:' && document.readyState === 'complete'", "the first load")
            await call("Runtime.evaluate", expression=f"localStorage.setItem('lang', '{lang}')")
            await ui_page.goto(call, url, "DASH")
            r = await call("Runtime.evaluate", expression=PROBE, awaitPromise=True, returnByValue=True)
            out[f"{lang}{width}"] = json.loads((r.get("result") or {}).get("value") or "{}") or {"error": json.dumps(r)[:600]}
    return out


@pytest.fixture(scope="module")
def pages():
    if CHROME is None:
        pytest.skip("no Chrome here")
    sys.path.insert(0, str(ROOT / "tests"))
    import ui_sweep
    mp = pytest.MonkeyPatch()
    mp.setattr(ui_sweep, "_cdp", _run)
    try:
        yield ui_sweep.sweep()
    finally:
        mp.undo()


@pytest.mark.parametrize("run", [f"{lang}{w}" for lang, w in RUNS])
def test_the_attention_tab_its_count_rows_colours_and_actions(pages, run):
    r = pages[run]
    assert "error" not in r, r
    w = r["want"]
    assert r["tabs"][-2:] == ["forgotten", "attention"], r["tabs"]
    assert r["tabText"] == w["attention"]
    assert r["countOnList"][0] == "5" and "5" in r["countOnList"][1] and r["countOnList"][2] == r["red"], r["countOnList"]
    assert r["countOnTab"] == "5" and r["help"]
    ids = [x["id"] for x in r["rows"]]
    assert ids == ["thread:dell", "gone", "mute", "0x0000000029aabbcc", "lost"], ids          # the radios on top
    assert [x["infra"] for x in r["rows"]] == [True, False, False, False, False]
    assert r["groups"] == [w["radios"], w["devices"]]
    rows = {x["id"]: x for x in r["rows"]}
    assert [rows[i]["dot"] for i in ids] == [r["amber"], r["red"], r["red"], r["amber"], r["amber"]]
    assert "Dell" in rows["thread:dell"]["text"]
    g, m, a, lost = rows["gone"]["text"], rows["mute"]["text"], rows["0x0000000029aabbcc"]["text"], rows["lost"]["text"]
    assert "Thread bedroom" in g and "Bedroom" in g and w["offline"] in g and w["days"] in g, g
    assert w["noreply"] in m and w["battery"] in m and w["since"] in m and "Porch" in m, m
    assert w["noname"] in a and w["signal"] in a and "Hall" in a, a
    assert w["noroom"] in lost, lost
    assert rows["gone"]["acts"] == []
    for rid, act, title in (("mute", "pair", w["pair"]), ("0x0000000029aabbcc", "names", w["names"]), ("lost", "card", w["card"])):
        assert rows[rid]["acts"] == [[act, True, "", title]], rows[rid]["acts"]       # an icon, no words: the title says it
    assert r["opened"] == ["gone", "lost"], r["opened"]
    assert r["sent"] == [["/api/zigbee/reach/pair", "POST", {"id": "mute"}]] and len(r["toasts"]) == 1, r
    assert r["hashAfterNames"] == "#settings/devices/names"
    assert r["empty"][0] == 0 and r["empty"][1] == w["none"] and r["empty"][2] == "" and r["empty"][3] in ("none", "normal", ""), r["empty"]
    assert max(r["sideways"]) <= 1, (r["width"], r["sideways"])


def test_russian_and_hebrew_have_their_own_words(pages):
    for run, lang in (("ru1280", "ru"), ("he390", "he")):
        r = pages[run]
        assert r["lang"] == lang
        same = [k for k, v in r["words"].items() if v == k.replace("{0}", "1")]
        assert not same, (lang, same)
    assert pages["en1280"]["words"]["Attention"] == "Attention"
