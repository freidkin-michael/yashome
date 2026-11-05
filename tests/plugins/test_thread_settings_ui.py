"""Settings -> Devices -> Thread -> Network: each border router's settings (a real page of the sweep's house, its /api/thread
answered by a fake in the page): every setting shows, a wanted value that is not the installed one is marked "needs
reinstall", a fixed one is read-only with its reason and never marked, Save sends PATCH /api/thread {routers}, a 400 shows the
server's reason under its field, and Reinstall saves the edits first (a refused one stops it) and installs the role again on
the radio and baud it runs on."""
import asyncio
import json
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
RADIO = "usb-Nordic_Semiconductor_ASA_Yashome_Thread_RCP_DF8D4DA734744E81-if00"
WANT = {"backbone": "", "trel": "", "data_path": "", "vendor": "OpenThread", "model": "BorderRouter", "rest_port": 8081, "debug": 5,
        "txpower": 20, "nat64": True}
DELL = {"id": "dell", "name": "Dell", "host": "192.0.2.10", "main": True, "rest": True, "rcp": True, "net": "ours", "status": {}, "node": {"state": "leader"},
        "settings": {**WANT, "leader_weight": 255, "installed": {"backbone": "ethusb0", "rest_port": 8081, "debug": 5}}}
BED = {"id": "bedroom", "name": "Bedroom", "host": "192.0.2.33", "main": False, "rest": True, "rcp": True, "net": "ours", "status": {}, "node": {"state": "router"},
       "settings": {**WANT, "backbone": "enp2s0", "debug": 4, "leader_weight": 64,
                    "installed": {"backbone": "enp2s0", "rest_port": 8081, "debug": 5, "data_path": "/opt/yashome-thread/data", "radio": RADIO, "baud": 1000000}}}
IMAGE_NAMES = "fixed by the image: its agent has these names built in"
# wanted differs from installed on purpose: what must hold is the "fixed", not that the house happened to fill it in
MBOX = {"id": "mbox", "name": "Mbox", "host": "192.0.2.44", "main": False, "rest": True, "rcp": True, "net": "ours", "status": {}, "node": {"state": "router"},
        "settings": {**WANT, "vendor": "Wanted", "leader_weight": 64, "nat64": False,
                     "fixed": {"vendor": IMAGE_NAMES, "model": IMAGE_NAMES, "nat64": "a native router is built without NAT64: the other border routers translate for the nodes"},
                     "installed": {"vendor": "OpenThread", "model": "BorderRouter", "rest_port": 8081, "debug": 5}}}
GONE = {"id": "gone", "name": "Gone", "host": "192.0.2.45", "main": False, "rest": False, "rcp": False, "radio_gone": True, "why": "no radio (RCP)", "net": "ours",
        "status": {}, "node": {}, "settings": {**WANT, "leader_weight": 64, "installed": {}}}
VIEW = {"network": {"kept": True, "name": "Yashome", "channel": 25, "extpanid": "1111111111111111", "want": {"name": "Yashome", "channel": 15}},
        "routers": [DELL, BED, MBOX, GONE], "nodes": [], "nodes_ts": None, "main": "dell", "pair": {}, "marks": {}}
PROBE = """(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms)), calls = [], VIEW = %s;
  Home.api = async (path, opts) => {
    const method = (opts && opts.method) || 'GET', body = opts && opts.body ? JSON.parse(opts.body) : null;
    calls.push([method, path, body]);
    if(method === 'PATCH' && body.routers && body.routers.bedroom && body.routers.bedroom.rest_port === 8089){
      const e = new Error('bedroom: rest_port: 1024-65535, not 8089 (its web page)'); e.status = 400; e.detail = e.message; throw e; }
    return path.startsWith('/api/thread') ? VIEW : {};
  };
  openSettings('thread', 'network'); await sleep(1500);
  const out = {};
  const q = s => document.querySelector(s);
  q('[data-rset="bedroom"]').click(); q('[data-rset="dell"]').click(); await sleep(300);
  const bed = q('[data-rbox="bedroom"]'), dell = q('[data-rbox="dell"]');
  out.fields = [...bed.querySelectorAll('[data-f]')].map(e => e.dataset.f);
  out.captions = Object.fromEntries([...bed.querySelectorAll('[data-row]')].map(r => [r.dataset.row, r.querySelector('.rlabel .bindcaption').textContent]));
  const need = b => [...b.querySelectorAll('[data-need]')].filter(e => !e.hidden).map(e => e.dataset.need);
  out.need0 = {bedroom: need(bed), dell: need(dell)};
  q('[data-rset="mbox"]').click(); await sleep(300);
  const mb = q('[data-rbox="mbox"]'), cap = k => mb.querySelector(`[data-row="${k}"] .rlabel .bindcaption`).textContent;
  out.fixed = {need: need(mb), off: [...mb.querySelectorAll('[data-f]')].filter(e => e.disabled).map(e => e.dataset.f), vendor: cap('vendor'), nat64: cap('nat64'),
               primary: mb.querySelector('[data-rinst]').classList.contains('primary')};
  const before = calls.length;
  mb.querySelector('[data-rsave]').click(); await sleep(300);
  out.fixedSaved = calls.slice(before).filter(c => c[0] === 'PATCH').length;
  out.gone = [...document.querySelectorAll('[data-rbox="gone"]')].map(b => b.parentElement.textContent).join('');
  const set = (b, k, v) => { const e = b.querySelector(`[data-f="${k}"]`); e.value = v; e.dispatchEvent(new Event('input')); };      // a select too
  set(bed, 'backbone', 'eth1');
  set(bed, 'data_path', '/var/lib/yashome-thread-2');
  out.need1 = need(bed);
  out.dwarn = !bed.querySelector('[data-dwarn]').hidden;
  bed.querySelector('[data-rsave]').click(); await sleep(500);
  out.patch1 = calls.filter(c => c[0] === 'PATCH').pop();
  const bed2 = q('[data-rbox="bedroom"]');
  out.reopened = !!bed2 && !bed2.hidden;
  set(bed2, 'rest_port', '8089');
  bed2.querySelector('[data-rsave]').click(); await sleep(500);
  out.err = q('[data-rbox="bedroom"] [data-err="rest_port"]').textContent;
  const posts = () => calls.filter(c => c[0] === 'POST').length;
  q('[data-rbox="bedroom"] [data-rinst]').click(); await sleep(500);      // rest_port 8089 still on the screen: refused
  out.blocked = {posts: posts(), err: q('[data-rbox="bedroom"] [data-err="rest_port"]').textContent};
  const bed3 = q('[data-rbox="bedroom"]');
  set(bed3, 'rest_port', '8081'); set(bed3, 'debug', '6');
  const n = calls.length;
  bed3.querySelector('[data-rinst]').click(); await sleep(500);
  out.order = calls.slice(n).map(c => [c[0], c[1], c[2]]).filter(c => c[0] !== 'GET');
  out.install = calls.filter(c => c[0] === 'POST').pop();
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
def test_a_border_router_settings_show_save_mark_reinstall_and_tell_a_refusal(monkeypatch):
    sys.path.insert(0, str(ROOT / "tests"))
    import ui_sweep
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    r = ui_sweep.sweep()
    assert r.get("fields") == ["backbone", "trel", "data_path", "vendor", "model", "rest_port", "debug", "txpower", "nat64", "leader_weight"], r
    assert r["captions"]["backbone"] == "installed: enp2s0" and r["captions"]["trel"] == "installed: not known yet"
    assert r["captions"]["txpower"] == "applied at the next check" and r["captions"]["leader_weight"] == "applied at the next check"
    assert r["need0"] == {"bedroom": ["debug"], "dell": []}                 # wanted 4, installed 5; "" (a default) is never marked
    assert r["fixed"]["need"] == [] and not r["fixed"]["primary"] and r["fixed"]["off"] == ["vendor", "model", "nat64"]     # wanted "Wanted", installed OpenThread
    assert r["fixed"]["vendor"] == "fixed by the image: its agent has these names built in" and r["fixed"]["nat64"].startswith("a native router is built")
    assert r["fixedSaved"] == 0                                             # a read-only field is nothing to send
    assert "no radio (RCP)" in r["gone"] and "does not answer" not in r["gone"]
    assert r["need1"] == ["backbone", "data_path", "debug"] and r["dwarn"]
    assert r["patch1"] == ["PATCH", "/api/thread", {"routers": {"bedroom": {"backbone": "eth1", "data_path": "/var/lib/yashome-thread-2"}}}]
    assert r["reopened"] and r["err"] == "1024-65535, not 8089 (its web page)"
    assert r["blocked"] == {"posts": 0, "err": "1024-65535, not 8089 (its web page)"}     # a refused save: no install
    assert r["order"] == [["PATCH", "/api/thread", {"routers": {"bedroom": {"debug": 6}}}],             # the edit saved first
                          ["POST", "/api/computers/bedroom/roles/thread", {"action": "install", "radio": RADIO, "baud": 1000000}]]
    assert r["install"] == ["POST", "/api/computers/bedroom/roles/thread", {"action": "install", "radio": RADIO, "baud": 1000000}]
