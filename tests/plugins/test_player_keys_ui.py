"""A player's card on the Films tab of a real page of the sweep's house, /api/player answered by a fake in the page: its TV's
power key is the first of the row of keys, no divider after it, green while the TV is on; Mute is yellow while the sound is
off; the keys are lighter than the card (human 21.11: "too dark"); a player that does not answer keeps its TV's power key;
a press sends POST /api/player/{pid}/tv {on}."""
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
        await call("Emulation.setDeviceMetricsOverride", width=1280, height=900, deviceScaleFactor=1, mobile=False)
        await call("Page.navigate", url=url)
        await asyncio.sleep(6)
        r = await call("Runtime.evaluate", expression=PROBE % json.dumps([LIVING, DOWN]), awaitPromise=True, returnByValue=True)
        return json.loads((r.get("result") or {}).get("value") or "{}") or {"error": json.dumps(r)[:600]}


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_the_tv_power_key_leads_the_row_in_colour_and_the_keys_are_light(monkeypatch):
    sys.path.insert(0, str(ROOT / "tests"))
    import ui_sweep
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    r = ui_sweep.sweep()
    assert r.get("living"), r
    assert r["firstIsPower"] and r["afterPower"] == "BUTTON", r                    # first, and no divider after it
    assert r["powerColor"] == "rgb(58, 210, 159)" and r["muteColor"] == "rgb(255, 195, 77)", r
    assert r["keyBg"] == "rgb(47, 57, 73)" and r["keyBg"] != r["cardBg"], r
    assert r["downKeys"] == ["tv"], r                                                # no answer: only its TV's power
    assert r["sent"] == [["/api/player/living/tv", {"on": False}]], r
