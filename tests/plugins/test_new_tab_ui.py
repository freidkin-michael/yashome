"""The New tab in a real page (the sweep's house: no device has a room): it is there and lists every device; once
every device is in a room it goes (an open New tab falls back to Favourites); a device out of its room brings it back."""
import asyncio
import json
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
PROBE = """(async () => { try {
  const has = () => !!document.querySelector('#kinds [data-tab="new"], #kinds option[value="new"]');
  const out = {};
  Home.refresh();
  const ids = Home.devices().filter(d => !d.virtual).map(d => d.id);
  out.before = has(); out.n = ids.length;
  Home.openTab('new'); out.open = Home.activeTab();
  const r = await Home.api('/api/rooms', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({name: 'Sweep room'})});
  for(const id of ids) await Home.moveToRoom(id, r.room.id);
  Home.refresh(); out.after = has(); out.fell = Home.activeTab(); out.left = Home.devices().filter(d => !d.virtual && !Home.roomOf(d.id)).map(d => d.id);
  await Home.moveToRoom(ids[0], null);
  Home.refresh(); out.back = has();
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
def test_the_new_tab_comes_and_goes_with_the_devices_that_have_no_room(monkeypatch):
    sys.path.insert(0, str(ROOT / "tests"))
    import ui_sweep
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    r = ui_sweep.sweep()
    assert r.get("n", 0) > 0 and r["before"] is True and r["open"] == "new", r
    assert r["after"] is False and r["fell"] == "fav", r            # every device has a room: the tab goes
    assert r["back"] is True, r                                     # one without a room again: it is back
