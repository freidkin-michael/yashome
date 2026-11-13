// Scenes: a named list of on/off channel commands. Made in Settings -> Scenes, shown as buttons on Favourites;
// a room's header has "All lights off". Both go through the device command path of the server (nothing talks to hardware here).
let SCENES = [];    // [{id, name, actions: [{device, code, value}]}]
// the two switches of this screen (Settings -> This screen): on unless switched off
const sceneBarOn = () => localStorage.getItem('fav.scenes') !== '0';
const allOffOn = () => localStorage.getItem('room.alloff') !== '0';
async function loadScenes(){
  try{ SCENES = await api('/api/scenes'); }catch(e){ SCENES = []; }
}
// what a run answered -> the words of a failure toast, or '' when all went; key: 'Scene "{0}": {1}' or the room's
const SCENE_FAIL = 'Scene "{0}": {1}', ROOM_FAIL = 'All lights off in "{0}": {1}';
function sceneFailText(name, r, key){
  const bad = (r && r.errors) || [];
  if(!bad.length) return '';
  const one = e => (BY_ID[e.device] ? showName(BY_ID[e.device].name) : e.device) + ': ' + i18nTemplate(i18n(e.error));
  return i18n(key || SCENE_FAIL, showName(name), bad.map(one).join('; '));
}
async function runScene(s, btn){
  if(btn) btn.disabled = true;
  try{
    const r = await api('/api/scenes/' + encodeURIComponent(s.id) + '/run', {method: 'POST'});
    const bad = sceneFailText(s.name, r);
    if(bad) notifyFail(bad);
  }catch(e){ notifyFail(i18n(SCENE_FAIL, showName(s.name), i18nTemplate(i18n(e.message)))); }
  if(btn) btn.disabled = false;
}
function sceneBar(){
  if(!sceneBarOn() || !SCENES.length) return null;
  const bar = el('div', 'scene-bar');
  bar.dataset.scenes = '1';
  for(const s of SCENES){
    const b = el('button', 'dlg-btn scene-btn', escapeHtml(showName(s.name)));
    b.dataset.scene = s.id;
    b.onclick = () => runScene(s, b);
    bar.append(b);
  }
  return bar;
}
// a light of the room with a power switch the server would send OFF to (it picks the same ones):
// the button shows only where there is one; the room is the devices its tab shows (roomServes)
const NOT_POWER = ['mute', 'muted', 'locked', 'lock', 'listen', 'mic'];
const lightPower = d => (d.controls || []).some(c => c.kind === 'switch' && !c.ro && !c.aux && !NOT_POWER.includes(c.code));
// the kind the owner chose wins both ways; the category/brightness guess is only for a device without one
const isLightDev = d => lightPower(d) && (d.kind ? (d.kind === 'Light' || d.kind === 'Dimmable light')
  : (!['tv', 'media', 'climate'].includes(d.category || '') && (d.category === 'light' || (d.controls || []).some(c => c.kind === 'bright'))));
function roomHasLights(room){
  return roomServes(room).some(id => BY_ID[id] && isLightDev(BY_ID[id]));
}
async function roomLightsOff(room, btn){
  if(btn) btn.disabled = true;
  try{
    const r = await api('/api/rooms/' + encodeURIComponent(room.id) + '/lights_off', {method: 'POST'});
    const bad = sceneFailText(room.name, r, ROOM_FAIL);
    if(bad) notifyFail(bad);
  }catch(e){ notifyFail(i18n(ROOM_FAIL, showName(room.name), i18nTemplate(i18n(e.message)))); }
  if(btn) btn.disabled = false;
}
function roomAllOffButton(room){
  if(!allOffOn() || !roomHasLights(room)) return null;
  const b = el('button', 'dlg-btn', escapeHtml(i18n('All lights off')));
  b.dataset.tb = 'lights-off';
  b.title = i18n('Turn off every light in this room');
  b.onclick = () => roomLightsOff(room, b);
  return b;
}

// Settings -> Scenes: one card per scene (name, its actions, Save / Run / Delete) and "+ New scene"
const sceneChannels = () => {
  const out = [];
  for(const d of DEVICES) for(const c of (d.controls || []))
    if(c.kind === 'switch' && !c.ro && !c.aux) out.push({key: d.id + '/' + c.code, device: d.id, code: c.code,
      text: showName(d.name || d.id) + ' - ' + showName(c.label || c.code)});
  return out.sort((a, b) => a.text.localeCompare(b.text, LANG));
};
function stSceneCard(s, host){
  const card = el('div', 'scene-card'); card.dataset.sceneId = s.id || '';
  const chans = sceneChannels();
  const name = el('input', 'askin scene-name'); name.value = s.name || ''; name.placeholder = i18n('Scene name');
  name.maxLength = 40;
  const list = el('div', 'scene-actions');
  const addRow = a => {
    const row = el('div', 'scene-row');
    const sel = el('select', 'askin scene-chan');
    const known = chans.some(c => c.key === a.device + '/' + a.code);
    const opts = (known || !a.device ? chans : [{key: a.device + '/' + a.code, text: a.device + '/' + a.code + ' (' + i18n('device is gone') + ')'}].concat(chans));
    sel.innerHTML = opts.map(c => `<option value="${escapeHtml(c.key)}">${escapeHtml(c.text)}</option>`).join('');
    if(a.device) sel.value = a.device + '/' + a.code;
    const val = el('select', 'askin scene-val');
    val.innerHTML = `<option value="1">${escapeHtml(i18n('On'))}</option><option value="0">${escapeHtml(i18n('Off'))}</option>`;
    val.value = a.value === false ? '0' : '1';
    const del = el('button', 'dlg-btn', icon('trash', 14)); del.title = i18n('Remove'); del.setAttribute('aria-label', i18n('Remove'));
    del.onclick = () => row.remove();
    row.append(sel, val, del);
    list.append(row);
  };
  (s.actions || []).forEach(addRow);
  const add = el('button', 'dlg-btn', '+ ' + escapeHtml(i18n('Add action')));
  add.dataset.sc = 'add';
  add.onclick = () => { if(chans.length) addRow({}); };
  const out = el('div', 'bindcaption');
  const collect = () => [...list.children].map(r => {
    const k = r.querySelector('.scene-chan').value, i = k.lastIndexOf('/');
    return {device: k.slice(0, i), code: k.slice(i + 1), value: r.querySelector('.scene-val').value === '1'};
  });
  const save = el('button', 'dlg-btn primary', escapeHtml(i18n('Save')));
  save.dataset.sc = 'save';
  save.onclick = async () => {
    const body = JSON.stringify({name: name.value, actions: collect()});
    try{
      const r = await api(s.id ? '/api/scenes/' + encodeURIComponent(s.id) : '/api/scenes',
        {method: s.id ? 'PUT' : 'POST', headers: {'Content-Type': 'application/json'}, body});
      Object.assign(s, r.scene);
      card.dataset.sceneId = s.id;
      await loadScenes();
      out.textContent = i18n('Saved');
      if(typeof render === 'function') render();
    }catch(e){ out.textContent = i18n('Not saved: ') + i18nTemplate(i18n(e.message)); }
  };
  const run = el('button', 'dlg-btn', escapeHtml(i18n('Run')));
  run.dataset.sc = 'run';
  run.onclick = async () => { if(s.id) await runScene(s, run); else out.textContent = i18n('Save the scene first'); };
  const del = el('button', 'dlg-btn danger', escapeHtml(i18n('Delete')));
  del.dataset.sc = 'delete';
  del.onclick = async () => {
    if(s.id){
      if(!confirm(i18n('Delete "{0}"?', showName(s.name)))) return;
      try{ await api('/api/scenes/' + encodeURIComponent(s.id), {method: 'DELETE'}); }
      catch(e){ out.textContent = i18n('Error: ') + i18nTemplate(i18n(e.message)); return; }
      await loadScenes();
    }
    card.remove();
  };
  const btns = el('div', 'stx-actions'); btns.append(add, save, run, del);
  card.append(name, list, btns, out);
  host.append(card);
}
function stScenes(box, quiet){
  const sc = el('section'); if(quiet) sc.dataset.stab = 'main'; box.append(sc);
  sc.innerHTML = `<div class="bindcaption" style="margin-bottom:8px">${escapeHtml(i18n('A scene is a named list of channels to switch on or off. Its button is on Favourites; it runs as if you tapped each channel.'))}</div>
    <div class="scene-list"></div><div class="stx-actions"><button class="dlg-btn primary" data-sc="new">+ ${escapeHtml(i18n('New scene'))}</button></div>`;
  const host = sc.querySelector('.scene-list');
  loadScenes().then(() => { SCENES.forEach(s => stSceneCard(s, host)); });
  sc.querySelector('[data-sc="new"]').onclick = () => stSceneCard({name: '', actions: []}, host);
}
