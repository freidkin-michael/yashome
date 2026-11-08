    // ---- zones: outlines the owner names; the name is the label and the dashboard room ----
    const inPoly = (pts, x, y) => {
      let inside = false;
      for(let i = 0, j = pts.length - 1; i < pts.length; j = i++)
        if((pts[i].y > y) !== (pts[j].y > y) && x < (pts[j].x - pts[i].x) * (y - pts[i].y) / ((pts[j].y - pts[i].y) || 1e-12) + pts[i].x) inside = !inside;
      return inside;
    };
    const polyArea = pts => Math.abs(pts.reduce((a, p, i) => a + p.x * pts[(i + 1) % pts.length].y - pts[(i + 1) % pts.length].x * p.y, 0)) / 2;
    const zoneAt = at => data.rooms.filter(z => inPoly(z.poly, at.x, at.y)).sort((a, b) => polyArea(a.poly) - polyArea(b.poly))[0] || null;
    const labelCache = new Map();
    function labelOf(z){                                               // {x, y, w, h, size, vert} in fractions; the visual centre of the free floor (outline minus walls), upright or turned 90 degrees
      const p = plan(), W = p ? p.w : 800, H = p ? p.h : 400;
      const shownIcons = [...((q('icons') || {querySelectorAll: () => []}).querySelectorAll('[data-id],[data-cluster]'))].filter(e => e.style.display !== 'none' && e.style.left);
      const icons = shownIcons.length ? shownIcons.map(e => ({x: parseFloat(e.style.left) / 100 * W, y: parseFloat(e.style.top) / 100 * H}))   // what is on the screen: icons, badges, a fan
        : data.items.filter(i => !i.path).map(i => ({x: i.x * W, y: i.y * H}));
      for(const wl of data.walls){ const n = Math.max(1, Math.ceil(Math.hypot((wl.b[0] - wl.a[0]) * W, (wl.b[1] - wl.a[1]) * H) / 6));     // free walls and link lines are in the way too
        for(let k = 0; k <= n; k++) icons.push({x: (wl.a[0] + (wl.b[0] - wl.a[0]) * k / n) * W, y: (wl.a[1] + (wl.b[1] - wl.a[1]) * k / n) * H}); }
      for(const l of ((q('svg') || {querySelectorAll: () => []}).querySelectorAll('line[data-a]'))){
        if(l.style.display === 'none') continue;
        const x1 = +l.getAttribute('x1'), y1 = +l.getAttribute('y1'), x2 = +l.getAttribute('x2'), y2 = +l.getAttribute('y2'), n = Math.max(1, Math.ceil(Math.hypot(x2 - x1, y2 - y1) / 6));
        for(let k = 0; k <= n; k++) icons.push({x: x1 + (x2 - x1) * k / n, y: y1 + (y2 - y1) * k / n});
      }
      if(RO){                                                          // the demo: doors with their swing, windows and LED strips are in the way too
        const lr = 6 / (S.scale || 1);                                 // a line keeps a name 6 px off, not an icon's berth
        const along = (a, b) => { const n = Math.max(1, Math.ceil(Math.hypot(b.x - a.x, b.y - a.y) / 6)); for(let k = 0; k <= n; k++) icons.push({x: a.x + (b.x - a.x) * k / n, y: a.y + (b.y - a.y) * k / n, r: lr}); };
        for(const o of data.openings){
          const L = opAB(o); if(!L) continue;
          const {A, B} = L, dx = B.x - A.x, dy = B.y - A.y, len = Math.hypot(dx, dy) || 1, sg = o.side ? -1 : 1, nx = -dy / len * sg, ny = dx / len * sg;
          const deep = o.kind === 'door' && o.open !== 'slide' ? len : 12;
          for(let k = 0; k <= 4; k++) along({x: A.x + nx * deep * k / 4, y: A.y + ny * deep * k / 4}, {x: B.x + nx * deep * k / 4, y: B.y + ny * deep * k / 4});
        }
        for(const it of data.items) (it.path || []).forEach((pt, i, a) => { if(i) along({x: a[i - 1].x * W, y: a[i - 1].y * H}, {x: pt.x * W, y: pt.y * H}); });
      }
      const ir = Math.max(0.012 * W, iconPx() / (S.scale || 1) * 0.6), temp = !!z.house_room;
      let tempOn = temp;
      const minFs = RO ? 8.5 / (S.scale || 1) : 7;                     // the demo: never smaller than the screen shows (8 px)
      const pl = z.poly.map(a => ({x: a.x * W, y: a.y * H}));
      const xs = pl.map(a => a.x), ys = pl.map(a => a.y);
      const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
      const mine = icons.filter(i => i.x > x0 - ir && i.x < x1 + ir && i.y > y0 - ir && i.y < y1 + ir);      // only what lies over the room can be in its name's way
      icons.length = 0; icons.push(...mine);
      const key = JSON.stringify([z.poly, z.name, W, H, S.rot, walls.length, icons.map(i => [Math.round(i.x), Math.round(i.y)]), Math.round(ir), temp, RO ? Math.round(S.scale * 50) : 0]);
      const hit = labelCache.get(z); if(hit && hit.key === key) return hit.l;
      const near = walls.filter(r => r.x1 > x0 - 60 && r.x0 < x1 + 60 && r.y1 > y0 - 60 && r.y0 < y1 + 60);
      const inWall = (x, y) => near.some(r => x > r.x0 && x < r.x1 && y > r.y0 && y < r.y1);
      const free = (x, y) => inPoly(pl, x, y) && !inWall(x, y);
      const segD = (px, py, ax, ay, bx, by) => { const dx = bx - ax, dy = by - ay, l2 = dx * dx + dy * dy || 1, t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / l2)); return Math.hypot(px - ax - t * dx, py - ay - t * dy); };
      const clear = (x, y) => { let d = 1e9;                           // the distance to the nearest outline edge or wall
        for(let i = 0, j = pl.length - 1; i < pl.length; j = i++) d = Math.min(d, segD(x, y, pl[j].x, pl[j].y, pl[i].x, pl[i].y));
        for(const r of near) d = Math.min(d, Math.hypot(Math.max(r.x0 - x, 0, x - r.x1), Math.max(r.y0 - y, 0, y - r.y1)));
        return d; };
      const cells = [], step = Math.max(1, Math.max(x1 - x0, y1 - y0) / 64);
      let best = {x: (x0 + x1) / 2, y: (y0 + y1) / 2, d: -1};
      for(let x = x0; x <= x1; x += step) for(let y = y0; y <= y1; y += step){
        if(!free(x, y)) continue;
        const d = clear(x, y); cells.push({x, y, d}); if(d > best.d) best = {x, y, d};
      }
      const mx = cells.reduce((a, c) => a + c.x, 0) / (cells.length || 1), my = cells.reduce((a, c) => a + c.y, 0) / (cells.length || 1);
      const core = cells.filter(c => c.d >= best.d * 0.9);             // the plateau of the pole: the one nearest the middle of the floor
      if(core.length) best = core.reduce((u, v) => Math.hypot(u.x - mx, u.y - my) <= Math.hypot(v.x - mx, v.y - my) ? u : v);
      const reach = (c, dx, dy) => { let n = 0; while(n < 600 && free(c.x + dx * n, c.y + dy * n)) n++; return n; };      // the free run from a point, in plan units
      const span = (c, dx, dy) => Math.min(reach(c, dx, dy), reach(c, -dx, -dy)) * 2;                                   // centred on the point
      const len = showName(z.name).length * (RO ? 0.7 : 0.62);                   // the width of the text per unit of font size (the demo: with a margin)
      const sizeFor = c => { const sx = span(c, 1, 0), sy = span(c, 0, 1), sh = S.rot ? sy : sx, sv = S.rot ? sx : sy;      // the spans as they lie on the screen
        const ok = sh * 0.9 >= len * 9 || sv <= sh;                    // a narrow room: the long side carries the text
        return {vert: !ok, size: Math.max(7, Math.min(RO ? 34 : 17, (ok ? sh : sv) * 0.9 / Math.max(3, len)))}; };      // the demo: names a phone can read
      const below = f => tempOn && !f.vert ? f.size * 1.5 : 0;           // the temperature line under the name
      const boxOf = (c, f) => { const tw = len * f.size, th = f.size * 1.1 + below(f), tall = f.vert !== !!S.rot; return tall ? {hw: th / 2, hh: tw / 2} : {hw: tw / 2, hh: th / 2}; };      // the box in plan units
      const gap = RO ? ir + 4 / (S.scale || 1) : ir;                   // the demo keeps 4 px more around icons and badges
      const mid = (c, f) => S.rot ? [c.x + below(f) / 2, c.y] : [c.x, c.y + below(f) / 2];      // the middle of name and temperature
      const clashes = (c, f) => { const bx = boxOf(c, f), [cx, cy] = mid(c, f); return icons.some(i => Math.abs(i.x - cx) < bx.hw + (i.r || gap) && Math.abs(i.y - cy) < bx.hh + (i.r || gap)); };
      const fits = (c, g) => { const bx = boxOf(c, g), [cx, cy] = mid(c, g);          // the demo: the whole box stays in its room
        return !RO || [[-1, -1], [1, -1], [-1, 1], [1, 1], [0, -1], [0, 1], [-1, 0], [1, 0]].every(([a, b]) => {
          const x = cx + a * bx.hw, y = cy + b * bx.hh; return free(x, y) && clear(x, y) >= 9 / (S.scale || 1); }); };      // 9 px off the walls
      const bad = (c, g) => clashes(c, g) || !fits(c, g);
      let f = sizeFor(best), pick = best, nameless = false;
      if(bad(best, f)){                                                // an icon on the spot: the nearest free spot of the floor, else one font step less
        const steps = [[1, 0.25], [0.85, 0.25], [0.7, 0.5], [0.55, 0.5], ...(RO ? [[0.5, 1], [0.4, 1]] : [])];      // the demo: down to the house's size anywhere
        let found = false;
        for(const [k, far] of steps){      // near the centre first, then smaller, then anywhere in the room
          const g = {vert: f.vert, size: Math.max(minFs, f.size * k)};
          const cand = cells.filter(c => c.d >= Math.min(best.d, g.size * 0.7) && !bad(c, g) && Math.hypot(c.x - best.x, c.y - best.y) <= far * Math.max(x1 - x0, y1 - y0)).sort((u, v) => Math.hypot(u.x - best.x, u.y - best.y) - Math.hypot(v.x - best.x, v.y - best.y))[0];
          if(cand){ pick = cand; f = g; found = true; break; }
        }
        if(RO && !found && temp){                                      // the name alone at the house's size, anywhere in the room
          tempOn = false;
          const g = {vert: f.vert, size: Math.max(minFs, f.size * 0.5)};
          const cand = cells.filter(c => !bad(c, g)).sort((u, v) => Math.hypot(u.x - best.x, u.y - best.y) - Math.hypot(v.x - best.x, v.y - best.y))[0];
          if(cand){ pick = cand; f = g; found = true; } else tempOn = temp;
        }
        if(RO && !found){ nameless = true; f = {vert: false, size: Math.max(7, f.size * 0.5)}; }       // no free spot: the temperature alone
      }
      const l = {x: pick.x / W, y: pick.y / H, w: len * f.size / W, size: f.size, vert: f.vert, nameless, notemp: temp && !tempOn};
      labelCache.set(z, {key, l}); return l;
    }
    const labelHit = e => { const p = plan(); if(!p) return null;                 // the label is upright on the screen, so it is tested there
      for(const z of data.rooms){
        const l = labelOf(z), [sx, sy] = planToScreen(l.x, l.y);
        const hw = l.w * p.w * S.scale / 2 + 6, hh = l.size * S.scale / 2 + 6, rot = l.vert;                                             // on the screen the text is vertical exactly when vert
        if(Math.abs(e.clientX - sx) < (rot ? hh : hw) && Math.abs(e.clientY - sy) < (rot ? hw : hh)) return z;
      }
      return null; };
    function mergeSheet(z){
      const others = data.rooms.filter(o => o !== z && o.name !== z.name);
      openSheet(`<h3 style="margin:0 0 8px">${esc(i18n('Merge with...'))}</h3>${others.map((o, i) => row(String(i), showName(o.name))).join('') || `<div class="bindcaption">${esc(i18n('Nothing left'))}</div>`}`);
      sheet.onclick = ev => { const r = ev.target.closest('[data-pick]'); if(!r) return; const o = others[+r.dataset.pick]; z.name = o.name; z.house_room = o.house_room || ''; closeSheet(); changed(); };   // one name = one room, two outlines
    }
    // the room goes with its outline (every outline of it), after the same question as on its tab; one not saved yet just goes.
    // Not undoable, so never mixed with edits not saved yet: those are saved or cancelled first, never saved here.
    async function delRoom(z){
      if(!z.house_room){ data.rooms = data.rooms.filter(o => o !== z); changed(); return; }
      if(S.dirty || S.saving || S.edit){ q('state').textContent = i18n('Save or cancel the edits first'); return; }
      const room = rooms.find(r => r.id === z.house_room) || {id: z.house_room, name: z.name};
      if(!Home.confirmRoomDelete || !await Home.confirmRoomDelete(room)) return;
      try {
        await Home.api('/api/rooms/' + encodeURIComponent(z.house_room), {method: 'DELETE'});
        const srv = await Home.api('/api/map');
        Object.assign(data, {rev: srv.rev, rooms: srv.rooms, openings: srv.openings}); base = snap();
        rooms = await Home.api('/api/rooms').catch(() => rooms);
        if(Home.refreshTabs) Home.refreshTabs();
        draw();
      } catch(e){ q('state').textContent = e.message || String(e); }
    }

    function zoneSheet(z){
      setTimeout(() => { const l = labelOf(z); reveal(l.x, l.y); }, 0);
      const room = rooms.find(r => r.id === z.house_room), devs = ((room && room.devices) || []).map(d => dispName({id: d, name: d}));
      openSheet(`<div style="display:flex;justify-content:space-between;align-items:center"><h3 style="margin:0">${esc(i18n('Zone'))}</h3><button class="dlg-btn" data-s="close">&times;</button></div>
        <div class="row"><input class="askin" data-s="zname" value="${esc(z.name)}" style="width:100%;box-sizing:border-box"></div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px"><button class="dlg-btn primary" data-s="rename">${esc(i18n('Rename'))}</button>
          <button class="dlg-btn" data-s="merge">${esc(i18n('Merge with...'))}</button>
          <button class="dlg-btn" data-s="shape">${esc(i18n('Change the outline'))}</button>${z.house_room && window.openRoomSensors ? `<button class="dlg-btn" data-s="sensors">${esc(i18n('Thermometer\u2026'))}</button>` : ''}<button class="dlg-btn" data-s="del" style="color:#e5484d;border-color:#e5484d">${esc(i18n('Delete the room'))}</button></div><div data-s="msg" class="bindcaption" style="margin-top:6px"></div>
        ${devs.length ? `<div class="bindcaption" style="margin-top:10px">${esc(i18n('In this room'))}: ${esc(devs.join(', '))}</div>` : ''}`);
      const msg = t => { sheet.querySelector('[data-s="msg"]').textContent = t; };
      sheet.querySelector('[data-s="close"]').onclick = closeSheet;
      sheet.querySelector('[data-s="rename"]').onclick = () => {
        const n = sheet.querySelector('[data-s="zname"]').value.trim();
        if(!n || n === z.name) return;
        if(data.rooms.some(o => o !== z && o.name.toLowerCase() === n.toLowerCase())) return msg(i18n('A zone with this name exists: use Merge'));
        if(rooms.some(r => r.id !== z.house_room && String(r.name).toLowerCase() === n.toLowerCase())) return msg(i18n('A room with this name exists already'));
        z.name = n; closeSheet(); changed();
      };
      sheet.querySelector('[data-s="merge"]').onclick = () => mergeSheet(z);
      sheet.querySelector('[data-s="shape"]').onclick = () => startEdit(z);
      sheet.querySelector('[data-s="del"]').onclick = () => { closeSheet(); delRoom(z); };
      const sn = sheet.querySelector('[data-s="sensors"]'); if(sn) sn.onclick = () => { closeSheet(); window.openRoomSensors(z.house_room); };     // the room's thermometer
    }

    // ---- the outline of a zone: drag a corner, add one at the "+" of an edge, delete one, undo and redo; Done saves once, Cancel puts everything back ----
    const simplePoly = pts => {                                          // the same rule as the house: no edge crosses another, and the outline has an area
      const n = pts.length, cr = (o, a, b) => (a.x - o.x) * (b.y - o.y) - (a.y - o.y) * (b.x - o.x);
      const on = (a, b, c) => Math.abs(cr(a, b, c)) < 1e-12 && Math.min(a.x, b.x) - 1e-12 <= c.x && c.x <= Math.max(a.x, b.x) + 1e-12 && Math.min(a.y, b.y) - 1e-12 <= c.y && c.y <= Math.max(a.y, b.y) + 1e-12;
      const hit = (p, q, r, s) => { const d1 = cr(p, q, r), d2 = cr(p, q, s), d3 = cr(r, s, p), d4 = cr(r, s, q);
        return ((d1 > 0) !== (d2 > 0) && (d3 > 0) !== (d4 > 0) && d1 && d2 && d3 && d4) || on(p, q, r) || on(p, q, s) || on(r, s, p) || on(r, s, q); };
      for(let i = 0; i < n; i++) for(let j = i + 1; j < n; j++){
        if(j === i + 1 || (i === 0 && j === n - 1)) continue;
        if(hit(pts[i], pts[(i + 1) % n], pts[j], pts[(j + 1) % n])) return false;
      }
      return polyArea(pts) > 1e-6;
    };
    // a zone edge is a wall (a thick line) or open (a thin dashed border: an open-plan kitchen); walls not marked yet: nothing is drawn
    function edgeLines(poly, walls, w, h, wallColour, openColour){
      if(!walls || walls.length !== poly.length) return '';
      return poly.map((a, i) => { const b = poly[(i + 1) % poly.length];
        return walls[i] ? `<line x1="${a.x * w}" y1="${a.y * h}" x2="${b.x * w}" y2="${b.y * h}" stroke="${wallColour}" stroke-width="5" stroke-linecap="round" vector-effect="non-scaling-stroke"/>`
          : `<line x1="${a.x * w}" y1="${a.y * h}" x2="${b.x * w}" y2="${b.y * h}" stroke="${openColour}" stroke-width="1.5" stroke-dasharray="6 5" vector-effect="non-scaling-stroke"/>`; }).join('');
    }
