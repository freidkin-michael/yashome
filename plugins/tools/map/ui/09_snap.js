    // ---- snapping of a strip's points: onto the walls of the vector plan, and to 0 / 90 degrees from the previous point ----
    let walls = [], snapBase = [];                                     // the wall rectangles of the vector plan (its own units); the edges of the walls and of the shapes marked data-snap
    const edgesOf = (pts, closed) => pts.slice(0, closed ? pts.length : -1).map((a, i) => { const b = pts[(i + 1) % pts.length]; return {ax: a[0], ay: a[1], bx: b[0], by: b[1]}; });
    async function loadWalls(){
      const u = data.underlay, legacy = !u && data.scheme_img !== false;
      if(!legacy && !(u && u.show && u.kind === 'svg' && !((u.rot || 0) % 360))){ walls = []; snapBase = []; return; }      // only a shown, unturned SVG plan: else the zone edges
      try {
        const r = await fetch(legacy ? '/api/map/scheme' : '/api/map/underlay', {headers: Home.authHeaders()});
        const doc = new DOMParser().parseFromString(await r.text(), 'image/svg+xml'), g = doc.querySelector('g[data-walls], g[shape-rendering="crispEdges"]');
        const vb = (doc.documentElement.getAttribute('viewBox') || '0 0 1 1').trim().split(/[\s,]+/).map(Number);
        const k = legacy ? 1 : u.w / (vb[2] || 1), ox0 = legacy ? 0 : u.x, oy0 = legacy ? 0 : u.y;
        const tx = v => ox0 + (v - vb[0]) * k, ty = v => oy0 + (v - vb[1]) * k;      // the drawing's units -> the frame
        const box4 = e => { const x = tx(+e.getAttribute('x')), y = ty(+e.getAttribute('y')); return {x0: x, y0: y, x1: x + +e.getAttribute('width') * k, y1: y + +e.getAttribute('height') * k}; };
        walls = g ? [...g.querySelectorAll('rect')].map(box4) : [];
        snapBase = [];
        for(const r4 of walls) snapBase.push(...edgesOf([[r4.x0, r4.y0], [r4.x1, r4.y0], [r4.x1, r4.y1], [r4.x0, r4.y1]], true));
        for(const e of doc.querySelectorAll('[data-snap]')){                                   // the garden and fence outlines: not walls, but things stick to them
          const t = e.localName;
          if(t === 'rect'){ const r4 = box4(e); snapBase.push(...edgesOf([[r4.x0, r4.y0], [r4.x1, r4.y0], [r4.x1, r4.y1], [r4.x0, r4.y1]], true)); }
          else if(t === 'polygon' || t === 'polyline'){ const pts = (e.getAttribute('points') || '').trim().split(/[\s,]+/).map(Number); const q2 = []; for(let i = 0; i + 1 < pts.length; i += 2) q2.push([tx(pts[i]), ty(pts[i + 1])]); snapBase.push(...edgesOf(q2, t === 'polygon')); }
          else if(t === 'line') snapBase.push({ax: tx(+e.getAttribute('x1')), ay: ty(+e.getAttribute('y1')), bx: tx(+e.getAttribute('x2')), by: ty(+e.getAttribute('y2'))});
        }
      } catch(e){ walls = []; snapBase = []; }
    }
    function snapSegs(){                                               // the scheme's edges, every zone edge (not the outline being edited), the free walls
      const p = plan(), out = snapBase.slice();
      for(const wl of data.walls) out.push({ax: wl.a[0] * p.w, ay: wl.a[1] * p.h, bx: wl.b[0] * p.w, by: wl.b[1] * p.h});
      for(const z of data.rooms){ if(S.edit && S.edit.z === z) continue; z.poly.forEach((a, i) => { const b = z.poly[(i + 1) % z.poly.length]; out.push({ax: a.x * p.w, ay: a.y * p.h, bx: b.x * p.w, by: b.y * p.h}); }); }
      return out;
    }
    function snapPoint(at, prev, px = 10){                             // the nearest edge within px screen pixels; its highlight is S.snapHi
      const p = plan(); if(!p) return at;
      let x = at.x * p.w, y = at.y * p.h, bx = null, by = null, sx = null, sy = null, sl = null;
      const tol = px / S.scale;                                        // a few screen pixels, in plan units
      let dx = tol, dy = tol, ds = tol;
      for(const e of snapSegs()){
        const lox = Math.min(e.ax, e.bx), hix = Math.max(e.ax, e.bx), loy = Math.min(e.ay, e.by), hiy = Math.max(e.ay, e.by);
        if(Math.abs(e.ax - e.bx) < 1e-6){ if(y > loy - tol && y < hiy + tol && Math.abs(x - e.ax) < dx){ dx = Math.abs(x - e.ax); bx = e.ax; sx = e; } }
        else if(Math.abs(e.ay - e.by) < 1e-6){ if(x > lox - tol && x < hix + tol && Math.abs(y - e.ay) < dy){ dy = Math.abs(y - e.ay); by = e.ay; sy = e; } }
        else {                                                         // a slanted edge: the foot of the perpendicular
          const vx = e.bx - e.ax, vy = e.by - e.ay, t = Math.max(0, Math.min(1, ((x - e.ax) * vx + (y - e.ay) * vy) / (vx * vx + vy * vy))), fx = e.ax + t * vx, fy = e.ay + t * vy, d = Math.hypot(x - fx, y - fy);
          if(d < ds){ ds = d; sl = {e, fx, fy}; }
        }
      }
      if(bx !== null) x = bx;
      if(by !== null) y = by;
      if(bx === null && by === null && sl){ x = sl.fx; y = sl.fy; }
      S.snapHi = [sx, sy, sl && bx === null && by === null ? sl.e : null].filter(Boolean);
      if(prev){
        const px = prev.x * p.w, py = prev.y * p.h, ang = Math.abs(Math.atan2(y - py, x - px)) * 180 / Math.PI;
        if((ang < 12 || ang > 168) && by === null && !sl) y = py;      // along the previous point horizontally ...
        else if(Math.abs(ang - 90) < 12 && bx === null && !sl) x = px; // ... or vertically
      }
      return {x: Math.min(1, Math.max(0, x / p.w)), y: Math.min(1, Math.max(0, y / p.h))};
    }
    view.addEventListener('pointermove', e => {                        // the zone under a mouse pointer shows its outline
      if(S.mode || ptrs.size || !data.rooms.length) return;
      const z = zoneAt(planXY(e));
      if(z !== S.hoverZone){ S.hoverZone = z; cancelAnimationFrame(S.zraf); S.zraf = requestAnimationFrame(draw); }
    });
    view.addEventListener('pointermove', e => {                        // the live segment from the last point to the pointer (not while the bar is under it)
      if(S.mode !== 'path' || !S.pathItem || ptrs.has(e.pointerId) || (e.target.closest && e.target.closest('[data-m="hint"]'))) return;
      const pts = S.pathItem.points;
      S.hover = snapPoint(planXY(e), pts[pts.length - 1]);
      cancelAnimationFrame(S.hraf); S.hraf = requestAnimationFrame(draw);
    });

