"""The radar's calibration window and zones on a real page of the sweep's house, its /api/radar answered by a fake in the
page (a fake device description: nothing reaches a device): the card's live state (hold off: no radar phrase; a failed
read is tried again) and its refresh setting; Start sits still with live bars, then "I have left" and the leave time, the
proposal is peak + margin beside the old values with every warning of a gate on a line of its own, a threshold at the
ceiling turns Apply off, a refused Apply (400) stays on the proposal, a new margin asks again, Apply sends the edited
values and shows the write's progress (Done waits for it), the check shows the presence, Done
and the window's x both end the session (engineering mode off on the server); the zones send only what changed and show
"n of m written", then what the device took.
RADAR_SHOTS=<dir> keeps a screenshot of each step."""
import asyncio
import base64
import json
import os
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
GATES = list(range(9))
CFG = {"device": "sensor_1", "node": "room-radar-0a0b0c", "gates": GATES, "gate_m": 0.75, "calibrate": True,
       "move": [50, 50, 40, 40, 40, 40, 30, 30, 30], "still": [None, None, 40, 40, 40, 40, 30, 30, 30],
       "limits": {"min": 0, "max": 100, "step": 1, "unit": "%"},
       "one": {"max_move_gate": {"value": 8, "min": 2, "max": 8, "step": 1, "unit": ""},
               "max_still_gate": {"value": 8, "min": 2, "max": 8, "step": 1, "unit": ""},
               "timeout": {"value": 10, "min": 0, "max": 900, "step": 1, "unit": "s"}},
       "settings": {"seconds": 30, "margin": 10, "timeout_max": 600, "gap": 3, "readback": 8, "tries": 3,
                    "still_seconds": 30, "leave_s": 15, "min_ratio": 3, "live_s": 5}}
SETUP = """(() => {
  const CFG = %s, calls = [], G = CFG.gates;
  const live = k => G.map(g => Math.max(0, 60 - g * 7 + (k * 13 + g * 5) %% 11));
  let st = {id: 'sess1', device: 'sensor_1', state: 'sampling', seconds: 30, elapsed: 0, gates: G, gate_m: 0.75,
            live: {move: live(1), still: live(2).map(x => x / 2)}, peak: {move: live(3), still: live(4).map(x => x / 2)},
            old: {move: CFG.move, still: CFG.still}, now: {move: G.map(() => null), still: G.map(() => null)}, presence: [{name: 'Presence', on: false}],
            sit_seconds: 30, grace: 0, sit: {move: live(5), still: live(6).map(x => x / 2)}};
  // the hold is off: the live state knows nothing of the targets; the second read of it fails once
  const HOLD = {device: 'sensor_1', config: {on: false, exit_on: false, silent_s: 300, empty_s: 30, exit_from: 7, exit_to: 8, max_s: 3600,
      moving_topic: '', still_topic: '', distance_topic: ''},
    limits: {exit_from: [0, 8], exit_to: [0, 8], empty_s: [3, 600], max_s: [300, 43200], silent_s: [10, 3600]},
    state: {held: false, since: null, released: null, raw: null, moving: null, still: null, gate: null}};
  let liveN = 0, applyN = 0;
  // the server's checks: gate 0 moving is deaf and thin at once, anything at 100 is at the ceiling
  const warns = (w, g, t) => t >= 100 ? ['ceiling'] : w === 'move' && g === 0 ? ['deaf', 'thin'] : [];
  const checks = b => { const o = {}; ['move', 'still'].forEach(w => { o[w] = G.map(g => { const t = (b[w] || [])[g];
    if(t === null || t === undefined) return null; const ws = warns(w, g, t); return {ratio: 2.5, warn: ws[0] || null, warns: ws}; }); }); return o; };
  const item =(key, way, gate, value) => ({key, way, gate, value, ok: null, tries: 0, unchanged: false});
  let zjob = null;                       // a write advances one value per poll; the last one never takes
  const step = j => { if(j.state !== 'writing') return j; j.sent += 1;
    if(j.sent >= j.total){ j.state = 'done'; j.items.forEach((x, i) => { x.tries = 1; x.ok = j.stuck ? i < j.items.length - 1 : true; }); }
    return JSON.parse(JSON.stringify(j)); };
  window.__radar = {calls, st: () => st, set: s => { st = Object.assign({}, st, s); }};
  Home.api = async (path, opts) => {
    const method = (opts && opts.method) || 'GET', body = opts && opts.body ? JSON.parse(opts.body) : null;
    calls.push([method, path, body]);
    if(path === '/api/radar/devices') return {devices: {sensor_1: {calibrate: true, hide: [], zones: true, hold: true}}};
    if(path === '/api/radar/sensor_1/hold') return HOLD;
    if(path === '/api/radar/sensor_1/live'){ liveN += 1; if(liveN === 2) throw new Error('The house did not answer');
      return {device: 'sensor_1', present: true, hold_on: false, raw: null, moving: null, still: null, gate: null, held: false, since: null,
              released: null, last_motion_s: null, release: null, silent_s: 300, energy: null, live_s: 5}; }
    if(path === '/api/radar/settings') return Object.assign({}, CFG.settings, body);
    if(path === '/api/radar/sensor_1' && method === 'GET') return CFG;
    if(path === '/api/radar/sensor_1'){ zjob = {id: 'job1', state: 'writing', sent: 0, total: 2, round: 1, gap: 3, stuck: true,
      items: [item('threshold', 'move', 1, 35), item('timeout', null, null, 30)]}; return JSON.parse(JSON.stringify(zjob)); }
    if(path === '/api/radar/jobs/job1') return step(zjob);
    if(path === '/api/radar/sensor_1/calibrate'){ if(body.sit) st = Object.assign({}, st, {state: 'sitting', elapsed: 0}); return st; }
    if(path === '/api/radar/sessions/sess1' && method === 'GET'){ st.elapsed += 1; if(st.job) st.job = step(st.job); return st; }
    if(path.endsWith('/sample')){ st = Object.assign({}, st, {state: 'sampling', elapsed: 0, grace: 15}); return st; }
    if(path.endsWith('/propose')){ const m = body.margin ?? 10;
      const mv = st.peak.move.map(p => Math.min(100, Math.round(p + m))), sv = st.peak.still.map(p => Math.min(100, Math.round(p + m)));
      return {margin: m, move: mv, still: sv, min_ratio: 3, checks: checks({move: mv, still: sv})}; }
    if(path.endsWith('/check')) return {checks: checks(body), min_ratio: 3};
    if(path.endsWith('/apply') && ++applyN === 1){
      const e = new Error('move 1: a threshold at the top of the scale makes the gate deaf'); e.status = 400; throw e; }
    if(path.endsWith('/apply')){ st =Object.assign({}, st, {state: 'checking', presence: [{name: 'Presence', on: true}],
      job: {id: 'job2', state: 'writing', sent: 1, total: 3, round: 1, gap: 3, items: [item('threshold', 'still', 8, 44), item('threshold', 'move', 0, 70), item('threshold', 'move', 1, 70)]}});
      return st; }
    if(method === 'DELETE') return {ok: true, off: true};
    return {};
  };
  return 'ok'; })()"""
STEP1 = """(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms)), q = s => document.querySelector(s), out = {};
  await HomePlugins.reload();
  Home.openDevice('sensor_1'); await sleep(800);
  out.section = !!q('[data-rcal]');
  out.cardErr = q('[data-rlivecard]').textContent; out.refresh = q('[data-hlive]').value;
  q('[data-rzones]').open = true; q('[data-rzones]').dispatchEvent(new Event('toggle')); await sleep(400);
  out.zoneInputs = document.querySelectorAll('[data-rzbox] [data-w]').length;
  out.zoneNa = [...document.querySelectorAll('[data-rzbox] input[disabled]')].length;
  const t = q('[data-rzbox] [data-fix="timeout"]'); t.value = '30';
  const g1 = q('[data-rzbox] [data-w="move"][data-g="1"]'); g1.value = '35';
  out.gap = ['gap', 'readback', 'tries'].map(k => q(`[data-rzbox] [data-set="${k}"]`).value);
  q('[data-zsave]').click(); await sleep(400);
  out.zonePost = __radar.calls.filter(c => c[0] === 'POST' && c[1] === '/api/radar/sensor_1').pop();
  out.zoneLine1 = q('[data-zjob]').textContent; out.zoneBusy = q('[data-zsave]').disabled;
  await sleep(2400);
  out.zoneLine2 = q('[data-zjob]').textContent; out.zoneBusy2 = q('[data-zsave]').disabled;
  await sleep(2500);                                   // the card read again one period (5 s) after the failed read
  out.cardText = q('[data-rlivecard]').textContent;
  const lv = q('[data-hlive]'); lv.value = '7'; lv.dispatchEvent(new Event('change')); await sleep(400);
  out.livePatch = __radar.calls.filter(c => c[0] === 'PATCH' && c[1] === '/api/radar/settings').pop();
  q('[data-rcal]').click(); await sleep(600);
  out.startText = q('[data-rstep] > div').textContent.startsWith('First you sit still at your usual spot, then you leave.');
  out.primaries = document.querySelectorAll('#md .primary').length;
  out.startFoot = [...document.querySelectorAll('#md .mfoot button')].filter(b => getComputedStyle(b).display !== 'none').map(b => [b.textContent.trim(), b.classList.contains('primary')]);
  q('[data-rsec]').value = '20';
  q('[data-rgo]').click(); await sleep(2600);
  out.calibrate = __radar.calls.find(c => c[1] === '/api/radar/sensor_1/calibrate');
  out.bars = document.querySelectorAll('[data-chart] > div').length;
  out.progress = q('[data-rlive]').textContent;
  out.foot = [...document.querySelectorAll('#md .mfoot button')].map(b => [b.textContent, b.classList.contains('primary'), getComputedStyle(b).display !== 'none']);
  out.primaries2 = document.querySelectorAll('#md .primary').length;
  __radar.set({state: 'sat'}); await sleep(1500);
  out.left = !!q('[data-rleft]') && q('[data-rlive]').textContent === '';
  q('[data-rleft]').click(); await sleep(1600);
  out.sample = __radar.calls.filter(c => c[1].endsWith('/sample')).pop();
  out.leaving = q('[data-rlive]').textContent;
  return JSON.stringify(out); })()"""
STEP2 = """(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms)), q = s => document.querySelector(s), out = {};
  __radar.set({state: 'sampled'}); await sleep(1800);
  out.inputs = document.querySelectorAll('[data-pw]').length;
  out.g0 = q('[data-pw="move"][data-g="0"]').value;
  out.na = [...document.querySelectorAll('[data-pw][disabled]')].map(x => [x.dataset.pw, x.dataset.g, x.value, !!x.title]);
  const lines = () => [...document.querySelectorAll('[data-rwarn] > div')].map(x => x.textContent);
  out.warn0 = lines(); out.apply0 = q('[data-rapply]').disabled;
  out.foot = [...document.querySelectorAll('#md .mfoot button')].filter(b => getComputedStyle(b).display !== 'none').map(b => [b.textContent.trim(), b.classList.contains('primary')]);
  const g1 = q('[data-pw="move"][data-g="1"]'), keep = g1.value;
  g1.value = '100'; g1.dispatchEvent(new Event('input')); await sleep(400);
  out.warnCeil = lines(); out.applyCeil = q('[data-rapply]').disabled;
  out.checkBody = __radar.calls.filter(c => c[1].endsWith('/check')).pop()[2].move.slice(0, 2);
  g1.value = keep; g1.dispatchEvent(new Event('input')); await sleep(400);
  out.applyBack = q('[data-rapply]').disabled;
  const m =q('[data-rmargin]'); m.value = '20'; m.dispatchEvent(new Event('change')); await sleep(600);
  out.propose = __radar.calls.filter(c => c[1].endsWith('/propose')).map(c => c[2]);
  out.g0b = q('[data-pw="move"][data-g="0"]').value;
  return JSON.stringify(out); })()"""
STEP3 = """(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms)), q = s => document.querySelector(s), out = {};
  q('[data-pw="still"][data-g="8"]').value = '44';
  q('[data-rapply]').click(); await sleep(300);        // refused once (400): the proposal stays, Apply again
  out.stay = !!q('[data-rapply]') && !q('[data-rapply]').disabled && !q('[data-rdone]') && q('[data-pw="still"][data-g="8"]').value === '44';
  q('[data-rapply]').click(); await sleep(300);
  out.job1 = q('[data-rjob]').textContent; out.doneBusy = q('[data-rdone]').disabled && q('[data-ragain]').disabled;
  out.foot = [...document.querySelectorAll('#md .mfoot button')].filter(b => getComputedStyle(b).display !== 'none').map(b => [b.textContent.trim(), b.classList.contains('primary')]);
  await sleep(2400);
  out.job2 = q('[data-rjob]').textContent; out.doneBusy2 = q('[data-rdone]').disabled;
  out.apply = __radar.calls.filter(c => c[1].endsWith('/apply')).pop()[2];
  out.check = q('[data-rlive]').textContent;
  return JSON.stringify(out); })()"""
STEP4 = """(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms)), q = s => document.querySelector(s), out = {};
  q('[data-rdone]').click(); await sleep(800);
  out.deletes = __radar.calls.filter(c => c[0] === 'DELETE').length;
  out.reopened = Home.modalId();
  __radar.set({state: 'sampling'});
  HomePlugins.openWindow('radar.calibrate', 'sensor_1'); await sleep(600);
  out.sitDefault = q('[data-rsit]').checked; q('[data-rsit]').checked = false; q('[data-rsec]').value = '20';
  q('[data-rgo]').click(); await sleep(1200);
  out.calibrate2 = __radar.calls.filter(c => c[1] === '/api/radar/sensor_1/calibrate').pop();
  Home.closeModal(); await sleep(600);
  out.deletes2 = __radar.calls.filter(c => c[0] === 'DELETE').length;
  const n = __radar.calls.length; await sleep(2200);
  out.pollsAfterClose = __radar.calls.slice(n).filter(c => c[1].startsWith('/api/radar/sessions/')).length;
  out.errs = (window.__errs || []).slice(0, 3);
  return JSON.stringify(out); })()"""


async def _run(ws_url: str, url: str, safe: bool = False) -> dict:
    import websockets
    shots = os.environ.get("RADAR_SHOTS")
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

        async def ev(js):
            r = await call("Runtime.evaluate", expression=js, awaitPromise=True, returnByValue=True)
            v = (r.get("result") or {}).get("value")
            return json.loads(v) if isinstance(v, str) and v.startswith("{") else {"error": json.dumps(r)[:600]}

        async def shot(name):
            if shots:
                img = await call("Page.captureScreenshot", format="png")
                pathlib.Path(shots).mkdir(parents=True, exist_ok=True)
                (pathlib.Path(shots) / f"{name}.png").write_bytes(base64.b64decode(img["data"]))
        await call("Page.addScriptToEvaluateOnNewDocument", source="window.__errs = []; addEventListener('error', e => __errs.push(String(e.message)));")
        await call("Emulation.setDeviceMetricsOverride", width=1000, height=900, deviceScaleFactor=1, mobile=False)
        await call("Page.navigate", url=url)
        await asyncio.sleep(6)
        await call("Runtime.evaluate", expression=SETUP % json.dumps(CFG), returnByValue=True)
        out = {"s1": await ev(STEP1)}
        await shot("1-measuring")
        out["s2"] = await ev(STEP2)
        await shot("2-proposal")
        out["s3"] = await ev(STEP3)
        await shot("3-check")
        out["s4"] = await ev(STEP4)
        return out


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_the_calibration_window_measures_proposes_applies_checks_and_always_ends_its_session(monkeypatch):
    sys.path.insert(0, str(ROOT / "tests"))
    import ui_sweep
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    r = ui_sweep.sweep()
    s1, s2, s3, s4 = r["s1"], r["s2"], r["s3"], r["s4"]
    assert s1.get("section") and s1["zoneInputs"] == 16 and s1["zoneNa"] == 2, r          # still gates 0-1: never said
    assert s1["zonePost"] == ["POST", "/api/radar/sensor_1", {"move": [None, 35, None, None, None, None, None, None, None],
                                                             "still": [None] * 9, "timeout": 30}]
    assert s1["gap"] == ["3", "8", "3"] and s1["zoneBusy"] and "Writing 0 of 2, 3 s apart" in s1["zoneLine1"], s1      # the write follows in the background
    assert not s1["zoneBusy2"] and s1["zoneLine2"] == "1 of 2 taken; not taken: Hold time after the last presence", s1
    assert s1["primaries"] == 0 and s1["primaries2"] == 0 and s1["foot"] == [["Cancel", False, False]], s1   # no primary before the proposal; Cancel = Exit at the top, nothing else while it only shows
    assert s1["startText"] and s1["calibrate"][2] == {"seconds": 20, "sit": True} and s1["bars"] == 9 and "of 30 s" in s1["progress"], s1
    assert s1["cardErr"] == "The house did not answer" and s1["cardText"] == "Presence: someone is here", s1   # hold off: no radar phrase
    assert s1["refresh"] == "5" and s1["livePatch"] == ["PATCH", "/api/radar/settings", {"live_s": 7}], s1
    assert "Sitting still:" in s1["progress"] and s1["left"] and s1["sample"][2] == {}, s1
    assert s1["leaving"].startswith("Leaving: the room is read after 1"), s1                       # 15 s grace, 1-2 s gone
    assert s2["warn0"] == ["Gate 0, moving: the threshold is at or above what you gave sitting still, the radar would not see you there.",
                           "Gate 0, moving: the threshold is only 2.5 times the noise (under 3): ghosts are likely."], s2
    assert s2["apply0"] is False and s2["applyCeil"] is True and s2["applyBack"] is False, s2
    assert any("top of the scale" in x for x in s2["warnCeil"]) and s2["checkBody"][1] == 100, s2
    assert s3["stay"], s3
    # the step buttons are the footer: its confirm is the step's own (Start, Apply, Done), never a plain Accept that drops the session
    assert s1["startFoot"] == [["Start", False]], s1
    assert s2["foot"] == [["Measure again", False], ["Apply", True]] and s3["foot"] == [["Measure again", False], ["Done", True]], (s2, s3)
    assert s2["na"] == [["still", "0", "n/a", True], ["still", "1", "n/a", True]], s2
    assert s2["inputs"] == 18 and s2["g0"] == str(min(100, round(60 + (3 * 13) % 11 + 10)))       # peak + 10
    assert s2["propose"] == [{}, {"margin": 20}] and s2["g0b"] == str(min(100, round(60 + (3 * 13) % 11 + 20)))
    assert s3["apply"]["still"][:2] == [None, None] and s3["apply"]["still"][8] == 44 and len(s3["apply"]["move"]) == 9 and "Presence" in s3["check"] and "seen" in s3["check"], s3
    assert s3["job1"] == "Writing 1 of 3, 3 s apart" and s3["doneBusy"] and s3["job2"] == "3 of 3 taken" and not s3["doneBusy2"], s3
    assert s4["deletes"] == 1 and s4["reopened"] == "sensor_1", s4
    assert s4["sitDefault"] is True and s4["calibrate2"][2] == {"seconds": 20}, s4     # 'Sit still first' unchecked
    assert s4["deletes2"] == 2 and s4["pollsAfterClose"] == 0 and s4["errs"] == [], s4


# ---- the card's "Last triggers" and the gate texts per module (a fake /api/radar in the page, nothing reaches a device) ----
SETUP_T = """(() => {
  const calls = [];
  const base = {device: 'sensor_1', present: true, hold_on: true, raw: true, moving: null, still: null, gate: null, held: false, since: null,
    released: null, last_motion_s: null, release: null, silent_s: 300, energy: null, live_s: 60};
  const TR = (items, total, blips, distance) => ({items, total, blips, n: 3, blip_s: 15, window_s: 3, log: 1, distance, module: 'ld2410', gate_cm: 75, max_gate: 8});
  window.__fx = {hold: null, live: null};
  window.__mk = {
    hold: (cfg, st) => ({device: 'sensor_1', config: Object.assign({on: true, exit_on: false, silent_s: 300, empty_s: 30, exit_from: 7, exit_to: 8, max_s: 3600,
      moving_topic: '', still_topic: '', distance_topic: ''}, cfg), limits: {exit_from: [0, 8], exit_to: [0, 8], empty_s: [3, 600], max_s: [300, 43200], silent_s: [10, 3600]},
      state: Object.assign({held: false, since: null, released: null, raw: null, moving: null, still: null, gate: null, door_gate: null, gate_cm: 75}, st)}),
    live: x => Object.assign({}, base, x), TR};
  window.__calls = calls;
  Home.api = async (path, opts) => {
    const method = (opts && opts.method) || 'GET', body = opts && opts.body ? JSON.parse(opts.body) : null;
    calls.push([method, path, body]);
    if(path === '/api/radar/devices') return {devices: {sensor_1: {calibrate: false, hide: [], zones: false, hold: true}}};
    if(path === '/api/radar/sensor_1/hold') return __fx.hold;
    if(path === '/api/radar/sensor_1/live') return __fx.live;
    if(path === '/api/radar/settings') return {};
    return {};
  };
  return 'ok'; })()"""
STEP_T = """(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms)), q = s => document.querySelector(s), out = {}, M = __mk;
  await HomePlugins.reload();
  const scen = async (name, hold, live) => {
    __fx.hold = hold; __fx.live = live; Home.closeModal(); await sleep(400); Home.openDevice('sensor_1'); await sleep(900);
    out[name] = {trig: !!q('[data-rtrig]'), list: q('[data-rtlist]') ? q('[data-rtlist]').textContent : null, hold: q('[data-rhold]').textContent,
      card: q('[data-rlivecard]').textContent, inputs: [...document.querySelectorAll('[data-tset]')].map(e => e.dataset.tset)};
  };
  await scen('empty', M.hold({}, {}), M.live({triggers: M.TR([], 0, [], false)}));
  const few = [{at: 1700000000, gate: 3, cm: 230, found: 'with', s: 7, open: false, cut: false}, {at: 1700000100, gate: null, cm: null, found: 'never', s: null, open: false, cut: true},
    {at: 1700000200, gate: 12, cm: 880, found: 'with', s: null, open: true, cut: false}];
  await scen('few', M.hold({}, {}), M.live({triggers: M.TR(few, 5, [{gate: 3, count: 2}, {gate: null, count: 1}], true)}));
  q('[data-rtrig]').open = true; q('[data-rtrig]').dispatchEvent(new Event('toggle'));
  const n = q('[data-tset="trig_n"]'); n.value = '5'; n.dispatchEvent(new Event('change')); await sleep(500);
  out.patchN = __calls.filter(c => c[0] === 'PATCH' && c[1] === '/api/radar/settings').pop();
  out.openAfter = !!q('[data-rtrig]') && q('[data-rtrig]').open;
  const lg = q('[data-tset="trig_log"]'); lg.checked = false; lg.dispatchEvent(new Event('change')); await sleep(500);
  out.patchLog = __calls.filter(c => c[0] === 'PATCH' && c[1] === '/api/radar/settings').pop();
  out.minmax = [q('[data-tset="trig_n"]').min, q('[data-tset="trig_n"]').max, q('[data-tset="trig_blip_s"]').max, q('[data-tset="trig_window_s"]').max];
  await scen('absent', M.hold({}, {}), M.live({}));
  await scen('ld2420', M.hold({}, {gate_cm: 70}), M.live({triggers: M.TR([], 0, [], true)}));
  await scen('ld2420typed', M.hold({moving_topic: 'x/moving/state'}, {gate_cm: 70, moving: true, gate: 10, door_gate: 8}),
    M.live({moving: true, gate: 10, door_gate: 8, gate_cm: 70, triggers: M.TR([], 0, [], true)}));
  await scen('ld2410', M.hold({moving_topic: 'x/moving/state'}, {moving: true, gate: 2, door_gate: 2}), M.live({moving: true, gate: 2, door_gate: 2, gate_cm: 75}));
  out.errs = (window.__errs || []).slice(0, 3);
  return JSON.stringify(out); })()"""


async def _run_t(ws_url: str, url: str, safe: bool = False) -> dict:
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
        await call("Page.addScriptToEvaluateOnNewDocument", source="window.__errs = []; addEventListener('error', e => __errs.push(String(e.message)));")
        await call("Emulation.setDeviceMetricsOverride", width=1000, height=900, deviceScaleFactor=1, mobile=False)
        await call("Page.navigate", url=url)
        await asyncio.sleep(6)
        await call("Runtime.evaluate", expression=SETUP_T, returnByValue=True)
        r = await call("Runtime.evaluate", expression=STEP_T, awaitPromise=True, returnByValue=True)
        v = (r.get("result") or {}).get("value")
        return json.loads(v) if isinstance(v, str) and v.startswith("{") else {"error": json.dumps(r)[:800]}


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_the_card_lists_the_last_triggers_and_says_the_truth_about_the_gates_of_each_module(monkeypatch):
    sys.path.insert(0, str(ROOT / "tests"))
    import ui_sweep
    monkeypatch.setattr(ui_sweep, "_cdp", _run_t)
    r = ui_sweep.sweep()
    assert "error" not in r, r
    assert r["empty"]["trig"] and "No triggers yet" in r["empty"]["list"] and "No short triggers in 24 h" in r["empty"]["list"], r["empty"]
    assert "No distance channel: the gate is unknown" in r["empty"]["list"], r["empty"]          # no distance topic: the gate is unknown
    assert r["empty"]["inputs"] == ["trig_n", "trig_blip_s", "trig_window_s", "trig_log"], r["empty"]
    f = r["few"]["list"]
    assert "Showing the last 3 of 5" in f and "gate 3" in f and "230 cm" in f and "gate ?" in f and "cut by a restart" in f and "still on" in f, f
    assert "Short triggers (under 15 s) in 24 h by gate: gate 3: 2, gate ?: 1" in f and "No distance channel" not in f, f
    assert r["patchN"] == ["PATCH", "/api/radar/settings", {"trig_n": 5}] and r["patchLog"] == ["PATCH", "/api/radar/settings", {"trig_log": 0}], r
    assert r["openAfter"] is True and r["minmax"] == ["1", "50", "120", "10"], r              # the open state survives the re-render
    assert not r["absent"]["trig"] and r["absent"]["inputs"] == [] and r["absent"]["card"], r["absent"]   # an older server: no section
    assert "A gate is 0.7 m here. This radar sends no moving-target topic" in r["ld2420"]["hold"], r["ld2420"]
    assert "(door gate" not in r["ld2420"]["hold"] and "read the door gate" not in r["ld2420"]["hold"] and "read the gate above" not in r["ld2420"]["hold"], r["ld2420"]
    t = r["ld2420typed"]
    assert "(door gate 8)" in t["card"] and "radar: moving at gate 10" in t["card"], t
    assert "A gate is 0.7 m here, but the door gates count 0.75 m gates (0-8)" in t["hold"] and "read the door gate in brackets above" in t["hold"], t
    o = r["ld2410"]
    assert "A gate is 0.75 m. The door gates are the ones by the door only, not where people sit or stand: walk out and read the gate above." in o["hold"], o
    assert "radar: moving at gate 2" in o["card"] and "door gate" not in o["card"], o
    assert r["errs"] == [], r
