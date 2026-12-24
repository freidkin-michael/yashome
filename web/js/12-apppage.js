// The page of the family app: /?app=<tab id> draws that one plug-in tab and nothing else (docs/plugins.md, "A page in the
// app"). The app hands its phone's key over by window.yashApp once the page is loaded; the key stays in this page's memory:
// never in the address, never in storage. '' = the ordinary dashboard; '-' = a bad id, which matches no tab.
const APP_PAGE = (() => {
  const q = new URLSearchParams(location.search);
  return !q.has('app') ? '' : /^[a-z][a-z0-9_-]{0,31}$/.test(q.get('app')) ? q.get('app') : '-';
})();
const APP_RETRY_MS = 5000, APP_TRIES = 5;        // a page that did not load is loaded again; for a script that failed this often at most
let _appStart = null, _appDrawn = '', _appRefused = false, _appLost = false, _appReady = false, _appOver = false, _appTimer = 0, _appAsk = null;
const appTries = n => { if(n === undefined) return +sessionStorage.getItem('app.tries') || 0; sessionStorage.setItem('app.tries', String(n)); };

// init() of an ordinary dashboard at once; of a page of the app when its key has come
function appStart(start){
  if(!APP_PAGE){ start(); return; }
  document.body.classList.add('apppage');
  _appStart = start;
  appDraw($('#app'));                              // not render(): the rest of the script has not run yet
}
// what the page is now, the first that fits; see appDraw for the words
function appState(){
  if(_appRefused) return 'refused';
  if(!TOKEN) return 'start';
  if(_appLost || (_appReady && !HomePlugins.list.length)) return 'lost';     // no list of plug-ins: it was not answered
  if(!_appReady) return 'wait';
  if(allTabs().some(t => t.id === 'p:' + APP_PAGE)) return 'shown';
  if(HomePlugins.list.some(p => p.uiFailed)) return appTries() < APP_TRIES ? 'lost' : 'failed';     // perhaps the script of this very tab
  return 'gone';
}
const APP_SAYS = {
  refused: 'The house no longer accepts this phone. Connect it again with a new QR.',
  start: 'This page opens from the house app.',
  lost: 'No connection, reconnecting',
  wait: 'Loading\u2026',
  failed: 'This page did not load.',
  gone: 'This phone may not see this page.',
};
// every render() of the page passes here: true = the tab is drawn by renderPage, else the state's sentence stands in #app
function appDraw(app){
  activeTab = 'p:' + APP_PAGE;
  const s = _appDrawn = appState();
  document.body.classList.toggle('appquiet', s === 'refused' || s === 'start');     // no link to speak of: its mark is hidden
  if(s === 'shown'){ appTries(0); return true; }
  app.innerHTML = `<div class="skeleton" role="status" data-app="${s}">${escapeHtml(i18n(APP_SAYS[s]))}</div>`;
  if(s === 'failed'){
    const b = el('button', 'dlg-btn primary', escapeHtml(i18n('Try again')));
    b.onclick = () => { appTries(0); location.reload(); };
    app.firstElementChild.append(el('br'), b);
  }
  appRetry();
  return false;
}
// all that renderTabs() does here: a state that changed is drawn, a tab that stands (a form being typed) is left alone
function appTabs(){ if(appState() !== _appDrawn) render(); else appRetry(); }
// lost with init() over: nothing in the page asks again, so the page loads anew (the app hands the key over again)
function appRetry(){
  if(_appTimer || !(_appReady || _appOver) || appState() !== 'lost') return;
  _appTimer = setTimeout(() => {
    _appTimer = 0;
    if(appState() !== 'lost') return;
    if(!_appLost && HomePlugins.list.length) appTries(appTries() + 1);       // a script that failed, not the connection
    location.reload();
  }, APP_RETRY_MS);
}
function appReady(){ _appReady = true; appTabs(); }
// on: the house does not answer. over: init() has ended with it, nothing there tries again
function appLost(on, over){ _appLost = on; if(over) _appOver = true; appTabs(); }
function appRefused(){
  TOKEN = ''; _appRefused = true;
  if(openModalId) closeModal();
  render();
}
// the phone's Back: true = something in the page was closed (a question first, then the window under it)
function appBack(){
  const all = document.querySelectorAll('.askbd'), ask = all[all.length - 1];
  if(ask){
    if(ask === _appAsk) return false;              // it did not close the last time: Back is not stuck on it
    _appAsk = ask;
    (ask.querySelector('[data-ask="cancel"], [data-f="cancel"]') || ask).click();
    return true;
  }
  if(!openModalId) return false;
  modalExit();
  return true;
}
if(APP_PAGE){
  window.yashApp = o => {
    if(o && o.theme) document.documentElement.classList.toggle('applight', o.theme === 'light');
    if(o && o.key && _appStart){
      const start = _appStart; _appStart = null;
      TOKEN = String(o.key);
      appTabs();
      start();
    }
    return true;
  };
  window.yashAppBack = appBack;
}

