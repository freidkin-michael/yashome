    // ---- pan and pinch, tap = a click ----
    const ptrs = new Map(); let moved = false, start = null, lift = null;
    view.addEventListener('pointerdown', e => { if(e.pointerType === 'mouse' && e.button !== 0) return;                // the right and middle buttons are no taps (the menu is theirs)
      if(e.target.closest && e.target.closest('[data-m="hint"]')) return;       // a press on the bar is the bar's, not a tap on the plan
      ptrs.set(e.pointerId, {x: e.clientX, y: e.clientY}); moved = false; start = {x: e.clientX, y: e.clientY, ox: S.ox, oy: S.oy}; view.setPointerCapture(e.pointerId);
      if(S.mode === 'edit'){                                                     // the editor: a corner or a "+" is grabbed, anything else pans
        const h = editHit(e); S.noPan = !!h;
        if(h && e.button !== 2) editGrab(h);
        return;
      }
      const oh = S.mode !== 'edit' && opHandle(e);
      if(oh){                                                                    // a handle of the selected door or window: it is dragged
        const p = plan(), q = planXY(e); wallPush();
        S.opDrag = {...oh, id: e.pointerId, a: oh.o.a.slice(), b: oh.o.b.slice(), start: {x: q.x * p.w, y: q.y * p.h}}; S.noPan = true; return;
      }
      if(S.mode === 'opening'){                                                  // one pointer draws a stroke; a second one makes it a pinch
        S.noPan = true;
        S.opDraw = ptrs.size === 1 ? {id: e.pointerId, a: planXY(e), b: planXY(e), x0: e.clientX, y0: e.clientY} : null;
        return;
      }
      armLift(e); armPress(e);
      S.noPan = !S.mode && !!(lift || (e.target.closest && e.target.closest('[data-id],[data-cluster]')));       // a press on a thing never pans the map: only a press on empty space does
    });
    // an icon or a point of an LED strip: a mouse drags it after 4 px, a finger after a 350 ms press (it may wander 10 px meanwhile; more and nothing happens,
    // the map does not pan); a release drops it; Esc or a release at the start cancels; a short tap opens the sheet; a drag on empty space pans
    // a finger held about 500 ms on an empty spot opens the menu of the right button there; the release after it is no tap
    let press = null;
    function armPress(e){
      if(press){ clearTimeout(press.timer); press = null; }
      if(e.pointerType === 'mouse' || S.mode || ptrs.size !== 1 || lift || !EDIT() || !plan()) return;
      const t = e.target, x = e.clientX, y = e.clientY, id = e.pointerId;
      if(t.closest && t.closest('[data-id],[data-cluster]')) return;
      press = {id, fired: false, timer: setTimeout(() => {
        if(!press || press.id !== id || moved || ptrs.size !== 1) return;
        const ev = {clientX: x, clientY: y, target: t}; press.fired = true;
        try { if(navigator.vibrate) navigator.vibrate(25); } catch(_){}
        openCtx(ev, ctxEntries(ev));
      }, 500)};
    }
    function armLift(e){
      if(S.mode || ptrs.size !== 1) return;
      const ic = e.target.closest && e.target.closest('[data-id]');
      let t = null;
      const hit = ic && data.items.find(i => i.id === ic.dataset.id);
      if(hit && !hit.path) t = {it: hit};
      if(!t){                                                  // a point of a strip (its icon sits on the middle point)
        let best = 16;
        for(const it of data.items) (it.path || []).forEach((pt, i) => { const [sx, sy] = planToScreen(pt.x, pt.y), d = Math.hypot(sx - e.clientX, sy - e.clientY); if(d < best){ best = d; t = {it, i}; } });
      }
      if(!t || !EDIT()) return;
      lift = {...t, id: e.pointerId, mouse: e.pointerType === 'mouse', x0: e.clientX, y0: e.clientY, active: false, orig: t.i === undefined ? {x: t.it.x, y: t.it.y} : {...t.it.path[t.i]}};
      lift.timer = setTimeout(() => { if(lift && !moved) startLift(); }, lift.mouse ? 400 : 350);
    }
    const hiSnap = (l, at) => { if(l.i !== undefined) snapPoint(at, l.it.path[l.i - 1] || l.it.path[l.i + 1]); else if(WALL_KINDS.includes((cands.find(c => c.id === l.it.dev) || {}).category)) snapPoint(at, null, 16); };
    function startLift(){ lift.active = true; if(navigator.vibrate) navigator.vibrate(25); draw(); }
    function liftTo(l, at){
      S.drop = l.i === undefined && lift ? {z: zoneAt(at), x: at.x, y: at.y} : null;
      if(l.i === undefined){ l.it.x = at.x; l.it.y = at.y; }
      else { l.it.path[l.i] = at; const m = l.it.path[Math.floor(l.it.path.length / 2)]; l.it.x = m.x; l.it.y = m.y; }
    }
    function dropLift(keep){
      const l = lift; lift = null; S.drop = null; clearTimeout(l.timer);
      if(l.active){
        if(!keep) liftTo(l, l.orig);
        else if(l.i !== undefined) { const pts = l.it.path; liftTo(l, snapPoint(pts[l.i], pts[l.i - 1] || pts[l.i + 1])); }                          // a strip point: the walls and the axes
        else if(WALL_KINDS.includes((cands.find(c => c.id === l.it.dev) || {}).category)) liftTo(l, snapPoint({x: l.it.x, y: l.it.y}, null, 16));   // a wall thing: onto the wall
        draw(); if(keep) changed();
      }
    }
    document.addEventListener('keydown', e => { if(e.key === 'Escape' && lift && box.isConnected) dropLift(false); });
    view.addEventListener('pointermove', e => {
      const prev = ptrs.get(e.pointerId); if(!prev) return;
      if(S.drag){ editDrag(e); return; }
      if(S.opDrag && S.opDrag.id === e.pointerId){ opDragTo(S.opDrag, e); moved = true; draw(); return; }
      if(S.opDraw && S.opDraw.id === e.pointerId && ptrs.size === 1){ S.opDraw.b = planXY(e); ptrs.set(e.pointerId, {x: e.clientX, y: e.clientY}); moved = true; draw(); return; }
      if(lift && lift.id === e.pointerId){
        if(lift.active){ liftTo(lift, planXY(e)); hiSnap(lift, planXY(e)); draw(); return; }
        const d = Math.hypot(e.clientX - lift.x0, e.clientY - lift.y0);
        if(lift.mouse && d > 4){ clearTimeout(lift.timer); startLift(); liftTo(lift, planXY(e)); hiSnap(lift, planXY(e)); draw(); return; }          // a mouse drags at once
        if(!lift.mouse && d > 10){ clearTimeout(lift.timer); lift = null; moved = true; }                                  // a finger moved before the press: nothing, and no pan
      }
      if(ptrs.size === 2){                              // pinch: zoom about the middle of the two fingers
        const other = [...ptrs.entries()].find(([id]) => id !== e.pointerId)[1];
        const d0 = Math.hypot(prev.x - other.x, prev.y - other.y), d1 = Math.hypot(e.clientX - other.x, e.clientY - other.y);
        if(d0 > 0) zoomAt((e.clientX + other.x) / 2, (e.clientY + other.y) / 2, d1 / d0);
        moved = true;
      } else if(S.noPan){
        if(Math.hypot(e.clientX - start.x, e.clientY - start.y) > 10) moved = true;          // it began on a thing: not a tap any more, but never a pan
      } else if(start && (moved || Math.hypot(e.clientX - start.x, e.clientY - start.y) > 7)){
        moved = true; S.userZoomed = true; S.ox = start.ox + e.clientX - start.x; S.oy = start.oy + e.clientY - start.y; keepInView();
        start.ox = S.ox - (e.clientX - start.x); start.oy = S.oy - (e.clientY - start.y); placeSoon();     // held at the edge: a way back moves it at once
      }
      ptrs.set(e.pointerId, {x: e.clientX, y: e.clientY});
    });
    let lastCorner = {i: -1, at: 0};
    const panFromRest = () => {                     // a finger of a pinch lifted: the other pans on from here, not from where it was pressed
      const [o] = ptrs.values(); if(ptrs.size === 1) start = {x: o.x, y: o.y, ox: S.ox, oy: S.oy};
    };
    const up = e => {
      const was = ptrs.has(e.pointerId); ptrs.delete(e.pointerId); panFromRest();
      let longp = false; if(press && press.id === e.pointerId){ clearTimeout(press.timer); longp = press.fired; press = null; }
      if(S.opDrag && S.opDrag.id === e.pointerId){                               // a handle let go: its sheet (open already: kept as it is) follows the new width
        const d = S.opDrag; S.opDrag = null;
        if(moved){ changed(); if(S.opResized) S.opResized(d.o); } else if(S.opResized) draw(); else openingSheet(d.o);
        return;
      }
      if(S.opDraw && S.opDraw.id === e.pointerId){                               // a stroke: an opening on the nearest wall; a tap: the one under it
        const D = S.opDraw; S.opDraw = null;
        if(sheetHolds()){ draw(); return; }
        if(Math.hypot(e.clientX - D.x0, e.clientY - D.y0) >= 8) newOpening(D.a, D.b);
        else { const h = hitWall(e); if(h && h.op) openingSheet(h.op); }
        draw(); return;
      }
      if(S.drag){                                                                // a corner let go; two quick presses on one corner delete it
        const d = S.drag; S.drag = null;
        if(!d.moved && !d.fresh){ if(lastCorner.i === d.i && Date.now() - lastCorner.at < 400){ editDelete(d.i); lastCorner = {i: -1, at: 0}; } else lastCorner = {i: d.i, at: Date.now()}; }
        draw(); return;
      }
      if(lift && lift.id === e.pointerId){
        const active = lift.active, back = Math.hypot(e.clientX - lift.x0, e.clientY - lift.y0) < 8;
        dropLift(!back);                                     // a release back at the start cancels
        if(active) return;                                   // it was a lift, not a tap
      } if(was && !moved && !longp && ptrs.size === 0 && e.type === 'pointerup') tap(e); };
    view.addEventListener('pointerup', up); view.addEventListener('pointercancel', e => { ptrs.delete(e.pointerId); panFromRest(); S.opDraw = null; if(lift) dropLift(false); });
    view.addEventListener('wheel', e => { e.preventDefault(); zoomAt(e.clientX, e.clientY, e.deltaY < 0 ? 1.15 : 1 / 1.15); }, {passive: false});
    function zoomAt(cx, cy, k){                  // from half the fitted plan to 8 times it (at most 6): a phone at 6 showed one wall
      const fs = fitScale(); if(!(k > 0) || !isFinite(k) || !(fs > 0)) return;
      const r = view.getBoundingClientRect(), nx = clamp(S.scale * k, fs / 2, Math.max(fs, Math.min(6, fs * 8))), f = nx / S.scale;
      S.userZoomed = true; S.ox = (cx - r.left) - ((cx - r.left) - S.ox) * f; S.oy = (cy - r.top) - ((cy - r.top) - S.oy) * f; S.scale = nx; keepInView(); placeSoon();
    }
    function fitScale(){ const p = plan(), w = view.clientWidth, h = view.clientHeight; return p && w && h ? Math.min(w / (S.rot ? p.h : p.w), h / (S.rot ? p.w : p.h)) * 0.98 : 0; }
    function keepInView(){                       // a pan or a zoom never takes the plan off the pane: half the pane (or half the plan) stays covered
      const p = plan(), vw = view.clientWidth, vh = view.clientHeight; if(!p || !vw || !vh) return;
      const W = (S.rot ? p.h : p.w) * S.scale, H = (S.rot ? p.w : p.h) * S.scale, dx = S.rot ? W : 0;      // turned, the plan lies left of ox
      const mx = Math.min(W, vw) / 2, my = Math.min(H, vh) / 2;
      S.ox = clamp(S.ox - dx, mx - W, vw - mx) + dx; S.oy = clamp(S.oy, my - H, vh - my);
    }
    const planToScreen = (x, y) => {                                           // a point of the plan (0..1) -> client coordinates
      const p = plan(), vr = view.getBoundingClientRect(), X = x * p.w * S.scale, Y = y * p.h * S.scale;
      const l = vr.left + view.clientLeft, t = vr.top + view.clientTop;                           // the pane's border is outside the plan's origin
      return S.rot ? [l + S.ox - Y, t + S.oy + X] : [l + S.ox + X, t + S.oy + Y];
    };
    function planXY(e){
      const p = plan(), vr = view.getBoundingClientRect(), a = e.clientX - vr.left - view.clientLeft - S.ox, b = e.clientY - vr.top - view.clientTop - S.oy;
      const X = (S.rot ? b : a) / (p.w * S.scale), Y = (S.rot ? -a : b) / (p.h * S.scale);
      return {x: Math.min(1, Math.max(0, X)), y: Math.min(1, Math.max(0, Y))};
    }

