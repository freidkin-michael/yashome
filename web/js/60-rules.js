// Central "Automations" tab -- one unified list over /api/rules (bindings +
// schedule + inching), with a guided WHEN -> IF -> THEN builder. Creation writes
// through the proven /api/bindings + /api/automation endpoints.
const ACT_LABELS = {on:i18n('On'), off:i18n('Off'), toggle:i18n('Toggle'),
                    bright_up:i18n('Brighter'), bright_down:i18n('Darker'), press:i18n('Press')};
const ACTIONS = [['on',i18n('On')],['off',i18n('Off')],['toggle',i18n('Toggle')],
                 ['bright_up',i18n('Brighter')],['bright_down',i18n('Darker')]];
const COND_OPS = [['<','<'],['>','>'],['<=','\u2264'],['>=','\u2265'],
                  ['==','='],['!=','\u2260'],['on',i18n('on')],['off',i18n('off')]];
const DOW = [i18n('Mon'),i18n('Tue'),i18n('Wed'),i18n('Thu'),i18n('Fri'),i18n('Sat'),i18n('Sun')];
const GESTURE_WORDS = {single: 'press', true: 'triggered', false: 'cleared', below: 'below threshold', above: 'above threshold',
                       below_end: 'back above threshold', above_end: 'back below threshold'};
// the end edge of a yes/no trigger: the slot another rule may not take while this rule has an end
const END_SLOT = {true: 'false', false: 'true'};
let RB_FROM = false, RB_BACK = null, RB_EDIT = null, RB_LOCK = false;   // editor state: device origin and return, edited rule, unshowable
let RB_END_DELAY = null;     // the house's default delay of a new rule's end, seconds (read once)
// a lock is closed and opened, not switched on and off (wording only: the rule still stores on / off)
// a lock is a device of category lock, or the very channel whose code is lock (not child_lock)
function isLockDev(id, code){
  const d = BY_ID[id];
  return !!d && (d.category === 'lock' || code === 'lock');
}
function actWord(action, id, code){
  if(isLockDev(id, code) && (action === 'on' || action === 'off')) return i18n(action === 'on' ? 'Close' : 'Open');
  return ACT_LABELS[action] || action;
}
function onOffWord(on, id, code){
  return isLockDev(id, code) ? i18n(on ? 'Locked' : 'Unlocked') : i18n(on ? 'on' : 'off');
}
// the option lists of the rule editor, worded for the chosen device and channel (stored values stay on / off)
function actionPairs(type, id, code){
  const base = (type === 'time') ? [['on'], ['off']] : ACTIONS;
  return base.map(([v, l]) => [v, (v === 'on' || v === 'off') ? actWord(v, id, code) : l]);
}
function condOpPairs(id, code){
  return COND_OPS.map(([v, l]) => [v, (v === 'on' || v === 'off') ? onOffWord(v === 'on', id, code) : l]);
}
// human title of a rule, composed here so it follows the UI language (the server sends structure)
function ruleTitle(r){
  const w = (r.when && r.when[0]) || {}, t = (r.then && r.then[0]) || {};
  if(r.kind === 'binding'){
    const g = whenGesture(w.gesture, w.device, w.type === 'sensor' ? w.code : '');
    const wc = w.type === 'sensor' ? ((BY_ID[w.device] || {}).controls || []).find(x => x.code === w.code) : null;
    const who = showName(w.device_name) + (wc && wc.label ? ' \u00b7 ' + wc.label : '');
    if(t.type && t.type !== 'device'){
      const pa = HomePlugins.ruleAction(t.type);
      return `${who}${g.startsWith('=') ? ' ' : ': '}${g} \u2192 ${(pa && pa.title && HomePlugins.safe(pa.title, t)) || pluginThenTitle(t)}`;
    }
    const s = `${who}${g.startsWith('=') ? ' ' : ': '}${g} \u2192 ${showName(t.device_name)} ${actWord(t.action, t.device, t.code)}` + (t.for ? ` ${i18n('for')} ${durWords(t.for)}` : '');
    const e = r.end;
    if(!e) return s;
    const et = `${showName(e.device_name)} ${actWord(e.action, e.device, e.code)}`;
    return e.delay > 0 ? i18n('{0}; when it ended, after {1} -> {2}', s, durWords(e.delay), et) : i18n('{0}; when it ended -> {1}', s, et);
  }
  if(r.kind === 'schedule'){
    const tm = (w.times && w.times[0]) || {}, days = tm.days || [];
    const dl = days.length === 7 ? '' : ' (' + days.map(d => DOW[d - 1]).join(',') + ')';
    const ao = t.action === 'on' ? chAutoOff(t.device, t.code, true) : 0;      // an on row shows its channel's auto-off
    return `${showName(t.device_name)}: ${onOffWord(t.action === 'on', t.device, t.code)} ${i18n('at')} ${tm.time}${dl}`
      + (ao ? ', ' + i18n('off after {0}', durWords(ao)) : '');
  }
  if(r.kind === 'inching') return `${showName(t.device_name)}: ${i18n('auto-off')} ${t.after}${i18n('s')} ${i18n('after turning on')}`;
  return r.title || r.id;
}
let RULES = [];

function buttonSources(){ return DEVICES.filter(d => controlsOf(d).trig_txt.length); }
// a "sensor triggered" source is a sensor: not a person, a TV or an air conditioner, and a switch, light or lock only
// when it has an event reading of its own (presence, motion, a contact), not just a power or temperature one
const NOT_SENSORS = new Set(['climate', 'tv', 'media', 'ir', 'camera']);
const ACTUATORS = new Set(['switch', 'light', 'dimmer', 'socket', 'lock', 'cover', 'boiler']);
const EVENT_SENSOR = /^(presence|occupancy|motion|contact|water_leak|smoke|vibration|tamper)/;
function isSensorSource(d, C){
  if(d.virtual || NOT_SENSORS.has(d.category)) return false;
  if(!ACTUATORS.has(d.category)) return true;
  return C.some(c => EVENT_SENSOR.test(c.code || ''));
}
function sensorSources(){ return DEVICES.filter(d => { const ss = sensorBindControls(d, controlsOf(d)); return ss.length && isSensorSource(d, ss); }); }
function condDevices(){ return DEVICES.filter(d => { const C=controlsOf(d);
  return C.sensors.length || C.switches.length; }); }

// Chips are built from the rule's structure in the UI language; the server's English
// `label` is only the last resort for a shape this page does not know.
// a device category as a word of the UI language (the id itself is data: switch, sensor, ...)
// readings: a unit by channel code when the device names none, and no more than one decimal on a card
const UNIT_BY_CODE = {temperature:'\u00b0C', humidity:'%', battery:'%', power:'W', current:'A', voltage:'V', energy:'kWh',
                      distance:'cm', illuminance:'lx', linkquality:'lqi', pressure:'hPa', co2:'ppm', voc:'ppb', pm25:'\u00b5g/m\u00b3'};
// an ESP node's own health channels: under Details, never on the card or among the readings
const DIAG_CODE = /^(wifi_signal|rssi|uptime|ip_address|ssid|bssid|mac_address|free_heap|reset_reason|esphome_version|connected_ssid|link_quality|linkquality)$/;
// the readings a card keeps: the purpose of the device - one, or temperature with humidity; the rest is in its window
const KEY_READ = ['presence', 'occupancy', 'water_leak', 'contact', 'smoke', 'temperature', 'humidity', 'co2', 'illuminance', 'pressure'];
function keyReadings(d, sensors){
  const list = sensors.filter(x => !isDiag(d, x) && x.code !== 'battery');
  const rank = x => { const i = KEY_READ.indexOf(x.code); return i < 0 ? 99 : i; };
  list.sort((a, b) => rank(a) - rank(b));
  const pair = list.length > 1 && list[0].code === 'temperature' && list[1].code === 'humidity';
  return list.slice(0, pair ? 2 : 1);
}
function isDiag(d, s){ return !!(s.advanced || DIAG_CODE.test(s.code || '') || (s.code === 'button' && d && (d.controls || []).some(c => c.code === 'wifi_signal' || c.code === 'uptime'))); }   // an ESP node's boot button
// a rule's time in words: whole minutes when it is minutes, else seconds
function durWords(sec){
  const n = Number(sec) || 0;
  return n >= 60 && n % 60 === 0 ? i18n('{0} min', n / 60) : n >= 60 ? i18n('{0} min', Math.round(n / 6) / 10) : i18n('{0} s', n);
}
// a channel's auto-off seconds as the rules list has it; enabledOnly: 0 while its rule is switched off
function chAutoOff(dev, code, enabledOnly){
  const r = (RULES || []).find(x => x.id === `a|${dev}/${code}|inch`);
  return r && !(enabledOnly && r.enabled === false) ? +(((r.then || [])[0] || {}).after || 0) : 0;
}
// the question before a channel loses its auto-off: it names the device and the minutes
function autoOffDropAsk(name, secs){
  return i18n('Remove the auto-off of {0} ({1} min)? Without it the channel stays on until something turns it off.',
              name, +((Number(secs) || 0) / 60).toFixed(1));
}
function fmtUptime(sec){
  const m = Math.floor(Number(sec) / 60), h = Math.floor(m / 60), dd = Math.floor(h / 24);
  return dd ? i18n('{0} d {1} h', dd, h % 24) : h ? i18n('{0} h {1} min', h, m % 60) : i18n('{0} min', m);
}
function unitOf(s){ if(s.code === 'uptime') return ''; const u = i18n(s.unit === 'C' ? '\u00b0C' : s.unit || UNIT_BY_CODE[String(s.code || '').toLowerCase()] || ''); return u && !/^[%\u00b0]/.test(u) ? '\u202f' + u : u; }
// a yes/no reading in the words of its sensor: [when true, when false] (a contact is true when the door is closed)
const BOOL_WORDS = {contact: ['closed', 'open'], occupancy: ['someone', 'nobody'], presence: ['someone', 'nobody'],
  water_leak: ['leak', 'dry'], smoke: ['smoke', 'clear'], gas: ['gas', 'clear'], carbon_monoxide: ['gas', 'clear'],
  vibration: ['shaking', 'still'], tamper: ['opened', 'whole'], battery_low: ['low', 'fine']};
function fmtReading(val, dev, code){
  if(val == null) return '\u2014';
  const climate = YDisp.reading(code, val, dev + '/' + code);       // a temperature or a humidity: as every screen shows it
  if(climate) return climate;
  if(typeof val === 'boolean'){ const w = BOOL_WORDS[code]; return i18n(w ? w[val ? 0 : 1] : val ? 'yes' : 'no'); }
  const n = typeof val === 'number' ? val : (typeof val === 'string' && val.trim() !== '' && isFinite(+val) ? +val : null);
  if(n === null) return typeof val === 'string' ? i18n(val) : String(val);
  return Number.isInteger(n) ? String(n) : String(Math.round(n * 10) / 10);
}
function roomNameOf(id){ const r = ROOMS.find(x => (x.devices || []).includes(id)); return r ? r.name : ''; }
// the devices a room serves (its tab, family rights): the server's `serves`, else those standing in it
const roomServes = r => r.serves || r.devices || [];
function servedRoomOf(id){ const r = ROOMS.find(x => roomServes(x).includes(id)); return r ? r.name : ''; }
// a channel label a user left as "-" or a "nothing" word is no name: the channel is numbered instead
const NO_NAME = /^[\s\-\u2013\u2014_.\u00b7]*$|^(\u043d\u0438\u0447\u0435\u0433\u043e|\u043d\u0435\u0442|none|no|empty|\u043f\u0443\u0441\u0442\u043e)$/i;   // i18n: the words users type for "no name"
function chanLabel(s, i, n){ return (s.label && !NO_NAME.test(s.label)) ? s.label : (n > 1 ? String(i + 1) : ''); }
// a device whose category is not one of the dashboard's: its kind by its channels
const KNOWN_CATS = new Set(['switch', 'sensor', 'button', 'indicator', 'other', 'climate', 'tv', 'media', 'ir', 'camera']);
function effCat(d){
  const cat = d.category || '';
  if(KNOWN_CATS.has(cat) || TABS.concat(HomePlugins.tabs).some(t => (t.cats || []).includes(cat))) return cat;
  const cs = d.controls || [];
  if(cs.some(c => c.kind === 'switch' || c.kind === 'bright')) return 'switch';
  if(cs.some(c => c.kind === 'trigger_text')) return 'button';
  if(cs.some(c => c.kind === 'sensor' || c.kind === 'sensor_text')) return 'sensor';
  return cat;
}
const CAT_EN = {switch: 'switch', sensor: 'sensor', button: 'button', indicator: 'indicator light', other: 'device', climate: 'air conditioner', tv: 'TV',
                media: 'media player', ir: 'IR remote', camera: 'camera'};      // English has no table of its own (and restricted mode drops the tables)
function catLabel(c){ if(!c) return ''; const t = i18n('category:' + c); return t.startsWith('category:') ? CAT_EN[c] || i18n('device') : t; }
// a yes/no trigger of a channel in its words: the channel's own labels, else BOOL_WORDS ("became open"), else on/off
function boolGesture(g, dev, code){
  if(g !== 'true' && g !== 'false') return '';
  const ctl = ((BY_ID[dev] || {}).controls || []).find(x => x.code === code) || {}, w = BOOL_WORDS[code];
  const word = (ctl.labels || {})[g] || i18n(w ? w[g === 'true' ? 0 : 1] : g === 'true' ? 'on' : 'off');
  return i18n('became {0}', word);
}
function whenGesture(g, dev, code){
  if(dev && (triggerOf(dev) || {}).rawGesture) return g;   // a plug-in's own word (a tag's name), never a gesture's ("lock" stays "lock")
  if(code && boolGesture(g, dev, code)) return boolGesture(g, dev, code);
  if(GESTURE_LABELS[g]) return GESTURE_LABELS[g];
  if(GESTURE_WORDS[g]) return i18n(GESTURE_WORDS[g]);
  return gestureLabel(g);
}
function whenChip(w){
  if(w.type === 'button') return `${escapeHtml(showName(w.device_name))}: ${escapeHtml(whenGesture(w.gesture, w.device))}`;
  if(w.type === 'sensor'){
    const g = whenGesture(w.gesture, w.device, w.code);
    const ctl = ((BY_ID[w.device] || {}).controls || []).find(x => x.code === w.code);
    const chan = ctl && ctl.label ? ` \u00b7 ${ctl.label}` : '';
    const t = (w.threshold!=null) ? ` ${g} ${w.threshold}` : ` ${g}`;
    return `${escapeHtml(showName(w.device_name) + chan)}${escapeHtml(t)}`;
  }
  if(w.type === 'time'){
    const tm = (w.times && w.times[0]) || {}, days = tm.days || [];
    const dl = days.length === 7 ? '' : ' (' + days.map(d => DOW[d - 1]).join(',') + ')';
    return `${icon('clock', 13)} ${escapeHtml((tm.time || w.label || '') + dl)}`;
  }
  if(w.type === 'state') return `${escapeHtml(showName(w.device_name))} ${escapeHtml(i18n(w.label || ''))}`;
  return escapeHtml(i18n(w.label || ''));
}
function condChip(c){
  const op = (COND_OPS.find(o=>o[0]===c.op)||[])[1] || c.op;
  const dn = showName((BY_ID[c.device]||{}).name) || c.device;
  return (c.op==='on'||c.op==='off') ? `${escapeHtml(dn)} ${escapeHtml(onOffWord(c.op==='on', c.device, c.code))}`
                                     : `${escapeHtml(dn)} ${escapeHtml(op)} ${escapeHtml(String(c.value))}`;
}
function thenChip(t){
  if(t.type && t.type !== 'device'){          // a plug-in's action (its plug-in may be absent)
    const pa = HomePlugins.ruleAction(t.type);
    const c = pa && pa.chip ? HomePlugins.safe(pa.chip, t) : null;
    return typeof c === 'string' ? c : escapeHtml(pluginThenTitle(t));
  }
  let act = t.after!=null ? `${i18n('off after')} ${t.after}${i18n('s')}`
          : actWord(t.action, t.device, t.code);
  if(t.for) act += ` ${i18n('for')} ${durWords(t.for)}`;
  return `${escapeHtml(showName(t.device_name))} ${escapeHtml(act)}`;
}
function ruleFlowHtml(r){
  let h = r.when.map(w=>`<span class="rule-chip when">${whenChip(w)}</span>`).join('');
  for(const c of (r.conditions||[]))
    h += `<span class="rule-arrow">\u00b7</span><span class="rule-chip cond">${condChip(c)}</span>`;
  if(r.time_window){
    const tw = r.time_window;
    h += `<span class="rule-arrow">\u00b7</span><span class="rule-chip cond">${icon('clock', 13)} ${
      escapeHtml(tw.from)}\u2013${escapeHtml(tw.to)}</span>`;
  }
  h += `<span class="rule-arrow">\u2192</span>` +
       r.then.map(t=>`<span class="rule-chip then">${thenChip(t)}</span>`).join('');
  if(r.end)
    h += `<span class="rule-arrow">${escapeHtml(i18n('when it ended') + (r.end.delay > 0 ? ' ' + durWords(r.end.delay) : ''))} \u2192</span>` +
         `<span class="rule-chip then end">${thenChip(r.end)}</span>`;
  return h;
}

// the rules where they show: the main tab, Settings -> Automations, or both
const RULE_WATCH = new Set();                              // a page that shows rules of its own (NFC tags): redrawn with them
function rulesRedraw(){
  const sc = ST.page === 'rules' && document.querySelector('#stx:not([hidden]) .stx-body > section');
  if(sc) renderAutomations(sc, true);
  if(activeTab === 'auto') renderAutomations($('#app'), true);
  RULE_WATCH.forEach(f => { try { f(); } catch(e){ console.warn(e); } });
}
// filter of the list (room / device / kind) and grouping of one device's rules into an expandable block
const RULE_FILTER = {room: '', device: '', kind: ''};
const RULE_OPEN = new Set();
const RG_DOT = String.fromCharCode(183);
const rulesGroupOn = () => localStorage.getItem('rules.group') !== '0';
function ruleDeviceIds(r){
  const ids = [];
  for(const x of (r.when || []).concat(r.conditions || [], r.then || [])) if(x && x.device && !ids.includes(x.device)) ids.push(x.device);
  return ids;
}
// roomOf: device id -> room name ('' when none)
function ruleMatches(r, f, roomOf){
  if(f.kind && r.kind !== f.kind) return false;
  const ids = ruleDeviceIds(r);
  if(f.device && !ids.includes(f.device)) return false;
  if(f.room && !ids.some(id => roomOf(id) === f.room)) return false;
  return true;
}
// the device a rule belongs to: what triggers it, else what it drives
function ruleOwner(r){
  const w = (r.when || [])[0] || {}, t = (r.then || [])[0] || {};
  return r.kind === 'binding' ? (w.device || '') : (t.device || '');
}
// -> [{device, rules}]: 2+ rules of one device make a group (in order of first appearance); the rest stand alone
function ruleGroups(list, on){
  if(!on) return list.map(r => ({device: '', rules: [r]}));
  const by = new Map();
  for(const r of list){ const k = ruleOwner(r); if(k){ if(!by.has(k)) by.set(k, []); by.get(k).push(r); } }
  const out = [], done = new Set();
  for(const r of list){
    const k = ruleOwner(r);
    if(k && by.get(k).length > 1){ if(!done.has(k)){ done.add(k); out.push({device: k, rules: by.get(k)}); } }
    else out.push({device: '', rules: [r]});
  }
  return out;
}
const ruleRoomOf = id => servedRoomOf(id) || roomNameOf(id);
function ruleFilterBar(){
  const ids = [], rooms = [];
  for(const r of RULES) for(const id of ruleDeviceIds(r)){ if(!ids.includes(id)) ids.push(id); const n = ruleRoomOf(id); if(n && !rooms.includes(n)) rooms.push(n); }
  // a choice that no rule has any more would be hidden by the select: drop it
  if(RULE_FILTER.device && !ids.includes(RULE_FILTER.device)) RULE_FILTER.device = '';
  if(RULE_FILTER.room && !rooms.includes(RULE_FILTER.room)) RULE_FILTER.room = '';
  const dn = id => showName((BY_ID[id] || {}).name || id);
  const bar = el('div', 'auto-filter');
  const sel = (key, label, pairs) => `<select data-rf="${key}" aria-label="${escapeHtml(label)}">${optsHtml([['', label]].concat(pairs), RULE_FILTER[key])}</select>`;
  bar.innerHTML = sel('room', i18n('All rooms'), rooms.sort().map(n => [n, showName(n)])) +
    sel('device', i18n('All devices'), ids.map(id => [id, dn(id)]).sort((a, b) => a[1].localeCompare(b[1]))) +
    sel('kind', i18n('All types'), [['binding', i18n('trigger')], ['schedule', i18n('schedule')], ['inching', i18n('auto-off')]]);
  bar.querySelectorAll('select').forEach(s => { s.onchange = () => { RULE_FILTER[s.dataset.rf] = s.value; rulesRedraw(); }; });
  return bar;
}
function ruleGroupBlock(g){
  const d = el('details', 'rule-group');
  const on = g.rules.filter(r => r.enabled).length;
  const nm = showName((BY_ID[g.device] || {}).name || ((g.rules[0].when || [])[0] || {}).device_name || g.device);
  d.append(el('summary', '', `<span class="rg-name">${escapeHtml(nm)}</span> <span class="rg-n">${g.rules.length} ${i18nPlural('rule', g.rules.length)}${on < g.rules.length ? ' ' + RG_DOT + ' ' + on + ' ' + i18n('on') : ''}</span>`));
  for(const r of g.rules) d.append(ruleCard(r));
  d.open = RULE_OPEN.has(g.device);
  d.ontoggle = () => { if(d.open) RULE_OPEN.add(g.device); else RULE_OPEN.delete(g.device); };
  return d;
}
async function renderAutomations(app, keepScroll){
  const y = window.scrollY;
  if(!keepScroll) app.innerHTML = '<div class="skeleton">' + i18n('Loading\u2026') + '</div>';
  try { RULES = await api('/api/rules'); } catch(e){ RULES = []; }
  if(app.id === 'app' && activeTab !== 'auto') return;   // switched away while loading: do not draw into another tab (Settings draws its own)
  if(app.id === 'app') renderTabs();                      // the tab badge counts rules: show the fresh number now
  const wrap = el('div','auto-wrap');
  const tb = el('div','auto-toolbar');
  tb.innerHTML = `<div style="color:var(--dim);font-size:13px">${RULES.length} ${
    i18nPlural('rule', RULES.length)}</div>
    <div style="display:flex;gap:8px">
    ${HomePlugins.toolbarButtons('auto').map((b, i) => `<button class="addbtn" style="width:auto;margin:0;padding:10px 16px;background:var(--card)" id="rb-x${i}" data-tb="${escapeHtml(b.label)}">${escapeHtml(i18n(b.label))}</button>`).join('')}
    <button class="addbtn" style="width:auto;margin:0;padding:10px 16px" id="rb-new">${i18n('+ New rule')}</button></div>`;
  wrap.append(tb);
  if(!RULES.length){
    wrap.append(el('div','auto-empty',
      i18n('No automations yet.') + '<br>' + i18n('Press "+ New rule" to create the first one:') + '<br>'+
      '<i>' + i18n('when something happened \u2192 (if a condition holds) \u2192 do an action.') + '</i>'));
  } else {
    wrap.append(ruleFilterBar());
    const shown = RULES.filter(r => ruleMatches(r, RULE_FILTER, ruleRoomOf));
    if(!shown.length) wrap.append(el('div', 'auto-empty', i18n('No rules match the filter.')));
    for(const g of ruleGroups(shown, rulesGroupOn())) wrap.append(g.device ? ruleGroupBlock(g) : ruleCard(g.rules[0]));
  }
  app.innerHTML = ''; app.append(wrap);
  // inside this copy: the main view may show the same page with the same ids
  wrap.querySelector('#rb-new').onclick = ()=> openRuleBuilder(null);
  HomePlugins.toolbarButtons('auto').forEach((b, i) => { wrap.querySelector('#rb-x' + i).onclick = () => HomePlugins.safe(b.onClick); });
  if(keepScroll) window.scrollTo(0, y);   // enable/delete redraws in place, no jump to the top
}


function ruleCard(r){
  const c = el('div','rule-card'+(r.enabled?'':' off'));
  c.innerHTML = `
    <div class="rule-main">
      <div class="rule-title"><span class="rule-kind">${
        {binding:i18n('trigger'),schedule:i18n('schedule'),inching:i18n('auto-off')}[r.kind]||''}</span> ${escapeHtml(ruleTitle(r))}</div>
      <div class="rule-flow">${ruleFlowHtml(r)}</div>
    </div>
    <div class="rule-actions">
      <div class="rule-actions-top">
        <button class="rule-run" title="${i18n('Run the action now')}" aria-label="${i18n('Run the action now')}">${icon('play', 18)}</button>
        <div class="toggle setting ${r.enabled?'on':''}" title="${i18n('enable/disable the rule')}"></div>
        ${iconBtn('trash', i18n('Delete the rule'), {size: 18}, 'rule-del')}
      </div>
      ${r.pair ? `<button class="dlg-btn rule-merge">${i18n('Merge into one rule')}</button>` : ''}
      ${r.end ? `<button class="dlg-btn rule-split">${i18n('Split into two rules')}</button>` : ''}
    </div>`;
  // merge and split change the stored rules only at this click; split undoes a merge
  const mergeOrSplit = (sel, url, ask) => {
    const b = c.querySelector(sel);
    if(b) b.onclick = async (e)=>{
      e.stopPropagation();
      if(!confirm(ask())) return;
      try{
        await api(url, {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({id:r.id})});
        rulesRedraw();
      }catch(err){ alert(i18n('Error: ')+err.message); }
    };
  };
  mergeOrSplit('.rule-merge', '/api/rules/merge', () => i18n('Merge these two rules into one?') + '\n' + ruleTitle(r));
  mergeOrSplit('.rule-split', '/api/rules/split', () => i18n('Split the rule into two?') + '\n' + ruleTitle(r) + (r.end && r.end.delay > 0 ? '\n' + i18n('The delay is lost.') : ''));
  c.querySelector('.rule-main').onclick = ()=> openRuleBuilder(r);
  c.querySelector('.rule-run').onclick = async (e)=>{
    e.stopPropagation();
    const btn = e.currentTarget;
    btn.disabled = true; const prev = btn.innerHTML; btn.textContent = '\u2026';
    try{
      await runRuleNow(r.id);
      btn.innerHTML = icon('check', 18);
      setTimeout(()=>{ btn.innerHTML = prev; btn.disabled = false; }, 900);
    }catch(err){
      btn.innerHTML = prev; btn.disabled = false;
      alert(i18n('Error: ')+err.message);
    }
  };
  c.querySelector('.toggle').onclick = async (e)=>{
    e.stopPropagation();
    const on = !c.querySelector('.toggle').classList.contains('on');
    try{
      await api('/api/rules/enable', {method:'POST',
        headers:{'Content-Type':'application/json'},
        body: JSON.stringify({id:r.id, enabled:on})});
      rulesRedraw();
    }catch(err){ alert(i18n('Error: ')+err.message); }
  };
  c.querySelector('.rule-del').onclick = async (e)=>{
    e.stopPropagation();
    const t0 = (r.then || [])[0] || {};
    if(!confirm(r.kind === 'inching' ? autoOffDropAsk(showName(t0.device_name), t0.after)
                                     : i18n('Delete the rule?\n')+ruleTitle(r))) return;
    try{
      await api('/api/rules/delete', {method:'POST',
        headers:{'Content-Type':'application/json'}, body: JSON.stringify({id:r.id})});
      rulesRedraw();
    }catch(err){ alert(i18n('Error: ')+err.message); }
  };
  return c;
}

// ---------- Automations of one device (device window and map popup) ----------
const devRulesEditOn = () => localStorage.getItem('dev.rules.edit') !== '0';
// every list that shows rules is fresh again, no page reload
async function rulesChanged(){
  try { RULES = await api('/api/rules'); } catch(e){}
  renderTabs(); rulesRedraw();
}
// a rule with an end: the house says when the end follows (nobody holds the start), the toast tells it
const runRuleNow = id => api('/api/rules/run', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({id})})
  .then(r => { if(r && r.end_in) notifyFail(i18n('Test: started, the end follows in {0} s').replace('{0}', r.end_in)); return r; });
const devGestureNo = g => { const m = String(g || '').match(/^(\d+)_/); return m ? +m[1] : 0; };
const devSingle = v => v === 'single' || /_single$/.test(v);
// the rules of one device as rows: trigger rows, then target rows, then condition-only ones; a button
// remote also gets an empty row for each single press no rule uses
function devRuleRows(rules, devId, dev){
  const sent = r => {
    const t = ruleTitle(r), who = showName(((r.when || [])[0] || {}).device_name || '') + ': ';
    const x = t.startsWith(who) ? t.slice(who.length) : t;
    return x.charAt(0).toUpperCase() + x.slice(1);
  };
  const has = (r, role) => (r.roles || []).includes(role);
  const trig = [], used = new Set();
  for(const r of rules){
    if(!has(r, 'trigger')) continue;
    const w = (r.when || [])[0] || {};
    used.add(`${w.code}|${w.gesture}`);
    trig.push({id: r.id, text: sent(r), roles: r.roles || [], enabled: r.enabled !== false, rule: r, key: devGestureNo(w.gesture)});
  }
  if(dev){
    for(const t of (controlsOf(dev).trig_txt || [])){
      for(const g of (t.values || []).filter(devSingle)){
        if(used.has(`${t.code}|${g}`)) continue;
        trig.push({id: '', text: i18n('{0}: nothing yet', gestureLabel(g)), roles: [], enabled: true, rule: null,
                   slot: {code: t.code, gesture: g}, key: devGestureNo(g)});
      }
    }
  }
  trig.sort((a, b) => a.key - b.key);     // stable: a button keeps its rule order
  const rest = (role, skip) => rules.filter(r => has(r, role) && !skip(r)).map(r =>
    ({id: r.id, text: ruleTitle(r), roles: r.roles || [], enabled: r.enabled !== false, rule: r}));
  const tgt = rest('action', r => has(r, 'trigger'));
  const cond = rest('condition', r => has(r, 'trigger') || has(r, 'action'));
  return trig.concat(tgt, cond).map(x => { delete x.key; return x; });
}
// the preset the rule editor opens with for a device (null: nothing to add from this device)
function devRulePreset(devId, slot, rules){
  const d = BY_ID[devId];
  if(slot) return {type: 'button', as: 'trigger', device: devId, code: slot.code, gesture: slot.gesture};
  if(!d) return null;
  const pt = triggerOf(devId);
  if(pt) return {trigger: pt.type, device: devId};
  if(buttonSources().some(x => x.id === devId)){
    const used = new Set();
    for(const r of (rules || [])){
      const w = (r.when || [])[0];
      if(w && w.device === devId && (r.roles || []).includes('trigger')) used.add(`${w.code}|${w.gesture}`);
    }
    let first = null, free = null;
    for(const t of controlsOf(d).trig_txt){
      const vals = t.values || [], single = vals.filter(devSingle), gs = single.length ? single : vals;
      for(const g of gs){
        if(!first) first = {code: t.code, gesture: g};
        if(!free && !used.has(`${t.code}|${g}`)) free = {code: t.code, gesture: g};
      }
    }
    const pick = free || first || {};
    return {type: 'button', as: 'trigger', device: devId, code: pick.code, gesture: pick.gesture};
  }
  if(sensorSources().some(x => x.id === devId)) return {type: 'sensor', as: 'trigger', device: devId};
  if(switchTargetsList().some(x => x.id === devId)) return {type: 'button', as: 'target', device: devId};
  return null;
}
// the markup of the rows; o: {edit: bool (Edit and + drawn), add: bool (+ New rule drawn), compact: bool}
function devRulesHtml(rows, o){
  const b = (cls, title, inner) => `<button type="button" class="dlg-btn ${cls}" title="${escapeHtml(title)}" aria-label="${escapeHtml(title)}" style="padding:2px 10px;flex:none">${inner}</button>`;
  let h = rows.length ? '' : `<div class="bindcaption" style="margin:6px 0">${escapeHtml(i18n('No automations with this device yet.'))}</div>`;
  rows.forEach((x, i) => {
    if(x.slot && !o.edit) return;
    const pad = o.compact ? '3px 0' : '7px 0';
    h += `<div class="devrule" data-i="${i}" style="display:flex;align-items:center;gap:8px;padding:${pad};border-top:1px dashed var(--line)">`;
    if(x.slot){
      h += `<div style="flex:1;min-width:0;opacity:.6">${escapeHtml(x.text)}</div>` +
           b('devrule-add', i18n('Add a rule for {0}', gestureLabel(x.slot.gesture)), '+');
    } else {
      const badges = o.compact ? '' : x.roles.map(role => `<span class="role-badge ${escapeHtml(role)}">${escapeHtml(ROLE_LABELS[role] || role)}</span>`).join('');
      h += `<div style="flex:1;min-width:0${x.enabled ? '' : ';opacity:.5'}"><span style="color:var(--txt)">${escapeHtml(x.text)}</span>${badges}</div>` +
           b('devrule-run', i18n('Run the action now'), icon('play', 14)) +
           `<div class="toggle setting devrule-on${x.enabled ? ' on' : ''}" style="flex:none"></div>` +
           (o.edit ? iconBtn('pen', i18n('Edit the rule'), {class: 'devrule-edit'}) : '');
    }
    h += '</div>';
  });
  h += `<div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-top:6px">` +
       (o.add ? `<button type="button" class="dlg-btn devrule-new">${escapeHtml(i18n('+ New rule'))}</button>` : '') +
       (rows.some(x => !x.slot) ? `<a href="#" class="devrule-all bindcaption">${escapeHtml(i18n('All its rules on Automations'))}</a>` : '') + '</div>';
  return h;
}
// draws the automations block of device devId into box and keeps it fresh; opts: {back, gone, compact, beforeEdit}
async function deviceRulesBlock(box, devId, opts){
  opts = opts || {};
  let rules = [], rows = [];
  const dead = () => !box.isConnected || !!(opts.gone && opts.gone());
  const watcher = () => { if(dead()) RULE_WATCH.delete(watcher); else load(); };
  const open = async (rule, preset) => {
    if(opts.beforeEdit){
      try { await opts.beforeEdit(); }
      catch(e){ alert(i18n('Not saved: ') + ((e && e.message) || e)); return; }
    }
    openRuleBuilder(rule, preset, {fromDevice: true, back: opts.back});
  };
  const paint = () => {
    const edit = devRulesEditOn() && !viewLocked();
    box.innerHTML = devRulesHtml(rows, {edit, add: edit && !!devRulePreset(devId, null, rules), compact: !!opts.compact});
    box.querySelectorAll('.devrule').forEach(row => {
      const x = rows[+row.dataset.i];
      const on = (sel, f) => { const n = row.querySelector(sel); if(n) n.onclick = f; };
      on('.devrule-add', () => open(null, devRulePreset(devId, x.slot, rules)));
      on('.devrule-edit', () => open(x.rule, null));
      on('.devrule-run', async e => {
        const btn = e.currentTarget; btn.disabled = true;
        try { await runRuleNow(x.id); btn.innerHTML = icon('check', 14); }
        catch(err){ btn.textContent = '!'; btn.title = err.message || String(err); }
        setTimeout(() => { btn.innerHTML = icon('play', 14); btn.disabled = false; }, 1200);
      });
      on('.devrule-on', async () => {
        try {
          await api('/api/rules/enable', {method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({id: x.id, enabled: !x.enabled})});
          await rulesChanged();
        } catch(err){ alert(i18n('Error: ') + err.message); }
      });
    });
    const nw = box.querySelector('.devrule-new');
    if(nw) nw.onclick = () => open(null, devRulePreset(devId, null, rules));
    const all = box.querySelector('.devrule-all');
    if(all) all.onclick = e => {
      e.preventDefault();
      RULE_FILTER.device = devId;
      if(openModalId) closeModal();
      activeTab = 'auto'; rememberTab('auto'); renderTabs(); render();
    };
  };
  const load = async () => {
    let got;
    try { got = await api(`/api/devices/${encodeURIComponent(devId)}/rules`); }
    catch(e){ if(!dead()) box.textContent = i18n('\u2014 failed to load \u2014'); return; }
    if(dead()) return;
    rules = got; rows = devRuleRows(rules, devId, BY_ID[devId]);
    if(opts.onRules) opts.onRules(rules);
    paint();
  };
  RULE_WATCH.add(watcher);
  await load();
}

// ---------- Rule builder (WHEN -> IF -> THEN) ----------
function optsHtml(pairs, sel){
  return pairs.map(([v,l])=>`<option value="${escapeHtml(String(v))}"${
    String(v)===String(sel)?' selected':''}>${escapeHtml(l)}</option>`).join('');
}
const rbGroupOn = () => localStorage.getItem('rb.group') !== '0';
const rbPreviewOn = () => localStorage.getItem('rb.preview') !== '0';
const RB_SEARCH_MIN = 8;      // a list this long gets a search box
// devices grouped "room / type" (rooms by name, no room last), by type and name inside; pure
function rbGroupDevices(list, roomOf, typeOf){
  const m = new Map();
  for(const d of list){
    const room = roomOf(d.id) || '', type = typeOf(d) || '';
    const key = room + '|' + type;
    if(!m.has(key)) m.set(key, {room, type, items: []});
    m.get(key).items.push(d);
  }
  const cmp = (a, b) => String(a).localeCompare(String(b));
  const gs = [...m.values()].sort((a, b) => (a.room ? 0 : 1) - (b.room ? 0 : 1) || cmp(a.room, b.room) || cmp(a.type, b.type));
  gs.forEach(g => g.items.sort((a, b) => cmp(a.name, b.name)));
  return gs;
}
// a device matches a search when every word is part of its name, room or type; pure
function rbMatch(name, room, type, q){
  const hay = (name + ' ' + room + ' ' + type).toLowerCase();
  return String(q || '').toLowerCase().split(/\s+/).filter(Boolean).every(w => hay.includes(w));
}
function devOpts(list, sel){
  const ph = sel ? '' : `<option value="">${i18n('\u2014 choose \u2014')}</option>`;
  if(!rbGroupOn() || list.length < 2) return ph + optsHtml(list.map(d=>[d.id, showName(d.name)]), sel);
  return ph + rbGroupDevices(list, roomNameOf, effCat).map(g => {
    const label = [g.room || i18n('No room'), catLabel(g.type)].filter(Boolean).join(' / ');
    return `<optgroup label="${escapeHtml(label)}">${optsHtml(g.items.map(d=>[d.id, showName(d.name)]), sel)}</optgroup>`;
  }).join('');
}
// a long device list gets a search box above it; typing narrows the list, the chosen device stays
function rbEnhance(root){
  if(!rbGroupOn()) return;
  (root || document).querySelectorAll('select[id$="dev"], select#rb-atgt, select.rbc-dev').forEach(sel => {
    if(sel.dataset.rbs) return;
    const ids = [...sel.querySelectorAll('option')].map(o => o.value).filter(Boolean);
    if(ids.length < RB_SEARCH_MIN || !ids.every(i => BY_ID[i])) return;
    sel.dataset.rbs = '1';
    const list = ids.map(i => BY_ID[i]);
    const box = document.createElement('input');
    box.type = 'search'; box.className = 'rb-find'; box.placeholder = i18n('Search devices');
    box.setAttribute('aria-label', i18n('Search devices'));
    box.oninput = () => {
      const cur = sel.value;
      const keep = list.filter(d => d.id === cur || rbMatch(showName(d.name), roomNameOf(d.id), catLabel(effCat(d)), box.value));
      sel.innerHTML = devOpts(keep, cur);
      sel.value = cur;
    };
    sel.parentNode.insertBefore(box, sel);
  });
}
function switchTargetOpts(sel){ return devOpts(switchTargetsList(), sel); }
function codeOptsFor(devId, kinds, sel){
  const d = BY_ID[devId]; if(!d) return '';
  const cs = (d.controls||[]).filter(c=>kinds.includes(c.kind));
  const name = (c, i) => c.label || (cs.length === 1 ? i18n('Power') : (c.kind === 'switch' ? String(i + 1) : c.code));
  return optsHtml(cs.map((c, i)=>[c.code, name(c, i)]), sel);
}
function daysPickerHtml(sel){
  const s = sel || [1,2,3,4,5,6,7];
  return `<div class="rb-days">`+DOW.map((n,i)=>
    `<button type="button" class="rb-day${s.includes(i+1)?' on':''}" data-d="${i+1}">${n}</button>`
  ).join('')+`</div>`;
}

// a plug-in's trigger (a tag's tap) is a button rule on its own source devices
const triggerOf = id => HomePlugins.triggerOf(id);
const triggerSources = t => (t && HomePlugins.safe(t.sources) || []).filter(Boolean);
const isButtonLike = type => type === 'button' || !!HomePlugins.ruleTrigger(type);
function openRuleBuilder(rule, preset, opts){
  RB_FROM = !!(opts && opts.fromDevice); RB_BACK = opts && typeof opts.back === 'function' ? opts.back : null;
  const t0 = rule && rule.then && rule.then[0];
  const pa0 = t0 && HomePlugins.ruleAction(t0.type);
  if(t0 && t0.type && t0.type !== 'device' && (!pa0 || (pa0.visible && !HomePlugins.safe(pa0.visible)))){
    // no editor of its plug-in here: editing would turn it into a device rule
    alert(i18n(pa0 ? 'The plug-in of this rule does not offer editing it now; it can be enabled, disabled or deleted.'
                   : 'This rule belongs to a plug-in that is not loaded here; it can be enabled, disabled or deleted, not edited.'));
    return;
  }
  releaseModal();
  openModalId = '__rule_builder__';
  RB_EDIT = rule || null; RB_LOCK = false;
  if(RB_BACK){
    const b = RB_BACK;
    _modalOnClose = () => setTimeout(() => { if(!openModalId) b(); }, 0);
  }
  const edit = !!rule;
  // derive initial trigger type from an existing rule
  let ttype = 'button';
  if(edit){
    const w = rule.when[0];
    // a plug-in's trigger first: a tag's code is "card", not "action", so the server calls it a sensor rule
    const pt = triggerOf(w.device);
    ttype = pt ? pt.type : w.type === 'sensor' ? 'sensor' : w.type === 'time' ? 'time'
          : w.type === 'state' ? 'deviceon' : 'button';
  }
  const pre = !edit && preset && HomePlugins.ruleTrigger(preset.trigger), srcs = triggerSources(pre);
  const preSrc = (preset && preset.device && srcs.find(d => d.id === preset.device)) || srcs[0];
  if(pre && preSrc) ttype = pre.type;
  // a device preset (from a device window): that device as the trigger or as the target
  let devSeed = null, devAct = null;
  if(!edit && preset && preset.device && !pre){
    if(preset.type === 'button' || preset.type === 'sensor') ttype = preset.type;
    if(preset.as === 'target') devAct = {then: [{device: preset.device}]};
    else devSeed = {when: [{device: preset.device, code: preset.code, gesture: preset.gesture}]};
  }
  const md = document.getElementById('md');
  md.innerHTML = `
    <div class="head rb-head">
      <h2>${i18n(edit ? 'Edit the automation' : 'New automation')}</h2>
    </div>
    <div class="body">
      <div class="rb-step"><h4>${i18n('When')}</h4>
        <div class="rb-row"><label>${i18n('Event')}</label>
          <select id="rb-ttype">
            <option value="button">${i18n('Button pressed')}</option>
            ${HomePlugins.ruleTriggers.filter(t => triggerSources(t).length)
                .map(t => `<option value="${escapeHtml(t.type)}">${escapeHtml(i18n(t.label || t.type))}</option>`).join('')}
            <option value="sensor">${i18n('Sensor triggered')}</option>
            <option value="time">${i18n('Time reached')}</option>
            <option value="deviceon">${i18n('Device turned on')}</option>
          </select></div>
        <div id="rb-tfields"></div>
      </div>
      <div class="rb-step" id="rb-condstep"><h4>${i18n('If (optional)')}</h4>
        <div id="rb-conds"></div>
        <button type="button" id="rb-addcond" class="rb-day" style="width:auto;padding:6px 12px">${i18n('+ condition')}</button>
        <div id="rb-twin" style="margin-top:12px"></div>
      </div>
      <div class="rb-step"><h4>${i18n('Then')}</h4><div id="rb-afields"></div></div>
      <div class="rb-step" id="rb-endstep" style="display:none">
        <h4><label style="display:flex;align-items:center;gap:8px;cursor:pointer"><input type="checkbox" id="rb-end-on"> ${i18n('When it ended')}</label></h4>
        <div id="rb-end-fields">
          <div class="rb-row"><label>${i18n('Action')}</label><select id="rb-end-act"></select></div>
          <div class="rb-row"><label>${i18n('Delay')}</label>
            <input id="rb-end-delay" type="number" min="0" step="any" style="width:90px" value="0"> ${i18n('min')}</div>
          <div class="bindcaption">${i18n('Runs when the event ended (the opposite edge, or back past the margin) if the rule is on; conditions and the time window apply to the start only. A new start cancels a waiting end. The Run button tests the start only.')}</div>
        </div>
      </div>
      <div id="rb-preview" class="rb-preview"${rbPreviewOn() ? '' : ' hidden'}></div>
      <div id="rb-msg" style="color:var(--bad);min-height:18px;margin:6px 2px"></div>
      <button class="addbtn" id="rb-check"${rbPreviewOn() ? '' : ' hidden'}>${i18n('Check without running')}</button>
    </div>`;
  document.getElementById('bd').classList.add('show');
  document.body.style.overflow = 'hidden';

  const tsel = document.getElementById('rb-ttype');
  tsel.value = ttype;
  tsel.onchange = ()=>{ rbTriggerFields(tsel.value, null); rbActionFields(tsel.value, null);
                        rbToggleCond(tsel.value); rbEndSync(); };
  rbTriggerFields(ttype, edit ? rule : (pre && preSrc ? {when: [{device: preSrc.id, code: pre.code, gesture: preset.gesture}]} : devSeed));
  rbActionFields(ttype, edit ? rule : devAct);
  rbToggleCond(ttype);
  rbRenderConds(edit ? (rule.conditions||[]) : []);
  rbRenderTimeWindow(edit ? rule.time_window : null);
  rbEndInit(edit ? rule : null);
  document.getElementById('rb-addcond').onclick = ()=>{ rbAddCondRow({}); rbEnhance(md); };
  document.getElementById('rb-check').onclick = ()=> rbSave(edit ? rule : null, true);
  if(!md._rbOn){        // #md outlives every window: its editor listeners are added once and act only in the editor
    md._rbOn = true;
    const mine = f => () => { if(openModalId === '__rule_builder__') f(); };
    md.addEventListener('input', mine(() => { rbEndSync(); rbPreview(); }));
    md.addEventListener('change', mine(() => { rbEnhance(md); rbEndSync(); rbPreview(); }));
  }
  rbEnhance(md); rbEndSync(); rbPreview();
  if(edit && rbUnshowable(rule)){
    document.getElementById('rb-msg').textContent = i18n('The editor cannot show all of this rule (a gesture, action or device it does not offer), so saving it would change it; it can be enabled, disabled or deleted.');
    RB_LOCK = true;
  }
  // Apply: an edit needs a change; a new rule a form that passes the checks of a save. Saved, the window edits the saved rule
  modalForm({read: rbFormKey, fresh: !edit, ready: () => !RB_LOCK && (!!RB_EDIT || rbSave(null, 'quiet')), save: async () => {
    if(RB_LOCK) return false;
    const id = await rbSave(RB_EDIT, false);
    if(!id) return false;
    RB_EDIT = (RULES || []).find(r => r.id === id) || {id, enabled: RB_EDIT ? RB_EDIT.enabled : true};   // a rule that was off stays off
    const h = md.querySelector('.rb-head h2'); if(h) h.textContent = i18n('Edit the automation');
  }});
}

// the form as the user sees it: every control value and the on-state of the day buttons
function rbFormKey(){
  const q = s => [...document.querySelectorAll(s)];
  return JSON.stringify([q('#md .body input:not(.rb-find), #md .body select, #md .body textarea').map(e => e.type === 'checkbox' ? e.checked : e.value),
                         q('#md .body .rb-days .rb-day').map(e => e.classList.contains('on'))]);
}
// the When it ended block: an edited rule shows its own end; a new one starts ticked for an
// event with a natural end and with the house's default delay
function rbEndInit(rule){
  const on = document.getElementById('rb-end-on'), act = document.getElementById('rb-end-act'), dl = document.getElementById('rb-end-delay');
  if(!on || !act || !dl) return;
  const e = rule && rule.end;
  on.dataset.edit = rule ? '1' : '';
  if(e){ on.checked = true; act.dataset.want = e.action; act.dataset.touched = '1'; dl.value = +((e.delay || 0) / 60).toFixed(3); }
  else if(!rule){
    const put = s => { if(!dl.dataset.touched) dl.value = +((s || 0) / 60).toFixed(3); };
    if(RB_END_DELAY != null) put(RB_END_DELAY);
    else api('/api/house').then(h => { RB_END_DELAY = h.rule_end_delay_s || 0; put(RB_END_DELAY); rbPreview(); }).catch(() => { RB_END_DELAY = 0; });
  }
  // on the element itself: its input event runs before the editor's rbEndSync rebuilds the list
  on.oninput = on.onchange = () => { on.dataset.touched = '1'; };
  act.oninput = act.onchange = () => { act.dataset.touched = '1'; act.dataset.want = act.value; };
  dl.oninput = () => { dl.dataset.touched = '1'; };
}
// shown for a sensor rule that switches a device on or off; a ticked end hides Duration and a set Duration hides the end
function rbEndSync(){
  const step = document.getElementById('rb-endstep'), on = document.getElementById('rb-end-on'), act = document.getElementById('rb-end-act');
  if(!step || !on || !act) return;
  const type = (document.getElementById('rb-ttype') || {}).value;
  const kind = document.getElementById('rb-akind'), aact = document.getElementById('rb-aact'), fin = document.getElementById('rb-for');
  const g = (document.getElementById('rb-sedge') || {}).value || '';
  const okAct = !!aact && (aact.value === 'on' || aact.value === 'off');
  const show = type === 'sensor' && (!kind || kind.value === 'device') && okAct && !!g && !(fin && +fin.value > 0);
  if(!on.dataset.touched && !on.dataset.edit) on.checked = g === 'true' || g === 'below' || g === 'above';
  step.style.display = show ? '' : 'none';
  document.getElementById('rb-end-fields').style.display = show && on.checked ? '' : 'none';
  if(fin && okAct) fin.parentElement.style.display = show && on.checked ? 'none' : '';
  const tgt = (document.getElementById('rb-atgt') || {}).value, code = (document.getElementById('rb-acode') || {}).value;
  const want = act.dataset.touched ? act.dataset.want : (aact && aact.value === 'on' ? 'off' : 'on');
  act.innerHTML = optsHtml(actionPairs('sensor', tgt, code).filter(p => p[0] === 'on' || p[0] === 'off'), want);
}
function rbEndOn(){
  const step = document.getElementById('rb-endstep'), on = document.getElementById('rb-end-on');
  return !!(step && on && on.checked && step.style.display !== 'none');
}

// a stored value the lists do not offer would be saved as their first option (and the old
// rule deleted): compare every select of the freshly built editor with the rule
function rbUnshowable(rule){
  const w = rule.when[0] || {}, t = rule.then[0] || {};
  const want = [];   // [select id, stored value]
  if(rule.end) want.push(['rb-end-act', rule.end.action]);
  // a plug-in's trigger (a tag's "card") comes back as a sensor rule but is shown as a button
  if(w.type === 'button' || triggerOf(w.device)) want.push(['rb-bdev', w.device], ['rb-bgest', `${w.code}|${w.gesture}`]);
  else if(w.type === 'sensor') want.push(['rb-sdev', w.device], ['rb-scode', w.code], ['rb-sedge', w.gesture]);
  else if(w.type === 'state') want.push(['rb-odev', t.device], ['rb-ocode', t.code]);
  const kind = document.getElementById('rb-akind');
  if(w.type !== 'state' && (!kind || kind.value === 'device'))
    want.push(['rb-atgt', t.device], ['rb-acode', t.code], ['rb-aact', t.action]);
  const val = id => { const e = document.getElementById(id); return e ? e.value : undefined; };
  if(want.some(([id, v]) => val(id) !== String(v))) return true;
  const rows = [...document.querySelectorAll('#rb-conds .rb-cond-row')];
  return (rule.conditions || []).some((c, i) => !rows[i]
    || rows[i].querySelector('.rbc-dev').value !== String(c.device)
    || rows[i].querySelector('.rbc-code').value !== String(c.code)
    || rows[i].querySelector('.rbc-op').value !== String(c.op || 'on'));
}

function rbToggleCond(type){
  document.getElementById('rb-condstep').style.display =
    (isButtonLike(type)||type==='sensor') ? '' : 'none';
}

function rbTriggerFields(type, rule){
  const box = document.getElementById('rb-tfields');
  const w = rule ? rule.when[0] : null;
  if(isButtonLike(type)){                    // a plug-in's trigger (a tag's tap) is a gesture of its source device: the same rule
    const pt = HomePlugins.ruleTrigger(type), srcs = pt ? triggerSources(pt) : buttonSources().filter(d => !triggerOf(d.id));
    box.innerHTML = `<div class="rb-row"><label>${escapeHtml(i18n(pt ? pt.field || 'Device' : 'Button'))}</label>
        <select id="rb-bdev"${pt && srcs.length === 1 ? ' hidden' : ''}>${devOpts(srcs, w ? w.device : (pt && srcs[0] ? srcs[0].id : ''))}</select>
        <select id="rb-bgest"></select></div>`;
    const dsel = document.getElementById('rb-bdev');
    const rebuild = ()=>{
      const d = BY_ID[dsel.value]; const C = d?controlsOf(d):{trig_txt:[]};
      const opts = [];
      for(const t of C.trig_txt){
        const vals = t.values||[], single = vals.filter(v=>v==='single'||/_single$/.test(v));
        const gs = single.length ? single : vals;      // a button: its single presses; else every value (events, cards)
        for(const g of gs) opts.push([`${t.code}|${g}`, pt && pt.rawGesture ? g : gestureLabel(g)]);
      }
      document.getElementById('rb-bgest').innerHTML = optsHtml(opts,
        w ? `${w.code}|${w.gesture}` : '');
    };
    dsel.onchange = rebuild; rebuild();
  } else if(type==='sensor'){
    box.innerHTML = `<div class="rb-row"><label>${i18n('Sensor')}</label>
        <select id="rb-sdev">${devOpts(sensorSources(), w?w.device:'')}</select>
        <select id="rb-scode"></select></div>
      <div class="rb-row"><label>${i18n('When')}</label>
        <select id="rb-sedge"></select>
        <input id="rb-sthr" type="number" step="any" placeholder="${i18n('limit')}" style="width:90px;display:none"></div>
      <div id="rb-shyst-box" style="display:none">${advancedHTML(`<div class="rb-row"><label>${i18n('Margin')}</label>
        <input id="rb-shyst" type="number" step="any" min="0" style="width:80px"></div>
        <div class="bindcaption">${i18n('How far back past the limit the reading must go before the rule can fire again; empty: the house picks it.')}</div>`)}</div>`;
    const dsel = document.getElementById('rb-sdev');
    const rebuildCode = ()=>{
      const d = BY_ID[dsel.value]; const C = d?controlsOf(d):{};
      const ss = d ? sensorBindControls(d, C) : [];
      document.getElementById('rb-scode').innerHTML =
        optsHtml(ss.map(s=>[s.code, s.label||s.code]), w?w.code:'');
      rebuildEdge();
    };
    const rebuildEdge = ()=>{
      const d = BY_ID[dsel.value]; const C = d?controlsOf(d):{};
      const code = document.getElementById('rb-scode').value;
      const s = (d?sensorBindControls(d,C):[]).find(x=>x.code===code) || {};
      const numeric = s.vtype === 'num';
      const edges = numeric ? [['below',i18n('went below')],['above',i18n('went above')]]
                            : [['true',i18n('triggered')],['false',i18n('cleared')]];
      document.getElementById('rb-sedge').innerHTML = optsHtml(edges, w?w.gesture:'');
      const showThr = numeric;
      document.getElementById('rb-sthr').style.display = showThr?'':'none';
      document.getElementById('rb-shyst-box').style.display = showThr?'':'none';
      if(w && w.threshold!=null) document.getElementById('rb-sthr').value = w.threshold;
      if(w && w.hyst!=null) document.getElementById('rb-shyst').value = w.hyst;
    };
    dsel.onchange = rebuildCode;
    document.getElementById('rb-scode').onchange = rebuildEdge;
    rebuildCode();
  } else if(type==='time'){
    const times = (w&&w.times&&w.times[0]) ? w.times[0] : {time:'08:00', days:[1,2,3,4,5,6,7]};
    box.innerHTML = `<div class="rb-row"><label>${i18n('Time')}</label>
        <input id="rb-time" type="text" inputmode="numeric" pattern="^([01][0-9]|2[0-3]):[0-5][0-9]$" placeholder="HH:MM" maxlength="5" style="width:84px" value="${times.time||'08:00'}"></div>
      <div class="rb-row"><label>${i18n('Days')}</label>${daysPickerHtml(times.days)}</div>`;
    box.querySelectorAll('.rb-day').forEach(b=> b.onclick=()=>b.classList.toggle('on'));
  } else if(type==='deviceon'){
    const dev = rule ? rule.then[0].device : '';
    const code = rule ? rule.then[0].code : '';
    box.innerHTML = `<div class="rb-row"><label>${i18n('Device')}</label>
        <select id="rb-odev">${switchTargetOpts(dev)}</select>
        <select id="rb-ocode">${codeOptsFor(dev||switchTargetsList()[0]?.id, ['switch'], code)}</select></div>
      <div class="bindcaption">${i18n('fires whenever this channel turns on')}</div>`;
    const dsel = document.getElementById('rb-odev');
    dsel.onchange = ()=>{ document.getElementById('rb-ocode').innerHTML =
        codeOptsFor(dsel.value, ['switch'], ''); };
  }
}

function rbActionFields(type, rule){
  const box = document.getElementById('rb-afields');
  if(type==='deviceon'){
    const after = rule ? (rule.then[0].after||5) : 5;
    box.innerHTML = `<div class="rb-row"><label>${i18n('Auto-off after')}</label>
        <input id="rb-after" type="number" min="1" value="${after}" style="width:90px"> ${i18n('sec')}</div>`;
    return;
  }
  const t = rule ? rule.then[0] : null;
  const acts = actionPairs(type, t ? t.device : '', t ? t.code : '');
  // a time rule that turns a channel on offers the channel's own auto-off beside it (one value per channel)
  const forHtml = (type==='time') ? `
    <div class="rb-row"><label>${i18n('Turn off after')}</label>
      <input id="rb-toff" type="number" min="0" step="any" placeholder="${i18n('empty: no auto-off')}" style="width:130px"> ${i18n('min')}</div>
    <div class="bindcaption" id="rb-toffcap">${i18n('The channel\'s auto-off: it turns off this long after any turn-on, not only this one.')}</div>` : `
    <div class="rb-row"><label>${i18n('Duration')}</label>
      <input id="rb-for" type="number" min="0" step="any" placeholder="${i18n('empty: stays so')}"
             style="width:130px" value="${t&&t.for?+(t.for / 60).toFixed(3):''}"> ${i18n('min')}
      <select id="rb-retrig" style="display:none" title="${i18n('When it is triggered again meanwhile')}">
        <option value="restart">${i18n('start again')}</option>
        <option value="extend">${i18n('extend')}</option>
        <option value="ignore">${i18n('leave as is')}</option>
      </select></div>
    <div class="bindcaption" id="rb-forcap" style="display:none">
      ${i18n('It goes back after this time. Triggered again meanwhile: the time starts again, gets longer, or is left as is.')}</div>`;
  // plug-in targets (a phone to ring, a greeting ...) instead of a device, for button/sensor rules
  const pacts = (isButtonLike(type)||type==='sensor')
    ? HomePlugins.ruleActions.filter(a => !a.visible || HomePlugins.safe(a.visible)) : [];
  const cur = t && pacts.find(a => a.type === t.type);
  const kindHtml = pacts.length ? `<div class="rb-row"><label>${i18n('Target')}</label>
      <select id="rb-akind"><option value="device">${i18n('Device')}</option>
        ${pacts.map(a => `<option value="${escapeHtml(a.type)}">${escapeHtml(i18n(a.label))}</option>`).join('')}</select></div>` : '';
  const plugHtml = pacts.map(a => `<div class="rb-apl" data-type="${escapeHtml(a.type)}" style="display:none">${
      HomePlugins.safe(a.html, cur === a ? t : null) || ''}</div>`).join('');
  box.innerHTML = kindHtml + `<div id="rb-adev">
      <div class="rb-row"><label>${i18n('Device')}</label>
        <select id="rb-atgt">${switchTargetOpts(t?t.device:'')}</select>
        <select id="rb-acode"></select></div>
      <div class="rb-row"><label>${i18n('Action')}</label>
        <select id="rb-aact">${optsHtml(acts, t?t.action:'')}</select></div>${forHtml}
    </div>` + plugHtml;
  if(pacts.length){
    const kind = document.getElementById('rb-akind');
    kind.value = cur ? cur.type : 'device';
    const toggle = ()=>{
      box.querySelectorAll('.rb-apl').forEach(d => { d.style.display = d.dataset.type === kind.value ? '' : 'none'; });
      document.getElementById('rb-adev').style.display = kind.value === 'device' ? '' : 'none'; };
    kind.onchange = toggle; toggle();
  }
  const tsel = document.getElementById('rb-atgt');
  const csel = ()=> document.getElementById('rb-acode');
  const syncActs = ()=>{
    const aact = document.getElementById('rb-aact');
    const wanted = actionPairs(type, tsel.value, csel().value);
    const cur = aact.value;
    aact.innerHTML = optsHtml(wanted, wanted.some(w=>w[0]===cur) ? cur
                                    : (t ? t.action : ''));
    const forRow = document.getElementById('rb-for');
    if(forRow) forRow.parentElement.style.display =
      (aact.value==='on'||aact.value==='off') ? '' : 'none';
    syncOff();
  };
  // Turn off after: the chosen channel's auto-off until the user types; shown for an on row only
  const syncOff = ()=>{
    const off = document.getElementById('rb-toff'), aact = document.getElementById('rb-aact');
    if(!off) return;
    if(!off.dataset.touched){ const s = chAutoOff(tsel.value, csel().value); off.value = s ? +(s / 60).toFixed(3) : ''; }
    const show = aact.value === 'on' ? '' : 'none';
    off.parentElement.style.display = show; document.getElementById('rb-toffcap').style.display = show;
  };
  const rebuild = ()=>{ csel().innerHTML =
      codeOptsFor(tsel.value, type==='time' ? ['switch'] : ['switch','bright'], t?t.code:'');
    syncActs(); };
  tsel.onchange = rebuild; rebuild();
  csel().addEventListener('change', syncActs);
  if(type==='time'){
    const off = document.getElementById('rb-toff');
    off.oninput = ()=>{ off.dataset.touched = '1'; };
    document.getElementById('rb-aact').onchange = syncOff;
  } else {
    const fin = document.getElementById('rb-for');
    const rtg = document.getElementById('rb-retrig');
    const cap = document.getElementById('rb-forcap');
    const aact = document.getElementById('rb-aact');
    if(rule && rule.retrigger) rtg.value = rule.retrigger;
    const sync = ()=>{ const on = +fin.value > 0;
      rtg.style.display = on?'':'none'; cap.style.display = on?'':'none';
      const okAct = aact.value==='on'||aact.value==='off';
      fin.parentElement.style.display = okAct?'':'none'; };
    fin.oninput = sync; aact.onchange = sync; sync();
  }

}

function rbRenderConds(conds){
  document.getElementById('rb-conds').innerHTML = '';
  (conds||[]).forEach(c=> rbAddCondRow(c));
}
function rbAddCondRow(c){
  const box = document.getElementById('rb-conds');
  const row = el('div','rb-cond-row');
  row.innerHTML = `
    <select class="rbc-dev">${devOpts(condDevices(), c.device||'')}</select>
    <select class="rbc-code"></select>
    <select class="rbc-op"></select>
    <input class="rbc-val" type="number" step="any" placeholder="${i18n('value')}" style="width:80px" value="${c.value!=null?escapeHtml(String(c.value)):''}">
    <button type="button" class="rb-del">\u00d7</button>`;
  box.append(row);
  const dsel = row.querySelector('.rbc-dev');
  const opsel = row.querySelector('.rbc-op');
  const csel = row.querySelector('.rbc-code');
  const words = ()=>{ const cur = opsel.value || c.op || 'on';
    opsel.innerHTML = optsHtml(condOpPairs(dsel.value, csel.value), cur); };
  const rebuild = ()=>{ csel.innerHTML = codeOptsFor(dsel.value, ['sensor','switch'], c.code||''); words(); };
  dsel.onchange = rebuild; rebuild();
  csel.addEventListener('change', words);
  const valToggle = ()=>{ row.querySelector('.rbc-val').style.display =
      (opsel.value==='on'||opsel.value==='off')?'none':''; };
  opsel.onchange = valToggle; valToggle();
  row.querySelector('.rb-del').onclick = ()=> row.remove();
}
function rbReadConds(){
  const out = [];
  document.querySelectorAll('#rb-conds .rb-cond-row').forEach(row=>{
    const device = row.querySelector('.rbc-dev').value;
    const code = row.querySelector('.rbc-code').value;
    const op = row.querySelector('.rbc-op').value;
    if(!device||!code) return;
    const cond = {device, code, op};
    if(op!=='on'&&op!=='off'){ const v = row.querySelector('.rbc-val').value;
      cond.value = v===''?null:(isNaN(+v)?v:+v); }
    out.push(cond);
  });
  return out;
}
function rbRenderTimeWindow(tw){
  const box = document.getElementById('rb-twin');
  if(!box) return;
  const on = !!tw;
  box.innerHTML = `
    <label style="display:flex;align-items:center;gap:8px;cursor:pointer">
      <input type="checkbox" id="rb-tw-on" ${on?'checked':''}> ${i18n('only within the time window')}</label>
    <div id="rb-tw-fields" style="display:${on?'':'none'};margin-top:8px">
      <div class="rb-row"><label>${i18n('From')}</label>
        <input id="rb-tw-from" type="text" inputmode="numeric" pattern="^([01][0-9]|2[0-3]):[0-5][0-9]$" placeholder="HH:MM" maxlength="5" style="width:84px" value="${tw&&tw.from?tw.from:'22:00'}">
        <label style="margin:0 8px">${i18n('to')}</label>
        <input id="rb-tw-to" type="text" inputmode="numeric" pattern="^([01][0-9]|2[0-3]):[0-5][0-9]$" placeholder="HH:MM" maxlength="5" style="width:84px" value="${tw&&tw.to?tw.to:'07:00'}"></div>
      <div class="rb-row"><label>${i18n('Days')}</label>${daysPickerHtml(tw?tw.days:null)}</div>
    </div>`;
  const chk = document.getElementById('rb-tw-on');
  const f = document.getElementById('rb-tw-fields');
  chk.onchange = ()=>{ f.style.display = chk.checked?'':'none'; };
  f.querySelectorAll('.rb-day').forEach(b=> b.onclick=()=>b.classList.toggle('on'));
}
function rbReadTimeWindow(){
  const chk = document.getElementById('rb-tw-on');
  if(!chk || !chk.checked) return null;
  const from = document.getElementById('rb-tw-from').value.trim();
  const to = document.getElementById('rb-tw-to').value.trim();
  if(!from || !to) return null;
  const hhmm = /^([01][0-9]|2[0-3]):[0-5][0-9]$/;
  if(!hhmm.test(from) || !hhmm.test(to)) throw new Error(i18n('the time as HH:MM, 24-hour'));
  const days = [...document.querySelectorAll('#rb-tw-fields .rb-day.on')].map(b=>+b.dataset.d);
  return {from, to, days: days.length?days:[1,2,3,4,5,6,7]};
}

// one rule per trigger: a write under the id of another rule would replace that rule
// the rule in one sentence; pure, T is the translator
function rbSentence(p, T){
  const then = p.type === 'deviceon' ? T('turn it off after {0} s', p.after || '') : p.tgt ? T('{0}: {1}', p.tgt, p.act || '') : '';
  if(!then) return '';
  if(p.type === 'time') return p.time ? T('At {0} -> {1}', p.time, then) + (p.off ? ', ' + T('off after {0}', T('{0} min', p.off)) : '') : '';
  if(p.type === 'deviceon') return p.src ? T('When {0} is turned on -> {1}', p.src, then) : '';
  if(!(p.src && p.event)) return '';
  const s = T('When {0} ({1}) -> {2}', p.src, p.event, then);
  if(!p.endAct) return s;
  const et = T('{0}: {1}', p.tgt, p.endAct);
  return p.endDelay ? T('{0}; when it ended, after {1} -> {2}', s, p.endDelay, et) : T('{0}; when it ended -> {1}', s, et);
}
function rbOptText(id){
  const e = document.getElementById(id), o = e && e.selectedOptions && e.selectedOptions[0];
  return o && o.value ? o.textContent.trim() : '';
}
function rbParts(){
  const type = document.getElementById('rb-ttype').value;
  const named = id => { const e = document.getElementById(id), n = rbOptText(id);
    const r = e && e.value ? roomNameOf(e.value) : ''; return n && r ? `${n}, ${r}` : n; };
  const tgt = rbOptText('rb-atgt'), ch = rbOptText('rb-acode');
  const multi = document.querySelectorAll('#rb-acode option').length > 1;
  const p = {type, tgt: tgt && ch && multi ? `${tgt} ${ch}` : tgt, act: rbOptText('rb-aact')};
  if(type === 'time'){ const t = document.getElementById('rb-time'), o = document.getElementById('rb-toff'), a = document.getElementById('rb-aact');
    p.time = t ? t.value.trim() : ''; p.off = o && a && a.value === 'on' && +o.value > 0 ? +o.value : 0; }
  else if(type === 'deviceon'){ p.src = named('rb-odev'); const a = document.getElementById('rb-after'); p.after = a ? a.value : ''; p.tgt = p.src; }
  else if(type === 'sensor'){ p.src = named('rb-sdev'); p.event = [rbOptText('rb-scode'), rbOptText('rb-sedge')].filter(Boolean).join(' ');
    if(rbEndOn()){
      p.endAct = rbOptText('rb-end-act');
      const s = Math.round(+(document.getElementById('rb-end-delay').value || 0) * 60);
      p.endDelay = s > 0 ? durWords(s) : '';
    }
  }
  else { p.src = named('rb-bdev'); p.event = rbOptText('rb-bgest'); }
  return p;
}
function rbPreview(){
  const el = document.getElementById('rb-preview');
  if(!el) return;
  let t = '';
  try { t = rbSentence(rbParts(), i18n); } catch(e){ t = ''; }
  el.textContent = t || i18n('Fill in the fields to see the rule in one sentence.');
}
// endGesture: the end edge of a new rule with an end (its slot must be free); mirrors the server's 409s
function rbCheckFree(newId, editRule, endGesture){
  if((!editRule || editRule.id !== newId) && RULES.some(r => r.id === newId))
    throw new Error(i18n('a rule for this trigger already exists; edit that one'));
  const p = newId.split('|'), base = p.slice(0, 3).join('|');
  const other = r => !editRule || r.id !== editRule.id;
  if(p[0] !== 'b' || p.length !== 4) return;
  if(RULES.some(r => r.end && other(r) && r.id !== newId && r.id.split('|').slice(0, 3).join('|') === base && r.end.gesture === p[3]))
    throw new Error(i18n('this trigger is the end of another rule; edit or split that one'));
  if(endGesture && RULES.some(r => r.id === base + '|' + endGesture && other(r)))
    throw new Error(i18n('a rule for the end of this trigger already exists; merge or delete it first'));
}

// dry: only the checks of a save run; nothing is written or sent. 'quiet' also leaves the
// message alone and answers true or false.
async function rbSave(editRule, dry){
  const quiet = dry === 'quiet';
  const msg = document.getElementById('rb-msg'); if(!quiet) msg.textContent='';
  const ok = () => { if(quiet) return true; msg.style.color = 'var(--ok, #2a9d4a)'; msg.textContent = i18n('The rule is valid. Nothing was saved or sent.'); };
  if(!quiet) msg.style.color = 'var(--bad)';
  const type = document.getElementById('rb-ttype').value;
  // An edit writes the new rule FIRST and removes the old one only after that
  // succeeded (and only if it is a different rule): a rejected form loses nothing.
  let newId = null;
  try{
    if(isButtonLike(type) || type==='sensor'){
      let body;
      const kind = document.getElementById('rb-akind');
      const pa = kind && kind.value !== 'device' ? HomePlugins.ruleAction(kind.value) : null;
      if(pa){
        body = Object.assign(pa.read(), {conditions: rbReadConds()});   // pa.read() throws on a bad form
      } else {
        const tgt = document.getElementById('rb-atgt').value;
        const tcode = document.getElementById('rb-acode').value;
        const action = document.getElementById('rb-aact').value;
        if(!tgt||!tcode) throw new Error(i18n('pick the target device'));
        body = {target:tgt, code:tcode, action, conditions: rbReadConds()};
        const forEl = document.getElementById('rb-for');
        const forv = forEl ? Math.round(+(forEl.value||0) * 60) : 0;     // minutes on the screen, seconds in the rule
        if(forv>0 && (action==='on'||action==='off')){
          body.for_sec = forv;
          body.retrigger = document.getElementById('rb-retrig').value;
        }
      }
      const tw = rbReadTimeWindow();
      if(tw) body.time_window = tw;
      let src, scode, gest;
      if(isButtonLike(type)){
        src = document.getElementById('rb-bdev').value;
        [scode, gest] = document.getElementById('rb-bgest').value.split('|');
      } else {
        src = document.getElementById('rb-sdev').value;
        scode = document.getElementById('rb-scode').value;
        gest = document.getElementById('rb-sedge').value;
        if(gest==='below'||gest==='above'){
          const thr = document.getElementById('rb-sthr').value;
          if(thr==='') throw new Error(i18n('enter a limit'));
          body.threshold = +thr;
          const h = document.getElementById('rb-shyst').value;
          if(h!=='') body.hyst = +h;
        }
      }
      if(!src||!gest) throw new Error(i18n('pick a trigger'));
      if(type==='sensor' && !pa && rbEndOn()){
        body.end = {action: document.getElementById('rb-end-act').value,
                    delay_s: Math.round(+(document.getElementById('rb-end-delay').value || 0) * 60)};
        delete body.for_sec; delete body.retrigger;
      }
      newId = `b|${src}|${scode}|${gest}`;
      rbCheckFree(newId, editRule, body.end ? END_SLOT[gest] : null);
      if(dry) return ok();
      await api(`/api/bindings/${encodeURIComponent(src)}/${encodeURIComponent(scode)}/${encodeURIComponent(gest)}`,
        {method:'PUT', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body)});
    } else if(type==='time'){
      const dev = document.getElementById('rb-atgt').value;
      const code = document.getElementById('rb-acode').value;
      const action = document.getElementById('rb-aact').value;
      const time = document.getElementById('rb-time').value.trim();
      if(!dev||!code||!time) throw new Error(i18n('fill in the device and the time'));
      if(!/^([01][0-9]|2[0-3]):[0-5][0-9]$/.test(time)) throw new Error(i18n('the time as HH:MM, 24-hour'));
      const days = [...document.querySelectorAll('#rb-tfields .rb-day.on')].map(b=>+b.dataset.d);
      if(!days.length) throw new Error(i18n('pick at least one day'));
      const offEl = document.getElementById('rb-toff');       // an on row: the channel's auto-off in minutes, empty = none
      const offMin = action === 'on' && offEl ? +(offEl.value || 0) : null;
      if(offMin !== null && !(offMin >= 0)) throw new Error(i18n('the auto-off as minutes, 0 or more'));
      if(dry){ rbCheckFree(`a|${dev}/${code}|sched|${time}|${action}`, editRule); return ok(); }
      const cur = await api(`/api/automation/${encodeURIComponent(dev)}/${encodeURIComponent(code)}`); // no fallback: posting an empty list would wipe the channel's schedule
      // editing a row of this same channel: replace it in one write instead of delete + add
      const old = editRule && editRule.id.startsWith(`a|${dev}/${code}|sched|`) ? editRule.id.split('|') : null;
      const rest = (cur.schedule||[]).filter(r => !(old && r.time === old[3] && (r.action||'on') === old[4]));
      const sched = rest.concat([{time, days, action}]);
      newId = `a|${dev}/${code}|sched|${time}|${action}`;   // the row's own id: a clash is refused
      rbCheckFree(newId, editRule);
      // the auto-off goes only with an on row, read fresh: no stale copy of it is ever written back
      const body = {schedule: sched};
      if(offMin !== null){
        body.inching_sec = Math.round(offMin * 60);
        if((cur.inching_sec || 0) > 0 && body.inching_sec === 0 && !confirm(autoOffDropAsk(rbOptText('rb-atgt') || dev, cur.inching_sec)))
          throw new Error(i18n('Nothing saved: the auto-off stays.'));
      }
      await api(`/api/automation/${encodeURIComponent(dev)}/${encodeURIComponent(code)}`,
        {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body)});
    } else if(type==='deviceon'){
      const dev = document.getElementById('rb-odev').value;
      const code = document.getElementById('rb-ocode').value;
      const after = +document.getElementById('rb-after').value;
      if(!dev||!code||!(after>0)) throw new Error(i18n('fill in the device and the time'));
      newId = `a|${dev}/${code}|inch`;
      rbCheckFree(newId, editRule);
      if(dry) return ok();
      // the auto-off alone: a schedule left out of the body is kept by the server as it is now
      await api(`/api/automation/${encodeURIComponent(dev)}/${encodeURIComponent(code)}`,
        {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({inching_sec:after})});
    }
    // an auto-off edited into another kind of rule stays: only its own delete removes it
    const keepOld = editRule && /\|inch$/.test(editRule.id) && !/\|inch$/.test(newId);
    if(editRule && editRule.id !== newId && !keepOld){
      // a new id starts enabled: a rule that was off stays off
      if(editRule.enabled === false) await api('/api/rules/enable', {method:'POST',
        headers:{'Content-Type':'application/json'}, body: JSON.stringify({id:newId, enabled:false})});
      await api('/api/rules/delete', {method:'POST',
        headers:{'Content-Type':'application/json'}, body: JSON.stringify({id:editRule.id})});
    }
    if(quiet) return false;
    if(RB_FROM) await rulesChanged();             // from a device: the lists only, its window comes back on Exit
    else { activeTab = 'auto'; rememberTab('auto'); renderTabs(); render(); }
    return newId;
  }catch(e){ if(quiet) return false; msg.textContent = i18n('Error: ')+e.message; return false; }
}


