// Presence radar: in the window of a yashGen LD2410 device, its zones (thresholds per gate, the farthest gates, the hold
// time) and the calibration wizard: the empty room measured with engineering mode on, thresholds proposed, applied and
// checked live. The server switches engineering mode off at the end, on cancel, on an error and when nobody asks.
(() => {
  const esc = Home.escapeHtml;
  const api = (path, opts) => Home.api(path, opts);
  const send = (method, path, body) => api(path, {method, headers: {'Content-Type': 'application/json'}, body: body ? JSON.stringify(body) : undefined});
  const enc = encodeURIComponent;
  let radar = {};                        // device id -> {calibrate, hide}
  const load = async () => {
    if(!Home.can('GET /api/radar/devices')) return;
    try { radar = (await api('/api/radar/devices')).devices || {}; } catch(e){ radar = {}; }
  };
  const meters = (g, m) => i18n('{0} m', (g * m).toFixed(2));
  const num = v => v === null || v === undefined ? '' : String(Math.round(v));
  const pct = v => Math.max(0, Math.min(100, Number(v) || 0));
  const NA_WHY = 'The device never said this value, so it is not written (some radars ignore it at near gates).';

  // ---- a write in the background (the server paces it, reads it back and writes again what did not take) ----
  const ONE = [['max_move_gate', 'Farthest gate, moving'], ['max_still_gate', 'Farthest gate, still'], ['min_gate', 'Nearest gate'],
    ['max_gate', 'Farthest gate'], ['timeout', 'Hold time after the last presence']];
  const running = j => !!j && ['reading', 'writing', 'checking'].includes(j.state);
  const what = x => x.key === 'threshold' ? i18n(x.way === 'move' ? 'gate {0}, moving' : 'gate {0}, still', x.gate)
    : i18n((ONE.find(([k]) => k === x.key) || [x.key, x.key])[1]);
  const progress = j => j.state === 'reading' ? i18n('Reading the values of the device...')
    : j.state === 'checking' ? i18n('Reading back what the device took: {0} of {1} written', j.sent, j.total)
    : i18n('Writing {0} of {1}, {2} s apart', j.sent, j.total, j.gap);
  const result = j => {
    if(j.state === 'error') return i18n(j.error || 'The values were not written');
    if(j.state === 'stopped') return i18n('Stopped: {0} of {1} written', j.sent, j.total);
    const mine = j.items.filter(x => !x.unchanged), ok = mine.filter(x => x.ok === true).length;
    const bad = mine.filter(x => x.ok === false).map(what), blind = mine.filter(x => x.ok === null).map(what);
    if(!mine.length) return i18n('Nothing to write: the device has these values already');
    return [bad.length ? i18n('{0} of {1} taken; not taken: {2}', ok, mine.length, bad.join(', ')) : i18n('{0} of {1} taken', ok, mine.length),
      blind.length ? i18n('written, not read back: {0}', blind.join(', ')) : ''].filter(Boolean).join('; ');
  };
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  // how the server writes (Advanced): key, label, why, min, max, step
  const WRITE = [['gap', 'Pause between two writes, s', 'the radar drops writes sent back to back', 0.5, 10, 0.5],
    ['readback', 'Wait for the read-back, s', 'after a write the device says its values again', 2, 30, 1],
    ['tries', 'Tries per value', 'a value that did not take is written again', 1, 5, 1]];

  // ---- the zones: every gate's two thresholds, the farthest gates and the hold time, sent as edited ----
  const zones = async (box, d, note) => {
    let c;
    try { c = await api(`/api/radar/${enc(d.id)}`); } catch(e){ box.textContent = e.message || String(e); return; }
    // a value the device never said is not written: n/a, read-only (generic: unknown state, never a guess)
    const L = c.limits, inp = (w, g, v) => v === null ? `<input type="text" value="${esc(i18n('n/a'))}" title="${esc(i18n(NA_WHY))}" disabled style="width:64px">`
      : `<input type="number" data-w="${w}" data-g="${g}" min="${L.min}" max="${L.max}" step="${L.step}" value="${num(v)}" style="width:64px">`;
    const rows = c.gates.map(g => `<tr><td>${g}</td><td class="bindcaption">${esc(meters(g, c.gate_m))}</td>
      <td>${c.move[g] === undefined ? '' : inp('move', g, c.move[g])}</td><td>${c.still[g] === undefined ? '' : inp('still', g, c.still[g])}</td></tr>`).join('');
    const one = ONE.filter(([k]) => c.one[k]).map(([k, label]) => { const x = c.one[k];
      return `<div class="row"><span class="rlabel">${esc(i18n(label))}</span><span class="rval"><input type="number" data-fix="${k}" min="${x.min}" max="${x.max}" step="${x.step}"
        value="${num(x.value)}" style="width:72px"> <span class="unit">${esc(i18n(x.unit || ''))}</span></span></div>`; }).join('');
    box.innerHTML = `<div class="bindcaption">${esc(i18n('A gate is {0} m of distance. A lower threshold sees less movement; n/a: the device did not say.', String(c.gate_m)))}${
        c.firmware ? ' ' + esc(i18n('Radar firmware: {0}', c.firmware)) : ''}</div>
      <table class="rzt" style="width:100%;border-collapse:collapse;margin:6px 0"><tr class="bindcaption"><td>${esc(i18n('Gate'))}</td><td>${esc(i18n('From'))}</td>
      <td>${esc(i18n(L.unit === '%' ? 'Moving, %' : 'Moving'))}</td><td>${esc(i18n(L.unit === '%' ? 'Still, %' : 'Still'))}</td></tr>${rows}</table>${one}
      <div class="row"><button class="dlg-btn primary" data-zsave>${esc(i18n('Send to the device'))}</button></div>
      <div class="bindcaption" data-zjob>${esc(note || '')}</div>
      ${Home.advanced(`<div class="row"><span class="rlabel">${esc(i18n('Longest hold time offered, s'))}<br><span class="bindcaption">${
        esc(i18n('the device takes up to 65535 s'))}</span></span><span class="rval"><input type="number" data-tmax min="10" max="65535" value="${c.settings.timeout_max}"
        style="width:80px"></span></div>${WRITE.map(([k, label, why, lo, hi, step]) => `<div class="row"><span class="rlabel">${esc(i18n(label))}<br><span
        class="bindcaption">${esc(i18n(why))}</span></span><span class="rval"><input type="number" data-set="${k}" min="${lo}" max="${hi}" step="${step}"
        value="${c.settings[k]}" style="width:80px"></span></div>`).join('')}`)}`;
    const setting = (sel, key) => { const el = box.querySelector(sel);
      el.onchange = async () => {
        try { await send('PATCH', '/api/radar/settings', {[key]: Number(el.value)}); Home.toast(i18n('Saved')); zones(box, d); }
        catch(e){ Home.toast(i18n(e.message || String(e))); }
      }; };
    setting('[data-tmax]', 'timeout_max');
    WRITE.forEach(([k]) => setting(`[data-set="${k}"]`, k));
    box.querySelector('[data-zsave]').onclick = async ev => {
      const body = {move: c.gates.map(() => null), still: c.gates.map(() => null)};
      let n = 0;
      box.querySelectorAll('[data-w]').forEach(e => { const g = +e.dataset.g, w = e.dataset.w;
        if(e.value.trim() !== '' && Number(e.value) !== c[w][g]){ body[w][g] = Number(e.value); n++; } });
      box.querySelectorAll('[data-fix]').forEach(e => { const k = e.dataset.fix;
        if(e.value.trim() !== '' && Number(e.value) !== c.one[k].value){ body[k] = Number(e.value); n++; } });
      if(!n){ Home.toast(i18n('Nothing changed')); return; }
      const btn = ev.currentTarget, line = box.querySelector('[data-zjob]');
      btn.disabled = true;
      let j;
      try { j = await send('POST', `/api/radar/${enc(d.id)}`, body); }
      catch(e){ btn.disabled = false; Home.toast(i18n(e.message || String(e))); return; }
      while(running(j)){                                // the window may close meanwhile: then nobody follows it
        line.textContent = progress(j);
        await sleep(1000);
        if(!box.isConnected) return;
        try { j = await api(`/api/radar/jobs/${enc(j.id)}`); } catch(e){ line.textContent = i18n(e.message || String(e)); btn.disabled = false; return; }
      }
      Home.toast(i18n(j.state === 'done' ? 'Sent to the device' : 'The values were not written'));
      zones(box, d, result(j));
    };
  };

  // ---- keep presence while still: the server holds the presence; here the option, its settings and the hold now ----
  const WHY = {exit: 'walked out through the door gates', max: 'a still target only, no movement for long', silent: 'nobody seen for the leave delay',
    offline: 'radar offline', off: 'turned off'};
  const hm = t => new Date(t * 1000).toTimeString().slice(0, 5);
  const HOLD = [['empty_s', 'Released after a move at the door gates and an empty room, s', 1], ['exit_from', 'Door gates, from', 1],
    ['exit_to', 'Door gates, to', 1], ['max_s', 'A still target with no movement holds at most, min', 60]];
  // what the radar says now: helps to find the door gates (walk out and read the gate)
  // nothing known of the targets (hold off, or no frame yet): no phrase at all, never a guessed 'nobody'
  const live = s => s.moving ? (s.door_gate != null && s.door_gate !== s.gate ? i18n('radar: moving at gate {0} (door gate {1})', s.gate == null ? '?' : s.gate, s.door_gate)
    : i18n('radar: moving at gate {0}', s.gate == null ? '?' : s.gate)) : s.still ? i18n('radar: still target')
    : s.moving == null && s.still == null ? '' : i18n('radar: nobody');
  const holdStatus = (c, s) => !c.on ? '' : [s.held ? i18n('Held since {0}', hm(s.since))
    : s.released ? i18n('Released at {0}: {1}', hm(s.released.at), i18n(WHY[s.released.why] || s.released.why)) : i18n('Not held: nobody seen yet'), live(s)].filter(Boolean).join('; ');
  // ---- the live state in words and bars (read every `live_s` seconds while the card is open) ----
  const mins = s => s < 90 ? i18n('{0} s', s) : i18n('{0} min', Math.round(s / 60));
  const liveWords = v => {
    const out = [v.present === null || v.present === undefined ? i18n('Presence: unknown') : i18n(v.present ? 'Presence: someone is here' : 'Presence: the room is empty'), live(v)];
    if(v.hold_on){
      if(v.held){
        out.push(i18n('Held since {0}', hm(v.since)));
        if(v.last_motion_s !== null && v.last_motion_s !== undefined) out.push(i18n('last movement {0} ago', mins(v.last_motion_s)));
        out.push(v.release ? i18n('lets go in {0}: {1}', mins(v.release.in_s), i18n(WHY[v.release.why] || v.release.why)) : i18n('holds while the radar sees a target'));
      } else out.push(v.released ? i18n('Released at {0}: {1}', hm(v.released.at), i18n(WHY[v.released.why] || v.released.why)) : i18n('Not held: nobody seen yet'));
    }
    return out.filter(Boolean).join('; ');
  };
  const liveBars = v => {
    const e = v.energy;
    if(!e) return '';
    if(![...e.move, ...e.still].some(x => x !== null && x !== undefined)) return `<div class="bindcaption">${esc(i18n('Energy per gate shows while engineering mode is on (Calibrate presence).'))}</div>`;
    return chart({gates: e.gates, gate_m: e.gate_m, live: {move: e.move, still: e.still}}, {move: e.move_threshold, still: e.still_threshold}, 'threshold');
  };
  // ---- the last triggers: when, at which gate and distance, how long; the short ones per gate for 24 h ----
  const trigLen = x => x.open ? i18n('still on') : x.cut || x.s == null ? i18n('cut by a restart') : mins(Math.round(x.s));
  const trigList = t => {
    const rows = t.items.length ? t.items.map(x => `<div class="bindcaption" data-rtrow>${esc([hm(x.at), i18n('gate {0}', x.gate == null ? '?' : x.gate),
      x.cm == null ? '-' : i18n('{0} cm', x.cm), trigLen(x)].join('  '))}</div>`).join('') : `<div class="bindcaption">${esc(i18n('No triggers yet'))}</div>`;
    const more = t.total > t.items.length ? `<div class="bindcaption">${esc(i18n('Showing the last {0} of {1}', t.items.length, t.total))}</div>` : '';
    const blips = t.blips.length ? t.blips.map(b => i18n('gate {0}: {1}', b.gate == null ? '?' : b.gate, b.count)).join(', ') : i18n('No short triggers in 24 h');
    return rows + more + `<div class="bindcaption" data-rtblip>${esc(t.blips.length ? i18n('Short triggers (under {0} s) in 24 h by gate:', t.blip_s) + ' ' + blips : blips)}</div>`
      + (t.distance ? '' : `<div class="bindcaption">${esc(i18n('No distance channel: the gate is unknown'))}</div>`);
  };
  const TSET = [['trig_n', 'n', 'Show the last, triggers', 1, 50], ['trig_blip_s', 'blip_s', 'Short trigger: under, s', 1, 120],
    ['trig_window_s', 'window_s', 'Distance window, s', 1, 10]];
  const trigBlock = (t, open) => `<details data-rtrig${open ? ' open' : ''}><summary>${esc(i18n('Last triggers'))}</summary><div data-rtlist>${trigList(t)}</div>${Home.advanced(
    TSET.map(([k, f, label, lo, hi]) => `<div class="row"><span class="rlabel">${esc(i18n(label))}</span><span class="rval"><input type="number" data-tset="${k}" min="${lo}"
      max="${hi}" step="1" value="${t[f]}" style="width:72px"></span></div>`).join('')
    + `<div class="row"><span class="rlabel">${esc(i18n('Write each trigger to the history'))}</span><span class="rval"><input type="checkbox" data-tset="trig_log"${t.log ? ' checked' : ''}></span></div>`)}</details>`;
  const liveCard = async (box, d, host) => {
    host._lt = (host._lt || 0) + 1;                     // a newer card replaces this loop
    const mine = host._lt;
    let period = 5;
    while(box.isConnected && host._lt === mine){
      try {
        const v = await api(`/api/radar/${enc(d.id)}/live`);
        if(!box.isConnected || host._lt !== mine) return;
        box.innerHTML = `<div data-rwords>${esc(liveWords(v))}</div>${liveBars(v)}`;
        const tl = v.triggers && host.querySelector('[data-rtlist]');
        if(tl) tl.innerHTML = trigList(v.triggers);       // only the list: the inputs beside it keep their focus
        period = v.live_s || 5;
      } catch(e){ if(box.isConnected && host._lt === mine) box.textContent = i18n(e.message || String(e)); }   // tried again next period
      await sleep(period * 1000);
    }
  };
  const numRow = (k, label, sc, L, c) => `<div class="row"><span class="rlabel">${esc(i18n(label))}</span><span class="rval"><input type="number" data-hk="${k}"
      data-sc="${sc}" min="${L[k][0] / sc}" max="${L[k][1] / sc}" step="1" value="${Math.round(c[k] / sc)}" style="width:72px"></span></div>`;
  const hold = async (box, d) => {
    let h;
    try { h = await api(`/api/radar/${enc(d.id)}/hold`); } catch(e){ box.textContent = e.message || String(e); return; }
    let lv = {};                                         // the card's refresh is a setting of the wizard too (live_s)
    try { lv = await api(`/api/radar/${enc(d.id)}/live`); } catch(e){ /* the default is shown */ }
    const liveS = lv.live_s || 5;
    const c = h.config, L = h.limits;
    // an LD2420 gate is 0.7 m; the door gates count 0.75 m gates and need a moving-target topic a stock LD2420 does not have
    const adv = h.state.gate_cm === 70 ? (c.moving_topic ? 'A gate is 0.7 m here, but the door gates count 0.75 m gates (0-8). The door gates are the ones by the door only, not where people sit or stand: walk out and read the door gate in brackets above.'
      : 'A gate is 0.7 m here. This radar sends no moving-target topic, so the door gates are not used (they need one and count 0.75 m gates). See where it triggers in Last triggers below.')
      : 'A gate is 0.75 m. The door gates are the ones by the door only, not where people sit or stand: walk out and read the gate above.';
    const door = `<div class="row"><span class="rlabel">${esc(i18n('Release fast after a move at the door gates'))}</span>
      <span class="rval"><input type="checkbox" data-hexit${c.exit_on ? ' checked' : ''}></span></div>`;
    const nums = door + HOLD.map(([k, label, sc]) => numRow(k, label, sc, L, c)).join('');
    const tops = [['moving_topic', 'Moving target topic'], ['still_topic', 'Still target topic'], ['distance_topic', 'Moving distance topic (cm)']]
      .map(([k, label]) => `<div class="row"><span class="rlabel">${esc(i18n(label))}</span><span class="rval"><input type="text" data-ht="${k}" value="${esc(c[k] || '')}"
      style="width:240px"></span></div>`).join('');
    box.className = '';
    box.innerHTML = `<div data-rlivecard class="bindcaption"></div><div class="row"><span class="rlabel">${esc(i18n('Keep presence while still'))}<br><span class="bindcaption">${
      esc(i18n('Held while the radar sees a moving or a still target; released when it sees nobody for the leave delay'))}</span></span>
      <span class="rval"><input type="checkbox" data-hon${c.on ? ' checked' : ''}></span></div>
      ${c.on ? numRow('silent_s', 'Leave delay: released after nobody is seen for, s', 1, L, c) : ''}<div class="bindcaption" data-hstat>${esc(holdStatus(c, h.state))}</div>
      ${lv.triggers ? trigBlock(lv.triggers, box._topen) : ''}
      ${Home.advanced(`<div class="bindcaption">${esc(i18n(adv))}</div>${nums}${tops}
      <div class="row"><span class="rlabel">${esc(i18n('Card refresh, seconds'))}<br><span class="bindcaption">${esc(i18n('how often the live state on the card is read'))}</span></span>
      <span class="rval"><input type="number" data-hlive min="2" max="60" step="1" value="${liveS}" style="width:72px"></span></div>`)}`;
    const patch = async body => {
      try { await send('PATCH', `/api/radar/${enc(d.id)}/hold`, body); Home.toast(i18n('Saved')); hold(box, d); }
      catch(e){ Home.toast(i18n(e.message || String(e))); }
    };
    const rt = box.querySelector('[data-rtrig]');
    if(rt) rt.addEventListener('toggle', () => { box._topen = rt.open; });
    box.querySelectorAll('[data-tset]').forEach(el => { el.onchange = async () => {
      try { await send('PATCH', '/api/radar/settings', {[el.dataset.tset]: el.type === 'checkbox' ? (el.checked ? 1 : 0) : Number(el.value)}); Home.toast(i18n('Saved')); hold(box, d); }
      catch(err){ Home.toast(i18n(err.message || String(err))); }
    }; });
    box.querySelector('[data-hon]').onchange = e => patch({on: e.target.checked});
    box.querySelector('[data-hexit]').onchange = e => patch({exit_on: e.target.checked});
    box.querySelectorAll('[data-hk]').forEach(el => { el.onchange = () => patch({[el.dataset.hk]: Math.round(Number(el.value) * Number(el.dataset.sc))}); });
    box.querySelectorAll('[data-ht]').forEach(el => { el.onchange = () => patch({[el.dataset.ht]: el.value.trim()}); });
    box.querySelector('[data-hlive]').onchange = async e => {
      try { await send('PATCH', '/api/radar/settings', {live_s: Number(e.target.value)}); Home.toast(i18n('Saved')); hold(box, d); }
      catch(err){ Home.toast(i18n(err.message || String(err))); }
    };
    const again = async () => {                         // the status line follows the hold while the card is open
      await sleep(5000);
      if(!box.isConnected || !c.on) return;
      try { const n = await api(`/api/radar/${enc(d.id)}/hold`); const st = box.querySelector('[data-hstat]'); if(st) st.textContent = holdStatus(n.config, n.state); } catch(e){ return; }
      again();
    };
    again();
    liveCard(box.querySelector('[data-rlivecard]'), d, box);
  };

  // ---- the wizard ----
  // one gate: its moving and still bars, a line for the peak (sampling) or the threshold (check)
  const bar = (v, mark, color) => `<div style="flex:1;position:relative;height:100%;background:var(--card2, rgba(148,163,184,.12));border-radius:3px">
    <div style="position:absolute;bottom:0;left:0;right:0;height:${pct(v)}%;background:${color};border-radius:3px"></div>${mark === null || mark === undefined ? ''
    : `<div style="position:absolute;left:-2px;right:-2px;bottom:${pct(mark)}%;border-top:2px solid var(--txt)"></div>`}</div>`;
  const chart = (v, marks, markName) => `<div style="display:flex;gap:6px;height:150px;margin:8px 0" data-chart>${v.gates.map((g, i) =>
      `<div style="flex:1;display:flex;flex-direction:column;min-width:0"><div style="flex:1;display:flex;gap:2px">${bar(v.live.move[i], marks.move[i], 'var(--accent)')}${
        bar(v.live.still[i], marks.still[i], 'var(--on)')}</div><div class="bindcaption" style="text-align:center;white-space:nowrap">${esc(meters(g, v.gate_m))}</div></div>`).join('')}</div>
    <div class="bindcaption"><span style="display:inline-block;width:10px;height:10px;border-radius:2px;background:var(--accent)"></span> ${esc(i18n('moving'))} &nbsp; <span style="display:inline-block;width:10px;height:10px;border-radius:2px;background:var(--on)"></span> ${esc(i18n('still'))}
      &nbsp; \u2014 ${esc(i18n(markName))}</div>`;

  // the wizard's own limits (Advanced): key, label, why, min, max, step
  const WIZ = [['still_seconds', 'Sit still for, seconds', 'the person sits still before leaving', 10, 300, 5],
    ['leave_s', 'Time to leave, seconds', 'the empty room is read only after this long', 0, 120, 5],
    ['min_ratio', 'Warn under this many times the noise', 'a threshold close to the noise brings ghosts', 1, 10, 0.5],
    ['live_s', 'Card refresh, seconds', 'how often the live state on the card is read', 2, 60, 1]];
  const warnText = (w, g, way0, r, min, way = way0 === 'move' ? 'moving' : 'still') => w === 'ceiling' ? i18n('Gate {0}, {1}: the threshold is at the top of the scale and would blind the gate. Lower it or the margin.', g, i18n(way))
    : w === 'deaf' ? i18n('Gate {0}, {1}: the threshold is at or above what you gave sitting still, the radar would not see you there.', g, i18n(way))
    : i18n('Gate {0}, {1}: the threshold is only {2} times the noise (under {3}): ghosts are likely.', g, i18n(way), r, min);

  const wizard = async devId => {
    let c;
    try { c = await api(`/api/radar/${enc(devId)}`); } catch(e){ Home.toast(i18n(e.message || String(e))); return; }
    const d = (Home.devices() || []).find(x => x.id === devId) || {id: devId};
    let sid = null, timer = null, step = '', view = null, prop = null, applied = null;
    const stop = async () => {
      clearInterval(timer); timer = null;
      if(!sid) return null;
      const s = sid; sid = null;
      try { return (await send('DELETE', `/api/radar/sessions/${s}`)).off; } catch(e){ return false; }
    };
    Home.openModal(`<div class="head"><button class="closebtn" onclick="closeModal()">\u00d7</button><h2>${esc(i18n('Calibrate presence'))}</h2></div>
      <div class="body"><section><div class="bindcaption">${esc(Home.showName ? Home.showName(d.name || devId) : d.name || devId)}</div><div data-rstep></div><div data-rlive></div></section></div>
      <div class="mfoot"><button class="dlg-btn" data-rcancel>${esc(i18n('Cancel'))}</button><span data-rfoot style="display:contents"></span></div>`,
      'radar-cal', {onClose: () => { stop(); }});
    const q = s => document.querySelector(s);
    const stepBox = () => q('[data-rstep]'), liveBox = () => q('[data-rlive]');
    // the step's own buttons sit in the footer, so its confirm is the step's; a step that only shows (measuring, an
    // error) has no footer, Exit at the top ends the session
    const foot = html => { const f = q('[data-rfoot]'); if(f) f.innerHTML = html; };
    q('[data-rcancel]').onclick = () => Home.closeModal();         // the same way as Exit: onClose ends the session
    const fail = text => { step = 'error'; stepBox().innerHTML = `<div class="bindcaption" style="color:var(--bad)">${esc(text)}</div>`; liveBox().innerHTML = '';
      foot(''); q('[data-rcancel]').textContent = i18n('Close'); };

    const live = () => {
      const v = view, box = liveBox();
      if(!v || !box) return;
      if(step === 'sitting') box.innerHTML = `<div class="bindcaption">${esc(i18n('Sitting still: {0} of {1} s', Math.min(v.sit_seconds, Math.floor(v.elapsed)), v.sit_seconds))}</div>${chart(v, v.sit, 'the highest while sitting')}`;
      else if(step === 'sampling'){
        const wait = Math.ceil(v.grace - v.elapsed), left = wait > 0;
        box.innerHTML = `<div class="bindcaption">${esc(left ? i18n('Leaving: the room is read after {0} s', wait)
          : i18n('Measuring the empty room: {0} of {1} s', Math.min(v.seconds, Math.max(0, Math.floor(v.elapsed - v.grace))), v.seconds))}</div>${chart(v, v.peak, 'the highest so far')}`;
      }
      else if(step === 'check'){
        const pres = v.presence.length ? v.presence.map(p => `<span style="margin-right:12px"><span style="color:var(--${p.on ? 'ok' : 'bad'})">\u25cf</span> ${esc(p.name)}: ${esc(i18n(p.on ? 'seen' : 'not seen'))}</span>`).join('')
          : esc(i18n('The device names no presence sensor.'));
        const said = w => applied[w].map((x, i) => ((v.now || {})[w] || [])[i] ?? x);     // what the device read back, else what was sent
        const j = v.job, busy = running(j);                 // Done and Measure again wait for the write to end
        q('[data-rjob]').textContent = !j ? '' : busy ? progress(j) : result(j);
        document.querySelectorAll('[data-rdone], [data-ragain]').forEach(b => { b.disabled = busy; });
        box.innerHTML = `<div class="row" data-pres>${pres}</div>${chart(v, {move: said('move'), still: said('still')}, 'threshold')}`;
      }
    };
    const poll = async () => {
      if(!sid) return;
      try { view = await api(`/api/radar/sessions/${sid}`); }
      catch(e){ sid = null; clearInterval(timer); fail(i18n('The calibration ended: engineering mode is off.')); return; }
      if(view.state === 'error' || view.state === 'closed'){ sid = null; clearInterval(timer); fail(i18n(view.error || 'The calibration ended: engineering mode is off.')); return; }
      if(step === 'sitting' && view.state === 'sat'){ sat(); return; }
      if(step === 'sampling' && view.state === 'sampled'){ step = 'proposing'; await proposal(); }
      live();
    };
    const follow = () => { clearInterval(timer); timer = setInterval(poll, 1000); };

    // 1. the empty room
    const start = () => {
      step = 'start';
      const first = !sid;                                // a repeat measure starts at the empty room
      stepBox().innerHTML = `<div>${esc(i18n(first ? 'First you sit still at your usual spot, then you leave. The radar is switched to engineering mode, the room is measured, and thresholds above the measured noise are proposed.'
        : 'Leave the room empty and step out. The radar is switched to engineering mode and the room is measured; then thresholds a little above what it saw are proposed.'))}</div>
        ${first ? `<div class="row"><span class="rlabel">${esc(i18n('Sit still first'))}</span><span class="rval"><input type="checkbox" data-rsit checked></span></div>` : ''}
        <div class="row"><span class="rlabel">${esc(i18n('Measure for, seconds'))}</span><span class="rval"><input type="number" data-rsec min="10" max="300" value="${c.settings.seconds}" style="width:72px"></span></div>
        ${Home.advanced(WIZ.map(([k, label, why, lo, hi, step]) => `<div class="row"><span class="rlabel">${esc(i18n(label))}<br><span
          class="bindcaption">${esc(i18n(why))}</span></span><span class="rval"><input type="number" data-wset="${k}" min="${lo}" max="${hi}" step="${step}"
          value="${c.settings[k]}" style="width:80px"></span></div>`).join(''))}`;
      liveBox().innerHTML = '';
      foot(`<button class="dlg-btn" data-rgo>${Home.icon('play', 14)} ${esc(i18n('Start'))}</button>`);
      WIZ.forEach(([k]) => { const el = q(`[data-wset="${k}"]`);
        el.onchange = async () => {
          try { c.settings = await send('PATCH', '/api/radar/settings', {[k]: Number(el.value)}); el.value = c.settings[k]; Home.toast(i18n('Saved')); }
          catch(err){ Home.toast(i18n(err.message || String(err))); }
        }; });
      q('[data-rgo]').onclick = async e => {
        e.currentTarget.disabled = true;
        const seconds = Number(q('[data-rsec]').value) || c.settings.seconds, sit = first && q('[data-rsit]').checked;
        try { view = sid ? await send('POST', `/api/radar/sessions/${sid}/sample`, {seconds}) : await send('POST', `/api/radar/${enc(devId)}/calibrate`, sit ? {seconds, sit} : {seconds}); }
        catch(err){ fail(i18n(err.message || String(err))); return; }
        sid = view.id;
        if(view.state === 'sitting') sitting(); else sampling();
      };
    };
    // 1a. sitting still at the usual spot, then leaving (the empty room is read after the leave delay)
    const sitting = () => {
      step = 'sitting';
      stepBox().innerHTML = `<div>${esc(i18n('Sit still at your usual spot and do not move.'))}</div>`;
      foot(''); live(); follow();
    };
    const sat = () => {
      step = 'sat';
      stepBox().innerHTML = `<div>${esc(i18n('Done. Now leave the room and close the door, then press the button.'))}</div>`;
      liveBox().innerHTML = '';
      foot(`<button class="dlg-btn primary" data-rleft>${esc(i18n('I have left'))}</button>`);
      q('[data-rleft]').onclick = async e => {
        e.currentTarget.disabled = true;
        try { view = await send('POST', `/api/radar/sessions/${sid}/sample`, {}); }
        catch(err){ fail(i18n(err.message || String(err))); return; }
        sampling();
      };
    };
    const sampling = () => {
      step = 'sampling';
      stepBox().innerHTML = `<div>${esc(i18n('Keep the room empty.'))}</div>`;
      foot(''); live(); follow();
    };

    // 2. the proposal: background peak + margin, old and new side by side, editable; a value never said is n/a, never written
    const proposal = async (margin) => {
      try { prop = await send('POST', `/api/radar/sessions/${sid}/propose`, margin === undefined ? {} : {margin}); }
      catch(e){ fail(i18n(e.message || String(e))); return; }
      step = 'propose';
      const v = view, na = ` title="${esc(i18n(NA_WHY))}"`, unknown = (w, i) => v.old[w][i] === null || v.old[w][i] === undefined;
      const cell = (w, i) => unknown(w, i) ? `<td class="bindcaption">${num(v.peak[w][i]) || '-'}</td><td class="bindcaption"${na}>${esc(i18n('n/a'))}</td>
          <td><input type="text" data-pw="${w}" data-g="${i}" value="${esc(i18n('n/a'))}" disabled${na} style="width:60px"></td>`
        : `<td class="bindcaption">${num(v.peak[w][i]) || '-'}</td><td class="bindcaption">${num(v.old[w][i])}</td>
          <td><input type="number" data-pw="${w}" data-g="${i}" min="0" max="100" value="${num(prop[w][i])}" style="width:60px"${prop[w][i] === null ? ' disabled' : ''}></td>`;
      stepBox().innerHTML = `<div class="row"><span class="rlabel">${esc(i18n('Margin above the empty room'))}</span><span class="rval"><input type="number" data-rmargin min="0" max="100"
          value="${prop.margin}" style="width:64px"> <span class="unit">%</span></span></div>
        <div style="overflow-x:auto"><table style="width:100%;border-collapse:collapse">
        <tr class="bindcaption"><td>${esc(i18n('From'))}</td><td colspan="3">${esc(i18n('Moving: empty room, now, new'))}</td><td colspan="3">${esc(i18n('Still: empty room, now, new'))}</td></tr>
        ${v.gates.map((g, i) => `<tr><td class="bindcaption">${esc(meters(g, v.gate_m))}</td>${cell('move', i)}${cell('still', i)}</tr>`).join('')}</table></div>
        <div data-rwarn class="bindcaption" style="color:var(--bad)"></div>`;
      liveBox().innerHTML = '';
      foot(`<button class="dlg-btn" data-ragain>${esc(i18n('Measure again'))}</button><button class="dlg-btn primary" data-rapply>${esc(i18n('Apply'))}</button>`);
      // the warnings follow the values as edited; a threshold at the top of the scale blocks Apply
      const values = () => { const b = {move: v.gates.map(() => null), still: v.gates.map(() => null)};
        document.querySelectorAll('[data-pw]').forEach(x => { if(x.value.trim() !== '' && !x.disabled) b[x.dataset.pw][+x.dataset.g] = Number(x.value); });
        return b; };
      const warn = checks => {
        const lines = [];
        ['move', 'still'].forEach(w => (checks[w] || []).forEach((k, g) => {     // every warning of a gate, one line each
          if(k) (k.warns || (k.warn ? [k.warn] : [])).forEach(x => lines.push([x, warnText(x, v.gates[g], w, k.ratio, prop.min_ratio)])); }));
        q('[data-rwarn]').innerHTML = lines.map(l => `<div>${esc(l[1])}</div>`).join('');
        q('[data-rapply]').disabled = lines.some(l => l[0] === 'ceiling');
      };
      warn(prop.checks || {});
      document.querySelectorAll('[data-pw]').forEach(x => { x.oninput = async () => {
        try { warn((await send('POST', `/api/radar/sessions/${sid}/check`, values())).checks); } catch(err){ /* the next edit asks again */ } }; });
      q('[data-rmargin]').onchange = e => proposal(Number(e.target.value));
      q('[data-ragain]').onclick = () => start();
      q('[data-rapply]').onclick = async e => {
        e.currentTarget.disabled = true;
        const body = values(), btn = e.currentTarget;
        try { view = await send('POST', `/api/radar/sessions/${sid}/apply`, body); }
        catch(err){                                      // refused (400): stay on the proposal, the values can be fixed
          if(err.status !== 400){ fail(i18n(err.message || String(err))); return; }
          Home.toast(i18n(err.message || String(err))); btn.disabled = false; return;
        }
        applied = {move: body.move.map((x, i) => x ?? v.old.move[i]), still: body.still.map((x, i) => x ?? v.old.still[i])};
        check();
      };
    };

    // 3. the check: the person at their spot, presence and energies live against the new thresholds
    const check = () => {
      step = 'check';
      stepBox().innerHTML = `<div>${esc(i18n('Now stand or sit at your usual spot: the radar must see you. After a change it may see a ghost for about 15 s.'))}</div>
        <div class="bindcaption" data-rjob></div>`;
      foot(`<button class="dlg-btn" data-ragain>${esc(i18n('Measure again'))}</button><button class="dlg-btn primary" data-rdone>${Home.icon('check', 14)} ${esc(i18n('Done'))}</button>`);
      q('[data-ragain]').onclick = () => { clearInterval(timer); start(); follow(); };
      q('[data-rdone]').onclick = async () => {
        const off = await stop();
        Home.toast(i18n(off === false ? 'Engineering mode could not be switched off yet: the house tries again' : 'Calibrated; engineering mode is off'));
        Home.openDevice(devId);
      };
      live();
    };
    start();
  };

  HomePlugins.register({
    onReload: [load],
    windows: [{id: 'radar.calibrate', open: devId => wizard(devId)}],
    help: [
      {id: 'radar.live', screen: 'device', sel: '[data-rlivecard]', title: 'Radar now', text: 'In words and bars: is anyone here, what the radar sees, since when and why the presence is held, when it lets go, and the energy of each gate against its threshold (the energy only while engineering mode is on).'},
      {id: 'radar.triggers', screen: 'device', sel: '[data-rtrig]', title: 'Last triggers', text: 'Each time the radar turns presence on: when, at which gate and distance, and for how long. Short ones (blips) are counted per gate for 24 h, so you can see which gate gives false triggers and raise its threshold.'},
      {id: 'radar.trign', screen: 'device', sel: '[data-tset="trig_n"]', title: 'Show the last, triggers', text: 'How many of the last triggers the list shows (1-50).'},
      {id: 'radar.trigblip', screen: 'device', sel: '[data-tset="trig_blip_s"]', title: 'Short trigger: under, s', text: 'A trigger shorter than this is counted as a blip per gate (1-120 s).'},
      {id: 'radar.trigwin', screen: 'device', sel: '[data-tset="trig_window_s"]', title: 'Distance window, s', text: 'If the distance comes after the trigger, a reading within this many seconds still gives its gate (1-10 s).'},
      {id: 'radar.triglog', screen: 'device', sel: '[data-tset="trig_log"]', title: 'Write each trigger to the history', text: 'On: one history event per trigger with its gate and distance. Off: only the card list; nothing is written later either.'},
      {id: 'radar.sit', screen: 'radar-cal', screenName: 'Calibrate presence', sel: '[data-rsit]', title: 'Sit still first', text: 'Sit still first, then leave: the thresholds come from the noise peak of the empty room plus the margin; the energy you gave sitting still is only checked against them. Off: only the empty room.'},
      {id: 'radar.stillsec', screen: 'radar-cal', screenName: 'Calibrate presence', sel: '[data-wset="still_seconds"]', title: 'Sit still for, seconds', text: 'How long you sit still at your usual spot before leaving (10-300 s).'},
      {id: 'radar.leave', screen: 'radar-cal', screenName: 'Calibrate presence', sel: '[data-wset="leave_s"]', title: 'Time to leave, seconds', text: 'After "I have left" the room is not read for this long, so your own walk out is not counted as noise (0-120 s).'},
      {id: 'radar.ratio', screen: 'radar-cal', screenName: 'Calibrate presence', sel: '[data-wset="min_ratio"]', title: 'Warn under this many times the noise', text: 'A threshold under this many times the measured noise is warned about: ghosts are likely (1-10). A threshold at the top of the scale (100) is always refused.'},
      {id: 'radar.cardrefresh', screen: 'device', sel: '[data-hlive]', title: 'Card refresh, seconds', text: 'How often the live state on the card is read (2-60 s).'},
      {id: 'radar.refresh', screen: 'radar-cal', screenName: 'Calibrate presence', sel: '[data-wset="live_s"]', title: 'Card refresh, seconds', text: 'How often the live state on the card is read (2-60 s).'},
    ],
    modalSections: [{match: d => !!radar[d.id], order: 6, hideCodes: d => (radar[d.id] || {}).hide || [],
      html: d => `<h3>${esc(i18n('Presence radar'))}</h3>${radar[d.id].calibrate ? `<div class="row"><span class="rlabel">${esc(i18n('Thresholds from the empty room'))}</span>
          <span class="rval"><button class="dlg-btn" data-rcal>${Home.icon('chart', 14)} ${esc(i18n('Calibrate presence'))}</button></span></div>` : ''}
        ${radar[d.id].module_calibrate ? `<div class="row"><span class="rlabel">${esc(i18n('Thresholds from the empty room'))}<br><span class="bindcaption">${
          esc(i18n('The radar listens to the empty room itself, then keeps what it found. Leave the room for the whole time.'))}</span></span>
          <span class="rval"><input type="number" data-mcs min="30" max="300" step="10" value="60" style="width:64px" title="${esc(i18n('seconds'))}">
          <button class="dlg-btn" data-mcal>${Home.icon('chart', 14)} ${esc(i18n('Calibrate presence'))}</button></span></div><div class="bindcaption" data-mcout></div>` : ''}
        ${radar[d.id].hold ? '<div data-rhold class="bindcaption">\u2026</div>' : ''}
        ${radar[d.id].zones ? `<details data-rzones><summary>${esc(i18n('Zones'))}</summary><div data-rzbox class="bindcaption">\u2026</div></details>` : ''}`,
      wire(box, d){
        const b = box.querySelector('[data-rcal]');
        if(b) b.onclick = () => wizard(d.id);
        const mb = box.querySelector('[data-mcal]');
        if(mb) mb.onclick = async () => {                   // the module's own calibration (LD2420): a job, followed here
          const out = box.querySelector('[data-mcout]');
          let j;
          mb.disabled = true;
          try { j = await send('POST', `/api/radar/${enc(d.id)}/module-calibrate`, {seconds: Number(box.querySelector('[data-mcs]').value) || 60}); }
          catch(e){ mb.disabled = false; out.textContent = i18n(e.message || String(e)); return; }
          while(['starting', 'listening', 'applying'].includes(j.state)){
            out.textContent = j.state === 'listening' ? i18n('Listening to the empty room: {0} s left', j.left) : i18n(j.state === 'applying' ? 'Keeping the thresholds\u2026' : 'Starting\u2026');
            await sleep(1000);
            if(!box.isConnected) return;
            try { j = await api(`/api/radar/jobs/${enc(j.id)}`); } catch(e){ out.textContent = i18n(e.message || String(e)); mb.disabled = false; return; }
          }
          mb.disabled = false;
          out.textContent = j.state === 'done' ? i18n('Done: the radar keeps the new thresholds.') : i18n(j.error || 'Stopped: nothing was kept.');
        };
        const hb = box.querySelector('[data-rhold]');
        if(hb) hold(hb, d);
        const det = box.querySelector('[data-rzones]');
        let done = false;
        if(det) det.addEventListener('toggle', () => { if(det.open && !done){ done = true; const z = box.querySelector('[data-rzbox]'); z.className = ''; zones(z, d); } });
      }}],
  });
})();
