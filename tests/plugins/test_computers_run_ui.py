"""Settings -> Computers: a role installing on a card follows its helper run by itself (a real page of the sweep's house, its
/api/computers answered by a fake in the page): running -> running -> ok updates the card with no reload, then the computer is
shown installed; a failed run leaves its text on the card until Close; the page asks once at a time and stops at the end of
the run; the page opened again mid-install shows the running job."""
import asyncio
import json
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
PROBE = """(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms)), calls = [], toasts = [], out = {};
  const run = (state, log) => ({host: '192.0.2.33', role: 'thread', action: 'install', state, started: 'T1', ended: null, rc: null, log});
  const view = (r, installed) => ({user: 'pi', poll_s: 2, tvs: [], found: [], scan: {}, tunnels: {}, net: '',
    roles: {thread: {title: 'Thread border router', on: true}},
    computers: [{id: 'bedroom', name: 'Bedroom', host: '192.0.2.33', status: {ok: true, ts: 1}, radios: [{name: 'usb-x', baud: 460800}],
                 roles: {thread: {installed: !!installed, active: !!installed, many: true}}, run: r}]});
  let seq = [], n = 0, closed = 0;
  Home.toast = t => toasts.push(t);
  Home.api = async (path, opts) => {
    const method = (opts && opts.method) || 'GET';
    calls.push([method, path]);
    if(method === 'DELETE'){ closed++; seq = [view(null)]; n = 0; return seq[0]; }
    if(path === '/api/computers'){ const v = seq[Math.min(n, seq.length - 1)]; n++; return v; }
    return {};
  };
  const gets = () => calls.filter(c => c[0] === 'GET' && c[1] === '/api/computers').length;
  const text = () => (document.querySelector('.pc-card') || {textContent: ''}).textContent;
  seq = [view(run('running', ['step 1'])), view(run('running', ['step 1', 'step 2'])),
         view(run('done', ['step 1', 'step 2', 'done']), true), view(null, true)];
  openSettings('computers'); await sleep(1000);
  out.first ={running: !!document.querySelector('[data-running]'), text: text()};
  out.firstSeq = n;
  await sleep(2000);                       // the second ask, no reload
  out.second = text();
  await sleep(2000);                       // the third: the run ended
  out.third = {running: !!document.querySelector('[data-running]'), installed: text().includes('Thread border router'), toasts: toasts.slice()};
  await sleep(9000);                       // a few more asks, then none
  const after = gets(); await sleep(7000);
  out.stopped = gets() === after;
  // a failed run: its text stays on the card until Close
  seq = [view(run('failed', ['boom: no space left']))]; n = 0;
  openSettings('computers'); await sleep(1500);
  document.querySelector('[data-open]').click(); await sleep(300);
  await sleep(4500);
  out.failed = {text: (document.querySelector('[data-runlog]') || {textContent: ''}).textContent, flag: !!document.querySelector('[data-failed]'),
                select: getComputedStyle(document.querySelector('[data-runlog]')).userSelect};
  document.querySelector('[data-run-off]').click(); await sleep(500);
  out.closed = {n: closed, flag: !!document.querySelector('[data-failed]'), del: calls.filter(c => c[0] === 'DELETE')};
  // the page opened again mid-install shows the running job
  seq = [view(run('running', ['pulling image']))]; n = 0;
  openSettings('computers'); await sleep(1500);
  document.querySelector('[data-open]').click(); await sleep(300);
  out.again = {running: !!document.querySelector('[data-running]'), log: (document.querySelector('[data-runlog]') || {textContent: ''}).textContent};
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
                m = json.loads(await asyncio.wait_for(ws.recv(), 60))
                if m.get("id") == n:
                    return m.get("result", {})
        await call("Emulation.setDeviceMetricsOverride", width=1280, height=900, deviceScaleFactor=1, mobile=False)
        await call("Page.navigate", url=url)
        await asyncio.sleep(6)
        r = await call("Runtime.evaluate", expression=PROBE, awaitPromise=True, returnByValue=True)
        return json.loads((r.get("result") or {}).get("value") or "{}") or {"error": json.dumps(r)[:600]}


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_a_role_install_follows_its_run_by_itself_and_a_failure_stays_until_closed(monkeypatch):
    sys.path.insert(0, str(ROOT / "tests"))
    import ui_sweep
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    r = ui_sweep.sweep()
    assert "error" not in r, r
    assert r["first"]["running"] and "step 1" in r["first"]["text"] and "step 2" not in r["first"]["text"], r
    assert "step 2" in r["second"], r["second"]                              # updated with no reload
    assert not r["third"]["running"] and r["third"]["installed"], r["third"]
    assert any("Thread border router" in t for t in r["third"]["toasts"]), r["third"]      # the toast is an extra
    assert r["stopped"], r["stopped"]                                        # no ask after the run ended
    assert "boom: no space left" in r["failed"]["text"] and r["failed"]["flag"] and r["failed"]["select"] != "none", r
    assert r["closed"]["n"] == 1 and not r["closed"]["flag"], r
    assert r["closed"]["del"] == [["DELETE", "/api/computers/bedroom/run"]], r
    assert r["again"]["running"] and "pulling image" in r["again"]["log"], r
