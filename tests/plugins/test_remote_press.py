"""A key of the remote tile presses its own device, control and value (a TV's network key, its input), power and mute
switch over from the reported state; an IR key of before presses ir_<id> of the widget's device (widgets.js PW.rmPress,
the tablet's view, in headless Chrome)."""
import asyncio
import json
import pathlib
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.request

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
CASES = """(() => { const w = {device: 'tv_a', buttons: [{id: 'up', code: 'key_up'}, {id: 'in_2', code: 'input', value: 'HDMI 2'},
    {id: 'power', code: 'power', value: 'toggle'}, {id: 'k', dev: 'box_b', code: 'ir_k'}, {id: 'old'}]};
  const live = {tv_a: {values: {power: true}}};
  return JSON.stringify([PW.rmPress(w, 'ir_up', live), PW.rmPress(w, 'ir_in_2', live), PW.rmPress(w, 'ir_power', live),
    PW.rmPress(w, 'ir_power', {}), PW.rmPress(w, 'ir_k', live), PW.rmPress(w, 'ir_old', live)]); })()"""


async def _run(ws_url: str):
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
        src = (ROOT / "plugins/devices/panels/static/widgets.js").read_text(encoding="utf-8")
        await call("Runtime.evaluate", expression=src)
        r = await call("Runtime.evaluate", expression=CASES, returnByValue=True)
        return json.loads(r["result"]["value"])


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_a_remote_key_presses_its_own_device_control_and_value():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); dbg = s.getsockname()[1]; s.close()
    tmp = tempfile.mkdtemp()
    chrome = subprocess.Popen([CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", f"--remote-debugging-port={dbg}",
                               f"--user-data-dir={tmp}", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                pages = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{dbg}/json/list", timeout=1).read()); break
            except Exception:
                time.sleep(0.2)
        got = asyncio.run(_run(next(p for p in pages if p.get("type") == "page")["webSocketDebuggerUrl"]))
    finally:
        chrome.terminate()
        shutil.rmtree(tmp, ignore_errors=True)
    assert got == [{"dev": "tv_a", "code": "key_up", "value": True}, {"dev": "tv_a", "code": "input", "value": "HDMI 2"},
                   {"dev": "tv_a", "code": "power", "value": False}, {"dev": "tv_a", "code": "power", "value": True},
                   {"dev": "box_b", "code": "ir_k", "value": True}, {"dev": "tv_a", "code": "ir_old", "value": True}]
