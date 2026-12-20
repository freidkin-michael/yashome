"""media: the role Media player - mpv with a menu made for the touchmouse on the screen of a computer of the house - and
the house's one handler of a link for those screens (POST /api/media/open: the dashboard's Media tab, the phone's share,
rules): the house takes the address apart (the player plug-in's sources: the house's own, Files, Link) and sends the
screen a ready play - the stream, its headers, subtitles, the proxy and the menu of every voice and quality.

A computer (plug-in computers) takes the role from its card (Install, helper/roles/media-install.sh): mpv waiting in its
user's graphical session (host/yashome-media.service) with its menu (host/media-menu.lua: voice, quality, subtitles,
opened by Enter, Menu or a right click - the touchmouse's keys), a local HLS proxy for the streams that need one
(host/media-proxy.py, 127.0.0.1:8767) and the player's ctl.py (plug-in player: the same commands, its own socket).
The plug-in player (when on) drives it too, like a player (Films -> Watch on); this plug-in works without it."""
import asyncio
import importlib.util
import io
import json
import os
import re
import sys
import tarfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException
from fastapi.responses import Response
from pydantic import Field

import app as core

PLUGIN = {"name": "Media player", "version": "1.0.0", "icon": "play",
          "title": "Media player",
          "description": ("mpv with a touch menu (voice, quality, subtitles) on a computer at a TV; "
                          "installed from the computer's card.")}

# what a guest key or a limited family phone may read and use (route paths as written below): as the plug-in player's
GUEST_READ = ("/api/media",)
GUEST_USE = (r"^/api/media/.+$",)

_HERE = os.path.dirname(os.path.abspath(__file__))
_HOST = os.path.join(_HERE, "host")
CTL = os.path.join(_HERE, "..", "player", "host", "ctl.py")       # one ctl.py for both players
FILES = ("media-menu.lua", "media-proxy.py", "yashome-media.service", "yashome-media-proxy.service")
PROXY_PORT = 8767
# the menu's words (media-menu.lua keys) in English; labels.json carries them in the house's language
LABELS = {"voice": "Voice", "sound": "Sound", "quality": "Quality", "subs": "Subtitles", "off": "off", "subs_off": "Off",
          "auto": "Auto", "pause": "Pause", "resume": "Resume", "stop": "Stop", "close": "Close", "player": "Player",
          "prev_ep": "Previous episode", "next_ep": "Next episode", "next_season": "Next season", "starting": "Starting...",
          "season": "Season", "episode": "Episode"}


def labels(lang: str | None = None) -> dict:
    """The menu's words in that language (the house's by default); English where i18n.json has none."""
    lang = lang or core.house_lang()
    try:                              # its own word list: not the dashboard's (one "Voice" there is a voice assistant's)
        words = json.loads(open(os.path.join(_HERE, "assets", "menu.i18n.json"), encoding="utf-8").read()).get(lang) or {}
    except (OSError, ValueError):
        words = {}
    return {k: words.get(v) or v for k, v in LABELS.items()}


def say(key: str, *args) -> str:
    """A line for the screen and the card in the house's language (assets/menu.i18n.json; English where it has none)."""
    try:
        words = json.loads(open(os.path.join(_HERE, "assets", "menu.i18n.json"), encoding="utf-8").read()).get(core.house_lang()) or {}
    except (OSError, ValueError):
        words = {}
    return (words.get(key) or key).format(*args)


def host_files():
    """What media-install.sh puts in /opt/yashome-media; no key in it."""
    def add(tar, name, data: bytes, mode):
        info = tarfile.TarInfo(name)
        info.size, info.mode, info.mtime = len(data), mode, int(time.time())
        tar.addfile(info, io.BytesIO(data))
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        add(tar, "ctl.py", open(CTL, "rb").read(), 0o755)
        for name in FILES:
            add(tar, name, open(os.path.join(_HOST, name), "rb").read(), 0o755 if name.endswith(".py") else 0o644)
        add(tar, "labels.json", json.dumps(labels(), ensure_ascii=False).encode(), 0o644)
        add(tar, "proxy.port", f"{PROXY_PORT}\n".encode(), 0o644)
    return Response(buf.getvalue(), media_type="application/gzip")


core.app.add_api_route("/plugins/media/host.tar.gz", host_files, methods=["GET"])
core.open_route(host_files)



# ---- the house's handler of a link: the screens (computers with the role), open, Continue, the last picks ----
ROLE = "media"
STATE = core.plugin_state("media") / "state.json"
RECENT_MAX = 30
TV_WAKE_S = 40
POLL_S = 5                         # the films sent are asked this often (an episode asked on the TV starts within it)
SETTLE_S = 120                     # a film sent that never played by then: not watched any more
STALL_S = 25                       # a film waiting for its site this long: the screen says why and the house acts
STEP_S = 45                        # ... and gives each step (a lower quality, another site) this long before the next
STATE_TTL = 2.0                    # a screen's state is asked again after this
_cache: dict = {}                  # screen id -> (ts, state | None, error | None)
_lock = threading.Lock()
_st = {"recent": [], "prefs": {}, "now": {}}     # recent: films with their place; prefs: source -> last picks; now: screen -> film
_saved = [0.0]


def _load_state() -> None:
    try:
        d = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if isinstance(d, dict):
        _st["recent"] = [r for r in d.get("recent") or [] if isinstance(r, dict)][:RECENT_MAX]
        _st["prefs"] = {str(k): v for k, v in (d.get("prefs") or {}).items() if isinstance(v, dict)} if isinstance(d.get("prefs"), dict) else {}
        _st["now"] = {str(k): v for k, v in (d.get("now") or {}).items() if isinstance(v, dict)} if isinstance(d.get("now"), dict) else {}


_load_state()


def watching(sid: str) -> dict:
    """For the player plug-in: a copy of what screen `sid` plays now ({} when nothing)."""
    with _lock:
        return dict(_st["now"].get(sid) or {})


def _save_state(force=True) -> None:
    if force or time.time() - _saved[0] > 30:      # a playing film's place: at most every 30 s
        _saved[0] = time.time()
        core.atomic_json_dump(STATE, _st, ensure_ascii=False)


def sources_mod():
    """The player plug-in's sources module (its public `src`, by core.use), else this plug-in's own copy of it (the plug-in
    player off)."""
    m = getattr(core.use("player"), "src", None)
    if m is None:
        m = sys.modules.get("yashome_media_sources")
    if m is None:
        spec = importlib.util.spec_from_file_location("yashome_media_sources", os.path.join(_HERE, "..", "player", "_sources.py"))
        m = importlib.util.module_from_spec(spec)
        sys.modules["yashome_media_sources"] = m
        spec.loader.exec_module(m)
    return m


def screens() -> list:
    """The computers with the role (not a WSL): {id, name, host, user, tv, input, tv_name}."""
    pcs = core.use("computers")
    if pcs is None:
        raise HTTPException(409, "the plug-in computers is off: the screens are its computers")
    out = []
    for c in pcs.with_role(ROLE):
        if not c.get("wsl"):
            tv = core.DEVICES.get(c.get("tv") or "") or {}
            out.append(dict(c, tv_name=tv.get("name")))
    return out


def _screen(sid):
    ss = screens()
    if sid:
        s = next((x for x in ss if x["id"] == sid or str(x["name"]).lower() == str(sid).lower()), None)
        if s is None:
            raise HTTPException(404, f"no screen {sid}; there are: " + (", ".join(x["name"] for x in ss) or "none"))
        return s
    if len(ss) == 1:
        return ss[0]
    if not ss:
        raise HTTPException(409, "no screen: install the role Media player on a computer at a TV (Computers and servers)")
    raise HTTPException(400, "which screen: " + ", ".join(x["name"] for x in ss))


def _send(s: dict, cmd: dict) -> dict:
    """One command to its ctl.py through the helper; its state back, the player's error as 409."""
    try:
        out = core.helper("POST", "/v1/hosts/player", {"host": s["host"], "user": s["user"], "kind": "media", **cmd}, 20)
    except HTTPException as e:
        out = {"ok": False, "error": str(e.detail).removeprefix("helper: ")}
    if not out.get("ok"):
        with _lock:
            _cache[s["id"]] = (time.time(), None, out.get("error") or "no answer")
        raise HTTPException(409, f"{s['name']}: {out.get('error') or 'no answer'}")
    with _lock:
        _cache[s["id"]] = (time.time(), out.get("state") or {}, None)
    return out.get("state") or {}


def _state(s: dict) -> tuple:
    """(state, error) of a screen, asked at most every STATE_TTL."""
    with _lock:
        hit = _cache.get(s["id"])
    if hit and time.time() - hit[0] < STATE_TTL:
        return hit[1], hit[2]
    try:
        return _send(s, {"cmd": "status"}), None
    except HTTPException as e:
        return None, str(e.detail)


async def _tv_ready(s: dict) -> str:
    """Its TV on and on its input; "" or why not (the film plays anyway)."""
    tv = s.get("tv")
    if not tv or tv not in core.DEVICES:
        return ""
    try:
        st = core.get_status(tv)
        if not st.get("online") or (st.get("values") or {}).get("power") is not True:
            await core.control(tv, core.ControlBody(code="power", value=True, source="media"))
            for _ in range(TV_WAKE_S):
                st = core.get_status(tv)
                if st.get("online") and (st.get("values") or {}).get("power") is True:
                    break
                await asyncio.sleep(1)
            else:
                return "the TV did not come on"
        if s.get("input") and (st.get("values") or {}).get("input") != s["input"]:
            await core.control(tv, core.ControlBody(code="input", value=s["input"], source="media"))
    except HTTPException as e:
        return str(e.detail)
    return ""


def _resolve(url: str) -> dict:
    """The first source that knows the address (the house's own first, Link last): {source, id, info}."""
    src = sources_mod()
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        raise HTTPException(400, "an address that starts with http:// or https://")
    for name, mod in src.sources().items():
        if not callable(getattr(mod, "match", None)):
            continue
        try:
            iid = src.call(name, "match", url)
        except src.SourceError:
            continue
        if iid is None:
            continue
        try:
            return {"source": name, "id": iid, "info": src.call(name, "info", iid) or {}}
        except src.SourceError as e:
            raise HTTPException(503, f"{name}: {e}")
    raise HTTPException(404, "no source knows this address")


def _translation(info: dict, want, pref: str):
    """The translation id and name: the one asked (id or part of a name), the source's last pick by name, or the first."""
    tr = [t for t in info.get("translations") or [] if isinstance(t, dict) and t.get("id") is not None]
    for key in (want, pref):
        if key:
            k = str(key).lower()
            hit = next((t for t in tr if str(t["id"]) == str(key)), None) or next(
                (t for t in tr if k in str(t.get("name") or "").lower()), None)
            if hit:
                return str(hit["id"]), str(hit.get("name") or "")
    return (str(tr[0]["id"]), str(tr[0].get("name") or "")) if tr else (None, "")


def _quality(info: dict, want, pref: str):
    qs = [str(q) for q in info.get("qualities") or []]
    for key in (want, pref):
        if key and str(key) in qs:
            return str(key)
    return None                       # the source's own default


def _label(f: dict) -> str:
    t = f.get("title") or ""
    if f.get("season") is not None and f.get("episode") is not None:
        t = f"{t} \u00b7 S{f['season']}E{f['episode']}"
    return t[:200]


def _key(f: dict) -> tuple:
    return (f.get("source"), f.get("id"))


# ---- series: the previous / next episode, the next season - by hand (the cards, the TV's menu) and by itself at the end ----
STEPS = ("next", "prev", "season", "pick")       # pick: a season and an episode chosen on the TV's menu or a card
SEASONS_MAX, EPISODES_MAX = 100, 500              # what the TV's menu lists of a series (ctl.py checks the same)
NEXT_AT = 0.9                         # an episode seen this far (the credits): the next one starts by itself
PREFETCH_S = 150                      # this long before an episode's end the next one is made ready: its stream asked of
PREFETCH_TTL_S = 900                  # the source and its first minutes loaded into the screen's proxy; used this long after
_ready: dict = {}                     # screen id -> {"key": the episode's picks, "cmd": its ready play, "at": when}
_FILM_KEYS = ("source", "id", "translation", "translation_name", "quality", "title", "poster", "sub")


def episodes(f: dict) -> list:
    """[(season, episode)] of the translation f watches, in order (the source's info); [] for a film."""
    if f.get("season") is None or f.get("episode") is None:
        return []
    try:
        info = sources_mod().call(f["source"], "info", f["id"], f.get("translation")) or {}
    except Exception:                 # noqa: BLE001 - a source away: no episode items this time
        return []
    n = lambda x: isinstance(x, dict) and str(x.get("n")).lstrip("-").isdigit()   # noqa: E731
    return sorted({(int(s["n"]), int(e["n"])) for s in info.get("seasons") or [] if n(s) for e in s.get("episodes") or [] if n(e)})


def step_of(order: list, cur: tuple, step: str, to: tuple | None = None):
    """The episode a step goes to: next, prev (the one before), season (the next season's first), pick (`to`, when the
    series has it); None: there is none."""
    if step == "pick":
        return to if to in order else None
    if step == "next":
        return next((x for x in order if x > cur), None)
    if step == "prev":
        return next((x for x in reversed(order) if x < cur), None)
    return next((x for x in order if x[0] > cur[0]), None) if step == "season" else None


def _series(f: dict) -> dict | None:
    order = episodes(f)
    if not order:
        return None
    cur = (int(f["season"]), int(f["episode"]))
    seasons = {}
    for s, e in order:
        seasons.setdefault(s, []).append(e)
    return {"season": cur[0], "episode": cur[1], "prev": step_of(order, cur, "prev") is not None,
            "next": step_of(order, cur, "next") is not None, "season_next": step_of(order, cur, "season") is not None,
            "seasons": [[s, es[:EPISODES_MAX]] for s, es in sorted(seasons.items())][:SEASONS_MAX]}   # the menu's Season / Episode lists


async def episode_step(sid: str, step: str, f: dict | None = None, to: tuple | None = None) -> dict:
    """The previous / next episode, the next season's first or a picked one (`to`: season, episode) on a screen (what it
    watches now, or film f); 409 when there is none or it watches no series."""
    s = await asyncio.to_thread(_screen, sid)
    if f is None:
        with _lock:
            f = dict(_st["now"].get(s["id"]) or {})
    if f.get("season") is None or f.get("episode") is None:
        raise HTTPException(409, "this screen plays no series now")
    to = step_of(await asyncio.to_thread(episodes, f), (int(f["season"]), int(f["episode"])), step, to)
    if to is None:
        raise HTTPException(409, {"next": "that was the last episode", "prev": "that was the first episode",
                                  "season": "that was the last season", "pick": "the series has no such episode"}[step])
    f = {k: f.get(k) for k in _FILM_KEYS}
    return await launch(s, dict(f, season=to[0], episode=to[1]), None)


def _ready_key(f: dict) -> tuple:
    return tuple(f.get(k) for k in ("source", "id", "translation", "quality", "sub", "season", "episode"))


def _take_ready(sid: str, f: dict, start):
    """The play made ready for screen sid (prefetch) when it is of episode f from its start and not too old; else None."""
    with _lock:
        r = _ready.pop(sid, None)
    if r is None or start or r["key"] != _ready_key(f) or time.time() - r["at"] > PREFETCH_TTL_S:
        return None
    return json.loads(json.dumps(r["cmd"]))


async def prefetch(sid: str, f: dict) -> str:
    """The next episode of what screen sid plays, made ready before this one ends: its stream asked of the source now
    (launch takes it instead of asking again) and its first minutes loaded into the screen's proxy (ctl.py warm). What
    was done, for the log; "" when there is no next episode."""
    to = step_of(await asyncio.to_thread(episodes, f), (int(f["season"]), int(f["episode"])), "next")
    if to is None:
        return ""
    g = dict({k: f.get(k) for k in _FILM_KEYS}, season=to[0], episode=to[1])
    cmd = await asyncio.to_thread(_play_cmd, g, None)
    with _lock:
        _ready[sid] = {"key": _ready_key(g), "cmd": cmd, "at": time.time()}
    done = f"S{to[0]}E{to[1]} ready"
    if cmd.get("proxy"):
        s = await asyncio.to_thread(_screen, sid)
        try:
            await asyncio.to_thread(_send, s, {"cmd": "warm", "url": cmd["url"], "headers": cmd.get("headers") or {}})
            done += ", its start loaded"
        except HTTPException as e:       # an older ctl.py there (no warm): the stream is ready all the same
            done += f" (warm: {e.detail})"
    return done


class EpisodeBody(core.Body):
    step: str = Field("next", pattern="^(next|prev|season|pick)$")
    season: int | None = Field(None, ge=0, lt=1000)       # pick: the season and the episode
    episode: int | None = Field(None, ge=0, lt=10000)


@core.use_route
@core.app.post("/api/media/{sid}/episode")
async def api_episode(sid: str, body: EpisodeBody):
    """A series on a screen: step next (the next episode), prev (the one before), season (the next season's first) or
    pick (season and episode)."""
    if body.step == "pick" and (body.season is None or body.episode is None):
        raise HTTPException(400, "pick: season and episode")
    return await episode_step(sid, body.step, None, (body.season, body.episode) if body.step == "pick" else None)


def _play_cmd(f: dict, start) -> dict:
    """The source's stream of film f as ctl.py's play: url, title, headers, subtitles, start, proxy, menu."""
    src = sources_mod()
    try:
        s = src.call(f["source"], "stream", f["id"], translation=f.get("translation"), season=f.get("season"),
                     episode=f.get("episode"), quality=f.get("quality")) or {}
    except src.SourceError as e:
        raise HTTPException(503, f"{f['source']}: {e}")
    if not isinstance(s.get("url"), str) or not s["url"].startswith(("http://", "https://")):
        raise HTTPException(502, f"{f['source']}: no stream address")
    cmd = {"cmd": "play", "url": s["url"], "title": _label(dict(f, title=f.get("title") or s.get("title") or ""))}
    if isinstance(s.get("duration"), (int, float)) and s["duration"] > 0:
        cmd["_duration"] = float(s["duration"])       # the source knows it: shown before the player does (not sent)
    if s.get("headers"):
        cmd["headers"] = {str(k): str(v) for k, v in s["headers"].items()}
    subs = [x if isinstance(x, str) else (x or {}).get("url") for x in s.get("subs") or []]
    if subs:
        cmd["subs"] = [u for u in subs if isinstance(u, str)][:10]
    if start:
        cmd["start"] = start
    if s.get("proxy"):
        cmd["proxy"] = True
    if isinstance(s.get("menu"), dict):
        cmd["menu"] = dict(s["menu"], title=cmd["title"])
        if f.get("sub"):                  # the subtitles picked: the menu script turns them on (by their title)
            vs = cmd["menu"].get("voices") or []
            v = vs[int(cmd["menu"].get("voice") or 1) - 1] if vs and 0 < int(cmd["menu"].get("voice") or 1) <= len(vs) else {}
            hit = next((x for x in v.get("subs") or [] if f["sub"] in (x.get("lang"), x.get("title"))), None)
            if hit:
                cmd["menu"]["sub"] = str(hit.get("title") or "")[:60]
        sr = _series(f)               # a series: the TV's menu offers the previous / next episode, the next season
        if sr:
            cmd["menu"]["series"] = sr
    return cmd


class OpenBody(core.Body):
    url: str = Field(max_length=2000)
    screen: str | None = Field(None, max_length=80)
    start: float | None = Field(None, ge=0)
    translation: str | None = Field(None, max_length=200)    # an id of the source, or (part of) a name
    quality: str | None = Field(None, max_length=200)


@core.use_route
@core.app.post("/api/media/open")
async def api_open(body: OpenBody):
    """One address -> played at once on a screen: the source that knows it takes it apart here (the house), the screen
    gets the ready play (its TV on and on its input). A film seen before goes on from its place with its picks; else the
    translation asked, the source's last pick by name, or its first; the quality asked, the last, or the source's default;
    a series from its first episode. screen: an id or a name; omitted when there is one."""
    s = await asyncio.to_thread(_screen, body.screen)
    r = await asyncio.to_thread(_resolve, body.url)
    info, source = r["info"], r["source"]
    with _lock:
        rec = next((dict(x) for x in _st["recent"] if _key(x) == (source, r["id"])), None)
        pref = dict(_st["prefs"].get(source) or {})
    if rec and not body.translation and not body.quality:
        f = {k: rec.get(k) for k in ("source", "id", "translation", "translation_name", "season", "episode", "quality",
                                     "title", "poster", "sub")}
        start = body.start if body.start is not None else (rec.get("pos") if (rec.get("pos") or 0) > 60 else None)
    else:
        tid, tname = _translation(info, body.translation, pref.get("translation_name") or "")
        first = next((str(t["id"]) for t in info.get("translations") or [] if isinstance(t, dict) and t.get("id") is not None), None)
        if tid is not None and tid != first:
            try:                          # that translation's qualities (info without one: the first's)
                src = sources_mod()
                info = src.call(source, "info", r["id"], tid) or info
            except Exception:             # noqa: BLE001 - the first's qualities are as good a guess
                pass
        season = episode = None
        ss = info.get("seasons") or []
        if ss and (ss[0].get("episodes") or []):
            season, episode = int(ss[0]["n"]), int(ss[0]["episodes"][0]["n"])
        f = {"source": source, "id": r["id"], "translation": tid, "translation_name": tname or None, "season": season,
             "episode": episode, "quality": _quality(info, body.quality, pref.get("quality") or ""),
             "title": str(info.get("title") or "")[:200], "poster": str(info.get("poster") or "")[:2000]}
        start = body.start
    return await launch(s, f, start)


async def launch(s: dict, f: dict, start) -> dict:
    """Film f on screen s from start: the source's stream asked again (its addresses age), the TV on, the play sent;
    kept as what s plays, the film's place and the source's last picks."""
    cmd = _take_ready(s["id"], f, start) or await asyncio.to_thread(_play_cmd, f, start)
    duration = cmd.pop("_duration", None)
    if not f.get("quality") and isinstance(cmd.get("menu"), dict) and cmd["menu"].get("quality"):
        f["quality"] = str(cmd["menu"]["quality"])[:20]          # the source's own pick: shown, and kept as the last
    note = await _tv_ready(s)
    st = await asyncio.to_thread(_send, s, cmd)
    with _lock:
        if f.get("translation_name") or f.get("quality"):
            _st["prefs"][f["source"]] = {"translation_name": f.get("translation_name") or "", "quality": f.get("quality") or ""}
        _st["recent"] = [dict(f, pos=start or 0, ts=time.time())] + [x for x in _st["recent"] if _key(x) != _key(f)][:RECENT_MAX - 1]
        _st["now"][s["id"]] = dict(f, playing=False, sent=time.time(), duration=duration,
                                   ask_n=((st or {}).get("ask") or {}).get("n", 0))   # an ask of the TV's menu counts after this
        _save_state()
    pl = core.use("player")            # the plug-in player (when on) keeps what its Media players watch: Films, Continue
    if pl is not None and hasattr(pl, "launched"):
        try:
            pl.launched(s["id"], dict(f), start, duration)
        except Exception as e:         # noqa: BLE001 - another plug-in's bookkeeping never stops a film
            core.log.warning(f"[media] the player's bookkeeping: {e}")
    core.log.info(f"[media] {s['name']}: {cmd['title']} ({f['source']})")
    return {"screen": s["id"], "screen_name": s["name"], "title": cmd["title"], "translation_name": f.get("translation_name"),
            "quality": f.get("quality"), "start": start or 0, "tv_note": note, "state": st, "duration": duration}


class MoveBody(core.Body):
    to: str = Field(max_length=80)


@core.use_route
@core.app.post("/api/media/{sid}/move")
async def api_move(sid: str, body: MoveBody):
    """The film the house sent to a screen goes on on another one: the same film, voice and quality from the place it is
    at now; the first screen stops once the other one took it."""
    a = await asyncio.to_thread(_screen, sid)
    b = await asyncio.to_thread(_screen, body.to)
    if a["id"] == b["id"]:
        raise HTTPException(400, "the same screen")
    with _lock:
        f = dict(_st["now"].get(a["id"]) or {})
    if not f.get("source"):
        raise HTTPException(409, f"{a['name']}: nothing the house sent plays there")
    st = await asyncio.to_thread(_send, a, {"cmd": "status"})
    with _lock:
        rec = next((dict(x) for x in _st["recent"] if _key(x) == _key(f)), {})
    pos = st.get("pos") if not st.get("idle") and st.get("pos") is not None else rec.get("pos")
    f = {k: f.get(k) for k in ("source", "id", "translation", "translation_name", "season", "episode", "quality", "title", "poster",
                               "sub")}
    out = await launch(b, f, pos or None)
    try:
        await asyncio.to_thread(_send, a, {"cmd": "stop"})
    except HTTPException as e:            # the film plays on the other screen anyway
        out["note"] = str(e.detail)
    with _lock:
        _st["now"].pop(a["id"], None)
        _save_state()
    out["from"] = a["id"]
    return out


class CmdBody(core.Body):
    cmd: str = Field(max_length=20)
    on: bool | None = None                            # pause, mute: on / off (without it: the other way)
    by: float | None = Field(None, ge=-86400, le=86400)   # seek: seconds from here; volume: steps
    to: float | None = Field(None, ge=0)              # seek: seconds from the start
    level: float | None = Field(None, ge=0, le=130)   # volume
    voice: int | None = Field(None, ge=1, le=12)      # pick: the film's other voice (its number in the menu)
    quality: str | None = Field(None, max_length=20, pattern=r"^[A-Za-z0-9]+$")   # pick: ... or quality


CMDS = {"pause": ("on",), "mute": ("on",), "stop": (), "status": (), "seek": ("by", "to"), "volume": ("by", "level"),
        "pick": ("voice", "quality")}


@core.use_route
@core.app.post("/api/media/{sid}/cmd")
def api_cmd(sid: str, body: CmdBody):
    """pause / mute {on?}, seek {by | to}, volume {by | level}, stop, status on a screen; its state back."""
    if body.cmd not in CMDS:
        raise HTTPException(400, "cmd: " + ", ".join(CMDS))
    cmd = {"cmd": body.cmd, **{k: getattr(body, k) for k in CMDS[body.cmd] if getattr(body, k) is not None}}
    if body.cmd == "seek" and len(cmd) == 1:
        raise HTTPException(400, "seek: by or to")
    if body.cmd == "volume" and len(cmd) == 1:
        raise HTTPException(400, "volume: by or level")
    if body.cmd == "pick" and len(cmd) == 1:
        raise HTTPException(400, "pick: voice or quality")
    s = _screen(sid)
    st = _send(s, cmd)
    if body.cmd == "stop":
        with _lock:
            _st["now"].pop(s["id"], None)
            _save_state()
    return {"screen": s["id"], "state": st}


@core.app.get("/api/media")
def api_list():
    """The screens, each with its state (title, place, pause, volume; asked at most every STATE_TTL, in parallel) and
    the film the house sent it; the films sent lately."""
    ss = screens()
    with ThreadPoolExecutor(max_workers=4) as ex:
        states = list(ex.map(_state, ss))
    out = []
    for s, (st, err) in zip(ss, states):
        with _lock:
            now = dict(_st["now"].get(s["id"]) or {})
        out.append({"id": s["id"], "name": s["name"], "host": s["host"], "tv": s.get("tv"), "tv_name": s.get("tv_name"),
                    "now": now or None, "state": st, "error": err})
    with _lock:
        recent = [dict(x) for x in _st["recent"][:10]]
    return {"screens": out, "recent": recent}


def _poll_once() -> list:
    """Where each film the house sent is: the place for Continue; a screen gone idle is free again. What to do next:
    [(screen id, step, film)] - an episode asked on the TV's menu, or the next one of a series seen to its end."""
    todo = []
    with _lock:
        busy = list(_st["now"])
    if not busy:
        return todo
    ss = {s["id"]: s for s in screens()}
    for sid in busy:
        s = ss.get(sid)
        if s is None:
            continue
        try:
            st = _send(s, {"cmd": "status"})
        except HTTPException:
            continue
        with _lock:
            f = _st["now"].get(sid)
            if not f:
                continue
            ask = st.get("ask") if isinstance(st.get("ask"), dict) else None
            if ask and isinstance(ask.get("n"), int) and ask["n"] > int(f.get("ask_n") or 0) and ask.get("ask") in STEPS:
                f["ask_n"] = ask["n"]
                pick = (ask.get("season"), ask.get("episode")) if ask["ask"] == "pick" else None
                if pick is None or all(isinstance(x, int) and not isinstance(x, bool) for x in pick):
                    todo.append((sid, ask["ask"], dict(f, pick=list(pick) if pick else None)))
            stall_check(sid, f, st, todo)
            if not st.get("idle") and st.get("pos") is not None:
                first = not f.get("playing")
                f["playing"] = True
                f["pos"], f["duration"] = st["pos"], st.get("duration") or f.get("duration")
                d = float(f.get("duration") or 0)
                if f.get("season") is not None and d > PREFETCH_S * 2 and d - float(st["pos"]) <= PREFETCH_S and not f.get("prefetch"):
                    f["prefetch"] = True                    # once per episode: launch writes a new "now" for the next one
                    todo.append((sid, "prefetch", dict(f)))
                rec = next((x for x in _st["recent"] if _key(x) == _key(f)), None)
                if rec is not None:
                    rec.update(pos=st["pos"], duration=st.get("duration"), ts=time.time())
                _save_state(first)
            elif st.get("idle") and (f.get("playing") or time.time() - float(f.get("sent") or 0) > SETTLE_S):
                _st["now"].pop(sid, None)         # it ended, or it never started: the screen is free again
                _save_state()
                d, pos = float(f.get("duration") or 0), float(f.get("pos") or 0)
                if f.get("playing") and f.get("season") is not None and d and pos >= d * NEXT_AT:
                    todo.append((sid, "next", dict(f)))     # an episode seen to its end: the next one by itself
    return todo


def stall_check(sid: str, f: dict, st: dict, todo: list) -> None:
    """(under _lock) A film that waits for its site (mpv paused for its cache) and does not move on for STALL_S: a fix
    is due (todo "fix"); every STEP_S after that the next one. Moving again (or played on) clears it all."""
    now, pos = time.time(), float(st.get("pos") or 0)
    if st.get("idle") or not st.get("buffering"):
        if f.pop("stall", None) and f.pop("problem", None):
            core.log.info(f"[media] {sid}: plays again")
        return
    sl = f.get("stall")
    if not sl or pos > float(sl.get("pos") or 0) + 3:        # a new wait (or it moved on: that one is over)
        f.pop("problem", None)
        f["stall"] = {"since": now, "pos": pos, "at": now + STALL_S, "steps": []}
        return
    if f.get("problem"):
        todo.append((sid, "note", dict(f)))                  # the line stays on the screen while it waits
    if now >= float(sl["at"]):
        sl["at"] = now + STEP_S
        todo.append((sid, "fix", dict(f, _net=st.get("net") or {}, _film=st.get("film") or {})))


def why_text(net: dict) -> str:
    """Why the film waits, from what the proxy saw in the last minute (ctl.py status "net")."""
    host = str(net.get("host") or "").split(":")[0]
    rate, need, n = int(net.get("rate") or 0), net.get("need"), len(net.get("hosts") or [])
    tried = say(" ({0} servers tried)", n) if n > 1 else ""
    if not net:
        return say("The film does not load")
    if not net.get("ok") and net.get("fails"):
        return say("The film's server {0} does not answer", host) + tried
    if need:
        return say("The film's server {0} gives {1} KB/s, the film needs {2} KB/s", host, rate // 1024, int(need) // 1024) + tried
    return say("The film's server {0} gives {1} KB/s", host, rate // 1024) + tried


def _norm(t) -> str:
    return re.sub(r"[^0-9a-z\u0400-\u04ff\u0590-\u05ff]+", "", re.sub(r"\(.*?\)|\[.*?\]", "", str(t or "").lower()))  # i18n: titles keep Cyrillic and Hebrew letters


def elsewhere(f: dict) -> tuple:
    """The same film on another source of the house (search by its title; the same name, the year when both know it):
    (film to launch, the source's name) or (None, how many sources were asked)."""
    src, asked = sources_mod(), 0
    want = _norm(f.get("title"))
    year = (re.search(r"\b(19|20)\d\d\b", str(f.get("title") or "")) or [None])[0]
    for name, mod in src.sources().items():
        if name == f.get("source") or not callable(getattr(mod, "search", None)):
            continue
        asked += 1
        try:
            found = src.call(name, "search", re.sub(r"\(.*?\)", "", str(f.get("title") or "")).strip()) or []
        except src.SourceError as e:
            core.log.info(f"[media] other site {name}: {e}")
            continue
        for r in found[:10]:
            if not isinstance(r, dict) or _norm(r.get("title")) != want or r.get("id") is None:
                continue
            if year and r.get("year") and str(r["year"]) != str(year):
                continue
            try:
                info = src.call(name, "info", r["id"]) or {}
            except src.SourceError:
                continue
            tid, tname = _translation(info, None, f.get("translation_name") or "")
            g = {"source": name, "id": r["id"], "translation": tid, "translation_name": tname or None,
                 "season": f.get("season"), "episode": f.get("episode"), "quality": _quality(info, None, f.get("quality") or ""),
                 "title": str(info.get("title") or f.get("title") or "")[:200], "poster": str(info.get("poster") or "")[:2000]}
            return g, str(getattr(mod, "NAME", name))
    return None, asked


def _lower(film: dict):
    """The quality one step below the one playing (numbers only), None when there is none."""
    qs = sorted({int(q) for q in film.get("qualities") or [] if str(q).isdigit()})
    cur = str(film.get("quality") or "")
    below = [q for q in qs if cur.isdigit() and q < int(cur)]
    return str(below[-1]) if below else None


async def fix_stall(sid: str, f: dict) -> None:
    """One step for a film that waits for its site: say why on the screen and the card, then a lower quality (once, when
    the site gives anything at all), then the same film on another site of the house from the same second; else say that
    nothing else has it. Each step is kept in the film's stall so the next call goes on with the next one."""
    s = await asyncio.to_thread(_screen, sid)
    net, film = f.get("_net") or {}, f.get("_film") or {}
    steps = list((f.get("stall") or {}).get("steps") or [])
    why = why_text(net)
    low = _lower(film) if "quality" not in steps and int(net.get("rate") or 0) > 0 else None
    if low:
        steps.append("quality")
        doing = say("Trying a lower quality: {0}p", low)
        await _problem(s, why, doing, steps)
        try:
            await asyncio.to_thread(_send, s, {"cmd": "pick", "quality": low})
            with _lock:
                if s["id"] in _st["now"]:
                    _st["now"][s["id"]]["quality"] = low
        except HTTPException as e:
            core.log.info(f"[media] {sid}: lower quality: {e.detail}")
        return
    if "sites" not in steps:
        steps.append("sites")
        await _problem(s, why, say("Looking for the film on the house's other sources..."), steps)
        g, who = await asyncio.to_thread(elsewhere, f)
        if g:
            pos = float(f.get("pos") or (f.get("stall") or {}).get("pos") or 0)
            try:
                await launch(s, g, pos or None)
                core.log.info(f"[media] {sid}: {f.get('source')} waits, goes on on {g['source']}")
                await asyncio.to_thread(_send, s, {"cmd": "note", "text": say("Found on {0}: going on from {1}", who, _hms(pos)), "secs": 10})
                return
            except HTTPException as e:
                core.log.info(f"[media] {sid}: {g['source']}: {e.detail}")
                who = 1
        done = say("No other source of the house has it ({0} asked). Try later or another link.", who if isinstance(who, int) else 1)
        await _problem(s, why, done, steps + ["none"])
        return
    await _problem(s, why, say("No other source of the house has it. Try later or another link."), steps)


def _hms(s) -> str:
    s = int(s or 0)
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


async def _problem(s: dict, why: str, doing: str, steps: list) -> None:
    """The film's problem: kept on what the screen plays (the card shows it) and said on the screen at once."""
    with _lock:
        f = _st["now"].get(s["id"])
        if f is not None:
            f["problem"] = {"why": why, "doing": doing}
            f.setdefault("stall", {"since": time.time(), "pos": 0, "at": time.time() + STEP_S, "steps": []})["steps"] = steps
    core.log.info(f"[media] {s['name']}: {why}. {doing}")
    try:
        await asyncio.to_thread(_send, s, {"cmd": "note", "text": f"{why}.\n{doing}", "secs": 8})
    except HTTPException as e:           # an older ctl.py there (no note): the card still says it
        core.log.info(f"[media] {s['name']}: note: {e.detail}")


async def _loop():
    while True:
        await asyncio.sleep(POLL_S)
        try:
            todo = await asyncio.to_thread(_poll_once)
        except Exception as e:  # noqa: BLE001 - a computer away: next time
            core.log.warning(f"[media] {getattr(e, 'detail', e)}")
            continue
        for sid, step, f in todo:
            if step == "prefetch":
                try:
                    done = await prefetch(sid, f)
                    if done:
                        core.log.info(f"[media] {sid}: next episode {done}")
                except Exception as e:  # noqa: BLE001 - not ready: the episode is asked at its start as before
                    core.log.info(f"[media] {sid}: prefetch: {getattr(e, 'detail', e)}")
                continue
            if step in ("fix", "note"):
                try:
                    if step == "fix":
                        await fix_stall(sid, f)
                    else:
                        p = f.get("problem") or {}
                        s = await asyncio.to_thread(_screen, sid)
                        await asyncio.to_thread(_send, s, {"cmd": "note", "text": f"{p.get('why')}.\n{p.get('doing')}", "secs": 7})
                except Exception as e:  # noqa: BLE001 - a screen away: next time
                    core.log.info(f"[media] {sid}: {step}: {getattr(e, 'detail', e)}")
                continue
            try:
                out = await episode_step(sid, step, f, tuple(f["pick"]) if step == "pick" and f.get("pick") else None)
                core.log.info(f"[media] {sid}: {step} -> {out.get('title')}")
            except HTTPException as e:
                core.log.info(f"[media] {sid}: {step}: {e.detail}")       # the last episode: the screen stays free
            except Exception as e:  # noqa: BLE001
                core.log.warning(f"[media] {sid}: {step}: {e}")


core.STARTUP_TASKS.append(_loop)
