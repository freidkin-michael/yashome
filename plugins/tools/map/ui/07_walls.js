    // ---- free walls (inside a zone), doors and windows (on any wall); the "Walls" tool ----
    const opAB = o => { const p = plan(); return p ? {A: {x: o.a[0] * p.w, y: o.a[1] * p.h}, B: {x: o.b[0] * p.w, y: o.b[1] * p.h}} : null; };     // plan units
    // a window: a gap with a thin double line; a swing door: its leaf and a quarter circle; a sliding door: a leaf beside the gap and an arrow
    function openingSVG(o){
      const L = opAB(o); if(!L) return '';
      const {A, B} = L, dx = B.x - A.x, dy = B.y - A.y, len = Math.hypot(dx, dy) || 1, sgn = o.side ? -1 : 1, nx = -dy / len * sgn, ny = dx / len * sgn;
      const hi = S.mode === 'opening' || S.mode === 'wall' ? '#ffb020' : '#cfd8e3';
      let g = `<line x1="${A.x}" y1="${A.y}" x2="${B.x}" y2="${B.y}" stroke="#0b0e13" stroke-width="9" vector-effect="non-scaling-stroke"/>`;
      if(o.kind === 'window'){
        for(const k of [-1.6, 1.6]) g += `<line x1="${A.x + nx * k}" y1="${A.y + ny * k}" x2="${B.x + nx * k}" y2="${B.y + ny * k}" stroke="${hi}" stroke-width="1.3" vector-effect="non-scaling-stroke"/>`;
      } else if(o.open === 'slide'){
        const off = Math.min(6, len * 0.15), ux = dx / len, uy = dy / len, E = {x: A.x + dx * 0.7 + nx * off, y: A.y + dy * 0.7 + ny * off}, aw = Math.min(6, len * 0.2);
        g += `<line x1="${A.x + nx * off}" y1="${A.y + ny * off}" x2="${E.x}" y2="${E.y}" stroke="${hi}" stroke-width="2.2" vector-effect="non-scaling-stroke"/>`;
        g += `<path d="M${E.x + ux * aw * 1.4},${E.y + uy * aw * 1.4} m${-ux * aw - nx * aw * .5},${-uy * aw - ny * aw * .5} l${ux * aw + nx * aw * .5},${uy * aw + ny * aw * .5} l${-ux * aw + nx * aw * .5},${-uy * aw + ny * aw * .5}" fill="none" stroke="${hi}" stroke-width="1.4" vector-effect="non-scaling-stroke"/>`;
      } else {
        const H = o.open === 'right' ? B : A, E = o.open === 'right' ? A : B, T = {x: H.x + nx * len, y: H.y + ny * len};
        const sweep = (T.x - H.x) * (E.y - H.y) - (T.y - H.y) * (E.x - H.x) > 0 ? 1 : 0;
        g += `<path d="M${H.x},${H.y} L${T.x},${T.y} A${len},${len} 0 0 ${sweep} ${E.x},${E.y}" fill="none" stroke="${hi}" stroke-width="1.2" vector-effect="non-scaling-stroke"/>`;
      }
      if(S.opSel === o.id){                                             // the one being changed: its ends and middle are handles
        const r = 7 / S.scale, M = {x: (A.x + B.x) / 2, y: (A.y + B.y) / 2};
        for(const P of [A, B]) g += `<circle cx="${P.x}" cy="${P.y}" r="${r}" fill="#ffb020" stroke="#0b0e13" stroke-width="1.5" vector-effect="non-scaling-stroke"/>`;
        g += `<rect x="${M.x - r}" y="${M.y - r}" width="${2 * r}" height="${2 * r}" rx="${r * 0.3}" fill="#ffb020" stroke="#0b0e13" stroke-width="1.5" vector-effect="non-scaling-stroke"/>`;
      }
      return `<g data-op="${esc(o.id)}">${g}</g>`;
    }
    // a handle of the selected opening under the pointer: 'a', 'b' (its ends: the width) or 'm' (its middle: along the wall)
    function opHandle(e){
      const o = S.opSel && data.openings.find(x => x.id === S.opSel); if(!o) return null;
      const near = (x, y) => { const [sx, sy] = planToScreen(x, y); return Math.hypot(sx - e.clientX, sy - e.clientY) < 16; };
      if(near(o.a[0], o.a[1])) return {o, which: 'a'};
      if(near(o.b[0], o.b[1])) return {o, which: 'b'};
      if(near((o.a[0] + o.b[0]) / 2, (o.a[1] + o.b[1]) / 2)) return {o, which: 'm'};
      return null;
    }
    function opDragTo(D, e){                                           // the pointer projected onto the opening's own line (the wall)
      const p = plan(), q = planXY(e), P = {x: q.x * p.w, y: q.y * p.h}, A0 = {x: D.a[0] * p.w, y: D.a[1] * p.h}, B0 = {x: D.b[0] * p.w, y: D.b[1] * p.h};
      const len = Math.hypot(B0.x - A0.x, B0.y - A0.y) || 1, ux = (B0.x - A0.x) / len, uy = (B0.y - A0.y) / len, min = Math.max(len * 0.15, p.w * 0.01);
      const along = (Q, O) => (Q.x - O.x) * ux + (Q.y - O.y) * uy, at = (O, t) => [+((O.x + ux * t) / p.w).toFixed(6), +((O.y + uy * t) / p.h).toFixed(6)];
      if(D.which === 'm'){ const t = along(P, D.start); D.o.a = at(A0, t); D.o.b = at(B0, t); }
      else if(D.which === 'a'){ const t = Math.min(along(P, A0), len - min); D.o.a = at(A0, t); }
      else { const t = Math.max(along(P, A0), min); D.o.b = at(A0, t); }
    }
    const wallPush = () => { (S.wallHist = S.wallHist || []).push(JSON.stringify({walls: data.walls, openings: data.openings})); S.wallRedo = []; };
    function wallUndo(from, to){
      if(!from || !from.length) return;
      to.push(JSON.stringify({walls: data.walls, openings: data.openings}));
      const o = JSON.parse(from.pop()); data.walls = o.walls; data.openings = o.openings; closeSheet(); changed();
    }
    // every wall line of the map in plan fractions: the zone edges marked as walls and the free walls
    const wallLines = () => [...data.rooms.flatMap(z => z.poly.map((a, i) => (z.walls || [])[i] && z.walls.length === z.poly.length ? {A: a, B: z.poly[(i + 1) % z.poly.length]} : null).filter(Boolean)),
                             ...data.walls.map(wl => ({A: {x: wl.a[0], y: wl.a[1]}, B: {x: wl.b[0], y: wl.b[1]}, wall: wl.id}))];
    // the wall line an opening lies on (plan units): both ends within a unit of it, inside it; null: none
    function wallUnder(o){
      const p = plan(); if(!p) return null;
      const P = q => ({x: q.x * p.w, y: q.y * p.h}), a = P({x: o.a[0], y: o.a[1]}), b = P({x: o.b[0], y: o.b[1]});
      for(const wl of wallLines()){ const A = P(wl.A), B = P(wl.B), dx = B.x - A.x, dy = B.y - A.y, l2 = dx * dx + dy * dy; if(l2 < 1) continue;
        const on = q => { const t = ((q.x - A.x) * dx + (q.y - A.y) * dy) / l2; return t >= -0.01 && t <= 1.01 && Math.abs((q.x - A.x) * dy - (q.y - A.y) * dx) / Math.sqrt(l2) <= 1; };
        if(on(a) && on(b)) return {A, B}; }
      return null;
    }
    const onAnyWall = o => !plan() || !!wallUnder(o);
    // a stroke drawn near a wall lands on it: both ends within 30 screen px of the wall's line, projected onto it; null: no wall there
    function snapOpening(a, b){
      const p = plan(); if(!p) return null;
      const sc = S.scale || 1, P = q => ({x: q.x * p.w, y: q.y * p.h});
      let best = null;
      for(const wl of wallLines()){
        const A = P(wl.A), B = P(wl.B), dx = B.x - A.x, dy = B.y - A.y, l2 = dx * dx + dy * dy; if(l2 < 1) continue;
        const proj = q => { const Q = P(q), t = ((Q.x - A.x) * dx + (Q.y - A.y) * dy) / l2, tc = Math.max(0, Math.min(1, t)); return {t: tc, d: Math.hypot(Q.x - A.x - tc * dx, Q.y - A.y - tc * dy) * sc}; };
        const pa = proj(a), pb = proj(b), d = Math.max(pa.d, pb.d);
        if(d > 30 || (best && d >= best.d)) continue;
        const t0 = Math.min(pa.t, pb.t), t1 = Math.max(pa.t, pb.t);
        if((t1 - t0) * Math.sqrt(l2) < 4) continue;                            // a few units at least: else it was no stroke along the wall
        best = {d, A, B, t0, t1};
      }
      if(!best) return null;
      const at = t => [+((best.A.x + (best.B.x - best.A.x) * t) / p.w).toFixed(6), +((best.A.y + (best.B.y - best.A.y) * t) / p.h).toFixed(6)];
      let ea = at(best.t0), eb = at(best.t1);
      if(eb[0] < ea[0] - 1e-6 || (Math.abs(eb[0] - ea[0]) <= 1e-6 && eb[1] < ea[1])) [ea, eb] = [eb, ea];      // a runs left (or up) of b: "left" and "right" mean the same on every wall
      return {a: ea, b: eb};
    }
    function newOpening(a, b){
      const on = snapOpening(a, b);
      if(!on){ S.opMsg = i18n('Draw it along a wall: a room edge marked as a wall, or a wall inside a room'); draw(); return; }
      S.opMsg = '';
      openingSheet({id: uid(), a: on.a, b: on.b, kind: '', open: 'left', side: false}, true);
    }
    function inSwing(o, e){                                            // a press inside a swing door's quarter circle is on that door
      const L = opAB(o); if(!L || o.kind !== 'door' || o.open === 'slide') return false;
      const p = plan(), q = planXY(e), P = {x: q.x * p.w, y: q.y * p.h}, {A, B} = L, dx = B.x - A.x, dy = B.y - A.y, len = Math.hypot(dx, dy) || 1;
      const sgn = o.side ? -1 : 1, nx = -dy / len * sgn, ny = dx / len * sgn, H = o.open === 'right' ? B : A, E = o.open === 'right' ? A : B;
      const vx = P.x - H.x, vy = P.y - H.y, ux = (E.x - H.x) / len, uy = (E.y - H.y) / len;
      return Math.hypot(vx, vy) <= len * 1.05 && vx * nx + vy * ny >= -len * 0.05 && vx * ux + vy * uy >= -len * 0.05;
    }
    function hitWall(e){                                                // what wall or opening is under the pointer (screen distance)
      const d2 = (A, B) => { const [ax, ay] = planToScreen(A.x, A.y), [bx, by] = planToScreen(B.x, B.y), dx = bx - ax, dy = by - ay, l2 = dx * dx + dy * dy || 1;
        const t = Math.max(0, Math.min(1, ((e.clientX - ax) * dx + (e.clientY - ay) * dy) / l2)); return [Math.hypot(e.clientX - ax - t * dx, e.clientY - ay - t * dy), t]; };
      for(const o of data.openings) if(d2({x: o.a[0], y: o.a[1]}, {x: o.b[0], y: o.b[1]})[0] < 10 || inSwing(o, e)) return {op: o};
      for(const wl of data.walls){ const [d, t] = d2({x: wl.a[0], y: wl.a[1]}, {x: wl.b[0], y: wl.b[1]}); if(d < 9) return {wall: wl.id, t}; }
      return null;
    }
    function wallTap(e, at){
      const h = hitWall(e), p = plan();
      if(h && h.op){ openingSheet(h.op); return; }
      if(h && h.wall && !S.wallStart){ wallSheet(h); return; }
      if(!S.wallStart){ S.wallStart = snapPoint(at, null); draw(); return; }
      const b = snapPoint(at, S.wallStart);
      if(Math.hypot((b.x - S.wallStart.x) * p.w, (b.y - S.wallStart.y) * p.h) >= 3){ wallPush(); data.walls.push({id: uid(), a: [S.wallStart.x, S.wallStart.y], b: [b.x, b.y]}); }
      S.wallStart = null; changed();
    }
    function wallSheet(h){                                              // a tap on a free wall: it goes, with the doors and windows on it
      openSheet(`<div style="display:flex;justify-content:space-between;align-items:center"><h3 style="margin:0">${esc(i18n('Wall'))}</h3><button class="dlg-btn" data-s="close">&times;</button></div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px"><button class="dlg-btn" data-s="delwall" style="color:#e5484d;border-color:#e5484d">${esc(i18n('Remove the wall'))}</button></div>`);
      sheet.querySelector('[data-s="close"]').onclick = closeSheet;
      sheet.querySelector('[data-s="delwall"]').onclick = () => { const wl = data.walls.find(x => x.id === h.wall); wallPush(); data.walls = data.walls.filter(x => x !== wl); closeSheet(); changed(); };      // changed() drops (and counts) the doors on it
    }
    // an opening's sheet: its name, then Apply / Remove / Exit; Window or Door, how a door opens, its width. Nothing changes before
    // Apply (on only with changes; the sheet stays); Exit, Esc or a tap on the plan with edits left asks the house's Save / Don't save /
    // Cancel. A new one (just drawn) is kept only once applied with Window or Door chosen.
    function openingSheet(o, isNew){
      const widthOf = () => { const L = opAB(o); return L ? Math.round(Math.hypot(L.B.x - L.A.x, L.B.y - L.A.y)) : 0; };
      let saved = {kind: isNew ? '' : o.kind, open: o.open || 'left', side: !!o.side, width: widthOf()};
      const D = {...saved}, dirty = () => JSON.stringify(D) !== JSON.stringify(saved), ready = () => !!D.kind;
      S.opSel = isNew ? null : o.id; draw();
      const apply = () => {
        if(!dirty() || !ready()) return false;
        wallPush(); o.kind = D.kind; o.open = D.open; o.side = D.side;
        if(D.width !== saved.width) opSetWidth(o, D.width);
        if(isNew){ data.openings.push(o); isNew = false; }
        changed(); saved = {...D, width: widthOf()}; Object.assign(D, saved); S.opSel = o.id; return true;
      };
      let asking = false;
      const exit = async () => {
        if(asking) return;                                                // the question is up (its own Esc answers it)
        if(!dirty()){ closeSheet(); return; }
        asking = true;
        const a = await (Home.askUnsaved ? Home.askUnsaved() : 'drop');
        asking = false;
        if(S.sheetDirty !== dirty) return;                               // the sheet went meanwhile
        if(a === 'save'){ if(apply()) closeSheet(); else paint(); } else if(a === 'drop') closeSheet();
      };
      const seg = (k, v, label) => `<button class="dlg-btn${D[k] === v ? ' primary' : ''}" data-s="${k}-${v}">${esc(i18n(label))}</button>`;
      const head = t => `title="${esc(i18n(t))}" aria-label="${esc(i18n(t))}"`;
      function paint(){
        openSheet(`<div style="display:flex;align-items:center;gap:6px"><h3 style="margin:0;flex:1;min-width:0">${esc(i18n(D.kind === 'door' ? 'Door' : D.kind === 'window' ? 'Window' : 'Window or door?'))}</h3>
          <button class="dlg-btn primary" data-s="apply" ${head('Apply')} style="padding:4px 8px">${ico('check', 18)}</button>
          <button class="dlg-btn" data-s="del" ${head('Remove')} style="padding:4px 8px;color:#e5484d;border-color:#e5484d">${ico('trash', 18)}</button>
          <button class="dlg-btn" data-s="exit" ${head('Exit')} style="padding:4px 8px">${ico('exit', 18)}</button></div>
          <div style="display:flex;gap:8px;margin:10px 0">${seg('kind', 'window', 'Window')}${seg('kind', 'door', 'Door')}</div>
          ${D.kind === 'door' ? `<div style="display:flex;gap:8px;flex-wrap:wrap;margin:6px 0">${seg('open', 'slide', 'Sliding')}${seg('open', 'left', 'To the left')}${seg('open', 'right', 'To the right')}</div>
            <div style="margin:6px 0"><button class="dlg-btn${D.side ? ' primary' : ''}" data-s="side">${esc(i18n('The other way'))}</button></div>` : ''}
          <div class="row"><span class="rlabel">${esc(i18n('Width'))}</span><input class="askin" type="number" min="4" step="1" data-s="width" value="${D.width}" style="width:7em"></div>
          ${isNew ? '' : `<div class="bindcaption" style="margin-top:8px">${esc(i18n('On the map: drag an end to change its width, the middle to move it along the wall'))}</div>`}`);
        const sq = k => sheet.querySelector(`[data-s="${k}"]`), sync = () => { sq('apply').disabled = !dirty() || !ready(); };
        sync();
        const set = (k, v) => { D[k] = v; paint(); };
        for(const v of ['window', 'door']) sq('kind-' + v).onclick = () => set('kind', v);
        for(const v of ['slide', 'left', 'right']) if(sq('open-' + v)) sq('open-' + v).onclick = () => set('open', v);
        if(sq('side')) sq('side').onclick = () => set('side', !D.side);
        sq('width').oninput = () => { const v = Math.round(+sq('width').value); D.width = v >= 4 ? v : saved.width; sync(); };
        sq('apply').onclick = () => { if(apply()) paint(); };
        sq('exit').onclick = exit;
        sq('del').onclick = () => { if(!isNew){ wallPush(); data.openings = data.openings.filter(x => x !== o); changed(); } closeSheet(); };
        S.sheetDirty = dirty; S.sheetExit = exit;
        S.opResized = x => { if(x !== o) return; const w = widthOf(), same = D.width === saved.width; saved.width = w; if(same) D.width = w; paint(); };   // its ends dragged on the map
      }
      paint();
    }
    // a new width about the opening's middle along its own line, kept inside the wall it lies on (plan units)
    function opSetWidth(o, w){
      const p = plan(), L = opAB(o); if(!p || !L) return;
      const {A, B} = L, len = Math.hypot(B.x - A.x, B.y - A.y) || 1, ux = (B.x - A.x) / len, uy = (B.y - A.y) / len, M = {x: (A.x + B.x) / 2, y: (A.y + B.y) / 2};
      const wl = wallUnder(o), t = Q => (Q.x - M.x) * ux + (Q.y - M.y) * uy, lo = wl ? Math.min(t(wl.A), t(wl.B)) : -Infinity, hi = wl ? Math.max(t(wl.A), t(wl.B)) : Infinity;
      w = Math.max(4, Math.min(w, hi - lo));
      const c = Math.max(lo + w / 2, Math.min(0, hi - w / 2)), at = k => [+((M.x + ux * k) / p.w).toFixed(6), +((M.y + uy * k) / p.h).toFixed(6)];
      o.a = at(c - w / 2); o.b = at(c + w / 2);
    }
    function startEdit(z, isNew){
      S.edit = {z, poly: z.poly.map(p => ({x: p.x, y: p.y})), walls: z.walls && z.walls.length === z.poly.length ? z.walls.slice() : null, hist: [], redo: [], sel: -1, msg: '', isNew: !!isNew};
      S.mode = 'edit'; closeSheet(); draw();
    }
    const editSnap = E => JSON.stringify({poly: E.poly, walls: E.walls});
    const editLoad = (E, t) => { const o = JSON.parse(t); E.poly = o.poly; E.walls = o.walls; };
    const edgeLen = (E, i) => { const p = plan(), a = E.poly[i], b = E.poly[(i + 1) % E.poly.length]; return Math.hypot((b.x - a.x) * p.w, (b.y - a.y) * p.h); };
    const editPush = () => { S.edit.hist.push(editSnap(S.edit)); S.edit.redo = []; };
    function editUndo(){ const E = S.edit; if(!E || !E.hist.length) return; E.redo.push(editSnap(E)); editLoad(E, E.hist.pop()); E.sel = -1; E.msg = ''; draw(); }
    function editRedo(){ const E = S.edit; if(!E || !E.redo.length) return; E.hist.push(editSnap(E)); editLoad(E, E.redo.pop()); E.sel = -1; E.msg = ''; draw(); }
    function editDelete(i){
      const E = S.edit; if(!E || E.poly.length <= 3 || i < 0) return; editPush();
      if(E.walls){ const n = E.poly.length, pre = (i + n - 1) % n; E.walls[pre] = E.walls[pre] || E.walls[i]; E.walls.splice(i, 1); }    // two edges become one: a wall if either was
      E.poly.splice(i, 1); E.sel = -1; E.msg = ''; draw();
    }
    function editWall(i){                                                // a tap on an edge: wall <-> open
      const E = S.edit; editPush();
      E.walls = E.walls || E.poly.map(() => true);
      E.walls[i] = !E.walls[i]; E.sel = -1; draw();
    }
    const sameEdge = (a, b, c, d) => { const eq = (p, q) => Math.abs(p.x - q.x) < 1e-4 && Math.abs(p.y - q.y) < 1e-4; return (eq(a, c) && eq(b, d)) || (eq(a, d) && eq(b, c)); };
    function editDone(){
      const E = S.edit;
      if(!simplePoly(E.poly)){ E.msg = i18n('The outline crosses itself'); draw(); return; }
      E.z.poly = E.poly.map(p => ({x: p.x, y: p.y}));
      if(E.walls){
        E.z.walls = E.walls.slice();
        for(const o of data.rooms){                                      // the neighbour's side of a shared edge says the same
          if(o === E.z) continue;
          o.poly.forEach((a, j) => { const b = o.poly[(j + 1) % o.poly.length];
            E.poly.forEach((c, i) => { if(sameEdge(a, b, c, E.poly[(i + 1) % E.poly.length])){ o.walls = o.walls && o.walls.length === o.poly.length ? o.walls : o.poly.map(() => true); o.walls[j] = E.walls[i]; } }); });
        }
      }
      if(E.isNew) data.rooms.push(E.z);
      S.edit = null; S.mode = ''; changed();
    }
    function editCancel(){ S.edit = null; S.mode = ''; S.drag = null; draw(); }
    function editHit(e){                                                 // a corner within 14 px, else the middle of an edge within 12 px
      const E = S.edit; if(!E) return null;
      let best = null, bd = 14;
      E.poly.forEach((a, i) => { const [x, y] = planToScreen(a.x, a.y), d = Math.hypot(x - e.clientX, y - e.clientY); if(d < bd){ bd = d; best = {kind: 'v', i}; } });
      if(best) return best;
      bd = 12;
      E.poly.forEach((a, i) => { const b = E.poly[(i + 1) % E.poly.length], [x, y] = planToScreen((a.x + b.x) / 2, (a.y + b.y) / 2), d = Math.hypot(x - e.clientX, y - e.clientY); if(d < bd){ bd = d; best = {kind: 'm', i}; } });
      if(best) return best;
      bd = 9;                                                            // else the edge itself: wall or open
      E.poly.forEach((a, i) => { const b = E.poly[(i + 1) % E.poly.length], [ax, ay] = planToScreen(a.x, a.y), [bx, by] = planToScreen(b.x, b.y);
        const dx = bx - ax, dy = by - ay, l2 = dx * dx + dy * dy || 1, t = Math.max(0, Math.min(1, ((e.clientX - ax) * dx + (e.clientY - ay) * dy) / l2));
        const d = Math.hypot(e.clientX - ax - t * dx, e.clientY - ay - t * dy); if(d < bd){ bd = d; best = {kind: 'e', i}; } });
      return best;
    }
    function editGrab(h){                                                // a press on a corner drags it; a press on a "+" makes a corner there and drags that
      const E = S.edit;
      if(h.kind === 'e'){ editWall(h.i); return; }
      if(h.kind === 'm'){ editPush(); const a = E.poly[h.i], b = E.poly[(h.i + 1) % E.poly.length]; E.poly.splice(h.i + 1, 0, {x: (a.x + b.x) / 2, y: (a.y + b.y) / 2}); if(E.walls) E.walls.splice(h.i + 1, 0, E.walls[h.i]); h = {kind: 'v', i: h.i + 1, fresh: true}; }   // both halves keep the edge's mark
      E.sel = h.i; S.drag = {i: h.i, pushed: !!h.fresh, moved: false, fresh: !!h.fresh}; draw();
    }
    function editDrag(e){
      const E = S.edit, d = S.drag;
      if(!d.pushed){ editPush(); d.pushed = true; }
      d.moved = true;
      const n = E.poly.length, prev = E.poly[(d.i + n - 1) % n];
      E.poly[d.i] = snapPoint(planXY(e), prev);                          // onto the walls and to 0 / 90 degrees from the neighbour
      draw();
    }
    document.addEventListener('keydown', e => {
      if(S.mode !== 'edit' || !box.isConnected || /^(INPUT|SELECT|TEXTAREA)$/.test((e.target || {}).tagName || '')) return;
      const k = e.key.toLowerCase();
      if((e.ctrlKey || e.metaKey) && k === 'z' && !e.shiftKey){ e.preventDefault(); editUndo(); }
      else if((e.ctrlKey || e.metaKey) && (k === 'y' || (k === 'z' && e.shiftKey))){ e.preventDefault(); editRedo(); }
      else if(k === 'delete' || k === 'backspace'){ e.preventDefault(); editDelete(S.edit.sel); }
      else if(k === 'escape'){ editCancel(); }
    });

