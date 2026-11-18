    // ---- live state: what every thing is doing now. thingView() is pure; paintState() repaints only the things whose view changed ----
    const kindOf = it => it.kind === 'load' ? it.type : ((cands.find(c => c.id === it.dev) || {}).category || '');
    const clock = ts => { const d = new Date(ts * 1000); return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0'); };
    const num = (x, f = 0) => typeof x === 'number' ? x.toFixed(f) : '';
    const pct = (b) => typeof b === 'number' ? Math.round(b > 100 ? b / 2.55 : b) : null;
    // a plug-in's mark on a device's icon (thread: a Thread router): window.MapMarks = [fn(device id) -> {glyph, title} | null]
    const markOf = it => { if(it.kind !== 'device') return null; for(const f of (window.MapMarks || [])){ try { const m = f(it.dev); if(m) return m; } catch(e){ /* a plug-in's */ } } return null; };
    function thingView(it){
      const V = {tone: '#c9d1dc', glow: 0, badge: '', tip: nameOf(it), bad: false, ring: '', dim: false, glyph: '', mark: markOf(it), on: false};
      if(it.kind === 'device' && !cands.some(c => c.id === it.dev || (c.members || []).includes(it.dev))){   // its device is gone (a removed blaster): a marker
        V.tone = '#555b66'; V.bad = true; V.dim = true; V.tip += ' - ' + i18n('device removed');
        return V;
      }
      if(it.kind === 'device' && (cands.find(c => c.id === it.dev) || {}).stale){   // a plug-in's list from before a restart: known, not read yet
        V.dim = true; V.tip += ' - ' + i18n('not read since the restart');
      }
      if(!S.live) return V;
      const kind = kindOf(it), now = Date.now() / 1000;
      const chans = it.kind === 'load' ? data.links.filter(l => l.load === it.id).map(l => ({dev: l.dev, code: l.code})) : (it.dev.startsWith('panel:') ? [] : [{dev: it.dev, code: ''}]);
      const sts = chans.map(c => ({...c, st: Home.state(c.dev)})).filter(c => c.st);
      if(sts.length && sts.every(c => c.st.online === false)){          // offline: grey, a "!" and when it was last heard
        const seen = Math.max(0, ...sts.map(c => c.st.last_seen || 0));
        const word = sts.some(c => c.st.no_reply) ? 'not answering' : 'no contact';      // asked in vain by its transport
        V.tone = '#555b66'; V.bad = true; V.tip += ' - ' + i18n(word) + (seen ? ' ' + i18n('since') + ' ' + clock(seen) : '');
        return V;
      }
      const seen = Math.max(0, ...sts.map(c => c.st.last_seen || 0));
      if(seen && now - seen > 12 * 3600 && kind !== 'button') V.dim = true;     // heard of long ago: dimmed
      const v = (sts[0] && sts[0].st.values) || {};
      const dv = it.kind === 'device' ? ((Home.devices && Home.devices()) || []).find(x => x.id === it.dev) : null;
      if(dv && dv.ir_power){                     // an IR fixture on a wall switch (a lamp with a fan): the light is the switch's word, the rest what was last SENT
        const fed = ((Home.state(dv.ir_power.device) || {}).values || {})[dv.ir_power.code];
        const sent = Object.keys(v).filter(k => /^sent/.test(k)).sort().map(k => i18n(v[k]));
        V.tone = fed ? '#ffd24d' : '#c9d1dc'; if(fed){ V.glow = 0.6; V.on = true; V.told = true; }
        V.badge = fed === false ? i18n('Off') : sent.join(' ');
        V.tip += ' - ' + (fed === false ? i18n('no power') : fed ? i18n('on') : '') + (sent.length && fed !== false ? ' \u00b7 ' + i18n('sent: {0}', sent.join(', ')) : '');
        return V;
      }
      if(it.kind === 'load'){
        const on = sts.some(c => c.code ? !!(c.st.values || {})[c.code] : Object.values(c.st.values || {}).some(x => x === true));
        let lvl = 1;
        for(const c of sts){ const sfx = (c.code || '').replace(/^state_?/, ''), b = pct((c.st.values || {})[sfx ? 'brightness_' + sfx : 'brightness']); if(b !== null) lvl = Math.max(0.35, b / 100); }
        V.tone = on ? '#ffd24d' : '#c9d1dc'; V.on = on;
        if(on && ['lamp', 'led', 'other'].includes(kind)) V.glow = Math.round((0.25 + 0.6 * lvl) * 100) / 100;
        return V;
      }
      switch(kind){
        case 'switch': case 'dimmer': {
          const keys = Object.keys(v).filter(k => /^state/.test(k)).sort();
          V.badge = keys.map(k => { const sfx = k.replace(/^state_?/, ''), b = pct(v[sfx ? 'brightness_' + sfx : 'brightness']); return v[k] ? (kind === 'dimmer' && b !== null ? b + '%' : '\u25cf') : '\u25cb'; }).join(kind === 'dimmer' ? ' ' : '');
          V.on = keys.some(k => v[k]); V.tone = V.on ? '#3ddc84' : '#c9d1dc'; break;
        }
        case 'socket': V.on = v.state === true || v.state === 'ON'; V.tone = V.on ? '#ffd24d' : '#c9d1dc'; if(typeof v.power === 'number' && v.power >= 1) V.badge = Math.round(v.power) + ' W'; break;
        case 'lock':
          V.glyph = ico(v.locked === false ? 'unlock' : 'lock', 20); V.tone = v.locked === false ? '#ff8a3d' : '#3ddc84';
          if(v.door === 'open'){ V.badge = i18n('open'); V.tone = '#e5484d'; }
          break;
        case 'door': if(v.contact === false || v.door === 'open'){ V.badge = i18n('open'); V.tone = '#e5484d'; } else V.tone = '#3ddc84'; break;
        case 'motion': if(v.occupancy || v.presence){ V.ring = 'pulse'; V.tone = '#3ddc84'; V.on = true; }   // a radar with a thermometer: its reading too
        // falls through
        case 'climate': V.badge = [typeof v.temperature === 'number' ? YDisp.temp(v.temperature, it.dev + '/temperature') + '\u00b0C' : '', typeof v.humidity === 'number' ? YDisp.hum(v.humidity, it.dev + '/humidity') + '%' : ''].filter(Boolean).join('\u00a0\u00a0'); break;   // two no-break spaces: two readings, not one
        case 'ac': if(v.power === true || v.power === 'ON'){ V.on = true; V.tone = v.mode === 'heat' ? '#ff8a3d' : v.mode === 'cool' ? '#4aa3ff' : '#3ddc84'; if(typeof v.temp === 'number') V.badge = num(v.temp) + '\u00b0'; } break;
        case 'tv': if(v.power === true){ V.tone = '#ffd24d'; V.glow = 0.3; V.on = true; } break;
        case 'speaker': {
          const cand = cands.find(c => c.id === it.dev) || {}, spk = Home.state((cand.members || [])[0]) || {};
          if(spk.values && spk.values.now && spk.values.now !== 'idle') V.ring = 'wave'; else if(v.listen) V.ring = 'listen';
          break;
        }
        default: if(sts.length) V.tone = '#c9d1dc';
      }
      return V;
    }
    function iconHTML(it){
      const V = thingView(it), pip = V.on && marksOn(), lifted = lift && lift.active && lift.it === it && lift.i === undefined;
      const cue = V.ring === 'pulse' ? 'animation:mpulse 1.4s infinite;' : V.ring === 'wave' ? 'animation:mwave 1s infinite;' : V.ring === 'listen' ? 'box-shadow:0 0 0 4px rgba(61,220,132,.35);' : '';
      return `<div data-id="${esc(it.id)}" title="${esc(pip && !V.told ? V.tip + ' - ' + i18n('on') : V.tip)}"${V.dim ? ' data-dim="1"' : ''} style="position:absolute;left:${it.x * 100}%;top:${it.y * 100}%;
        transform:translate(-50%,-50%) rotate(calc(var(--rot,0) * -90deg)) scale(var(--inv,1));width:34px;height:34px;border-radius:50%;background:#0f141b;border:3px solid ${V.tone};filter:drop-shadow(0 0 2px rgba(0,0,0,.95));${cue}
        display:flex;align-items:center;justify-content:center;color:#fff;cursor:pointer;touch-action:none;z-index:${V.badge || V.bad ? 3 : 1};${S.pending && S.pending.id === it.id ? 'outline:3px solid #ffb020;' : ''}${lifted ? 'outline:4px solid #ffb020;box-shadow:0 8px 18px rgba(0,0,0,.6);' : ''}">${V.glyph || iconOf(it)}<span style="position:absolute;left:-9px;top:-9px;right:-9px;bottom:-9px;border-radius:50%"></span>
        ${pip ? `<span class="mp" aria-hidden="true" style="position:absolute;right:-5px;bottom:-5px;width:12px;height:12px;border-radius:50%;background:${V.tone};border:2px solid #0f141b"></span>` : ''}
        ${V.badge ? `<span class="mb" style="position:absolute;left:50%;top:100%;transform:translateX(-50%);margin-top:2px;font-size:12px;line-height:14px;white-space:nowrap;background:rgba(0,0,0,.7);color:${V.tone === '#e5484d' ? '#ff9a9a' : '#fff'};padding:0 4px;border-radius:6px">${esc(V.badge)}</span>` : ''}
        <span class="mn${standalone(it) ? ' always' : ''}" style="position:absolute;left:50%;top:calc(100% + ${V.badge ? 16 : 2}px);transform:translateX(-50%);font-size:12px;line-height:14px;white-space:nowrap;color:#cfd8e3;text-shadow:0 0 3px #000,0 0 3px #000">${esc(mapLabel(it))}</span>
        ${V.mark ? `<span title="${esc(V.mark.title || '')}" style="position:absolute;left:-6px;top:-6px;background:#4aa3ff;color:#fff;border-radius:50%;width:16px;height:16px;font-size:12px;line-height:16px;text-align:center;font-weight:700">${esc(V.mark.glyph || '')}</span>` : ''}
        ${V.bad ? '<span style="position:absolute;right:-6px;top:-6px;background:#e5484d;color:#fff;border-radius:50%;width:16px;height:16px;font-size:12px;line-height:16px;text-align:center;font-weight:700">!</span>' : ''}</div>`;
    }
    function glowSVG(){                                                  // a soft warm light around each lamp that is on
      const p = plan(), w = p ? p.w : 800, h = p ? p.h : 400;
      return data.items.map(it => { const g = thingView(it).glow; return g ? `<circle data-i="${esc(it.id)}" cx="${it.x * w}" cy="${it.y * h}" r="${w * 0.045}" fill="url(#mglow)" opacity="${g}"/>` : ''; }).join('');
    }
    const tempOf = rid => { const c = Home.roomClimate ? Home.roomClimate(rid) : null; return c ? c.value + '\u00b0' : ''; };
    const roomTemp = z => tempOf(z.house_room);
    // phones: each in the room the house made of the beacons it hears (GET /api/map/phones), a phone badge with its
    // owner's name under the room's name and temperature; only with State on, never in a scene or the public demo
    const PHONE = '<svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2"><rect x="7" y="2" width="10" height="20" rx="2"/><path d="M11 18h2"/></svg>';
    async function loadPeople(){
      if(S.peopleOff || document.hidden) return;                      // no right to the list (it stays off), or a tab nobody looks at
      try { S.people = ((await Home.api('/api/map/phones')) || []).map(p => ({name: p.name, room: p.room_id})); }
      catch(e){ S.people = []; if(e.status === 403 || e.message === '401') S.peopleOff = true; }      // the core's 401 is a bare Error('401')
      drawPeople();
    }
    function drawPeople(){
      const icons = q('icons'), p = plan();
      if(!icons) return;
      icons.querySelectorAll('[data-person]').forEach(e => e.remove());
      if(!S.live || !p || SHOW_ONLY || RO) return;
      const by = new Map();
      for(const x of S.people || []) by.set(x.room, (by.get(x.room) || []).concat(x.name));
      for(const [room, names] of by){
        const z = data.rooms.find(r => r.house_room === room);
        if(!z) continue;
        const l = labelOf(z), dn = l.size * 2.4;                                      // under the name and its temperature line
        const el = document.createElement('div');
        el.dataset.person = room;
        el.title = names.join(', ');
        el.style.cssText = `position:absolute;left:${(l.x + (S.rot ? dn / p.w : 0)) * 100}%;top:${(l.y + (S.rot ? 0 : dn / p.h)) * 100}%;transform:translate(-50%,-50%) rotate(calc(var(--rot,0) * -90deg)) scale(var(--inv,1));display:flex;align-items:center;gap:4px;padding:2px 8px;border-radius:12px;background:#1f6f5c;color:#fff;font-size:12px;white-space:nowrap;pointer-events:none;z-index:3`;
        el.innerHTML = PHONE + esc(names.join(', '));
        icons.appendChild(el);
      }
    }
    function paintState(){                                               // only the things whose view changed are repainted
      let strip = false, glow = false;
      for(const it of data.items){
        const sig = JSON.stringify(thingView(it));
        if(S.sig[it.id] === sig) continue;
        S.sig[it.id] = sig;
        if(it.path) { strip = true; continue; }
        glow = true;
        const el = q('icons').querySelector(`[data-id="${CSS.escape(it.id)}"]`);
        if(el) el.outerHTML = iconHTML(it);
      }
      q('svg').querySelectorAll('text[data-rt]').forEach(t => { t.textContent = tempOf(t.dataset.rt); });
      if(glow) layoutClusters(iconPx());
      if(strip){ draw(); return; }
      const gg = q('svg').querySelector('[data-glow]');
      if(glow && gg) gg.innerHTML = glowSVG();
    }

    const nearOnPath = (path, qx, qy, w, h) => {                                     // the point of the strip's polyline nearest to (qx, qy)
      let best = [path[0].x * w, path[0].y * h], bd = 1e18;
      for(let i = 0; i + 1 < path.length; i++){
        const ax = path[i].x * w, ay = path[i].y * h, vx = path[i + 1].x * w - ax, vy = path[i + 1].y * h - ay, t = Math.max(0, Math.min(1, ((qx - ax) * vx + (qy - ay) * vy) / (vx * vx + vy * vy || 1)));
        const fx = ax + t * vx, fy = ay + t * vy, d = (qx - fx) ** 2 + (qy - fy) ** 2; if(d < bd){ bd = d; best = [fx, fy]; }
      }
      return best;
    };
