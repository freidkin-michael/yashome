"""Settings -> House -> Home map on a real page (the sweep's house): each of the three switches is sent as the house reads it
(no alert, the house keeps the new value), and the house's question before unsaved edits go is there for the map's own sheets."""
import asyncio
import json
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
PROBE = """(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms)), alerts = [];
  window.alert = m => alerts.push(String(m));
  const wait = async sel => { for(let i = 0; i < 60 && !document.querySelector(sel); i++) await sleep(100); return document.querySelector(sel); };
  openSettings('rooms', 'home-map');                    // the tab of "Home map" (its title as a slug)
  if(!await wait('#map-tab-edit')) return JSON.stringify({page: false});
  const out = {page: true, sent: {}};
  const before = await Home.api('/api/map/prefs');
  for(const [id, key] of [['map-tab-edit', 'tab_edit'], ['map-cluster-hint', 'cluster_hint'], ['map-zoom-detail', 'zoom_detail']]){
    const cb = document.getElementById(id), was = cb.checked;
    cb.click(); await sleep(600);
    const now = await Home.api('/api/map/prefs');
    out.sent[key] = {was, box: cb.checked, house: now[key], before: before[key]};
  }
  out.alerts = alerts;
  out.ask = typeof Home.askUnsaved === 'function';
  if(out.ask){
    const p = Home.askUnsaved(); await sleep(100);
    const card = document.querySelector('.askbd.mask [role="alertdialog"]');
    out.buttons = card ? [...card.querySelectorAll('[data-ask]')].map(b => b.dataset.ask).sort() : [];
    const c = card && card.querySelector('[data-ask="cancel"]'); if(c) c.click();
    out.answer = await Promise.race([p, sleep(1000).then(() => 'none')]);
    out.gone = !document.querySelector('.askbd.mask');
  }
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
                m = json.loads(await asyncio.wait_for(ws.recv(), 120))
                if m.get("id") == n:
                    return m.get("result", {})
        await call("Emulation.setDeviceMetricsOverride", width=1280, height=900, deviceScaleFactor=1, mobile=False)
        await call("Page.navigate", url=url)
        await asyncio.sleep(6)
        r = await call("Runtime.evaluate", expression=PROBE, awaitPromise=True, returnByValue=True)
        return json.loads((r.get("result") or {}).get("value") or "{}") or {"error": json.dumps(r)[:600]}


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_the_three_switches_of_the_map_page_are_kept_by_the_house_without_an_alert(monkeypatch):
    sys.path.insert(0, str(ROOT / "tests"))
    import ui_sweep
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    r = ui_sweep.sweep()
    assert r.get("page") is True, r
    assert r["alerts"] == [], r                                                  # the PUT was refused before: ": Input should be a valid dictionary..."
    for key, s in r["sent"].items():
        assert s["box"] is (not s["was"]) and s["house"] is s["box"] and s["before"] is s["was"], (key, r)    # flipped on the page and in the house
    assert r["ask"] is True and r["buttons"] == ["cancel", "drop", "save"] and r["answer"] == "cancel" and r["gone"], r
