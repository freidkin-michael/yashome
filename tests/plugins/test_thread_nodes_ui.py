"""Settings -> Devices -> Thread -> Nodes on a real page of the sweep's house, /api/thread answered by a fake in the page: a
yashGen node (yash, no card yet) gets "Open its card", never "Add to the house" (HA discovery never lists it); pressed
while it is still pairing it says so and asks nothing of the ESPHome discovery; once the view matches its card it opens
that card. A plain ESPHome node keeps "Add to the house"."""
import asyncio
import json
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
NODE = {"ext": "0011223344550007", "eui": None, "name": "room-radar-0a0b0c", "role": "child", "border_router": False, "parent": None,
        "lq": None, "rssi": None, "links": [], "router": False, "device": None, "label": None, "yash": True}
PLAIN = dict(NODE, ext="0011223344550008", name="esp-plain", yash=False)
VIEW = {"network": {"kept": True, "name": "Yashome", "channel": 25, "extpanid": "1", "want": {"name": "Yashome", "channel": 15}},
        "routers": [], "nodes": [NODE, PLAIN], "nodes_ts": 1, "main": None, "pair": {}, "marks": {}}
PROBE = """(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms)), calls = [], toasts = [], opened = [], VIEW = %s;
  Home.api = async (path, opts) => { calls.push(path); return path.startsWith('/api/thread') ? JSON.parse(JSON.stringify(VIEW)) : {nodes: []}; };
  Home.toast = t => toasts.push(t);
  Home.openDevice = id => opened.push(id);
  openSettings('thread', 'nodes'); await sleep(1500);
  const q = s => document.querySelector(s), out = {};
  out.yashBtn = !!q('[data-yash="0"]') && !q('[data-add="0"]');
  out.plainAdd = !!q('[data-add="1"]');
  q('[data-yash="0"]').click(); await sleep(600);
  out.toast = toasts.slice();
  out.discover = calls.filter(p => p.includes('esphome')).length;
  VIEW.nodes[0].device = 'sensor_1';
  q('[data-yash="0"]').click(); await sleep(600);
  out.opened = opened.slice();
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
        r = await call("Runtime.evaluate", expression=PROBE % json.dumps(VIEW), awaitPromise=True, returnByValue=True)
        return json.loads((r.get("result") or {}).get("value") or "{}") or {"error": json.dumps(r)[:600]}


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_a_yash_node_opens_its_card_or_says_it_is_pairing_and_a_plain_node_keeps_add(monkeypatch):
    sys.path.insert(0, str(ROOT / "tests"))
    import ui_sweep
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    r = ui_sweep.sweep()
    assert r.get("yashBtn") and r["plainAdd"], r
    assert r["toast"] == ['"room-radar-0a0b0c" is still pairing: its card comes in a moment'] and r["discover"] == 0, r
    assert r["opened"] == ["sensor_1"], r
