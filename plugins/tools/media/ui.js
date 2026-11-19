// Media: the house's one handler of a link for its Media players, in the window of a TV whose computer is one: a link
// (a film's page on a site, or a film's own address), the screen, where to start, Play - the house takes it apart and the
// screen plays it at once; each screen with what the house sent it (Pause, Stop); the films sent lately (Continue).
(function () {
const esc = Home.escapeHtml;
const send = (path, body) => Home.api(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
const LAST = 'media.screen';                                     // the screen picked last on this device
const lastScreen = () => { try { return localStorage.getItem(LAST) || ''; } catch(e){ return ''; } };
const keepScreen = id => { try { localStorage.setItem(LAST, id); } catch(e){} };
const isUrl = s => /^https?:\/\//i.test(s.trim());
const secs = s => {                                             // 26:36, 1:26:36 or seconds -> seconds; '' -> null
  s = String(s || '').trim();
  if(!s) return null;
  if(!/^\d+(:\d{1,2}){0,2}$/.test(s)) return NaN;
  return s.split(':').reduce((a, x) => a * 60 + Number(x), 0);
};
const time = s => {
  s = Math.max(0, Math.floor(s || 0));
  const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, x = String(s % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${x}` : `${m}:${x}`;
};

let V = {screens: [], recent: []};
const loadAll = async () => { try { V = await Home.api('/api/media'); } catch(e){ V = {screens: [], recent: []}; } return V; };
const ofTv = id => (V.screens || []).filter(s => s.tv === id);

function section(box, tv){          // the media part of a TV's window: its screens only
  let v = {screens: ofTv(tv), recent: V.recent || []};
  const draw = () => {
    const pick = v.screens.some(s => s.id === lastScreen()) ? lastScreen() : (v.screens[0] || {}).id;
    box.innerHTML = `<div class="md-box" style="margin:10px 0">
      <div class="bindcaption"><b>${esc(i18n('Media'))}</b></div>
      <div class="row" style="flex-wrap:wrap;gap:8px">
        <input data-url type="url" placeholder="${esc(i18n('a film or its page on a site: https://\u2026'))}" style="flex:1;min-width:220px" autocapitalize="off">
        <select data-screen${v.screens.length > 1 ? '' : ' hidden'}>${v.screens.map(s => `<option value="${esc(s.id)}"${s.id === pick ? ' selected' : ''}>${
          esc(s.name + (s.tv_name ? ' \u00b7 ' + s.tv_name : ''))}</option>`).join('')}</select>
        <input data-start placeholder="${esc(i18n('from 0:00'))}" style="width:90px" inputmode="numeric">
        <button class="dlg-btn primary" data-play${v.screens.length ? '' : ' disabled'}>${esc(i18n('Play'))}</button>
      </div>
      <div class="bindcaption" data-out style="min-height:1.4em;margin:6px 0">${v.screens.length ? '' : esc(i18n('No screen yet: install the role Media player on a computer at a TV (Settings -> Devices -> Computers and servers).'))}</div>
      ${v.screens.map(s => `<div class="row" style="flex-wrap:wrap;gap:8px"><span class="rlabel">${esc(s.name)}${s.tv_name ? `<br><span class="bindcaption">${esc(s.tv_name)}</span>` : ''}</span>
        <span class="rval">${s.now ? `${esc(s.now.title || '')} <button class="dlg-btn" data-cmd="pause" data-sid="${esc(s.id)}">${esc(i18n('Pause'))}</button>
          <button class="dlg-btn" data-cmd="stop" data-sid="${esc(s.id)}">${esc(i18n('Stop'))}</button>` : `<span class="bindcaption">${esc(i18n('nothing sent'))}</span>`}</span></div>`).join('')}
      ${v.recent.length ? `<div class="bindcaption" style="margin-top:10px"><b>${esc(i18n('Lately'))}</b></div>` + v.recent.filter(r => isUrl(String(r.id || ''))).slice(0, 5).map(r =>
        `<div class="row" style="gap:8px"><span class="rlabel">${esc(r.title || r.id)}<br><span class="bindcaption">${esc([r.translation_name, r.quality,
          r.pos > 60 ? i18n('stopped at {0}', time(r.pos)) : ''].filter(Boolean).join(' \u00b7 '))}</span></span>
          <span class="rval"><button class="dlg-btn" data-again="${esc(r.id)}">${esc(i18n(r.pos > 60 ? 'Continue' : 'Play'))}</button></span></div>`).join('') : ''}
    </div>`;
    const out = box.querySelector('[data-out]'), url = box.querySelector('[data-url]'), scr = box.querySelector('[data-screen]');
    const go = async (u, start) => {
      if(!isUrl(u)){ out.textContent = i18n('Give an address that starts with http:// or https://'); return; }
      if(Number.isNaN(start)){ out.textContent = i18n('Where to start: 26:36, 1:26:36 or seconds'); return; }
      const sid = scr && scr.value || '';
      keepScreen(sid);
      out.textContent = i18n('The house takes it apart\u2026');
      box.querySelectorAll('button').forEach(b => { b.disabled = true; });
      try {
        const r = await send('/api/media/open', {url: u, screen: sid || null, start});
        out.textContent = i18n('Plays on {0}: {1}', r.screen_name, [r.title, r.translation_name, r.quality ? r.quality : ''].filter(Boolean).join(' \u00b7 '))
          + (r.tv_note ? ' (' + i18n(r.tv_note) + ')' : '');
        url.value = '';
        await load(); draw(); box.querySelector('[data-out]').textContent = out.textContent;
      } catch(e){ out.textContent = i18n(e.message || String(e)); box.querySelectorAll('button').forEach(b => { b.disabled = false; }); }
    };
    box.querySelector('[data-play]').onclick = () => go(url.value, secs(box.querySelector('[data-start]').value));
    url.onkeydown = e => { if(e.key === 'Enter') go(url.value, secs(box.querySelector('[data-start]').value)); };
    box.querySelectorAll('[data-again]').forEach(b => b.onclick = () => go(b.dataset.again, null));
    box.querySelectorAll('[data-cmd]').forEach(b => b.onclick = async () => {
      try { await send(`/api/media/${encodeURIComponent(b.dataset.sid)}/cmd`, {cmd: b.dataset.cmd}); await load(); draw(); }
      catch(e){ out.textContent = i18n(e.message || String(e)); }
    });
  };
  const load = async () => { await loadAll(); v = {screens: ofTv(tv), recent: V.recent || []}; };
  draw();
}

HomePlugins.register({
  onReload: [loadAll],
  modalSections: [{                    // the window of a TV whose computer is a Media player
    match: d => ofTv(d.id).length > 0,
    html: () => '<div class="md-sec"></div>',
    wire(box, d){ section(box.querySelector('.md-sec') || box, d.id); },
  }],
  help: [
    {id: 'media.url', screen: 'device', sel: '.md-box [data-url]', title: 'A link', text: 'A film\'s page on a site or its own address: the house takes it apart and this TV\'s screen plays it at once (a film seen before goes on; else the voice and quality picked last on that site). On the screen, Enter or a right click opens its menu: voice, quality, subtitles.'},
  ],
});
})();
