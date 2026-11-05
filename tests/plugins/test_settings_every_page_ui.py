"""Settings as the owner (the sweep's house): every entry of the menu, every subject of its group and every tab of a page is
clicked; each one opens a page with something in it and no JS error. A failure names the entry (menu > subject > tab)."""
import asyncio
import json
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
PROBE = """(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms)), errors = [], seen = [];
  addEventListener('error', e => errors.push(String(e.message)));
  addEventListener('unhandledrejection', e => errors.push(String(e.reason && e.reason.message || e.reason)));
  const q = s => document.querySelector('#stx ' + s), qa = s => [...document.querySelectorAll('#stx ' + s)];
  const check = async (name, el) => {
    const before = errors.length;
    el.click(); await sleep(700);
    const body = q('.stx-body'), text = body ? body.innerText.trim() : '';
    seen.push({name, empty: !text && !(body && body.querySelector('input,select,button,canvas,svg,img')), errors: errors.slice(before)});
  };
  openSettings('lang'); await sleep(1000);
  const menu = qa('.stx-nav .stx-item').map(b => [b.dataset.pg, b.textContent.trim()]);
  for(const [pg, label] of menu){
    const item = q(`.stx-nav .stx-item[data-pg="${pg}"]`);
    if(!item){ seen.push({name: label, empty: true, errors: ['not in the menu any more']}); continue; }
    await check(label, item);
    const subjects = qa('.stx-sects [data-pg]').map(b => [b.dataset.pg, b.textContent.trim()]);
    for(const [id, title] of subjects.length ? subjects : [[pg, label]]){
      const s = q(`.stx-sects [data-pg="${id}"]`);
      if(s) await check(`${label} > ${title}`, s);
      for(const t of qa('.stx-own [data-t]').map(b => [b.dataset.t, b.textContent.trim()])){
        const tb = q(`.stx-own [data-t="${t[0]}"]`);
        if(tb) await check(`${label} > ${title} > ${t[1]}`, tb);
      }
    }
  }
  return JSON.stringify({menu: menu.length, seen}); })()"""


async def _run(ws_url: str, url: str, safe: bool = False) -> dict:
    import websockets
    async with websockets.connect(ws_url, max_size=None) as ws:
        n = 0

        async def call(method, **params):
            nonlocal n
            n += 1
            await ws.send(json.dumps({"id": n, "method": method, "params": params}))
            while True:
                m = json.loads(await asyncio.wait_for(ws.recv(), 300))
                if m.get("id") == n:
                    return m.get("result", {})
        await call("Emulation.setDeviceMetricsOverride", width=1280, height=900, deviceScaleFactor=1, mobile=False)
        await call("Page.navigate", url=url)
        await asyncio.sleep(6)
        r = await call("Runtime.evaluate", expression=PROBE, awaitPromise=True, returnByValue=True)
        return json.loads((r.get("result") or {}).get("value") or "{}") or {"error": json.dumps(r)[:600]}


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_every_settings_entry_opens_a_page_with_content_and_no_js_error(monkeypatch):
    sys.path.insert(0, str(ROOT / "tests"))
    import ui_sweep
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    r = ui_sweep.sweep()
    assert r.get("menu", 0) > 5, r
    empty = [s["name"] for s in r["seen"] if s["empty"]]
    broken = [f"{s['name']}: {s['errors']}" for s in r["seen"] if s["errors"]]
    assert not empty, f"these Settings entries open an empty page: {empty}"
    assert not broken, f"these Settings entries throw: {broken}"
