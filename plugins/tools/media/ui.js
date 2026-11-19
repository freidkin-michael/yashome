// Media: the house's one handler of a link for its Media players, in the window of a TV whose computer is one: what each
// screen plays (the film, its voice and quality, the place with a slider, -30 s / Pause / +30 s / Stop, the volume), a link
// (a film's page on a site, or a film's own address), where to start, Watch - the house takes it apart and the screen
// plays it at once; the films sent lately (Continue). The player plug-in shows no section of its own for these screens.
(function () {
const esc = Home.escapeHtml;
const send = (path, body) => Home.api(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
const LAST = 'media.screen';                                     // the screen picked last on this device
const lastScreen = () => { try { return localStorage.getItem(LAST) || ''; } catch(e){ return ''; } };
const keepScreen = id => { try { localStorage.setItem(LAST, id); } catch(e){} };
const isUrl = s => /^https?:\/\//i.test(String(s || '').trim());
const secs = s => {                                             // 26:36, 1:26:36 or seconds -> seconds; '' -> null
  s = String(s || '').trim();
  if(!s) return null;
  if(!/^\d+(:\d{1,2}){0,2}$/.test(s)) return NaN;
  return s.split(':').reduce((a, x) => a * 60 + Number(x), 0);
};
const time = s => {
  if(s == null || !isFinite(s)) return '--:--';
  s = Math.max(0, Math.floor(s));
  const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, x = String(s % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${x}` : `${m}:${x}`;
};
const qname = q => q ? (/^\d+$/.test(String(q)) ? q + 'p' : String(q)) : '';

let V = {screens: [], recent: []};
const loadAll = async () => { try { V = await Home.api('/api/media'); } catch(e){ V = {screens: [], recent: []}; } return V; };
const ofTv = id => (V.screens || []).filter(s => s.tv === id);
window.HomeMedia = {ofTv, has: () => (V.screens || []).length > 0};      // the player plug-in leaves these screens to us

function screenHtml(s, many){
  const st = s.state || {}, on = st && st.idle === false, f = s.now || {};
  const others = (V.screens || []).filter(o => o.id !== s.id);        // a film the house sent goes on on another screen
  const what = [f.translation_name, qname(f.quality)].filter(Boolean).join(' \u00b7 ');
  const head = `<div class="row"><span class="rlabel"><b>${esc(many ? s.name : i18n('Media'))}</b>${many && s.tv_name
      ? `<br><span class="bindcaption">${esc(s.tv_name)}</span>` : ''}</span>
    <span class="rval bindcaption">${s.error ? `<span style="color:var(--bad)">${esc(i18n(s.error))}</span>` : on ? '' : esc(i18n('nothing plays'))}</span></div>`;
  const now = on ? `
    <div class="bindcaption" style="margin-top:6px"><b>${esc(st.title || st.url || '')}</b>${what ? ' \u00b7 ' + esc(what) : ''}${st.buffering ? ' \u00b7 ' + esc(i18n('loading\u2026')) : ''}</div>
    <input type="range" data-seek min="0" max="${Math.max(1, Math.floor(st.duration || 0))}" value="${Math.floor(st.pos || 0)}" style="width:100%"${st.duration ? '' : ' disabled'}>
    <div class="bindcaption" style="display:flex;justify-content:space-between"><span>${time(st.pos)}</span><span>${time(st.duration)}</span></div>
    <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:6px">
      <button class="dlg-btn" data-cmd="seek" data-by="-30">${esc(i18n('\u221230 s'))}</button>
      <button class="dlg-btn primary" data-cmd="pause">${esc(i18n(st.pause ? 'Go on' : 'Pause'))}</button>
      <button class="dlg-btn" data-cmd="seek" data-by="30">${esc(i18n('+30 s'))}</button>
      <button class="dlg-btn" data-cmd="stop" style="color:var(--bad)">${esc(i18n('Stop'))}</button></div>
    ${f.source && others.length ? `<div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:6px;align-items:center">
      <select data-move-to>${others.map(o => `<option value="${esc(o.id)}">${esc(o.name + (o.tv_name ? ' \u00b7 ' + o.tv_name : ''))}</option>`).join('')}</select>
      <button class="dlg-btn" data-move>${esc(i18n('To another screen'))}</button></div>` : ''}` : '';
  const vol = s.error && !on ? '' : `<div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:8px;align-items:center">
      <button class="dlg-btn" data-cmd="volume" data-by="-5">\u2212</button>
      <span class="bindcaption">${esc(i18n('Volume'))} ${st.volume == null ? '?' : Math.round(st.volume)}%</span>
      <button class="dlg-btn" data-cmd="volume" data-by="5">+</button>
      <button class="dlg-btn" data-cmd="mute">${esc(i18n(st.mute ? 'Sound on' : 'Mute'))}</button></div>`;
  return `<div class="md-one" data-sid="${esc(s.id)}">${head}${now}${vol}</div>`;
}

function section(box, tv){          // the media part of a TV's window: its screens only
  let timer = null, busy = false;
  const draw = () => {
    const ss = ofTv(tv), many = ss.length > 1;
    const pick = ss.some(s => s.id === lastScreen()) ? lastScreen() : (ss[0] || {}).id;
    const recent = (V.recent || []).filter(r => isUrl(r.id)).slice(0, 5);
    box.innerHTML = `<div class="md-box">${ss.map(s => screenHtml(s, many)).join('')}
      <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:10px">
        <input data-url type="url" placeholder="${esc(i18n('a film or its page on a site: https://\u2026'))}" style="flex:1;min-width:180px" autocapitalize="off">
        <input data-start placeholder="${esc(i18n('from 0:00'))}" style="width:90px" inputmode="numeric">
        ${many ? `<select data-screen>${ss.map(s => `<option value="${esc(s.id)}"${s.id === pick ? ' selected' : ''}>${esc(s.name)}</option>`).join('')}</select>` : ''}
        <button class="dlg-btn primary" data-play>${esc(i18n('Watch'))}</button></div>
      <div class="bindcaption" data-out style="min-height:1.2em;margin-top:4px"></div>
      ${recent.length ? `<div class="bindcaption" style="margin-top:8px"><b>${esc(i18n('Lately'))}</b></div>` + recent.map(r =>
        `<div class="row" style="gap:8px"><span class="rlabel">${esc(r.title || r.id)}<br><span class="bindcaption">${esc([r.translation_name, qname(r.quality),
          r.pos > 60 ? i18n('stopped at {0}', time(r.pos)) : ''].filter(Boolean).join(' \u00b7 '))}</span></span>
          <span class="rval"><button class="dlg-btn" data-again="${esc(r.id)}">${esc(i18n(r.pos > 60 ? 'Continue' : 'Watch'))}</button></span></div>`).join('') : ''}
    </div>`;
    wire();
  };
  const refresh = async () => { await loadAll(); draw(); };
  const wire = () => {
    const out = box.querySelector('[data-out]'), url = box.querySelector('[data-url]'), scr = box.querySelector('[data-screen]');
    const go = async (u, start) => {
      if(!isUrl(u)){ out.textContent = i18n('Give an address that starts with http:// or https://'); return; }
      if(Number.isNaN(start)){ out.textContent = i18n('Where to start: 26:36, 1:26:36 or seconds'); return; }
      const sid = scr ? scr.value : (ofTv(tv)[0] || {}).id;
      keepScreen(sid || '');
      out.textContent = i18n('The house takes it apart\u2026');
      busy = true;
      box.querySelectorAll('button').forEach(b => { b.disabled = true; });
      try {
        const r = await send('/api/media/open', {url: u, screen: sid || null, start});
        await refresh();
        box.querySelector('[data-out]').textContent = i18n('Plays on {0}: {1}', r.screen_name,
          [r.title, r.translation_name, qname(r.quality)].filter(Boolean).join(' \u00b7 ')) + (r.tv_note ? ' (' + i18n(r.tv_note) + ')' : '');
      } catch(e){ out.textContent = i18n(e.message || String(e)); box.querySelectorAll('button').forEach(b => { b.disabled = false; }); }
      busy = false;
    };
    box.querySelector('[data-play]').onclick = () => go(url.value, secs(box.querySelector('[data-start]').value));
    url.onkeydown = e => { if(e.key === 'Enter') go(url.value, secs(box.querySelector('[data-start]').value)); };
    box.querySelectorAll('[data-again]').forEach(b => b.onclick = () => go(b.dataset.again, null));
    box.querySelectorAll('.md-one').forEach(one => {
      const sid = one.dataset.sid, path = `/api/media/${encodeURIComponent(sid)}/cmd`;
      const run = async body => {
        busy = true;
        try { await send(path, body); } catch(e){ Home.toast(i18n(e.message || String(e))); }
        busy = false;
        await refresh();
      };
      one.querySelectorAll('[data-cmd]').forEach(b => b.onclick = () => run(b.dataset.by != null
        ? {cmd: b.dataset.cmd, by: Number(b.dataset.by)} : {cmd: b.dataset.cmd}));
      const mv = one.querySelector('[data-move]');
      if(mv) mv.onclick = async () => {
        const to = one.querySelector('[data-move-to]').value, out = box.querySelector('[data-out]');
        busy = true; mv.disabled = true; out.textContent = i18n('The house takes it apart\u2026');
        try {
          const r = await send(`/api/media/${encodeURIComponent(sid)}/move`, {to});
          await refresh();
          box.querySelector('[data-out]').textContent = i18n('Moved to {0}: {1}', r.screen_name, r.title || '');
        } catch(e){ out.textContent = i18n(e.message || String(e)); mv.disabled = false; }
        busy = false;
      };
      const seek = one.querySelector('[data-seek]');
      if(seek){
        seek.oninput = () => { busy = true; };
        seek.onchange = () => run({cmd: 'seek', to: Number(seek.value)});
      }
    });
  };
  const loop = async () => {             // the state every 3 s while the window is open (not while a field is in use)
    if(!box.isConnected){ clearTimeout(timer); return; }
    const typing = box.contains(document.activeElement) && /INPUT|SELECT/.test(document.activeElement.tagName);
    if(!busy && !typing) await refresh();
    timer = setTimeout(loop, 3000);
  };
  draw();
  timer = setTimeout(loop, 3000);
}

HomePlugins.register({
  onReload: [loadAll],
  cards: [(card, d) => {                       // a line on the TV's card while its screen plays
    const s = ofTv(d.id).find(x => x.state && x.state.idle === false);
    if(!s || card.querySelector('.md-card')) return;
    const line = Home.el('div', 'bindcaption md-card', `${Home.icon('play', 14)} ${esc(s.state.title || i18n('Media'))}`);
    line.style.cssText = 'margin-top:4px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap';
    card.append(line);
  }],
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
