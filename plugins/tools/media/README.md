# media - the role Media player: mpv with a touch menu on a computer at a TV

A **Media player** is a computer of the house (plug-in `computers`) with the role **Media player** installed from its card
(Settings -> Devices -> Computers and servers -> the computer -> Media player -> Install). Every computer at a TV can have
one; the Servers tab lists where it is. Not in a WSL. This plug-in only serves the files the installer fetches
(`GET /plugins/media/host.tar.gz`, open, no key) and makes the role show while the plug-in player is off; the plug-in
player drives it (Films -> Watch on, a TV's window) like a plain player.

**What Install does there** (`helper/roles/media-install.sh`, as root through the helper): mpv, python3-venv, mpv-mpris
(the desktop's play / pause keys reach mpv only through MPRIS) and wireplumber (`wpctl`: the volume and mute of the card
and of `ctl.py` are the computer's own, the one the touchmouse's keys set) when missing (apt), the files below in `/opt/yashome-media`, a venv there with curl_cffi (pinned; without it the proxy uses
plain urllib), the user units `yashome-media` and `yashome-media-proxy` enabled for the user the house logs in as (that
user has to be logged in on the screen). Remove (`media-remove.sh`) takes the units and the folder away; mpv stays.

**The touchmouse comes along**: when the plug-in `touchmouse` is on and the computer has no touchmouse receiver yet, the
same run installs it too (`touchmouse-install.sh` after this one: the helper's `ROLE_THEN`, asked by the house with
`"then": true`). It stays a role of its own: Remove of the media player leaves it.

**On the screen**: mpv full screen with no frame; its controls (OSC) show only while the pointer moves and go 3 s
after the last move, wherever the pointer rests (media-menu.lua switches the OSC between auto and never); the arrows
seek 10 s, up / down a minute, like the card's keys (the menu's own keys win while it is open). The mouse (the
touchmouse): a click on the picture pauses / goes on, a double click does nothing (never leaves full screen), the wheel
seeks 10 s, a right click opens the menu; the OSC's own buttons work while it is shown.

| file (`host/`) | what |
|---|---|
| `yashome-media.service` | mpv `--idle` with its IPC socket in `$XDG_RUNTIME_DIR/yashome-media/` and `--script` media-menu.lua |
| `media-menu.lua` | the menu (below) |
| `media-proxy.py`, `yashome-media-proxy.service` | the local HLS proxy, 127.0.0.1:8767 only |
| (from the player plug-in) `ctl.py` | the player's commands; in `/opt/yashome-media` it uses this socket and knows `proxy` and `menu` |
| (made at download) `labels.json`, `proxy.port` | the menu's words in the house's language (`assets/menu.i18n.json`: its own list, not the dashboard's), the proxy's port |

## The house's handler of a link (on the house's computer)

A guest key and a limited family phone read and use these routes too (GUEST_READ, GUEST_USE: as the plug-in player).
The Yash! app shares a link here (Share -> Yash!) and has a Media screen of its own (family app README).

One place takes every link for the Media players: the window of a TV whose computer is one (Media: a link, the screen
when that TV has more than one, where to start, Play; Pause / Stop; Lately with Continue), the phone's share and anything
else through the API. The house takes the address apart
with the player plug-in's sources (the house's own `plugin-data/player/sources/*.py` first, then Files and Link; this
plug-in loads them itself when the plug-in player is off) and sends the screen a ready play: the stream, its headers and
subtitles, the proxy when the source says so, and the menu of every voice and quality. The screen's TV is switched on and
onto its input first (the computer's card says which). A film sent before goes on from its place with its voice and
quality (Continue: the house asks a playing screen where it is every 10 s); else the voice asked, the source's last pick
by name (Yarotsky stays Yarotsky from film to film), or its first; the quality asked, the last, or the source's default;
a series from its first episode. Kept in `plugin-state/media/state.json`.

A series goes on by itself: an episode seen to 90% that ends starts the next one. 150 s before an episode's end
(`PREFETCH_S`) the house makes the next one ready - its stream asked of the source then, and its start loaded into the
screen's proxy (ctl.py `warm {url, headers}`: the playlist and its first segment, the proxy fetches the next 30 itself),
so the next episode starts at once instead of waiting for the site; a ready play older than 15 min, or another episode
asked, is asked of the source as before.

- `GET /api/media` - `{screens: [{id, name, host, tv, tv_name, now, state, error}], recent: [...]}`; `state` is ctl.py's
  (title, pos, duration, pause, volume, mute; asked at most every 2 s) (host: the Yash! app opens
  the touchmouse receiver of that computer)
- `POST /api/media/open {url, screen?, start?, translation?, quality?}` - played at once; `screen` an id or a name,
  omitted when there is one screen (400 naming them otherwise); `translation` an id or part of a name; `start` seconds.
  Out: `{screen, screen_name, title, translation_name, quality, start, tv_note, state}`
- `POST /api/media/{screen}/move {to}` - the film the house sent there goes on on screen `to` (an id or a name): the
  same film, voice and quality from its place now; the first screen stops once the other one took it
- `POST /api/media/{screen}/cmd {cmd, ...}` - `pause` / `mute` `{on?}`, `seek {by | to}`, `volume {by | level}`, `stop`,
  `status`

**A film that waits for its site.** The house asks each playing screen every 5 s. When mpv waits for its cache and the
place does not move on for 25 s, the TV's screen (ctl.py `note`, renewed every poll while it waits) and the TV's window
(`now.problem {why, doing}` in `GET /api/media`) say why, from what the proxy saw in the last minute: the server, its
KB/s against the KB/s the film needs, how many servers the proxy tried, or that it does not answer. Then, one step every
45 s: a quality one step lower (once, when the site gives anything at all); the same film on another source of the house
(each source's search by the title, the same name, the year when both know it; the voice kept by name) from the same
second; else "no other source of the house has it". Moving on again clears it. The words are in `assets/menu.i18n.json`.

## The menu (media-menu.lua)

Made for the touchmouse (its keys reach the screen as keys and clicks): **Enter**, **Menu** or a **right click** (two
fingers) opens it; up / down, the wheel or the pointer move (the line under the pointer lights up); Enter, right or a
click picks; Back, Esc, left, a right click or a click beside it closes; it closes by itself after 25 s. Top: Voice and
Quality (a film sent with its menu), Subtitles (when the file has any), Pause / Play, Stop (the film off the screen: also while it waits for its site), Close. Another voice or quality
opens the stream again at the same second, pause kept; subtitles change at once. A file without a menu: its own sound
tracks and subtitles. While the menu is closed the arrows seek as mpv's own keys do; Enter and a right click open it
instead of mpv's next file and pause.

## The proxy (media-proxy.py)

`GET /p/<headers>/<scheme>/<host>/<path>`: `<headers>` is base64url JSON `{name: value}` (a site's Referer, Origin) sent
with every request of that stream. Playlists are rewritten so that every address in them comes here too. Some streaming
sites' servers drop connections or hang and redirect each request to another one: the proxy retries with short timeouts
(each try a fresh redirect; connect + TLS given 2 s: a film CDN leaves about half its new connections hanging 15-20 s),
hedges (a fetch with no answer in 6 s gets a second one beside it, the first good answer wins), remembers the server that
answered and fetches a playlist's next 30 segments ahead (3 min of film, 6 at a time, cache 600 MB); mpv itself reads
600 s / 1500 MiB ahead (ctl.py READAHEAD) and goes on after a stall only with 5 s ready. `GET /stats`: the last minute -
`{rate, need, host, ok, fails, hosts}` (bytes/s the site gave, bytes/s the film plays from its segments' sizes and
lengths, the server asked last, good answers, failed tries, the servers asked); ctl.py's status carries it as `net` while
mpv waits for its cache. ctl.py
`play {proxy: true}` sends the address and the subtitle files through it (a source says so with `"proxy": true`, plug-in
player README: such a film plays only on a Media player).

Films (plug-in player) sends a film to a Media player through `_launch` too, so its place, Continue and Move to apply;
the subtitles picked there (`sub`, a source's subtitles id or name) are on from the start (the menu's `sub`).

## ctl.py play with a menu

`play {url, menu: {title?, voice, quality, voices: [{title, qualities, urls: {quality: url}, subs: [{title, lang, url}]}]}}`:
mpv gets the menu (every address proxied when the play is) as `script-message media-load`; media-menu.lua opens the voice
and quality picked from `start`, adds that voice's subtitle files, and the menu switches among the rest. At most 12
voices, 8 qualities and 10 subtitle files a voice; the helper checks the same.
