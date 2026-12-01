"""Every light zone shows its own on/off, brightness and colour together, in the card and in the device window, for any
number of zones (the sweep's house: a 2-zone and a 3-zone clock, color_<zone> beside state_<zone> and brightness_<zone>)."""
import asyncio
import json
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
PROBE = """(async () => { try {
  const out = {};
  for(const id of ['sweep_clock2', 'sweep_clock3']){
    Home.openDevice(id);
    await new Promise(r => setTimeout(r, 300));
    const groups = [...document.querySelectorAll('#md .chgroup')];
    const win = groups.map(g => [(g.querySelector('[data-act="toggle"]') || {}).dataset ? g.querySelector('[data-act="toggle"]').dataset.code : '',
                                 g.querySelector('[data-act="bright"]') ? g.querySelector('[data-act="bright"]').dataset.code : '',
                                 g.querySelector('[data-act="color"]') ? g.querySelector('[data-act="color"]').dataset.code : '']);
    Home.closeModal();
    Home.openTab('switch');
    await new Promise(r => setTimeout(r, 300));
    const c = document.getElementById('c_' + id), card = [];
    for(const g of c ? c.querySelectorAll('.dimgroup') : []){
      const nx = g.nextElementSibling, col = nx && nx.querySelector('input[type=color]');
      card.push(col ? col.id.replace('col_' + id + '_', '') : '');
    }
    out[id] = {win, card};
  }
  return JSON.stringify(out); } catch(e){ return JSON.stringify({err: String(e && e.stack || e)}); } })()"""


async def _run(ws_url: str, url: str, safe: bool = False) -> dict:
    import websockets
    async with websockets.connect(ws_url, max_size=None) as ws:
        n = 0

        async def call(method, **params):
            nonlocal n
            n += 1
            await ws.send(json.dumps({"id": n, "method": method, "params": params}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == n:
                    return m.get("result", {})
        await call("Page.enable")
        await call("Page.navigate", url=url)
        await asyncio.sleep(6)
        r = await call("Runtime.evaluate", expression=PROBE, awaitPromise=True, returnByValue=True)
        return json.loads((r.get("result") or {}).get("value") or "{}")


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_every_light_zone_has_its_switch_brightness_and_colour_together(monkeypatch):
    sys.path.insert(0, str(ROOT / "tests"))
    import ui_sweep
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    r = ui_sweep.sweep()
    zones = {"sweep_clock2": ["clock", "background"], "sweep_clock3": ["clock", "glow", "matrix_1_32x8"]}
    for did, zs in zones.items():
        assert r.get(did), r
        assert r[did]["win"] == [[f"state_{z}", f"brightness_{z}", f"color_{z}"] for z in zs], r[did]      # the window: one group a zone
        assert r[did]["card"] == [f"color_{z}" for z in zs], r[did]                                        # the card: colour under its pill
