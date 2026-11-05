"""The header's History button (the owner's, the sweep's house): a click opens the History dialog with its list."""
import asyncio
import json
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
PROBE = """(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms)), errors = [];
  addEventListener('error', e => errors.push(String(e.message)));
  addEventListener('unhandledrejection', e => errors.push(String(e.reason && e.reason.message || e.reason)));
  let b = null;
  for(let i = 0; i < 40 && !(b && b.style.display !== 'none'); i++){ b = document.querySelector('[data-h="open"]'); await sleep(250); }
  if(!b || b.style.display === 'none') return JSON.stringify({button: false});
  b.click(); await sleep(1500);
  return JSON.stringify({button: true, modal: Home.modalId(), shown: document.getElementById('bd').classList.contains('show'),
                         list: !!document.querySelector('#md [data-h="list"]'), errors}); })()"""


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
        r = await call("Runtime.evaluate", expression=PROBE, awaitPromise=True, returnByValue=True)
        return json.loads((r.get("result") or {}).get("value") or "{}") or {"error": json.dumps(r)[:600]}


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_the_history_button_opens_the_history_dialog_with_its_list(monkeypatch):
    sys.path.insert(0, str(ROOT / "tests"))
    import ui_sweep
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    r = ui_sweep.sweep()
    assert r.get("button"), r                                    # the owner sees the button
    assert r["modal"] == "__history__" and r["shown"] and r["list"], r
    assert r["errors"] == [], r
