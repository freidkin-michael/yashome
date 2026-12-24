// Wall panel mode: this screen shows only the scenes (and All lights off per room) as big buttons;
// no tabs, no Settings gear, no help. A switch in Settings -> This screen, kept on this screen only.
const wallOn = () => !APP_PAGE && localStorage.getItem('screen.wall') === '1';
function applyWallMode(){
  document.body.classList.toggle('wallpanel', wallOn());
}
function setWallMode(on){
  localStorage.setItem('screen.wall', on ? '1' : '0');
  applyWallMode();
  if(typeof renderTabs === 'function') renderTabs();
  if(typeof render === 'function') render();
}
function wallButtons(){
  const out = [];
  for(const s of SCENES){
    const b = el('button', 'dlg-btn wall-btn', escapeHtml(showName(s.name)));
    b.dataset.scene = s.id;
    b.onclick = () => runScene(s, b);
    out.push(b);
  }
  for(const r of ROOMS){
    if(!allOffOn() || !roomHasLights(r)) continue;
    const b = el('button', 'dlg-btn wall-btn wall-off', escapeHtml(i18n('All lights off')) + '<br><small>' + escapeHtml(showName(r.name)) + '</small>');
    b.dataset.wallroom = r.id;
    b.onclick = () => roomLightsOff(r, b);
    out.push(b);
  }
  return out;
}
function renderWall(app){
  const box = el('div', 'wall-panel');
  box.dataset.wall = '1';
  const btns = wallButtons();
  if(btns.length){
    const g = el('div', 'wall-grid');
    g.append(...btns);
    box.append(g);
  }else{
    box.append(el('div', 'fav-empty', escapeHtml(i18n('No scenes yet. Make them in Settings -> Scenes.'))));
  }
  const ex = el('button', 'dlg-btn wall-exit', escapeHtml(i18n('Full dashboard')));
  ex.dataset.wall = 'exit';
  ex.onclick = () => setWallMode(false);
  box.append(ex);
  app.append(box);
}
