// Player: the Films tab (search the sources or paste a film's page from a site, Continue, what each player plays), a film's
// window (translation, season, episode, quality, the player to watch it on), each player in the window of its TV and a line
// on the TV's card while it plays, Settings -> TVs -> Players (every player, the sources and the folders of Files).
(function () {
const esc = Home.escapeHtml;
const send = (path, body, method) => Home.api(path, {method: method || 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
const q = o => Object.entries(o).filter(([, v]) => v != null && v !== '').map(([k, v]) => k + '=' + encodeURIComponent(v)).join('&');
const CARD = 'border:1px solid var(--line, rgba(148,163,184,.25));border-radius:12px;padding:10px 12px;margin:10px 0;max-width:760px';
const MID = '__player_film__';
let PLAYERS = [], RECENT = [];
const EPS = {};          // a card's open Season / Episode lists, by player: {data (GET .../episodes), season}; they outlive a redraw
// the keys' icons (drawn: a font without the glyph would show a box), as on a remote
const ICO = {
  power: '<path d="M12 3v9" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/><path d="M6.3 7.3a8 8 0 1 0 11.4 0" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/>',
  rew: '<path d="M11 18V6l-8.5 6 8.5 6zm.5-6 8.5 6V6l-8.5 6z"/>', ff: '<path d="M4 18l8.5-6L4 6v12zm9-12v12l8.5-6L13 6z"/>',
  back: '<path d="M15 5 8 12l7 7" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>',
  fwd: '<path d="m9 5 7 7-7 7" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>',
  play: '<path d="M8 5v14l11-7z"/>', pause: '<path d="M6 5h4v14H6zm8 0h4v14h-4z"/>', stop: '<path d="M6 6h12v12H6z"/>',
  next: '<path d="M6 18l8.5-6L6 6v12zM16 6h2v12h-2z"/>', prev: '<path d="M6 6h2v12H6zm3.5 6 8.5 6V6z"/>',
  season: '<path d="M2 18l7-6-7-6v12zm8 0 7-6-7-6v12zM19 6h2v12h-2z"/>',
  voldown: '<path d="M3 9v6h4l5 5V4L7 9H3zm13.5 3a4.5 4.5 0 0 0-2.5-4v8a4.5 4.5 0 0 0 2.5-4z"/>',
  volup: '<path d="M3 9v6h4l5 5V4L7 9H3zm13.5 3a4.5 4.5 0 0 0-2.5-4v8a4.5 4.5 0 0 0 2.5-4zM14 3.2v2.1a7 7 0 0 1 0 13.4v2.1a9 9 0 0 0 0-17.6z"/>',
  mute: '<path d="M3 9v6h4l5 5V4L7 9H3zm13.6 3 2.4-2.4-1.4-1.4-2.4 2.4-2.4-2.4-1.4 1.4 2.4 2.4-2.4 2.4 1.4 1.4 2.4-2.4 2.4 2.4 1.4-1.4z"/>',
  move: '<path d="M4 11h11.2l-4.6-4.6L12 5l7 7-7 7-1.4-1.4 4.6-4.6H4z"/>',
  list: '<path d="M3 5h2v2H3zm4 0h14v2H7zM3 11h2v2H3zm4 0h14v2H7zM3 17h2v2H3zm4 0h14v2H7z"/>'};
const ico = n => `<svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true" style="vertical-align:middle">${ICO[n]}</svg>`;
// the player's keys: lighter than the card so they read at a glance (human 21.11 "too dark"); a state is a colour
// (its TV on: green, sound off: yellow). One sheet: a key's own style (Stop's red) still wins. In the row the keys are
// touch size and grow to share the card's width; on a narrow screen the row wraps.
if(!document.getElementById('pl-key-look')){
  const css = document.createElement('style'); css.id = 'pl-key-look';
  css.textContent = '.pl-keys .dlg-btn:not(.primary){background:#2f3949;border:1px solid #46536a;color:var(--txt, #e6eaf0)}'
    + '.pl-keys .dlg-btn:not(.primary):hover{background:#3a4659}'
    + '.pl-keys [data-tv][data-on="1"]{color:var(--ok, #3ad29f)}.pl-keys [data-cmd="mute"][data-on="1"]{color:var(--on, #FFC34D)}'
    + '.dlg-btn.pl-key{min-width:0;padding:6px 9px;height:auto;line-height:1}'
    + '.pl-keys .dlg-btn.pl-key{flex:1 1 44px;min-width:44px;min-height:46px;padding:0 6px;display:inline-flex;align-items:center;justify-content:center}'
    + '.pl-keys .pl-key svg{width:24px;height:24px}.pl-keys .pl-vol{flex:0 0 auto;min-width:44px;text-align:center;font-size:15px}';
  document.head.appendChild(css);
}
const key = (attrs, icon, title, text, primary) => `<button class="dlg-btn pl-key${primary ? ' primary' : ''}" ${attrs} title="${esc(i18n(title))}" aria-label="${esc(i18n(title))}">${
  ico(icon)}${text ? ` <span style="font-size:12px">${esc(i18n(text))}</span>` : ''}</button>`;

const load = async () => {
  try { PLAYERS = (await Home.api('/api/player')).players || []; } catch(e){ PLAYERS = []; }
  return PLAYERS;
};
const loadRecent = async () => { try { RECENT = (await Home.api('/api/player/recent')).recent || []; } catch(e){ RECENT = []; } return RECENT; };
const time = s => {
  if(s == null || !isFinite(s)) return '--:--';
  s = Math.max(0, Math.floor(s));
  const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, x = String(s % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${x}` : `${m}:${x}`;
};
const playing = p => p.state && !p.state.idle;
const trackName = t => [t.lang, t.title].filter(Boolean).join(' \u00b7 ') || '#' + t.id;
const isUrl = s => /^https?:\/\//i.test(s.trim());
const epLabel = w => w && w.season != null && w.episode != null ? i18n('season {0}, episode {1}', w.season, w.episode) : '';
const LAST = 'player.last';                     // the player picked last on this screen
const lastPlayer = () => { try { return localStorage.getItem(LAST) || ''; } catch(e){ return ''; } };
const keepPlayer = id => { try { localStorage.setItem(LAST, id); } catch(e){} };

// a poster: the house fetches it (the page shows no image from elsewhere), as a blob
const posterUrls = new Map();
async function poster(img, u){
  if(!u) return;
  try {
    if(!posterUrls.has(u)){
      const r = await fetch('/api/player/poster?' + q({u}), {headers: Home.authHeaders({})});
      if(!r.ok) return;
      posterUrls.set(u, URL.createObjectURL(await r.blob()));
    }
    img.src = posterUrls.get(u); img.style.visibility = 'visible';
  } catch(e){}
}
const posters = el => el.querySelectorAll('img[data-poster]').forEach(i => poster(i, i.dataset.poster));

// one player: what it plays and its buttons, and a field for a film's address or page
function html(p, withName, noUrl){                // noUrl: Films, where the search on top takes the links
  const st = p.state || {}, on = playing(p), w = p.watching || {};
  const others = PLAYERS.filter(o => o.kind === 'media' && o.id !== p.id);      // a film on a Media player moves to another
  const dur = st.duration || w.duration || 0;        // the source's length shows before the player knows it
  const pos = st.pos == null ? (on ? 0 : null) : st.pos;
  const status = p.error ? `<span style="color:var(--bad)">${esc(i18n(p.error))}</span>` : on ? (st.buffering ? esc(i18n('loading\u2026')) : '') : esc(i18n('nothing plays'));
  const head = `<div style="display:flex;align-items:baseline;gap:8px;min-width:0">
      <b style="white-space:nowrap">${esc(withName ? p.name : i18n('Player'))}</b>
      ${withName && p.tv_name ? `<span class="bindcaption" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(p.tv_name + (p.input ? ' \u00b7 ' + p.input : ''))}</span>` : ''}
      <span class="bindcaption" style="margin-left:auto;white-space:nowrap">${status}</span></div>`;
  const film = st.film && (st.film.voices || []).length ? st.film : null;   // a Media player's film: its voices, qualities
  const qn = q => /^\d+$/.test(String(q)) ? q + 'p' : (q === 'auto' ? i18n('auto') : String(q));
  const filmPicks = film ? `<label class="bindcaption" style="display:inline-flex;gap:4px;align-items:center">${esc(i18n('Translation'))}
      <select data-pickv style="max-width:190px">${film.voices.map((v, i) => `<option value="${i + 1}"${i + 1 === film.voice ? ' selected' : ''}>${esc(v)}</option>`).join('')}</select></label>
    ${(film.qualities || []).length ? `<label class="bindcaption" style="display:inline-flex;gap:4px;align-items:center">${esc(i18n('Quality'))}
      <select data-pickq>${film.qualities.map(q => `<option value="${esc(q)}"${q === film.quality ? ' selected' : ''}>${esc(qn(q))}</option>`).join('')}</select></label>` : ''}` : '';
  const pick = type => {
    const ts = (st.tracks || []).filter(t => t.type === type);
    if(!ts.length) return '';
    if(type === 'audio' && (film || (ts.length === 1 && !ts[0].lang && !ts[0].title))) return '';   // nothing to pick, or the film's voices
    return `<label class="bindcaption" style="display:inline-flex;gap:4px;align-items:center">${esc(i18n(type === 'audio' ? 'Sound' : 'Subtitles'))}
      <select data-track="${type}" style="max-width:150px">${type === 'sub' ? `<option value="0">${esc(i18n('none'))}</option>` : ''}${
        ts.map(t => `<option value="${t.id}"${t.selected ? ' selected' : ''}>${esc(trackName(t))}</option>`).join('')}</select></label>`;
  };
  const sep = '<span style="width:1px;align-self:stretch;background:var(--line, rgba(148,163,184,.25));margin:0 2px"></span>';
  const now = on ? `
    <div class="bindcaption" style="margin-top:4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis" title="${esc(st.title || st.url || '')}"><b>${esc(st.title || st.url || '')}</b></div>
    <div style="display:flex;align-items:center;gap:8px;margin-top:2px">
      <span class="bindcaption" style="min-width:42px">${time(pos)}</span>
      <span class="pl-seekwrap" style="position:relative;flex:1;display:flex">
        <input type="range" data-seek min="0" max="${Math.max(1, Math.floor(dur))}" value="${Math.floor(pos || 0)}" style="width:100%"${dur ? '' : ' disabled'}>
        <span class="pl-tip bindcaption" style="position:absolute;bottom:100%;transform:translateX(-50%);padding:1px 6px;border-radius:4px;background:var(--bg2, #1f2633);pointer-events:none;display:none"></span></span>
      <span class="bindcaption" style="min-width:42px;text-align:right">${dur ? time(dur) : '--:--'}</span></div>` : '';
  const keys = on ? `
      ${key('data-cmd="seek" data-by="-60"', 'rew', '1 min back')}${key('data-cmd="seek" data-by="-10"', 'back', '10 s back')}
      ${key('data-cmd="pause"', st.pause ? 'play' : 'pause', st.pause ? 'Go on' : 'Pause', '', true)}
      ${key('data-cmd="seek" data-by="10"', 'fwd', '10 s on')}${key('data-cmd="seek" data-by="60"', 'ff', '1 min on')}
      ${key('data-cmd="stop" style="color:var(--bad)"', 'stop', 'Stop')}
      ${w.episode != null ? key('data-step="prev"', 'prev', 'Previous episode') + key('data-step="next"', 'next', 'Next episode')
        + key('data-step="season"', 'season', 'Next season') : ''}${sep}` : '';
  const ep = EPS[p.id], epd = on && w.episode != null && ep ? ep.data : null;   // the lists: the seasons, that season's episodes
  // a series: its place with a key that opens the Season / Episode lists (a row of its own: the keys' row stays one line)
  const epRow = !(on && w.episode != null) ? '' : `<div class="pl-eps" style="display:flex;flex-wrap:wrap;gap:8px;margin-top:6px;align-items:center">
      <button class="dlg-btn pl-key" data-eps title="${esc(i18n('Choose an episode'))}" aria-label="${esc(i18n('Choose an episode'))}"${epd ? ' data-on="1"' : ''}>${ico('list')} <span style="font-size:13px">${esc(epLabel(w))}</span></button>
      ${!epd ? '' : `<label class="bindcaption" style="display:inline-flex;gap:4px;align-items:center">${esc(i18n('Season'))}
        <select data-eps-season>${epd.seasons.map(([s]) => `<option value="${s}"${s == ep.season ? ' selected' : ''}>${esc(i18n('Season {0}', s))}</option>`).join('')}</select></label>
      <label class="bindcaption" style="display:inline-flex;gap:4px;align-items:center">${esc(i18n('Episode'))}
        <select data-eps-ep>${ep.season == w.season ? '' : '<option value="" selected>\u2014</option>'}${((epd.seasons.find(([s]) => s == ep.season) || [0, []])[1]).map(e =>
          `<option value="${e}"${ep.season == w.season && e == w.episode ? ' selected' : ''}>${esc(i18n('Episode {0}', e))}</option>`).join('')}</select></label>`}</div>`;
  // its TV's power: first in the row of keys, green while the TV is on; shown even when the player does not answer
  const tvKey = p.tv ? key(`data-tv="${p.tv_on ? 0 : 1}" data-on="${p.tv_on ? 1 : 0}"`, 'power', p.tv_on ? 'TV off' : 'TV on') : '';
  const sound = p.error && !on ? '' : `
      ${key('data-cmd="volume" data-by="-5"', 'voldown', 'Volume down')}
      <span class="bindcaption pl-vol">${st.volume == null ? '?' : Math.round(st.volume)}%</span>
      ${key('data-cmd="volume" data-by="5"', 'volup', 'Volume up')}
      ${key(`data-cmd="mute" data-on="${st.mute ? 1 : 0}"`, st.mute ? 'volup' : 'mute', st.mute ? 'Sound on' : 'Mute')}`;
  const vol = !tvKey && !sound ? '' : `<div class="pl-keys" style="display:flex;flex-wrap:wrap;gap:6px;margin-top:8px;align-items:center">${tvKey}${keys}${sound}</div>
    ${on && (filmPicks || pick('audio') || pick('sub') || (p.kind === 'media' && others.length)) ? `<div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:6px;align-items:center">
      ${filmPicks}${pick('audio')}${pick('sub')}
      ${p.kind === 'media' && others.length ? `<span style="display:inline-flex;gap:4px;align-items:center;margin-left:auto">
        <select data-move-to style="max-width:170px">${others.map(o => `<option value="${esc(o.id)}">${esc(o.tv_name ? `${o.tv_name} (${o.name})` : o.name)}</option>`).join('')}</select>
        ${key('data-move', 'move', 'Move to')}</span>` : ''}</div>` : ''}${epRow}`;
  const url = `<div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:10px">
      <input data-url type="url" placeholder="${esc(i18n('a film or its page on a site: https://\u2026'))}" style="flex:1;min-width:180px" autocapitalize="off" data-autosave>
      <button class="dlg-btn${on ? '' : ' primary'}" data-play>${esc(i18n('Open'))}</button></div>${p.tv_name && !withName
      ? `<div class="bindcaption">${esc(i18n('The TV comes on and switches to {0} by itself.', p.input || i18n('its input')))}</div>` : ''}`;
  return `<div class="pl-one" data-pid="${esc(p.id)}">${head}${now}${vol}${noUrl ? '' : url}</div>`;
}

// the buttons of the players drawn in el; redraw() after each answer
function wire(el, redraw){
  el.querySelectorAll('.pl-one').forEach(one => {
    const pid = one.dataset.pid, path = '/api/player/' + encodeURIComponent(pid);
    const go = async (fn, b) => {
      if(b) b.disabled = true;
      try { const p = await fn(); PLAYERS = PLAYERS.map(x => x.id === p.id ? p : x); redraw(); if(p.tv_note) Home.toast(i18n(p.tv_note)); }
      catch(e){ Home.toast(i18n(e.message || String(e))); await load(); redraw(); }
    };
    one.querySelectorAll('[data-cmd]').forEach(b => b.onclick = () => go(() => send(path + '/cmd', {cmd: b.dataset.cmd,
      ...(b.dataset.by ? {by: Number(b.dataset.by)} : {})}), b));
    one.querySelectorAll('[data-tv]').forEach(b => b.onclick = () => go(() => send(path + '/tv', {on: b.dataset.tv === '1'}), b));   // its TV on / off
    one.querySelectorAll('[data-step]').forEach(b => b.onclick = () => go(() => send(path + '/next', {step: b.dataset.step}), b));   // a series: the episode before / after, the next season
    one.querySelectorAll('[data-eps]').forEach(b => b.onclick = async () => {        // any episode: the Season / Episode lists, open or closed
      if(EPS[pid]){ delete EPS[pid]; redraw(); return; }
      b.disabled = true;
      try { const d = await Home.api(path + '/episodes'); EPS[pid] = {data: d, season: d.season}; }
      catch(e){ Home.toast(i18n(e.message || String(e))); }
      redraw();
    });
    const es = one.querySelector('[data-eps-season]');
    if(es) es.onchange = () => { EPS[pid].season = Number(es.value); redraw(); };
    const ee = one.querySelector('[data-eps-ep]');
    if(ee) ee.onchange = () => { if(ee.value === '') return;
      const season = EPS[pid].season; delete EPS[pid];
      go(() => send(path + '/next', {step: 'pick', season, episode: Number(ee.value)}), ee); };
    const mv = one.querySelector('[data-move]');                  // a Media player's film goes on on another one
    if(mv) mv.onclick = async () => {
      const to = one.querySelector('[data-move-to]').value;
      mv.disabled = true;
      try {
        const r = await send(`/api/media/${encodeURIComponent(pid)}/move`, {to});
        Home.toast(i18n('Moved to {0}: {1}', r.screen_name, r.title || ''));
      } catch(e){ Home.toast(i18n(e.message || String(e))); }
      await load(); redraw();
    };
    const seek = one.querySelector('[data-seek]');
    if(seek){
      const tip = one.querySelector('.pl-tip');      // the time under the pointer
      const at = e => { const r = seek.getBoundingClientRect(); return [Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), r]; };
      seek.onmousemove = e => {
        if(!tip || seek.disabled) return;
        const [f, r] = at(e);
        tip.textContent = time(f * Number(seek.max)); tip.style.left = (f * r.width) + 'px'; tip.style.display = 'block';
      };
      seek.onmouseleave = () => { if(tip) tip.style.display = 'none'; };
      seek.oninput = () => { seek.dataset.moving = '1'; if(tip){ tip.textContent = time(Number(seek.value)); } };
      seek.onchange = () => go(() => send(path + '/cmd', {cmd: 'seek', to: Number(seek.value)}));
    }
    one.querySelectorAll('[data-track]').forEach(s => s.onchange = () => go(() => send(path + '/cmd', {cmd: s.dataset.track, id: Number(s.value)})));
    const pv = one.querySelector('[data-pickv]'), pq = one.querySelector('[data-pickq]');     // the film from the same second
    if(pv) pv.onchange = () => go(() => send(path + '/cmd', {cmd: 'pick', voice: Number(pv.value)}));
    if(pq) pq.onchange = () => go(() => send(path + '/cmd', {cmd: 'pick', quality: pq.value}));
    const url = one.querySelector('[data-url]'), open = one.querySelector('[data-play]');
    const start = async () => {
      const u = url.value.trim();
      if(!isUrl(u)){ Home.toast(i18n('Give an address that starts with http:// or https://')); return; }
      open.disabled = true;
      try { const r = await send('/api/player/resolve', {url: u}); url.value = ''; film(r, {player: pid}); }
      catch(e){ Home.toast(i18n(e.message || String(e))); }
      open.disabled = false;
    };
    if(!url || !open) return;                         // Films: no field of its own
    open.onclick = start;
    url.onkeydown = e => { if(e.key === 'Enter') start(); };
  });
}

// keeps el current while it is on screen: the players' state every 2 s (not while a field there is in use)
function follow(el, draw, every){
  const t = setInterval(async () => {
    if(!el.isConnected){ clearInterval(t); return; }
    const a = document.activeElement;
    if(el.contains(a) && (a.matches('input[type=url],input[type=search],select,textarea') || a.dataset.moving)) return;
    await load();
    if(el.isConnected) draw();
  }, every || 2000);
}

// ---- a film's window: what it has, the choice, the player, Watch / Continue ----
async function film(r, opts){
  opts = opts || {};
  let info = r.info || {}, tr = opts.translation || '', season = opts.season, episode = opts.episode, quality = opts.quality || '';
  let sub = opts.sub || '';
  const src = r.source, id = r.id;
  if(!PLAYERS.length) await load();
  const draw = () => {
    const trs = info.translations || [], seasons = info.seasons || [], qs = info.qualities || [];
    if(trs.length && !trs.some(t => String(t.id) === String(tr))) tr = String(trs[0].id);
    if(seasons.length){
      if(!seasons.some(s => s.n == season)) season = seasons[0].n;
      const eps = (seasons.find(s => s.n == season) || {}).episodes || [];
      if(!eps.some(e => e.n == episode)) episode = eps.length ? eps[0].n : null;
    } else { season = null; episode = null; }
    if(qs.length && !qs.includes(quality)) quality = qs[0];
    const subs = info.subtitles || [];                       // a source that names them: picked here, on at the start
    if(sub && !subs.some(x => String(x.id) === String(sub))) sub = '';
    const rec = RECENT.find(x => x.source === src && String(x.id) === String(id) && (season == null || (x.season == season && x.episode == episode)));
    const cur = opts.player || lastPlayer();
    const sel = (name, label, items, val) => items.length ? `<label class="bindcaption" style="display:flex;flex-direction:column;gap:2px;min-width:120px">${esc(i18n(label))}
        <select data-pick="${name}">${items.map(([v, t]) => `<option value="${esc(v)}"${String(v) === String(val) ? ' selected' : ''}>${esc(t)}</option>`).join('')}</select></label>` : '';
    const eps = (seasons.find(s => s.n == season) || {}).episodes || [];
    Home.openModal(`
      <div class="head"><button class="closebtn" onclick="Home.closeModal()">\u00d7</button>
        <h2>${esc(info.title || id)}${info.year ? ` <span class="bindcaption">(${esc(info.year)})</span>` : ''}</h2>
        <div class="sub">${esc(i18n(r.source_name || src))}</div></div>
      <div class="body"><section>
        <div style="display:flex;gap:12px;align-items:flex-start;flex-wrap:wrap">
          ${info.poster ? `<img data-poster="${esc(info.poster)}" alt="" style="width:120px;border-radius:8px;visibility:hidden">` : ''}
          <div class="bindcaption" style="flex:1;min-width:180px;white-space:pre-line">${esc(info.description || '')}</div></div>
        <div style="display:flex;flex-wrap:wrap;gap:10px;margin-top:10px">
          ${sel('tr', 'Translation', trs.map(t => [t.id, t.name || t.id]), tr)}
          ${sel('season', 'Season', seasons.map(s => [s.n, i18n('Season {0}', s.n)]), season)}
          ${sel('episode', 'Episode', eps.map(e => [e.n, e.title ? `${e.n}. ${e.title}` : i18n('Episode {0}', e.n)]), episode)}
          ${sel('quality', 'Quality', qs.map(x => [x, x]), quality)}
          ${subs.length ? sel('sub', 'Subtitles', [['', i18n('none')], ...subs.map(x => [x.id, x.name || x.id])], sub) : ''}
          ${PLAYERS.length ? sel('player', 'Watch on', PLAYERS.map(p => [p.id, p.tv_name ? `${p.tv_name} (${p.name})` : p.name]), cur || PLAYERS[0].id)
            : `<div class="bindcaption" style="color:var(--bad)">${esc(i18n('No players yet: Settings -> Computers and servers, a computer at a TV -> Player (mpv) -> Install.'))}</div>`}
        </div>
        <div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:12px">
          ${rec && rec.pos > 60 ? `<button class="dlg-btn primary" data-watch="${Math.floor(rec.pos)}">${esc(i18n('Continue from {0}', time(rec.pos)))}</button>` : ''}
          <button class="dlg-btn${rec && rec.pos > 60 ? '' : ' primary'}" data-watch="0"${PLAYERS.length ? '' : ' disabled'}>${esc(i18n(rec && rec.pos > 60 ? 'From the start' : 'Watch'))}</button>
        </div><div class="bindcaption" data-out></div>
      </section></div>`, MID);
    const box = document.getElementById('md');
    posters(box);
    box.querySelectorAll('[data-pick]').forEach(s => s.onchange = async () => {
      const k = s.dataset.pick;
      if(k === 'tr'){
        tr = s.value;
        try { info = (await Home.api('/api/player/info?' + q({source: src, id, translation: tr}))).info || info; } catch(e){ Home.toast(i18n(e.message || String(e))); }
      } else if(k === 'season'){ season = Number(s.value); episode = null; }
      else if(k === 'episode') episode = Number(s.value);
      else if(k === 'quality') quality = s.value;
      else if(k === 'sub') sub = s.value;
      else if(k === 'player'){ opts.player = s.value; keepPlayer(s.value); }
      draw();
    });
    box.querySelectorAll('[data-watch]').forEach(b => b.onclick = async () => {
      const pid = (box.querySelector('[data-pick=player]') || {}).value;
      if(!pid) return;
      keepPlayer(pid);
      const out = box.querySelector('[data-out]');
      box.querySelectorAll('[data-watch]').forEach(x => { x.disabled = true; });
      out.textContent = i18n('Turning on\u2026');
      try {
        const p = await send(`/api/player/${encodeURIComponent(pid)}/watch`, {source: src, id: String(id), translation: tr || null, season, episode,
          quality: quality || null, start: Number(b.dataset.watch) || null, title: info.title || '', poster: info.poster || '',
          sub: sub || null});
        PLAYERS = PLAYERS.map(x => x.id === p.id ? p : x);
        if(p.tv_note) Home.toast(i18n(p.tv_note));
        Home.closeModal();
        Home.toast(i18n('Playing on {0}', p.tv_name || p.name));
        loadRecent();
      } catch(e){ out.textContent = i18n(e.message || String(e)); box.querySelectorAll('[data-watch]').forEach(x => { x.disabled = false; }); }
    });
  };
  if(!RECENT.length) await loadRecent();
  draw();
}

const openRecent = async x => {
  try {
    const r = await Home.api('/api/player/info?' + q({source: x.source, id: x.id, translation: x.translation || ''}));
    film(r, {translation: x.translation, season: x.season, episode: x.episode, quality: x.quality, sub: x.sub});
  } catch(e){ Home.toast(i18n(e.message || String(e))); }
};

// ---- the Films tab ----
let lastQuery = '', lastResults = null;
function tab(box){
  box.innerHTML = `<div style="max-width:1100px;margin:0 auto;padding:8px">
    <form data-find style="display:flex;gap:8px;flex-wrap:wrap">
      <input type="search" data-q value="${esc(lastQuery)}" placeholder="${esc(i18n('A film\'s name, or its page pasted from a site'))}" style="flex:1;min-width:200px" autocapitalize="off" enterkeyhint="search">
      <button class="dlg-btn primary" type="submit">${esc(i18n('Find'))}</button></form>
    <div data-out class="bindcaption" style="margin-top:6px"></div>
    <div data-res></div><div data-recent></div><div data-now></div></div>`;
  const out = box.querySelector('[data-out]'), res = box.querySelector('[data-res]');
  const drawRes = r => {
    lastResults = r;
    const errs = Object.entries(r.errors || {}).map(([s, e]) => `${s}: ${i18n(e)}`);
    out.innerHTML = errs.length ? `<span style="color:var(--bad)">${esc(errs.join('; '))}</span>` : '';
    res.innerHTML = r.searched && !r.searched.length ? `<div class="bindcaption" style="margin-top:10px;color:var(--bad)">${esc(i18n('Nowhere to search: no film site is connected. Give Files the folders of a NAS in Settings -> TVs -> Players, or ask whoever set up the house to add a site.'))}</div>`
      : r.results.length ? `<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(140px,1fr));gap:10px;margin-top:10px">${
      r.results.map((x, i) => `<button class="dlg-btn" data-item="${i}" title="${esc([x.title, x.year, x.note].filter(Boolean).join(' \u00b7 '))}" style="display:flex;flex-direction:column;align-items:stretch;text-align:left;padding:6px;height:auto;min-width:0;overflow:hidden;white-space:normal">
        ${x.poster ? `<img data-poster="${esc(x.poster)}" alt="" style="width:100%;aspect-ratio:2/3;object-fit:cover;border-radius:6px;visibility:hidden">` : ''}
        <b style="margin-top:4px;white-space:normal;overflow-wrap:anywhere;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden">${esc(x.title)}</b>
        <span class="bindcaption" style="display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc([x.year, x.note, i18n(x.source_name || x.source)].filter(Boolean).join(' \u00b7 '))}</span></button>`).join('')}</div>`
      : `<div class="bindcaption" style="margin-top:10px">${esc(i18n('Nothing found.'))}</div>`;
    posters(res);
    res.querySelectorAll('[data-item]').forEach(b => b.onclick = async () => {
      const x = r.results[Number(b.dataset.item)];
      b.disabled = true;
      try { film(await Home.api('/api/player/info?' + q({source: x.source, id: x.id}))); } catch(e){ Home.toast(i18n(e.message || String(e))); }
      b.disabled = false;
    });
  };
  box.querySelector('[data-find]').onsubmit = async ev => {
    ev.preventDefault();
    const v = box.querySelector('[data-q]').value.trim();
    if(!v) return;
    lastQuery = v;
    out.textContent = i18n('Looking\u2026');
    try {
      if(isUrl(v)){ out.textContent = ''; film(await send('/api/player/resolve', {url: v})); }
      else drawRes(await Home.api('/api/player/search?' + q({q: v})));
    } catch(e){ out.innerHTML = `<span style="color:var(--bad)">${esc(i18n(e.message || String(e)))}</span>`; }
  };
  if(lastResults) drawRes(lastResults);
  const drawRecent = async () => {
    await loadRecent();
    const el = box.querySelector('[data-recent]');
    if(!el) return;
    el.innerHTML = RECENT.length ? `<h3 style="margin:16px 0 6px">${esc(i18n('Continue'))}</h3><div style="display:flex;gap:8px;overflow-x:auto;padding-bottom:4px">${
      RECENT.slice(0, 12).map((x, i) => `<div style="position:relative;flex:0 0 auto"><button class="dlg-btn" data-rec="${i}" style="max-width:220px;text-align:left;height:auto;padding:6px 26px 6px 10px">
        <b>${esc(x.title || x.id)}</b><br><span class="bindcaption">${esc([epLabel(x), x.pos ? time(x.pos) + (x.duration ? ' / ' + time(x.duration) : '') : ''].filter(Boolean).join(' \u00b7 '))}</span>
        ${x.duration ? `<div style="height:3px;background:var(--line, rgba(148,163,184,.25));border-radius:2px;margin-top:4px"><div style="height:3px;width:${Math.min(100, Math.round(100 * (x.pos || 0) / x.duration))}%;background:var(--accent, #f5b942);border-radius:2px"></div></div>` : ''}
      </button><button class="dlg-btn" data-unrec="${i}" title="${esc(i18n('Take it off Continue'))}" aria-label="${esc(i18n('Take it off Continue'))}"
        style="position:absolute;top:2px;right:2px;min-width:0;width:22px;height:22px;padding:0;line-height:1">\u00d7</button></div>`).join('')}</div>` : '';
    el.querySelectorAll('[data-rec]').forEach(b => b.onclick = () => openRecent(RECENT[Number(b.dataset.rec)]));
    el.querySelectorAll('[data-unrec]').forEach(b => b.onclick = async () => {
      const x = RECENT[Number(b.dataset.unrec)];
      try { await Home.api('/api/player/recent?' + q({source: x.source, id: x.id}), {method: 'DELETE'}); } catch(e){ Home.toast(i18n(e.message || String(e))); }
      drawRecent();
    });
  };
  const now = box.querySelector('[data-now]');
  const drawNow = () => {
    now.innerHTML = PLAYERS.length ? `<h3 style="margin:16px 0 6px">${esc(i18n('Players'))}</h3>` + PLAYERS.map(p => `<section style="${CARD}">${html(p, true, true)}</section>`).join('') : '';
    wire(now, drawNow);
  };
  drawRecent();
  load().then(drawNow);
  follow(now, drawNow, 3000);
}

// ---- Settings -> TVs -> Players: every player, the sources, the folders of Files ----
async function settingsPage(box){
  box.innerHTML = `<div class="bindcaption">${esc(i18n('Loading\u2026'))}</div>`;
  await load();
  let srcs = {sources: [], folders: []};
  try { srcs = await Home.api('/api/player/sources'); } catch(e){}
  const draw = () => {
    const players = PLAYERS.length ? PLAYERS.map(p => `<section style="${CARD}">${html(p, true)}</section>`).join('')
      : `<div class="bindcaption">${esc(i18n('No players yet: Settings -> Computers and servers, a computer at a TV -> Player (mpv) -> Install.'))}</div>`;
    box.innerHTML = `<div data-players>${players}</div>
      <h3 style="margin:18px 0 6px">${esc(i18n('Sources'))}</h3>
      ${srcs.sources.map(s => `<div class="row"><span class="rlabel"><b>${esc(i18n(s.name))}</b>${s.own ? ` <span class="bindcaption">(${esc(i18n('the house\'s own'))})</span>` : ''}</span>
        <span class="rval bindcaption">${s.error ? `<span style="color:var(--bad)">${esc(s.error)}</span>` : esc([s.search ? i18n('search') : '', s.match ? i18n('pasted pages') : ''].filter(Boolean).join(', '))}</span></div>`).join('')}
      <details style="margin-top:6px"><summary class="bindcaption">${esc(i18n('Advanced'))}</summary>
        <div class="bindcaption">${esc(i18n('The house\'s own sources are plugin-data/player/sources/<name>.py (see the plug-in README); then Files and Link.'))}</div></details>
      <h3 style="margin:18px 0 6px">${esc(i18n('Folders of Files'))}</h3>
      <div class="bindcaption">${esc(i18n('Web listings of a NAS, one per line (their sub-folders too): http://192.0.2.5/films/'))}</div>
      <textarea data-folders rows="3" style="width:100%;margin-top:4px" autocapitalize="off">${esc((srcs.folders || []).join('\n'))}</textarea>
      <button class="dlg-btn" data-save-folders style="margin-top:6px">${esc(i18n('Save'))}</button>`;
    wire(box.querySelector('[data-players]'), draw);
    box.querySelector('[data-save-folders]').onclick = async () => {
      try {
        const r = await send('/api/player/folders', {folders: box.querySelector('[data-folders]').value.split('\n').map(s => s.trim()).filter(Boolean)}, 'PUT');
        srcs.folders = r.folders; Home.toast(i18n('Saved'));
      } catch(e){ Home.toast(i18n(e.message || String(e))); }
    };
  };
  draw();
  const pl = box.querySelector('[data-players]');
  follow(pl, () => { pl.innerHTML = PLAYERS.length ? PLAYERS.map(p => `<section style="${CARD}">${html(p, true)}</section>`).join('') : pl.innerHTML; wire(pl, () => {}); });
}

// a Media player's screen has the media plug-in's section in its TV's window (one section per screen, not two)
const mediaOwns = p => p.kind === 'media' && window.HomeMedia && window.HomeMedia.has();
const ofTv = id => PLAYERS.filter(p => p.tv === id && !mediaOwns(p));

HomePlugins.register({
  onReload: [load],
  tabs: [{id: 'films', label: i18n('Films'), render: tab, hidden: true}],      // opened by the header's Films button
  header: [{slot: 'brand', render: box => {                                    // right of the logo: the Films tab
    const b = document.createElement('button');
    b.className = 'dlg-btn'; b.dataset.films = '1'; b.title = i18n('Films'); b.setAttribute('aria-label', i18n('Films'));
    b.innerHTML = `<span class="ico">${Home.icon('play', 18)}</span><span class="btn-text">${esc(i18n('Films'))}</span>`;
    b.onclick = () => Home.openTab('p:films');
    box.append(b);
  }}],
  cards: [(card, d) => {                       // a line on the TV's card while its player plays
    const p = ofTv(d.id).find(playing);
    if(!p || card.querySelector('.pl-card')) return;
    const line = Home.el('div', 'bindcaption pl-card', `${Home.icon('play', 14)} ${esc(p.state.title || i18n('a film'))}`);
    line.style.cssText = 'margin-top:4px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap';
    card.append(line);
  }],
  modalSections: [{
    match: d => ofTv(d.id).length > 0,
    html: d => `<div class="pl-box">${ofTv(d.id).map(p => html(p, ofTv(d.id).length > 1)).join('')}</div>`,
    wire(box, d){
      const el = box.querySelector('.pl-box') || box;
      const draw = () => { el.innerHTML = ofTv(d.id).map(p => html(p, ofTv(d.id).length > 1)).join(''); wire(el, draw); };
      wire(el, draw);
      follow(el, draw);
    },
  }],
  settings: [{subject: 'tv', title: 'Players', needs: ['GET /api/player'], render: settingsPage}],
  help: [
    {id: 'player.open', screen: 'tabs', sel: '[data-films]', title: 'Films', text: 'Opens Films: search, a pasted page of a site, Continue and the players.'},
    {id: 'player.find', screen: 'tab:p:films', sel: '[data-find] [data-q]', title: 'Find a film', text: 'A name searches every source; a page address pasted from a site opens that film (the source of that site takes it apart).'},
    {id: 'player.url', screen: 'device', sel: '.pl-one [data-url]', title: 'Film address', text: 'A film\'s own address or its page on a site: the house finds the stream and opens the film\'s window.'},
    {id: 'player.next', screen: 'device', sel: '.pl-one [data-next]', title: 'Next episode', text: 'The next episode of the series this player shows (it also starts by itself when one ends).'},
  ],
});
})();
