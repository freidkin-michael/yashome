    // ---- drawing: lines, outlines, icons ----
    // the wires: one source, the wiring's entries (a switch, socket or controller channel -> a device or a load)
    // + the links edited here that the wiring does not have yet: a new link shows at once, not after a reload
    function wireList(){
      const ws = (S.wiring || []).map(e => ({dev: e.switch && e.switch.dev, code: e.switch && e.switch.code, load: e.target && e.target.load, target: e.target && e.target.dev}));
      const key = (load, dev, code, seg) => [load, dev, code, (seg || []).join('-')].join('|');
      const has = new Set((S.wiring || []).filter(e => e.target && e.target.load).map(e => key(e.target.load, e.switch && e.switch.dev, e.switch && e.switch.code, e.target.seg)));
      return ws.concat(S.ownLinks ? data.links.filter(l => !has.has(key(l.load, l.dev, l.code, l.seg))).map(l => ({dev: l.dev, code: l.code, load: l.load})) : []);
    }
    const reloadWiring = async () => { try { const w = await Home.api('/api/wiring'); S.wiring = Array.isArray(w && w.entries) ? w.entries : []; draw(); } catch(e){} };
    function twinOf(it){ return it.kind === 'load' && it.dev ? data.items.find(d => d.kind === 'device' && d.dev === it.dev) || null : null; }
    function draw(){
      ownerTools();
      const p = plan(); const w = p ? p.w : 800, h = p ? p.h : 400;
      const pt = (x, y) => `${x * w},${y * h}`;
      const svg = q('svg'); svg.setAttribute('viewBox', `0 0 ${w} ${h}`);
      let g = `<defs><radialGradient id="mglow"><stop offset="0" stop-color="#ffd24d" stop-opacity=".95"/><stop offset="1" stop-color="#ffb020" stop-opacity="0"/></radialGradient></defs><g data-glow="1">${glowSVG()}</g>`;
      const shown = new Set(), drop = S.drop ? S.drop.z : null;      // where a dragged icon would land (liftTo)
      for(const r of data.rooms){
        if(S.edit && S.edit.z === r) continue;                           // the zone being edited is drawn by the editor below
        g += r === drop ? `<polygon data-drop="${esc(r.id)}" points="${r.poly.map(a => pt(a.x, a.y)).join(' ')}" fill="#ffb020" fill-opacity=".12" stroke="#ffb020" stroke-width="2.5" vector-effect="non-scaling-stroke"/>`
          : `<polygon points="${r.poly.map(a => pt(a.x, a.y)).join(' ')}" fill="none" stroke="#5b8cff" stroke-opacity="${S.edit ? .3 : (S.hoverZone === r ? .55 : 0)}" stroke-width="1.5" stroke-dasharray="4 4" vector-effect="non-scaling-stroke"/>`;
        g += edgeLines(r.poly, r.walls, w, h, '#cfd8e3', '#6b7686');
        if(shown.has(r.name.toLowerCase())) continue;                // two outlines with one name are one room: one label
        shown.add(r.name.toLowerCase());
        const l = labelOf(r); g += `<text data-z="${esc(r.id)}" data-fs="${l.size}" style="transform-box:fill-box;transform-origin:center;transform:rotate(calc(var(--rot,0) * -90deg + ${l.vert ? -90 : 0}deg));letter-spacing:.5px" x="${l.x * w}" y="${l.y * h}" font-size="${l.size}" text-anchor="middle" dominant-baseline="middle" fill="#9fb0c4" fill-opacity=".85" font-weight="600">${esc(showName(r.name))}</text>`;
        if(r.house_room && !l.vert) g += `<text data-zt="${esc(r.id)}" data-rt="${esc(r.house_room)}" data-fs="${l.size * .7}" style="transform-box:fill-box;transform-origin:center;transform:rotate(calc(var(--rot,0) * -90deg))" x="${l.x * w + (S.rot ? l.size * 1.15 : 0)}" y="${l.y * h + (S.rot ? 0 : l.size * 1.15)}" font-size="${l.size * .7}" text-anchor="middle" dominant-baseline="middle" fill="#9fb0c4" fill-opacity=".75">${esc(roomTemp(r))}</text>`;       // the room's temperature, small under its name
      }
      if(drop) g += `<text data-dropname="1" x="${S.drop.x * w}" y="${S.drop.y * h - 26}" text-anchor="middle" fill="#ffb020" font-size="14" font-weight="600" style="paint-order:stroke;stroke:#0d1117;stroke-width:4px">${esc(showName(drop.name))}</text>`;
      for(const wl of data.walls) g += `<line data-w="${esc(wl.id)}" x1="${wl.a[0] * w}" y1="${wl.a[1] * h}" x2="${wl.b[0] * w}" y2="${wl.b[1] * h}" stroke="${S.mode === 'wall' ? '#ffb020' : '#cfd8e3'}" stroke-width="5" stroke-linecap="round" vector-effect="non-scaling-stroke"/>`;
      for(const o of data.openings) g += openingSVG(o);
      if(S.mode === 'opening' && S.opDraw){                                // the stroke being drawn, and where it lands on the wall
        const D = S.opDraw, on = snapOpening(D.a, D.b);
        g += `<line x1="${D.a.x * w}" y1="${D.a.y * h}" x2="${D.b.x * w}" y2="${D.b.y * h}" stroke="#ffb020" stroke-width="2" stroke-dasharray="5 4" vector-effect="non-scaling-stroke"/>`;
        if(on) g += `<line x1="${on.a[0] * w}" y1="${on.a[1] * h}" x2="${on.b[0] * w}" y2="${on.b[1] * h}" stroke="#ffb020" stroke-width="9" stroke-opacity=".6" vector-effect="non-scaling-stroke"/>`;
      }
      if(S.mode === 'wall' && S.wallStart) g += `<circle cx="${S.wallStart.x * w}" cy="${S.wallStart.y * h}" r="6" fill="#ffb020" vector-effect="non-scaling-stroke"/>`;
      for(const it of data.items){                                           // an LED strip: a grey line, then each linked part in the colour of its channel
        if(!(it.path && it.path.length > 1)) continue;
        const sm = it.smooth !== false, st = 'fill="none" stroke-linecap="round" stroke-linejoin="round" vector-effect="non-scaling-stroke"';
        g += `<path d="${pathD(it.path, 0, it.path.length - 1, sm, w, h)}" stroke="#2f3540" style="stroke-width:var(--sw,8)" ${st.replace('vector-effect="non-scaling-stroke"', '')}/>`;
        for(const ln of data.links.filter(l => l.load === it.id)){
          const sg = ln.seg && ln.seg.length === 2 ? ln.seg : [0, it.path.length - 1];
          g += `<path d="${pathD(it.path, sg[0], sg[1], sm, w, h)}" stroke="${ledColour(ln.dev, ln.code)}" style="stroke-width:calc(var(--sw,8) * .62)" ${st.replace('vector-effect="non-scaling-stroke"', '')}/>`;
        }
        g += it.path.map((a, i) => lift && lift.active && lift.it === it && lift.i === i ? `<circle cx="${a.x * w}" cy="${a.y * h}" r="9" fill="#ffb020" stroke="#fff" vector-effect="non-scaling-stroke"/>` : `<circle cx="${a.x * w}" cy="${a.y * h}" r="2.5" fill="#fff" fill-opacity=".6"/>`).join('');
        if(S.mode === 'seg' && S.seg && S.seg.load === it.id) g += it.path.map((a, i) => `<circle cx="${a.x * w}" cy="${a.y * h}" r="6" fill="${S.seg.pts.includes(i) ? '#ffb020' : '#fff'}" stroke="#222" vector-effect="non-scaling-stroke"/>`).join('');
      }
      if(S.mode === 'path' && S.pathItem && S.pathItem.points.length){
        const P = S.pathItem;
        if(P.points.length > 1) g += `<path d="${pathD(P.points, 0, P.points.length - 1, P.smooth, w, h)}" fill="none" stroke="#ffb020" stroke-width="5" stroke-linecap="round" vector-effect="non-scaling-stroke"/>`;
        g += P.points.map(a => `<circle cx="${a.x * w}" cy="${a.y * h}" r="5" fill="#ffb020" vector-effect="non-scaling-stroke"/>`).join('');
        if(S.hover){ const l = P.points[P.points.length - 1]; g += `<line x1="${l.x * w}" y1="${l.y * h}" x2="${S.hover.x * w}" y2="${S.hover.y * h}" stroke="#ffb020" stroke-width="3" stroke-dasharray="6 5" vector-effect="non-scaling-stroke"/><circle cx="${S.hover.x * w}" cy="${S.hover.y * h}" r="6" fill="none" stroke="#ffb020" vector-effect="non-scaling-stroke"/>`; }
      }
      if(S.edit){                                                        // the outline: edges, "+" at the middle of each, a handle at each corner
        const E = S.edit, n = E.poly.length;
        g += `<polygon points="${E.poly.map(a => pt(a.x, a.y)).join(' ')}" fill="rgba(255,176,32,.12)" stroke="none"/>`;
        g += edgeLines(E.poly, E.walls || E.poly.map(() => true), w, h, '#ffb020', '#ffb020');
        for(let i = 0; i < n; i++){
          const a = E.poly[i], b = E.poly[(i + 1) % n], mx = (a.x + b.x) / 2 * w, my = (a.y + b.y) / 2 * h;
          g += `<g style="transform:translate(${mx}px,${my}px) scale(var(--hs))"><circle r="6" fill="#0f141b" stroke="#ffb020" stroke-width="1.5"/><path d="M-3 0H3M0 -3V3" stroke="#ffb020" stroke-width="1.5"/></g>`;
        }
        E.poly.forEach((a, i) => { g += `<circle style="transform:translate(${a.x * w}px,${a.y * h}px) scale(var(--hs))" r="7" fill="${i === E.sel ? '#ffb020' : '#fff'}" stroke="#222" stroke-width="1.5"/>`; });
      }
      if(S.snapHi && S.snapHi.length && ((S.mode === 'path' && S.hover) || (lift && lift.active) || S.drag))       // the edge the point would stick to
        g += S.snapHi.map(e => `<line x1="${e.ax}" y1="${e.ay}" x2="${e.bx}" y2="${e.by}" stroke="#ffb020" stroke-width="3" stroke-opacity=".85" stroke-linecap="round" vector-effect="non-scaling-stroke"/>`).join('');
      const byDev = new Map([...data.items.filter(i => i.kind === 'load' && i.dev && !twinOf(i)), ...data.items.filter(i => i.kind === 'device')].map(i => [i.dev, i]));   // a load bound to a device with no card of its own stands for it
      const byLoad = new Map(data.items.map(i => [i.id, twinOf(i) || i]));       // a load bound to its device is drawn as that device
      // a solid line is a physical wire: from a switch, socket or controller to what it feeds (one list: the wiring, a load or a device at its end)
      const wires = wireList().map(e => ({a: byDev.get(e.dev), b: e.load ? byLoad.get(e.load) : byDev.get(e.target)})).filter(x => x.a && x.b && x.a !== x.b);
      if(S.wires) for(const {a, b} of wires){
        const strip = b.path && b.path.length > 1, e = strip ? nearOnPath(b.path, a.x * w, a.y * h, w, h) : [b.x * w, b.y * h];       // a strip: from its nearest point, not along it
        g += `<line data-a="${esc(b.id)}" data-b="${esc(a.id)}" x1="${e[0]}" y1="${e[1]}" x2="${a.x * w}" y2="${a.y * h}" stroke="#5b8cff" stroke-width="${strip ? 1.2 : 2}" vector-effect="non-scaling-stroke"/>`;
      }
      // a dashed line is IR from a blaster to what it drives; a rule or a panel gets no line (the device window lists them)
      if(S.radio) for(const l of S.auto.filter(x => x.via === 'ir')){
        const a = byDev.get(l.from), b = byDev.get(l.to);
        if(a && b) g += `<line data-a="${esc(a.id)}" data-b="${esc(b.id)}" x1="${a.x * w}" y1="${a.y * h}" x2="${b.x * w}" y2="${b.y * h}" stroke="#8a93a3" stroke-width="1.5" stroke-dasharray="6 5" vector-effect="non-scaling-stroke"><title>${esc(l.via + ' ' + (l.note || ''))}</title></line>`;
      }
      svg.innerHTML = g;
      q('icons').innerHTML = data.items.filter(it => !twinOf(it)).map(iconHTML).join('');       // one physical thing, one icon
      drawPeople();
      for(const it of data.items) S.sig[it.id] = JSON.stringify(thingView(it));
      place();
      q('left').textContent = i18n('Left to place') + ': ' + unplaced().length;
      const hint = q('hint');
      hint.style.display = S.mode ? 'block' : 'none';
      hint.style.pointerEvents = S.mode === 'path' || S.mode === 'edit' ? 'auto' : 'none';
      hint.textContent = S.mode === 'move' ? i18n('Tap the new spot') : S.mode === 'place' ? i18n('Tap the spot for') + ' ' + showName((cands.find(c => c.id === (S.pending || {}).id) || {}).name || '') :
        S.mode === 'seg' ? i18n('Tap the first and the last point of the part') : S.mode === 'linkpick' ? i18n('Tap the lamp this switch turns on') : '';
      if(S.mode === 'focus'){                                         // "Show on the map": its name and Move, until a tap elsewhere
        hint.style.pointerEvents = 'auto'; hint.textContent = (S.focusName || '') + ' ';
        const mv = document.createElement('button'); mv.className = 'dlg-btn'; mv.dataset.m = 'focusmove'; mv.textContent = i18n('Move');
        mv.onclick = ev => { ev.stopPropagation(); S.mode = 'move'; draw(); }; hint.append(mv);
      }
      if(S.mode === 'wall'){
        hint.style.pointerEvents = 'auto';
        hint.innerHTML = `${esc(i18n('Tap, tap: a new wall. A tap on a wall: remove it.'))}
          <button class="dlg-btn" data-b="wundo" style="padding:2px 10px" ${(S.wallHist || []).length ? '' : 'disabled'}>${esc(i18n('Undo'))}</button><button class="dlg-btn" data-b="wredo" style="padding:2px 10px" ${(S.wallRedo || []).length ? '' : 'disabled'}>${esc(i18n('Redo'))}</button>
          <button class="dlg-btn primary" data-b="wdone" style="padding:2px 10px">${esc(i18n('Done'))}</button>`;
        hint.querySelector('[data-b="wundo"]').onclick = () => wallUndo(S.wallHist, S.wallRedo);
        hint.querySelector('[data-b="wredo"]').onclick = () => wallUndo(S.wallRedo, S.wallHist);
        hint.querySelector('[data-b="wdone"]').onclick = () => { S.mode = ''; S.wallStart = null; closeSheet(); draw(); };
      }
      if(S.mode === 'opening'){
        hint.style.pointerEvents = 'auto';
        hint.innerHTML = `${esc(i18n('Draw a door or a window along a wall; a tap on one changes it.'))} ${S.opMsg ? `<b style="color:#ff9a9a">${esc(S.opMsg)}</b>` : ''}
          <button class="dlg-btn" data-b="wundo" style="padding:2px 10px" ${(S.wallHist || []).length ? '' : 'disabled'}>${esc(i18n('Undo'))}</button><button class="dlg-btn" data-b="wredo" style="padding:2px 10px" ${(S.wallRedo || []).length ? '' : 'disabled'}>${esc(i18n('Redo'))}</button>
          <button class="dlg-btn primary" data-b="wdone" style="padding:2px 10px">${esc(i18n('Done'))}</button>`;
        hint.querySelector('[data-b="wundo"]').onclick = () => wallUndo(S.wallHist, S.wallRedo);
        hint.querySelector('[data-b="wredo"]').onclick = () => wallUndo(S.wallRedo, S.wallHist);
        hint.querySelector('[data-b="wdone"]').onclick = () => { S.mode = ''; S.opDraw = null; closeSheet(); draw(); };
      }
      if(S.mode === 'edit' && S.edit){
        const E = S.edit;
        hint.innerHTML = `${esc(i18n('Drag the points; a + adds one; a double click deletes one'))} ${esc(i18n('A tap on an edge: wall / no wall (a door: two points, then its middle part without a wall)'))} ${E.msg ? `<b style="color:#ff9a9a">${esc(E.msg)}</b>` : ''}
          <button class="dlg-btn" data-b="eundo" style="padding:2px 10px" ${E.hist.length ? '' : 'disabled'}>${esc(i18n('Undo'))}</button><button class="dlg-btn" data-b="eredo" style="padding:2px 10px" ${E.redo.length ? '' : 'disabled'}>${esc(i18n('Redo'))}</button>
          <button class="dlg-btn primary" data-b="edone" style="padding:2px 10px">${esc(i18n('Done'))}</button><button class="dlg-btn" data-b="ecancel" style="padding:2px 10px">${esc(i18n('Cancel'))}</button>`;
        hint.querySelector('[data-b="eundo"]').onclick = editUndo; hint.querySelector('[data-b="eredo"]').onclick = editRedo;
        hint.querySelector('[data-b="edone"]').onclick = editDone; hint.querySelector('[data-b="ecancel"]').onclick = editCancel;
      }
      if(S.mode === 'path' && S.pathItem){                                    // the bar of a strip being drawn: its points so far and what to do
        const P = S.pathItem;
        hint.innerHTML = `${esc(i18n('Tap the points along the strip'))} (${P.points.length}) <button class="dlg-btn primary" data-b="done" style="padding:2px 10px">${esc(i18n('Done'))}</button>
          <button class="dlg-btn" data-b="undo" style="padding:2px 10px">${esc(i18n('Undo the last point'))}</button><span style="display:inline-flex"><button class="dlg-btn${P.smooth ? '' : ' primary'}" data-b="straight" style="padding:2px 10px;border-radius:8px 0 0 8px">${esc(i18n('Straight'))}</button><button class="dlg-btn${P.smooth ? ' primary' : ''}" data-b="smooth" style="padding:2px 10px;border-radius:0 8px 8px 0">${esc(i18n('Smooth'))}</button></span>
          <button class="dlg-btn" data-b="cancel" style="padding:2px 10px">${esc(i18n('Cancel'))}</button>`;
        hint.querySelector('[data-b="done"]').onclick = finishPath;
        hint.querySelector('[data-b="undo"]').onclick = () => { P.points.pop(); draw(); };
        hint.querySelector('[data-b="straight"]').onclick = () => { P.smooth = false; draw(); };
        hint.querySelector('[data-b="smooth"]').onclick = () => { P.smooth = true; draw(); };
        hint.querySelector('[data-b="cancel"]').onclick = () => { S.mode = ''; S.pathItem = null; draw(); };
      }
    }

