// pagetest: a tab with its own page (a box, a text field, a button that opens a window) and one that is a grid of devices.
(() => {
  let may = false;
  HomePlugins.register({
    onReload: [async () => { may = (await Home.api('/api/pagetest')).ok === true; }],
    tabs: [{
      id: 'pagetest', label: 'Page under test', visible: () => may && !window.__pageOff,
      render(box){
        box.innerHTML = `<div class="card" id="pt-box">${Home.escapeHtml(i18n('Page under test'))}</div>
          <input id="pt-text" type="text"><button class="dlg-btn" id="pt-open">${Home.escapeHtml(i18n('Open'))}</button>`;
        box.querySelector('#pt-open').onclick = () => Home.openModal('<div class="head"><h2>Window</h2></div><div class="body"><input id="pt-in"></div>', '__pagetest__');
        box.querySelector('#pt-text').focus();
      },
    }, {id: 'pagegrid', label: 'Switches of the page test', cats: ['switch']}],
  });
})();
