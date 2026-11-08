    // ---- the menu of the right button (a desktop; a touch screen has the sheets) ----
    function closeCtx(){ const m = box.querySelector('[data-m="ctx"]'); if(m) m.remove(); }
    function openCtx(e, entries){
      closeCtx();
      if(!entries.length) return;
      const m = document.createElement('div');
      m.dataset.m = 'ctx';
      m.style.cssText = `position:fixed;left:${Math.min(e.clientX, window.innerWidth - 230)}px;top:${Math.min(e.clientY, window.innerHeight - 40 - entries.length * 34)}px;min-width:210px;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:4px;box-shadow:0 6px 20px rgba(0,0,0,.45);z-index:60;font-size:15px`;
      entries.forEach((en, i) => {
        if(en === '-'){ m.insertAdjacentHTML('beforeend', '<div style="border-top:1px solid var(--line);margin:4px 0"></div>'); return; }
        const r = document.createElement('div');
        r.dataset.i = i; r.textContent = en.t; r.style.cssText = `padding:7px 12px;border-radius:6px;cursor:pointer;${en.red ? 'color:#ff6b6b' : ''}`;
        r.onpointerdown = ev => ev.stopPropagation();
        r.onclick = () => { closeCtx(); en.f(); };
        m.appendChild(r);
      });
      box.appendChild(m);
    }
    document.addEventListener('pointerdown', e => { if(box.isConnected && !(e.target.closest && e.target.closest('[data-m="ctx"]'))) closeCtx(); }, true);
    document.addEventListener('keydown', e => { if(e.key === 'Escape') closeCtx(); });
    const removeItem = it => { data.items = data.items.filter(i => i.id !== it.id); data.links = data.links.filter(l => l.load !== it.id); changed(); };
    function blink(it){                                                  // show which one it is: switch its first channel and back
      const st = Home.state(it.dev) || {}, k = Object.keys(st.values || {}).find(c => /^state/.test(c) && typeof st.values[c] === 'boolean');
      if(!k) return;
      const was = st.values[k];
      Home.sendControl(it.dev, k, !was); setTimeout(() => Home.sendControl(it.dev, k, was), 900);
    }
    async function renameLoad(it){                                          // a lamp's name: the server checks it on save too
      const name = ((await Home.askText(i18n('New name:'), it.name || '')) || '').trim();
      if(!name || name === it.name) return;
      if(data.items.some(i => i !== it && i.kind === 'load' && String(i.name || '').trim().toLowerCase() === name.toLowerCase())){
        q('state').textContent = i18n("'{0}' is already taken by another lamp", name); return;
      }
      it.name = name; changed();
    }
    async function renameNode(it){                                          // a bare Thread router: its name lives in the Thread plug-in
      const cand = cands.find(c => c.id === it.dev) || {}, name = await Home.askText(i18n('New name:'), cand.name || '');
      if(name === null) return;
      try { await Home.api('/api/thread/label', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({node: it.dev.slice(7), name: name.trim()})}); }
      catch(e){ q('state').textContent = e.message || String(e); return; }
      cands = await Home.api('/api/map/candidates'); draw();
    }
    function ctxEntries(e){
      const at = planXY(e), hit = document.elementFromPoint(e.clientX, e.clientY), out = [];
      if(S.mode === 'edit'){ const h = editHit(e); if(h && h.kind === 'v' && S.edit.poly.length > 3) out.push({t: i18n('Delete the point'), f: () => editDelete(h.i)}); return out; }
      if(S.mode || !EDIT()) return out;
      const ic = hit && hit.closest ? hit.closest('[data-id]') : null, it = ic && data.items.find(i => i.id === ic.dataset.id);
      if(it){
        const cand = cands.find(c => c.id === it.dev) || {};
        if(it.kind === 'load') out.push({t: i18n('Link'), f: () => linkSheet(it)}, {t: i18n('Rename'), f: () => renameLoad(it)});
        else if(['switch', 'dimmer', 'socket'].includes(cand.category)) out.push({t: i18n('What it turns on'), f: () => drivesSheet(it)});
        if(it.kind === 'device' && it.dev.startsWith('thread:')) out.push({t: i18n('Rename'), f: () => renameNode(it)});
        if(!it.path) out.push({t: i18n('Move'), f: () => { S.mode = 'move'; S.pending = it; draw(); }});
        if(it.kind === 'device') out.push({t: i18n('Blink'), f: () => blink(it)});
        out.push('-', {t: i18n('Remove'), red: true, f: () => removeItem(it)});
        return out;
      }
      const z = zoneAt(at);
      if(z) out.push({t: i18n('Rename'), f: () => zoneSheet(z)}, {t: i18n('Change the outline'), f: () => startEdit(z)}, {t: i18n('Merge with...'), f: () => mergeSheet(z)}, {t: i18n('Delete the room'), red: true, f: () => delRoom(z)}, '-');
      out.push({t: i18n('Place a device here'), f: () => spotSheet(at)}, {t: i18n('New lamp here'), f: () => newLoadSheet(at, 'lamp')}, {t: i18n('New room here'), f: () => newRoomSheet(at)});
      return out;
    }
    view.addEventListener('contextmenu', e => { e.preventDefault(); openCtx(e, ctxEntries(e)); });
    // a new room starts as a small rectangle at the spot and is edited like any other
    function newRoomSheet(at){
      const names = rooms.map(r => r.name || r.id).filter(n => !data.rooms.some(z => z.name === n));
      openSheet(`<h3 style="margin:0 0 8px">${esc(i18n('New room'))}</h3>${names.map(n => row(n, showName(n))).join('')}<div class="row"><input class="askin" data-s="rname" placeholder="${esc(i18n('Name'))}">
        <button class="dlg-btn primary" data-s="rok">${esc(i18n('Create'))}</button></div>`);
      const make = n => {
        const p = plan(), hw = 0.05, hh = hw * p.w / p.h, x0 = clamp(at.x, hw, 1 - hw), y0 = clamp(at.y, hh, 1 - hh);
        startEdit({id: uid(), name: n, house_room: (rooms.find(r => (r.name || r.id) === n) || {}).id || '', poly: [{x: x0 - hw, y: y0 - hh}, {x: x0 + hw, y: y0 - hh}, {x: x0 + hw, y: y0 + hh}, {x: x0 - hw, y: y0 + hh}]}, true);
      };
      sheet.onclick = ev => { const r = ev.target.closest('[data-pick]'); if(r) make(r.dataset.pick); };
      sheet.querySelector('[data-s="rok"]').onclick = () => { const n = sheet.querySelector('[data-s="rname"]').value.trim(); if(n) make(n); };
    }

