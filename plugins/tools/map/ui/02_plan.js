    // ---- where a name may lie: pure geometry on screen rectangles {l, t, r, b} ----
    const rectHit = (a, b) => a.l < b.r && b.l < a.r && a.t < b.b && b.t < a.b;
    const ptIn = (pts, x, y) => {                                              // pts: [{x, y}] in the same units as the point
      let inside = false;
      for(let i = 0, j = pts.length - 1; i < pts.length; j = i++)
        if((pts[i].y > y) !== (pts[j].y > y) && x < (pts[j].x - pts[i].x) * (y - pts[i].y) / ((pts[j].y - pts[i].y) || 1e-12) + pts[i].x) inside = !inside;
      return inside;
    };
    // a rectangle is inside an outline when its corners and the middles of its sides are (a name never crosses a wall)
    const rectInPoly = (r, pts) => {
      if(!pts || pts.length < 3) return true;
      const mx = (r.l + r.r) / 2, my = (r.t + r.b) / 2;
      return [[r.l, r.t], [r.r, r.t], [r.l, r.b], [r.r, r.b], [mx, r.t], [mx, r.b], [r.l, my], [r.r, my]].every(([x, y]) => ptIn(pts, x, y));
    };
    // a spot is busy when it leaves the pane, the room's outline, or lies on a block or an earlier name
    const labelBusy = (r, room, blocks, taken, bounds) => (bounds && (r.l < bounds.l || r.r > bounds.r || r.t < bounds.t || r.b > bounds.b))
      || !rectInPoly(r, room) || blocks.some(b => rectHit(r, b)) || taken.some(t => rectHit(r, t));
    // the first candidate {rect, ...} on free ground; verify(c) may refuse it after a closer look (the name as drawn)
    function labelFit(cands, room, blocks, taken, bounds, verify){
      return cands.find(c => !labelBusy(c.rect, room, blocks, taken, bounds) && (!verify || verify(c))) || null;
    }
    // the longest start of a name (with ... for the rest) that still fits; fits(text) -> bool, true for shorter if for longer
    function shortenName(full, fits){
      const cut = n => full.slice(0, n).trimEnd() + '...';
      let lo = 4, hi = full.length - 1, best = null;
      while(lo <= hi){ const n = (lo + hi) >> 1; if(fits(cut(n))){ best = cut(n); lo = n + 1; } else hi = n - 1; }
      return best;
    }
    // ---- the plan ----
    async function loadImage(){                           // the frame on a grid; the plan of the flat (the underlay) under the zones while it is shown
      const p = plan();
      if(!p){ box.innerHTML = `<div class="bindcaption" style="padding:16px">${esc(i18n('The house has no scheme'))}</div>`; return false; }
      q('img').style.display = 'none';
      stage.style.width = p.w + 'px'; stage.style.height = p.h + 'px';
      stage.style.backgroundImage = 'linear-gradient(#1c222b calc(var(--gridw, 1) * 1px), transparent calc(var(--gridw, 1) * 1px)), '
        + 'linear-gradient(90deg, #1c222b calc(var(--gridw, 1) * 1px), transparent calc(var(--gridw, 1) * 1px))';      // --gridw: one device pixel at any zoom
      stage.style.backgroundSize = '50px 50px';
      await paintUnderlay();
      fit();
      draw();
      const want = sessionStorage.getItem('map.focus');                  // "Show on the map" in a device window
      if(want){ sessionStorage.removeItem('map.focus'); focusDevice(want, true); }
      return true;
    }
    // the underlay: its own picture, placed (x, y, w, h in frame units), turned around its middle, see-through; a house of before has its scheme
    async function paintUnderlay(){
      const u = data.underlay, el = q('ul'), p = plan();
      const legacy = !u && data.scheme_img !== false, src = legacy ? '/api/map/scheme' : '/api/map/underlay';
      if(!p || !(legacy || (u && u.show))){ el.style.display = 'none'; return; }
      const k = legacy ? 'scheme' : u.file + ':' + (u.v || '');
      if(!imgs[k]){
        const r = await fetch(src, {headers: Home.authHeaders()});
        if(!r.ok){ el.style.display = 'none'; return; }
        imgs[k] = URL.createObjectURL(await r.blob());
      }
      const g = legacy ? {x: 0, y: 0, w: p.w, h: p.h, rot: 0, opacity: 1} : u;
      el.src = imgs[k];
      el.style.cssText = `display:block;position:absolute;left:${g.x / p.w * 100}%;top:${g.y / p.h * 100}%;width:${g.w / p.w * 100}%;height:${g.h / p.h * 100}%;transform:rotate(${g.rot || 0}deg);opacity:${g.opacity == null ? 0.6 : g.opacity};pointer-events:none;user-select:none`;
    }
    async function underlayPatch(ch){
      const r = await Home.api('/api/map/underlay', {method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(ch)});
      data.underlay = r.underlay; data.rev = r.rev; data.scheme_img = !!r.underlay.show;
      await paintUnderlay(); await loadWalls(); draw();
    }
    // the sheet "Plan of the flat": upload, shown or not, opacity, size, turn, a drag to move, walls from an SVG plan, remove
    function underlaySheet(msg){
      const u = data.underlay, p = plan();
      const range = (k, lo, hi, step, v, label) => `<div class="row" style="gap:8px"><span class="rlabel">${esc(i18n(label))}</span><input type="range" data-u="${k}" min="${lo}" max="${hi}" step="${step}" value="${v}" style="flex:1"><span data-uv="${k}" style="min-width:44px;text-align:right">${v}</span></div>`;
      openSheet(`<div style="display:flex;justify-content:space-between;align-items:center"><h3 style="margin:0">${esc(i18n('Plan of the flat'))}</h3><button class="dlg-btn" data-s="close">&times;</button></div>
        <div class="bindcaption" style="margin:6px 0">${esc(i18n('A photo or a drawing of the flat under the rooms, to draw them along it. PNG, JPG or SVG up to 8 MB.'))}</div>
        <div class="row"><input type="file" data-u="file" accept="image/png,image/jpeg,image/svg+xml"></div>
        ${u ? `<div class="row"><label><input type="checkbox" data-u="show" ${u.show ? 'checked' : ''}> ${esc(i18n('Show the plan'))}</label></div>
          ${range('opacity', 10, 100, 5, Math.round((u.opacity == null ? .6 : u.opacity) * 100), 'Opacity, %')}
          ${range('size', 10, 300, 1, Math.round(u.w / p.w * 100), 'Size, % of the map')}
          ${range('rot', -180, 180, 0.5, u.rot || 0, 'Turn, degrees')}
          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:8px"><button class="dlg-btn" data-u="move">${esc(i18n('Move it'))}</button>
            <button class="dlg-btn" data-u="del" style="color:#e5484d;border-color:#e5484d">${esc(i18n('Remove the plan'))}</button></div>` : ''}
        <div style="margin-top:12px;padding-top:10px;border-top:1px solid var(--line)"><button class="dlg-btn" data-u="tidy">${esc(i18n('Join neighbour walls'))}</button>
          <div class="bindcaption">${esc(i18n('Rooms drawn each on its side of a wall get one shared edge: one wall line instead of two.'))}</div></div>
        <div class="bindcaption" data-u="msg" style="margin-top:6px">${esc(msg || '')}</div>`);
      const sq = k => sheet.querySelector(`[data-u="${k}"]`), say = t => { sq('msg').textContent = t; };
      sheet.querySelector('[data-s="close"]').onclick = closeSheet;
      sq('tidy').onclick = async () => {
        try { const r = await Home.api('/api/map/zones/tidy', {method: 'POST'}); data = {...data, ...(await Home.api('/api/map'))}; noEmptyPaths(); draw(); underlaySheet(i18n('Edges moved onto a shared line: {0}', r.moved)); }
        catch(e){ say(e.message || String(e)); }
      };
      sq('file').onchange = async () => {
        const f = sq('file').files[0]; if(!f) return;
        say(i18n('Uploading...'));
        let w = 0, h = 0;
        if(f.type !== 'image/svg+xml'){ const im = new Image(); im.src = URL.createObjectURL(f); try { await im.decode(); w = im.naturalWidth; h = im.naturalHeight; } catch(e){ /* the house refuses it */ } }
        try {
          const r = await fetch(`/api/map/underlay?w=${w}&h=${h}`, {method: 'PUT', headers: Home.authHeaders({'Content-Type': f.type || 'application/octet-stream'}), body: f});
          const j = await r.json(); if(!r.ok) throw new Error(i18n(j.detail || String(r.status)));
          data.underlay = j.underlay; data.rev = j.rev; data.scheme_img = true;
          await paintUnderlay(); await loadWalls(); draw(); underlaySheet(i18n('The plan is in: size, turn and move it to fit the rooms'));
        } catch(e){ say(e.message || String(e)); }
      };
      if(!u) return;
      sq('show').onchange = () => underlayPatch({show: sq('show').checked}).catch(e => say(e.message));
      for(const k of ['opacity', 'size', 'rot']){
        const el = sq(k);
        el.oninput = () => { sheet.querySelector(`[data-uv="${k}"]`).textContent = el.value; };
        el.onchange = () => {
          const v = +el.value, ch = {};
          if(k === 'opacity') ch.opacity = v / 100;
          if(k === 'rot') ch.rot = v;
          if(k === 'size'){ const cx = u.x + u.w / 2, cy = u.y + u.h / 2, nw = p.w * v / 100, nh = nw * (u.h / u.w); Object.assign(ch, {w: nw, h: nh, x: cx - nw / 2, y: cy - nh / 2}); }      // about its middle, its shape kept
          underlayPatch(ch).catch(e => say(e.message));
        };
      }
      sq('move').onclick = () => { closeSheet(); moveUnderlay(); };
      sq('del').onclick = async () => {
        if(!confirm(i18n('Remove the plan? Rooms, walls and things stay.'))) return;
        try { const r = await Home.api('/api/map/underlay', {method: 'DELETE'}); data.underlay = null; data.rev = r.rev; data.scheme_img = false; await paintUnderlay(); await loadWalls(); draw(); underlaySheet(); }
        catch(e){ say(e.message || String(e)); }
      };
    }
    // a drag anywhere on the map moves the plan; "Done" saves its place, Esc puts it back. The cover keeps its pointers to itself: the map's own
    // handlers (pan, tap, pointer capture) never see them, so the button gets its press; Done acts on its pointerup (a click as well)
    function moveUnderlay(){
      const u = data.underlay, p = plan(); if(!u || !p) return;
      const was = {x: u.x, y: u.y}, cover = document.createElement('div');
      cover.dataset.m = 'ulmove';
      cover.style.cssText = 'position:absolute;inset:0;z-index:20;cursor:move;touch-action:none';
      cover.innerHTML = `<button class="dlg-btn primary" data-b="uldone" style="position:absolute;left:8px;top:8px">${esc(i18n('Done'))}</button><span class="bindcaption" style="position:absolute;left:90px;top:14px;background:var(--card);padding:2px 8px;border-radius:6px">${esc(i18n('Drag the plan into place'))}</span>`;
      view.appendChild(cover);
      const btn = cover.querySelector('button');
      let from = null, over = false;
      const say = cover.querySelector('span');
      const end = async keep => {
        if(over) return; over = true;
        if(keep){
          try { const r = await Home.api('/api/map/underlay', {method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({x: u.x, y: u.y})}); data.underlay = r.underlay; data.rev = r.rev; }
          catch(e){ over = false; say.textContent = i18n('Not saved') + ': ' + (e.message || String(e)); say.style.color = '#ff9a9a'; return; }   // the cover stays: try again or Esc
          paintUnderlay().catch(() => {}); loadWalls().then(draw).catch(() => {});
        } else { u.x = was.x; u.y = was.y; paintUnderlay(); }
        cover.remove(); document.removeEventListener('keydown', key, true);
      };
      const key = e => { if(e.key === 'Escape'){ e.stopPropagation(); end(false); } };
      document.addEventListener('keydown', key, true);
      for(const t of ['pointerdown', 'pointermove', 'pointerup', 'pointercancel', 'click', 'wheel', 'contextmenu']) cover.addEventListener(t, e => e.stopPropagation());
      btn.addEventListener('pointerup', e => { e.preventDefault(); end(true); });
      btn.addEventListener('click', () => end(true));
      cover.addEventListener('pointerdown', e => { if(e.target.closest('button')) return; if(cover.setPointerCapture) cover.setPointerCapture(e.pointerId); from = {id: e.pointerId, at: planXY(e), x: u.x, y: u.y}; });
      cover.addEventListener('pointermove', e => { if(!from || from.id !== e.pointerId) return; const at = planXY(e); u.x = from.x + (at.x - from.at.x) * p.w; u.y = from.y + (at.y - from.at.y) * p.h; paintUnderlay(); });
      for(const t of ['pointerup', 'pointercancel']) cover.addEventListener(t, e => { if(from && from.id === e.pointerId) from = null; });
    }
    function fit(){
      const p = plan(); if(!p) return;
      sizeView(); S.userZoomed = false;
      if(!view.clientWidth || !view.clientHeight){ requestAnimationFrame(fit); return; }         // not laid out yet: once more next frame
      const lh = S.rot ? p.w : p.h;                                         // the plan as it lies on the screen
      S.scale = fitScale();
      S.ox = S.rot ? (view.clientWidth + p.h * S.scale) / 2 : (view.clientWidth - p.w * S.scale) / 2;
      S.oy = (view.clientHeight - lh * S.scale) / 2;
      place();
    }
    const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
    const COARSE = !!(window.matchMedia && window.matchMedia('(pointer: coarse)').matches);                       // a touch screen
    const RO = !!window.RESTRICTED;                                    // restricted (the public demo): the plan is shown, its things open, phone-sized labels
    const EDIT = () => !RO || !!(window.RESTRICTED_EDIT && window.RESTRICTED_EDIT());      // a plug-in lets one session edit (the demo's guest in control)
    const iconPx = () => { const p = plan(); return p ? clamp(0.024 * p.w * S.scale, COARSE || RO ? 28 : 14, 44) : 34; };           // an icon grows and shrinks with the plan, within what a finger can hit
    let placeAt = 0, placeTimer = 0;
    const placeSoon = () => {                                    // a pan or a pinch lays out at most once per 16 ms (a frame), not per pointer event
      const now = performance.now();
      if(now - placeAt >= 16){ clearTimeout(placeTimer); placeTimer = 0; placeAt = now; place(); }
      else if(!placeTimer) placeTimer = setTimeout(() => { placeTimer = 0; placeAt = performance.now(); place(); }, 16 - (now - placeAt));
    };
    function place(){
      stage.style.transform = `translate(${S.ox}px,${S.oy}px) ${S.rot ? 'rotate(90deg) ' : ''}scale(${S.scale})`;
      stage.style.setProperty('--rot', S.rot ? 1 : 0);
      const px = iconPx();
      stage.style.setProperty('--inv', (px / 34) / S.scale);                  // an icon is drawn 34 px wide: this brings it to px on the screen
      stage.style.setProperty('--one', 1 / S.scale);
      stage.style.setProperty('--gridw', 1 / (S.scale * (window.devicePixelRatio || 1)));      // the grid: one device pixel, never thinner
      stage.style.setProperty('--hs', 1 / S.scale);                           // a handle of the outline keeps its screen size                          // a cluster badge keeps its screen size
      stage.classList.toggle('big', detailLevel(px, prefs.zoom_detail) === 'full');                                // values and names only when the icon is big enough
      q('svg').style.setProperty('--sw', clamp(3.3 * S.scale, 3, 10) / S.scale);        // the width of a strip: in plan units, between 3 and 10 screen pixels
      q('svg').querySelectorAll('text[data-fs]').forEach(t => { t.style.display = +t.dataset.fs * S.scale < 8 || t.dataset.nameless ? 'none' : ''; });        // a label too small to read is not drawn
      layoutClusters(px);
    }
    // icons of one zone that overlap at this zoom become one badge "Room 1 . 7": a tap zooms into them
    // each name goes to the first free side of its icon (below, right, left, above), then one step smaller; a name stays inside its room; none free: cut with ... and the whole name in its tooltip. TVs and ACs choose first.
    function placeLabels(icons, items){
      const box = e => { const r = e.getBoundingClientRect(); return {l: r.left - 1, t: r.top - 1, r: r.right + 1, b: r.bottom + 1}; };
      const obstacles = [...icons.querySelectorAll('[data-id],[data-cluster]')].filter(e => e.style.display !== 'none').map(e => ({e, r: box(e)})), taken = [];
      for(const b of icons.querySelectorAll('.mb')) if(b.offsetParent) obstacles.push({e: null, r: box(b)});           // a value under an icon is in the way too
      for(const t of q('svg').querySelectorAll('text[data-fs]')) if(t.style.display !== 'none') obstacles.push({e: null, r: box(t)});       // and the name of a room
      const vr = view.getBoundingClientRect(), off = (x, y) => x < vr.left - 60 || x > vr.right + 60 || y < vr.top - 60 || y > vr.bottom + 60;   // a name is only placed on the screen
      const seg = (ax, ay, bx, by, m) => { for(let k = 0, n = Math.max(1, Math.ceil(Math.hypot(bx - ax, by - ay) / 8)); k <= n; k++){ const x = ax + (bx - ax) * k / n, y = ay + (by - ay) * k / n; if(!off(x, y)) obstacles.push({e: null, r: {l: x - m, t: y - m, r: x + m, b: y + m}}); } };
      for(const wl of data.walls){ const [ax, ay] = planToScreen(wl.a[0], wl.a[1]), [bx, by] = planToScreen(wl.b[0], wl.b[1]); seg(ax, ay, bx, by, 9); }      // the free walls
      for(const o of data.openings){ const [ax, ay] = planToScreen(o.a[0], o.a[1]), [bx, by] = planToScreen(o.b[0], o.b[1]); seg(ax, ay, bx, by, 9); }   // the doors and windows
      const pp = plan();
      for(const l of q('svg').querySelectorAll('line[data-a]')) if(l.style.display !== 'none' && pp){                                 // and the link lines
        const [ax, ay] = planToScreen(+l.getAttribute('x1') / pp.w, +l.getAttribute('y1') / pp.h), [bx, by] = planToScreen(+l.getAttribute('x2') / pp.w, +l.getAttribute('y2') / pp.h); seg(ax, ay, bx, by, 6); }
      for(const z of data.rooms) (z.walls || []).forEach((w, i) => {                                   // and the walls: a name never lies on a wall line
        if(!w || z.walls.length !== z.poly.length) return;
        const [ax, ay] = planToScreen(z.poly[i].x, z.poly[i].y), [bx, by] = planToScreen(z.poly[(i + 1) % z.poly.length].x, z.poly[(i + 1) % z.poly.length].y);
        const m = 9;                                                                                       // the line is 5 px wide, a name may sit 4 px off its box
        if(Math.abs(ax - bx) < 2 || Math.abs(ay - by) < 2) obstacles.push({e: null, r: {l: Math.min(ax, bx) - m, t: Math.min(ay, by) - m, r: Math.max(ax, bx) + m, b: Math.max(ay, by) + m}});
        else seg(ax, ay, bx, by, m);
      });
      const sides = [['below', (r, w, h, g) => ({l: (r.l + r.r - w) / 2, t: r.b + g, r: (r.l + r.r + w) / 2, b: r.b + g + h}), ''],
                     ['right', (r, w, h, g) => ({l: r.r + g, t: (r.t + r.b - h) / 2, r: r.r + g + w, b: (r.t + r.b + h) / 2}), 'left:calc(100% + 3px);right:auto;top:50%;transform:translateY(-50%)'],
                     ['left', (r, w, h, g) => ({l: r.l - g - w, t: (r.t + r.b - h) / 2, r: r.l - g, b: (r.t + r.b + h) / 2}), 'left:auto;right:calc(100% + 3px);top:50%;transform:translateY(-50%)'],
                     ['above', (r, w, h, g) => ({l: (r.l + r.r - w) / 2, t: r.t - g - h, r: (r.l + r.r + w) / 2, b: r.t - g}), 'left:50%;right:auto;top:auto;bottom:calc(100% + 2px);transform:translateX(-50%)'],
                     // the corners: a name moved off to a side before it is hidden
                     ['below-right', (r, w, h, g) => ({l: r.r - 4, t: r.b + g, r: r.r - 4 + w, b: r.b + g + h}), 'left:calc(100% - 4px);right:auto;transform:none'],
                     ['below-left', (r, w, h, g) => ({l: r.l + 4 - w, t: r.b + g, r: r.l + 4, b: r.b + g + h}), 'left:auto;right:calc(100% - 4px);transform:none'],
                     ['above-right', (r, w, h, g) => ({l: r.r - 4, t: r.t - g - h, r: r.r - 4 + w, b: r.t - g}), 'left:calc(100% - 4px);right:auto;top:auto;bottom:calc(100% + 2px);transform:none'],
                     ['above-left', (r, w, h, g) => ({l: r.l + 4 - w, t: r.t - g - h, r: r.l + 4, b: r.t - g}), 'left:auto;right:calc(100% - 4px);top:auto;bottom:calc(100% + 2px);transform:none']];
      const order = items.slice().sort((a, b) => (standalone(b) ? 1 : 0) - (standalone(a) ? 1 : 0) || a.y - b.y);
      const later = [];
      for(const it of order){
        const el = icons.querySelector(`[data-id="${CSS.escape(it.id)}"]`), mn = el && el.querySelector('.mn');
        if(!mn) continue;
        if(!mn.dataset.base) mn.dataset.base = mn.style.cssText;                       // the template's own position (below the icon)
        mn.style.cssText = mn.dataset.base; mn.removeAttribute('title');
        if(mn.dataset.full) mn.textContent = mn.dataset.full;                         // a name shortened by the last layout
        const size = () => { const was = mn.style.display; mn.style.display = 'block'; mn.style.visibility = 'hidden';
          const b = mn.getBoundingClientRect(); mn.style.display = was; mn.style.visibility = ''; return b; };
        const big = stage.classList.contains('big') || mn.classList.contains('always');
        let m = size();
        if(!big || !m.width) continue;
        const rz = zoneAt(it), roomPoly = rz && rz.poly.length > 2 ? rz.poly.map(pt => { const [sx, sy] = planToScreen(pt.x, pt.y); return {x: sx, y: sy}; }) : null;
        const r = box(el), u = (r.r - r.l - 2) / 34, hasBadge = !!el.querySelector('.mb'), me = obstacles.find(o => o.e === el);
        const blocks = obstacles.filter(o => o !== me).map(o => o.r), bounds = {l: vr.left, t: vr.top, r: vr.right, b: vr.bottom};
        const place = commit => {                                                  // commit: keep the spot (push it to taken)
          const cands = [];
          for(const k of [1, 0.85, 0.7]) for(const [name, rect, css] of sides){       // smaller before hidden
            const g = (name.startsWith('below') && hasBadge ? 16 : 2) * u;
            cands.push({k, css, rect: rect(r, m.width * k, m.height * k, g)});
          }
          const hitc = labelFit(cands, roomPoly, blocks, taken, bounds, c => {
            mn.style.cssText = mn.dataset.base + (c.css ? ';' + c.css : '');
            if(c.k < 1) mn.style.setProperty('font-size', (parseFloat(getComputedStyle(mn).fontSize) * c.k) + 'px', 'important');
            const a = mn.getBoundingClientRect();
            c.drawn = {l: a.left, t: a.top, r: a.right, b: a.bottom};
            return !labelBusy(c.drawn, roomPoly, blocks, taken, bounds);            // the name as drawn, not the estimate
          });
          if(hitc && commit){ const d = hitc.drawn; taken.push({l: d.l - 2, t: d.t - 2, r: d.r + 2, b: d.b + 2}); }   // a gap between two names
          else mn.style.cssText = mn.dataset.base;
          return !!hitc;
        };
        let done = place(true);
        const full = mn.textContent, zn = showName((data.rooms.find(z => z.id === it.room) || {}).name || '').trim();
        let base = full;
        if(!done && zn && full.toLowerCase().startsWith(zn.toLowerCase() + ' ')){   // shorter before hidden: the room's name is on the plan
          mn.dataset.full = full; base = full.slice(zn.length + 1).replace(/^./, ch => ch.toUpperCase()); mn.textContent = base; m = size();
          done = place(true);
          if(!done) mn.textContent = full;
        }
        if(!done){
          mn.style.visibility = 'hidden';                                               // no free side: the name shows on hover
          later.push(() => {                                                            // after every name had its try: the start with ..., the whole one in the tooltip
            mn.dataset.full = full;
            const cut = shortenName(base, t => { mn.textContent = t; m = size(); return place(false); });
            if(cut){ mn.textContent = cut; m = size(); if(place(true)){ mn.title = full; return; } }
            mn.textContent = full; mn.style.visibility = 'hidden';
          });
        }
      }
      later.forEach(f => f());
    }
    const standalone = it => ['tv', 'ac'].includes((cands.find(c => c.id === it.dev) || {}).category);       // a big appliance is never put into a badge: it keeps its icon and name
    function layoutClusters(px){
      const icons = q('icons'), p = plan();
      if(!icons || !p) return;
      icons.querySelectorAll('[data-cluster]').forEach(e => e.remove());
      const els = new Map();
      icons.querySelectorAll('[data-id]').forEach(e => { e.style.display = ''; els.set(e.dataset.id, e); });
      if(S.spider && (S.spider.scale !== S.scale || S.mode)) S.spider = null;   // a fan closes when the zoom changes
      icons0(els);
      const fan = S.spider ? fanOut(els, p, px) : new Set();
      if(S.mode || (lift && lift.active)){                                     // while something is placed, moved or drawn every icon is there
        q('svg').querySelectorAll('[data-i],[data-a]').forEach(e => { e.style.display = ''; });     // and every line: none stays hidden from a badge of before
        return;
      }
      const its = data.items.filter(i => !i.path && els.has(i.id) && !standalone(i) && !fan.has(i.id)), key = it => (zoneAt(it) || {name: ''}).name;
      const parent = its.map((_, i) => i), find = i => parent[i] === i ? i : (parent[i] = find(parent[i]));
      for(let i = 0; i < its.length; i++) for(let j = i + 1; j < its.length; j++)
        if(key(its[i]) === key(its[j]) && Math.hypot((its[i].x - its[j].x) * p.w * S.scale, (its[i].y - its[j].y) * p.h * S.scale) < px * 1.15) parent[find(i)] = find(j);
      const groups = new Map();
      its.forEach((it, i) => { const r = find(i); if(!groups.has(r)) groups.set(r, []); groups.get(r).push(it); });
      for(const g of groups.values()){
        if(g.length < 2) continue;
        g.forEach(it => { els.get(it.id).style.display = 'none'; });
        const cx = g.reduce((a, it) => a + it.x, 0) / g.length, cy = g.reduce((a, it) => a + it.y, 0) / g.length, name = key(g[0]);
        const el = document.createElement('div');
        el.title = (name ? showName(name) + ': ' : '') + g.map(it => nameOf(it)).join(', ');
        el.dataset.cluster = g.map(it => it.id).join(',');
        el.style.cssText = `position:absolute;left:${cx * 100}%;top:${cy * 100}%;transform:translate(-50%,-50%) rotate(calc(var(--rot,0) * -90deg)) scale(var(--inv,1));width:34px;height:34px;border-radius:50%;background:var(--card);border:3px solid #5b8cff;color:#e6edf5;display:flex;flex-direction:column;align-items:center;justify-content:center;font-size:12px;line-height:12px;font-weight:700;cursor:pointer;z-index:2`;
        el.innerHTML = ico('stack', 14) + g.length;
        icons.appendChild(el);
      }
      const hint = box.querySelector('[data-m="clhint"]');
      if(hint){ const n = icons.querySelectorAll('[data-cluster]').length; hint.textContent = prefs.cluster_hint === false ? '' : clusterHint(n); hint.style.display = hint.textContent ? 'block' : 'none'; }
      const gone = new Set(its.filter(i => els.get(i.id).style.display === 'none').map(i => i.id));
      q('svg').querySelectorAll('[data-i]').forEach(c => { c.style.display = gone.has(c.dataset.i) ? 'none' : ''; });
      q('svg').querySelectorAll('[data-a]').forEach(l => { l.style.display = gone.has(l.dataset.a) || gone.has(l.dataset.b) ? 'none' : ''; });        // no line to an icon that is inside a badge
      relabel();
      placeLabels(icons, data.items.filter(i => !i.path && els.has(i.id) && els.get(i.id).style.display !== 'none'));
    }
    // a room's name and temperature move together to a spot no icon, badge or fanned icon covers, at this zoom
    function relabel(){
      const p = plan(), svg = q('svg');
      if(!p || !svg) return;
      for(const z of data.rooms){
        const t = svg.querySelector(`text[data-z="${CSS.escape(z.id)}"]`);
        if(!t) continue;
        const l = labelOf(z), tt = svg.querySelector(`text[data-zt="${CSS.escape(z.id)}"]`);
        t.setAttribute('x', l.x * p.w); t.setAttribute('y', l.y * p.h); t.setAttribute('font-size', l.size); t.dataset.fs = l.size; t.dataset.nameless = l.nameless ? '1' : '';
        const dn = l.nameless ? 0 : l.size * 1.15;                       // under the name on the screen: +x of the plan when it is turned
        if(tt){ tt.setAttribute('x', l.x * p.w + (S.rot ? dn : 0)); tt.setAttribute('y', l.y * p.h + (S.rot ? 0 : dn)); tt.setAttribute('font-size', l.size * .7); tt.dataset.fs = l.size * .7; }
        if(tt) tt.dataset.nameless = l.notemp ? '1' : '';
        for(const e of [t, tt]) if(e) e.style.display = +e.dataset.fs * S.scale < 8 || (e === t && l.nameless) || (e === tt && l.notemp) ? 'none' : '';
      }
    }
    // icons that no zoom separates (one spot, or the zoom is at its limit) fan out around their spot, each one tappable;
    // the fan closes on a tap elsewhere or a zoom change. -> the ids fanned out
    function fanOut(els, p, px){
      const its = data.items.filter(i => S.spider.ids.includes(i.id) && els.has(i.id));
      if(its.length < 2) { S.spider = null; return new Set(); }
      const cx = its.reduce((a, it) => a + it.x, 0) / its.length, cy = its.reduce((a, it) => a + it.y, 0) / its.length;
      const r = px * (its.length > 6 ? 1.6 : 1.15) / S.scale;                // in plan pixels: about one icon from the spot on the screen
      its.forEach((it, k) => {
        const a = -Math.PI / 2 + 2 * Math.PI * k / its.length, e = els.get(it.id);
        e.style.left = (cx + r * Math.cos(a) / p.w) * 100 + '%';
        e.style.top = (cy + r * Math.sin(a) / p.h) * 100 + '%';
        e.dataset.fan = '1';
      });
      return new Set(its.map(i => i.id));
    }
    function icons0(els){                                                      // icons of an earlier fan back on their own spot
      els.forEach((e, id) => {
        if(!e.dataset.fan) return;
        const it = data.items.find(i => i.id === id);
        if(it){ e.style.left = it.x * 100 + '%'; e.style.top = it.y * 100 + '%'; }
        delete e.dataset.fan;
      });
    }
    function focusDevice(id, offer){                                           // zoom to a device's icon(s) and make them pulse a while
      const own = new Set([id, ...cands.filter(c => (c.members || []).includes(id)).map(c => c.id)]);     // a member of a merged icon: the icon that stands for it
      let ids = data.items.filter(i => i.kind === 'device' && own.has(i.dev)).map(i => i.id);
      if(!ids.length) ids = data.items.filter(i => i.kind === 'load' && data.links.some(l => l.load === i.id && l.dev === id)).map(i => i.id);   // a lamp it drives
      if(!ids.length) return;
      zoomTo(ids, 3);                                                          // close enough to find it, the room still around it
      setTimeout(() => ids.forEach(x => {
        const el = q('icons').querySelector(`[data-id="${CSS.escape(x)}"]`);
        if(el){ el.dataset.focus = '1'; el.style.animation = 'mpulse 1.4s 4'; el.style.zIndex = '6'; setTimeout(() => { el.style.animation = ''; el.style.zIndex = ''; }, 6000); }
      }), 60);
      if(offer && ids.length === 1 && EDIT()){                               // one icon: the hint names it, with Move
        const it = data.items.find(i => i.id === ids[0]);
        S.mode = 'focus'; S.pending = it; S.focusName = dispName(cands.find(c => c.id === it.dev) || {id: it.dev, name: it.dev}); draw();
      }
    }
    function zoomTo(ids, most = 8){                                            // fit the plan to these icons, at most `most` times in
      const p = plan(), its = data.items.filter(i => ids.includes(i.id));
      if(!p || !its.length) return;
      const x0 = Math.min(...its.map(i => i.x)) * p.w, x1 = Math.max(...its.map(i => i.x)) * p.w, y0 = Math.min(...its.map(i => i.y)) * p.h, y1 = Math.max(...its.map(i => i.y)) * p.h;
      const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2, bw = S.rot ? y1 - y0 : x1 - x0, bh = S.rot ? x1 - x0 : y1 - y0;
      S.userZoomed = true;
      S.scale = clamp(Math.min(view.clientWidth / Math.max(bw, 1), view.clientHeight / Math.max(bh, 1)) * 0.55, S.scale, Math.max(most, S.scale));
      S.ox = S.rot ? view.clientWidth / 2 + cy * S.scale : view.clientWidth / 2 - cx * S.scale;
      S.oy = view.clientHeight / 2 - (S.rot ? cx : cy) * S.scale;
      place();
    }

