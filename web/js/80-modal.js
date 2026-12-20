// ---------- Modal ----------
function openModal(id){
  if(!BY_ID[id]) return;   // a device that is gone (a stale favourite): no modal state without a modal
  flushKeySteps(id);
  releaseModal();
  openModalId = id;
  _modalLastEventTs = 0;
  buildModal();
  document.getElementById('bd').classList.add('show');
  document.body.style.overflow = 'hidden';
}
// rare sections (the press log, the automations a device is in) start folded unless this screen switched it off in
// Settings -> This screen
const modalFoldOn = () => localStorage.getItem('modal.fold') !== '0';
const stateMarksOn = () => localStorage.getItem('screen.marks') !== '0';
let _modalOnClose = null;
// the open modal is done: its onClose runs whether it is closed or replaced by another one; its edits not saved are dropped
function releaseModal(){
  _mForm = null; _mAsk = null;
  document.querySelectorAll('.askbd.mask').forEach(x => x.remove());
  const oc = _modalOnClose; _modalOnClose = null;
  if(oc) HomePlugins.safe(oc);
}
// Every window has Exit at its top, and Apply beside it when it edits something a button saves. Such a window says so
// once it is drawn: modalForm({read, save, ready, fresh}). read() is its edits as plain data (default: the body's fields),
// save() writes them as its own Save did (throws the reason when refused, {say} for its own words, false when it showed the reason itself), ready()
// says a new item is complete, fresh: a new item, unsaved until its first save. Apply is on while the edits differ from
// the saved ones and the window stays open; Exit, Esc, the backdrop and a close button ask Save / Don't save / Cancel first.
let _mForm = null, _mAsk = null;
function modalFields(root){
  const q = [...(root || document.getElementById('md')).querySelectorAll('.body input, .body select, .body textarea, [data-later]')]
    .filter(e => e.type !== 'search' && !e.classList.contains('rb-find') && e.type !== 'button');
  return q.map(e => e.type === 'checkbox' || e.type === 'radio' ? e.checked : e.value);
}
function modalForm(f){
  const read = () => JSON.stringify(f.read ? f.read() : modalFields());
  _mForm = {id: openModalId, read, save: f.save, ready: f.ready || null, fresh: !!f.fresh, busy: false, seq: 0};
  _mForm.base = read();
  frameDialog(); modalSync();
  return _mForm;
}
const modalFormOf = () => _mForm && _mForm.id === openModalId ? _mForm : null;
function modalDirty(){ const f = modalFormOf(); return !!f && f.read() !== f.base; }
function modalSync(){
  const f = modalFormOf(), b = document.querySelector('#md .applybtn');
  if(!f || !b) return;
  if(f.busy){ b.disabled = true; return; }
  const want = f.fresh || f.read() !== f.base;
  if(!want || !f.ready){ b.disabled = !want; return; }
  const n = ++f.seq;
  Promise.resolve().then(f.ready).catch(() => false).then(ok => { if(n === f.seq && modalFormOf() === f && !f.busy) b.disabled = !ok; });
}
function modalSay(text){
  const m = document.querySelector('#md .mfmsg');
  if(m){ m.textContent = text; m.hidden = !text; }
}
// Apply: true once saved (the window stays), false when refused (the reason shows in the window)
async function modalApply(){
  const f = modalFormOf();
  if(!f || f.busy) return false;
  f.busy = true; modalSync(); modalSay('');
  try{
    if(await f.save() === false) return false;
    f.base = f.read(); f.fresh = false;
    return true;
  }catch(e){ modalSay(e && e.say ? e.say : i18n('Not saved: ') + ((e && e.message) || e)); return false; }
  finally{ f.busy = false; modalSync(); }
}
// the one way a person leaves a window: nothing unsaved closes it, else the question decides
async function modalExit(){
  if(!openModalId || _mAsk) return;
  if(!modalDirty()){ closeModal(); return; }
  const f = modalFormOf(), a = await (_mAsk = askUnsaved());
  _mAsk = null;
  if(modalFormOf() !== f) return;                              // the window went meanwhile
  if(a === 'save'){ if(await modalApply()) closeModal(); }
  else if(a === 'drop') closeModal();
}
function askUnsaved(){
  return new Promise(resolve => {
    const ov = document.createElement('div'); ov.className = 'askbd mask';
    ov.style.background = 'rgba(8,10,14,.85)';
    ov.innerHTML = `<div class="askcard" role="alertdialog" aria-modal="true"><div class="asklbl">${escapeHtml(i18n('Unsaved changes'))}</div>
        <div class="askbtns"><button class="dlg-btn" data-ask="cancel">${escapeHtml(i18n('Cancel'))}</button>
          <button class="dlg-btn" data-ask="drop">${escapeHtml(i18n('Don\'t save'))}</button>
          <button class="dlg-btn primary" data-ask="save">${escapeHtml(i18n('Save'))}</button></div></div>`;
    const done = v => { ov.remove(); resolve(v); };
    ov.querySelectorAll('[data-ask]').forEach(b => { b.onclick = () => done(b.dataset.ask); });
    ov.onclick = e => { if(e.target === ov) done('cancel'); };
    ov.onkeydown = e => { if(e.key === 'Escape'){ e.preventDefault(); e.stopPropagation(); done('cancel'); } };
    document.body.appendChild(ov);
    ov.querySelector('[data-ask="save"]').focus();
  });
}
addEventListener('beforeunload', e => { if(modalDirty()){ e.preventDefault(); e.returnValue = ''; } });
// the top of every window: Apply (when it has a form) and Exit; an own footer keeps only its step buttons (its Close /
// Cancel is Exit). Checked again as the window fills in (once a frame).
function frameDialog(){
  const md = document.getElementById('md');
  if(!md || !md.firstElementChild) return;
  let bar = md.querySelector('.mbtns');
  if(!bar){
    bar = document.createElement('div'); bar.className = 'mbtns';
    const hd = md.querySelector(':scope > .head');
    if(hd){ hd.classList.add('framed'); hd.prepend(bar); }
    else { const top = document.createElement('div'); top.className = 'mtop'; top.append(bar); md.prepend(top); }
  }
  let xb = bar.querySelector('.closebtn');
  md.querySelectorAll('.closebtn').forEach(x => { if(x !== xb) x.remove(); });   // a window's own corner x: Exit is the one
  if(!xb){ xb = document.createElement('button'); xb.type = 'button'; xb.className = 'closebtn'; bar.append(xb); }
  xb.onclick = () => modalExit();
  if(xb.textContent !== i18n('Exit')) xb.textContent = i18n('Exit');
  const f = modalFormOf();
  let ab = bar.querySelector('.applybtn');
  if(f && !ab){
    ab = document.createElement('button'); ab.type = 'button'; ab.className = 'dlg-btn primary applybtn'; ab.disabled = true;
    ab.textContent = i18n('Apply'); ab.onclick = () => modalApply();
    bar.prepend(ab);
    const msg = document.createElement('div'); msg.className = 'mfmsg'; msg.hidden = true; msg.setAttribute('role', 'alert');
    bar.after(msg);
  }
  else if(!f && ab){ ab.remove(); const m = md.querySelector('.mfmsg'); if(m) m.remove(); }
  md.dataset.wclass = f ? 'a' : md.querySelector('.mfoot') ? 'c' : 'b';
  const ft = md.querySelector('.mfoot');
  if(ft){
    const dup = [i18n('Close'), i18n('Cancel'), i18n('Exit')];
    ft.querySelectorAll('button').forEach(x => x.classList.toggle('mfdup', dup.includes(x.textContent.trim())));
    ft.classList.toggle('mfempty', !ft.querySelector('button:not(.mfdup)'));
  }
}
let _frameAsk = 0;
new MutationObserver(() => { if(!_frameAsk) _frameAsk = requestAnimationFrame(() => { _frameAsk = 0; frameDialog(); }); })
  .observe(document.getElementById('md'), {childList: true, subtree: true, attributes: true, attributeFilter: ['hidden']});
// any edit in the open window: Apply follows it
['input', 'change', 'click'].forEach(t => document.getElementById('md').addEventListener(t, () => setTimeout(modalSync, 0)));
function closeModal(){
  releaseModal();
  openModalId = null;
  document.getElementById('md').classList.remove('devoff');
  const back = _focusBeforeModal && (document.body.contains(_focusBeforeModal) ? _focusBeforeModal
    : _focusBeforeModal.id && document.getElementById(_focusBeforeModal.id));   // redrawn meanwhile
  if(back) back.focus();
  _focusBeforeModal = null;
  document.getElementById('bd').classList.remove('show');
  document.body.style.overflow = '';
}


/* Build modal HTML ONCE on open. updateModal() only patches values
   so that <details> stays expanded and scroll position stays put. */
function buildModal(){
  const id = openModalId; const d = BY_ID[id];
  _modalPending = [];   // deferred edits of plug-in sections: run by Apply, dropped by closing
  const C  = controlsOf(d);
  const md = document.getElementById('md');

  // Per-channel groups: pair every switch with the brightness on its own gang so
  // name, toggle, slider and threshold window live together. Brights that can't
  // be paired (rare) trail as slider-only groups; pure switches stay toggle-only.
  const chanPairs = C.switches.map(s => ({s, b: brightForCode(d, s.code)}));
  const pairedBr = new Set(chanPairs.filter(p=>p.b).map(p=>p.b.code));
  const loneBrights = C.brights.filter(b => !pairedBr.has(b.code));
  // a light zone's colour sits in its zone's group (color_<zone> with state_<zone>); one no switch takes has a group of its own
  const pairedCol = new Set(chanPairs.map(p => colorForCode(d, p.s.code)).filter(Boolean).map(c => c.code));
  const loneColors = C.colors.filter(c => !pairedCol.has(c.code));
  const colourRow = c => c ? `
        <div class="row">
          <span class="rlabel" style="opacity:.7">${escapeHtml(i18n('Colour'))}</span>
          <input type="color" id="m_col_${escapeHtml(c.code)}" data-code="${escapeHtml(c.code)}" data-act="color"
                 value="${escapeHtml(((STATE[d.id] || {}).values || {})[c.code] || c.default || '#00b0ff')}" style="width:56px;height:30px;padding:0;border:0;background:none;cursor:pointer">
        </div>` : '';
  const rename = s => C.switches.length>1
    ? ' ' + iconBtn('pen', i18n('Rename channel'), {'data-ren-chan': s.code}) : '';
  // a service switch (engineering mode, Bluetooth): the plain toggle with its label, no power sign
  const chanGroup = (s, b, i) => {
    const name = (s && chanLabel(s, i, chanPairs.length) && (i18n('Channel') + ' ' + chanLabel(s, i, chanPairs.length) === s.label ? s.label : chanLabel(s, i, chanPairs.length))) || (b && b.label) || i18n(chanPairs.length > 1 ? 'Channel' : 'Power');
    const head = s ? `
        <div class="row">
          <span class="rlabel">${escapeHtml(techEntity(s) ? (s.label_real || s.label || s.code) : name)}${rename(s)}</span>
          <span class="tgstate" id="m_st_${escapeHtml(s.code)}"></span>
          <div class="toggle${techEntity(s) ? ' setting' : toggleGlyph(s.code)}" id="m_sw_${escapeHtml(s.code)}" data-code="${escapeHtml(s.code)}" data-act="toggle"></div>
        </div>` : `
        <div class="row"><span class="rlabel">${escapeHtml(name)}</span></div>`;
    const isLight = !['tv', 'media', 'climate'].includes(d.category || '') && !/volume/i.test(b ? b.code : '');
    const bright = b ? `
        <div class="row">
          <span class="rlabel" style="opacity:.7">${escapeHtml(b.label && b.label !== name ? b.label : (isLight ? i18n('Brightness') : i18n(/volume/i.test(b.code) ? 'Volume' : 'Level')))}</span>
          <span class="rval"><b id="m_pct_${escapeHtml(b.code)}">0</b>%</span>
        </div>
        <input type="range" id="m_br_${escapeHtml(b.code)}" min="0" max="100" value="0"
               data-code="${escapeHtml(b.code)}" data-min="${escapeHtml(String(b.min))}" data-max="${escapeHtml(String(b.max))}" data-act="bright">
        ${isLight ? advancedHTML(`<div class="dimwin">
          <span>${i18n('Limits: min')}</span>
          <input type="number" min="0" max="100" id="m_dmin_${escapeHtml(b.code)}" data-code="${escapeHtml(b.code)}" data-act="dimwin" value="${dimFloor(b)}">
          <span>${i18n('max')}</span>
          <input type="number" min="0" max="100" id="m_dmax_${escapeHtml(b.code)}" data-code="${escapeHtml(b.code)}" data-act="dimwin" value="${dimCeil(b)}">
          <span style="opacity:.6">${i18n('% (0/100 = no limits)')}</span>
        </div>`) : ''}` : '';
    const auto = s ? `
        <div class="row">
          <span class="rlabel" style="opacity:.7">${i18n('Auto-off after')}</span>
          <div class="num">
            <input type="number" min="0" max="604800" step="1" id="m_ao_${escapeHtml(s.code)}" data-code="${escapeHtml(s.code)}" data-act="autooff" placeholder="0">
            <span class="unit">${i18n('sec')} - ${i18n('0 = never')}</span>
          </div>
        </div>` : '';
    return `<div class="chgroup">${head}${auto}${bright}${colourRow(s ? colorForCode(d, s.code) : null)}</div>`;
  };
  const sectSwitches = (chanPairs.length || loneBrights.length || loneColors.length) ? `
    <section><h3>${i18n('Controls')}</h3>${
      chanPairs.map((p, i) => chanGroup(p.s, p.b, i)).join('') +
      loneBrights.map(b => chanGroup(null, b)).join('') +
      loneColors.map(c => `<div class="chgroup"><div class="row"><span class="rlabel">${escapeHtml(c.label || i18n('Colour'))}</span></div>${colourRow(c)}</div>`).join('')
    }</section>` : '';
  const sectBright = '';   // brightness now lives inside each channel group above

  const psects = HomePlugins.sectionsFor(d);
  const hideOf = s => typeof s.hideCodes === 'function' ? HomePlugins.safe(s.hideCodes, d) : s.hideCodes;     // a list, or one per device
  const hidden = new Set(psects.flatMap(s => { const h = hideOf(s); return Array.isArray(h) ? h : []; }));
  const sectPlugins = psects.map((s, i) => {
    const h = HomePlugins.safe(s.html, d);
    return typeof h === 'string' && h ? `<section data-psect="${i}">${h}</section>` : '';
  }).join('');
  const allSens = [...C.sensors, ...C.sens_txt].filter(s => !hidden.has(s.code));
  const sensList = allSens.filter(s => !isDiag(d, s) && !techEntity(s));
  const diagList = allSens.filter(s => isDiag(d, s) || techEntity(s));   // triggers (action) live in bindings + the press log, not here
  const sectSensors = sensList.length ? `
    <section><h3 data-h="readings">${i18n('Readings')}</h3>${
      sensList.map(s=>`
        <div class="row${s.advanced?' adv':''}">
          <span class="rlabel">${escapeHtml(s.label||s.code)}</span>
          <span class="rval"><b id="m_sn_${escapeHtml(s.code)}">\u2014</b> ${escapeHtml(unitOf(s))}</span>
        </div>`).join('')
    }</section>` : '';

  const settings = [...C.set_bool, ...C.set_enum, ...C.set_int, ...C.set_text, ...C.presses].filter(s => !hidden.has(s.code));
  // settings marked advanced, and those a plug-in calls technical (a Zigbee device's power-on state...): folded
  const rare = s => !!s.advanced || HomePlugins.folded(d, s);
  const setMain = settings.filter(s => !rare(s) && !techEntity(s)), setRare = settings.filter(s => rare(s) && !techEntity(s));
  const setTech = settings.filter(s => techEntity(s));                  // engineering mode, Bluetooth, gates, response time: in "Advanced" below
  const sectSet = setMain.length || setRare.length ? `<section><h3 data-h="settings">${i18n('Settings')}</h3>${settings_html(d, setMain)}${advancedHTML(settings_html(d, setRare))}</section>` : '';

  // Schedule/inching and binding editors moved out of the modal -- all rule
  // creation/editing now lives in the unified "Automations" tab (the modal
  // shows participation read-only below). Kept the editors out to avoid a second
  // path that could clobber rules.
  // Events log (for any device with trigger_text or for debugging)
  const sectEvents = C.trig_txt.length ? `
    <section${d.virtual === 'person' || d.virtual === 'presence' ? ' hidden' : ''}>
      <details class="rare"${modalFoldOn() ? '' : ' open'}><summary data-h="presslog">${i18n(d.virtual === 'tag' ? 'Tap log' : 'Press log')}</summary>
      <div class="evlog" id="m_evlog">${i18n('\u2014 no events \u2014')}</div></details>
    </section>` : '';

  const model = [d.vendor, d.model].filter(Boolean).join(' ');
  md.innerHTML = `
    <div class="head">
      <h2 id="m_name"><span id="m_name_txt">${escapeHtml(showName(d.name))}</span> ${iconBtn('pen', i18n('Rename'), {id: 'm_ren_dev'})}</h2>
      <div class="sub"><span id="m_kind_via">${d.virtual ? '' : escapeHtml([deviceKind(d), deviceVia(d)].filter(Boolean).join(' ' + String.fromCharCode(183) + ' '))}</span><span id="m_online"></span></div>
      ${d.virtual ? '' : `<details class="adv" id="m_ids"><summary>${escapeHtml(i18n('Technical details'))}</summary><div class="advbody bindcaption">${escapeHtml([d.id, d.transport].filter(Boolean).join(' \u00b7 '))}</div></details>`}
      ${whatIsHTML(d)}
    </div>
    <div class="body">
      <section${d.virtual ? ' hidden' : ''}>
        <div class="row"><span class="rlabel">${i18n('Room')}</span>
          <span class="rval" id="m_room_box"><select id="m_room" ${ROOM_LOCKED.includes(d.id) ? `disabled title="${i18n('The map sets the room')}"` : ''}><option value="">${i18n('No room')}</option>${ROOMS.map(r =>
            `<option value="${escapeHtml(r.id)}"${(r.devices||[]).includes(d.id) ? ' selected' : ''}>${escapeHtml(showName(r.name))}</option>`).join('')}</select>
          ${ROOM_LOCKED.includes(d.id) ? `<button class="dlg-btn" id="m_room_map">${i18n('Show on the map')}</button>` : ''}</span></div>
        <div class="row"><span class="rlabel">${i18n('Serves')}<br><span class="bindcaption">${i18n('The room its voice commands, room tab and family rights go by')}</span></span>
          <span class="rval"><select id="m_serves"><option value="">${i18n('Same as where it stands')}</option>${ROOMS.map(r =>
            `<option value="${escapeHtml(r.id)}"${d.serves === r.id ? ' selected' : ''}>${escapeHtml(showName(r.name))}</option>`).join('')}</select></span></div>
        <div class="row"><span class="rlabel">${i18n('Kind')}</span>
          <span class="rval"><select id="m_kind"><option value="">${i18n('Worked out from its channels')}</option>${KIND_CHOICES.map(k =>
            `<option value="${escapeHtml(k)}"${d.kind === k ? ' selected' : ''}>${escapeHtml(i18n(k))}</option>`).join('')}</select></span></div>
        <div class="row"><span class="rlabel">${i18n('Favourite')}</span><button class="dlg-btn" id="m_fav"></button></div>
      </section>
      ${sectSwitches}${sectBright}${sectPlugins}${sectSensors}${sectSet}${sectEvents}
      <section><details class="rare"${modalFoldOn() ? '' : ' open'}><summary data-h="rules">${i18n('Used in automations')}</summary>
        <div id="m_rules" style="font-size:13px;color:var(--dim)">\u2026</div></details></section>
      ${model || diagList.length || setTech.length ? `<section><details data-h="details"><summary>${i18n('Advanced')}</summary>
        ${setTech.length ? settings_html(d, setTech) : ''}
        ${model ? `<div class="row"><span class="rlabel">${i18n('Model')}</span><span class="rval">${escapeHtml(model)}</span></div>` : ''}
        ${diagList.map(s => `<div class="row"><span class="rlabel">${escapeHtml(s.label || s.code)}${s.note ? `<br><span class="bindcaption">${escapeHtml(i18n(s.note))}</span>` : ''}</span>
          <span class="rval"><b id="m_sn_${escapeHtml(s.code)}">\u2014</b> ${escapeHtml(unitOf(s))}</span></div>`).join('')}
        </details></section>` : ''}
    </div>`;

  const vp = md.querySelector('[data-vpage]');
  if(vp) vp.onclick = () => { closeModal(); openSettings(vp.dataset.vpage); };
  // wire handlers ONCE. Rename buttons are bound here, not via inline
  // onclick="fn('${id}')": a device id with a quote in it was an XSS.
  const rd = document.getElementById('m_ren_dev'); if(rd) rd.onclick = ()=> renameDevice(d.id);
  const roomSel = document.getElementById('m_room');
  const roomWas = roomSel ? roomSel.value : '';
  if(roomSel) roomSel.onchange = async () => {
    const to = roomSel.value || null;                  // rooms are made on the map (its bar: New room)
    try { await moveDeviceToRoom(d.id, to); }
    catch(e){ alert(i18n('Error: ') + (e.message || e)); }
  };
  const kd = document.getElementById('m_kind');
  if(kd) kd.onchange = async () => {
    try { await api('/api/devices/' + encodeURIComponent(d.id) + '/kind', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({kind: kd.value})}); }
    catch(e){ alert(i18n('Error: ') + (e.message || e)); return; }
    d.kind = kd.value; devicesGen++;
    const sub = md.querySelector('.head #m_kind_via'); if(sub) sub.textContent = [deviceKind(d), deviceVia(d)].filter(Boolean).join(' ' + String.fromCharCode(183) + ' ');
  };
  const sv = document.getElementById('m_serves');
  if(sv) sv.onchange = async () => {
    try { await api('/api/devices/' + encodeURIComponent(d.id) + '/serves', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({room: sv.value})}); }
    catch(e){ alert(i18n('Error: ') + (e.message || e)); return; }
    d.serves = sv.value; await reloadRooms();
  };
  const rm = document.getElementById('m_room_map');
  if(rm) rm.onclick = () => {                         // the map zooms to it; Settings, when open, goes first (it covers the tabs)
    const stx = document.getElementById('stx');
    if(stx && !stx.hidden && typeof stClose === 'function'){ stClose(); if(!stx.hidden) return; }   // unsaved there: it asked, a No stays
    sessionStorage.setItem('map.focus', d.id); closeModal(); Home.openTab('p:map');
  };
  const fb = document.getElementById('m_fav');
  const paintFav = () => { if(fb) fb.textContent = i18n(FAVORITES.some(f => f.device === d.id) ? 'Remove from favourites' : 'Add to favourites'); };
  paintFav();
  if(fb) fb.onclick = async () => {
    const mine = FAVORITES.filter(f => f.device === d.id);
    if(mine.length){ for(const f of mine) await removeFav(f); }
    else {
      const main = C.switches[0] || C.sensors[0] || (d.controls || [])[0];
      if(!main){ notifyFail(i18n('This card has no channel to keep as a favourite')); return; }
      if(await addFavorite(d.id, main.code, d.name)){ renderTabs(); render(); }
    }
    paintFav();
  };
  md.querySelectorAll('[data-ren-chan]').forEach(b=>{ b.onclick = ()=> renameChannel(d.id, b.dataset.renChan); });
  md.querySelectorAll('[data-act="toggle"],[data-act="set_bool"]').forEach(elx=>{
    elx.onclick = ()=>{
      if(md.classList.contains('devoff')) return;   // offline: by pointer or by keyboard (Enter / Space)
      const code = elx.dataset.code;
      const on = switchOn(d.id, code);
      elx.classList.toggle('on', !on);
      paintStateWord(document.getElementById('m_st_' + code), !on);
      sendControl(d.id, code, !on);
    };
  });
  md.querySelectorAll('[data-act="bright"]').forEach(elx=>{
    elx.oninput = ()=>{
      const pct = document.getElementById('m_pct_'+elx.dataset.code);
      if(pct) pct.textContent = elx.value;
      pending[d.id+'/'+elx.dataset.code] = {t:Date.now(), v:+elx.value};
    };
    elx.onchange = ()=>{ sendControl(d.id, elx.dataset.code, +elx.value); };
  });
  md.querySelectorAll('[data-act="dimwin"]').forEach(inp=>{
    inp.onchange = async ()=>{
      const code = inp.dataset.code;
      const lo = document.getElementById('m_dmin_'+code);
      const hi = document.getElementById('m_dmax_'+code);
      try{
        const r = await api(`/api/devices/${encodeURIComponent(d.id)}/channel/${encodeURIComponent(code)}/dimrange`,
                            {method:'POST', headers:{'Content-Type':'application/json'},
                             body:JSON.stringify({floor:+lo.value||0, ceil:+hi.value||100})});
        const bb = controlsOf(d).brights.find(x=>x.code===code);
        if(bb){ bb.floor = r.floor; bb.ceil = r.ceil; }   // shared with the card widget
        if(lo) lo.value = r.floor;                        // reflect clamp/clear (0/100)
        if(hi) hi.value = r.ceil;
      }catch(err){ inp.style.borderColor = 'var(--bad)'; }
    };
  });
  md.querySelectorAll('[data-act="color"]').forEach(inp=>{          // a zone's colour: sent when picked
    inp.onchange = ()=> sendControl(d.id, inp.dataset.code, inp.value);
  });
  md.querySelectorAll('[data-act="set_enum"]').forEach(btn=>{
    btn.onclick = ()=>{
      btn.parentElement.querySelectorAll('button').forEach(b=>b.classList.remove('sel'));
      btn.classList.add('sel');
      sendControl(d.id, btn.dataset.code, btn.dataset.value);
    };
  });
  md.querySelectorAll('[data-act="set_int"]').forEach(inp=>{
    inp.onchange = ()=>{
      const val = parseInt(inp.value,10);
      if(!isNaN(val)) sendControl(d.id, inp.dataset.code, val);
    };
  });
  md.querySelectorAll('[data-act="set_text"]').forEach(inp=>{     // a text of the device (a select with no options known): Enter or leaving sends it
    inp.onchange = ()=> sendControl(d.id, inp.dataset.code, inp.value);
  });
  md.querySelectorAll('[data-act="press"]').forEach(btn=>{        // a button of the device: asks first, nothing is kept
    btn.onclick = ()=>{ if(confirm(i18n('Press "{0}" on the device?', btn.dataset.label))) sendControl(d.id, btn.dataset.code, 'press'); };
  });

  // auto-off timeout of each switch channel (0 = never): the same server-side window the Automations tab sets
  md.querySelectorAll('[data-act="autooff"]').forEach(inp=>{
    const url = `/api/automation/${encodeURIComponent(d.id)}/${encodeURIComponent(inp.dataset.code)}`;
    api(url).then(cur=>{ inp.value = (cur && cur.inching_sec) || 0; }).catch(()=>{});
    // the rule switched off on the Automations tab: the field shows it and cannot be edited
    const rid = `a|${d.id}/${inp.dataset.code}|inch`;
    api('/api/rules').then(rs=>{
      const off = (rs || []).some(r => r.id === rid && r.enabled === false);
      inp.disabled = off;
      inp.title = off ? i18n('This auto-off is switched off on the Automations tab') : '';
    }).catch(()=>{});
    inp.onchange = ()=> autoOffWrite(url, inp, d.name);
  });

  // schedule/inching + binding editors removed from the modal -- managed in the
  // "Automations" tab. Keep the press journal + participation view.
  if(C.trig_txt.length) loadEventsLog(d.id);
  loadDeviceRules(d.id);
  _modalSects = psects.map((s, i) => ({s, box: md.querySelector(`[data-psect="${i}"]`)})).filter(x => x.box);
  const later = fn => { if(typeof fn === 'function') _modalPending.push(fn); };
  for(const x of _modalSects) if(x.s.wire) HomePlugins.safe(x.s.wire, x.box, d, later);
  // a plug-in section's field saved later (marked data-later): the window gets Apply, which runs the deferred saves
  if(md.querySelector('[data-later]'))
    modalForm({read: () => [...md.querySelectorAll('[data-later]')].map(e => e.type === 'checkbox' ? e.checked : e.value),
               save: flushModalPending});

  updateModal();   // fill initial values
}
let _modalSects = [];   // plug-in sections of the open device modal: [{s, box}]
let _modalPending = [];
let _flushing = null;      // one run at a time: a double tap must not save an edit twice or drop the next one
function flushModalPending(){
  return _flushing || (_flushing = (async () => {
    for(const fn of _modalPending.slice()) await fn();   // each saves its field when it differs: Apply may run them again
  })().finally(() => { _flushing = null; }));
}
// "What it is": the kind of a device in plain words, how it talks, its model, and what it does in this house
const KIND_CHOICES = ['Light', 'Dimmable light', 'Smart plug', 'Smart plug with power metering', 'Switch or relay', 'Presence sensor',
  'Motion sensor', 'Door or window contact', 'Water leak sensor', 'Smart lock', 'Wireless button'];   // the same list the core accepts
const GUESS_KINDS = ['switch', 'light', 'sensor', 'button', 'lock', 'socket', 'cover', 'other'];   // kinds read from their channels
const MODEL_KINDS = [[/router/i, 'Zigbee repeater'], [/switch module/i, 'Wall switch module'], [/\bplug\b/i, 'plug'], [/dimmer/i, 'Dimmable light'],
  [/motion/i, 'Motion sensor'], [/wireless switch|remote/i, 'Wireless button']];      // a model description (z2m) -> its kind
// an entity only a technician reads: engineering mode, Bluetooth, the radar's per-gate numbers, the response time
const TECH_ENTITY = /engineering|bluetooth|response[ _]?time|query[ _]?params/i;
const TECH_CODE = /^radar_.*(threshold|energy|gate)/i;      // the radar's own codes only: a plug's energy or a garage gate stay in view
const techEntity = s => TECH_CODE.test(s.code || '') || TECH_ENTITY.test(s.code || '') || TECH_ENTITY.test(s.label_src || s.label_real || s.label || '');
function deviceKind(d){
  const C = (d.controls || []).filter(c => !c.aux), codes = new Set(C.map(c => c.code)), kinds = new Set(C.map(c => c.kind));   // a node's own setting says nothing of what it is
  const has = (...x) => x.some(k => codes.has(k)), sw = C.filter(c => c.kind === 'switch').length;
  if(d.kind) return i18n(d.kind);                                      // the owner's own pick in the device window
  if(d.category === 'tv') return i18n('Television');
  if(d.category === 'climate') return i18n('Air conditioner');
  const own = HomePlugins.kindOf(d);                                  // a plug-in's device says what it is (an IR appliance)
  if(own) return own;
  if(!GUESS_KINDS.includes(d.category || 'other')) return catLabel(d.category);     // a plug-in's own kind: its word, never a guess
  const byModel = MODEL_KINDS.find(([re]) => re.test(d.description || ''));     // the model's own words before a guess
  if(byModel) return i18n(byModel[1] === 'plug' ? (has('power', 'energy') ? 'Smart plug with power metering' : 'Smart plug') : byModel[1]);
  if(has('locked')) return i18n('Smart lock');
  if(kinds.has('bright')) return i18n('Dimmable light');
  if(has('presence')) return i18n(has('distance') ? 'mmWave presence radar' : 'Presence sensor');     // before the switches: a presence node's own settings are switches too
  if(has('occupancy')) return i18n('Motion sensor');                  // what a device senses is said before its relays are counted
  if(has('contact')) return i18n('Door or window contact');
  if(has('water_leak')) return i18n('Water leak sensor');
  if(has('smoke')) return i18n('Smoke alarm');
  if(d.category === 'light' && sw) return i18n('Light');
  if(sw > 1) return i18n('Wall switch with {0} channels', sw);
  if(sw) return i18n('Switch or relay');                               // a plug is named so by its model, never by a power reading alone
  if(has('co2')) return i18n('Air quality sensor (CO2)');
  if(has('wind', 'rain')) return i18n('Weather station');
  if(has('temperature') && has('humidity')) return i18n('Temperature and humidity sensor');
  if(kinds.has('trigger_text')) return i18n('Wireless button');
  if(has('power') && has('energy')) return i18n('Energy meter');
  return catLabel(d.category);
}
function deviceVia(d){                                               // how it is connected, in the words a family knows
  const own = HomePlugins.viaOf(d);                                  // a plug-in's way says it itself (Samsung, LG, IR)
  if(own) return own;
  if(d.transport === 'z2m') return 'Zigbee';
  if(d.transport === 'mqtt') return 'Wi-Fi';
  return '';                                                         // a voice satellite, a plug-in's own way: its kind says it
}
const VIRTUAL_PAGE = {person: 'family', presence: 'family'};      // a plug-in's virtual device names its page itself
function virtualWhat(d){                                            // what a virtual device is, in words, with its state now
  const pv = HomePlugins.virtualOf(d);
  if(pv && typeof pv.what === 'function') return HomePlugins.safe(pv.what, d) || '';
  const v = (STATE[d.id] || {}).values || {};
  if(d.virtual === 'person') return i18n('A person of the family: {0}', i18n(v.home === true ? 'at home' : v.home === false ? 'away' : 'not known yet'));
  if(d.virtual === 'presence'){                                  // who, by the family's people, as the Family page says it
    const home = DEVICES.filter(x => x.virtual === 'person' && ((STATE[x.id] || {}).values || {}).home === true).map(x => showName(x.name));
    return home.length ? i18n('At home: {0}', home.join(', ')) : i18n(v.home === true ? 'someone is at home' : v.home === false ? 'Nobody is at home' : 'not known yet');
  }
  return '';
}
function whatIsHTML(d){
  if(d.virtual) return `<div class="whatis" id="m_what"><b>${escapeHtml(virtualWhat(d))}</b>
    <button class="dlg-btn" data-vpage="${escapeHtml((HomePlugins.virtualOf(d) || {}).page || VIRTUAL_PAGE[d.virtual] || 'devices')}" style="margin-left:8px;padding:2px 10px;font-size:12px">${escapeHtml(i18n('Open'))}</button><div class="wrule" id="m_what_rule"></div></div>`;
  return `<div class="whatis" id="m_what"><div class="wrule" id="m_what_rule"></div></div>`;     // filled when a rule uses it
}
const ROLE_LABELS = {trigger:i18n('trigger'), condition:i18n('condition'), action:i18n('action')};
async function loadDeviceRules(devId){
  const box = document.getElementById('m_rules');
  if(!box) return;
  // the answer may come after the modal was closed or shows another device: drop it then
  const gone = () => !box.isConnected || openModalId !== devId;
  const onRules = rules => {
    const wr = document.getElementById('m_what_rule');
    if(wr) wr.textContent = rules.length ? i18n('In this house: {0}', ruleTitle(rules[0])) + (rules.length > 1 ? ' ' + i18n('(and {0} more)', rules.length - 1) : '') : '';
  };
  await deviceRulesBlock(box, devId, {gone, onRules, back: () => reopenCardAtRules(devId), beforeEdit: flushModalPending});
}
// the card again after the rule editor, with its automations section open
function reopenCardAtRules(id){
  openModal(id);
  const s = document.querySelector('#m_rules'), d = s && s.closest('details');
  if(d) d.open = true;
}

// ---------- Bindings UI ----------
function switchTargetsList(){
  // Targets a rule may control: a switch or a dimmer
  return DEVICES.filter(d => (d.controls||[]).some(c =>
    c.kind==='switch' || c.kind==='bright'));
}

const GESTURE_LABELS = {
  'click':        i18n('1\u00d7 click'),
  'double_click': i18n('2\u00d7 double'),
  'press':        i18n('long press'),
  'single':       i18n('Pressed'),
  'true':         i18n('became "yes"'),
  'false':        i18n('became "no"'),
  'below':        i18n('below'),
  'above':        i18n('above'),
  'double':       i18n('double press'),
  'triple':       i18n('triple press'),
  'hold':         i18n('hold'),
  'long':         i18n('long press'),
  'release':      i18n('release'),
};
function gestureLabel(g){
  if(GESTURE_LABELS[g]) return GESTURE_LABELS[g];
  // multi-button remotes: "2_single" is button 2, "2_double" its double press
  const m = String(g).match(/^(\d+)_(.+)$/);
  if(!m){ const t = i18n('gesture:' + g); return t === 'gesture:' + g ? g : t; }   // a plug-in may name its values
  return i18n('Button ') + m[1] + (m[2] === 'single' ? '' : ' ' + (GESTURE_LABELS[m[2]] || m[2]));
}

// a press in the log in words: a known gesture, a numbered button's, a plug-in's own word; anything else is a "press"
function pressWord(v){
  const g = String(v == null ? '' : v);
  if(GESTURE_LABELS[g]) return GESTURE_LABELS[g];
  if(/^\d+_./.test(g)) return gestureLabel(g);
  const t = i18n('gesture:' + g);
  return t === 'gesture:' + g ? i18n('press') : t;
}
function sensorBindControls(d, C){
  return C.sensors.filter(s => s.code!=='battery' && s.code!=='linkquality');
}

async function loadEventsLog(id){
  const box = document.getElementById('m_evlog');
  if(!box) return;
  const gone = () => !box.isConnected || openModalId !== id;   // closed or another device meanwhile
  try{
    const r = await api(`/api/devices/${encodeURIComponent(id)}/events`);
    if(gone()) return;
    const items = r.items || [];
    if(!items.length){ box.innerHTML = i18n('\u2014 no events \u2014'); return; }
    box.innerHTML = items.slice().reverse().map(ev => {
      const dt = new Date(ev.ts*1000);
      const time = dt.toTimeString().slice(0,8);
      const fired = ev.fired ? ` <span class="vchip" style="background:#1d4d3a">${icon('play', 12)} ${escapeHtml(ev.fired)}</span>` : '';
      return `<div class="ev">${time} \u2014 <span class="vchip">${escapeHtml(pressWord(ev.value))}</span>${fired}</div>`;
    }).join('');
  }catch(e){
    if(!gone()) box.innerHTML = `<span style="color:var(--bad)">${i18n('Error:')} ${escapeHtml(e.message)}</span>`;
  }
}


/* Patch only dynamic values; never touches structure */
let _modalLastEventTs = 0;

function updateModal(){
  const id = openModalId;
  if(!id || id === '__picker__' || id === '__fav_editor__' || id === '__add_device__'
        || id === '__room_picker__') return;
  const d = BY_ID[id]; if(!d) return;
  const st = STATE[id] || {online:false};
  const v = st.values || {};
  const md = document.getElementById('md');

  // Re-fetch events log if a new button event came in
  if(st.last_event_ts && st.last_event_ts !== _modalLastEventTs){
    _modalLastEventTs = st.last_event_ts;
    if(document.getElementById('m_evlog')) loadEventsLog(d.id);
  }

  const onEl = document.getElementById('m_online');
  const life = lifeOf(d.id);
  md.classList.toggle('devoff', life === 'offline');
  for(const e of md.querySelectorAll(DEVOFF_ACTS)){
    e.disabled = life === 'offline';
    if(e.classList.contains('toggle')){           // a div: say it and take it out of the tab order
      e.setAttribute('aria-disabled', String(life === 'offline'));
      e.tabIndex = life === 'offline' ? -1 : 0;
    }
  }
  if(onEl && !d.virtual) onEl.innerHTML = '\u00b7 ' + (life === 'live'
    ? `<span style="color:var(--ok)">${i18n('online')}</span>`
    : life === 'waiting'
    ? `<span style="color:var(--dim)">${i18n('waiting for report')}</span>`
    : `<span style="color:var(--bad)">${st.offline_since ? offlineWord(st) + ' ' + hhmm(st.offline_since) : offlineShort(st)}</span>`);

  for(const ctl of d.controls){
    const val = v[ctl.code];
    if(ctl.kind==='switch' || ctl.kind==='setting_bool'){
      const t = document.getElementById('m_sw_'+ctl.code) ||
                md.querySelector(`[data-code="${CSS.escape(ctl.code)}"][data-act="set_bool"]`);
      if(t) t.classList.toggle('on', !!val);
      paintStateWord(document.getElementById('m_st_' + ctl.code), !!val);
    }
    if(ctl.kind==='bright'){
      const sl = document.getElementById('m_br_'+ctl.code);
      const pc = document.getElementById('m_pct_'+ctl.code);
      const pkey = d.id+'/'+ctl.code;
      const p = pending[pkey];
      const fresh = p && Date.now()-p.t < 4000;
      if(sl && !fresh && val!=null){
        const span = ctl.max - ctl.min;
        const ui = Math.round((val-ctl.min)/span*100);
        sl.value = Math.max(0, ui); if(pc) pc.textContent = val < 0 ? '\u2014' : ui;   // a TV that is off reports -1
      }
    }
    if(ctl.kind==='sensor' || ctl.kind==='sensor_text' || ctl.kind==='trigger_text'){
      const cell = document.getElementById('m_sn_'+ctl.code);
      if(cell){
        cell.textContent = ctl.kind === 'trigger_text' ? (val==null ? '\u2014' : String(val)) : ctl.code === 'uptime' && val != null ? fmtUptime(val) : fmtReading(val, d.id, ctl.code);
        cell.classList.toggle('blob', typeof val==='string' && val.length > 24 && !/\s/.test(val));   // raw data, not a sentence
      }
    }
    if(ctl.kind==='color'){
      const inp = document.getElementById('m_col_' + ctl.code);
      if(inp && document.activeElement !== inp && /^#[0-9a-f]{6}$/i.test(String(val || ''))) inp.value = val;
    }
    if(ctl.kind==='setting_enum'){
      const buttons = md.querySelectorAll(`[data-code="${CSS.escape(ctl.code)}"][data-act="set_enum"]`);
      buttons.forEach(b => b.classList.toggle('sel', b.dataset.value === String(val)));
    }
    if(ctl.kind==='setting_int' || ctl.kind==='setting_text'){
      const inp = md.querySelector(`[data-code="${CSS.escape(ctl.code)}"][data-act="${ctl.kind==='setting_int' ? 'set_int' : 'set_text'}"]`);
      if(inp && document.activeElement !== inp && val!=null) inp.value = val;
    }
  }
  for(const x of _modalSects) if(x.s.update && document.body.contains(x.box)) HomePlugins.safe(x.s.update, x.box, d, st);
}

// an option of a device setting in words: "enum:<value>" in the dictionary, else the value with spaces
const ENUM_EN = {previous: 'as before', toggle: 'switch over'};
function enumWord(opt){
  const t = i18n('enum:' + opt);
  return t !== 'enum:' + opt ? t : ENUM_EN[opt] || String(opt).replace(/_/g, ' ');
}
function settings_html(d, list){
  let h='';
  for(const s of list){
    const adv = s.advanced ? ' adv' : '';
    if(s.kind==='setting_bool'){
      h += `<div class="row${adv}">
              <span class="rlabel">${escapeHtml(s.label)}</span>
              <div class="toggle setting" data-code="${escapeHtml(s.code)}" data-act="set_bool"></div>
            </div>`;
    } else if(s.kind==='setting_enum'){
      h += `<div class="row${adv}"><span class="rlabel">${escapeHtml(s.label)}</span></div>
            <div class="enum${adv?' adv':''}">${
              s.range.map(opt=>`<button data-code="${escapeHtml(s.code)}" data-value="${escapeHtml(opt)}" data-act="set_enum">${
                escapeHtml((s.labels||{})[opt] || enumWord(opt))
              }</button>`).join('')
            }</div>`;
    } else if(s.kind==='setting_int'){
      h += `<div class="row${adv}">
              <span class="rlabel">${escapeHtml(s.label)}</span>
              <div class="num">
                <input type="number" min="${escapeHtml(String(s.min))}" max="${escapeHtml(String(s.max))}"
                       data-code="${escapeHtml(s.code)}" data-act="set_int">
                <span class="unit">${escapeHtml(i18n(s.unit||''))}</span>
              </div>
            </div>`;
    } else if(s.kind==='setting_text'){
      h += `<div class="row${adv}">
              <span class="rlabel">${escapeHtml(s.label)}${s.hint ? `<br><span class="bindcaption">${escapeHtml(i18n(s.hint))}</span>` : ''}</span>
              <input type="text" maxlength="${escapeHtml(String(s.max || 255))}" data-code="${escapeHtml(s.code)}" data-act="set_text" style="min-width:0;flex:0 1 180px">
            </div>`;
    } else if(s.kind==='press'){
      h += `<div class="row${adv}">
              <span class="rlabel">${escapeHtml(s.label)}</span>
              <button class="dlg-btn" data-code="${escapeHtml(s.code)}" data-label="${escapeHtml(s.label)}" data-act="press">${escapeHtml(i18n('Press'))}</button>
            </div>`;
    }
  }
  return h;
}

async function renameChannel(id, code){
  const d = BY_ID[id]; if(!d) return;
  const c = (d.controls||[]).find(x=>x.code===code); if(!c) return;
  const cur = c.label_real || c.label || code;      // the real one: a restricted house's screen may show it in another language
  const raw = await askText(i18n('Channel name (empty = default):'), cur);
  if(raw === null) return;
  const name = raw.trim();
  if(name === cur) return;
  try{
    const r = await api(`/api/devices/${encodeURIComponent(id)}/channel/${encodeURIComponent(code)}/rename`,{
      method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({name}),
    });
    devicesGen++;
    // the list may have been read again while the question was open (a window's focus does it): BY_ID has other objects now
    const now = ((BY_ID[id] || {}).controls || []).find(x => x.code === code) || c;
    now.label = r.label;
    if(now.label_src !== undefined) now.label_src = r.label;   // a later pass translates from it
    if(now.label_real !== undefined) now.label_real = r.label;
    // only the name in the open modal: a rebuild would drop unsaved edits of plug-in sections
    const btn = openModalId === id && document.querySelector(`#md [data-ren-chan="${CSS.escape(code)}"]`);
    const txt = btn && btn.parentElement.firstChild;
    if(txt && txt.nodeType === Node.TEXT_NODE) txt.textContent = now.label || i18n('Channel');
    render();
  }catch(e){ alert(i18n('Could not rename the channel: ')+e.message); }
}

async function renameDevice(id){
  const d = BY_ID[id]; if(!d) return;
  const name = (await askText(i18n('New device name:'), d.name) || '').trim();
  if(!name || name === d.name) return;
  try{
    const r = await api(`/api/devices/${encodeURIComponent(id)}/rename`,{
      method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({name}),
    });
    devicesGen++;
    d.name = r.name;
    if(BY_ID[id]) BY_ID[id].name = r.name;       // the list may have been read again while the question was open
    const nt = document.getElementById('m_name_txt');
    if(nt) nt.textContent = showName(r.name);          // only the text: both rename buttons stay
    const cn = document.querySelector('#c_'+CSS.escape(id)+' .name');
    if(cn) cn.innerHTML = devIcon(d) + escapeHtml(showName(r.name));
  }catch(e){ alert(i18n('Could not rename: ')+e.message); }
}

// the device window's auto-off field written: read fresh, 0 over a set auto-off asks first (Cancel puts it back);
// the auto-off alone is sent, a schedule left out of the body is kept by the server as it is now
async function autoOffWrite(url, inp, name){
  const secs = Math.max(0, Math.min(604800, parseInt(inp.value,10) || 0));
  inp.value = secs;
  try{
    const was = ((await api(url)) || {}).inching_sec || 0;
    if(was > 0 && secs === 0 && !confirm(autoOffDropAsk(name, was))){ inp.value = was; return; }
    await api(url, {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({inching_sec:secs})});
  }catch(e){ notifyFail((e && e.message) || String(e)); }
}

// One dialog per burst: with the broker down every tap fails, and a per-tap
// alert() made the app unusable exactly when you needed to read the reason.
const _toastSeen = {};     // text -> ms: the same text again within 5 s is not repeated
// made at load: a screen reader may miss a live region inserted together with its first text
function toastBox(){
  let box = document.getElementById('toasts');
  if(!box){
    box = el('div', 'toasts'); box.id = 'toasts';
    box.setAttribute('role', 'status'); box.setAttribute('aria-live', 'polite');
    document.body.append(box);
  }
  return box;
}
if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', toastBox); else toastBox();
function notifyFail(msg){
  // a toast, never a blocking dialog: a wall panel must not stop on "No answer"
  const now = Date.now();
  if(now - (_toastSeen[msg] || 0) < 5000) { console.warn(msg); return; }
  _toastSeen[msg] = now;
  const box = toastBox();
  while(box.children.length >= 3){ delete _toastSeen[box.firstChild.textContent]; box.firstChild.remove(); }
  const t = el('div', 'toast');
  t.textContent = msg;
  box.append(t);
  setTimeout(() => t.remove(), 4000);
}

// id/code -> {n, prev} of the latest command: an older one that fails must not undo a newer one's tile
const _ctlSeq = {};
let _ctlSeqN = 0;
async function sendControl(id, code, value){
  const prev = STATE[id]?.values ? STATE[id].values[code] : undefined, k = id + '/' + code;
  const mine = _ctlSeq[k] = {n: ++_ctlSeqN, prev};
  const intent = typeof value === 'boolean' ? {on: value, t: Date.now()} : null;
  const before = intent ? _swIntent[id + '/' + code] : undefined;
  if(intent) _swIntent[id + '/' + code] = intent;   // a next toggle builds on this, not on a stale report
  // a bright control is sent in percent, STATE holds its raw units (as the backend maps them)
  const ctl = ((BY_ID[id] || {}).controls || []).find(c => c.code === code);
  const raw = ctl && ctl.kind === 'bright' && typeof value === 'number' && Number.isFinite(value)
    ? Math.trunc(ctl.min + (ctl.max - ctl.min) * Math.max(0, Math.min(100, Math.trunc(value))) / 100) : value;
  if(ctl && ctl.confirm){                       // the device's own report, nothing earlier
    const hold = Math.max(5000, HomePlugins.holdMs(BY_ID[id], code, value));
    _sentWait[id+'/'+code] = {v: raw, v0: prev, t: Date.now(), hold};
    expireWaitLater(id, code, hold);
    setTimeout(updateCards, 1550);            // the first frame's grace ends: an early echo stops the pulse
  } else {
    if(STATE[id]?.values) STATE[id].values[code] = raw;
    optimistic[id+'/'+code] = {value: raw, expires: Date.now() + HomePlugins.holdMs(BY_ID[id], code, value)};
  }
  updateCards();
  try{
    await api(`/api/devices/${encodeURIComponent(id)}/control`,{
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({code, value}),
    });
    return true;
  }catch(e){
    if(intent && _swIntent[k] === intent){   // not asked after all: the one before it counts again
      if(before) _swIntent[k] = before; else delete _swIntent[k];
    }
    notifyFail(`${i18n('Could not run:')} ${e.message}`);
    console.warn('control fail', id, code, e.message);
    const last = _ctlSeq[k];                   // kept after it ends: a late failure still sees the newer one
    if(last.n !== mine.n){                     // a newer command owns the tile; it rolls back to what was before this one
      if(!(ctl && ctl.confirm) && last.prev === raw) last.prev = mine.prev;
      return false;
    }
    // The command did NOT happen. Holding the optimistic value for the full
    // OPT_HOLD_MS showed a lie (lamp "on" while the room stays dark) and hid the
    // error, so drop the hold, put the old value back and say it out loud.
    delete optimistic[id+'/'+code];
    delete _sentWait[id+'/'+code];
    delete pending[id+'/'+code];
    if(STATE[id]?.values && mine.prev !== undefined && !(ctl && ctl.confirm)) STATE[id].values[code] = mine.prev;
    updateCards();
    return false;
  }
}

