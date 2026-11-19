# media - the role Media player: mpv with a touch menu on a computer at a TV

A **Media player** is a computer of the house (plug-in `computers`) with the role **Media player** installed from its card
(Settings -> Devices -> Computers and servers -> the computer -> Media player -> Install). Every computer at a TV can have
one; the Servers tab lists where it is. Not in a WSL. This plug-in only serves the files the installer fetches
(`GET /plugins/media/host.tar.gz`, open, no key) and makes the role show while the plug-in player is off; the plug-in
player drives it (Films -> Watch on, a TV's window) like a plain player.

**What Install does there** (`helper/roles/media-install.sh`, as root through the helper): mpv and python3-venv when
missing (apt), the files below in `/opt/yashome-media`, a venv there with curl_cffi (pinned; without it the proxy uses
plain urllib), the user units `yashome-media` and `yashome-media-proxy` enabled for the user the house logs in as (that
user has to be logged in on the screen). Remove (`media-remove.sh`) takes the units and the folder away; mpv stays.

| file (`host/`) | what |
|---|---|
| `yashome-media.service` | mpv `--idle` with its IPC socket in `$XDG_RUNTIME_DIR/yashome-media/` and `--script` media-menu.lua |
| `media-menu.lua` | the menu (below) |
| `media-proxy.py`, `yashome-media-proxy.service` | the local HLS proxy, 127.0.0.1:8767 only |
| (from the player plug-in) `ctl.py` | the player's commands; in `/opt/yashome-media` it uses this socket and knows `proxy` and `menu` |
| (made at download) `labels.json`, `proxy.port` | the menu's words in the house's language (i18n.json), the proxy's port |

## The menu (media-menu.lua)

Made for the touchmouse (its keys reach the screen as keys and clicks): **Enter**, **Menu** or a **right click** (two
fingers) opens it; up / down, the wheel or the pointer move (the line under the pointer lights up); Enter, right or a
click picks; Back, Esc, left, a right click or a click beside it closes; it closes by itself after 25 s. Top: Voice and
Quality (a film sent with its menu), Subtitles (when the file has any), Pause / Play, Close. Another voice or quality
opens the stream again at the same second, pause kept; subtitles change at once. A file without a menu: its own sound
tracks and subtitles. While the menu is closed the arrows seek as mpv's own keys do; Enter and a right click open it
instead of mpv's next file and pause.

## The proxy (media-proxy.py)

`GET /p/<headers>/<scheme>/<host>/<path>`: `<headers>` is base64url JSON `{name: value}` (a site's Referer, Origin) sent
with every request of that stream. Playlists are rewritten so that every address in them comes here too. Some streaming
sites' servers drop connections or hang and redirect each request to another one: the proxy retries with short timeouts
(each try a fresh redirect), remembers the server that answered and fetches a playlist's next segments ahead. ctl.py
`play {proxy: true}` sends the address and the subtitle files through it (a source says so with `"proxy": true`, plug-in
player README: such a film plays only on a Media player).

## ctl.py play with a menu

`play {url, menu: {title?, voice, quality, voices: [{title, qualities, urls: {quality: url}, subs: [{title, lang, url}]}]}}`:
mpv gets the menu (every address proxied when the play is) as `script-message media-load`; media-menu.lua opens the voice
and quality picked from `start`, adds that voice's subtitle files, and the menu switches among the rest. At most 12
voices, 8 qualities and 10 subtitle files a voice; the helper checks the same.
