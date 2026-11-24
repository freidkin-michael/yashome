// Home map (owner only): the floor plan, the devices and loads on it, what controls what. Labels are English source text; i18n.json translates them.
(() => {
  const LOADED = (document.currentScript && new URL(document.currentScript.src).searchParams.get('v')) || '';       // the build this page loaded
  const esc = Home.escapeHtml;
  const showName = s => (Home.showName ? Home.showName(s) : s);     // for drawing only: a name stays the key everywhere else
  // detail by zoom: names and values need a big enough icon (unless the setting draws them always)
  const detailLevel = (px, on) => (on === false || px >= 28 ? 'full' : 'icons');
  // state shapes: a filled dot on a thing that is on (Settings -> This screen); an old core without the API: on
  const marksOn = () => !Home.stateMarks || Home.stateMarks();
  // the legend row and the caption for a numbered badge (a group of devices close together)
  const clusterLegend = () => `<div data-legend="cluster"><b style="display:inline-block;min-width:22px;text-align:center;border:2px solid #5b8cff;border-radius:50%">3</b> ${esc(i18n('a group of devices close together: tap to zoom in and open it'))}</div>`;
  const clusterHint = n => n > 0 ? i18n('Blue numbers are groups of devices: tap one to zoom in.') : '';
  let relayout = null;                                 // the open map's layout pass (after a setting that changes sizes or captions)
  let redraw = null;                                  // the open map's own redraw (on a state frame)
  let owner = false;                                   // set by the first call: a non-owner gets 403 and never sees the tab
  let parts = {}, partOf = new Set();                  // primary -> its parts (a remote that is part of a TV or an AC), and every part
  // ---- icons, kinds and helpers shared by every map ----
  // one inline icon set (24x24, stroke): the same on every device, no emoji font; a switch must not look like the lamp it drives
  const SVG = {
    lamp: '<path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1v.5h5v-.5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z"/>',
    switch: '<rect x="5" y="3" width="14" height="18" rx="2"/><rect x="9" y="7" width="6" height="10" rx="1"/><path d="M9 12h6"/>',
    dimmer: '<rect x="5" y="3" width="14" height="18" rx="2"/><circle cx="12" cy="12" r="3.5"/><path d="M12 8.5V10.5"/>',
    socket: '<rect x="4" y="4" width="16" height="16" rx="3"/><path d="M9.5 10v2M14.5 10v2M12 15v1.5"/>',
    led: '<path d="M3 15c3-8 6 8 9 0s6 8 9 0"/><path d="M5 5v2M12 4v2M19 5v2"/>',
    motion: '<circle cx="13" cy="4.5" r="1.8"/><path d="M12 8l-2.5 4 3 2v5M9.5 12l-3 1M12 8l3.5 2 2.5-.5M12.5 14l2.5 5"/>',
    climate: '<path d="M10 14V5a2 2 0 0 1 4 0v9a4 4 0 1 1-4 0z"/><path d="M12 9v8"/>',
    door: '<rect x="6" y="3" width="12" height="18" rx="1"/><circle cx="15" cy="12" r=".9"/>',
    lock: '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    unlock: '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 0 1 7.5-1.8"/>',
    ac: '<rect x="3" y="5" width="18" height="7" rx="2"/><path d="M6 16c0 2 2 2 2 4M12 16c0 2 2 2 2 4M18 16c0 2 2 2 2 4"/>',
    tv: '<rect x="3" y="5" width="18" height="12" rx="2"/><path d="M8 21h8M12 17v4"/>',
    blaster: '<rect x="3" y="13" width="11" height="6" rx="1.5"/><path d="M15 12a4 4 0 0 1 5 0M16.5 9a8 8 0 0 1 7 0"/>',
    speaker: '<path d="M4 9v6h4l5 4V5L8 9H4z"/><path d="M16 9a4 4 0 0 1 0 6M18.5 6.5a8 8 0 0 1 0 11"/>',
    panel: '<rect x="4" y="3" width="16" height="18" rx="2"/><circle cx="12" cy="18" r="1"/>',
    router: '<circle cx="12" cy="14" r="1.6"/><path d="M12 15.6V21M8.5 10.5a5 5 0 0 1 7 0M6 8a8.5 8.5 0 0 1 12 0"/>',
    phone: '<rect x="7" y="2" width="10" height="20" rx="2"/><path d="M11 18h2"/>',
    button: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/>',
    fan: '<circle cx="12" cy="12" r="1.5"/><path d="M12 10.5C12 6 14 4 16 4s2 3-1 5M13.5 12c4.5 0 6.5 2 6.5 4s-3 2-5-1M12 13.5c0 4.5-2 6.5-4 6.5s-2-3 1-5M10.5 12C6 12 4 10 4 8s3-2 5 1"/>',
    boiler: '<rect x="6" y="3" width="12" height="18" rx="4"/><path d="M12 8v3M10 15h4"/>',
    other: '<circle cx="12" cy="12" r="3"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M18.4 5.6l-2.1 2.1M7.7 16.3l-2.1 2.1"/>',
    fit: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
    search: '<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/>',
    stack: '<rect x="8" y="3" width="12" height="12" rx="2"/><path d="M5 8v10a2 2 0 0 0 2 2h10"/>',
    menu: '<circle cx="5" cy="12" r="1.4"/><circle cx="12" cy="12" r="1.4"/><circle cx="19" cy="12" r="1.4"/>',
    check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',                     // a sheet's Apply, Remove and Exit
    trash: '<path d="M4 7h16M9.5 7V4.5h5V7M6.5 7l1 13h9l1-13M10 11v5.5M14 11v5.5"/>',
    exit: '<path d="M13 4H6v16h7M10 12h10M16.5 8.5L20 12l-3.5 3.5"/>',
  };
  const ico = (k, px = 20) => `<svg viewBox="0 0 24 24" width="${px}" height="${px}" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" style="display:block">${SVG[k] || SVG.other}</svg>`;
  const WALL_KINDS = ['switch', 'dimmer', 'socket', 'blaster', 'button', 'lock'];            // things that hang on a wall: a drop snaps them to its line
  const KIND_EN = {lamp: 'Lamps', switch: 'Switches', dimmer: 'Dimmers', socket: 'Sockets', lock: 'Locks', ac: 'Air conditioners', tv: 'TVs', blaster: 'IR blasters', motion: 'Motion sensors', climate: 'Thermometers', door: 'Door sensors', button: 'Buttons', speaker: 'Speakers', panel: 'Panels and tablets', router: 'Repeaters', other: 'Other'};
  const KIND1_EN = {lamp: 'Lamp', switch: 'Switch', dimmer: 'Dimmer', socket: 'Socket', lock: 'Lock', ac: 'Air conditioner', tv: 'TV', blaster: 'IR blaster', motion: 'Motion sensor', climate: 'Thermometer', door: 'Door sensor', button: 'Button', speaker: 'Speaker', panel: 'Panel', router: 'Repeater', other: 'Device'};
  const LOAD_EN = {lamp: 'Lamp', socket: 'Socket', ac: 'Air conditioner', tv: 'TV', boiler: 'Boiler', led: 'LED strip', fan: 'Fan', other: 'Other'};
  const kindName = k => i18n(KIND_EN[k] || 'Other'), kind1 = k => i18n(KIND1_EN[k] || 'Device'), loadName = t => i18n(LOAD_EN[t] || 'Other');
  const KIND_NAMES = {lamp: 1, switch: 1, dimmer: 1, socket: 1, lock: 1, ac: 1, tv: 1, blaster: 1, motion: 1, climate: 1, door: 1, button: 1, speaker: 1, panel: 1, router: 1};
  const uid = () => 'i' + Math.random().toString(36).slice(2, 9);
  // a path through the points a..b of `pts` (fractions of the plan) in plan pixels: rounded (Catmull-Rom as Beziers, the neighbours of the ends are the points beside them) or straight
  const pathD = (pts, a, b, smooth, w, h) => {
    const P = i => { const p = pts[Math.max(0, Math.min(pts.length - 1, i))]; return [p.x * w, p.y * h]; };
    let d = `M${P(a)[0]},${P(a)[1]}`;
    for(let i = a; i < b; i++){
      const p0 = P(i - 1), p1 = P(i), p2 = P(i + 1), p3 = P(i + 2);
      d += smooth ? ` C${p1[0] + (p2[0] - p0[0]) / 6},${p1[1] + (p2[1] - p0[1]) / 6} ${p2[0] - (p3[0] - p1[0]) / 6},${p2[1] - (p3[1] - p1[1]) / 6} ${p2[0]},${p2[1]}` : ` L${p2[0]},${p2[1]}`;
    }
    return d;
  };
  // the colour of a strip (or a part of it) from the live state of the channel that controls it: off dark, on warm, dimmed by the brightness of that channel
  const ledColour = (dev, code) => {
    const st = Home.state(dev);
    if(!st || st.online === false) return '#555b66';
    const v = st.values || {};
    const on = code ? !!v[code] : Object.values(v).some(x => x === true);
    const sfx = (code || '').replace(/^state_?/, '');
    const b = v[sfx ? 'brightness_' + sfx : 'brightness'];
    const lvl = typeof b === 'number' ? Math.max(0.35, Math.min(1, (b > 100 ? b / 255 : b / 100))) : 1;
    return on ? `rgba(255,210,77,${lvl})` : '#2f3540';
  };
  const probe = async () => { try { await Home.api('/api/map'); owner = true; } catch(e){ owner = false; } };
  const loadParts = async () => { try { parts = await Home.api('/api/map/parts'); } catch(e){ parts = {}; } partOf = new Set(Object.values(parts).flat()); };

