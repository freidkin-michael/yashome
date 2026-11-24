    // ---- taps ----
    function tap(e){
      if(S.mode === 'edit' || sheetHolds()) return;
      const hit = document.elementFromPoint(e.clientX, e.clientY);                 // the pointer is captured by the view: ask what is under it
      const cl = hit && hit.closest ? hit.closest('[data-cluster]') : null;
      if(cl && !S.mode){
        const ids = cl.dataset.cluster.split(','), was = S.scale;
        zoomTo(ids);
        const still = [...q('icons').querySelectorAll('[data-cluster]')].find(c => ids.every(id => c.dataset.cluster.split(',').includes(id)));
        if(still || S.scale === was){ S.spider = {ids, scale: S.scale}; place(); }      // zooming did not part them: fan them out
        return;
      }
      const icon = hit && hit.closest ? hit.closest('[data-id]') : null;
      if(S.spider && !(icon && icon.dataset.fan)){ S.spider = null; place(); if(!icon) return; }     // a tap beside the fan closes it
      const fx = !S.mode && icon && data.items.find(i => i.id === icon.dataset.id && i.kind === 'device');
      const fdev = fx && ((Home.devices && Home.devices()) || []).find(d => d.id === fx.dev && d.ir_power);
      if(fdev && Home.openDevice){ Home.openDevice(fdev.id); return; }          // an IR fixture opens its own window: its zones and what was sent
      const at = planXY(e);
      if(S.mode === 'wall'){ wallTap(e, at); return; }
      if(S.mode === 'linkpick'){                                                  // the lamp a switch turns on
        const tgt = icon && data.items.find(i => i.id === icon.dataset.id);
        if(tgt && tgt.kind === 'load' && !data.links.some(l => l.load === tgt.id && l.dev === S.linkFrom.dev && l.code === S.linkFrom.code)) data.links.push({load: tgt.id, dev: S.linkFrom.dev, code: S.linkFrom.code, note: '', seg: []});
        S.mode = ''; S.linkFrom = null; changed(); return;
      }
      if(S.mode === 'path'){ const pts = S.pathItem.points; pts.push(snapPoint(at, pts[pts.length - 1])); S.hover = null; draw(); return; }
      if(S.mode === 'seg'){                                                         // the nearest point of the strip's path
        const it = data.items.find(i => i.id === S.seg.load), p = plan();
        if(it && it.path && p){
          let best = 0, bd = 1e9;
          it.path.forEach((a, i) => { const d = Math.hypot((a.x - at.x) * p.w, (a.y - at.y) * p.h); if(d < bd){ bd = d; best = i; } });
          if(!S.seg.pts.includes(best)) S.seg.pts.push(best);
          if(S.seg.pts.length === 2){
            const [a, b] = S.seg.pts.sort((x, y) => x - y);
            data.links.push({load: S.seg.load, dev: S.seg.dev, code: S.seg.code, note: '', seg: [a, b]}); S.mode = ''; S.seg = null; changed(); return;
          }
        }
        draw(); return;
      }
      if(S.mode === 'focus'){ S.mode = ''; S.pending = null; draw(); }      // a tap elsewhere: the Move offer goes, the tap acts as usual
      if(S.mode === 'place'){ data.items.push({id: uid(), kind: 'device', dev: S.pending.id, name: '', type: '', x: at.x, y: at.y, room: ''}); S.mode = ''; S.pending = null; changed(); return; }
      if(S.mode === 'move'){ const it = data.items.find(i => i.id === S.pending.id); if(it){ it.x = at.x; it.y = at.y; } S.mode = ''; S.pending = null; changed(); return; }
      if(icon && !EDIT()){                                                  // a watcher: a thing opens its device (a load: the one that switches it)
        const it = data.items.find(i => i.id === icon.dataset.id), ln = it && data.links.find(l => l.load === it.id);
        const dev = it && (it.kind === 'device' ? it.dev : ln && ln.dev);
        if(dev && !dev.startsWith('blaster:') && !dev.startsWith('thread:') && Home.openDevice) Home.openDevice(dev);
        return;
      }
      if(icon){ itemSheet(data.items.find(i => i.id === icon.dataset.id)); return; }
      if(!plan() || !EDIT()){ closeSheet(); closeCtx(); return; }
      const lz = labelHit(e); if(lz){ zoneSheet(lz); return; }
      const wh = hitWall(e); if(wh && wh.op){ openingSheet(wh.op); return; }      // a door or a window: its own card, in any mode
      closeSheet(); closeCtx();                                                  // an empty spot: a tap only closes (the card is in the right-button menu)
    }
    const tapMark = Object.assign(document.createElement('div'), {className: 'map-tapmark'});      // the point a popover belongs to
    tapMark.style.cssText = 'display:none;position:absolute;width:18px;height:18px;margin:-9px 0 0 -9px;border:2px solid #ffb020;border-radius:50%;pointer-events:none;z-index:49';
    box.append(tapMark);
    const lastTap = {x: 0, y: 0, at: 0};
    view.addEventListener('pointerdown', e => {                    // a tap inside the open card is no new spot: the card stays where it is
      if(sheet.contains(e.target)) return;
      lastTap.x = e.clientX; lastTap.y = e.clientY; lastTap.at = Date.now();
    }, true);
    let pressed = 0;                                                  // a press anywhere in the map outside the card (the toolbar too)
    box.addEventListener('pointerdown', e => { if(!sheet.contains(e.target)) pressed++; }, true);
    const sheetOff = () => { S.sheetDirty = S.sheetExit = S.opResized = null; };
    const closeSheet = () => { sheetOff(); sheet.style.display = 'none'; sheet.innerHTML = ''; tapMark.style.display = 'none'; if(S.opSel){ S.opSel = null; draw(); } };
    // a sheet with edits not applied (a door's): a tap on the plan is its Exit (the question), not a new spot
    const sheetHolds = () => { if(!S.sheetDirty || !S.sheetDirty() || sheet.style.display === 'none') return false; S.sheetExit(); return true; };
    document.addEventListener('keydown', e => {                    // Esc closes the open card (a field in it first loses its focus)
      if(e.key !== 'Escape' || sheet.style.display === 'none' || !sheet.isConnected) return;
      if(Home.modalId && Home.modalId()) return;                   // a window over the map takes Escape alone
      if(sheet.contains(document.activeElement) && /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName)){ document.activeElement.blur(); return; }
      if(S.sheetExit){ S.sheetExit(); return; }                     // a sheet with Exit: its own way out (unsaved edits ask)
      closeSheet();
    }, true);
    const finishPath = () => {                                                   // a strip drawn (or re-drawn) with its points: saved, its handle is the middle
      const P = S.pathItem;
      if(!P || P.points.length < 2) return;
      const mid = P.points[Math.floor(P.points.length / 2)], old = data.items.find(i => i.id === P.id);
      if(old){
        Object.assign(old, {path: P.points, smooth: P.smooth, x: mid.x, y: mid.y});
        data.links = data.links.filter(l => !(l.load === old.id && l.seg && l.seg.length && l.seg[1] >= P.points.length));
      } else data.items.push({id: P.id, kind: 'load', dev: '', name: P.name, type: 'led', x: mid.x, y: mid.y, room: '', path: P.points, smooth: P.smooth});
      S.mode = ''; S.pathItem = null; changed();
    };
    const phone = () => !matchMedia('(min-width: 600px)').matches;
    const openSheet = html => {                                     // beside the last tap (a toolbar button: the map's top right corner)
      const was = sheet.style.display === 'block' && sheet.style.position === 'absolute' && sheet.dataset.tap === String(pressed);   // open, no press in the map since: it stays put
      sheetOff(); sheet.onclick = null; sheet.innerHTML = html;
      const base = 'display:block;overflow:auto;background:var(--card);border:1px solid var(--line);z-index:50;box-shadow:0 4px 16px rgba(0,0,0,.35);';
      const br = box.getBoundingClientRect(), vr = view.getBoundingClientRect(), near = Date.now() - lastTap.at < 3000;
      if(was && !phone()){ sheet.style.display = 'block'; return sheet; }      // its content changed (a key switched): the same card, the same spot
      if(near){ tapMark.style.left = (lastTap.x - br.left) + 'px'; tapMark.style.top = (lastTap.y - br.top) + 'px'; tapMark.style.display = 'block'; }
      else tapMark.style.display = 'none';
      if(phone()){ sheet.style.cssText = base + 'position:fixed;left:0;right:0;bottom:0;max-height:45vh;border-radius:12px 12px 0 0;padding:12px 16px'; return sheet; }
      const W = Math.min(360, vr.width - 16), H = Math.min(480, vr.height - 16), tx = near ? lastTap.x : vr.right - 8, ty = near ? lastTap.y : vr.top + 8;
      let left = tx + 16;
      if(left + W > vr.right - 8) left = tx - 16 - W;
      left = Math.max(vr.left + 8, Math.min(left, vr.right - 8 - W));
      const top = Math.max(vr.top + 8, Math.min(ty - 24, vr.bottom - 8 - H));
      sheet.style.cssText = base + `position:absolute;left:${left - br.left}px;top:${top - br.top}px;width:${W}px;max-height:${H}px;border-radius:10px;padding:12px 14px`;
      sheet.dataset.tap = String(pressed);
      return sheet;
    };
    function reveal(x, y){                                          // pan so that the point is not under the sheet
      const p = plan(); if(!p || sheet.style.display === 'none') return;
      const vr = view.getBoundingClientRect(), sr = sheet.getBoundingClientRect(), m = 48;
      const [sx, sy] = planToScreen(x, y);
      if(!phone()) return;                                          // a popover sits beside the point: nothing to move
      if(sy > sr.top - m) S.oy -= sy - (sr.top - m);
      S.userZoomed = true; place();
    }
    const chanName = (dev, code) => {                              // a channel as people name it, never its code
    const c = (((cands.find(x => x.id === dev) || {}).controls) || []).find(x => x.code === code) || {};
    return i18n(c.label && !/^(state|switch)(_\w+)?$/i.test(c.label) ? c.label : (/(_|l)(\d+)$/.exec(code) || [])[2] ? i18n('Channel') + ' ' + /(\d+)$/.exec(code)[1] : 'Power');
  };
  const row = (id, text, sub) => `<div data-pick="${esc(id)}" style="padding:10px 4px;border-bottom:1px solid var(--line);cursor:pointer;font-size:16px">${esc(text)}${sub ? ` <span class="bindcaption">${esc(sub)}</span>` : ''}</div>`;

