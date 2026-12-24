// Settings: a full-screen section: the menu of groups on the left (search on top) beside the open page; a group's subjects
// are the tabs on top of its page, a subject's own tabs a row below. Every subject has its URL #settings/<subject>/<tab>
// (browser Back works). A plug-in's page: settings: [{subject?, title, expl, icon?, tabs?, render, status?}]
const ST_GROUPS = [['overview', '', 'heart'], ['house', 'House', 'home'], ['devices', 'Devices', 'other'], ['auto', 'Automation', 'switch'],
                   ['voice', '', 'mic'], ['screen', 'This screen', 'screen'], ['service', 'Maintenance', 'archive'], ['other', 'Other', 'puzzle']];
const stSlug = t => String(t || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '') || 'page';
// the core's pages of the menu (core: the core draws a tab of it; tabs: its own several), order: the place in its group.
// A plug-in's own page comes from its PLUGIN (menu_title...: GET /api/plugins); a plug-in's settings entry names a page
const ST_SUBJECTS = [
  {id: 'overview', group: 'overview', order: 10, icon: 'heart', title: 'Overview', expl: 'The house checks itself: what is fine and what needs you', core: true, needs: ['GET /api/health/report']},
  {id: 'houselang', group: 'house', order: 30, icon: 'globe', title: 'House language', expl: 'The language the voice, the clocks and the panels speak', core: true, needs: ['PUT /api/house']},
  {id: 'devices', group: 'devices', order: 10, icon: 'other', title: 'All devices', expl: 'Every device: where it is, whether it answers; add one', core: true,
   tabs: [{id: 'main', title: 'List'}, {id: 'names', title: 'Names'}, {id: 'forgotten', title: 'Forgotten'}, {id: 'attention', title: 'Attention'}]},
  {id: 'rules', group: 'auto', order: 10, icon: 'switch', title: 'Rules', expl: 'What happens when: buttons, sensors, schedules', core: true},
  {id: 'scenes', group: 'auto', order: 20, icon: 'play', title: 'Scenes', expl: 'Named lists of channels to switch on or off, one button each on Favourites', core: true, needs: ['GET /api/scenes']},
  {id: 'lang',    group: 'screen', order: 10, icon: 'globe', title: 'Language', expl: 'The language of this screen', core: true},
  {id: 'device',  group: 'screen', order: 20, icon: 'key', title: 'Sign-in', expl: 'Sign-in of this screen and the app shortcut', core: true},
  {id: 'backups', group: 'service', order: 10, icon: 'archive', title: 'Backups', expl: 'Nightly archives of the house\'s settings and data; one now, downloads', core: true, needs: ['GET /api/backups']},
  {id: 'plugins', group: 'service', order: 20, icon: 'puzzle', title: 'Plug-ins and update', expl: 'What is switched on and what each is; new versions', core: true, needs: ['GET /api/helper/state'],
   tabs: [{id: 'list', title: 'Plug-ins'}, {id: 'update', title: 'Update'}]},
  {id: 'restart', group: 'service', order: 30, icon: 'switch', title: 'Restart', expl: 'When something stays stuck: every service of the house started anew', core: true, needs: ['POST /api/helper/jobs']},
];
const ST_ALIAS = {general: 'houselang', signin: 'device', health: 'overview', build: 'computers'};    // pages that were merged: an old link opens where it went
// a plug-in's own page: PLUGIN {menu_title, menu_expl, menu_group, menu_order, icon, menu_id} (docs/plugins.md)
const stInGroup = g => ST_GROUPS.some(x => x[0] === g) ? g : 'other';
const stOwnPages = () => HomePlugins.list.filter(m => m.menu !== false && m.menu_title).map(m => ({id: m.menu_id || m.id, plugin: m.id,
  group: stInGroup(m.menu_group), order: m.menu_order, icon: ICON[m.icon] ? m.icon : 'puzzle', title: m.menu_title, expl: m.menu_expl || ''}));
// a page: the core's or a plug-in's own, its tab(s), then each plug-in entry naming it as a tab; one with no tab is not listed.
// An entry naming no page (a plug-in of someone else) goes to its plug-in's own page, else to a page of its own under "Other".
function ST_PAGES(){
  const pages = [], by = {}, add = x => by[x.id] || (pages.push(by[x.id] = x), x);     // an id taken first stays
  ST_SUBJECTS.forEach(x => add({...x, tabs: x.core ? (x.tabs || [{id: 'main', title: x.coreTitle || x.title}]).map(t => ({...t, core: true})) : [], titles: []}));
  stOwnPages().forEach(x => add({...x, tabs: [], titles: []}));
  for(const e of HomePlugins.settings){
    const m = e._plugin || {};
    if(m.menu === false) continue;
    let pg = by[e.subject || (m.menu_title ? m.menu_id || m.id : '')];
    if(!pg){
      const id = 'p-' + (m.id || stSlug(e.title));
      pg = add({id, group: stInGroup(m.menu_group), icon: ICON[m.icon] ? m.icon : 'puzzle', title: e.title || m.name || id, expl: e.expl || '', tabs: [], titles: []});
    }
    for(const t of Array.isArray(e.tabs) ? e.tabs : [{id: stSlug(e.tab || e.title), title: e.tab || e.title, render: e.render}]) pg.tabs.push({...t, needs: t.needs || e.needs, own: m.id === (pg.plugin || pg.id)});
    pg.titles.push(e.title);
  }
  const rank = t => t.core ? 0 : t.own ? 1 : 2;           // the core's tab, then the page's own plug-in (TVs before Players), then the rest
  pages.forEach(p => p.tabs.sort((a, b) => rank(a) - rank(b)));
  const gi = p => ST_GROUPS.findIndex(g => g[0] === p.group), at = p => typeof p.order === 'number' ? p.order : Infinity;
  pages.sort((a, b) => gi(a) - gi(b) || (at(a) - at(b)) || 0);       // by group, then order; no order: last, as they came
  return pages.filter(x => x.tabs.length);
}
// All devices: every device with its kind, how it is connected, its room, whether it answers; a tap opens its window;
// the house's own helpers (who is home, NFC, family, the shower) are folded apart at the end
const stKind = d => (d.ir_appliance ? (/tv/i.test(d.ir_card || '') ? i18n('TV') : /^ac/i.test(d.ir_card || '') ? i18n('Air conditioner') : i18n('IR appliance'))
  : d.category === 'ir' ? i18n('IR blaster') : deviceKind(d)).replace(/^(.)(?=[a-zа-яё])/u, c => c.toLowerCase());   // i18n: Latin or Russian; a word that opens with an acronym (IR...) keeps its capitals
const stVia = d => deviceVia(d);
function stDevices(box, quiet){
  const sc = el('section'); box.append(sc);
  if(quiet) sc.dataset.stab = 'main';
  sc.innerHTML = `<div class="stx-actions"><input class="askin stx-dq" type="search" placeholder="${escapeHtml(i18n('Search'))}" style="flex:1;min-width:140px">
    <button class="dlg-btn stx-add">+ ${escapeHtml(i18n('Add device'))}</button></div><div class="stx-dl"></div>`;
  const room = id => (ROOMS.find(r => (r.devices || []).includes(id)) || {}).name || '';
  const row = d => { const st = STATE[d.id], on = !(st && st.online === false);
    return `<div class="row stx-dev" data-id="${escapeHtml(d.id)}" style="cursor:pointer"><span class="rlabel"><span style="color:${on ? 'var(--ok)' : 'var(--bad)'}">\u25cf</span> ${escapeHtml(showName(d.name))}<br>
      <span class="bindcaption">${escapeHtml([stKind(d), stVia(d), showName(room(d.id)) || i18n('no room')].filter(Boolean).join(' \u00b7 '))}</span></span><span class="rval">${escapeHtml(on ? '' : offlineShort(st))}</span></div>`; };
  const draw = () => {
    const q = sc.querySelector('.stx-dq').value.trim().toLowerCase();
    const list = DEVICES.filter(d => !q || [d.name, showName(d.name), d.id, room(d.id), showName(room(d.id)), stKind(d), stVia(d)].join(' ').toLowerCase().includes(q))
      .sort((a, b) => String(showName(a.name)).localeCompare(String(showName(b.name)), LANG));
    const real = list.filter(d => !d.virtual);                      // a person, Who is home, the tags: on Family and their own page
    sc.querySelector('.stx-dl').innerHTML = real.map(row).join('') || `<div class="bindcaption">${escapeHtml(i18n('Nothing found'))}</div>`;
    sc.querySelectorAll('.stx-dev').forEach(r => r.onclick = () => openModal(r.dataset.id));
  };
  sc.querySelector('.stx-dq').oninput = draw;
  sc.querySelector('.stx-add').onclick = () => openAddDevice();
  draw();
}
// Names that may confuse, found by reading only: [{id, why: 'dup'|'room'|'code', args}]. A device with no room and a virtual one
// (a person, the tags) are left out of the room check; a name holding its own room's word is fine.
const ST_CODE_NAME = /^[0-9a-f]{8,}$|^([0-9a-f]{2}[:-]){3,}[0-9a-f]{2}$|^[a-z0-9]+([_-][a-z0-9]+)+$/i;
// servesOf(id): the room a device serves while it stands in another (a yard switch in the hall): its word is no fault
function stNamingIssues(devices, roomOf, lang, servesOf){
  const words = n => String(n || '').toLowerCase().split(/[^a-z0-9\u0430-\u044f\u0451]+/).filter(Boolean);  // i18n: Russian names are matched too
  const stem = w => w.slice(0, Math.max(4, w.length - 2));
  const real = (devices || []).filter(d => !d.virtual);
  const rooms = [...new Set(real.map(d => roomOf(d.id)).filter(Boolean))];
  const out = [], by = {};
  real.forEach(d => { const k = String(d.name || '').trim().toLowerCase(); (by[k] = by[k] || []).push(d); });
  for(const d of real){
    const name = String(d.name || ''), mine = roomOf(d.id);
    if((by[name.trim().toLowerCase()] || []).length > 1) out.push({id: d.id, why: 'dup', args: []});
    const nw = words(name), hits = r => words(r).filter(w => w.length >= 3).some(w => nw.some(x => x.startsWith(stem(w))));
    const serves = servesOf ? servesOf(d.id) : '';
    const other = mine && !hits(mine) && !(serves && hits(serves)) ? rooms.find(r => r !== mine && hits(r)) : null;
    if(other) out.push({id: d.id, why: 'room', args: [other, mine]});
    if(ST_CODE_NAME.test(name.trim())) out.push({id: d.id, why: 'code', args: []});   // an English name is a name (human 21.11)
  }
  return out;
}
const ST_NAMING_WHY = {dup: 'Same name as another device', room: 'The name says "{0}" but the device stands in "{1}"', code: 'The name is a code'};
// Settings -> All devices -> Names: reads only; Rename opens the usual rename of the device
function stNames(box, quiet){
  const sc = el('section'); box.append(sc);
  if(quiet) sc.dataset.stab = 'names';
  const roomOf = id => showName((ROOMS.find(r => (r.devices || []).includes(id)) || {}).name || '');
  const draw = () => {
    const servesOf = id => { const r = (DEVICES.find(d => d.id === id) || {}).serves; return r ? showName((ROOMS.find(x => x.id === r) || {}).name || '') : ''; };
    const found = stNamingIssues(DEVICES, roomOf, LANG, servesOf), dev = id => DEVICES.find(d => d.id === id) || {};
    sc.innerHTML = `<div class="bindcaption" style="margin-bottom:8px">${escapeHtml(i18n('Names that may confuse: two devices with one name, a room word that is not the device\'s room, a name that is a code. Nothing is renamed here.'))}</div>`
      + (found.length ? found.map((f, i) => `<div class="row"><span class="rlabel" data-open="${escapeHtml(f.id)}" style="cursor:pointer" title="${escapeHtml(i18n('Open'))}">${escapeHtml(showName(dev(f.id).name))}<br>
        <span class="bindcaption">${escapeHtml([i18n(ST_NAMING_WHY[f.why], ...f.args), roomOf(f.id) || i18n('no room')].join(' \u00b7 '))}</span></span>
        <span class="rval"><button class="dlg-btn" data-nr="${i}">${escapeHtml(i18n('Rename'))}</button></span></div>`).join('')
        : `<div class="bindcaption">${escapeHtml(i18n('All names are clear'))}</div>`);
    sc.querySelectorAll('[data-nr]').forEach(b => b.onclick = async () => { await renameDevice(found[+b.dataset.nr].id); draw(); });
    sc.querySelectorAll('[data-open]').forEach(n => n.onclick = () => openModal(n.dataset.open));   // the device's card
  };
  draw();
}
// devices that are gone but still stored (a name, a room, a favourite): Forget removes them; a rule naming one stays
function stForgotten(box, quiet){
  const sc = el('section'); box.append(sc);
  if(quiet) sc.dataset.stab = 'forgotten';
  if(!stHere({needs: ['GET /api/devices/forgotten']})){ sc.innerHTML = `<div class="bindcaption">${escapeHtml(i18n('Not available here'))}</div>`; return; }
  const draw = async () => {
    let items;
    try { items = (await api('/api/devices/forgotten')).items; } catch(e){ sc.innerHTML = `<div class="bindcaption">${escapeHtml(e.message || String(e))}</div>`; return; }
    const place = w => w.startsWith('room:') ? showName((ROOMS.find(r => r.id === w.slice(5)) || {}).name) || i18n('a room') : catLabel(w);
    const what = p => { const [k, w = ''] = p.split(/:(.*)/);       // in words: no ids, the room's name, the tab's kind
      if(k === 'binding-source' || k === 'binding-target') return i18n(k === 'binding-source' ? 'a rule\'s trigger' : 'a rule\'s action');
      if(k === 'tab-order' || k === 'tile-size') return i18n(ST_LEFTOVER[k]) + ' ' + place(w);
      if(k === 'room-sensor') return i18n(ST_LEFTOVER[k]) + ' ' + place('room:' + w);
      if(k === 'room' || k === 'panel' || k === 'automation') return i18n(ST_LEFTOVER[k] || k) + (w ? ' ' + showName(w) : '');
      return i18n(ST_LEFTOVER[k] || k);
    };
    const words = ps => [...new Set(ps.map(what))].join(' \u00b7 ');
    sc.innerHTML = `<div class="bindcaption" style="margin-bottom:8px">${escapeHtml(i18n('Devices that are gone but still keep a name, a room or a place here. Forget clears it.'))}</div>`
      + (items.length ? items.map(f => `<div class="row" style="flex-wrap:wrap"><span class="rlabel">${escapeHtml(showName(f.name))}<br>
        <span class="bindcaption">${escapeHtml([f.plugin_off ? i18n(ST_PLUGIN_OFF) : '', words(f.data), f.kept.length ? i18n('Still named by: {0}', [...new Set(f.kept.map(what))].join(', ')) : '', f.data.length ? '' : i18n('Nothing to forget: only a rule or a panel names it. Change that and it is gone.')].filter(Boolean).join(' \u00b7 '))}</span></span>
        <span class="rval">${f.plugin_off && f.data.length ? `<button class="dlg-btn" disabled title="${escapeHtml(i18n(ST_PLUGIN_OFF))}">${escapeHtml(i18n('Forget'))}</button>`
          : f.data.length ? `<button class="dlg-btn" data-fg="${escapeHtml(f.id)}">${escapeHtml(i18n('Forget'))}</button>`
          : `<button class="dlg-btn" data-fo="${f.kept.some(p => p.startsWith('panel')) && !f.kept.some(p => !p.startsWith('panel')) ? 'panels' : 'rules'}">${escapeHtml(i18n(f.kept.some(p => !p.startsWith('panel')) ? 'Open the rules' : 'Open the panels'))}</button>`}</span></div>`).join('')
      : `<div class="bindcaption">${escapeHtml(i18n('Nothing is left of gone devices.'))}</div>`);
    sc.querySelectorAll('[data-fo]').forEach(b => b.onclick = () => openSettings(b.dataset.fo));
    sc.querySelectorAll('[data-fg]').forEach(b => b.onclick = async () => {
      b.disabled = true;
      try { await api('/api/devices/' + encodeURIComponent(b.dataset.fg) + '/leftovers', {method: 'DELETE'}); stToast(i18n('Forgotten')); }
      catch(e){ alert(i18n('Error: ') + e.message); }
      await refreshTabs(); draw();
    });
  };
  draw();
}
// Settings -> All devices -> Attention (GET /api/devices/attention): the house's own radios and bridges on top, then every device
// that needs a look: a red dot gone, an amber one works but wants a look; its reasons in short words; an icon for what fixes it
const ST_ATTN_WHY = {offline: 'offline', no_reply: 'not answering', battery: 'battery {0}%', signal: 'weak signal', no_name: 'no name', no_room: 'no room'};
const ST_ATTN_ACT = {pair: ['link', 'Open for pairing'], names: ['pen', 'Names'], card: ['info', 'Open the card']};
const ST_ATTN_NEEDS = ['GET /api/devices/attention'];
const stAttnSince = ts => { const s = Date.now() / 1000 - ts, d = new Date(ts * 1000);
  return s < 86400 ? i18n('since {0}', String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0')) : i18n('{0} days', Math.floor(s / 86400)); };
function stAttnCount(a){                                  // the tab's count: red while something is gone, amber else
  const b = document.querySelector('#stx .stx-own [data-t="attention"]'), items = (a && a.items) || [], infra = (a && a.infra) || [], n = items.length + infra.length;
  if(!b) return;
  if(n){ b.dataset.n = n; b.dataset.lv = items.some(i => i.level === 'bad') || infra.some(r => r.state === 'bad') ? 'bad' : 'warn'; }
  else { delete b.dataset.n; delete b.dataset.lv; }
}
function stAttention(box, quiet){
  const sc = el('section'); box.append(sc);
  if(quiet) sc.dataset.stab = 'attention';
  if(!stOk(ST_ATTN_NEEDS)){ sc.innerHTML = `<div class="bindcaption">${escapeHtml(i18n('Not available here'))}</div>`; return; }
  sc.innerHTML = `<div class="bindcaption" id="st-attn" style="margin-bottom:8px">${escapeHtml(i18n('What needs a look: gone or not answering, a low battery, a weak signal, no name or no room. The house\'s own radios on top.'))}</div><div class="stx-attn"></div>`;
  const out = sc.querySelector('.stx-attn');
  const draw = async () => {
    let a;
    try { a = await Home.api('/api/devices/attention'); } catch(e){ out.innerHTML = `<div class="bindcaption">${escapeHtml(e.message || String(e))}</div>`; return; }
    a = {items: (a && a.items) || [], infra: (a && a.infra) || []};
    if(!quiet) stAttnCount(a);
    const t = (s, args) => s ? i18n(s, ...(args || [])) : '';
    const dot = lv => `<span class="stx-attn-dot" style="color:${HEALTH_COLOR[lv] || HEALTH_COLOR.bad}">\u25cf</span>`;
    const act = (name, words, attrs) => iconBtn(name, i18n(words), attrs);
    const inf = r => `<div class="row stx-attn-row stx-attn-infra" data-hid="${escapeHtml(r.id)}"><span class="rlabel">${dot(r.state)} ${escapeHtml(t(r.title, r.args))}
      ${r.detail ? `<br><span class="bindcaption">${escapeHtml(t(r.detail, r.args))}</span>` : ''}</span>
      <span class="rval">${r.link ? act('more', HEALTH_ACT[r.link.split('/')[0]] || 'Open', {'data-hlink': r.link}) : ''}</span></div>`;
    const why = i => i.why.map(w => i18n(ST_ATTN_WHY[w] || w, ...((i.args || {})[w] || []))).concat(i.since ? [stAttnSince(i.since)] : []);
    const dev = i => `<div class="row stx-attn-row" data-id="${escapeHtml(i.id)}"><span class="rlabel">${dot(i.level)}
      <span class="stx-attn-name" role="button" tabindex="0" data-open="${escapeHtml(i.id)}">${escapeHtml(showName(i.name) || i.id)}</span><br>
      <span class="bindcaption">${escapeHtml([i.room ? showName(i.room) : '', ...why(i)].filter(Boolean).join(' \u00b7 '))}</span></span>
      <span class="rval">${(i.actions || []).filter(x => ST_ATTN_ACT[x]).map(x => act(ST_ATTN_ACT[x][0], ST_ATTN_ACT[x][1], {'data-act': x, 'data-id': i.id})).join('')}</span></div>`;
    out.innerHTML = !a.items.length && !a.infra.length ? `<div class="bindcaption stx-attn-none">${escapeHtml(i18n('Nothing needs attention'))}</div>`
      : (a.infra.length ? `<h3>${escapeHtml(i18n('Radios and bridges'))}</h3>` + a.infra.map(inf).join('') + (a.items.length ? `<h3>${escapeHtml(i18n('Devices'))}</h3>` : '') : '')
        + a.items.map(dev).join('');
    out.querySelectorAll('[data-open]').forEach(e => { e.onclick = () => Home.openDevice(e.dataset.open); e.onkeydown = k => { if(k.key === 'Enter') e.click(); }; });
    out.querySelectorAll('[data-hlink]').forEach(b => b.onclick = () => openSettings(...b.dataset.hlink.split('/')));
    out.querySelectorAll('[data-act="names"]').forEach(b => b.onclick = () => openSettings('devices', 'names'));
    out.querySelectorAll('[data-act="card"]').forEach(b => b.onclick = () => Home.openDevice(b.dataset.id));
    out.querySelectorAll('[data-act="pair"]').forEach(b => b.onclick = async () => {
      b.disabled = true;
      try { await Home.api('/api/zigbee/reach/pair', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({id: b.dataset.id})});
        Home.toast(i18n('Joining is open: wake the device now (its button)')); }
      catch(e){ Home.toast(e.message || String(e)); }
      b.disabled = false;
    });
  };
  draw();
}
// a map thing of a plug-in that is not loaded now: held, its Forget greyed (the plug-in may come back)
const ST_PLUGIN_OFF = 'its plug-in is off: it may come back';
const ST_LEFTOVER = {'name-override': 'its name', 'channel-names': 'channel names', 'channel-dimrange': 'dim windows', favorite: 'a favourite', room: 'room',
  'tab-order': 'place in a tab', 'tile-size': 'tile size in', 'room-sensor': 'thermometer of a room', serves: 'the room it serves', kind: 'the kind you gave it', binding: 'a rule', automation: 'automation', panel: 'panel'};
// Maintenance -> Plug-ins: one row per plug-in (its switch when the helper runs, its name, version and state, what it is);
// "More" opens what the old About page showed: folder, what it needs, its health rows
function stPluginMeta(id){
  const m = HomePlugins.list.find(x => x.id === id) || (HomePlugins.failed.find(f => f.id === id) ? {id, name: id, failed: HomePlugins.failed.find(f => f.id === id).error || true} : null)
    || {id, name: id, off: true};
  m.label = stPluginInfo(m.id).title || m.name;
  return m;
}
function stPluginRow(id, sw){
  const m = stPluginMeta(id), info = stPluginInfo(id).description;
  const state = m.off ? i18n('off') : stPluginTrouble(m) ? i18n('does not work: {0}', stPluginTrouble(m)) : i18n('on');
  const d = el('div');
  d.innerHTML = `<div class="row"><span class="rlabel">${sw || ''}${escapeHtml(i18n(m.label))}${info ? `<br><span class="bindcaption">${escapeHtml(i18n(info))}</span>` : ''}</span>
      <span class="rval" style="${m.failed || m.uiFailed ? 'color:var(--bad)' : m.off ? 'color:var(--dim)' : ''}">${escapeHtml(state)}</span></div>
    <details class="stx-about" style="margin:-14px 0 2px;padding:0"><summary class="bindcaption" style="padding:2px 0">${escapeHtml(i18n('More'))}</summary><div></div></details>`;
  const det = d.querySelector('details');
  det.addEventListener('toggle', () => { if(det.open && !det.dataset.done){ det.dataset.done = '1'; stAbout(m, det.querySelector('div')); } });
  return d;
}
// why a plug-in does not work, in words: it did not start (the reason is in the house's log), or its screen part did not load
const stPluginTrouble = m => m.failed ? i18n('it did not start; the house log says why') : m.uiFailed ? i18n('its screen part did not load; reload the page') : '';
async function stAbout(m, box){
  const row = (k, v) => `<div class="row"><span class="rlabel">${escapeHtml(i18n(k))}</span><span class="rval">${escapeHtml(v)}</span></div>`;
  const tech = row('Folder', (m.group ? m.group + '/' : '') + m.id) + ((m.requires || []).length ? row('Needs', m.requires.join(', ')) : '')
    + (typeof m.failed === 'string' ? `<pre style="white-space:pre-wrap;font-size:12px">${escapeHtml(m.failed)}</pre>` : '');
  box.innerHTML = `<section>${m.version ? row('Version', m.version) : ''}${advancedHTML(tech)}<h3>${escapeHtml(i18n('Health'))}</h3><div class="stx-health"></div></section>`;
  const hb = box.querySelector('.stx-health');
  if(!stHere({needs: ['GET /api/health/report']})){ hb.previousElementSibling.remove(); hb.remove(); return; }     // restricted: no health page here
  const r = await fetch('/api/health/report', {headers: authHeaders()}).catch(() => null);
  const h = r && r.ok ? await r.json().catch(() => null) : null;
  const mine = h ? h.rows.filter(x => { const id = String(x.id || ''); return id === m.id || id.startsWith(m.id + ':') || id.startsWith(m.id + '-'); }) : [];
  const t = (s, args) => s ? i18n(s, ...(args || [])) : '';
  hb.innerHTML = mine.length ? mine.map(x => `<div class="row"><span class="rlabel"><span style="color:${HEALTH_COLOR[x.state]}">\u25cf</span> ${escapeHtml(t(x.title, x.args))}</span>
      <span class="rval">${escapeHtml(x.state === 'ok' && !x.detail ? i18n('fine') : t(x.detail, x.args))}</span></div>`).join('')
    : `<div class="bindcaption">${escapeHtml(i18n(h ? 'It reports nothing to the health page.' : 'No answer from the house.'))}</div>`;
}
// restricted mode: a page whose routes the mode refuses is shown greyed, «Not available here», and draws nothing
const stOk = needs => !window.RESTRICTED || !Array.isArray(window.RESTRICTED_ROUTES) || (needs || []).every(n => window.RESTRICTED_ROUTES.includes(n));
const stHere = p => stOk(p.needs) && (!(p.tabs || []).length || p.tabs.some(t => t.core || stOk(t.needs)));   // a page: one of its tabs at least
const ST = {page: '', tab: '', dirty: false, index: null, back: ''};
const stPhone = () => matchMedia('(max-width:700px)').matches;
function openSettings(page, tab){                         // the gear, a help line and every "Settings -> X" go here
  if(APP_PAGE) return;                                    // a page of the app has no Settings
  const h = '#settings' + (page ? '/' + page + (tab ? '/' + tab : '') : '');
  if(location.hash === h) stRoute(); else location.hash = h;
}
function stLeave(){                                       // unsaved text asks first
  if(ST.dirty && !confirm(i18n('There are unsaved changes on this page. Leave without saving?'))) return false;
  ST.dirty = false; return true;
}
function stRoute(){
  if(APP_PAGE) return;
  const m = location.hash.match(/^#settings(?:\/([^/]+))?(?:\/([^/]+))?$/);
  if(!m){                                                 // Back out of Settings asks too; a No puts the page back
    if(ST.page && ST.dirty && !stLeave()){ history.pushState(null, '', ST.back); return; }
    stHide(); return;
  }
  const page = m[1] ? decodeURIComponent(m[1]) : '', tab = m[2] ? decodeURIComponent(m[2]) : '';
  const redraws = page !== ST.page || ((tab || ST.tab) !== ST.tab && ST.page !== 'plugins');   // a tab of a page redraws it
  if(ST.page && redraws && ST.dirty && !stLeave()){ history.replaceState(null, '', ST.back); return; }
  stShow(page, tab);
}
window.addEventListener('hashchange', stRoute);
function stHide(){
  const el = document.getElementById('stx');
  if(!el || el.hidden) return;
  el.hidden = true; document.body.classList.remove('stx-open'); ST.page = ''; ST.index = null; ST.dirty = false;
}
function stClose(){ if(!stLeave()) return; history.pushState(null, '', location.pathname + location.search); stHide(); }
function stToast(text){
  let t = document.getElementById('stx-toast');
  if(!t){ t = el('div', 'stx-toast'); t.id = 'stx-toast'; t.setAttribute('role', 'status'); document.body.append(t); }
  t.textContent = text; t.classList.add('on'); clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove('on'), 1800);
}
function stMenu(q){
  const pages = ST_PAGES(), ql = (q || '').trim().toLowerCase(), hit = p => !ql || (i18n(p.title) + ' ' + i18n(p.expl)).toLowerCase().includes(ql);
  const curG = (pages.find(p => p.id === ST.page) || {}).group;
  let out = '';
  for(const [g, gt, gi] of ST_GROUPS){
    const ps = pages.filter(p => p.group === g);
    const hits = ps.filter(hit);
    if(!ps.length || (ql && !hits.length && !i18n(gt).toLowerCase().includes(ql))) continue;
    const first = ps.find(p => stHere(p)) || ps[0];
    out += `<button class="stx-item${g === curG ? ' on' : ''}${ps.every(p => p.off || !stHere(p)) ? ' off' : ''}" data-pg="${escapeHtml(first.id)}"
      title="${escapeHtml(ps.map(p => i18n(p.title)).join(', '))}">${icon(ICON[gi] ? gi : first.icon, 18)}<span>${escapeHtml(i18n(gt || first.title))}</span></button>`;
    if(ql && ps.length > 1) out += hits.map(p => `<button class="stx-item stx-subitem" data-pg="${escapeHtml(p.id)}"><span>${escapeHtml(i18n(p.title))}</span></button>`).join('');
  }
  const rows = ql.length >= 2 && ST.index ? ST.index.filter(r => r.text.toLowerCase().includes(ql)).slice(0, 12) : [];
  if(rows.length) out += `<div class="stx-g">${escapeHtml(i18n('Found on the pages'))}</div>` + rows.map(r => `<button class="stx-item stx-row" data-pg="${escapeHtml(r.page)}"
      data-tb="${escapeHtml(r.tab)}" data-row="${escapeHtml(r.text)}">${icon('search', 16)}<span>${escapeHtml(r.text)}<small>${escapeHtml(i18n(r.title))}</small></span></button>`).join('');
  return out || `<div class="bindcaption" style="padding:10px">${escapeHtml(i18n('Nothing found'))}</div>`;
}
function stWireMenu(){
  const nav = document.querySelector('#stx .stx-nav');
  nav.querySelectorAll('[data-pg]').forEach(b => b.onclick = () => {
    if(b.dataset.row){ ST.find = b.dataset.row; }
    openSettings(b.dataset.pg, b.dataset.tb || '');
  });
  nav.querySelectorAll('[data-sg]').forEach(b => b.onclick = () => {
    const k = 'stx.shut.' + b.dataset.sg; localStorage.setItem(k, localStorage.getItem(k) === '1' ? '0' : '1');
    nav.innerHTML = stMenu(document.querySelector('#stx .stx-q').value); stWireMenu();
  });
}
// every page's rows (a label's first line) for the search: each page drawn once, off the screen
async function stIndex(){
  if(ST.index) return;
  const index = ST.index = [], pages = ST_PAGES();
  const off = el('div', 'stx-off'); document.body.append(off);
  try {
    for(const pg of pages){
      const box = el('div'); off.append(box);
      try { if(stHere(pg)) stRenderBody(pg, box, '', 'index'); } catch(e){}   // drawn whole (the rows a page fetches too), all its tabs
    }
    await new Promise(r => setTimeout(r, 1500));
    [...off.children].forEach((box, i) => {
      const pg = pages[i];
      box.querySelectorAll('.rlabel, h3').forEach(e => {
        const text = (e.childNodes[0] && e.childNodes[0].textContent || e.textContent || '').trim();
        const tab = (e.closest('[data-stab]') || {dataset: {}}).dataset.stab || '';
        if(text && text.length < 80) index.push({page: pg.id, tab, text, title: pg.title});
      });
    });
  } finally {
    off.remove();                                         // always: its pages' pollers stop once it is gone
  }
  if(ST.index !== index) return;                          // Settings closed meanwhile: a later search draws again
  const q = document.querySelector('#stx .stx-q');
  if(q && q.value.trim().length >= 2){ document.querySelector('#stx .stx-nav').innerHTML = stMenu(q.value); stWireMenu(); }
}
function stRenderBody(cur, box, tab, quiet){
  const plug = (t, into) => { if(!stHere({needs: t.needs})) into.innerHTML = `<div class="bindcaption">${escapeHtml(i18n('Not available here'))}</div>`;
    else if(typeof t.render === 'function') HomePlugins.safe(t.render, into); };
  if(quiet){                                              // the search: every tab, each in its section
    if(cur.tabs.some(t => t.core)) stRenderCore(cur, box, '', quiet);
    cur.tabs.filter(t => !t.core).forEach(t => { const sc = el('section'); sc.dataset.stab = t.id; box.append(sc); plug(t, sc); });
    return;
  }
  const t = cur.tabs.find(x => x.id === tab) || cur.tabs[0];
  if(t.core) stRenderCore(cur, box, t.id, quiet);
  else { const sec = el('section'); box.append(sec); plug(t, sec); }
}
// the Start tab choices: the house's own default (Favourites) first, then every tab and room of this screen
function startTabOptions(){
  const cur = localStorage.getItem('screen.start') || '';
  const ids = [['', i18n('Favourites (default)')]];
  for(const t of allTabs()) if(t.id !== 'fav' && !(t.plugin && t.plugin.hidden)) ids.push([t.id, t.label]);
  for(const r of ROOMS) ids.push(['room:' + r.id, showName(r.name)]);
  return ids.map(([v, l]) => `<option value="${escapeHtml(v)}" ${v === cur ? 'selected' : ''}>${escapeHtml(l)}</option>`).join('');
}
function stRenderCore(cur, box, tab, quiet){
  const own = localStorage.getItem('lang');
  const langs = `<button class="dlg-btn ${own ? '' : 'primary'}" onclick="setLang('')">${i18n('As the house')}</button> ` + Object.entries(I18N_NAMES || {en: 'English'}).filter(([k]) => k === 'en' || (I18N[k] && (!window.RESTRICTED || (window.RESTRICTED_LANGS || []).includes(k)))).map(([k, v]) =>
    `<button class="dlg-btn ${own === k ? 'primary' : ''}" onclick="setLang('${k}')">${escapeHtml(v)}</button>`).join(' ');
  const bodies = {
    device: `<section>
        <div class="row" id="st-front" hidden><span class="rlabel">${i18n('Signed in through the front door')}<br><span class="bindcaption">${i18n('The house\'s web address signs every browser in by itself (its own login page): nothing to do here.')}</span></span></div>
        <div class="row" id="st-out-row"><span class="rlabel">${i18n('Signed in to the house')}<br><span class="bindcaption">${i18n('Log out: this browser forgets the sign-in; other screens are not touched.')}</span></span>
          <button class="dlg-btn" id="st-logout" onclick="logout()">${i18n('Log out')}</button></div>
        <div class="row" id="st-install-row" hidden><span class="rlabel">${i18n('Install as an app')}<br><span class="bindcaption">${i18n('A shortcut on the home screen that opens full-screen, without the browser bar.')}</span></span>
          <button class="dlg-btn primary" id="st-install">${i18n('Install')}</button></div>
        <div class="row" id="st-install-no"><span class="rlabel bindcaption">${i18n('To put the dashboard on the home screen use the browser\'s menu: Install app / Add to Home screen.')}</span></div>
        <div class="row" id="st-code-row"><span class="rlabel">${i18n('Another browser')}<br><span class="bindcaption">${i18n('A one-time code for the dashboard in another browser of this network (5 minutes). A phone app joins on Family, a tablet panel on Panels.')}</span></span>
          <button class="dlg-btn" id="st-signin">${i18n('Show code')}</button></div><div id="st-signin-out"></div>
      </section>
      <section id="st-favroom">
        <div class="row"><span class="rlabel">${i18n('Room under favourite cards')}<br><span class="bindcaption">${i18n('A small line with the room name under each card on Favourites. Kept on this screen only.')}</span></span>
          <label class="sw"><input type="checkbox" id="st-fav-room" ${favRoomOn() ? 'checked' : ''}> <span>${i18n('On')}</span></label></div>
      </section>
      <section id="st-startfav">
        <div class="row"><span class="rlabel">${i18n('Start tab')}<br><span class="bindcaption">${i18n('The tab this screen opens on when it starts afresh. Kept on this screen only.')}</span></span>
          <select class="askin" id="st-start">${startTabOptions()}</select></div>
        <div class="row"><span class="rlabel">${i18n('Own favourites')}<br><span class="bindcaption">${i18n('This screen keeps its own set of favourites. Until you change it, the house set shows. Kept on this screen only.')}</span></span>
          <label class="sw"><input type="checkbox" id="st-fav-own" ${favOwnOn() ? 'checked' : ''}> <span>${i18n('On')}</span></label></div>
        <div class="row"><span class="rlabel">${i18n('Back to the house favourites')}<br><span class="bindcaption">${i18n('Forgets this screen\'s own set: the house set shows again.')}</span></span>
          <button class="dlg-btn" id="st-fav-reset">${i18n('Reset')}</button></div>
      </section>
      <section id="st-navwin">
        <div class="row"><span class="rlabel">${i18n('Kinds as a list')}<br><span class="bindcaption">${i18n('The kind tabs fold into one drop-down next to Places. Off: a row of tabs. Kept on this screen only.')}</span></span>
          <label class="sw"><input type="checkbox" id="st-kinds-drop" ${kindsDropOn() ? 'checked' : ''}> <span>${i18n('On')}</span></label></div>
        <div class="row"><span class="rlabel">${i18n('Fold rare sections')}<br><span class="bindcaption">${i18n('In a device window the press log and the automations list start folded. Kept on this screen only.')}</span></span>
          <label class="sw"><input type="checkbox" id="st-modal-fold" ${modalFoldOn() ? 'checked' : ''}> <span>${i18n('On')}</span></label></div>
        <div class="row"><span class="rlabel">${i18n('Edit automations from a device')}<br><span class="bindcaption">${i18n('In a device window and on the map every rule gets an edit button and a + New rule button that open the automation editor. Off: the list there only shows, runs and switches rules. Kept on this screen only.')}</span></span>
          <label class="sw"><input type="checkbox" id="st-dev-rules-edit" ${devRulesEditOn() ? 'checked' : ''}> <span>${i18n('On')}</span></label></div>
        <div class="row"><span class="rlabel">${i18n('State shapes on the map')}<br><span class="bindcaption">${i18n('A thing that is on gets a small filled dot by its coloured ring on the map, so on and off differ not only by colour. Kept on this screen only.')}</span></span>
          <label class="sw"><input type="checkbox" id="st-state-marks" ${stateMarksOn() ? 'checked' : ''}> <span>${i18n('On')}</span></label></div>
      </section>
      <section id="st-viewonly">
        <div class="row"><span class="rlabel">${i18n('View only')}<br><span class="bindcaption">${i18n('Hides Order, Remove cards, Add device and the set-up tabs on this screen; a lock in the header shows them again. Only a screen mode, not a password: anyone can switch it off here. Kept on this screen only.')}</span></span>
          <label class="sw"><input type="checkbox" id="st-view-only" ${viewOnlyOn() ? 'checked' : ''}> <span>${i18n('On')}</span></label></div>
      </section>
      <section id="st-rulegroup">
        <div class="row"><span class="rlabel">${i18n('Group rules by device')}<br><span class="bindcaption">${i18n('Rules of one device (the buttons of a remote, the on and off of a presence sensor) form one block on Automations. Kept on this screen only.')}</span></span>
          <label class="sw"><input type="checkbox" id="st-rule-group" ${rulesGroupOn() ? 'checked' : ''}> <span>${i18n('On')}</span></label></div>
      </section>
      <section id="st-rbgroup">
        <div class="row"><span class="rlabel">${i18n('Group and search devices in the builder')}<br><span class="bindcaption">${i18n('In the automation editor the device lists are grouped by room and type, and a long list gets a search box. Off: plain lists. Kept on this screen only.')}</span></span>
          <label class="sw"><input type="checkbox" id="st-rb-group" ${rbGroupOn() ? 'checked' : ''}> <span>${i18n('On')}</span></label></div>
        <div class="row"><span class="rlabel">${i18n('Rule sentence and check')}<br><span class="bindcaption">${i18n('The automation editor shows the rule in one sentence and a button to check it without saving or running anything. Off: neither is shown. Kept on this screen only.')}</span></span>
          <label class="sw"><input type="checkbox" id="st-rb-preview" ${rbPreviewOn() ? 'checked' : ''}> <span>${i18n('On')}</span></label></div>
      </section>
      <section id="st-scenesbar">
        <div class="row"><span class="rlabel">${i18n('Scene buttons on Favourites')}<br><span class="bindcaption">${i18n('A row of buttons, one for each scene made in Settings -> Scenes. Kept on this screen only.')}</span></span>
          <label class="sw"><input type="checkbox" id="st-scene-bar" ${sceneBarOn() ? 'checked' : ''}> <span>${i18n('On')}</span></label></div>
        <div class="row"><span class="rlabel">${i18n('All lights off in a room')}<br><span class="bindcaption">${i18n('A button in the header of a room that has lights. Kept on this screen only.')}</span></span>
          <label class="sw"><input type="checkbox" id="st-room-alloff" ${allOffOn() ? 'checked' : ''}> <span>${i18n('On')}</span></label></div>
        <div class="row"><span class="rlabel">${i18n('Wall panel mode')}<br><span class="bindcaption">${i18n('This screen shows only the scenes and All lights off as big buttons: no tabs, no Settings. A button on the screen brings the full dashboard back. Kept on this screen only.')}</span></span>
          <label class="sw"><input type="checkbox" id="st-wall" ${wallOn() ? 'checked' : ''}> <span>${i18n('On')}</span></label></div>
      </section>
      <section id="st-guests">
        <div class="row"><span class="rlabel">${i18n('Take entry requests')}<br><span class="bindcaption" id="st-guest-acc-note">${i18n('Off: the guest page says the house takes none, and nobody is notified.')}</span></span>
          <label class="sw"><input type="checkbox" id="st-guest-acc"> <span>${i18n('On')}</span></label></div>
        <h3>${i18n('Waiting to come in')}</h3>
        <div class="bindcaption" style="margin-bottom:8px">${i18n('A browser without the front door\'s login asks to come in (/guest). Allow it only when its code is the one you were told.')}</div>
        <div id="st-guest-wait"></div>
        <h3>${i18n('Guests')}</h3><div id="st-guest-keys"></div>
      </section>`,
    houselang: `<section>
        <div class="row" id="st-house-row"><span class="rlabel">${i18n('House language')}<br><span class="bindcaption">${i18n('Voice answers, clocks and panels speak it; a screen with no language of its own shows it too (This screen -> Language).')}</span></span><span class="enum" id="st-house-lang"></span></div>
        <div class="bindcaption" id="st-house-out"></div>
      </section>`,
    lang: `<section>
        <div class="row"><span class="rlabel">${i18n('Dashboard language')}<br><span class="bindcaption">${i18n(namesFollow() ? 'This screen only. The words of the dashboard and the names of this flat change; a name a guest typed stays.' : 'This screen only. Only the dashboard\'s own words change; the names you gave devices and rooms stay.')}</span></span><span class="enum" id="st-lang">${langs}</span></div>
      </section>`,
    restart: `<section>
        <div class="row"><span class="rlabel">${i18n('Full restart')}<br><span class="bindcaption">${i18n('Every service of the house is made anew, about a minute without the house. For when something stays stuck after a network drop: Zigbee does not come back, devices do not answer. The page reloads by itself.')}</span></span>
          <button class="dlg-btn" id="st-restart">${i18n('Restart the house')}</button></div><div id="st-restart-out"></div>
      </section>`,
    backups: `<section><div class="bindcaption" style="margin-bottom:8px">${i18n('Back up now makes one at once. Download keeps a copy on another disk too.')}</div><div id="st-backups"></div></section>`,
    plugins: `<section><h3 id="st-h-plugins">${i18n('Plug-ins')}</h3><div class="bindcaption" style="margin-bottom:8px">${i18n('Tick what should run, then Apply (the dashboard restarts). Each plug-in\'s keys are on its own page.')}</div>
        <div id="st-helper"></div>
      </section>
      <section><h3 id="st-h-update">${i18n('Update')}</h3><div class="bindcaption" style="margin-bottom:8px">${i18n('A new version of Yashome: what it brings and the button to apply it (a backup is made first).')}</div><div id="st-update"></div></section>`,
    health: `<section><div class="bindcaption" style="margin-bottom:8px">${i18n('A green dot means fine. Every row says what it checks; a yellow or red one says what to do.')}</div><div id="st-health"></div></section>
      <section><div class="row"><span class="rlabel">${i18n('Demo host')}<br><span class="bindcaption">${i18n('A computer the house watches too: name or address, :port if not 443. Empty: none.')}</span></span>
        <input class="askin" id="st-demo" style="width:200px" placeholder="demo.example.org"> <button class="dlg-btn" id="st-demo-save">${i18n('Save')}</button></div></section>`,
  };
  if(cur.id === 'devices'){
    if(quiet || !['forgotten', 'names', 'attention'].includes(tab)) stDevices(box, quiet);
    if(quiet || tab === 'names') stNames(box, quiet);
    if(quiet || tab === 'forgotten') stForgotten(box, quiet);
    if(quiet || tab === 'attention') stAttention(box, quiet);
    return;
  }
  if(cur.id === 'scenes'){ stScenes(box, quiet); return; }
  if(cur.id === 'rules'){
    const se = el('section'); se.id = 'st-ruleend'; if(quiet) se.dataset.stab = 'main';
    se.innerHTML = `<div class="row"><span class="rlabel">${i18n('End delay for new rules')}<br><span class="bindcaption">${i18n('What the When it ended block of a new rule starts with. Rules already made keep their own.')}</span></span>
      <span><input class="askin" id="st-rule-end-delay" type="number" min="0" step="any" style="width:90px"> ${i18n('min')}</span></div>`;
    box.append(se); stRuleEnd(se);
    const sc = el('section'); if(quiet) sc.dataset.stab = 'main'; box.append(sc); renderAutomations(sc); return;
  }
  box.innerHTML = bodies[cur.id === 'overview' ? 'health' : cur.id] || '';
  if(cur.id === 'plugins'){                                 // its sections are its tabs: the list, what each is, the update
    const [a, b] = box.querySelectorAll(':scope > section');
    if(a) a.dataset.stab = 'list';
    if(b) b.dataset.stab = 'update';
    if(!quiet) box.querySelectorAll(':scope > section').forEach(sc => { sc.hidden = sc.dataset.stab !== (tab || 'list'); });
  }
  if(cur.id === 'backups') renderBackups(box.querySelector('#st-backups'));
  if(cur.id === 'houselang') renderHouse(box.querySelector('#st-house-lang'), box.querySelector('#st-house-out'));
  if(cur.id === 'restart') box.querySelector('#st-restart').onclick = () => {
    if(confirm(i18n('Restart every service of the house now? About a minute without the house.'))) helperJob('restart', box.querySelector('#st-restart-out'));
  };
  if(cur.id === 'health' || cur.id === 'overview') renderHealth(box.querySelector('#st-health'));
  if(cur.id === 'overview') stDemoHost(box);
  if(cur.id === 'device'){
    const ib = document.getElementById('install-btn'), ir = box.querySelector('#st-install-row'), no = box.querySelector('#st-install-no');
    if(window.matchMedia && matchMedia('(display-mode: standalone)').matches){   // already the installed app: nothing to install
      if(ir) ir.hidden = true;
      if(no){ no.hidden = false; no.querySelector('.rlabel').textContent = i18n('This is the installed app.'); }
    } else
    if(ib && ib.dataset.ready && ir){ ir.hidden = false; if(no) no.hidden = true; box.querySelector('#st-install').onclick = () => ib.click(); }
  }
  const fr = box.querySelector('#st-fav-room');
  if(fr) fr.onchange = () => { localStorage.setItem('fav.room', fr.checked ? '1' : '0'); if(typeof render === 'function') render(); };
  const ss = box.querySelector('#st-start');
  if(ss) ss.onchange = () => { if(ss.value) localStorage.setItem('screen.start', ss.value); else localStorage.removeItem('screen.start'); };
  const fo = box.querySelector('#st-fav-own');
  if(fo) fo.onchange = () => favOwnSwitch(fo.checked);
  const frs = box.querySelector('#st-fav-reset');
  if(frs) frs.onclick = favOwnReset;
  const kdr = box.querySelector('#st-kinds-drop');
  if(kdr) kdr.onchange = () => { localStorage.setItem('nav.kinds.drop', kdr.checked ? '1' : '0'); renderTabs(); };
  const mfl = box.querySelector('#st-modal-fold');
  if(mfl) mfl.onchange = () => localStorage.setItem('modal.fold', mfl.checked ? '1' : '0');
  const sm = box.querySelector('#st-state-marks');
  if(sm) sm.onchange = () => localStorage.setItem('screen.marks', sm.checked ? '1' : '0');
  const vo = box.querySelector('#st-view-only');
  if(vo) vo.onchange = () => { localStorage.setItem('view.only', vo.checked ? '1' : '0'); viewUnlocked = false; applyViewMode(); renderTabs(); if(typeof render === 'function') render(); };
  const rg = box.querySelector('#st-rule-group');
  for(const [sid, key] of [['#st-rb-group', 'rb.group'], ['#st-rb-preview', 'rb.preview'], ['#st-dev-rules-edit', 'dev.rules.edit']]){
    const el = box.querySelector(sid);
    if(el) el.onchange = () => localStorage.setItem(key, el.checked ? '1' : '0');
  }
  if(rg) rg.onchange = () => { localStorage.setItem('rules.group', rg.checked ? '1' : '0'); if(typeof rulesRedraw === 'function') rulesRedraw(); };
  for(const [id, key] of [['#st-scene-bar', 'fav.scenes'], ['#st-room-alloff', 'room.alloff']]){
    const cb = box.querySelector(id);
    if(cb) cb.onchange = () => { localStorage.setItem(key, cb.checked ? '1' : '0'); if(typeof render === 'function') render(); };
  }
  const wl = box.querySelector('#st-wall');
  if(wl) wl.onchange = () => setWallMode(wl.checked);
  if(cur.id === 'plugins') renderHelper(box.querySelector('#st-helper'), box.querySelector('#st-update'));
  if(cur.id === 'device' && !TOKEN){                       // no token of its own, yet signed in: a proxy signs browsers in
    box.querySelector('#st-front').hidden = false;
    ['#st-out-row', '#st-code-row'].forEach(q => { const e = box.querySelector(q); if(e) e.remove(); });
    box.querySelector('#st-front').insertAdjacentHTML('beforeend', `<a class="dlg-btn" href="/logout">${i18n('Log out')}</a>`);
  }
  if(cur.id === 'device' && TOKEN.startsWith('yg_')){      // a guest: until when, and a way out; no codes, no guests
    const until = +localStorage.getItem('hs_guest_until') || 0, row = box.querySelector('#st-out-row');
    if(row) row.querySelector('.rlabel').innerHTML = escapeHtml(until ? i18n('Guest access until {0}', hhmm(until / 1000)) : i18n('Guest access'))
      + `<br><span class="bindcaption">${escapeHtml(i18n('Log out: this browser forgets the sign-in; other screens are not touched.'))}</span>`;
    ['#st-code-row', '#st-guests'].forEach(q => { const e = box.querySelector(q); if(e) e.remove(); });
  }
  if(cur.id === 'device' && box.querySelector('#st-guests')) stGuests(box.querySelector('#st-guests'));
  if(cur.id === 'device' && box.querySelector('#st-signin')) box.querySelector('#st-signin').onclick = async () => {
    const out = box.querySelector('#st-signin-out');
    try {
      const r = await api('/api/signin/start', {method: 'POST'});
      out.innerHTML = `<div style="font-size:32px;letter-spacing:8px;font-weight:700;margin:6px 0">${escapeHtml(r.code)}</div>
        <div class="bindcaption">${escapeHtml(i18n('Works once, for 5 minutes. It gives the device the house access: only for your own devices.'))}</div>`;
    } catch(e){ out.textContent = e.message || e; }
  };
}
// Settings -> This screen -> Sign-in: browsers that asked at /guest, and the guest keys given out
const GUEST_RIGHTS = {no_locks: 'Everything except locks and the gate', view: 'Look only'};
function stGuests(sec){
  const wait = sec.querySelector('#st-guest-wait'), keys = sec.querySelector('#st-guest-keys');
  const acc = sec.querySelector('#st-guest-acc'), accNote = sec.querySelector('#st-guest-acc-note');
  api('/api/guest/settings').then(c => {                     // the switch; a flood's pause says until when
    acc.checked = !!c.accept;
    if(c.accept && c.paused_until * 1000 > Date.now()) accNote.textContent = i18n('Too many requests came: paused until {0}. Switch off and on to take them again.', hhmm(c.paused_until));
  }).catch(() => {});
  acc.onchange = async () => {
    try { await api('/api/guest/settings', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({accept: acc.checked})}); }
    catch(e){ acc.checked = !acc.checked; stToast(e.message || String(e)); }
  };
  let shown = '';
  const draw = async () => {
    if(!sec.isConnected){ clearInterval(timer); return; }
    let d;
    try { d = await api('/api/guest'); } catch(e){ sec.hidden = true; clearInterval(timer); return; }   // a screen that may not list them
    const sig = JSON.stringify([d.pending.map(p => p.id), d.guests.map(g => g.gid)]);
    if(sig === shown){                                       // only the ages move: keep what is picked in the selects
      d.pending.forEach(p => { const a = wait.querySelector(`[data-age="${CSS.escape(p.id)}"]`); if(a) a.textContent = ago(p.age_s); });
      return;
    }
    shown = sig;
    wait.innerHTML = d.pending.length ? d.pending.map(p => `<div class="row" data-req="${escapeHtml(p.id)}">
        <span class="rlabel"><span style="font-size:28px;letter-spacing:6px;font-weight:700">${escapeHtml(p.code)}</span><br>
          <span class="bindcaption">${escapeHtml(p.ua)} \u00b7 ${escapeHtml(p.ip)} \u00b7 <span data-age="${escapeHtml(p.id)}">${ago(p.age_s)}</span></span></span>
        <select class="g-hours" aria-label="${escapeHtml(i18n('For how long'))}">${[1, 2, 8, 24].map(h => `<option value="${h}"${h === 2 ? ' selected' : ''}>${escapeHtml(i18n('{0} h', h))}</option>`).join('')}</select>
        <select class="g-scope" aria-label="${escapeHtml(i18n('Rights'))}">${Object.entries(GUEST_RIGHTS).map(([k, v]) => `<option value="${k}">${escapeHtml(i18n(v))}</option>`).join('')}</select>
        <button class="dlg-btn primary g-allow">${i18n('Allow')}</button> <button class="dlg-btn g-deny">${i18n('Deny')}</button></div>`).join('')
      : `<div class="bindcaption">${i18n('Nobody is waiting.')}</div>`;
    keys.innerHTML = d.guests.length ? d.guests.map(g => `<div class="row" data-gid="${escapeHtml(g.gid)}">
        <span class="rlabel">${escapeHtml(g.ua || g.label)}<br><span class="bindcaption">${escapeHtml(i18n(GUEST_RIGHTS[g.scope] || g.scope))} \u00b7 ${escapeHtml(i18n('until {0}', hhmm(g.expires)))} \u00b7 ${escapeHtml(g.ip)}</span></span>
        <button class="dlg-btn g-revoke">${i18n('Revoke')}</button></div>`).join('')
      : `<div class="bindcaption">${i18n('No guest has a key now.')}</div>`;
    if(d.locked_out && d.locked_out.length) keys.insertAdjacentHTML('beforeend', `<div class="bindcaption" style="margin-top:8px">${escapeHtml(i18n('A guest never uses: {0}', d.locked_out.join(', ')))}</div>`);
    const act = async (path, opts) => { try { await api(path, opts); } catch(e){ stToast(e.message || String(e)); } shown = ''; draw(); };
    wait.querySelectorAll('[data-req]').forEach(row => {
      const id = encodeURIComponent(row.dataset.req);
      row.querySelector('.g-allow').onclick = () => act(`/api/guest/${id}/allow`, {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({hours: +row.querySelector('.g-hours').value, scope: row.querySelector('.g-scope').value})});
      row.querySelector('.g-deny').onclick = () => act(`/api/guest/${id}/deny`, {method: 'POST'});
    });
    keys.querySelectorAll('[data-gid]').forEach(row => {
      row.querySelector('.g-revoke').onclick = () => act(`/api/guest/keys/${encodeURIComponent(row.dataset.gid)}`, {method: 'DELETE'});
    });
  };
  const ago = s => s < 60 ? i18n('just now') : i18n('{0} min ago', Math.floor(s / 60));
  const timer = setInterval(draw, 3000);
  draw();
}
// a browser asks at /guest: every screen with the house token hears it on the live link (_meta.guest)
const _guestSeen = new Set();
function guestNotice(list){
  if(APP_PAGE || !Array.isArray(list) || TOKEN.startsWith('yg_')) return;
  for(const g of list){
    if(_guestSeen.has(g.id)) continue;
    _guestSeen.add(g.id);
    const box = toastBox(), t = el('div', 'toast guest'), open = el('button', 'dlg-btn primary');
    t.append(document.createTextNode(i18n('A browser asks to come in: code {0}', g.code)));
    open.textContent = i18n('Open');
    open.onclick = () => { t.remove(); openSettings('device'); };
    t.append(open); box.append(t);
    setTimeout(() => t.remove(), 60000);
  }
}
function stShow(page, tab){
  let root = document.getElementById('stx');
  if(!root){
    root = el('div'); root.id = 'stx'; root.hidden = true;
    root.innerHTML = `<aside class="stx-menu"><div class="stx-mhead"><h2>${escapeHtml(i18n('Settings'))}</h2><button class="dlg-btn stx-x">${escapeHtml(i18n('Close'))}</button></div><div class="stx-sbox">${icon('search', 16)}<input class="stx-q pillfield" type="search" autocomplete="off"
        placeholder="${escapeHtml(i18n('Search settings'))}" aria-label="${escapeHtml(i18n('Search settings'))}"></div><nav class="stx-nav"></nav></aside>
      <main class="stx-page"><div class="stx-top"><button class="dlg-btn stx-back" aria-label="${escapeHtml(i18n('Settings'))}">${icon('back', 18)}</button>
        <div class="stx-tt"><h2></h2><div class="sub"></div></div><button class="dlg-btn stx-close">${escapeHtml(i18n('Close'))}</button></div>
        <div class="stx-tabs stx-sects" role="tablist"></div><div class="stx-tabs stx-own" role="tablist"></div><div class="stx-body"></div></main>`;
    document.body.append(root);
    root.querySelector('.stx-x').onclick = stClose;
    root.querySelector('.stx-close').onclick = stClose;
    root.querySelector('.stx-back').onclick = () => { if(stLeave()) openSettings(); };
    const q = root.querySelector('.stx-q');
    q.oninput = () => { root.querySelector('.stx-nav').innerHTML = stMenu(q.value); stWireMenu(); if(q.value.trim().length >= 2) stIndex(); };
    q.onkeydown = e => { if(e.key === 'Enter'){ const f = root.querySelector('.stx-nav [data-pg]'); if(f) f.click(); } };
    root.addEventListener('keydown', e => { if(e.key === 'Escape' && !document.getElementById('bd').classList.contains('show')) stClose(); });
    const body = root.querySelector('.stx-body');
    body.addEventListener('input', e => { if(e.target.matches('input[type=text], input[type=number], input[type=password], input:not([type]), textarea') && !e.target.closest('[data-autosave]')) ST.dirty = true; });     // data-autosave: it saves on change itself
    body.addEventListener('click', e => { const b = e.target.closest('button'); if(b && /save|apply|ok|\u0441\u043e\u0445\u0440\u0430\u043d/i.test(b.textContent)) ST.dirty = false; });   // i18n: Save in Russian too
  }
  if(openModalId) closeModal();
  helpPopClose();
  const pages = ST_PAGES();
  page = ST_ALIAS[page] || page;
  if(!page && !stPhone()) page = (pages.find(p => p.id === 'overview' && stHere(p)) || pages.find(p => stHere(p)) || {id: 'lang'}).id;
  const cur = pages.find(p => p.id === page) || (page ? pages.find(p => p.id === 'lang') : null);
  root.hidden = false; document.body.classList.add('stx-open');
  root.classList.toggle('stx-pageview', !!cur && !!page);
  ST.back = location.hash;
  const sameP = ST.page === (cur && cur.id);
  ST.page = cur ? cur.id : ''; ST.tab = cur ? (cur.tabs.find(t => t.id === tab) || cur.tabs[0]).id : '';
  root.querySelector('.stx-nav').innerHTML = stMenu(root.querySelector('.stx-q').value); stWireMenu();
  if(!cur) return;
  const grp = ST_GROUPS.find(g => g[0] === cur.group) || [], sibs = pages.filter(p => p.group === cur.group);
  root.querySelector('.stx-top h2').textContent = i18n(grp[1] || cur.title);
  root.querySelector('.stx-top .sub').textContent = i18n(stHere(cur) ? cur.expl : 'Not available here');
  const sects = root.querySelector('.stx-sects');           // the group's subjects, as the tabs of the page
  sects.innerHTML = sibs.length > 1 ? sibs.map(p => `<button class="stx-tab stx-stab${p.id === cur.id ? ' on' : ''}${stHere(p) ? '' : ' off'}" role="tab" aria-selected="${p.id === cur.id}" data-pg="${escapeHtml(p.id)}">${escapeHtml(i18n(p.title))}</button>`).join('') : '';
  sects.hidden = sibs.length < 2;
  sects.querySelectorAll('[data-pg]').forEach(b => b.onclick = () => openSettings(b.dataset.pg));
  const on = sects.querySelector('.on'); if(on) on.scrollIntoView({block: 'nearest', inline: 'nearest'});
  const tabs = root.querySelector('.stx-own');
  tabs.innerHTML = cur.tabs.length > 1 ? cur.tabs.map(t => `<button class="stx-tab${t.id === ST.tab ? ' on' : ''}${t.core || stOk(t.needs) ? '' : ' off'}" role="tab" aria-selected="${t.id === ST.tab}" data-t="${escapeHtml(t.id)}">${escapeHtml(i18n(t.title))}</button>`).join('') : '';
  tabs.hidden = cur.tabs.length < 2;
  tabs.querySelectorAll('[data-t]').forEach(b => b.onclick = () => openSettings(cur.id, b.dataset.t));
  tabs.classList.toggle('stx-under', sibs.length > 1);       // below the subjects: smaller, as chips
  if(cur.id === 'devices' && ST.tab !== 'attention' && stOk(ST_ATTN_NEEDS)) Home.api('/api/devices/attention').then(stAttnCount, () => {});   // its tab draws it itself
  const body = root.querySelector('.stx-body');
  if(sameP && cur.id === 'plugins'){                        // a tab of a page drawn already: its section only
    body.querySelectorAll(':scope > section').forEach(sc => { sc.hidden = sc.dataset.stab !== ST.tab; });
  } else {
    body.innerHTML = ''; body.scrollTop = 0; ST.dirty = false;
    if(stHere(cur)) stRenderBody(cur, body, ST.tab);
  }
  if(ST.find){                                             // a search hit: its row, lit
    const want = ST.find; ST.find = '';
    setTimeout(() => {
      const r = [...body.querySelectorAll('.rlabel, h3')].find(e => (e.textContent || '').trim().startsWith(want));
      const row = r && (r.closest('.row') || r);
      if(row){ row.scrollIntoView({block: 'center'}); row.classList.add('stx-hit'); setTimeout(() => row.classList.remove('stx-hit'), 2400); }
    }, 400);
  }
}

// Settings -> General: the house language (core /api/house); a screen with no language of its own follows it at once;
async function renderHouse(box, out){
  let h;
  try { h = await api('/api/house'); } catch(e){ out.textContent = e.message || e; return; }
  box.innerHTML = h.langs.map(k => `<button class="dlg-btn ${h.lang === k ? 'primary' : ''}" data-l="${escapeHtml(k)}">${escapeHtml((I18N_NAMES || {})[k] || k)}</button>`).join(' ');
  box.querySelectorAll('[data-l]').forEach(b => b.onclick = async () => {
    try { await api('/api/house', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({lang: b.dataset.l})}); }
    catch(e){ out.textContent = e.message || e; return; }
    if(!localStorage.getItem('lang') && b.dataset.l !== I18N_LANG){ location.reload(); return; }
    renderHouse(box, out);
    stToast(i18n('Saved'));
  });
}

// Settings -> Plug-ins and Update through the helper (helper/helper.py): switch plug-ins, their keys,
// apply (make update), update from git with a backup first, roll back. Without it: how to do it by hand.
// what each plug-in is: PLUGIN title and description (GET /api/plugins; of one that is off or failed: its about)
const stPluginInfo = id => HomePlugins.list.find(x => x.id === id) || (HomePlugins.about || {})[id] || {};
async function renderHelper(box, upd){
  if(!box) return;
  const all = [...new Set(HomePlugins.list.map(p => p.id).concat(HomePlugins.failed.map(f => f.id), HomePlugins.off))];
  const r = await fetch('/api/helper/state', {headers: authHeaders()}).catch(() => null);
  if(!r || !r.ok){
    const why = r ? ((await r.json().catch(() => ({}))).detail || r.status) : '';
    const more = t => `<details class="stx-more"><summary>${escapeHtml(i18n('More'))}</summary><div class="bindcaption">${escapeHtml(i18n(t))}</div></details>`;
    box.innerHTML = `<div class="bindcaption">${escapeHtml(i18n('The house helper switches plug-ins on and off; it does not answer now, so the list is shown only.'))}</div>
      ${why ? `<div class="bindcaption">${escapeHtml(String(why))}</div>` : ''}${more('Which plug-ins run: PLUGINS in .env (comma separated names), then make update (docs/plugins.md).')}`;
    all.forEach(id => box.append(stPluginRow(id)));
    if(upd) upd.innerHTML = `<div class="bindcaption">${escapeHtml(i18n('The house helper installs updates; it does not answer now, so this house is not updated from here.'))}</div>${more('On the host: git pull, then make update.')}`;
    return;
  }
  const st = await r.json();
  const post = (u, b) => api(u, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)});
  box.innerHTML = st.plugins_all ? `<div class="bindcaption">${escapeHtml(i18n('Every plug-in runs (set so on the host): they are not picked here.'))}</div>` : '';
  for(const p of st.plugins){
    const note = p.required || p.requires_on ? `<span style="color:var(--dim)"> (${escapeHtml(i18n(p.required ? 'always on' : 'needed by another'))})</span>` : '';
    const row = stPluginRow(p.name, `<input type="checkbox" class="hl-on" value="${escapeHtml(p.name)}" ${p.on ? 'checked' : ''}
      ${p.required || p.requires_on || st.plugins_all ? 'disabled' : ''} style="margin-right:6px">`);
    if(note) row.querySelector('.rlabel').insertAdjacentHTML('beforeend', note);
    box.append(row);
  }
  all.filter(id => !st.plugins.some(p => p.name === id)).forEach(id => box.append(stPluginRow(id)));    // another folder's, no switch here
  box.insertAdjacentHTML('beforeend', `<div class="row"><button class="dlg-btn primary" id="hl-apply">${escapeHtml(i18n('Apply'))}</button></div>
    <div class="bindcaption" id="hl-out"></div>`);
  const out = box.querySelector('#hl-out');
  box.querySelectorAll('.hl-on').forEach(c => c.onchange = async () => {
    const names = [...box.querySelectorAll('.hl-on:checked:not(:disabled)')].map(x => x.value);
    try { await post('/api/helper/plugins', {on: names}); out.textContent = i18n('Saved; Apply to start it.'); }
    catch(e){ out.textContent = e.message || e; c.checked = !c.checked; }
  });
  box.querySelector('#hl-apply').onclick = () => helperJob('apply', out);
  if(!upd) return;
  const g = st.git || {};
  const news = stNews(g.changelog);
  const tech = [['Branch', g.branch], ['Commit', String(g.commit || '').slice(0, 7)]].filter(x => x[1])
    .map(([k, v]) => `<div class="row"><span class="rlabel">${escapeHtml(i18n(k))}</span><span class="rval">${escapeHtml(v)}</span></div>`).join('')
    + ((g.incoming || []).length ? `<pre style="white-space:pre-wrap;max-height:200px;overflow:auto;font-size:12px">${escapeHtml(g.incoming.join('\n'))}</pre>` : '');
  upd.innerHTML = `<div class="row"><span class="rlabel">${escapeHtml(i18n('Version'))}</span>
      <span class="rval">${escapeHtml(g.tag || i18n('not known'))}</span></div>
    ${g.fetch_error ? `<div class="bindcaption" data-up="failed" style="color:var(--bad)">${escapeHtml(i18n('Could not check for updates: {0}', i18n(g.fetch_reason || 'git could not reach the repository')))}</div>
      <details><summary class="bindcaption" style="cursor:pointer">${escapeHtml(i18n('More'))}</summary><pre style="white-space:pre-wrap;font-size:12px">${escapeHtml(g.fetch_error)}</pre></details>`
      : `<div class="bindcaption" data-up="checked">${escapeHtml(g.behind ? i18n('An update is available.') + (news.length ? ' ' + i18n('What is new:') : '') : i18n('Up to date.'))}</div>`}
    ${g.behind && news.length ? `<ul class="stx-news">${news.map(t => `<li>${escapeHtml(t)}</li>`).join('')}</ul>` : ''}
    <div class="row" style="gap:8px">
      <button class="dlg-btn primary" id="up-go" ${g.behind && !g.dirty && !g.worktree ? '' : 'disabled'}>${escapeHtml(i18n('Update (a backup first)'))}</button>
      <button class="dlg-btn" id="up-back" ${st.previous && !g.worktree ? '' : 'disabled'}>${escapeHtml(i18n('Roll back'))}</button></div>
    ${g.dirty ? `<div class="bindcaption">${escapeHtml(i18n('This copy of the house was changed by hand: it is updated by hand too.'))}</div>` : ''}
    <div class="bindcaption">${escapeHtml(i18n('Roll back returns to the version before the last update; your settings stay as they are (a backup brings those back).'))}</div>
    <div class="bindcaption" id="up-out"></div>${advancedHTML(tech)}`;
  const uo = upd.querySelector('#up-out');
  upd.querySelector('#up-go').onclick = () => helperJob('update', uo);
  upd.querySelector('#up-back').onclick = () => helperJob('rollback', uo);
  if(st.job && st.job.state === 'running') helperWatch(uo);
}
async function helperJob(kind, out){
  try {
    await api('/api/helper/jobs', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({kind})});
    helperWatch(out);
  } catch(e){ out.textContent = e.message || e; }
}
// what an update brings: the CHANGELOG lines it adds, one item per "- " line (its wrapped lines joined), at most 12
function stNews(lines){
  const out = [];
  for(const ln of lines || []){
    if(/^\s*[-*] /.test(ln)) out.push(ln.replace(/^\s*[-*] /, '').trim());
    else if(out.length && /^\s+\S/.test(ln)) out[out.length - 1] += ' ' + ln.trim();
  }
  return out.slice(0, 12);
}
// the job restarts the dashboard itself: polls ride over that gap, then the page reloads
const STX_JOB = {running: '{0}: working\u2026', done: '{0}: done', error: '{0}: did not work, look at its log under Advanced'};
const STX_JOB_KIND = {update: 'Update', rollback: 'Roll back', apply: 'Apply', restart: 'Restart', restore: 'Restore'};
async function helperWatch(out){
  let fails = 0;
  for(;;){
    await new Promise(res => setTimeout(res, 3000));
    let j;
    try { j = (await api('/api/helper/jobs/current')).job; fails = 0; }
    catch(e){ if(++fails > 60){ out.textContent = i18n('The dashboard did not come back: check on the host.'); return; } continue; }
    if(!j) return;
    const keep = out.querySelector('details.adv'), open = keep && keep.open;      // the log stays open while it is read
    out.innerHTML = `<div>${escapeHtml(i18n(STX_JOB[j.state] || j.state, i18n(STX_JOB_KIND[j.kind] || j.kind)))}</div>
      ${advancedHTML(`<pre style="white-space:pre-wrap;max-height:200px;overflow:auto">${escapeHtml((j.log || []).slice(-20).join('\n'))}</pre>`)}`;
    if(open) out.querySelector('details.adv').open = true;
    if(j.state !== 'running'){ if(j.state === 'done') setTimeout(() => location.reload(), 3000); return; }
  }
}

// Settings -> Health: every check of the core and the plug-ins in plain words, worst first, a fix per row
const HEALTH_COLOR = {ok: 'var(--ok)', warn: 'var(--on)', bad: 'var(--bad)'};
// what a health row checks and what to do when it is red, by the row's id (a prefix before ":" or "-"):
// [what it checks, what to do in words, the settings page that does it, a command for whoever runs the computer (under More)]
const HEALTH_HELP = {
  broker: ['the message hub every device talks through', 'Restart the house. If it stays red, the house\'s computer needs a look.', 'restart', 'docker compose ps'],
  clock: ['the computer\'s time and time zone; schedules depend on them', 'Set the right time and time zone on the house\'s computer.'],
  disk: ['free space on the computer\'s disk', 'Free some space: delete old backups or files you do not need.', 'backups', 'docker image prune'],
  backup: ['the age of the last nightly backup', 'Make a backup now. If the nightly one keeps failing, the house log says why.', 'backups'],
  build: ['the server that builds the firmware of panels and the apps', 'Check the build server on its page.', 'computers'],
  family: ['the link to the Yash! phones: messages and who is home', 'Restart the house. If it stays red, check the Family page.', 'restart', 'docker compose logs family-bridge'],
  'panels-discover': ['the helper that finds new panels on the network', 'Restart the house.', 'restart'],
  'panel-front': ['the launcher keeps the panel in front of other apps'],      // these two rows say what to do themselves
  'panel-heap': ['a panel sends its free memory every 10 seconds'],
  panel: ['this panel reports every few minutes while it is on', 'Check that the tablet is on and the panel app is open.'],
  presence: ['the helper on the computer that sees the phones on the Wi-Fi', 'Restart the house\'s computer. If it stays red, the helper there needs a look.', '', 'systemctl status phone-presence'],
  provision: ['rescue of ESP devices that lost the Wi-Fi', 'Nothing to do unless you want it: it is optional.'],
  switchbot: ['the Bluetooth bridge to the lock', 'Check that the computer near the door is on.', '', 'systemctl status switchbot-lock@<id>'],
  weather: ['the weather feed for panels and rules', 'Check the place on the Weather page and the internet.', 'weather'],
  zigbee: ['the Zigbee network and its stick', 'Check that the Zigbee stick is plugged in, then restart the house.', 'restart', 'docker compose logs zigbee2mqtt'],
  schedules: ['timed rules that fired while their device was away', 'Check that the device is on and that the rule\'s time is right.', 'rules'],
  plugin: ['a plug-in that failed to load', 'Restart the house. If it stays red, the house log says why.', 'restart'],
  containers: ['every service of the house runs and is on the house network', 'Restart the house: every service is made again with its network.', 'restart', 'docker compose ps'],
  demo: ['the demo computer answers on the network', 'Check that the demo computer is on and that its address on Overview is right.'],
  settings: ['the house\'s settings file', 'Restore the last good backup.', 'backups'],
};
const HEALTH_ACT = {restart: 'Restart the house', backups: 'Open Backups', computers: 'Open Computers and servers', weather: 'Open Weather', rules: 'Open the rules'};
function healthHelp(rid){
  const key = Object.keys(HEALTH_HELP).find(k => rid === k || rid.startsWith(k + ':') || rid.startsWith(k + '-'));
  return key ? HEALTH_HELP[key] : null;
}
async function renderHealth(box){
  if(!box) return;
  box.innerHTML = `<div class="bindcaption">${escapeHtml(i18n('Checking\u2026'))}</div>`;
  const r = await fetch('/api/health/report', {headers: authHeaders()}).catch(() => null);
  if(r && r.status === 403){ box.closest('section').remove(); return; }    // a phone's or a panel's token
  if(!r || !r.ok){ box.innerHTML = `<div class="bindcaption">${escapeHtml(i18n(r && r.status === 401 ? 'Signed out.' : 'No answer from the house.'))}</div>`; return; }
  const h = await r.json();
  const t = (s, args) => s ? i18n(s, ...(args || [])) : '';
  box.innerHTML = h.rows.map(r => `<div class="row" style="flex-wrap:wrap">
      <span class="rlabel"><span style="color:${HEALTH_COLOR[r.state]}">\u25cf</span> ${escapeHtml(t(r.title, r.args))}</span>
      <span class="rval">${escapeHtml(r.state === 'ok' && !r.detail ? i18n('fine') : t(r.detail, r.args))}</span>
      ${(() => { const hh = healthHelp(r.id || ''); const parts = [];
          const bad = r.state !== 'ok';
          if(hh && bad) parts.push(i18n('checks') + ': ' + i18n(hh[0]));     // a fine row needs no explaining
          if(r.fix) parts.push(t(r.fix, r.args)); else if(hh && bad) parts.push(i18n('what to do') + ': ' + i18n(hh[1]));
          const btn = (to, words) => ` <button class="dlg-btn" data-hlink="${escapeHtml(to)}" style="padding:2px 10px;font-size:12px;margin-left:6px">${escapeHtml(i18n(words))}</button>`;
          const go = r.link ? btn(r.link, HEALTH_ACT[r.link.split('/')[0]] || 'Open') : hh && hh[2] && bad ? btn(hh[2], HEALTH_ACT[hh[2]] || 'Open') : '';
          return parts.length || go ? `<div class="bindcaption" style="flex-basis:100%">${escapeHtml(parts.join(' \u00b7 '))}${go}</div>` : ''; })()}
      ${(() => { const hh = healthHelp(r.id || ''), cmd = r.cmd || (hh && r.state !== 'ok' && hh[3]) || '';      // commands: only folded, for whoever runs the computer
          return cmd ? `<details style="flex-basis:100%"><summary class="bindcaption" style="cursor:pointer">${escapeHtml(i18n('More'))}</summary><code style="white-space:pre-wrap;font-size:12px">${escapeHtml(cmd.replace(/\{(\d+)\}/g, (m, i) => (r.args || [])[i] ?? m))}</code></details>` : ''; })()}</div>`).join('')
    + `<div class="row"><button class="dlg-btn" id="hl-again">${escapeHtml(i18n('Check again'))}</button></div>`;
  box.querySelector('#hl-again').onclick = () => renderHealth(box);
  box.querySelectorAll('[data-hlink]').forEach(b => b.onclick = () => openSettings(...b.dataset.hlink.split('/')));
}
// the header's Health button (the watchdog plug-in) is the one sign that something needs a look: the gear has none of its own

// Settings -> Overview: the demo host the health page watches (settings "house"), saved at once
// Settings -> Rules: the delay the When it ended block of a new rule starts with (minutes here, seconds in the house)
function stRuleEnd(box){
  const inp = box.querySelector('#st-rule-end-delay');
  if(!inp) return;
  api('/api/house').then(h => { inp.value = +((h.rule_end_delay_s || 0) / 60).toFixed(3); }).catch(() => {});
  inp.onchange = async () => {
    const v = Math.round(+(inp.value || 0) * 60);
    try { await api('/api/house', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({rule_end_delay_s: v})}); RB_END_DELAY = v; }
    catch(e){ alert(i18n('Error: ') + (e.message || String(e))); }
  };
}
async function stDemoHost(box){
  const inp = box.querySelector('#st-demo'), save = box.querySelector('#st-demo-save');
  if(!inp) return;
  api('/api/house').then(h => { inp.value = h.demo_host || ''; }).catch(() => {});
  save.onclick = async () => {
    try { await api('/api/house', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({demo_host: inp.value.trim()})}); }
    catch(e){ stToast(e.message || String(e)); return; }
    stToast(i18n('Saved')); renderHealth(box.querySelector('#st-health'));
  };
}
// Settings -> Backups: one every night (the backend), here its age, "back up now" and the downloads
async function renderBackups(box){
  if(!box) return;
  let b;
  try { b = await api('/api/backups'); }
  catch(e){ box.innerHTML = `<div class="bindcaption">${escapeHtml(e.message || String(e))}</div>`; return; }
  const day = 86400, age = b.age_s;
  const when = age == null ? i18n('never') : agoText(age);
  const bad = age == null || age > 2 * day || b.error;
  box.innerHTML = `
    <div class="row"><span class="rlabel">${i18n('Last backup')}</span>
      <span class="rval" style="${bad ? 'color:var(--bad)' : ''}">${escapeHtml(when)}</span>
      <button class="dlg-btn" id="bk-now">${i18n('Back up now')}</button></div>
    ${b.error ? `<div class="bindcaption" style="color:var(--bad)">${escapeHtml(b.error)}</div>` : ''}
    ${(b.warnings || []).map(w => `<div class="bindcaption" style="color:var(--bad)">${escapeHtml(w)}</div>`).join('')}
    ${b.items.slice(0, 5).map(x => `<div class="row" style="flex-wrap:wrap;gap:6px"><span class="rlabel">${escapeHtml(fmtWhen(x.ts * 1000))}</span>
      <span class="rval">${Math.max(1, Math.round(x.size / 1024))} KB</span>
      <button class="dlg-btn" data-bk="${escapeHtml(x.name)}">${i18n('Download')}</button>
      <button class="dlg-btn" data-restore="${escapeHtml(x.name)}">${i18n('Restore')}</button></div>`).join('')}
    <div class="row" style="gap:6px"><button class="dlg-btn" id="bk-file">${i18n('Restore from a file')}</button>
      <input type="file" id="bk-pick" accept=".gz,.tgz,application/gzip" hidden></div>
    <div class="bindcaption" id="bk-out"></div>
    <div class="row"><span class="rlabel">${i18n('Nightly backup')}<br><span class="bindcaption">${escapeHtml(b.nightly ? i18n('Every night at {0}, {1} copies kept on this computer.', b.at, b.keep)
      : i18n('No nightly backup is set up: make one now and then with Back up now.'))}</span></span>
      <label class="sw"><input type="checkbox" id="bk-on" ${b.nightly ? 'checked' : ''}> <span>${i18n('On')}</span></label>
      <input type="time" class="askin" id="bk-at" aria-label="${escapeHtml(i18n('Backup time'))}" value="${escapeHtml(b.nightly ? String(b.at).padStart(5, '0') : '03:30')}" ${b.nightly ? '' : 'disabled'}></div>
    <div class="bindcaption">${escapeHtml(i18n('A backup holds the house settings, its passwords, the Zigbee network and your own plug-ins; not the logs.'))}</div>`;
  box.querySelector('#bk-now').onclick = async ev => {
    ev.target.disabled = true;
    try { await api('/api/backups', {method: 'POST'}); } catch(e){ alert(e.message || e); }
    renderBackups(box);
  };
  const out = box.querySelector('#bk-out'), on = box.querySelector('#bk-on'), at = box.querySelector('#bk-at');
  const saveAt = async () => {                              // the nightly loop takes the new time at once
    at.disabled = !on.checked;
    if(on.checked && !at.value) return;
    try { await api('/api/house', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({backup_at: on.checked ? at.value : 'off'})}); }
    catch(e){ out.textContent = e.message || String(e); return; }
    stToast(i18n('Saved')); renderBackups(box);
  };
  on.onchange = saveAt; at.onchange = saveAt;
  const restore = async name => {
    const ok = await askConfirm(i18n('Restore the house from {0}? The house stops for a minute; what is there now is backed up first and kept aside, nothing is deleted.', name), i18n('Restore'));
    if(!ok) return;
    out.textContent = i18n('Restoring\u2026');
    try {
      await api('/api/helper/jobs', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({kind: 'restore', file: name})});
      helperWatch(out);
    } catch(e){ out.textContent = i18n('Could not restore: {0}', e.message || e); }
  };
  box.querySelectorAll('[data-restore]').forEach(btn => btn.onclick = () => restore(btn.dataset.restore));
  const pick = box.querySelector('#bk-pick');
  box.querySelector('#bk-file').onclick = () => pick.click();
  pick.onchange = async () => {
    const f = pick.files[0]; if(!f) return;
    out.textContent = i18n('Uploading\u2026');
    try {
      const r = await api('/api/backups/upload', {method: 'POST', headers: {'Content-Type': 'application/gzip'}, body: f});
      out.textContent = '';
      await restore(r.name);
      if(!out.textContent) renderBackups(box);
    } catch(e){ out.textContent = i18n('Could not read the file: {0}', e.message || e); }
  };
  box.querySelectorAll('[data-bk]').forEach(btn => btn.onclick = async () => {
    const r = await fetch('/api/backups/' + encodeURIComponent(btn.dataset.bk), {headers: authHeaders()});
    if(!r.ok){ alert(r.status); return; }
    const a = document.createElement('a');
    a.href = URL.createObjectURL(await r.blob());
    a.download = btn.dataset.bk;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
  });
}

