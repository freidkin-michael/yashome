// Zigbee on the dashboard: "Add" -> pairing, and in a z2m device's modal the rename of its key.
(function(){
  const H = Home, esc = s => Home.escapeHtml(s), T = s => i18n(s);
  const showName = s => (Home.showName ? Home.showName(s) : s);     // for drawing only: a name stays the key everywhere else
  const MODAL = '__zigbee_pair__';
  let poll = null;
  const post = (path, body) => H.api(path, {method: 'POST', headers: {'Content-Type': 'application/json'},
                                            body: body === undefined ? undefined : JSON.stringify(body)});

  async function stopPair(){
    if(poll){ clearInterval(poll); poll = null; }
    try{ await post('/api/zigbee/pair/stop'); }
    catch(e){ H.toast(H.i18n('Pairing may still be open: {0}', String(e.message || e))); }   // it closes by itself after 254 s
  }

  async function openPair(){
    H.openModal(`
      <div class="head">
        <button class="closebtn" onclick="closeModal()">\u00d7</button>
        <h2>${T('Add Zigbee')}</h2>
        <div class="sub">${T('The house is listening for new Zigbee devices. Hold the button on the device for 5-10 s until it blinks fast: it shows up below.')}</div>
      </div>
      <div class="body">
        <div id="zb-banner" style="font-size:13px;color:var(--ok);text-align:center;margin-bottom:10px">${T('Enabling pairing\u2026')}</div>
        <section>
          <h3>${T('Found')}</h3>
          <div id="zb-list"><div class="bindcaption">${T('Nothing yet. Waiting for devices\u2026')}</div></div>
        </section>
      </div>`, MODAL, {onClose: stopPair});
    try{ await post('/api/zigbee/pair/start'); }
    catch(e){ const b = document.querySelector('#zb-banner'); if(b) b.innerHTML =
      `<span style="color:var(--bad)">${T('Could not enable pairing:')} ${esc(String(e.message || e))}</span>`; }
    // closed while start was on its way: its stop may have run first, so stop once more
    if(H.modalId() !== MODAL){ stopPair(); return; }
    if(poll) clearInterval(poll);
    pairPoll();
    poll = setInterval(pairPoll, 2000);
  }

  const nameInput = (f, value) => `<input class="zb-name" data-ieee="${esc(f.ieee)}" data-fn="${esc(f.friendly_name)}"
      placeholder="${T('device name')}" aria-label="${T('device name')}" value="${esc(value)}"
      style="background:var(--card2);border:1px solid var(--line);color:var(--txt);border-radius:8px;padding:6px 10px;font:inherit;width:150px">`;
  const raw = n => /^0x[0-9a-f]+$/i.test(String(n || ''));          // a name z2m made up from the radio address
  const given = {};                                                  // ieee -> the default name it was offered (stays while the list polls)
  const picked = {};                                                 // ieee -> the room picked for it: the name becomes "<Room> <kind>"
  // the default name from what the device is ("Wireless button"), numbered when the house has one by that name already
  function kindName(f){
    if(given[f.ieee]) return given[f.ieee];
    const base = T(f.kind || 'Zigbee device'), taken = new Set([...H.devices().map(d => d.name), ...Object.values(given)]);
    let name = base;
    for(let n = 2; taken.has(name); n++) name = base + ' ' + n;
    return (given[f.ieee] = name);
  }
  const dimLine = t => `<br><span style="color:var(--dim);font-weight:400;font-size:12px">${esc(t)}</span>`;
  const UNKNOWN = 'Device not recognised: remove it and pair it again closer to the gateway.';

  function rowFound(f, typed){
    if(f.registered){
      const shown = raw(f.name) ? kindName(f) : f.name;
      const cur = typed[f.ieee] !== undefined ? typed[f.ieee] : shown;
      return `<div class="row" style="flex-wrap:wrap;gap:8px">
        <span class="rlabel">${H.icon ? H.icon('check', 14) : ''} ${esc(showName(shown))}
          <span style="color:var(--dim);font-weight:400">\u2192 ${esc(H.tabForCategory(f.category))} ${T('\u00b7 added')}</span>
          ${f.unsupported ? `<br><span style="color:var(--warn,#e0a030);font-weight:400;font-size:12px">${T(UNKNOWN)}</span>` : ''}</span>
        <span style="display:flex;gap:6px">${nameInput(f, cur)}
          <button class="dlg-btn zb-add" data-ieee="${esc(f.ieee)}">${T('Rename')}</button></span></div>`;
    }
    if(f.interview !== 'done'){
      const txt = f.interview === 'failed' ? T('Not recognised: reset the device and pair it again closer to the gateway.') : T('identifying\u2026');
      return `<div class="row"><span class="rlabel">${esc(T('New device'))}${dimLine(txt)}</span></div>`;
    }
    const dflt = typed[f.ieee] !== undefined ? typed[f.ieee] : (f.names || {})[picked[f.ieee]] || kindName(f);
    const rooms = H.rooms ? H.rooms() : [];
    return `<div class="row" style="flex-wrap:wrap;gap:8px">
      <span class="rlabel">${esc(kindName(f))}</span>
      <span style="display:flex;gap:6px">${rooms.length ? `<select class="zb-room" data-ieee="${esc(f.ieee)}" aria-label="${T('Room')}">
        <option value="">${T('No room')}</option>${rooms.map(r => `<option value="${esc(r.id)}"${picked[f.ieee] === r.id ? ' selected' : ''}>${esc(showName(r.name))}</option>`).join('')}</select>` : ''}
        ${nameInput(f, dflt)}
        <button class="dlg-btn primary zb-add" data-ieee="${esc(f.ieee)}">${T('Add')}</button></span></div>`;
  }

  const orphanName = o => raw(o.name) ? T('Unknown device') : showName(o.name);
  function rowOrphan(o){
    return `<div class="row">
      <span class="rlabel">${esc(orphanName(o))}${dimLine(T(UNKNOWN))}</span>
      <button class="dlg-btn zb-del" data-id="${esc(o.id)}" data-name="${esc(orphanName(o))}">${T('Delete')}</button></div>`;
  }

  async function pairPoll(){
    if(H.modalId() !== MODAL) return;
    let s;
    try{ s = await H.api('/api/zigbee/pair/status'); }catch(e){ return; }
    const banner = document.querySelector('#zb-banner');
    if(banner) banner.textContent = s.active
      ? H.i18n('Listening for {0} s more: hold the button on the device until it blinks.', s.remaining)
      : T('The house stopped listening. Close this window and open it again to go on.');
    const list = document.querySelector('#zb-list');
    if(!list) return;
    const orphans = s.orphans || [];
    // redraw only when the data changed, and give focus and caret back: typing a name survives the 2 s poll
    const sig = JSON.stringify([s.found.map(f => [f.ieee, f.interview, f.registered, f.name, f.category, f.unsupported]),
                                orphans.map(o => [o.id, o.ieee])]);
    if(list.dataset.sig === sig) return;
    const ae = document.activeElement;
    const focusIeee = ae && ae.classList && ae.classList.contains('zb-name') ? ae.dataset.ieee : null;
    const sel = focusIeee ? [ae.selectionStart, ae.selectionEnd] : null;
    if(!s.found.length && !orphans.length){
      list.innerHTML = '<div class="bindcaption">' + T('Nothing yet. Waiting for devices\u2026') + '</div>';
      list.dataset.sig = sig;
      return;
    }
    const typed = {};
    list.querySelectorAll('.zb-name').forEach(i => typed[i.dataset.ieee] = i.value);
    list.innerHTML = s.found.map(f => rowFound(f, typed)).join('') + (orphans.length ? `
      <div class="bindcaption" style="margin-top:12px">${T('Not recognised (from earlier attempts)')}</div>
      ${orphans.map(rowOrphan).join('')}` : '');
    list.dataset.sig = sig;
    if(focusIeee){
      const back = list.querySelector(`.zb-name[data-ieee="${CSS.escape(focusIeee)}"]`);
      if(back){ back.focus(); try{ back.setSelectionRange(sel[0], sel[1]); }catch(e){} }
    }
    list.querySelectorAll('.zb-del').forEach(btn => { btn.onclick = () => removeOrphan(btn, list); });
    list.querySelectorAll('.zb-add').forEach(btn => { btn.onclick = () => addFound(btn, list); });
    list.querySelectorAll('.zb-room').forEach(sel => { sel.onchange = () => {      // a name not typed by hand follows the room
      const f = s.found.find(x => x.ieee === sel.dataset.ieee) || {}, inp = list.querySelector(`.zb-name[data-ieee="${CSS.escape(sel.dataset.ieee)}"]`);
      const was = (f.names || {})[picked[f.ieee]] || kindName(f);
      picked[f.ieee] = sel.value;
      if(inp && inp.value === was) inp.value = (f.names || {})[sel.value] || kindName(f);
    }; });
  }

  async function removeOrphan(btn, list){
    const id = btn.dataset.id;
    if(!confirm(H.i18n('Delete "{0}" from the Zigbee network?', btn.dataset.name || id))) return;
    btn.disabled = true; btn.textContent = '\u2026';
    try{
      let r = await post('/api/zigbee/device/remove', {id});
      if(!r.removed) r = await post('/api/zigbee/device/remove', {id, force: true});   // it never answered
      if(!r.removed) throw new Error(T('The gateway did not let it go: try again in a minute.'));
      await H.reloadDevices();
      list.dataset.sig = '';
      pairPoll();
    }catch(e){
      btn.disabled = false; btn.textContent = T('Delete');
      alert(T('Could not delete: ') + (e.message || e));
    }
  }

  async function addFound(btn, list){
    const ieee = btn.dataset.ieee;
    const inp = list.querySelector(`.zb-name[data-ieee="${CSS.escape(ieee)}"]`);
    const orig = btn.textContent;
    btn.disabled = true; btn.textContent = '\u2026';
    try{
      await post('/api/zigbee/pair/add', {ieee, friendly_name: inp ? inp.dataset.fn : '', name: (inp && inp.value || '').trim(), room: picked[ieee] || ''});
      await H.reloadDevices();
      list.dataset.sig = '';
      pairPoll();
    }catch(e){
      btn.disabled = false; btn.textContent = orig;
      alert(T('Failed: ') + (e.message || e));
    }
  }

  // Settings -> Zigbee -> Gateway: the coordinator and its network as they are; the connection and adapter are edited
  // (through the helper, then Apply restarts zigbee2mqtt); channel, PAN and key are the network's own
  const ADAPTERS = ['ember', 'zstack', 'deconz', 'zigate', 'ezsp'];
  // the adapter family from the coordinator zigbee2mqtt reports ("EmberZNet", "zStack3x0", "ConBee2"...), '' when unknown
  const adapterOf = co => (ADAPTERS.find(a => String(co || '').toLowerCase().includes(a))
    || (/conbee|raspbee/i.test(co || '') ? 'deconz' : ''));
  async function gatewayPage(box){
    const E = Home.escapeHtml, hex = n => n == null ? '\u2014' : '0x' + Number(n).toString(16).toUpperCase().padStart(4, '0');
    box.innerHTML = `<div class="bindcaption">${E(i18n('Loading\u2026'))}</div>`;
    let g, keys = {};
    try { g = await Home.api('/api/zigbee/gateway'); } catch(e){ box.innerHTML = `<div class="bindcaption">${E(e.message || String(e))}</div>`; return; }
    try { for(const k of ((await Home.api('/api/helper/state')).keys || {}).zigbee || []) keys[k.key] = k.value || ''; } catch(e){}
    const hm = t => { const d = new Date(t * 1000); return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0'); };
    const status = g.online === true ? `<span style="color:var(--ok)">\u25cf</span> ${E(i18n('online'))}`
      : g.online === false ? `<span style="color:var(--bad)">\u25cf</span> ${E(g.since ? i18n('offline since {0}', hm(g.since)) : i18n('offline'))}`
      : `<span style="color:var(--dim)">\u25cf</span> ${E(i18n('not heard from yet'))}`;
    const hint = g.online === false ? `<div class="bindcaption">${E(i18n('Zigbee devices do not answer now. Check that the gateway has power and network; it comes back by itself.'))}</div>` : '';
    const row = (k, v, extra) => `<div class="row"><span class="rlabel">${E(i18n(k))}</span><span class="rval">${v}</span>${extra || ''}</div>`;
    const serial = keys.Z2M_SERIAL || g.port, adapter = keys.Z2M_ADAPTER || '';
    box.innerHTML = `<section>
      ${row('Gateway', status, ` <button class="dlg-btn" data-zg="z2m" style="padding:2px 10px;font-size:12px">${E(i18n('Open zigbee2mqtt'))}</button>`)}
      ${hint}
    </section>
    <section><details><summary style="cursor:pointer;font-weight:600">${E(i18n('Advanced'))}</summary>
      ${row('Connection', E(g.port || '\u2014'))}
      ${row('Adapter', E(g.adapter || adapterOf(g.coordinator) || '\u2014'))}
      ${row('Coordinator', E([g.coordinator, g.firmware].filter(Boolean).join(' ') || '\u2014'))}
      ${row('Channel', E(g.channel == null ? '\u2014' : String(g.channel)))}
      ${row('PAN ID', E(hex(g.pan_id)))}
      ${row('Extended PAN ID', E(g.ext_pan_id || '\u2014'))}
      ${row('Network key', `<span data-zg="key">${E(g.key_set ? '\u2022\u2022\u2022\u2022\u2022\u2022\u2022\u2022' : '\u2014')}</span>`,
        g.key_set ? ` <button class="dlg-btn" data-zg="show" style="padding:2px 10px;font-size:12px">${E(i18n('Show'))}</button>` : '')}
      ${row('zigbee2mqtt', E(g.version || '\u2014'))}
      <div class="bindcaption">${E(i18n('Channel, PAN ID and the network key belong to the Zigbee network itself: changing them means pairing every device again, so they are only shown here.'))}</div>
      <h3>${E(i18n('Change the connection'))}</h3>
      <div class="row" style="flex-wrap:wrap;gap:8px"><span class="rlabel">${E(i18n('Connection'))}<br><span class="bindcaption">${E(i18n('A network coordinator as tcp://address:port (SLZB, ZigStar); a USB stick is set on the computer itself.'))}</span></span>
        <input class="askin" data-zg="port" data-autosave value="${E(serial)}" placeholder="tcp://slzb-06.local:6638" style="flex:1;min-width:220px"></div>
      <div class="row"><span class="rlabel">${E(i18n('Adapter'))}<br><span class="bindcaption">${E(i18n('ember: Silicon Labs (SLZB-06M, SkyConnect); zstack: TI CC2652. Empty keeps the one it runs on.'))}</span></span>
        <select data-zg="adapter" data-autosave>${['', ...ADAPTERS].map(a => `<option value="${a}"${a === adapter ? ' selected' : ''}>${E(a || i18n('as it is'))}</option>`).join('')}</select></div>
      <div class="stx-actions"><button class="dlg-btn" data-zg="check">${E(i18n('Check the connection'))}</button>
        <button class="dlg-btn primary" data-zg="save">${E(i18n('Save and restart Zigbee'))}</button></div>
      <div class="bindcaption" data-zg="out"></div>
    </details></section>`;
    const q = k => box.querySelector(`[data-zg="${k}"]`), out = q('out');
    if(q('show')) q('show').onclick = async () => {
      try { q('key').textContent = (await Home.api('/api/zigbee/gateway/key')).key; q('show').remove(); } catch(e){ out.textContent = e.message || String(e); }
    };
    q('z2m').onclick = async () => {              // the window first (a click opens it), then the pass and its address
      const w = window.open('', '_blank');
      try { const r = await Home.api('/api/zigbee/ui', {method: 'POST'}); if(w) w.location = r.url; else location.assign(r.url); }
      catch(e){ if(w) w.close(); alert(i18n('Could not open zigbee2mqtt: {0}', e.message || String(e))); }
    };
    q('check').onclick = async () => {
      const port = q('port').value.trim();
      out.textContent = i18n('Checking\u2026');
      try {
        const r = await Home.api('/api/zigbee/gateway/check', {method: 'POST', body: JSON.stringify({port: port === g.port ? '' : port})});
        out.innerHTML = `<span style="color:${r.ok === true ? 'var(--ok)' : r.ok === false ? 'var(--bad)' : 'var(--dim)'}">${E(i18n(r.how, ...(r.args || [])))}</span>`;
      } catch(e){ out.textContent = e.message || String(e); }
    };
    q('save').onclick = async () => {
      const port = q('port').value.trim(), ad = q('adapter').value;
      if(port === serial && ad === adapter){ out.textContent = i18n('Nothing changed.'); return; }
      if(!/^tcp:\/\/[A-Za-z0-9.\-]+:\d{1,5}$/.test(port) && port !== 'none'){ out.textContent = i18n('Write it as tcp://address:port.'); return; }
      if(!confirm(i18n('Zigbee restarts with the new connection; the house applies it for about a minute. Go on?'))) return;
      try {
        if(port !== serial) await Home.api('/api/helper/env', {method: 'POST', body: JSON.stringify({key: 'Z2M_SERIAL', value: port})});
        if(ad !== adapter) await Home.api('/api/helper/env', {method: 'POST', body: JSON.stringify({key: 'Z2M_ADAPTER', value: ad})});
        await Home.api('/api/helper/jobs', {method: 'POST', body: JSON.stringify({kind: 'apply'})});
        out.textContent = i18n('Saved; the house is applying it (about a minute).');
      } catch(e){ out.textContent = e.message || String(e); }
    };
  }

  // A device that does not answer: Open for pairing in its window and on Settings -> Zigbee -> Not answering. One
  // countdown per box; the buttons are off while joining is open, back on when it closed.
  const STEPS_ROUTER = 'Hold the plug\'s button about 5 s until it blinks fast, then press Open for pairing.';
  const STEPS_END = 'Press its button (or replace the battery) until it blinks fast, then press Open for pairing.';
  const mss = s => { s = Math.max(0, Math.round(s)); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); };
  const hmOf = t => { const d = new Date(t * 1000); return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0'); };
  function countdown(box, secs, done){
    clearInterval(box._zrTimer);
    let left = Math.max(0, Math.round(secs));
    const out = () => box.querySelector('.zr-left'), btns = () => box.querySelectorAll('.zr-pair');
    const draw = () => {
      if(out()) out().textContent = H.i18n('Joining open: {0}', mss(left));
      btns().forEach(b => { b.disabled = true; b.textContent = T('Joining is open'); });
    };
    const end = () => {
      clearInterval(box._zrTimer); box._zrTimer = null;
      if(out()) out().textContent = T('Joining closed');
      btns().forEach(b => { b.disabled = false; b.textContent = T('Open for pairing'); });
      if(done) done();
    };
    if(left <= 0){ end(); return; }
    draw();
    box._zrTimer = setInterval(() => {
      if(!document.body.contains(box)){ clearInterval(box._zrTimer); box._zrTimer = null; return; }
      left -= 1;
      if(left > 0) draw(); else end();
    }, 1000);
  }
  async function pairNow(id, box, done){
    try{ const r = await post('/api/zigbee/reach/pair', {id}); countdown(box, r.remaining || 0, done); }
    catch(e){ H.toast(String(e.message || e)); }
  }
  // the device window: shown only for a z2m device the house marked as not answering
  async function reachFill(box, d){
    let v;
    try{ v = await H.api('/api/zigbee/reach'); }catch(e){ box.hidden = true; return; }       // a guest: nothing here
    const row = (v.down || []).find(x => x.id === d.id);
    box.hidden = !row;
    if(!row){ clearInterval(box._zrTimer); box._zrTimer = null; return; }
    const st = box.querySelector('.zr-steps');
    if(st) st.textContent = T(row.router ? STEPS_ROUTER : STEPS_END);
    if(v.heal && v.heal.open && v.heal.remaining > 0 && !box._zrTimer) countdown(box, v.heal.remaining, () => reachFill(box, d));
  }
  const reachSect = {
    match: d => d.transport === 'z2m',
    html: () => `<div class="zr-reach"><div class="bindcaption zr-steps"></div>
      <button class="dlg-btn primary zr-pair" type="button">${esc(T('Open for pairing'))}</button> <span class="bindcaption zr-left"></span></div>`,
    wire(box, d){
      box.hidden = true;
      const b = box.querySelector('.zr-pair');
      if(b) b.onclick = ev => { ev.stopPropagation(); pairNow(d.id, box, () => reachFill(box, d)); };
    },
    // a fetch only when its online word changes, not per state frame
    update(box, d, st){
      const off = String(!!(st && st.online === false));
      if(box.dataset.off === off) return;
      box.dataset.off = off;
      reachFill(box, d);
    },
  };

  // Settings -> Zigbee -> Not answering: the thresholds, the devices not answering now, the join windows
  async function reachPage(box){
    const E = esc;
    box.innerHTML = `<div class="bindcaption">${E(T('Loading\u2026'))}</div>`;
    let v;
    try{ v = await H.api('/api/zigbee/reach'); }catch(e){ box.innerHTML = `<div class="bindcaption">${E(e.message || String(e))}</div>`; return; }
    const s = v.settings || {}, bd = v.bounds || {}, h = v.heal || {};
    const label = (k, t) => `<span class="rlabel">${E(T(t))}</span>`;
    const num = (k, t) => `<div class="row">${label(k, t)}<input class="askin" type="number" data-zr="${k}" min="${(bd[k] || [])[0]}" max="${(bd[k] || [])[1]}" value="${E(String(s[k]))}" style="width:90px"></div>`;
    const chk = (k, t) => `<div class="row">${label(k, t)}<input type="checkbox" data-zr="${k}"${s[k] ? ' checked' : ''}></div>`;
    const why = w => T(w === 'card' ? 'Open for pairing' : w === 'heal' ? 'self-heal' : 'by hand');
    const names = ids => (ids || []).map(id => showName((H.devices().find(d => d.id === id) || {}).name || id)).join(', ');
    const down = (v.down || []).map(x => `<div class="row" style="flex-wrap:wrap;gap:8px"><span class="rlabel">${E(showName(x.name))}
        <br><span class="bindcaption">${E(x.room === '-' ? T('No room') : showName(x.room))} \u00b7 ${E(T(x.router ? 'mains' : 'battery'))} \u00b7 ${E(H.i18n('since {0}', hmOf(x.since)))}${x.told ? ' \u00b7 ' + E(T('reported')) : ''}</span></span>
        <button class="dlg-btn primary zr-pair" type="button" data-zr="pair" data-id="${E(x.id)}">${E(T('Open for pairing'))}</button></div>`).join('')
      || `<div class="bindcaption">${E(T('Every Zigbee device answers.'))}</div>`;
    const past = (v.heals || []).map(x => `<div class="row"><span class="rlabel">${E(hmOf(x.ts))} \u00b7 ${E(why(x.why))} \u00b7 ${E(names(x.for))}</span>
        <span class="rval bindcaption">${E([x.closed ? '' : T('open'), (x.back || []).length ? H.i18n('back: {0}', names(x.back)) : '',
          (x.missing || []).length ? H.i18n('missing: {0}', names(x.missing)) : '', (x.joined || []).length ? H.i18n('new: {0}', x.joined.join(', ')) : '']
          .filter(Boolean).join(' \u00b7 '))}</span></div>`).join('') || `<div class="bindcaption">${E(T('No join window yet.'))}</div>`;
    box.innerHTML = `<section>
      <div class="bindcaption">${E(T('A Zigbee device that keeps failing to answer is shown as not answering; the house tells you once and lets it join again.'))}</div>
      ${num('fails', 'Failed tries in a row')}${chk('notify', 'Tell me')}${num('notify_min', 'Tell me after, min')}
      ${chk('heal', 'Self-heal')}${num('heal_min', 'Self-heal after, min')}${num('window_s', 'Join window, s')}${num('every_min', 'Self-heal at most every, min')}
      <div class="stx-actions"><button class="dlg-btn primary" type="button" data-zr="save">${E(T('Save'))}</button></div>
      <div class="bindcaption" data-zr="out"></div></section>
      <section><h3>${E(T('Not answering now'))}</h3>${down}
      <div class="bindcaption" id="zr-left">${h.open ? E(H.i18n('Joining open: {0}', mss(h.remaining))) + ' \u00b7 ' + E(why(h.why)) : ''}</div></section>
      <section><h3>${E(T('Join windows'))}</h3>${past}</section>`;
    const out = box.querySelector('[data-zr="out"]');
    box.querySelector('[data-zr="save"]').onclick = async () => {
      const body = {};
      box.querySelectorAll('input[data-zr]').forEach(el => { body[el.dataset.zr] = el.type === 'checkbox' ? el.checked : Number(el.value); });
      try{ await H.api('/api/zigbee/reach', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)}); out.textContent = T('Saved.'); }
      catch(e){ out.textContent = e.message || String(e); }
    };
    const left = box.querySelector('#zr-left');
    left.classList.add('zr-left');
    const again = () => reachPage(box);
    box.querySelectorAll('[data-zr="pair"]').forEach(b => { b.onclick = ev => { ev.stopPropagation(); pairNow(b.dataset.id, box, again); }; });
    if(h.open && h.remaining > 0) countdown(box, h.remaining, again);
  }

  HomePlugins.register({
    modalSections: [reachSect],
    foldSettings: [d => d.transport === 'z2m'],      // a Zigbee device's own settings (power-on state, switch type...): technical
    help: [
      {id: 'zigbee.name', screen: 'zigbee', screenName: 'Add Zigbee', sel: '.zb-name', title: 'Device name', text: 'The name the device gets; what it is (a button, a light) is the default.'},
      {id: 'zigbee.room', screen: 'zigbee', screenName: 'Add Zigbee', sel: '.zb-room', title: 'Room', text: 'The room the device goes to; with no name typed it is called after the room and what it is ("Hallway motion sensor").'},
      {id: 'zigbee.add', screen: 'zigbee', screenName: 'Add Zigbee', sel: '.zb-add', title: 'Add', text: 'Adds a found device under that name, its card in its tab; for one added already it renames it.'},
      {id: 'zigbee.del', screen: 'zigbee', screenName: 'Add Zigbee', sel: '.zb-del', title: 'Delete', text: 'After a question takes a device that was not recognised off the Zigbee network; pair it again closer to the gateway.'},
      {id: 'zigbee.gwport', screen: 'settings:zigbee/gateway', sel: '[data-zg="port"]', title: 'Connection', text: 'Where the coordinator is: tcp://address:port for a network one. Save restarts Zigbee with it.'},
      {id: 'zigbee.gwadapter', screen: 'settings:zigbee/gateway', sel: '[data-zg="adapter"]', title: 'Adapter', text: 'The coordinator\'s chip family; empty keeps the one it runs on.'},
      {id: 'zigbee.gwcheck', screen: 'settings:zigbee/gateway', sel: '[data-zg="check"]', title: 'Check the connection', text: 'Tries the address written above (3 s); the one in use is fine while Zigbee is in the network.'},
      {id: 'zigbee.gwsave', screen: 'settings:zigbee/gateway', sel: '[data-zg="save"]', title: 'Save and restart Zigbee', text: 'Writes the connection and adapter and applies them: Zigbee restarts, the devices come back by themselves.'},
      {id: 'zigbee.gwopen', screen: 'settings:zigbee/gateway', sel: '[data-zg="z2m"]', title: 'Open zigbee2mqtt', text: 'zigbee2mqtt\'s own page in a new tab, through the dashboard: no address and no login to remember.'},
      {id: 'zigbee.gwshow', screen: 'settings:zigbee/gateway', sel: '[data-zg="show"]', title: 'Show', text: 'Shows the network key, kept in zigbee2mqtt\'s coordinator backup.'},
      {id: 'zigbee.rfails', screen: 'settings:zigbee/reach', sel: '[data-zr="fails"]', title: 'Failed tries in a row', text: 'How many asks or commands in a row may go unanswered before a device is shown as not answering.'},
      {id: 'zigbee.rnotify', screen: 'settings:zigbee/reach', sel: '[data-zr="notify"]', title: 'Tell me', text: 'One notice to the owners when a device does not answer, with what to do, and one when it is back.'},
      {id: 'zigbee.rnotifymin', screen: 'settings:zigbee/reach', sel: '[data-zr="notify_min"]', title: 'Tell me after, min', text: 'How long a device stays not answering before the notice goes out; a short drop says nothing.'},
      {id: 'zigbee.rheal', screen: 'settings:zigbee/reach', sel: '[data-zr="heal"]', title: 'Self-heal', text: 'For a mains device (a plug, a relay) that does not answer the house opens joining for a short while by itself. Not sure to help: the notice says what to do.'},
      {id: 'zigbee.rhealmin', screen: 'settings:zigbee/reach', sel: '[data-zr="heal_min"]', title: 'Self-heal after, min', text: 'How long a mains device stays not answering before the house opens joining by itself.'},
      {id: 'zigbee.rwindow', screen: 'settings:zigbee/reach', sel: '[data-zr="window_s"]', title: 'Join window, s', text: 'How long joining stays open, for Open for pairing and for self-heal; then it closes by itself.'},
      {id: 'zigbee.revery', screen: 'settings:zigbee/reach', sel: '[data-zr="every_min"]', title: 'Self-heal at most every, min', text: 'Self-heal opens joining no more often than this; Open for pairing is not limited.'},
      {id: 'zigbee.rsave', screen: 'settings:zigbee/reach', sel: '[data-zr="save"]', title: 'Save', text: 'Keeps these settings; they apply at once.'},
      {id: 'zigbee.rpairpage', screen: 'settings:zigbee/reach', sel: '[data-zr="pair"]', title: 'Open for pairing', text: 'Opens the Zigbee network for 3 minutes so a device that dropped out can join again under the same name; hold its button about 5 s until it blinks fast first. It closes by itself.'},
      {id: 'zigbee.rpair', screen: 'device', sel: '.zr-pair', title: 'Open for pairing', text: 'Opens the Zigbee network for 3 minutes so a device that dropped out can join again under the same name; hold its button about 5 s until it blinks fast first. It closes by itself.'},
    ],
    settings: [{subject: 'zigbee', title: 'Zigbee', tabs: [                 // Settings -> Zigbee: its devices, pairing, the gateway
      {id: 'devices', title: 'Devices', render: box => {
        const list = Home.devices().filter(d => d.transport === 'z2m').sort((a, b) => String(showName(a.name)).localeCompare(String(showName(b.name))));
        box.innerHTML = list.map(d => `<div class="row" data-z="${Home.escapeHtml(d.id)}" style="cursor:pointer"><span class="rlabel">${Home.escapeHtml(showName(d.name))}</span><span class="rval">${Home.escapeHtml(showName(Home.roomOf(d.id)) || '')}</span></div>`).join('') || `<div class="bindcaption">${Home.escapeHtml(i18n('No Zigbee device yet'))}</div>`;
        box.querySelectorAll('[data-z]').forEach(r => r.onclick = () => Home.openDevice(r.dataset.z)); }},
      {id: 'pair', title: 'Pairing', render: box => {
        box.innerHTML = `<div class="bindcaption">${Home.escapeHtml(i18n('Lets new Zigbee devices join for about 4 minutes: each one that joins is listed and gets a name.'))}</div>`;
        const b = Home.el('button', 'dlg-btn primary', Home.escapeHtml(i18n('Pairing'))); b.onclick = openPair; box.append(b); }},
      {id: 'gateway', title: 'Gateway', needs: ['GET /api/zigbee/gateway'], render: gatewayPage},
      {id: 'reach', title: 'Not answering', needs: ['GET /api/zigbee/reach'], render: reachPage},
    ]}],
    addMenu: [{label: 'Zigbee', hint: 'Lets a new Zigbee device join', button: 'Pairing', onClick: openPair, scan: true}],
  });
})();
