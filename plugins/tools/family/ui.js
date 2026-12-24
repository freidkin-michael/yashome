// Family phones (Yash! app): pair by one QR, see who is connected, ring or revoke a phone.
(function () {
const MID = '__family__';
const esc = Home.escapeHtml;

function when(ms){
  if(!ms) return '\u2014';
  const d = new Date(ms);
  if(Home.when) return Home.when(ms);
  return d.toLocaleDateString(undefined,{day:'2-digit',month:'2-digit'}) + ' ' +
         d.toLocaleTimeString(undefined,{hour:'2-digit',minute:'2-digit'});
}


function open(){ Home.openTab('p:family'); }

// The Family page, opened by the header button: a small header with the add form, then a card per phone
let pageBox = null;
async function renderPage(box){
  pageBox = box;
  await load();
}

let phonesNow = [];
let opts = {pretty_names: true, call_answer: true, app_pages: true};      // Settings -> Family -> App: how the page names people and answers a call

// a person as shown: the stored name (or the id) with a capital and spaces; off in the settings: as stored
function whoName(name, pretty, show){
  const n = String(name || '');
  if(!pretty) return n;
  const t = String(show ? show(n) : n).replace(/[_-]+/g, ' ').trim();
  return t.charAt(0).toUpperCase() + t.slice(1);
}
const who = p => whoName(p.name || p.uid, opts.pretty_names !== false, Home.showName);

// the answer after a call, in words: sent (calling), reached the phone, or no sign yet
function callText(name, state){
  return state === 'reached' ? i18n('The call reached {0}', name)
    : state === 'none' ? i18n('No sign from {0} yet', name) : i18n('Calling {0}', name);
}

function dotOf(p){
  return `<i style="display:inline-block;width:12px;height:12px;border-radius:50%;background:${
    p.home === true ? 'var(--ok,#2e9e5b)' : p.home === false ? 'var(--dim)' : 'transparent'};border:1px solid var(--dim)"
    title="${esc(i18n(p.home === true ? 'at home' : p.home === false ? 'away' : 'not known yet'))}"></i>`;
}


function openPhone(uid){
  const p = phonesNow.find(x => x.uid === uid);
  if(!p) return;
  // what a family needs: home or away, reachable, an update; the push and app details are under Advanced
  const info = [i18n(p.home === true ? 'at home' : p.home === false ? 'away' : 'not known yet'), p.near ? i18n('in {0}', p.near.room) : '',
                p.live ? i18n('reachable now') : i18n('not reachable now'), p.update ? i18n('update available') : ''].filter(Boolean).map(esc).join(' \u00b7 ');
  const more = [p.link ? i18n(p.link) : '', p.ack ? i18n('last ring ack') + ' ' + when(p.ack) : '', p.cloud && !p.token ? i18n('no push token') : '',
                p.app ? i18n('app') + ' ' + p.app : '', p.server ? '' : i18n('only in Firebase: a leftover')].filter(Boolean).map(esc).join(' \u00b7 ');
  Home.openModal(`
    <div class="head"><button class="closebtn" onclick="Home.closeModal()">\u00d7</button>
      <h2>${dotOf(p)} ${esc(who(p))}</h2><div class="sub">${esc(i18n(p.state))}</div></div>
    <div class="body"><section>
      <div class="bindcaption">${info}</div>
      <div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:12px">
      ${p.state==='active' ? `<button data-rights>${i18n('Rights')}</button>
      ${p.server ? `<button data-screen>${i18n('Screen...')}</button>` : ''}
      ${p.server ? `<button data-repair${p.old_app ? ' class="primary"' : ''}>${i18n('New QR')}</button>` : ''}
      ${p.update ? `<button data-update>${i18n('Update app')}</button>` : ''}
      <button data-ring>${i18n('Ring')}</button>
      <button data-stop>${i18n('Stop')}</button>` : ''}
      <button data-rename>${i18n('Rename')}</button>
      ${Home.btnDelete(i18n('Delete'), {'data-revoke': true})}</div>
      ${p.server ? `<div class="row" style="margin-top:12px"><span class="rlabel">${esc(i18n('Also at home when'))}<br><span class="bindcaption">${
        esc(i18n('its Wi-Fi presence device says so (a phone of the cloud has no live link)'))}</span></span>
        <select data-presence><option value="">${esc(i18n('no device'))}</option></select></div>` : ''}
      ${p.server && p.prefs ? prefsHtml(p.prefs) : ''}
      <div data-logs class="bindcaption" style="margin-top:12px"></div>
      ${more ? `<details style="margin-top:12px"><summary>${esc(i18n('Advanced'))}</summary><div class="bindcaption">${more}</div></details>` : ''}
    </section></div>`, MID + 'phone');
  const md = document.getElementById('md');
  const on = (sel, fn) => { const b = md.querySelector(sel); if(b) b.onclick = () => fn(b); };
  on('[data-rights]', () => openRights(uid));
  on('[data-screen]', () => openScreen(uid));
  wirePrefs(md, p);
  on('[data-rename]', () => renamePhone(uid));
  showLogs(md.querySelector('[data-logs]'), p);
  const sel = md.querySelector('[data-presence]');
  if(sel){
    Home.api('/api/family/presence/devices').then(list => {
      sel.innerHTML += list.map(d => `<option value="${esc(d.id)}"${d.id === p.presence ? ' selected' : ''}>${esc(d.name)}</option>`).join('');
      if(p.presence && !list.some(d => d.id === p.presence)) sel.innerHTML += `<option value="${esc(p.presence)}" selected>${esc(p.presence)}</option>`;
    }).catch(() => {});
    sel.onchange = async () => {
      try { await Home.api(`/api/family/${encodeURIComponent(uid)}/presence`, {method: 'PUT', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({device: sel.value})}); p.presence = sel.value; Home.toast(i18n('Saved')); }
      catch(e){ Home.toast(e.message || String(e)); }
    };
  }
  on('[data-repair]', () => {
    if(confirm(i18n('A new QR for this phone? Its current link stops working at once; its rights stay.') + '\n' + (p.name || uid))) pair(uid);
  });
  on('[data-update]', b => act('/api/family/update', uid, b));
  on('[data-ring]', b => callPhone(uid, b));
  on('[data-stop]', b => act('/api/family/stop', uid, b));
  on('[data-revoke]', b => {
    if(confirm(i18n('Delete this phone? Its token, its widgets and the rules that ring it go; it can be paired again.') + '\n' + (p.name || uid)))
      act('/api/family/revoke', uid, b).then(() => Home.closeModal());
  });
}

// The app's settings that the house keeps for the phone: each acts at once, the app applies it when it hears of it
const APP_LANGS = [['', "The phone's own"], ['en', 'English'], ['ru', 'Russian']];
function prefsHtml(pr){
  const own = k => pr[k] == null ? ' ' + i18n('Not set here: the phone keeps its own.') : '';
  const sw = (k, label, hint) => `<div class="row"><span class="rlabel">${esc(i18n(label))}<br><span class="bindcaption">${esc(i18n(hint) + own(k))}</span></span>
      <label class="sw"><input type="checkbox" data-pref="${k}"${pr[k] ? ' checked' : ''}> <span>${esc(i18n('On'))}</span></label></div>`;
  return `<details data-prefs style="margin-top:12px"><summary>${esc(i18n('The app on this phone'))}</summary>
    ${sw('beacons', 'Room finding', 'The phone hears the house beacons and says which room it is in; Android asks once for the permission.')}
    ${sw('debug', 'Debug log', 'The app keeps a detailed log of what it does.')}
    <div class="row"><span class="rlabel">${esc(i18n('Language of the app'))}</span><select data-pref="lang">${pr.lang == null ? `<option value="*" selected disabled>${esc(i18n('As set on the phone'))}</option>` : ''}${APP_LANGS.map(([v, t]) =>
      `<option value="${v}"${pr.lang === v ? ' selected' : ''}>${esc(i18n(t))}</option>`).join('')}</select></div>
    <div class="row"><span class="rlabel">${esc(i18n('Its log'))}<br><span class="bindcaption" data-logwait>${pr.log_wanted ? esc(i18n('Asked: the phone sends it when it is reachable.')) : ''}</span></span>
      <button class="dlg-btn" data-logreq>${esc(i18n('Request the log'))}</button></div></details>`;
}
function wirePrefs(md, p){
  const uid = p.uid, said = now => Home.toast(i18n(now ? 'Saved: the phone has it' : 'Saved: the phone gets it when it is reachable'));
  md.querySelectorAll('[data-pref]').forEach(e => e.onchange = async () => {
    const v = e.type === 'checkbox' ? e.checked : e.value;
    try { const r = await Home.api(`/api/family/${encodeURIComponent(uid)}/prefs`, {method: 'PUT', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({[e.dataset.pref]: v})}); p.prefs = r; said(r.now); }
    catch(err){ Home.toast(err.message || String(err)); if(e.type === 'checkbox') e.checked = !v; else e.value = p.prefs[e.dataset.pref]; }
  });
  const b = md.querySelector('[data-logreq]');
  if(b) b.onclick = async () => {
    b.disabled = true;
    try { const r = await Home.api(`/api/family/${encodeURIComponent(uid)}/logrequest`, {method: 'POST'});
          md.querySelector('[data-logwait]').textContent = i18n(r.now ? 'Asked: it comes in a moment (Logs below).' : 'Asked: the phone sends it when it is reachable.'); }
    catch(err){ Home.toast(err.message || String(err)); }
    finally { b.disabled = false; }
  };
}

// The app's Home and rooms for one phone: its items in order (add, move, remove), the rooms it shows. Apply saves.
async function openScreen(uid){
  let opt, cur;
  try { [opt, cur] = await Promise.all([Home.api(`/api/family/${encodeURIComponent(uid)}/screen/options`),
                                        Home.api(`/api/family/${encodeURIComponent(uid)}/screen`)]); }
  catch(e){ Home.toast(e.message || String(e)); return; }
  const devOf = id => opt.devices.find(d => d.dev === id);
  const nameOf = it => { const d = devOf(it.dev); if(!d) return it.dev;
    const c = it.code ? d.items.find(x => x.code === it.code) : null;
    return d.name + ' \u00b7 ' + (it.code ? (c ? c.label : it.code) : i18n('whole card')); };
  let items = (cur.items || []).filter(it => devOf(it.dev)).map(it => ({dev: it.dev, code: it.code || ''}));
  let rooms = Array.isArray(cur.rooms) ? cur.rooms.filter(r => opt.rooms.some(x => x.id === r)) : null;
  let q = '';
  Home.openModal(`
    <div class="head"><button class="closebtn" onclick="Home.closeModal()">\u00d7</button>
      <h2>${esc(i18n('Screen of {0}', cur.name || uid))}</h2>
      <div class="sub">${esc(i18n('What the Yash! app shows on its Main screen, and which rooms. Nothing chosen: the house favourites.'))}</div></div>
    <div class="body">
      <section><h3>${esc(i18n('Main screen'))}</h3><div data-sc="list"></div></section>
      <section><h3>${esc(i18n('Add'))}</h3>
        <input type="search" data-sc="find" placeholder="${esc(i18n('Search devices'))}" style="width:100%;margin:4px 0 8px">
        <div data-sc="pick"></div></section>
      <section><h3>${esc(i18n('Rooms on the phone'))}</h3>
        <div class="row"><span class="rlabel">${esc(i18n('Every room'))}</span><label class="sw"><input type="checkbox" data-sc="all"${rooms ? '' : ' checked'}> <span>${esc(i18n('On'))}</span></label></div>
        <div data-sc="rooms"></div></section>
    </div>`, MID + 'screen');
  const md = document.getElementById('md'), box = k => md.querySelector(`[data-sc="${k}"]`);
  const same = (a, b) => a.dev === b.dev && a.code === b.code;
  const drawList = () => {
    box('list').innerHTML = items.length ? items.map((it, i) => `<div class="row sc-item" draggable="true" data-i="${i}">
        <span class="rlabel">${esc(nameOf(it))}</span>
        <button class="dlg-btn" data-up="${i}" title="${esc(i18n('Up'))}" aria-label="${esc(i18n('Up'))}"${i ? '' : ' disabled'}>\u2191</button>
        <button class="dlg-btn" data-down="${i}" title="${esc(i18n('Down'))}" aria-label="${esc(i18n('Down'))}"${i < items.length - 1 ? '' : ' disabled'}>\u2193</button>
        ${Home.btnDelete(i18n('Remove from the screen'), {'data-del': i})}</div>`).join('')
      : `<div class="bindcaption">${esc(i18n('Nothing chosen: the app shows the house favourites here.'))}</div>`;
    const move = (i, j) => { if(j < 0 || j >= items.length) return; const [x] = items.splice(i, 1); items.splice(j, 0, x); drawList(); drawPick(); };
    box('list').querySelectorAll('[data-up]').forEach(b => b.onclick = () => move(+b.dataset.up, +b.dataset.up - 1));
    box('list').querySelectorAll('[data-down]').forEach(b => b.onclick = () => move(+b.dataset.down, +b.dataset.down + 1));
    box('list').querySelectorAll('[data-del]').forEach(b => b.onclick = () => { items.splice(+b.dataset.del, 1); drawList(); drawPick(); });
    box('list').querySelectorAll('.sc-item').forEach(r => {
      r.ondragstart = e => { e.dataTransfer.setData('text/plain', r.dataset.i); };
      r.ondragover = e => e.preventDefault();
      r.ondrop = e => { e.preventDefault(); move(+e.dataTransfer.getData('text/plain'), +r.dataset.i); };
    });
  };
  const drawPick = () => {
    const f = q.trim().toLowerCase();
    const devs = opt.devices.filter(d => !f || (d.name + ' ' + d.room).toLowerCase().includes(f));
    const groups = [...new Set(devs.map(d => d.room))].sort((a, b) => (a === '') - (b === '') || a.localeCompare(b));
    const chip = (d, code, label) => { const on = items.some(it => same(it, {dev: d.dev, code}));
      return `<button class="dlg-btn" data-add="${esc(d.dev)}" data-code="${esc(code)}"${on ? ' disabled' : ''}>${on ? Home.icon('check', 13) + ' ' : '+ '}${esc(label)}</button>`; };
    box('pick').innerHTML = groups.map(g => `<h4 style="margin:10px 0 4px">${esc(g || i18n('No room'))}</h4>` + devs.filter(d => d.room === g).map(d =>
      `<div class="row" style="flex-wrap:wrap;gap:6px"><span class="rlabel">${esc(d.name)}</span>${chip(d, '', i18n('whole card'))}${
        d.items.map(c => chip(d, c.code, c.label)).join('')}</div>`).join('')).join('') || `<div class="bindcaption">${esc(i18n('nothing found'))}</div>`;
    box('pick').querySelectorAll('[data-add]').forEach(b => b.onclick = () => { items.push({dev: b.dataset.add, code: b.dataset.code}); drawList(); drawPick(); });
  };
  const drawRooms = () => {
    box('all').checked = !rooms;
    box('rooms').innerHTML = opt.rooms.map(r => `<label class="row" style="cursor:pointer"><span class="rlabel">${esc(r.name)}</span>
      <input type="checkbox" data-room="${esc(r.id)}"${!rooms || rooms.includes(r.id) ? ' checked' : ''}${rooms ? '' : ' disabled'}></label>`).join('');
    box('rooms').querySelectorAll('[data-room]').forEach(c => c.onchange = () => {
      rooms = opt.rooms.map(r => r.id).filter(id => id === c.dataset.room ? c.checked : rooms.includes(id)); });
  };
  box('all').onchange = () => { rooms = box('all').checked ? null : opt.rooms.map(r => r.id); drawRooms(); };
  box('find').oninput = () => { q = box('find').value; drawPick(); };
  drawList(); drawPick(); drawRooms();
  Home.form({read: () => [items, rooms], save: async () => {
    const r = await Home.api(`/api/family/${encodeURIComponent(uid)}/screen`, {method: 'PUT', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({items, rooms})});
    items = r.items.map(it => ({dev: it.dev, code: it.code || ''})); rooms = r.rooms; drawList(); drawPick(); drawRooms();
  }});
}

// The logs the phone sent (the app's Settings -> Send log): their times, each opens its text
function showLogs(box, p){
  const uid = p.uid;
  Home.api('/api/family/' + encodeURIComponent(uid) + '/logs').then(list => {
    box.innerHTML = esc(i18n('Logs')) + ': ' + (list.length ? list.map(l =>
      `<a href="#" data-log="${esc(l.name)}">${esc(when(l.t))}</a>`).join(' \u00b7 ') : esc(i18n('none')));
    box.querySelectorAll('[data-log]').forEach(a => a.onclick = async ev => {
      ev.preventDefault();
      let r;
      try { r = await Home.api('/api/family/' + encodeURIComponent(uid) + '/logs/' + encodeURIComponent(a.dataset.log)); }
      catch(e){ Home.toast(e.message || String(e)); return; }
      Home.openModal(`
        <div class="head"><button class="closebtn" onclick="Home.closeModal()">\u00d7</button>
          <h2>${esc(who(p))}</h2><div class="sub">${esc(i18n('Log'))} ${esc(when(r.t))}</div></div>
        <div class="body"><section><pre style="white-space:pre-wrap;font-size:12px;margin:0">${esc(r.text)}</pre></section></div>`, MID + 'log');
    });
  }).catch(() => { box.textContent = ''; });
}

async function load(){
  refreshPhones();
  try { opts = Object.assign(opts, await Home.api('/api/family/settings')); } catch(e){}
  const box = pageBox;
  if(!box || !box.isConnected) return;
  let phones;
  try { phones = await Home.api('/api/family'); }
  catch(e){ box.innerHTML = `<div class="bindcaption" style="color:var(--bad)">${esc(e.message||e)}</div>`; return; }
  if(!box.isConnected) return;
  phonesNow = phones;
  const names = a => a.map(who).join(', ') || i18n('nobody');
  const status = phones.length ? i18n('At home now: {0}. Away: {1}.', names(phones.filter(p => p.home === true)), names(phones.filter(p => p.home === false)))
    : i18n('No one in the family yet.');
  // a small header: the status and the add form; the members below, a card each
  box.innerHTML = `<section data-family-head><div class="row" style="flex-wrap:wrap;gap:8px;align-items:center">
      <span class="rlabel"><b>${esc(status)}</b></span>
      <span class="rlabel">+ ${esc(i18n('Add a family member'))}</span>
      <input class="askin" id="fam-name" data-autosave placeholder="${esc(i18n('Name, in any language'))}" style="min-width:180px">
      <label style="display:flex;align-items:center;gap:6px" title="${esc(i18n('Off: the phone sees nothing until you give it devices in Rights.'))}"><input type="checkbox" id="fam-full"> ${esc(i18n('Full access'))}</label>
      <button class="dlg-btn primary" id="fam-go">${esc(i18n('Create QR'))}</button></div>
    <div class="bindcaption">${esc(i18n('The QR is scanned with the new phone\'s camera: it opens the Yash! app and connects it.'))}</div>
    <div class="bindcaption" id="fam-add-out"></div></section>
    <section><div class="row" data-family-cards style="flex-wrap:wrap;gap:10px">${phones.map(memberCard).join('')}</div></section>`;
  document.getElementById('fam-go').onclick = () => pair();
  box.querySelectorAll('[data-member]').forEach(r => {
    const uid = r.dataset.member, ring = r.querySelector('[data-fm="ring"]');
    r.querySelector('[data-fm="card"]').onclick = () => openPhone(uid);
    if(ring) ring.onclick = () => callPhone(uid, ring);      // the call: it rings now, the card stays one click away
  });
}

// Rename a member: the name people see; the phone stays connected
async function renamePhone(uid){
  const p = phonesNow.find(x => x.uid === uid) || {uid};
  const name = ((await Home.askText(i18n('Name:'), p.name || uid)) || '').trim();
  if(!name || name === p.name) return;
  try { await Home.api('/api/family/' + encodeURIComponent(uid) + '/name', {method: 'PUT', body: JSON.stringify({name})}); Home.closeModal(); load(); }
  catch(e){ alert(e.message || e); }
}

// a member's level in words: administrator, full access, or limited to its devices
function memberLevel(p){
  if(!p.server) return '';
  return p.admin ? i18n('administrator') : p.full ? i18n('full access') : i18n('limited: {0} devices', p.devices_n || 0);
}

// a member as a card: its name opens the card, the call rings the phone now; green: at home, dashed: not known yet
function memberCard(p){
  const st = [memberLevel(p), i18n(p.home === true ? 'at home' : p.home === false ? 'away' : 'not known yet'), p.near ? i18n('in {0}', p.near.room) : '', p.home_ts ? i18n('seen {0}', when(p.home_ts)) : '',
              p.update ? i18n('update available') : '',
              p.state !== 'active' ? i18n(p.state) : ''].filter(Boolean).join(' \u00b7 ');
  const tint = p.home === true ? 'background:linear-gradient(160deg,#17361f,var(--card));border-color:#2e6b44;'
    : p.home === false ? 'opacity:.75;' : 'border-style:dashed;';
  return `<div class="card pface" data-member="${esc(p.uid)}" style="${tint}min-height:96px;width:200px;align-items:center;text-align:center;justify-items:center">
    <button class="dlg-btn" data-fm="card" style="border:0;font-size:15px;display:flex;align-items:center;gap:8px">${dotOf(p)}<b>${esc(who(p))}</b></button>
    <div class="bindcaption">${esc(st)}</div>
    ${p.state === 'active' ? `<button class="dlg-btn" data-fm="ring" style="padding:2px 8px">${esc(i18n('Ring'))}</button>` : ''}</div>`;
}

// Settings -> Family -> App: the Yash! app, built on the build server and signed with the house's key
function renderApp(box){
  box.innerHTML = `<section><div class="row"><span class="rlabel">${esc(i18n('The app'))}<br><span class="bindcaption">${esc(i18n('The Yash! app for the family phones; a phone told of a newer one updates itself.'))}</span></span>
      <span class="rval" id="fam-app">\u2014</span></div>
    <div class="stx-actions"><button class="dlg-btn primary" id="fam-app-build">${esc(i18n('Build the app'))}</button></div>
    <div class="row"><span class="rlabel">${esc(i18n('Names with a capital'))}<br><span class="bindcaption">${esc(i18n('The page shows a person as Kid, not kid; off: as stored.'))}</span></span>
      <span class="rval"><input type="checkbox" id="fam-pretty"></span></div>
    <div class="row"><span class="rlabel">${esc(i18n('Say what came of a call'))}<br><span class="bindcaption">${esc(i18n('After Ring the page says calling, reached the phone or no sign yet.'))}</span></span>
      <span class="rval"><input type="checkbox" id="fam-answer"></span></div>
    <div class="row"><span class="rlabel">${esc(i18n('Plug-in pages in the app'))}<br><span class="bindcaption">${esc(i18n('The app menu lists the pages of plug-ins that the phone may see. Off hides the entries only: the rights of a phone stay as they are.'))}</span></span>
      <span class="rval"><input type="checkbox" id="fam-pages"></span></div>
    <pre class="bindcaption" id="fam-app-log" style="white-space:pre-wrap"></pre>
    <div class="bindcaption" id="fam-srv-now"></div>
    <details id="fam-srv-adv"><summary>${esc(i18n('Advanced'))}</summary>
    <div class="row" style="flex-wrap:wrap;gap:8px"><span class="rlabel">${esc(i18n('Address for the phones'))}<br><span class="bindcaption" id="fam-srv-note"></span></span>
      <span class="rval" style="display:flex;gap:6px;flex-wrap:wrap"><input id="fam-srv" style="min-width:240px">
        <button class="dlg-btn" id="fam-srv-save">${esc(i18n('Save'))}</button></span></div></details></section>`;
  document.getElementById('fam-app-build').onclick = buildApp;
  appState();
  const inp = document.getElementById('fam-srv'), note = document.getElementById('fam-srv-note');
  const now = document.getElementById('fam-srv-now'), adv = document.getElementById('fam-srv-adv');
  // the address is the house's own (BIND_ADDRESS) or the one typed; the field opens by itself only when there is none
  const show = st => {
    const addr = st.server_url || st.server_url_default || '';
    inp.value = st.server_url || ''; inp.placeholder = st.server_url_default || '';
    now.textContent = addr ? i18n('The phones reach the house at {0}', addr) : i18n('The house does not know its address: type the address the phones open it at.');
    now.style.color = addr && !st.server_url_warning ? '' : 'var(--bad)';
    if(st.server_url_warning) now.textContent += ' ' + i18n('Away from home the phones cannot reach this address.');
    if(!addr) adv.open = true;
    note.textContent = i18n('It goes into every pairing QR. Empty: this house on its network ({0}); a name over https reaches the phones away from home too.', st.server_url_default || '?');
  };
  Home.api('/api/family/settings').then(st => {
    show(st);
    for(const [id, key] of [['fam-pretty', 'pretty_names'], ['fam-answer', 'call_answer'], ['fam-pages', 'app_pages']]){
      const cb = document.getElementById(id);
      cb.checked = st[key] !== false;
      cb.onchange = async () => {
        try { opts = Object.assign(opts, await Home.api('/api/family/settings', {method: 'PUT', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({[key]: cb.checked})})); Home.toast(i18n('Saved')); }
        catch(e){ Home.toast(e.message || String(e)); }
      };
    }
  }).catch(() => {});
  document.getElementById('fam-srv-save').onclick = async () => {
    try { show(await Home.api('/api/family/settings', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({server_url: inp.value})}));
      Home.toast(i18n('Saved')); }
    catch(e){ Home.toast(e.message || String(e)); }
  };
}

// Build the app: the build server's app builder, signed with the house's key; the state is polled here
async function appState(){
  const box = document.getElementById('fam-app');
  if(!box || !box.isConnected) return;
  let s;
  try { s = await Home.api('/api/family/app/build'); } catch(e){ box.textContent = e.message || e; return; }
  const running = !!s.busy;
  box.innerHTML = s.apk ? [`<a href="/plugins/family/yash.apk">yash.apk</a>`, s.apk_name ? esc(`${s.apk_name} (${s.apk_code})`) : '',
    esc(when(s.apk_time * 1000))].filter(Boolean).join(' \u00b7 ') : esc(i18n('not built yet'));
  if(running) box.innerHTML += ` \u00b7 ${esc(i18n('building'))}${s.progress != null ? ' ' + s.progress + '%' : ''}`;
  if(s.state === 'error') box.innerHTML += ` \u00b7 <span style="color:var(--bad)">${esc(s.error || i18n('failed'))}</span>`;
  const bb = document.getElementById('fam-app-build');
  if(bb) bb.disabled = running;
  const lg = document.getElementById('fam-app-log');
  if(lg) lg.textContent = (running || s.state === 'error') ? (s.log || []).slice(-3).join('\n') : '';
  if(running) setTimeout(appState, 3000);
}

async function buildApp(){
  const btn = document.getElementById('fam-app-build');
  btn.disabled = true;
  try { await Home.api('/api/family/app/build', {method: 'POST'}); }
  catch(e){ alert(e.message || e); }
  appState();
}

// the call: rings now and, if the settings say so, tells what came of it (calling, reached the phone, no sign yet)
async function callPhone(uid, btn){
  const p = phonesNow.find(x => x.uid === uid) || {uid};
  const n = who(p), say = opts.call_answer !== false;
  let base = 0;                    // the phone's last ack by the server's clock: only server times are compared
  if(say){ try { base = ((await Home.api('/api/family')).find(x => x.uid === uid) || {}).ack || 0; } catch(e){} }
  btn.disabled = true;
  try { await Home.api('/api/family/ring', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({name: uid})}); }
  catch(e){ btn.disabled = false; if(say) Home.toast(n + ': ' + (e.message || e)); else alert(e.message || e); return; }
  btn.disabled = false;
  if(!say){ load(); return; }
  Home.toast(callText(n, 'sent'));
  for(let i = 0; i < 4; i++){
    await new Promise(r => setTimeout(r, 2000));
    let list = [];
    try { list = await Home.api('/api/family'); } catch(e){}
    const q = list.find(x => x.uid === uid);
    if(q && q.ack && q.ack > base){ Home.toast(callText(n, 'reached')); load(); return; }
  }
  Home.toast(callText(n, 'none'));
  load();
}

async function act(path, name, btn){
  btn.disabled = true;
  try { await Home.api(path, {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({name})}); }
  catch(e){ alert(e.message||e); }
  btn.disabled = false;
  load();
}

// The pairing QR: a window of its own (a card is too narrow for it); the cards refresh when it closes
async function pair(again){
  const nameIn = document.getElementById('fam-name');
  const name = again ? ((phonesNow.find(x => x.uid === again) || {}).name || again) : (nameIn ? nameIn.value.trim() : '');
  const out = document.getElementById('fam-add-out');
  if(out) out.textContent = i18n('Creating\u2026');
  try{
    const full = document.getElementById('fam-full');
    const r = await Home.api('/api/family/pair', {method:'POST', headers:{'Content-Type':'application/json'},
                                                  body: JSON.stringify({name, uid: again || '', full: !again && !!(full && full.checked)})});
    const src = r.png ? 'data:image/png;base64,' + r.png : await qrImage(r.text);
    if(out) out.textContent = '';
    Home.openModal(`
      <div class="head"><button class="closebtn" onclick="Home.closeModal()">\u00d7</button><h2>${esc(name)}</h2></div>
      <div class="body"><section>
        <div style="background:#fff;padding:12px;border-radius:12px;display:inline-block">
          <img src="${src}" style="width:320px;max-width:80vw;image-rendering:pixelated"></div>
        <div class="bindcaption">${i18n('Scan with the phone camera: the page opens the app and connects it. Valid for one hour; close this window after the scan.')}</div>
      </section></div>`, MID + 'qr', {onClose: load});
  }catch(e){
    if(out) out.innerHTML = `<span style="color:var(--bad)">${esc(e.message||e)}</span>`;
    else alert(e.message || e);
  }
}

// Rights per name: a level (administrator, full access, limited) and, limited, per device hidden / view / control (checked on the server)
const LOCK_CODES = ['lock', 'locked', 'unlock', 'gate', 'door_lock'];
// a lock or a gate, as the core judges one device: its category, a lock channel, or marked sensitive
function isLockish(d){
  return ['lock', 'gate', 'garage'].includes(d.category) || !!d.sensitive ||
    (d.controls || []).some(c => LOCK_CODES.includes(String(c.code || '').toLowerCase()) || c.kind === 'lock');
}
// the house's machinery, not something a person switches: Zigbee repeaters and coordinators, speakers and microphones
function isService(d){
  return d.category === 'voice' || /router|repeater|coordinator/i.test(String(d.model || '') + ' ' + String(d.description || ''));
}
function rightsSummary(vals){
  const n = v => vals.filter(x => x === v).length;
  const parts = [n('control') ? i18n('control: {0}', n('control')) : '', n('view') ? i18n('view: {0}', n('view')) : ''].filter(Boolean);
  return parts.length ? parts.join(', ') : i18n('all hidden');
}

async function openRights(uid){
  let r;
  try { r = await Home.api('/api/family/' + encodeURIComponent(uid) + '/rights'); }
  catch(e){ alert(e.message||e); return; }
  const devs = (Home.devices()||[]).filter(d => !d.unsupported).slice().sort((a,b) => String(a.name).localeCompare(String(b.name)));
  const locks = devs.filter(isLockish);
  const rooms = {}, other = [];
  for(const d of devs){
    if(isLockish(d)) continue;
    const room = Home.servedRoomOf ? Home.servedRoomOf(d.id) : Home.roomOf ? Home.roomOf(d.id) : '';     // the room it serves
    if(!room || isService(d)) other.push(d); else (rooms[room] = rooms[room] || []).push(d);
  }
  const opt = (v, cur, label) => `<option value="${v}"${cur===v?' selected':''}>${label}</option>`;
  const sel = (attr, cur) => `<select ${attr}>${opt('', cur, i18n('hidden'))}${opt('view', cur, i18n('view'))}${opt('control', cur, i18n('control'))}</select>`;
  const row = d => `<div class="row" data-row data-name="${esc(String(d.name || d.id).toLowerCase())}"><span class="rlabel">${esc(d.name || d.id)}</span>${
    sel(`data-dev="${esc(d.id)}"${isLockish(d) ? ' data-lock' : ''}`, r.devices[d.id] || '')}</div>`;
  const group = (key, name, list) => `<div class="fr-group" data-group="${esc(key)}">
      <div class="row" style="gap:8px"><button class="dlg-btn" data-open="${esc(key)}" aria-expanded="false"><span data-chev style="display:inline-block;transition:transform .15s">${Home.icon('play', 12)}</span> ${esc(name)}</button>
        <span class="bindcaption" data-sum style="flex:1"></span><select data-room="${esc(key)}" title="${esc(i18n('Whole room'))}"><option value="mixed" disabled>${esc(i18n('mixed'))}</option>${
          opt('', '', i18n('hidden'))}${opt('view', '', i18n('view'))}${opt('control', '', i18n('control'))}</select></div>
      <div data-items hidden style="padding-left:14px">${list.map(row).join('')}</div></div>`;
  const level = r.admin ? 'admin' : r.full ? 'full' : 'limited';
  const card = (v, title, text) => `<label class="row fr-card" data-card="${v}" style="cursor:pointer;gap:10px;align-items:flex-start;border:1px solid var(--line);border-radius:12px;padding:10px 12px;margin:6px 0">
      <input type="radio" name="fr-level" data-level="${v}"${v === level ? ' checked' : ''}> <span class="rlabel"><b>${esc(i18n(title))}</b><br><span class="bindcaption">${esc(i18n(text))}</span></span></label>`;
  const roomNames = Object.keys(rooms).sort((a, b) => a.localeCompare(b));
  Home.openModal(`
    <div class="head">
      <button class="closebtn" onclick="Home.closeModal()">\u00d7</button>
      <h2>${i18n('Rights')}: ${esc(r.name||uid)}</h2>
      <div class="sub">${i18n('What this phone sees and may switch. Hidden devices do not reach the phone at all.')}</div>
    </div>
    <div class="body"><section>
      <div role="radiogroup">
        ${card('admin', 'Administrator', 'Everything, plus guests and writing cards')}
        ${card('full', 'Full access', 'Uses everything')}
        ${card('limited', 'Limited', 'Only what is chosen below')}
      </div>
      <div id="fr-everything" class="bindcaption" style="margin:8px 0">${esc(i18n('Sees and switches everything'))}</div>
      <div id="fr-list">
        ${devs.length > 15 ? `<input id="fr-search" type="search" placeholder="${esc(i18n('Search devices'))}" style="width:100%;margin:6px 0">` : ''}
        ${locks.length ? `<div id="fr-locks"><div class="row"><span class="rlabel"><b>${esc(i18n('Locks and the gate'))}</b></span></div>${locks.map(row).join('')}</div>` : ''}
        ${roomNames.map(n => group('room:' + n, n, rooms[n])).join('')}
        ${other.length ? group('other', i18n('Other'), other) : ''}
      </div>
      <div id="fr-out" class="bindcaption"></div>
    </section></div>`, MID + 'rights');
  const md = document.getElementById('md');
  const chosen = () => (md.querySelector('[data-level]:checked') || {}).dataset.level || 'limited';
  const showLevel = () => {
    const lim = chosen() === 'limited';
    md.querySelector('#fr-list').hidden = !lim;
    md.querySelector('#fr-everything').hidden = lim;
    md.querySelectorAll('.fr-card').forEach(c => c.style.borderColor = c.dataset.card === chosen() ? 'var(--accent)' : '');
  };
  md.querySelectorAll('[data-level]').forEach(i => i.onchange = showLevel);
  // a room's line: its summary and its selector ("mixed" when its devices differ)
  const sync = g => {
    const vals = [...g.querySelectorAll('[data-dev]')].map(s => s.value);
    g.querySelector('[data-sum]').textContent = rightsSummary(vals);
    const room = g.querySelector('[data-room]');
    room.value = vals.every(v => v === vals[0]) ? (vals[0] || '') : 'mixed';
  };
  const toggle = (g, open) => {
    g.querySelector('[data-items]').hidden = !open;
    const b = g.querySelector('[data-open]');
    b.setAttribute('aria-expanded', String(open));
    b.querySelector('[data-chev]').style.transform = open ? 'rotate(90deg)' : '';
  };
  md.querySelectorAll('.fr-group').forEach(g => {
    sync(g);
    g.querySelector('[data-open]').onclick = () => toggle(g, g.querySelector('[data-items]').hidden);
    g.querySelector('[data-room]').onchange = e => { g.querySelectorAll('[data-dev]').forEach(s => s.value = e.target.value); sync(g); };
  });
  md.querySelectorAll('[data-dev]').forEach(s => {
    s.dataset.prev = s.value;
    s.onchange = () => {
      const name = s.closest('[data-row]').querySelector('.rlabel').textContent;
      if(s.dataset.lock !== undefined && s.value === 'control' && !confirm(i18n('This phone will be able to open {0}. Sure?', name))) s.value = s.dataset.prev;
      s.dataset.prev = s.value;
      const g = s.closest('.fr-group'); if(g) sync(g);
    };
  });
  const search = md.querySelector('#fr-search');
  if(search) search.oninput = () => {
    const q = search.value.trim().toLowerCase();
    md.querySelectorAll('[data-row]').forEach(x => x.hidden = !!q && !x.dataset.name.includes(q));
    md.querySelectorAll('.fr-group').forEach(g => {
      const hit = [...g.querySelectorAll('[data-row]')].some(x => !x.hidden);
      g.hidden = !!q && !hit;
      toggle(g, !!q && hit);
    });
  };
  showLevel();
  Home.form({read: () => [chosen(), ...[...md.querySelectorAll('[data-dev]')].map(s => s.value)], save: async () => {
    const devices = {}, lvl = chosen();
    md.querySelectorAll('[data-dev]').forEach(s => { if (s.value) devices[s.dataset.dev] = s.value; });
    md.querySelector('#fr-out').textContent = '';
    try {
      await Home.api('/api/family/' + encodeURIComponent(uid) + '/rights', {method:'PUT', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({admin: lvl === 'admin', full: lvl !== 'limited', devices})});
      load();
    } catch(e){ md.querySelector('#fr-out').textContent = e.message||e; return false; }
  }});
}

// Without Firebase the server sends the QR's text and the browser draws it (qrcode-generator, MIT)
let qrLib = null;
function qrImage(text){
  qrLib = qrLib || new Promise((ok, fail) => {
    const s = document.createElement('script');
    s.src = '/plugins/family/static/qrcode.js'; s.onload = () => ok(window.qrcode); s.onerror = () => fail(new Error('qrcode.js'));
    document.head.appendChild(s);
  });
  return qrLib.then(qrcode => { const q = qrcode(0, 'L'); q.addData(text); q.make(); return q.createDataURL(5, 8); });
}

let phonesForRules = [];
function refreshPhones(){ Home.api('/api/family/names').then(p => { phonesForRules = p; }).catch(() => {}); }

// A button in the header, before Log out: the Family window with a card per phone
function headerButton(box){
  const btn = document.createElement('button');
  btn.className = 'dlg-btn'; btn.dataset.fam = 'open';
  btn.innerHTML = (Home.icon ? Home.icon('person', 18) : '');
  btn.title = i18n('Family');
  btn.onclick = open;
  box.append(btn);
  Home.api('/api/family').then(phones => {
    const n = phones.filter(p => p.home === true).length;
    if(phones.length){
      btn.innerHTML = (Home.icon ? Home.icon('person', 18) : '') + `<span> ${n}/${phones.length}</span>`;
      btn.title = i18n('Family') + ': ' + i18n('{0} of {1} at home', n, phones.length);
    }
  }).catch(() => {});
}

HomePlugins.register({
  settings: [{subject: 'family', title: 'Family', tabs: [{id: 'members', title: 'Family', render: renderPage}, {id: 'app', title: 'App', render: renderApp}]}],
  tabs: [{id: 'family', label: 'Family phones', hidden: true, render: renderPage}],
  help: [
    {id: 'family.open', screen: 'header', sel: '[data-fam="open"]', title: 'Family', text: 'The family phones: who is at home, their rights, a new phone by QR. Its count is who is home of all.'},
    {id: 'family.name', screen: 'settings:family', sel: '#fam-name', title: 'Name', text: 'The member\'s name in any language: the header, voice answers and rules show it.'},
    {id: 'family.card', screen: 'settings:family', sel: '[data-fm="card"]', title: 'Member', text: 'Opens the member: its rights, a new QR, rename, ring, delete.'},
    {id: 'family.more', screen: 'settings:family', sel: '[data-fm="ring"]', title: 'Ring', text: 'Rings the phone now, to find it.'},
    {id: 'family.full', screen: 'settings:family', sel: '#fam-full', title: 'Full access', text: 'On: the new phone sees and switches everything. Off: it sees nothing until it gets devices in Rights.'},
    {id: 'family.go', screen: 'settings:family', sel: '#fam-go', title: 'Create QR', text: 'A QR for the phone\'s camera: it opens the app and connects it; valid for one hour.'},
    {id: 'family.appbuild', screen: 'settings:family/app', sel: '#fam-app-build', title: 'Build the app', text: 'Builds the Yash! app on the build server, signed with the house\'s key; a phone told of the update installs it.'},
    {id: 'family.srv', screen: 'settings:family/app', sel: '#fam-srv', at: 'label', title: 'Address for the phones', text: 'Empty: this house on its own network. A name over https (behind a proxy) lets the phones reach it away from home too.'},
    {id: 'family.pretty', screen: 'settings:family/app', sel: '#fam-pretty', at: 'label', title: 'Names with a capital', text: 'The page shows a person as Kid, not kid; off: as stored.'},
    {id: 'family.answer', screen: 'settings:family/app', sel: '#fam-answer', at: 'label', title: 'Say what came of a call', text: 'After Ring the page says calling, reached the phone or no sign yet.'},
    {id: 'family.pages', screen: 'settings:family/app', sel: '#fam-pages', at: 'label', title: 'Plug-in pages in the app', text: 'The app menu lists the pages of plug-ins that the phone may see. Off hides the entries only: the rights of a phone stay as they are.'},
    {id: 'family.srvsave', screen: 'settings:family/app', sel: '#fam-srv-save', title: 'Save', text: 'The next pairing QR holds the new address; phones paired before keep theirs until a New QR.'},
    {id: 'family.rename', screen: 'family-phone', screenName: 'Family phone', sel: '[data-rename]', title: 'Rename', text: 'Changes the name people see; the phone stays connected.'},
    {id: 'family.rights', screen: 'family-phone', screenName: 'Family phone', sel: '[data-rights]', title: 'Rights', text: 'What this phone sees and may switch.'},
    {id: 'family.screen', screen: 'family-phone', screenName: 'Family phone', sel: '[data-screen]', title: 'Screen...', text: 'What the Yash! app shows on its Main screen and which rooms it has; set here, not on the phone.'},
    {id: 'family.prefs', screen: 'family-phone', screenName: 'Family phone', sel: '[data-prefs] > summary', title: 'The app on this phone', text: 'Room finding, its debug log, its language and asking for its log: set here, the phone takes them when it is reachable.'},
    {id: 'family.scadd', screen: 'family-screen', screenName: 'Screen of a phone', sel: '[data-sc="pick"]', title: 'Add', text: 'A whole card, one of its channels or its remote goes to the end of the Main screen.'},
    {id: 'family.scrooms', screen: 'family-screen', screenName: 'Screen of a phone', sel: '[data-sc="all"]', at: 'label', title: 'Rooms on the phone', text: 'On: every room it may see is a tab in the app. Off: only the ticked rooms.'},
    {id: 'family.repair', screen: 'family-phone', screenName: 'Family phone', sel: '[data-repair]', title: 'New QR', text: 'Pairs this phone again: its current link stops at once; its rights stay.'},
    {id: 'family.update', screen: 'family-phone', screenName: 'Family phone', sel: '[data-update]', title: 'Update app', text: 'Tells the phone to install the newer app.'},
    {id: 'family.ring', screen: 'family-phone', screenName: 'Family phone', sel: '[data-ring]', title: 'Ring', text: 'Rings the phone now, to find it.'},
    {id: 'family.stop', screen: 'family-phone', screenName: 'Family phone', sel: '[data-stop]', title: 'Stop', text: 'Stops its ringing.'},
    {id: 'family.revoke', screen: 'family-phone', screenName: 'Family phone', sel: '[data-revoke]', title: 'Delete', text: 'After a question its token, its widgets and the rules that ring it go; it can be paired again.'},
    {id: 'family.radmin', screen: 'family-rights', screenName: 'Rights', sel: '[data-level="admin"]', at: 'label', title: 'Administrator', text: 'Full access plus: writes NFC cards and lets guests in (only an administrator\'s phone is asked when a browser wants to come in).'},
    {id: 'family.rfull', screen: 'family-rights', screenName: 'Rights', sel: '[data-level="full"]', at: 'label', title: 'Full access', text: 'Every device, seen and switched; no list to choose from.'},
    {id: 'family.rlimited', screen: 'family-rights', screenName: 'Rights', sel: '[data-level="limited"]', at: 'label', title: 'Limited', text: 'Only the devices chosen below, room by room; everything else stays hidden.'},
    {id: 'family.rsearch', screen: 'family-rights', screenName: 'Rights', sel: '#fr-search', title: 'Search', text: 'Finds a device by its name; the rooms that hold it open.'},
    {id: 'family.rlocks', screen: 'family-rights', screenName: 'Rights', sel: '#fr-locks', title: 'Locks and the gate', text: 'Kept apart and hidden unless you choose otherwise; Control asks first, the phone could then open it.'},
    {id: 'family.rroom', screen: 'family-rights', screenName: 'Rights', sel: '[data-room]', title: 'Whole room', text: 'Sets every device of the room to hidden, view or control; open the room to change one device.'},
    {id: 'family.ropen', screen: 'family-rights', screenName: 'Rights', sel: '[data-open]', title: 'A room', text: 'Opens the room: its devices one by one; closed, the line sums them up.'},
    {id: 'family.rdev', screen: 'family-rights', screenName: 'Rights', sel: '#fr-list [data-dev]', title: 'Per device', text: 'Hidden: it never reaches the phone. View: seen, not switched. Control: seen and switched.'},
    {id: 'family.rsave', screen: 'family-rights', screenName: 'Rights', sel: '#fr-save', title: 'Save', text: 'Saves the rights; the server checks them on every command of the phone.'},
    {id: 'family.rbphone', screen: 'rule-builder', screenName: 'Rule builder', sel: '#rb-fam-phone', title: 'Phone', text: 'The family phone the rule rings.'},
    {id: 'family.rbcmd', screen: 'rule-builder', screenName: 'Rule builder', sel: '#rb-fam-cmd', title: 'Do', text: 'Ring, or stop its ringing.'},
    {id: 'family.rbsecs', screen: 'rule-builder', screenName: 'Rule builder', sel: '#rb-fam-secs', title: 'Seconds', text: 'How long it rings: 5 to 300 seconds.'},
  ],
  header: [{slot: 'conn', render: headerButton}],
  hides: [d => d.transport === 'family' && String(d.id).indexOf('person_') === 0],   // shown on the Family card only
  addMenu: [{id:'family', label: i18n('Family phone'), hint: i18n('Pair the Yash! app by QR'), button: i18n('Open'), onClick: open}],
  ruleActions: [{
    type: 'family-ring',                                // = describe().type in __init__.py
    label: i18n('Ring a phone'),
    html(t){
      refreshPhones();
      const names = phonesForRules.map(p => p.uid), label = n => (phonesForRules.find(p => p.uid === n) || {}).name || n;
      if(t && t.target && !names.includes(t.target)) names.unshift(t.target);
      const stop = t && t.cmd === 'stop';
      return `<div class="rb-row"><label>${i18n('Phone')}</label><select id="rb-fam-phone">${names.map(n =>
          `<option value="${esc(n)}"${t && t.target === n ? ' selected' : ''}>${esc(label(n))}</option>`).join('')}</select></div>
        <div class="rb-row"><label>${i18n('Do')}</label><select id="rb-fam-cmd">
          <option value="ring"${stop ? '' : ' selected'}>${i18n('Ring')}</option>
          <option value="stop"${stop ? ' selected' : ''}>${i18n('Stop ringing')}</option></select></div>
        <div class="rb-row"><label>${i18n('Seconds')}</label>
          <input id="rb-fam-secs" type="number" min="5" max="300" value="${t && t.secs ? t.secs : 60}"></div>`;
    },
    read(){
      const target = document.getElementById('rb-fam-phone').value;
      if(!target) throw new Error(i18n('Pair a phone first'));
      return {action: 'ring', target, cmd: document.getElementById('rb-fam-cmd').value,
              secs: Number(document.getElementById('rb-fam-secs').value) || 60};
    },
    chip: t => `${esc(i18n(t.cmd === 'stop' ? 'stop ringing' : 'ring'))} ${esc(t.name || t.target || '')}`,
    title: t => `${i18n(t.cmd === 'stop' ? 'stop ringing' : 'ring')} ${t.name || t.target || ''}`,
  }],
});
refreshPhones();
})();
