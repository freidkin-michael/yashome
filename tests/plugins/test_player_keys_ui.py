"""A player's card on the Films tab of a real page of the sweep's house, /api/player answered by a fake in the page: its TV's
power key is the first of the row of keys, no divider after it, green while the TV is on; Mute is yellow while the sound is
off; the keys are lighter than the card (human 21.11: "too dark"); a player that does not answer keeps its TV's power key;
a press sends POST /api/player/{pid}/tv {on}. The keys are touch size (44 px and more, icons 22 px and more) and spread over
the card's width at 1280 (human 21.11: "plenty of room - why squeeze the keys?"); at 390 a playing player's long row wraps
inside its card with no sideways scroll."""
import asyncio
import json
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
LIVING = {"id": "living", "name": "living", "kind": "player", "tv": "tv_living", "tv_name": "TV LG", "tv_on": True, "input": "HDMI 3",
          "state": {"idle": True, "volume": 40, "mute": True}, "error": None, "watching": None}
DOWN = {"id": "bed", "name": "bed", "kind": "player", "tv": "tv_bed", "tv_name": "TV Bed", "tv_on": False, "input": "",
        "state": None, "error": "the player is not running", "watching": None}
PLAY = {"id": "play", "name": "play", "kind": "player", "tv": "tv_play", "tv_name": "TV Play", "tv_on": True, "input": "HDMI 1",
        "state": {"idle": False, "pause": False, "pos": 60, "duration": 3000, "volume": 30, "mute": False, "title": "A film"},
        "error": None, "watching": {"season": 1, "episode": 2, "duration": 3000}}
PROBE = """(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms)), sent = [], PS = %s;
  Home.api = async (path, opts) => {
    if(opts && opts.method && opts.method !== 'GET') sent.push([path, JSON.parse(opts.body || 'null')]);
    if(path.startsWith('/api/player/recent')) return {recent: []};
    if(path.startsWith('/api/player')) return {players: JSON.parse(JSON.stringify(PS))};
    return {};
  };
  Home.openTab('p:films'); await sleep(2500);
  const one = id => document.querySelector(`.pl-one[data-pid="${id}"]`), out = {};
  const rgb = (el, k) => getComputedStyle(el)[k];
  const box = e => e.getBoundingClientRect();
  const look = id => {                               // a row's keys: the smallest key and icon, the span of the keys over the row
    const r = one(id) && one(id).querySelector('.pl-keys');
    if(!r) return null;
    const bs = [...r.querySelectorAll('button')], cs = [...r.children].map(box), rb = box(r), cb = box(one(id));
    return {n: bs.length, minW: Math.min(...bs.map(b => box(b).width)), minH: Math.min(...bs.map(b => box(b).height)),
      minIco: Math.min(...bs.map(b => Math.min(box(b.querySelector('svg')).width, box(b.querySelector('svg')).height))),
      span: (Math.max(...cs.map(c => c.right)) - Math.min(...cs.map(c => c.left))) / rb.width,
      lines: new Set(bs.map(b => Math.round(box(b).top))).size,
      inside: bs.every(b => box(b).left >= cb.left - 1 && box(b).right <= cb.right + 1)};
  };
  out.look = {living: look('living'), play: look('play')};
  out.scroll = document.documentElement.scrollWidth - innerWidth;
  const row = one('living') && one('living').querySelector('.pl-keys');
  out.living = !!row;
  if(row){
    const kids = [...row.children], first = kids[0], mute = row.querySelector('[data-cmd="mute"]');
    out.firstIsPower = first.matches('[data-tv][data-on="1"]');
    out.afterPower = kids[1] ? kids[1].tagName : null;
    out.powerColor = rgb(first, 'color'); out.muteColor = rgb(mute, 'color'); out.keyBg = rgb(first, 'backgroundColor');
    out.cardBg = rgb(one('living'), 'backgroundColor');
    first.click(); await sleep(400);
  }
  const down = one('bed') && one('bed').querySelector('.pl-keys');
  out.downKeys = down ? [...down.querySelectorAll('button')].map(b => b.getAttribute('data-tv') !== null ? 'tv' : (b.dataset.cmd || '?')) : null;
  out.sent = sent;
  return JSON.stringify(out); })()"""


async def _run(ws_url: str, url: str, safe: bool = False) -> dict:
    import websockets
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
        out = {}
        for w in (1280, 390):
            await call("Emulation.setDeviceMetricsOverride", width=w, height=900, deviceScaleFactor=1, mobile=w < 700)
            await call("Page.navigate", url=url)
            await asyncio.sleep(6)
            r = await call("Runtime.evaluate", expression=PROBE % json.dumps([LIVING, DOWN, PLAY]), awaitPromise=True, returnByValue=True)
            out[w] = json.loads((r.get("result") or {}).get("value") or "{}") or {"error": json.dumps(r)[:600]}
        return out


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_the_tv_power_key_leads_the_row_in_colour_and_the_keys_are_light(monkeypatch):
    sys.path.insert(0, str(ROOT / "tests"))
    import ui_sweep
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    both = ui_sweep.sweep()
    r, phone = both[1280], both[390]
    assert r.get("living"), r
    assert r["firstIsPower"] and r["afterPower"] == "BUTTON", r                    # first, and no divider after it
    assert r["powerColor"] == "rgb(58, 210, 159)" and r["muteColor"] == "rgb(255, 195, 77)", r
    assert r["keyBg"] == "rgb(47, 57, 73)" and r["keyBg"] != r["cardBg"], r
    assert r["downKeys"] == ["tv"], r                                                # no answer: only its TV's power
    assert r["sent"] == [["/api/player/living/tv", {"on": False}]], r
    assert phone.get("living") and phone["firstIsPower"], phone


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_the_keys_are_touch_size_and_use_the_cards_width(monkeypatch):
    sys.path.insert(0, str(ROOT / "tests"))
    import ui_sweep
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    both = ui_sweep.sweep()
    for w in (1280, 390):
        for pid in ("living", "play"):
            k = both[w]["look"][pid]
            assert k and k["minW"] >= 44 and k["minH"] >= 44 and k["minIco"] >= 22, (w, pid, k)
            assert k["inside"], (w, pid, k)
    desk, phone = both[1280]["look"], both[390]["look"]
    assert desk["living"]["n"] == 4 and desk["play"]["n"] == 13, desk         # power, the film's keys, the sound's keys
    assert desk["living"]["span"] >= 0.9 and desk["play"]["span"] >= 0.9, desk  # spread over the row, not huddled left
    assert desk["play"]["lines"] == 1, desk
    assert phone["living"]["span"] >= 0.9, phone
    assert phone["play"]["lines"] >= 2, phone                                    # the long row wraps on a phone
    assert both[390]["scroll"] <= 0 and both[1280]["scroll"] <= 0, both[390]["scroll"]
