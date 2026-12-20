#!/usr/bin/env python3
"""The player of a computer of the house: one command to its mpv (the user service yashome-player, mpv --idle with an IPC
socket in $XDG_RUNTIME_DIR/yashome-player/mpv.sock), read as JSON from stdin, the player's state printed as JSON.

The house's helper runs it over ssh as the computer's user (`python3 /opt/yashome-player/ctl.py`, the command on stdin, never
on a command line): {"cmd": "status" | "play" | "pause" | "seek" | "volume" | "mute" | "audio" | "sub" | "stop", ...}
- play {url, title?, start?, headers?, subs?}: an http(s) address, from start seconds; mpv's window goes full screen;
  headers {name: value} go with every request of it (a site's Referer, User-Agent, Cookie), subs: http(s) addresses of
  subtitle files;
- pause {on?}, mute {on?}: on / off, without it: the other way;
- seek {by} seconds from here, or {to} seconds from the start;
- volume {level} 0-130, or {by}: the computer's own volume (PipeWire's default output, wpctl - the same one the
  touchmouse's keys and the desktop set), mpv's when wpctl is not there; mute the same;
- audio {id}, sub {id}: a track of the playing file (the status lists them), 0 = none.
- note {text, secs?}: a line on the screen (the house says why a film waits and what it does about it).
- warm {url, headers?}: the media player's proxy loads the start of a stream before it plays (the next episode of a
  series, made ready while this one ends): its playlist and first segment asked through the proxy, which fetches the
  segments after it itself; nothing changes on the screen. At most WARM_S; the plain player (no proxy) refuses it.
Out: {"ok": true, "state": {...}} or {"ok": false, "error": "..."}; exit code 0 either way (1: not JSON in).

The same file serves the role Media player (plug-in media, installed in /opt/yashome-media): the socket follows the
folder it runs from (yashome-player or yashome-media), and its play takes two more keys:
- proxy: true - the address and the subtitle files go through the media player's local HLS proxy (127.0.0.1, port in
  proxy.port beside this file), which sends the headers itself and retries a stream's flaky servers;
- menu: {title, voice, quality, voices: [{title, qualities, urls: {quality: url}, subs: [{title, lang, url}]}]} -
  every voice and quality of the film for the player's own menu (media-menu.lua): mpv gets it as script-message
  media-load and opens the voice and quality picked, from start."""
import base64
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from urllib.parse import quote

_HERE = os.path.dirname(os.path.abspath(__file__))
ROLE_DIR = os.path.basename(_HERE) if os.path.basename(_HERE) in ("yashome-player", "yashome-media") else "yashome-player"
SOCK = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}", ROLE_DIR, "mpv.sock")
PROXY_PORT_FILE = os.path.join(_HERE, "proxy.port")      # written by media-install.sh: the media player has a proxy
VOICES_MAX, QUALITIES_MAX, MENU_SUBS_MAX = 12, 8, 10
# the Media player's buffer for a film: up to 5 min ahead (800 MiB), resume after a stall with 5 s ready
READAHEAD = (("demuxer-readahead-secs", 600), ("demuxer-max-bytes", "1500MiB"), ("cache-secs", 600), ("cache-pause-wait", 5))
TIMEOUT = 5
URL_RE = re.compile(r"^https?://[^\s\x00-\x1f]{1,2000}$")
TRACKS_MAX = 40
HEADER_RE = re.compile(r"^[A-Za-z0-9-]{1,40}$")
HEADERS_MAX = 10
SUBS_MAX = 10


ASKS = ("prev", "next", "season", "pick")     # what the menu may ask the house for (media-menu.lua, user-data/media-ask)


class Error(Exception):
    pass


def proxy_port():
    """The local HLS proxy's port of a media player; None: no proxy here (a plain player)."""
    try:
        port = int(open(PROXY_PORT_FILE, encoding="utf-8").read().strip())
    except (OSError, ValueError):
        return None
    return port if 0 < port < 65536 else None


WARM_S = 10                       # warm waits this long at most (the helper gives ctl.py 15 s): the proxy goes on fetching ahead without it


def warm(url: str, headers: dict, port: int) -> int:
    """The stream's start into the proxy's cache: a master playlist's best variant, then its first segment (the proxy
    fetches the next ones itself after it). The bytes of the segment loaded, 0 when it did not come within WARM_S."""
    end = time.time() + WARM_S

    def get(u, limit):
        left = end - time.time()
        if left <= 0:
            raise TimeoutError
        with urllib.request.urlopen(u, timeout=left) as r:
            return r.read(limit)
    u = proxied(url, headers, port)
    try:
        for _ in range(2):                # a master playlist, then the variant's
            text = get(u, 1 << 20).decode("utf-8", "replace")
            lines = [x.strip() for x in text.splitlines()]
            if "#EXTM3U" not in text[:200]:
                return 0
            if any(x.startswith("#EXT-X-STREAM-INF") for x in lines):
                best = max(((int((re.search(r"BANDWIDTH=(\d+)", a) or [0, 0])[1]), b) for a, b in zip(lines, lines[1:])
                            if a.startswith("#EXT-X-STREAM-INF") and b and not b.startswith("#")), default=None)
                if best is None:
                    return 0
                u = urllib.parse.urljoin(u, best[1])
                continue
            seg = next((x for x in lines if x and not x.startswith("#")), None)
            return len(get(urllib.parse.urljoin(u, seg), 64 << 20)) if seg else 0
    except (OSError, TimeoutError, ValueError):
        return 0
    return 0


def proxied(url: str, headers: dict, port: int) -> str:
    """http://127.0.0.1:<port>/p/<headers as base64url JSON>/<scheme>/<host>/<path>: the proxy reads the headers from
    the path, so the relative addresses inside a playlist go through it as well."""
    h = base64.urlsafe_b64encode(json.dumps(headers or {}, separators=(",", ":")).encode()).decode().rstrip("=") or "e30"
    scheme, rest = url.split("://", 1)
    return f"http://127.0.0.1:{port}/p/{h}/{scheme}/{quote(rest, safe='/:?&=%@+,;~!$*()[]')}"


def series_of(v):
    """A series' place for the menu's episode items: {season, episode, prev, next, season_next}, or None."""
    if not isinstance(v, dict):
        return None
    s, e = v.get("season"), v.get("episode")
    if not (isinstance(s, int) and isinstance(e, int)) or isinstance(s, bool) or isinstance(e, bool) or not (0 <= s < 1000 and 0 <= e < 10000):
        return None
    out = {"season": s, "episode": e, **{k: v.get(k) is True for k in ("prev", "next", "season_next")}}
    ss = seasons_of(v.get("seasons"))
    if ss:
        out["seasons"] = ss
    return out


def seasons_of(v):
    """The menu's Season / Episode lists: [[season, [episodes]]] of whole numbers in range, at most 100 x 500; else None."""
    ok = lambda x, top: isinstance(x, int) and not isinstance(x, bool) and 0 <= x < top          # noqa: E731
    if not isinstance(v, list):
        return None
    out = [[s[0], [e for e in s[1][:500] if ok(e, 10000)]] for s in v[:100]
           if isinstance(s, list) and len(s) == 2 and ok(s[0], 1000) and isinstance(s[1], list)]
    return [s for s in out if s[1]] or None


def check_menu(menu, headers: dict, port) -> dict:
    """The menu of a film as media-menu.lua takes it, every address checked (and proxied when the play is)."""
    if not isinstance(menu, dict) or not isinstance(menu.get("voices"), list) or not 0 < len(menu["voices"]) <= VOICES_MAX:
        raise Error(f"menu: 1-{VOICES_MAX} voices")
    url = (lambda u: proxied(u, headers, port)) if port else (lambda u: u)
    voices = []
    for v in menu["voices"]:
        if not isinstance(v, dict) or not isinstance(v.get("urls"), dict) or not 0 < len(v["urls"]) <= QUALITIES_MAX:
            raise Error(f"menu: a voice has 1-{QUALITIES_MAX} qualities")
        urls = {}
        for q, u in v["urls"].items():
            if not isinstance(u, str) or not URL_RE.match(u):
                raise Error("menu: an address is not http(s)")
            urls[str(q)[:20]] = url(u)
        subs = []
        for x in (v.get("subs") or [])[:MENU_SUBS_MAX]:
            if not isinstance(x, dict) or not isinstance(x.get("url"), str) or not URL_RE.match(x["url"]):
                raise Error("menu: a subtitle address is not http(s)")
            subs.append({"title": str(x.get("title") or "")[:60], "lang": str(x.get("lang") or "")[:10], "url": url(x["url"])})
        qs = [str(q)[:20] for q in v.get("qualities") or urls if str(q)[:20] in urls][:QUALITIES_MAX] or list(urls)
        voices.append({"title": str(v.get("title") or "")[:80], "qualities": qs, "urls": urls, "subs": subs})
    voice = menu.get("voice") if isinstance(menu.get("voice"), int) and 1 <= menu["voice"] <= len(voices) else 1
    out = {"title": str(menu.get("title") or "")[:200], "voices": voices, "voice": voice,
           "quality": str(menu.get("quality") or "")[:20], "sub": str(menu.get("sub") or "")[:60] or None}
    if series_of(menu.get("series")):    # a series: the menu offers the previous / next episode, the next season
        out["series"] = series_of(menu["series"])
    return out


class Mpv:
    """mpv's JSON IPC: one request at a time, the events between the answers skipped."""

    def __init__(self, path=SOCK):
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.s.settimeout(TIMEOUT)
        try:
            self.s.connect(path)
        except OSError:
            raise Error("the player is not running (systemctl --user status yashome-player)")
        self.buf = b""
        self.n = 0

    def __call__(self, *command):
        self.n += 1
        self.s.sendall(json.dumps({"command": list(command), "request_id": self.n}).encode() + b"\n")
        deadline = time.monotonic() + TIMEOUT
        while True:
            while b"\n" not in self.buf:
                if time.monotonic() > deadline:
                    raise Error("the player does not answer")
                try:
                    chunk = self.s.recv(65536)
                except socket.timeout:
                    raise Error("the player does not answer")
                if not chunk:
                    raise Error("the player closed the connection")
                self.buf += chunk
            line, self.buf = self.buf.split(b"\n", 1)
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if msg.get("request_id") == self.n:
                if msg.get("error") not in (None, "success"):
                    raise Error(f"{command[0]}: {msg['error']}")
                return msg.get("data")

    def get(self, prop, default=None):
        try:
            return self(*("get_property", prop))
        except Error:
            return default        # nothing playing: most properties are "unavailable"


SINK = "@DEFAULT_AUDIO_SINK@"
_VOL = re.compile(r"Volume:\s*([0-9.]+)(\s*\[MUTED\])?")


def wpctl(*args) -> str | None:
    """PipeWire's control of the computer's sound; None: no wpctl here, or it failed (then mpv's own volume)."""
    if not shutil.which("wpctl"):
        return None
    try:
        r = subprocess.run(["wpctl", *args], capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def system_volume():
    """(percent, muted) of the default output, or None."""
    m = _VOL.search(wpctl("get-volume", SINK) or "")
    return (round(float(m.group(1)) * 100), bool(m.group(2))) if m else None


def state(mpv) -> dict:
    idle = bool(mpv.get("idle-active", True))
    out = {"idle": idle, "volume": mpv.get("volume"), "mute": mpv.get("mute")}
    sv = system_volume()
    if sv:
        out["volume"], out["mute"] = sv
    if idle:
        return out
    tracks = []
    for t in (mpv.get("track-list") or [])[:TRACKS_MAX]:
        if t.get("type") in ("audio", "sub"):
            tracks.append({"id": t.get("id"), "type": t["type"], "lang": t.get("lang") or "", "title": t.get("title") or "",
                           "selected": bool(t.get("selected"))})
    film = mpv.get("user-data/media-film") if ROLE_DIR == "yashome-media" else None
    if isinstance(film, dict) and film.get("voices"):    # the Media player's film: its voices and qualities, the picked ones
        out["film"] = {"voice": film.get("voice"), "quality": film.get("quality"),
                       "voices": [str(v)[:80] for v in film.get("voices") or []][:VOICES_MAX],
                       "qualities": [str(q)[:20] for q in film.get("qualities") or []][:QUALITIES_MAX]}
    ask = mpv.get("user-data/media-ask") if ROLE_DIR == "yashome-media" else None
    if isinstance(ask, dict) and isinstance(ask.get("n"), int) and ask.get("ask") in ASKS:
        out["ask"] = {"n": ask["n"], "ask": ask["ask"]}  # an episode asked on the TV's menu: the house plays it
        if ask["ask"] == "pick":                        # a season and an episode chosen in the menu's lists
            p = series_of({"season": ask.get("season"), "episode": ask.get("episode")})
            if p is None:
                out.pop("ask")
            else:
                out["ask"].update(season=p["season"], episode=p["episode"])
    out.update({"title": mpv.get("media-title") or "", "url": mpv.get("path") or "", "pause": mpv.get("pause"),
                "pos": mpv.get("time-pos"), "duration": mpv.get("duration"), "tracks": tracks,
                "buffering": mpv.get("paused-for-cache") or False})
    port = proxy_port() if out["buffering"] and ROLE_DIR == "yashome-media" else None
    if port:                          # waiting for the film: what its site gave the proxy in the last minute
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/stats", timeout=1) as r:
                net = json.loads(r.read(4096))
            if isinstance(net, dict):
                out["net"] = {k: net.get(k) for k in ("rate", "need", "host", "ok", "fails", "hosts")}
        except (OSError, ValueError):
            pass
    return out


def num(v, name, lo=None, hi=None) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise Error(f"{name}: a number")
    if lo is not None and v < lo or hi is not None and v > hi:
        raise Error(f"{name}: {lo}-{hi}")
    return v


def check_headers(headers) -> dict:
    headers = headers or {}
    if not isinstance(headers, dict) or len(headers) > HEADERS_MAX or not all(
            HEADER_RE.match(str(k)) and isinstance(v, str) and len(v) <= 4000 and not re.search(r"[\x00-\x1f]", v) for k, v in headers.items()):
        raise Error(f"headers: at most {HEADERS_MAX} {{name: value}}, one line each")
    return headers


def run(req: dict, mpv=None) -> dict:
    cmd = req.get("cmd")
    if cmd not in ("status", "play", "pause", "seek", "volume", "mute", "audio", "sub", "stop", "pick", "note", "warm"):
        raise Error("cmd: status, play, pause, seek, volume, mute, audio, sub, stop, pick, note or warm")
    mpv = mpv or Mpv()
    if cmd == "warm":                     # the proxy only: what mpv plays is not touched
        url, headers = str(req.get("url") or ""), check_headers(req.get("headers"))
        if not URL_RE.match(url):
            raise Error("url: an http(s) address")
        port = proxy_port()
        if port is None:
            raise Error("warm: this computer has no media player proxy")
        return dict(state(mpv), warm=warm(url, headers, port))
    if cmd == "play":
        url = str(req.get("url") or "")
        if not URL_RE.match(url):
            raise Error("url: an http(s) address")
        headers, subs = check_headers(req.get("headers")), req.get("subs") or []
        if not isinstance(subs, list) or len(subs) > SUBS_MAX or not all(isinstance(u, str) and URL_RE.match(u) for u in subs):
            raise Error(f"subs: at most {SUBS_MAX} http(s) addresses")
        port = None
        if req.get("proxy"):
            port = proxy_port()
            if port is None:
                raise Error("this film needs a media player (its proxy): this computer has only the plain player")
        start = req.get("start")
        start = 0 if not start else num(start, "start", 0)
        menu = check_menu(req["menu"], headers, port) if req.get("menu") is not None else None
        if menu is not None and ROLE_DIR != "yashome-media":
            menu = None                   # the plain player has no menu script: the address alone
        if port:
            url, subs, headers = proxied(url, headers, port), [proxied(u, headers, port) for u in subs], {}
        mpv("set_property", "http-header-fields", [f"{k}: {v}" for k, v in headers.items()])
        mpv("set_property", "sub-files", subs)
        mpv("set_property", "fullscreen", True)
        if ROLE_DIR == "yashome-media":   # a film from a flaky site: read far ahead, go on only with some seconds ready
            for prop, val in READAHEAD:
                try:
                    mpv("set_property", prop, val)
                except Error:
                    pass
        if menu is not None:              # media-menu.lua opens the voice and quality picked (title, start, its subs)
            menu["start"] = start
            if not menu["title"]:
                menu["title"] = str(req.get("title") or "")[:200]
            mpv("set_property", "sub-files", [])
            mpv("script-message", "media-load", json.dumps(menu, ensure_ascii=False))
        else:
            mpv("set_property", "start", "none" if not start else str(start))
            mpv("set_property", "force-media-title", str(req.get("title") or "")[:200])
            mpv("loadfile", url, "replace")
        mpv("set_property", "pause", False)
    elif cmd == "mute" and system_volume():
        on = req.get("on")
        wpctl("set-mute", SINK, "toggle" if on is None else ("1" if on else "0"))
    elif cmd in ("pause", "mute"):
        on = req.get("on")
        if on is None:
            mpv("cycle", cmd)
        else:
            mpv("set_property", cmd, bool(on))
    elif cmd == "seek":
        if "to" in req:
            mpv("seek", num(req["to"], "to", 0), "absolute")
        else:
            mpv("seek", num(req.get("by"), "by", -86400, 86400), "relative")
    elif cmd == "volume" and system_volume():
        if "level" in req:
            wpctl("set-volume", SINK, f"{num(req['level'], 'level', 0, 130) / 100:.2f}")
        else:
            by = num(req.get("by"), "by", -130, 130)
            wpctl("set-volume", "-l", "1.3", SINK, f"{abs(by) / 100:.2f}{'+' if by >= 0 else '-'}")
    elif cmd == "volume":
        if "level" in req:
            mpv("set_property", "volume", num(req["level"], "level", 0, 130))
        else:
            mpv("add", "volume", num(req.get("by"), "by", -130, 130))
    elif cmd in ("audio", "sub"):
        tid = int(num(req.get("id"), "id", 0, 999))
        mpv("set_property", "aid" if cmd == "audio" else "sid", tid or "no")
    elif cmd == "stop":
        mpv("stop")
    elif cmd == "note":
        text = str(req.get("text") or "")
        if not text or len(text) > 400 or re.search(r"[\x00-\x09\x0b-\x1f]", text):
            raise Error("note: a text of at most 400 characters")
        mpv("show-text", text, int(num(req.get("secs", 8), "secs", 1, 60) * 1000))
    elif cmd == "pick":                   # the film's menu (media-menu.lua) opens another voice / quality at this second
        if ROLE_DIR != "yashome-media":
            raise Error("pick: only a Media player has a film's voices and qualities")
        voice, quality = req.get("voice"), req.get("quality")
        if voice is not None:
            voice = int(num(voice, "voice", 1, VOICES_MAX))
        if quality is not None and not re.match(r"^[A-Za-z0-9]{1,20}$", str(quality)):
            raise Error("quality: a short name")
        mpv("script-message", "media-pick", str(voice or 0), str(quality or ""))
    return state(mpv)


def main():
    try:
        req = json.loads(sys.stdin.read(65536) or "{}")
    except ValueError:
        print(json.dumps({"ok": False, "error": "not JSON"}))
        return 1
    try:
        out = {"ok": True, "state": run(req if isinstance(req, dict) else {})}
    except Error as e:
        out = {"ok": False, "error": str(e)}
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
