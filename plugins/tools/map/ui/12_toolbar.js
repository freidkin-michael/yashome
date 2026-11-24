    // ---- toolbar ----
    q('fit').onclick = fit;
    q('find').onclick = () => thingList(esc(i18n('Find on the map')), '', id => { closeSheet(); focusDevice(id, true); }, '',
      () => cands.filter(c => placedDev().has(c.id)));                    // what is on the plan; a pick zooms to it, pulses it, offers Move
    q('left').onclick = () => thingList(esc(i18n('Left to place')) + ': ' + unplaced().length, '', id => { S.mode = 'place'; S.pending = {id}; closeSheet(); draw(); });       // a pick, then a tap on the plan
    q('live').onchange = () => { S.live = q('live').checked; localStorage.setItem('map.live', S.live ? '1' : '0'); draw(); };
    q('legend').onclick = () => {
      const l = box.querySelector('div[data-m="legend"]');
      l.innerHTML = (prefs.cluster_hint === false ? '' : clusterLegend()) + [['\u25cf \u25cb', 'a key on / off'], ['', 'a lamp that is on glows, brighter when brighter'], ['27\u00b0C\u00a0\u00a045%', 'temperature and humidity'], ['', 'motion: pulses while active'], ['', 'a phone and its owner: the room it is in'],
                     ['open', 'a door or window open: red'], ['!', 'no contact (grey): since when is in the tip'], ['', 'AC: blue cool, orange heat, set temperature'], ['', 'dimmed: not heard for long'],
                     ['\u2014', 'Wires: from a switch, socket or controller to what it feeds'], ['- -', 'Dashed: IR from a blaster']]
        .map(r => `<div><b>${esc(r[0])}</b> ${esc(i18n(r[1]))}</div>`).join('') + (marksOn() ? `<div data-legend="on"><b><span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:#3ddc84;border:2px solid #0f141b;vertical-align:middle"></span></b> ${esc(i18n('a thing that is on: a filled dot at the bottom right of its ring'))}</div>` : '') + '<hr style="border:0;border-top:1px solid var(--line)">' +
        Object.keys(KIND_NAMES).map(k => `<div style="display:flex;gap:8px;align-items:center">${ico(k, 18)} ${esc(kindName(k))}</div>`).join('');
      l.style.display = l.style.display === 'none' ? 'block' : 'none';
    };
    for(const k of ['wires', 'radio']) q(k).onchange = () => { S[k] = q(k).checked; localStorage.setItem('map.' + k, S[k] ? '1' : '0'); draw(); };
    q('underlay').onclick = () => underlaySheet();
    q('walltool').onclick = () => { S.mode = S.mode === 'wall' ? '' : 'wall'; S.wallStart = null; S.wallHist = []; S.wallRedo = []; closeSheet(); draw(); };
    q('newroom').onclick = () => newRoomSheet({x: 0.5, y: 0.5});
    q('optool').onclick = () => { S.mode = S.mode === 'opening' ? '' : 'opening'; S.opDraw = null; S.opMsg = ''; S.wallHist = []; S.wallRedo = []; closeSheet(); draw(); };
    window.addEventListener('restricted-role', () => { if(box.isConnected) draw(); });          // the session may edit now, or no more
    window.addEventListener('resize', () => { if(box.isConnected){ layoutBar(); const turned = setRot(); fit(); if(turned) draw(); } });
    new ResizeObserver(() => requestAnimationFrame(() => { if(box.isConnected && !S.userZoomed) fit(); })).observe(box);   // next frame: a fit inside the callback loops

    S.ownLinks = !opts.data;
    if(opts.data){ S.auto = opts.auto || []; S.wiring = opts.wiring || []; }
    else {
      try { S.auto = await Home.api('/api/map/auto'); } catch(e){ S.auto = []; }
      try { const w = await Home.api('/api/wiring'); S.wiring = Array.isArray(w && w.entries) ? w.entries : []; } catch(e){ S.wiring = []; }
    }
    if(!await loadImage()) return;
    await loadWalls();
    draw();
    if(!SHOW_ONLY) relayout = () => { if(box.isConnected) place(); };
    if(!SHOW_ONLY) redraw = () => { if(box.isConnected) paintState(); };    // a state frame: only what changed (a scene paints its own copy)
    if(!SHOW_ONLY && !RO){                                                   // where the people are: now, then every 30 s while this map is open
      loadPeople();
      const people = setInterval(() => { if(!box.isConnected){ clearInterval(people); return; } if(S.live) loadPeople();
        if(cands.some(c => c.stale)) Home.api('/api/map/candidates').then(c => { cands = c; paintState(); }).catch(() => {}); }, 30000);    // the sign goes without a reopen
    }
    if(!SHOW_ONLY) window.MapView = {zoomTo: (ids, most) => { if(box.isConnected) zoomTo(ids, most); }, fit: () => { if(box.isConnected) fit(); }};   // the live plan, for a guide that points at it
    return {                                                         // what a scene drives
      data: () => data,
      set(part){ Object.assign(data, JSON.parse(JSON.stringify(part))); noEmptyPaths(); data.walls = data.walls || []; data.openings = data.openings || []; place(); draw(); },
      draw: () => draw(), fit: () => fit(), zoomTo: (ids, most) => zoomTo(ids, most), focusDevice: id => focusDevice(id),
      layers(wires, radio){ S.wires = !!wires; S.radio = !!radio; draw(); },
      lines(auto, wiring){ S.auto = auto || []; S.wiring = wiring || []; draw(); },     // the radio lines and the wiring's IR feeds
      underlay(show){ if(data.underlay){ data.underlay = {...data.underlay, show: !!show}; return paintUnderlay(); } },
      el: id => q('icons').querySelector(`[data-id="${CSS.escape(id)}"]`), bar: name => box.querySelector(`[data-m="${name}"]`),
    };
  }
