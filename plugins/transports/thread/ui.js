// Settings -> Devices -> Thread (owner only): the network (name, channel, the main border router), each border router and its
// state, the nodes (role, parent, best link, a router's links; Add to the house or its card) and pairing (PSKd and an optional EUI-64). Add ->
// Thread opens the same pairing. A node that is a Thread router gets a mark on the home map (window.MapMarks).
(() => {
  const esc = Home.escapeHtml;
  const api = (path, opts) => Home.api(path, opts);
  const send = (method, path, body) => api(path, {method, headers: {'Content-Type': 'application/json'}, body: body ? JSON.stringify(body) : undefined});
  const CARD = 'border:1px solid var(--line, rgba(148,163,184,.25));border-radius:12px;padding:10px 12px;margin:8px 0';
  const ROLE = {leader: 'leader', router: 'router', child: 'child', detached: 'detached', disabled: 'off'};
  let marks = {}, byDev = {};        // byDev: house device id -> its Thread node (the owner's view)

  const routerLine = (r, v) => {
    const s = r.status || {}, n = r.node || {};
    const bad = r.note ? i18n(r.note) : r.radio_gone ? i18n('no radio (RCP)') : !r.rest ? i18n('its border router does not answer') : !r.rcp ? i18n('no radio (RCP)') : r.net === 'other' ? i18n('on another Thread network') : r.why ? i18n(r.why) : '';
    const bits = [n.state ? i18n(ROLE[n.state] || n.state) : '', s.trel_peers !== undefined && v.routers.length > 1 ? i18n('TREL peers: {0}', s.trel_peers) : '',
                  s.leaderweight ? i18n('leader weight {0}', s.leaderweight) : '',
                  s.txpower ? i18n('TX power {0} dBm', s.txpower) : '',          // what the radio was told; an nRF52840 RCP sends at its own top, +8
                  r.restarted ? i18n('restarted by the house at {0}', new Date(r.restarted * 1000).toTimeString().slice(0, 5)) : ''].filter(Boolean);
    const tune = r.settings ? Home.btnEdit(i18n('Settings of this border router'), {'data-rset': r.id}) : '';
    return `<div style="${CARD}"><div><span style="color:${bad ? 'var(--bad)' : 'var(--ok)'}">\u25cf</span> <b>${esc(r.name)}</b>${r.main ? ` <span class="bindcaption">(${esc(i18n('main'))})</span>` : ''} ${tune}</div>
      ${bad ? `<div class="bindcaption" style="color:var(--bad)">${esc(bad)}</div>` : ''}<div class="bindcaption">${esc(bits.join(' \u00b7 '))}</div>
      <div data-rbox="${esc(r.id)}" hidden></div></div>`;
  };

  // One border router's settings (plug-in setting routers.<id>): what its installer got ("installed", from ctl.sh status)
  // beside what is wanted. The first seven need the role installed again (Reinstall: the same radio and baud); the
  // last three the house applies itself. A setting the router cannot change (settings.fixed: {key: why}) shows why, read-only.
  const FIELDS = [['backbone', 'LAN interface', 'text'], ['trel', 'TREL interface', 'text'], ['data_path', 'Data folder', 'text'],
    ['vendor', 'Vendor name', 'text'], ['model', 'Model name', 'text'], ['rest_port', 'REST port', 'number'], ['debug', 'Log level', 'level'],
    ['txpower', 'TX power, dBm (empty: the radio\'s own)', 'blank'], ['nat64', 'NAT64', 'check'], ['leader_weight', 'Leader weight', 'number']];
  const REINSTALL = ['backbone', 'trel', 'data_path', 'vendor', 'model', 'rest_port', 'debug'];
  const DEFAULT_EMPTY = {backbone: 'the interface of the default route', trel: 'the LAN interface', data_path: 'the folder of the role'};
  const fieldVal = (el, kind) => kind === 'check' ? el.checked : kind === 'blank' ? (el.value.trim() === '' ? '' : Number(el.value))
    : kind === 'number' || kind === 'level' ? (el.value.trim() === '' ? null : Number(el.value)) : el.value.trim();
  const routerForm = (box, r, redraw) => {
    const w = r.settings, inst = w.installed || {}, fixed = w.fixed || {};
    const shown = (k, v) => v === null || v === undefined || v === '' ? '' : String(v);
    const off = k => fixed[k] ? ' disabled' : '';
    const input = ([k, , kind]) => kind === 'check' ? `<input type="checkbox" data-f="${k}"${w[k] ? ' checked' : ''}${off(k)}>`
      : kind === 'level' ? `<select data-f="${k}"${off(k)}>${[0, 1, 2, 3, 4, 5, 6, 7].map(n => `<option${n === w[k] ? ' selected' : ''}>${n}</option>`).join('')}</select>`
      : `<input data-f="${k}" type="${kind === 'blank' ? 'number' : kind}" value="${esc(shown(k, w[k]))}" style="width:180px"${off(k)}${
          DEFAULT_EMPTY[k] ? ` placeholder="${esc(i18n(DEFAULT_EMPTY[k]))}"` : ''}>`;
    const row = f => {
      const [k, label] = f, re = REINSTALL.includes(k), has = Object.prototype.hasOwnProperty.call(inst, k);
      const note = fixed[k] ? i18n(fixed[k]) : re ? (has ? i18n('installed: {0}', shown(k, inst[k]) || '-') : i18n('installed: not known yet')) : i18n('applied at the next check');
      return `<div class="row" style="flex-wrap:wrap;gap:8px" data-row="${k}"><span class="rlabel">${esc(i18n(label))}<br><span class="bindcaption">${esc(note)}</span>
        <span class="bindcaption" data-need="${k}" style="color:var(--accent)" hidden>${Home.icon('warn', 12)} ${esc(i18n('needs reinstall'))}</span></span>
        <span class="rval">${input(f)}<div class="bindcaption" data-err="${k}" style="color:var(--bad)"></div>${k === 'data_path'
          ? `<div class="bindcaption" data-dwarn hidden>${esc(i18n('A new data folder: the border router starts empty and joins the house network again; nothing is moved.'))}</div>` : ''}</span></div>`;
    };
    box.innerHTML = FIELDS.map(row).join('') + `<div class="row" style="gap:8px">
      <button class="dlg-btn primary" data-rsave>${esc(i18n('Save'))}</button><button class="dlg-btn" data-rinst>${esc(i18n('Reinstall'))}</button></div>`;
    const el = k => box.querySelector(`[data-f="${k}"]`);
    // a reinstall field whose wanted value is not the installed one ("" = the installer's default: never marked)
    const mark = () => {
      let any = false;
      for(const k of REINSTALL){
        const v = fieldVal(el(k), FIELDS.find(f => f[0] === k)[2]);
        const need = !fixed[k] && Object.prototype.hasOwnProperty.call(inst, k) && v !== '' && v !== null && String(v) !== String(inst[k]);
        box.querySelector(`[data-need="${k}"]`).hidden = !need;
        any = any || need;
      }
      box.querySelector('[data-dwarn]').hidden = el('data_path').value.trim() === (w.data_path || '');
      box.querySelector('[data-rinst]').classList.toggle('primary', any);
    };
    box.querySelectorAll('[data-f]').forEach(e => { e.oninput = mark; e.onchange = mark; });
    mark();
    // the changed settings saved; false: refused (its reason under its field) or not sent
    const save = async () => {
      const ch = {};
      for(const [k, , kind] of FIELDS){
        const v = fieldVal(el(k), kind);
        if(String(v ?? '') !== String(w[k] ?? '')) ch[k] = v;       // an emptied number: null, back to its default
      }
      box.querySelectorAll('[data-err]').forEach(e => { e.textContent = ''; });
      if(!Object.keys(ch).length) return true;
      try { await send('PATCH', '/api/thread', {routers: {[r.id]: ch}}); return true; }
      catch(e){                          // "<id>: <setting>: why": the why goes under that field
        const m = /^[^:]+: ([a-z_]+): (.+)$/.exec(e.detail || '');
        const at = m && box.querySelector(`[data-err="${m[1]}"]`);
        if(at) at.textContent = i18n(m[2]); else Home.toast(e.message || String(e));
        return false;
      }
    };
    box.querySelector('[data-rsave]').onclick = async () => { if(await save()){ Home.toast(i18n('Saved')); redraw(); } };
    // Reinstall installs what is saved: the edits on the screen are saved first, a refused one stops it
    box.querySelector('[data-rinst]').onclick = async () => {
      if(!await save()) return;
      const body = {action: 'install'};
      if(inst.radio) body.radio = inst.radio;
      if(inst.baud) body.baud = inst.baud;
      try { await send('POST', `/api/computers/${encodeURIComponent(r.id)}/roles/thread`, body); Home.toast(i18n('Installing again: the border router restarts')); }
      catch(e){ Home.toast(e.message || String(e)); }
      redraw();
    };
  };

  const network = box => {
    const open = new Set();              // the routers whose settings are open
    const draw = async () => {
      if(!box.isConnected) return;
      let v;
      try { v = await api('/api/thread'); } catch(e){ box.innerHTML = `<div class="bindcaption">${esc(e.message || e)}</div>`; return; }
      const net = v.network;
      box.innerHTML = `
        <div class="row" style="flex-wrap:wrap;gap:8px"><span class="rlabel">${esc(i18n('Network'))}<br><span class="bindcaption">${esc(net.kept
            ? [net.name, i18n('channel {0}', net.channel), net.extpanid].filter(Boolean).join(' \u00b7 ') : i18n('not formed yet: the main border router forms it'))}</span></span></div>
        ${net.kept ? '' : `<div class="row" style="flex-wrap:wrap;gap:8px"><span class="rlabel">${esc(i18n('A new network'))}</span><span class="rval" style="display:flex;gap:6px">
            <input data-name value="${esc(net.want.name)}" maxlength="16" style="width:120px"><select data-ch>${Array.from({length: 16}, (_, i) => i + 11).map(c =>
              `<option${c === net.want.channel ? ' selected' : ''}>${c}</option>`).join('')}</select><button class="dlg-btn" data-save>${esc(i18n('Save'))}</button></span></div>`}
        <div class="row" style="flex-wrap:wrap;gap:8px"><span class="rlabel">${esc(i18n('Main border router'))}<br><span class="bindcaption">${
            esc(i18n('it leads the network and lets new devices in'))}</span></span><span class="rval">${v.routers.length ? `<select data-main>${v.routers.map(r =>
              `<option value="${esc(r.id)}"${r.main ? ' selected' : ''}>${esc(r.name)}</option>`).join('')}</select>` : ''}</span></div>
        <div class="row" style="flex-wrap:wrap;gap:8px"><span class="rlabel">${esc(i18n('Radio alert after, min'))}<br><span class="bindcaption">${
            esc(i18n('a radio that does not answer this long: one notice on the administrators\' phones, one more when it is back'))}</span></span><span class="rval" style="display:flex;gap:6px">
            <input data-alert type="number" min="1" max="60" value="${esc(String(v.alert_min || 3))}" style="width:70px"><button class="dlg-btn" data-alert-save>${esc(i18n('Save'))}</button></span></div>
        ${v.routers.map(r => routerLine(r, v)).join('') || `<div class="bindcaption">${esc(i18n('No border router yet: install the role Thread border router on a computer with a Thread radio (Computers and servers).'))}</div>`}`;
      box.querySelectorAll('[data-rset]').forEach(b => b.onclick = () => {
        const rb = box.querySelector(`[data-rbox="${b.dataset.rset}"]`), r = v.routers.find(x => x.id === b.dataset.rset);
        if(rb.hidden && r){ rb.hidden = false; routerForm(rb, r, draw); open.add(r.id); } else { rb.hidden = true; open.delete(b.dataset.rset); }
      });
      const was = [...open];                 // a redraw keeps them open (the click adds each back)
      open.clear();
      was.forEach(id => { const b = box.querySelector(`[data-rset="${id}"]`); if(b) b.click(); });
      const m = box.querySelector('[data-main]');
      if(m) m.onchange = async () => { try { await send('PATCH', '/api/thread', {main: m.value}); } catch(e){ Home.toast(e.message || String(e)); } draw(); };
      box.querySelector('[data-alert-save]').onclick = async () => {
        try { await send('PATCH', '/api/thread', {alert_min: +box.querySelector('[data-alert]').value}); Home.toast(i18n('Saved')); }
        catch(e){ Home.toast(e.message || String(e)); }
        draw();
      };
      const sv = box.querySelector('[data-save]');
      if(sv) sv.onclick = async () => {
        try { await send('PATCH', '/api/thread', {name: box.querySelector('[data-name]').value, channel: +box.querySelector('[data-ch]').value}); Home.toast(i18n('Saved')); }
        catch(e){ Home.toast(e.message || String(e)); }
        draw();
      };
    };
    draw();
  };

  // a node's Thread line: role, parent, its link and a router's links (the Nodes tab and the device window)
  const nodeRole = n => n.border_router ? i18n('border router') : i18n(ROLE[n.role] || n.role || '');
  const nodeTech = n => [n.parent ? i18n('via {0}', n.parent) : '',
    n.lq !== null && n.lq !== undefined ? i18n('link {0}/3', n.lq) : '', typeof n.rssi === 'number' ? n.rssi + ' dBm' : ''].filter(Boolean).join(' \u00b7 ');
  const nodeInfo = n => [nodeRole(n), nodeTech(n)].filter(Boolean).join(' \u00b7 ');
  // the presence a device reports now: a word, or '' when it has none (a router's links are no longer listed)
  const presenceText = id => {
    const v = (Home.state(id) || {}).values || {};
    return typeof v.presence === 'boolean' ? i18n('presence: {0}', i18n(v.presence ? 'someone here' : 'nobody')) : '';
  };
  const keep = v => { byDev = Object.fromEntries((v.nodes || []).filter(n => n.device && !n.border_router).map(n => [n.device, n])); };

  // "Add to the house": the node's ESPHome device by its host name, under the name asked; then the node finds it
  const addToHouse = async n => {
    const nm = await Home.askText(i18n('Name in the house'), n.name);
    if(nm === null) return;
    let found;
    try { found = ((await api('/api/esphome/discover')).nodes || []).find(x => x.node === n.name); } catch(e){ Home.toast(e.message || String(e)); return; }
    if(!found){ Home.toast(i18n('"{0}" does not announce itself over MQTT: is it on?', n.name)); return; }
    try {
      await send('POST', '/api/esphome/add', {node: n.name, name: nm.trim(), category: Home.esphomeCategory(found), force: found.alive !== 'online'});
      await Home.reloadDevices();
      await send('POST', '/api/thread/node', {node: n.eui || n.ext, device: ''});     // matched by its host name again: the new device
      Home.toast(i18n('Added'));
    } catch(e){ Home.toast(e.message || String(e)); }
  };

  // a yashGen node (described or paired): pair makes its card, discovery never lists it; its card, else wait for it
  const openYash = async n => {
    let v;
    try { v = await api('/api/thread'); } catch(e){ Home.toast(e.message || String(e)); return; }
    const id = ((v.nodes || []).find(x => x.ext === n.ext) || {}).device;
    if(!id){ Home.toast(i18n('"{0}" is still pairing: its card comes in a moment', n.name || n.ext)); return; }
    if(!(Home.devices() || []).some(d => d.id === id)) await Home.reloadDevices();
    Home.openDevice(id);
  };

  // the Nodes table: status text, link bar and the problem-first order (pure; window.ThreadTable is for the tests)
  const SORT_KEY = 'thread.nodes.problems_first';
  const problemsFirst = () => { try { return localStorage.getItem(SORT_KEY) !== '0'; } catch(e){ return true; } };
  // online: true/false from the node's card, null when it has none
  const nodeStatus = (n, online) => online === false ? {key: 'gone', text: i18n('not seen for long')}
    : n.stale ? {key: 'stale', text: i18n('not known yet')} : {key: 'ok', text: i18n('in network')};
  const hasLq = n => typeof n.lq === 'number';
  // 0 is the worst: a node not seen, then its link from 0/3 up; an unknown link before a full one
  const problemRank = (n, online) => online === false ? 0 : !hasLq(n) ? 4 : n.lq >= 3 ? 5 : n.lq + 1;
  const sortKey = n => String(n.label || n.name || n.ext);
  const sortNodes = (list, onlineOf, first) => list.map((n, i) => ({n, i})).sort((a, b) => {
    if(first){ const d = problemRank(a.n, onlineOf(a.n)) - problemRank(b.n, onlineOf(b.n)); if(d) return d; }
    return sortKey(a.n).localeCompare(sortKey(b.n)) || a.i - b.i;
  });
  const linkBar = n => {
    if(!hasLq(n)) return '<span class="bindcaption">-</span>';
    const q = Math.max(0, Math.min(3, n.lq)), col = q <= 1 ? 'bad' : q === 2 ? 'accent' : 'ok';
    const seg = k => `<span class="tn-seg${k < q ? ' on' : ''}" style="display:inline-block;width:14px;height:8px;margin-right:2px;border-radius:2px;background:${k < q ? `var(--${col})` : 'var(--line, rgba(148,163,184,.35))'}"></span>`;
    return `<span class="tn-bar" role="img" aria-label="${esc(i18n('link {0}/3', q))}" title="${esc(i18n('link {0}/3', q))}">${[0, 1, 2].map(seg).join('')}</span>`;
  };
  const linkDetails = n => (n.links || []).map(k => `${k.node}: ${typeof k.rssi === 'number' ? k.rssi + ' dBm' : ''}${hasLq(k) ? ' \xb7 ' + i18n('link {0}/3', k.lq) : ''}`);
  window.ThreadTable = {nodeStatus, problemRank, sortNodes, linkBar, linkDetails, problemsFirst};

  const nodes = box => {
    let lifeTimer = null, pollTimer = null, polls = 0;
    const reloaded = new Set();          // device ids the page was reloaded for once (a card made after the page loaded)
    const draw = async () => {
      if(!box.isConnected) return;
      let v;
      try { v = await api('/api/thread'); } catch(e){ box.innerHTML = `<div class="bindcaption">${esc(e.message || e)}</div>`; return; }
      keep(v);
      const fresh = v.nodes.filter(n => n.device && !reloaded.has(n.device) && !(Home.devices() || []).some(d => d.id === n.device));
      if(fresh.length){ fresh.forEach(n => reloaded.add(n.device)); try { await Home.reloadDevices(); } catch(e){ /* drawn as before */ } }
      // a node still pairing: the list is read again every 5 s for 2 minutes, its button turns into its card
      clearTimeout(pollTimer);
      if(v.nodes.some(n => n.yash && !n.device) && polls++ < 24) pollTimer = setTimeout(draw, 5000);
      const all = Home.devices() || [];
      const dev = id => all.find(d => d.id === id);
      const onlineOf = n => { const d = n.device && dev(n.device); return d ? !!(Home.state(d.id) || {}).online : null; };
      const statusHtml = (n, on) => { const st = nodeStatus(n, on); return `<span style="color:var(--${st.key === 'gone' ? 'bad' : st.key === 'stale' ? 'accent' : 'ok'})">${esc(st.text)}</span>`; };
      const row = ({n, i}) => {
        const d = n.device && dev(n.device);
        const host = n.name || n.ext, nm = d ? d.name || d.id : n.label || host;    // the house name (a bare router: the owner's); the host name too when it differs
        const ren = d ? '' : ` <button class="renbtn" data-ren="${i}" title="${esc(i18n('Rename'))}">${Home.icon('pen', 14)}</button>`;
        const title = `<b${d ? ` data-open="${esc(d.id)}" style="cursor:pointer"` : ''}>${esc(nm)}</b>${ren}`;
        // the host name, the parent, the radio numbers and the links only after a click
        const tech = [nm !== host ? host : '', nodeTech(n), ...linkDetails(n)].filter(Boolean);
        const more = tech.length ? `<details class="adv"><summary>${esc(i18n('Link details'))}</summary><div class="advbody bindcaption">${tech.map(t => `<div>${esc(t)}</div>`).join('')}</div></details>` : '';
        const pres = d ? presenceText(d.id) : '';
        const act = n.border_router ? '' : d ? `<button class="dlg-btn" data-open="${esc(d.id)}">${esc(i18n('Open its card'))}</button>`
          : n.yash ? `<button class="dlg-btn" data-yash="${i}">${esc(i18n('Open its card'))}</button>`
          : n.name ? `<button class="dlg-btn primary" data-add="${i}">${esc(i18n('Add to the house'))}</button>` : '';
        return `<tr data-node="${i}"><td>${title}${more}${pres ? `<div class="bindcaption">${esc(pres)}</div>` : ''}</td>
          <td class="bindcaption">${esc(nodeRole(n))}</td><td>${linkBar(n)}</td>
          <td${d ? ` data-st="${esc(d.id)}"` : ''}>${statusHtml(n, onlineOf(n))}</td><td style="text-align:right">${act}</td></tr>`;
      };
      const head = ['Name', 'Role', 'Link', 'Status'].map(h => `<th style="text-align:left">${esc(i18n(h))}</th>`).join('') + '<th></th>';
      const table = () => `<table class="tn-table" style="width:100%;border-collapse:collapse"><thead><tr>${head}</tr></thead><tbody>${
        sortNodes(v.nodes, onlineOf, problemsFirst()).map(row).join('')}</tbody></table>`;
      const stale = v.nodes.some(n => n.stale) ? `<div class="bindcaption">${esc(i18n('The list from before the restart: the house has not read the nodes yet.'))}</div>` : '';
      const bar = `<div class="row"><span class="rlabel">${esc(i18n('Problems first'))}<br><span class="bindcaption">${esc(i18n('Nodes not seen and weak links on top. Kept on this screen only.'))}</span></span>
        <label class="sw"><input type="checkbox" data-tn-sort${problemsFirst() ? ' checked' : ''}> <span>${esc(i18n('On'))}</span></label></div>`;
      box.innerHTML = v.nodes.length ? stale + bar + table()
        : `<div class="bindcaption">${esc(i18n('No Thread nodes seen yet (the list is read every 5 minutes).'))}</div>`;
      const ps = box.querySelector('[data-tn-sort]');
      if(ps) ps.onchange = () => { try { localStorage.setItem(SORT_KEY, ps.checked ? '1' : '0'); } catch(e){ /* kept for now only */ } draw(); };
      box.querySelectorAll('[data-open]').forEach(b => b.onclick = () => Home.openDevice(b.dataset.open));
      box.querySelectorAll('[data-ren]').forEach(b => b.onclick = async () => {        // a bare router's own name: the map shows it too
        const n = v.nodes[+b.dataset.ren], name = await Home.askText(i18n('New name:'), n.label || '');
        if(name === null) return;
        try { await send('POST', '/api/thread/label', {node: n.ext, name: name.trim()}); } catch(e){ Home.toast(e.message || String(e)); }
        draw();
      });
      // a node that is a device of the house: online or offline as its card says, kept fresh while the page is open
      const life = () => {
        if(!box.isConnected){ clearInterval(lifeTimer); return; }
        box.querySelectorAll('[data-st]').forEach(e => { const n = v.nodes[+e.parentNode.dataset.node]; if(n) e.innerHTML = statusHtml(n, !!(Home.state(e.dataset.st) || {}).online); });
      };
      clearInterval(lifeTimer); lifeTimer = setInterval(life, 5000); life();
      box.querySelectorAll('[data-add]').forEach(b => b.onclick = async () => { b.disabled = true; await addToHouse(v.nodes[+b.dataset.add]); draw(); });
      box.querySelectorAll('[data-yash]').forEach(b => b.onclick = async () => { b.disabled = true; await openYash(v.nodes[+b.dataset.yash]); polls = 0; draw(); });
    };
    draw();
  };

  // pairing: the PSKd from the device's label (and its EUI-64 when known), 3 minutes on the main border router
  const pairForm = box => {
    let timer = null;
    const follow = async () => {
      if(!box.isConnected){ clearInterval(timer); return; }
      let p;
      try { p = await api('/api/thread/pair'); } catch(e){ return; }
      const out = box.querySelector('[data-out]');
      if(!out) return;
      out.style.color = p.state === 'joined' ? 'var(--ok)' : p.state === 'open' ? 'inherit' : 'var(--bad)';
      out.textContent = p.state === 'open' ? i18n('Waiting for the device: {0} s left. Switch it on (or restart it) now.', p.left)
        : p.state === 'joined' ? i18n('Joined') + (p.node ? ': ' + p.node : '') + ((p.paired || []).length ? '' : '. ' + i18n('The house pairs it\u2026')) : p.state === 'timeout' ? i18n('No device joined in 3 minutes')
        : p.state === 'failed' ? i18n('The border router could not let it in') : p.state === 'closed' ? i18n('Pairing closed') : '';
      const done = (p.paired || []).map(x => x.ok ? i18n('Paired: {0}', x.node) : i18n('{0} did not pair: {1}', x.node, x.error || '')).join('; ');
      if(done) out.textContent += (out.textContent ? ' \u00b7 ' : '') + done;
      if(p.state !== 'open' && Date.now() - since > 330000) clearInterval(timer);     // the house pairs up to 2 min after the window
    };
    let since = 0;
    const go = async body => {
      try { await send('POST', '/api/thread/pair', body); since = Date.now(); clearInterval(timer); timer = setInterval(follow, 3000); follow(); }
      catch(e){ Home.toast(e.message || String(e)); }
    };
    box.innerHTML = `<div class="bindcaption">${esc(i18n('Hold the button on the device for 5 seconds until it blinks blue, then press Let it in. The house lets it into the network for 3 minutes and pairs it itself.'))}</div>
      <div class="row" style="margin-top:8px"><button class="dlg-btn primary" data-go>${esc(i18n('Let it in'))}</button></div>
      <div data-out class="bindcaption" style="margin-top:8px"></div>`;
    box.querySelector('[data-go]').onclick = () => go({});
    follow();
  };
  const openPair = () => {
    Home.openModal(`<div class="head"><button class="closebtn" onclick="closeModal()">\u00d7</button><h2>${esc(i18n('Add a Thread device'))}</h2></div>
      <div class="body"><section data-pairbox></section></div>`, 'thread-pair');
    const b = document.querySelector('[data-pairbox]');
    if(b) pairForm(b);
  };

  // the home map asks every function in window.MapMarks for a device's mark
  (window.MapMarks = window.MapMarks || []).push(id => marks[id] === 'router' ? {glyph: 'T', title: i18n('Thread router')} : null);

  HomePlugins.register({
    settings: [{subject: 'thread', title: 'Network', needs: ['GET /api/thread'], render: network},
               {subject: 'thread', title: 'Nodes', needs: ['GET /api/thread'], render: nodes},
               {subject: 'thread', title: 'Pairing', needs: ['POST /api/thread/pair'], render: pairForm}],
    help: [{id: 'thread.nodes.sort', screen: 'settings:thread', sel: '[data-tn-sort]', at: 'label', title: 'Problems first',
            text: 'Nodes not seen and weak links on top. Off: by name.'},
           {id: 'thread.alert', screen: 'settings:thread', sel: '[data-alert]', at: 'label', title: 'Radio alert after, min',
            text: 'A border router whose radio does not answer (gone from USB, silent, or the router is no leader or router) this many minutes: one notice on the administrators\' phones and a red issue in Health; one more notice when it is well again. When the radio is back the house restarts the border router if its agent does not reconnect.'}],
    addMenu: [{label: 'Thread', hint: 'Lets a new Thread device in by its PSKd', button: 'Pairing', onClick: openPair}],
    onReload: [async () => { try { marks = await api('/api/thread/marks'); } catch(e){ marks = {}; } },
               async () => { if(Home.can('GET /api/thread')) try { keep(await api('/api/thread')); } catch(e){ /* the Nodes tab says why */ } }],
    // a house device that is a Thread node: its role, parent and links in its window
    modalSections: [{match: d => !!byDev[d.id], order: 5,
      html: d => { const n = byDev[d.id], p = presenceText(d.id);
        const tech = nodeTech(n);
        return `<h3>Thread</h3><div class="bindcaption">${esc([n.name, nodeRole(n)].filter(Boolean).join(' \u00b7 '))}</div>${tech ? `<details class="adv"><summary>${esc(i18n('Technical details'))}</summary><div class="advbody bindcaption">${esc(tech)}</div></details>` : ''}${p ? `<div class="bindcaption">${esc(p)}</div>` : ''}`; }}],
    deviceVia: [d => byDev[d.id] || d.via === 'thread' || /^esp32-?h2/i.test(d.model || '') ? 'Thread' : ''],   // the card says it when /api/thread does not
  });
})();
