    // ---- the sheets: a spot, a new load, what a switch drives, a thing, a link ----
    // the list of what is not on the plan yet: by room, inside a room by kind; a pick goes to onPick(id)
    function thingList(head, foot, onPick, top = '', from = unplaced){   // top: buttons right under the search, above the list (always in sight); from: what it lists
      const list = () => {
        const f = (sheet.querySelector('[data-s="find"]') || {value: ''}).value.trim().toLowerCase();
        return from().filter(c => !f || [dispName(c), realName(c), showName(roomOfC(c)), roomOfC(c), c.detail, kindName(c.category)].join(' ').toLowerCase().includes(f));
      };
      const thingRow = c => `<div data-pick="${esc(c.id)}" style="padding:8px 4px;border-bottom:1px solid var(--line);cursor:pointer;font-size:16px;display:flex;gap:10px;align-items:center">
        <span style="width:24px;display:inline-block;color:#cfd8e3">${ico(c.category, 22)}</span><span>${esc(dispName(c))}<br><span class="bindcaption">${esc([kind1(c.category), c.online === false ? i18n('offline') : ''].filter(Boolean).join(' \u00b7 '))}</span></span></div>`;
      const paint = () => {
        const byRoom = new Map();
        for(const c of list()){ const r = roomOfC(c); if(!byRoom.has(r)) byRoom.set(r, []); byRoom.get(r).push(c); }
        const order = [...new Set(data.rooms.map(z => z.name))];
        const keys = [...byRoom.keys()].sort((a, b) => (order.indexOf(a) < 0 ? 99 : order.indexOf(a)) - (order.indexOf(b) < 0 ? 99 : order.indexOf(b)) || (a === '') - (b === '') || a.localeCompare(b));
        let html = '';
        for(const r of keys){
          html += `<div style="margin-top:10px;font-weight:700;font-size:15px">${esc(showName(r) || i18n('No room'))}</div>`;
          let last = '';
          for(const c of byRoom.get(r)){
            if(c.category !== last){ last = c.category; html += `<div class="bindcaption" style="margin-top:4px">${esc(kindName(c.category))}</div>`; }
            html += thingRow(c);
          }
        }
        sheet.querySelector('[data-s="list"]').innerHTML = html || `<div class="bindcaption">${esc(i18n('Nothing left'))}</div>`;
      };
      openSheet(`<div style="display:flex;justify-content:space-between;align-items:center"><h3 style="margin:0">${head}</h3><button class="dlg-btn" data-s="close">&times;</button></div>
        <div style="position:sticky;top:-12px;z-index:1;background:var(--card);padding:8px 0 4px;margin-top:0"><input class="askin" data-s="find" placeholder="${esc(i18n('Search by name or room'))}" style="width:100%;box-sizing:border-box">
          ${top ? `<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:8px">${top}</div>` : ''}</div><div data-s="list"></div>${foot}`);      // the search and the top buttons stay in sight while the list scrolls
      paint();
      sheet.querySelector('[data-s="close"]').onclick = closeSheet;
      sheet.querySelector('[data-s="find"]').oninput = paint;
      sheet.querySelector('[data-s="list"]').onclick = ev => { const r = ev.target.closest('[data-pick]'); if(r) onPick(r.dataset.pick); };
    }
    function spotSheet(at){
      setTimeout(() => reveal(at.x, at.y), 0);
      thingList(esc(i18n('What is here?')), '',
        id => { data.items.push({id: uid(), kind: 'device', dev: id, name: '', type: '', x: at.x, y: at.y, room: ''}); closeSheet(); changed(); },
        `<button class="dlg-btn primary" data-s="new">${esc(i18n('New load'))}</button>${zoneAt(at) ? `<button class="dlg-btn" data-s="zone">${esc(i18n('Zone'))}</button>` : ''}`);
      const zb = sheet.querySelector('[data-s="zone"]'); if(zb) zb.onclick = () => zoneSheet(zoneAt(at));
      sheet.querySelector('[data-s="new"]').onclick = () => newLoadSheet(at);
    }

    function newLoadSheet(at, pre){
      openSheet(`<h3 style="margin:0 0 8px">${esc(i18n('New load'))}</h3>
        <div class="row"><span class="rlabel">${esc(i18n('Type'))}</span><select class="askin" data-s="type">${data.load_types.map(t => `<option value="${t}">${esc(loadName(t))}</option>`).join('')}</select></div>
        <div class="row"><span class="rlabel">${esc(i18n('Name'))}</span><input class="askin" data-s="name" placeholder="${esc(i18n('lamp 1'))}"></div>
        <div style="display:flex;gap:8px;margin-top:10px"><button class="dlg-btn primary" data-s="ok">${esc(i18n('Add'))}</button><button class="dlg-btn" data-s="close">${esc(i18n('Cancel'))}</button></div>`);
      if(pre) sheet.querySelector('[data-s="type"]').value = pre;
      sheet.querySelector('[data-s="close"]').onclick = closeSheet;
      sheet.querySelector('[data-s="ok"]').onclick = () => {
        const name = sheet.querySelector('[data-s="name"]').value.trim(); if(!name) return;
        const type = sheet.querySelector('[data-s="type"]').value;
        if(type === 'led'){ closeSheet(); S.mode = 'path'; S.pathItem = {id: uid(), name, points: [], smooth: false, isNew: true}; draw(); return; }
        data.items.push({id: uid(), kind: 'load', dev: '', name, type, x: at.x, y: at.y, room: ''}); closeSheet(); changed();
      };
    }

    // what a switch turns on: pick a lamp on the plan, or make a new lamp here; a channel first when the device has several
    function drivesSheet(it){
      const st = Home.state(it.dev) || {}, codes = Object.keys(st.values || {}).filter(k => /^state/.test(k)).sort();
      const label = k => { const m = /^state_(left|center|right|l(\d+))$/.exec(k); return !m ? k : m[2] ? i18n('Channel') + ' ' + m[2] : i18n({left: 'Left key', center: 'Middle key', right: 'Right key'}[m[1]]); };
      openSheet(`<div style="display:flex;justify-content:space-between;align-items:center"><h3 style="margin:0">${esc(i18n('What it turns on'))}</h3><button class="dlg-btn" data-s="close">&times;</button></div>
        ${codes.length > 1 ? `<div class="row"><span class="rlabel">${esc(i18n('Which key'))}</span><select class="askin" data-s="chan">${codes.map(k => `<option value="${esc(k)}">${esc(label(k))}</option>`).join('')}</select></div>` : ''}
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin:10px 0"><button class="dlg-btn primary" data-s="pick">${esc(i18n('Pick a lamp on the plan'))}</button></div>
        <div class="row"><span class="rlabel">${esc(i18n('Name'))}</span><input class="askin" data-s="lname" placeholder="${esc(i18n('lamp 1'))}"></div>
        <div style="margin-top:8px"><button class="dlg-btn" data-s="newlamp">${esc(i18n('New lamp here'))}</button></div>`);
      const code = () => (sheet.querySelector('[data-s="chan"]') || {value: codes[0] || ''}).value;
      sheet.querySelector('[data-s="close"]').onclick = closeSheet;
      sheet.querySelector('[data-s="pick"]').onclick = () => { S.mode = 'linkpick'; S.linkFrom = {dev: it.dev, code: code()}; closeSheet(); draw(); };
      sheet.querySelector('[data-s="newlamp"]').onclick = () => {
        const name = sheet.querySelector('[data-s="lname"]').value.trim(); if(!name) return;
        const id = uid();
        data.items.push({id, kind: 'load', dev: '', name, type: 'lamp', x: Math.min(1, it.x + 0.025), y: Math.min(1, it.y + 0.025), room: ''});
        data.links.push({load: id, dev: it.dev, code: code(), note: '', seg: []});
        closeSheet(); changed();
      };
    }

    function itemSheet(it){
      if(!it) return;
      const cand = cands.find(c => c.id === it.dev) || {}, V = thingView(it), links = data.links.filter(l => l.load === it.id);
      const room = showName((zoneAt(it) || {}).name || (it.kind === 'device' ? roomOfC(cand) : '')), kind = it.kind === 'load' ? loadName(it.type) : kind1(cand.category || 'other');
      const chans = it.kind === 'load' ? links.map(l => ({dev: l.dev, code: l.code})) : [{dev: it.dev, code: ''}];             // what can be switched: the channels that say on/off
      const cardId = it.kind === 'device' && Home.openDevice && !/^(blaster|thread):/.test(it.dev) ? it.dev : '';     // a device's icon opens its card; Move stays in the context menu
      const switches = [];
      for(const c of chans){
        const d = ((Home.devices && Home.devices()) || []).find(x => x.id === c.dev), st = Home.state(c.dev) || {};
        for(const k of ((d && d.controls) || [])) if((c.code ? k.code === c.code : /^state/.test(k.code)) && (k.kind === 'switch' || /^state/.test(k.code)) && typeof (st.values || {})[k.code] === 'boolean')
          switches.push({dev: c.dev, code: k.code, on: st.values[k.code], label: k.label || k.code});
      }
      const brights = [];                                               // a dimmer's level: a slider per brightness channel, 0-100 like its card
      for(const c of chans){
        const d = ((Home.devices && Home.devices()) || []).find(x => x.id === c.dev), vals = (Home.state(c.dev) || {}).values || {};
        for(const k of ((d && d.controls) || [])) if(k.kind === 'bright' && (!c.code || k.code === c.code.replace(/^state/, 'brightness')) && typeof vals[k.code] === 'number')
          brights.push({dev: c.dev, code: k.code, pct: Math.max(0, Math.min(100, Math.round((vals[k.code] - (k.min || 0)) / (((k.max == null ? 100 : k.max) - (k.min || 0)) || 1) * 100)))});
      }
      const chanLabel = w => { const m = /^state_(left|center|right|l(\d+))$/.exec(w.code); return !m ? w.label : m[2] ? i18n('Channel') + ' ' + m[2] : i18n({left: 'Left key', center: 'Middle key', right: 'Right key'}[m[1]]); };
      const stateTxt = V.bad ? V.tip.split(' - ')[1] || i18n('no contact') : switches.length ? '' : [V.badge, V.glow ? i18n('on') : ''].filter(Boolean).join(' \u00b7 ');
      openSheet(`<div style="display:flex;justify-content:space-between;align-items:center;gap:8px"><div style="display:flex;gap:10px;align-items:center"><span style="color:#cfd8e3">${iconOf(it)}</span>
          <div><div style="font-size:17px;font-weight:700">${esc(nameOf(it))}</div><div class="bindcaption">${esc([kind, room, V.bad ? i18n('offline') : ''].filter(Boolean).join(' \u00b7 '))}</div></div></div><button class="dlg-btn" data-s="close">&times;</button></div>
        ${stateTxt ? `<div style="margin:10px 0;font-size:15px">${esc(stateTxt)}</div>` : ''}
        ${switches.length ? `<div style="margin:10px 0">${switches.map((w, i) => `<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:4px 0"><span>${esc(switches.length > 1 ? chanLabel(w) : nameOf(it))}</span>
          <div class="toggle${w.on ? ' on' : ''}" data-ctl="${i}"></div></div>`).join('')}</div>` : ''}
        ${it.kind === 'device' && data.links.some(l => l.dev === it.dev) ? `<div class="bindcaption" style="margin:6px 0">${esc(i18n('Turns on'))}: ${data.links.filter(l => l.dev === it.dev).map(l => esc(showName((data.items.find(i => i.id === l.load) || {}).name || ''))).filter(Boolean).join(', ')}</div>` : ''}
        ${brights.map((b, i) => `<div style="display:flex;align-items:center;gap:8px;padding:4px 0"><span class="bindcaption">${esc(i18n('Brightness'))}</span>
          <input type="range" min="1" max="100" value="${b.pct}" data-br="${i}" style="flex:1"><span data-brpc="${i}" style="min-width:3em;text-align:right">${b.pct}%</span></div>`).join('')}
        ${it.kind === 'device' ? `<details data-s="rules"${switches.length || brights.length ? '' : ' open'}><summary class="bindcaption" style="margin-top:8px;cursor:pointer">${esc(i18n('Automations'))}</summary><div data-s="does"></div></details>` : ''}
        ${links.map((l, i) => `<div class="bindcaption" style="margin:6px 0">${esc(i18n('Controlled by'))}: ${esc(dispName(cands.find(c => c.id === l.dev) || {id: l.dev, name: l.dev}))}${l.code ? ' / ' + esc(chanName(l.dev, l.code)) : ''}${l.seg && l.seg.length ? ' (' + (l.seg[0] + 1) + '-' + (l.seg[1] + 1) + ')' : ''}
          <button class="dlg-btn" data-unlink="${i}" style="padding:2px 8px">&times;</button></div>`).join('')}
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px">${it.kind === 'load' ? `<button class="dlg-btn primary" data-s="link">${esc(i18n('Link'))}</button>` : (['switch', 'dimmer', 'socket'].includes(cand.category) ? `<button class="dlg-btn primary" data-s="drives">${esc(i18n('What it turns on'))}</button>` : '')}
          ${it.path ? `<button class="dlg-btn" data-s="edit">${esc(i18n('Edit the path'))}</button><button class="dlg-btn" data-s="drop" ${it.path.length > 2 ? '' : 'disabled'}>${esc(i18n('Remove the last point'))}</button>
            <span style="display:inline-flex"><button class="dlg-btn${it.smooth === true ? '' : ' primary'}" data-s="straight" style="border-radius:8px 0 0 8px">${esc(i18n('Straight'))}</button><button class="dlg-btn${it.smooth === true ? ' primary' : ''}" data-s="smooth" style="border-radius:0 8px 8px 0">${esc(i18n('Smooth'))}</button></span>` : cardId ? `<button class="dlg-btn" data-s="card">${esc(i18n('Open its card'))}</button>` : `<button class="dlg-btn" data-s="move">${esc(i18n('Move'))}</button>`}</div>
        <div style="margin-top:14px;padding-top:10px;border-top:1px solid var(--line)"><button class="dlg-btn" data-s="remove" style="color:#e5484d;border-color:#e5484d">${esc(i18n('Remove'))}</button></div>`);
      reveal(it.x, it.y);
      if(it.kind === 'device' && Home.deviceRules)      // its automations, editable in place (the core's rule editor opens over the map)
        Home.deviceRules(sheet.querySelector('[data-s="does"]'), it.dev, {compact: true, gone: () => !sheet.isConnected || sheet.style.display === 'none'});
      sheet.querySelectorAll('[data-br]').forEach(r => {                // the level shows while dragged, goes out on release
        const b = brights[+r.dataset.br], pc = sheet.querySelector(`[data-brpc="${r.dataset.br}"]`);
        ['pointerdown', 'pointermove', 'pointerup'].forEach(t => r.addEventListener(t, e => e.stopPropagation()));
        r.oninput = () => { pc.textContent = r.value + '%'; };
        r.onchange = () => Home.sendControl(b.dev, b.code, +r.value);
      });
      const rulesBox = sheet.querySelector('[data-s="does"]'), rulesSum = sheet.querySelector('[data-s="rules"] summary');
      if(rulesBox && rulesSum){                                          // the folded line says how many rules it has
        const count = () => { const n = rulesBox.querySelectorAll('.devrule-run').length; rulesSum.textContent = i18n('Automations') + (n ? ` (${n})` : ''); };
        new MutationObserver(count).observe(rulesBox, {childList: true, subtree: true}); count();
      }
      sheet.querySelectorAll('[data-ctl]').forEach(b => { b.onclick = () => { const w = switches[+b.dataset.ctl]; b.classList.toggle('on', !w.on); Home.sendControl(w.dev, w.code, !w.on); setTimeout(() => { if(sheet.style.display !== 'none' && sheet.querySelector('[data-ctl]')) itemSheet(it); }, 900); }; });
      sheet.querySelector('[data-s="close"]').onclick = closeSheet;
      sheet.querySelectorAll('[data-unlink]').forEach(b => { b.onclick = () => { data.links.splice(+b.dataset.unlink, 1); closeSheet(); changed(); }; });
      const oc = sheet.querySelector('[data-s="card"]'); if(oc) oc.onclick = () => { closeSheet(); Home.openDevice(cardId); };
      const mv = sheet.querySelector('[data-s="move"]'); if(mv) mv.onclick = () => { S.mode = 'move'; S.pending = it; closeSheet(); draw(); };
      const ed = sheet.querySelector('[data-s="edit"]'); if(ed) ed.onclick = () => { closeSheet(); S.mode = 'path'; S.pathItem = {id: it.id, name: it.name, points: [], smooth: it.smooth !== false, isNew: false}; draw(); };
      const dr = sheet.querySelector('[data-s="drop"]');
      if(dr) dr.onclick = () => { it.path.pop(); data.links = data.links.filter(l => !(l.load === it.id && l.seg && l.seg[1] >= it.path.length)); const m = it.path[Math.floor(it.path.length / 2)]; it.x = m.x; it.y = m.y; closeSheet(); changed(); };
      for(const [k, v] of [['straight', false], ['smooth', true]]){ const b = sheet.querySelector(`[data-s="${k}"]`); if(b) b.onclick = () => { it.smooth = v; closeSheet(); changed(); }; }
      sheet.querySelector('[data-s="remove"]').onclick = () => {
        data.items = data.items.filter(i => i.id !== it.id); data.links = data.links.filter(l => l.load !== it.id); closeSheet(); changed();
      };
      const lk = sheet.querySelector('[data-s="link"]'); if(lk) lk.onclick = () => linkSheet(it);
      const dr2 = sheet.querySelector('[data-s="drives"]'); if(dr2) dr2.onclick = () => drivesSheet(it);
    }

    async function linkSheet(it){
      let devs = [];
      try { devs = await Home.api('/api/devices'); } catch(e){ /* the list stays empty */ }
      devs = devs.filter(d => d.category !== 'voice' && (d.controls || []).some(c => ['switch', 'bright', 'press', 'ir_button'].includes(c.kind) || c.kind));
      const paint = () => {
        const f = sheet.querySelector('[data-s="find"]').value.trim().toLowerCase();
        sheet.querySelector('[data-s="list"]').innerHTML = devs.filter(d => !f || ((d.name || '') + ' ' + showName(d.name || '') + ' ' + d.id).toLowerCase().includes(f)).slice(0, 60)
          .map(d => row(d.id, showName(d.name) || d.id, d.category)).join('');
      };
      openSheet(`<div style="display:flex;justify-content:space-between;align-items:center"><h3 style="margin:0">${esc(i18n('Controlled by'))}: ${esc(nameOf(it))}</h3><button class="dlg-btn" data-s="close">&times;</button></div>
        <div style="margin:8px 0"><input class="askin" data-s="find" placeholder="${esc(i18n('Search'))}" style="width:100%;box-sizing:border-box"></div><div data-s="list"></div>`);
      paint();
      sheet.querySelector('[data-s="close"]').onclick = closeSheet;
      sheet.querySelector('[data-s="find"]').oninput = paint;
      sheet.querySelector('[data-s="list"]').onclick = ev => {
        const r = ev.target.closest('[data-pick]'); if(!r) return;
        const d = devs.find(x => x.id === r.dataset.pick); if(!d) return;
        const ch = (d.controls || []).filter(c => c.kind !== 'sensor' && !c.ro);
        sheet.querySelector('[data-s="list"]').innerHTML = `<div class="bindcaption">${esc(showName(d.name) || d.id)}</div>` + ch.map(c => row(c.code, c.label || c.code, c.code)).join('') +
          `<div data-pick="" style="padding:10px 4px;cursor:pointer" class="bindcaption">${esc(i18n('The whole device'))}</div>`;
        sheet.querySelector('[data-s="list"]').onclick = e2 => {
          const c = e2.target.closest('[data-pick]'); if(!c) return;
          const code = c.dataset.pick;
          if(it.path && it.path.length > 2){                                         // a strip: all of it, or a part between two of its points
            openSheet(`<h3 style="margin:0 0 8px">${esc(nameOf(it))}</h3><div style="display:flex;gap:8px;flex-wrap:wrap"><button class="dlg-btn primary" data-s="all">${esc(i18n('Whole strip'))}</button>
              <button class="dlg-btn" data-s="part">${esc(i18n('Part of the strip'))}</button></div>`);
            sheet.querySelector('[data-s="all"]').onclick = () => { data.links.push({load: it.id, dev: d.id, code, note: '', seg: []}); closeSheet(); changed(); };
            sheet.querySelector('[data-s="part"]').onclick = () => { S.mode = 'seg'; S.seg = {load: it.id, dev: d.id, code, pts: []}; closeSheet(); draw(); };
            return;
          }
          data.links.push({load: it.id, dev: d.id, code, note: '', seg: []}); closeSheet(); changed();
        };
      };
    }

