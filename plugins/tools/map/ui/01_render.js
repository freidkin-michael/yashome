  // ---- the map: render() draws one plan (the editor, a tab, a read-only scene) ----
  // opts (MapScene): {data, cands, rooms, auto, wiring} a copy to show instead of the house's map; readonly: no taps, nothing stored
  async function render(box, opts = {}){
    const SHOW_ONLY = !!opts.readonly;
    box.innerHTML = '<div class="bindcaption">&hellip;</div>';
    let data, cands = [], rooms = [], prefs = {};
    try {
      data = opts.data ? JSON.parse(JSON.stringify(opts.data)) : await Home.api('/api/map');
      cands = opts.cands || await Home.api('/api/map/candidates');
      rooms = opts.rooms || await Home.api('/api/rooms').catch(() => []);
      if(!SHOW_ONLY) prefs = opts.prefs || await Home.api('/api/map/prefs').catch(() => ({}));
    } catch(e){ box.textContent = e.message || String(e); return; }
    if(SHOW_ONLY) box.style.pointerEvents = 'none';                  // a scene: no sheet, no tool, nothing that could write
    // the editing tools: Settings -> Home map has them; the map tab has them only when the setting says so
    const TOOLS_HERE = SHOW_ONLY || !!opts.editing || !!prefs.tab_edit;
    const stale = LOADED && data.ui_v && String(data.ui_v) !== LOADED;      // the map screen changed on the house since this page loaded it
    const noEmptyPaths = () => { for(const it of data.items) if(it.path && !it.path.length) delete it.path; };      // only a strip has a path: [] from the house is no path
    noEmptyPaths();
    data.walls = data.walls || []; data.openings = data.openings || [];      // walls inside a zone, doors and windows
    const imgs = {};                                   // plan key -> blob URL
    const S = {live: localStorage.getItem('map.live') !== '0', sig: {}, mode: '', pending: null, poly: [], pathItem: null, seg: null, scale: 1, ox: 0, oy: 0, dirty: false, saving: false, auto: [], wiring: [],
      wires: localStorage.getItem('map.wires') !== '0', radio: localStorage.getItem('map.radio') !== '0'};      // the two layers: kept per browser
    const plan = () => data.scheme || null;                 // {w, h} of the house's scheme: the frame of every coordinate
    const placedDev = () => new Set(data.items.filter(i => i.kind === 'device').map(i => i.dev));
    const unplaced = () => cands.filter(c => !placedDev().has(c.id));
    const realName = c => (((Home.devices && Home.devices()) || []).find(d => d.id === c.id) || {}).name || c.name;      // the house's name
    const dispName = c => showName(realName(c));                     // the name the dashboard shows
    const roomOfC = c => (Home.roomOf ? Home.roomOf(c.id) : '') || c.room || '';
    const mapLabel = it => {                                         // the name on the plan: the house's short label, else the name without a "(room)" that the zone already says
      const c = cands.find(x => x.id === it.dev) || {};
      if(it.kind !== 'load' && c.label) return showName(c.label);
      const n = nameOf(it), m = /^(.*\S)\s*\(([^()]*)\)\s*$/.exec(n), z = zoneAt(it);
      return m && z && [z.name, showName(z.name)].some(x => m[2].trim().toLowerCase() === String(x).trim().toLowerCase()) ? m[1] : n;
    };
    const nameOf = it => it.kind === 'load' ? showName(it.name) : (dispName(cands.find(c => c.id === it.dev) || {id: it.dev, name: it.dev}));
    const iconKey = it => it.kind === 'load' ? (SVG[it.type] ? it.type : 'other') : ((cands.find(c => c.id === it.dev) || {}).category in SVG ? (cands.find(c => c.id === it.dev) || {}).category : 'other');
    const iconOf = it => ico(iconKey(it), 20);

    box.innerHTML = `${stale ? `<div class="bindcaption" style="padding:8px 0;color:#ffb020">${esc(i18n('The page runs an older map screen: reload it (Ctrl+F5)'))} <button class="dlg-btn" onclick="location.reload()">${esc(i18n('Reload'))}</button></div>` : ''}<style>.mapbar,[data-m=view],[data-m=view] *{-webkit-user-select:none;user-select:none;-webkit-touch-callout:none}.mapbar .sec{display:contents}.mapbar .moreb{display:none}.mapbar.narrow .moreb{display:inline-block}.mapbar.narrow .sec{display:none}.mapbar.narrow.open .sec{display:flex;gap:8px;flex-wrap:wrap;align-items:center;flex-basis:100%}[data-dim="1"]>svg{opacity:.55}.mb,.mn{display:none}[data-m=stage].big .mb,[data-m=stage].big .mn,.mn.always,[data-id]:hover .mn{display:block}.mn.always{font-size:max(12px,calc(12px * var(--one,1) / var(--inv,1)))!important}[data-id]:hover .mn{visibility:visible!important;z-index:9}@keyframes mpulse{0%{box-shadow:0 0 0 0 rgba(61,220,132,.8)}100%{box-shadow:0 0 0 16px rgba(61,220,132,0)}}@keyframes mwave{0%{box-shadow:0 0 0 0 rgba(74,163,255,.8)}100%{box-shadow:0 0 0 14px rgba(74,163,255,0)}}</style><div class="mapbar" style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:8px">
        <button class="dlg-btn" data-m="fit" title="${esc(i18n('Fit the plan'))}" style="padding:4px 8px">${ico('fit', 18)}</button>
        <button class="dlg-btn" data-m="find" title="${esc(i18n('Find on the map'))}" style="padding:4px 8px">${ico('search', 18)}</button><button class="dlg-btn" data-m="left" title="${esc(i18n('The things not on the plan yet: pick one, then tap its spot.'))}" style="padding:4px 12px;font-size:15px"></button><button class="dlg-btn moreb" data-m="more" style="padding:4px 8px" title="${esc(i18n('More'))}">${ico('menu', 18)}</button>
        <span class="sec"><label style="font-size:14px"><input type="checkbox" data-m="live" ${S.live ? 'checked' : ''}> ${esc(i18n('State'))}</label><button class="dlg-btn" data-m="legend" title="${esc(i18n('What each icon means.'))}" style="padding:4px 10px">${esc(i18n('Legend'))}</button>
        <label style="font-size:14px"><input type="checkbox" data-m="wires" ${S.wires ? 'checked' : ''}> ${esc(i18n('Wires'))}</label>
        <label style="font-size:14px"><input type="checkbox" data-m="radio" ${S.radio ? 'checked' : ''}> ${esc(i18n('IR'))}</label>
        <button class="dlg-btn" data-m="underlay" title="${esc(i18n('A photo or a drawing of the flat under the rooms, to draw them along it.'))}" style="padding:4px 10px">${esc(i18n('Plan of the flat'))}</button>
        <button class="dlg-btn" data-m="walltool" style="padding:4px 10px" title="${esc(i18n('Walls inside rooms'))}">${esc(i18n('Walls'))}</button>
        <button class="dlg-btn" data-m="optool" style="padding:4px 10px" title="${esc(i18n('Doors and windows: draw one along a wall'))}">${esc(i18n('Openings'))}</button>
        <button class="dlg-btn" data-m="newroom" style="padding:4px 10px" title="${esc(i18n('A new room: a small outline in the middle of the plan, to drag to its place'))}">${esc(i18n('New room'))}</button>
        </span><span data-m="state" class="bindcaption"></span></div>
      <div data-m="view" style="position:relative;overflow:hidden;border:1px solid var(--line);border-radius:10px;height:70vh;background:#0b0e13;touch-action:none">
        <div data-m="stage" style="position:absolute;left:0;top:0;transform-origin:0 0"><img data-m="img" draggable="false" style="display:block;width:100%;user-select:none"><img data-m="ul" draggable="false" alt="" style="display:none">
          <svg data-m="svg" style="position:absolute;left:0;top:0;width:100%;height:100%;pointer-events:none" preserveAspectRatio="none"></svg><div data-m="icons"></div></div>
        <div data-m="clhint" style="display:none;position:absolute;left:8px;bottom:8px;background:var(--card);padding:4px 8px;border-radius:8px;font-size:12px;max-width:60%;pointer-events:none"></div>
        <div data-m="legend" style="display:none;position:absolute;right:8px;bottom:8px;background:var(--card);padding:8px 10px;border-radius:8px;font-size:13px;line-height:1.6;max-width:260px"></div>
        <div data-m="hint" class="bindcaption" style="position:absolute;left:8px;top:8px;background:var(--card);padding:6px 10px;border-radius:8px;display:none;font-size:14px;font-style:normal;color:#e6edf5"></div></div>
      <div data-m="sheet" style="display:none"></div>`;
    const q = a => box.querySelector(`[data-m="${a}"]`);
    const view = q('view'), stage = q('stage'), sheet = q('sheet');
    box.style.position = 'relative';
    view.addEventListener('selectstart', e => e.preventDefault());                                           // a long press selects no label
    const wide = () => box.clientWidth >= 900;
    const setRot = () => { const r = box.clientWidth < 700 && window.innerHeight > window.innerWidth ? 1 : 0; const was = S.rot; S.rot = r; return r !== was; };       // a portrait phone: the scheme is turned
    setRot();
    const layoutBar = () => box.querySelector('.mapbar').classList.toggle('narrow', box.clientWidth < 600);
    layoutBar();
    q('more').onclick = () => box.querySelector('.mapbar').classList.toggle('open');
    if(window.RESTRICTED) q('underlay').style.display = 'none';                                              // restricted: no picture from outside
    if(!TOOLS_HERE) ['underlay', 'left', 'walltool', 'optool', 'newroom'].forEach(k => { q(k).style.display = 'none'; });   // view only on the tab
    const ownerTools = () => { if(window.RESTRICTED) ['left', 'walltool', 'optool'].forEach(k => { q(k).style.display = EDIT() && TOOLS_HERE ? '' : 'none'; }); };   // while it may edit
    const sizeView = () => {                                       // a phone: the pane is as tall as the plan is at the width of the screen; else all that is left
      const free = window.innerHeight - view.getBoundingClientRect().top - 14, p = plan();
      view.style.height = Math.max(200, p && view.clientWidth < 700 && !S.rot ? Math.min(free, view.clientWidth * p.h / p.w * 1.04) : Math.max(S.rot ? 300 : 320, free)) + 'px';
    };

    // ---- saving: every change is sent whole after a short pause, with the revision it started from ----
    let timer = null;
    const KEY = {rooms: r => r.id, items: i => i.id, links: l => [l.load, l.dev, l.code, (l.seg || []).join('-')].join('|'), walls: w => w.id, openings: o => o.id};
    const snap = () => JSON.parse(JSON.stringify({rooms: data.rooms, items: data.items, links: data.links, walls: data.walls, openings: data.openings}));
    let base = snap();                                  // what the house had when this tab last loaded or saved
    // the house's map changed under us (another tab): what this tab changed since `base` (added, changed, removed) is laid over the new one
    function rebase(srv){
      for(const k of Object.keys(KEY)){
        const f = KEY[k], was = new Map((base[k] || []).map(x => [f(x), JSON.stringify(x)])), mine = new Map((data[k] || []).map(x => [f(x), x]));
        const out = new Map((srv[k] || []).map(x => [f(x), x]));
        for(const [id, x] of mine) if(was.get(id) !== JSON.stringify(x)) out.set(id, x);
        for(const id of was.keys()) if(!mine.has(id)) out.delete(id);
        data[k] = [...out.values()];
      }
      data.rev = srv.rev; noEmptyPaths();
    }
    const changed = () => {
      if(SHOW_ONLY){ draw(); return; }
      const n0 = data.openings.length; data.openings = data.openings.filter(onAnyWall); S.opGone = (S.opGone || 0) + n0 - data.openings.length;   // a room deleted, merged or redrawn: its doors go with its walls
      S.dirty = true; S.gen = (S.gen || 0) + 1; q('state').textContent = '\u2026'; q('state').title = ''; clearTimeout(timer); timer = setTimeout(save, 700); draw(); };
    const put = async () => {
      const was = base, sent = snap(), gen = S.gen || 0, sentOps = new Set(sent.openings.map(o => o.id));
      const r = await Home.api('/api/map', {method: 'PUT', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({rev: data.rev, rooms: data.rooms, items: data.items, links: data.links, walls: data.walls, openings: data.openings})});
      data.rev = r.rev; base = sent; S.dirty = (S.gen || 0) !== gen;
      if(JSON.stringify(sent.links) !== JSON.stringify(was.links)) reloadWiring();      // the links are the wiring's: a removed one goes too
      if(Home.refreshTabs) Home.refreshTabs();                         // the tab bar follows the zones at once
      for(const z of r.zones || []){ const mine = data.rooms.find(x => x.id === z.id); if(mine) mine.house_room = z.house_room; }       // the room each zone became
      q('state').onclick = null; q('state').title = '';
      q('state').textContent = (r.kept || []).length ? i18n('Kept, a rule names it') + ': ' + r.kept.map(k => showName(k.room)).join(', ') : i18n('Saved');
      if(r.openings_dropped){                                          // the house dropped some of what was sent: those go here too, a newer edit stays
        const kept = new Set(((await Home.api('/api/map')).openings || []).map(o => o.id));
        data.openings = data.openings.filter(o => kept.has(o.id) || !sentOps.has(o.id));
      }
      const gone = (S.opGone || 0) + (r.openings_dropped || 0); S.opGone = 0;
      if(gone){ q('state').textContent = i18n('{0} openings removed: no wall under them', gone); draw(); }
    };
    async function save(){
      if(SHOW_ONLY || !EDIT()) return;                                // restricted: only the session a plug-in lets edit saves
      if(S.saving){ timer = setTimeout(save, 400); return; }
      S.saving = true;
      try {
        try { await put(); }
        catch(e){
          if(e.status !== 409 && !/changed meanwhile/.test(e.detail || e.message || '')) throw e;
          rebase(await Home.api('/api/map')); await put(); draw();           // once more on top of the new revision
        }
      } catch(e){
        const msg = e.message || String(e), st = q('state');
        if(msg.length > 40) st.innerHTML = esc(i18n('Not saved')) + ' ' + (Home.icon ? Home.icon('info', 14) : ''); else st.textContent = msg; st.title = msg;          // a long answer: the tooltip, and a tap shows it (a tablet cannot hover)
        st.onclick = msg.length > 40 ? () => { st.textContent = msg; st.onclick = null; } : null;
        if(/a room named/.test(e.detail || e.message || '')){ data.rooms = JSON.parse(JSON.stringify(base.rooms)); S.dirty = false; draw(); }       // the name stays what it was
      }
      S.saving = false;
    }
    const flush = async () => {                                   // before anything that takes the house's copy: send what is waiting
      clearTimeout(timer);
      while(S.saving) await new Promise(r => setTimeout(r, 50));
      if(S.dirty) await save();
    };

