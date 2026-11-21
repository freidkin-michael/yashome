"""LG webOS TV as a dashboard device: SSAP over websockets + Wake-on-LAN, live polling.
The TVs are the devices.json entries with transport "webos" (the same file as before the move);
their SSAP client-keys live in webos_keys.json, their current IPs in webos_hosts.json."""
import asyncio
import ipaddress
import json
import re
import threading
import time

from fastapi import HTTPException, Request
from pydantic import Field

import app as core

from . import _ssap as webos
from .. import tv as tv_plugin         # the remote's keys (file requires: tv)
from ..tv import tvbase

PLUGIN = {"name": "LG webOS TV", "version": "1.0.0", "icon": "tv", "menu_group": "devices",
          "title": "LG TV",
          "description": "LG webOS TVs over the network: power, volume, inputs, apps."}
# what a guest key may read (route paths as written below)
GUEST_READ = ("/api/webos/tvs/{dev_id}/lists",)

DATA = core.plugin_data("webos")
DEVICES_PATH = DATA / "devices.json"
WEBOS_KEYS_PATH = core.plugin_state_file("webos", "webos_keys.json")
WEBOS_HOSTS_PATH = DATA / "webos_hosts.json"    # {dev_id: ip}, optional: written by a helper of yours
_as_me = lambda fn, *a, **k: fn(*a, **k)            # core calls made by tvbase count as this plug-in's


def _read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


_webos_keys, _keys_broken = tvbase.load_keys(WEBOS_KEYS_PATH, "webos")


def _with_keys(d: dict) -> dict:
    """The device as registered: its devices.json entry plus the remote's keys and every player key (never written to the file)."""
    d = dict(d, wakes=True)                      # a TV off is asleep, not offline: power-on goes out
    d["controls"] = [dict(c, range=[m for m in webos.MEDIA if not m.startswith("volume")]) if c.get("code") == "media" else c
                     for c in d.get("controls") or [] if c.get("kind") != "tv_key"] + tv_plugin.key_controls(webos.BUTTONS)
    return d


def _register_tvs() -> list:
    """Every webos entry of devices.json; a bad one is skipped with a log line, not all TVs. One merged into another
    device is that device's part (no device of its own)."""
    static = _read_json(DEVICES_PATH, [])
    out = []
    for d in static if isinstance(static, list) else []:
        if not (isinstance(d, dict) and d.get("transport") == "webos"):
            continue
        try:
            got = tvbase.place(_as_me, "webos", _with_keys(d))
        except (ValueError, TypeError) as e:
            core.log.error(f"[webos] devices.json entry {str(d.get('id'))[:40]!r} skipped: {e}")
            continue
        if got:
            out.append(got)
    return out


WEBOS_DEVICES = _register_tvs()


def _entry(entries, dev_id: str):
    """The devices.json entry of an LG TV, or None."""
    return next((e for e in entries if isinstance(e, dict) and e.get("id") == dev_id and e.get("transport") == "webos"), None) if isinstance(entries, list) else None


def _tvs():
    """Every LG TV: the devices, and the settings of those merged into another device (polled all the same)."""
    return [d for d in list(core.DEVICES.values()) if d.get("transport") == "webos"] + tvbase.parted("webos")


def _webos_apply(cfg, code, val, timeout: float = 15.0):
    """The sync transport (bindings, timers, scheduler run in worker threads): hop onto the
    server loop and wait for the real result. Called from the loop itself, waiting would
    deadlock - there it is scheduled and a failure logged."""
    coro = _webos_control(cfg, code, val)
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        loop = core.main_loop
        if loop is None or not loop.is_running():
            coro.close()
            raise RuntimeError("server loop not running, cannot reach the TV")
        fut = asyncio.run_coroutine_threadsafe(coro, loop)
        try:
            fut.result(timeout)
        except BaseException:
            fut.cancel()                 # a timed-out attempt must not keep a socket open
            raise
        return
    task = asyncio.ensure_future(coro)
    task.add_done_callback(
        lambda t: t.cancelled() or t.exception() and
        core.log.warning(f"[webos] {cfg.get('id')}/{code}={val} failed: {t.exception()}"))


# After the house switched a TV off, its SSAP is not opened for QUIET_AFTER_OFF_S: an LG off by SSAP keeps its network
# up, and the next poll's connect woke its screen (21.11, tested: no poll for 3 min = stayed off, first poll = on).
# The house's own power-on ends the quiet; the TV's own remote is seen again after it.
QUIET_AFTER_OFF_S = 1800
_webos_quiet: dict = {}            # dev_id -> monotonic time until which the TV is not polled


def _quiet(dev_id: str) -> bool:
    return time.monotonic() < _webos_quiet.get(dev_id, 0)


async def _webos_poll_one(d, expect=None) -> bool:
    """Poll one TV into the status cache; returns power. While `expect` (the value a command
    just asked for) is not confirmed, power is NOT written: SSAP still answers a second or
    two after power_off, and a stale "on" would overwrite the right "off" on the card."""
    key = _webos_keys.get(d["id"])
    empty = {"online": False, "values": {}, "raw": {}}
    if not key:
        cur = core.status_copy(d["id"], empty)
        cur.setdefault("values", {})["power"] = False
        cur["online"] = False
        tvbase.store("webos", d["id"], cur)
        return False
    if _quiet(d["id"]):                # just switched off by the house: no connect (it wakes the screen)
        cur = core.status_copy(d["id"], empty)
        cur.setdefault("values", {})["power"] = False
        cur["online"] = True
        cur.pop("stale", None)
        tvbase.store("webos", d["id"], cur)
        return False
    new = {}
    try:
        st = await tvbase.first_async("webos", d, lambda h: webos.status(h, key), _resolved(d))   # else its Wi-Fi address
        power = True
        if st.get("volume") is not None:
            new["volume"] = int(st["volume"])
        if st.get("mute") is not None:
            new["mute"] = bool(st["mute"])
    except Exception:
        power = False               # SSAP down = the TV is off, but on the LAN and wakeable by WoL
    cur = core.status_copy(d["id"], empty)      # read AFTER the await: keep what changed meanwhile
    vals = cur.setdefault("values", {})
    vals.update(new)
    cur["online"] = True
    cur.pop("stale", None)
    if expect is None or bool(power) == bool(expect):
        vals["power"] = power
    tvbase.store("webos", d["id"], cur)
    return bool(power)


# Catch-up polls after a command: WoL takes about ten seconds, and without them the card kept
# the old value until the next poller tick. The series stops once the state matches.
_WEBOS_KICK_DELAYS = (2, 4, 7, 12, 20, 30)
_webos_kicks: dict = {}
_webos_expect: dict = {}            # dev_id -> the power a running series waits for; the poller keeps it too


async def _webos_kick_loop(dev_id: str, expect):
    try:
        for delay in _WEBOS_KICK_DELAYS:
            await asyncio.sleep(delay)
            d = tvbase.find("webos", dev_id)
            if d is None:
                return
            power = await _webos_poll_one(d, expect)
            if expect is None or bool(power) == bool(expect):
                return
    except asyncio.CancelledError:
        raise
    except Exception as e:
        core.log.warning(f"[webos] catch-up poll {dev_id}: {e}")
    finally:
        if _webos_kicks.get(dev_id) is asyncio.current_task():   # a cancelled series leaves the new one alone
            _webos_kicks.pop(dev_id, None)
            _webos_expect.pop(dev_id, None)


def _webos_kick(dev_id: str, expect=None):
    """Start a series of catch-up polls (the latest command cancels the previous series)."""
    loop = core.main_loop
    if loop is None or not loop.is_running():
        return

    def _start():
        old = _webos_kicks.get(dev_id)
        if old and not old.done():
            old.cancel()
        _webos_expect[dev_id] = expect
        _webos_kicks[dev_id] = asyncio.ensure_future(_webos_kick_loop(dev_id, expect))

    try:
        asyncio.get_running_loop()
        _start()
    except RuntimeError:
        loop.call_soon_threadsafe(_start)


async def _webos_poller():
    """Live state every ~20 s (a TV is mostly switched by its own remote; polling an off TV
    runs into the 8 s SSAP timeout, so more often makes no sense)."""
    while True:
        tvs = _tvs()
        res = await asyncio.gather(*(asyncio.wait_for(_webos_poll_one(d, _webos_expect.get(d["id"])), 30) for d in tvs),
                                   return_exceptions=True)
        for d, r in zip(tvs, res):
            if isinstance(r, BaseException) and not isinstance(r, asyncio.CancelledError):
                core.log.warning(f"[webos] poll {d['id']}: {r!r}")
        await asyncio.sleep(20)


_bad_hosts: set = set()            # resolved values already warned about


def _webos_host(cfg):
    """The address to talk to the TV now: the one that answered last - its own (_resolved) or its spare Wi-Fi one."""
    return tvbase.host("webos", cfg, _resolved(cfg))


def _resolved(cfg):
    """Current TV IP: the host resolver maps the MAC to the live IP (the container cannot ARP
    the LAN) into webos_hosts.json, taken when it is an IPv4 address; the configured host otherwise."""
    got = _read_json(WEBOS_HOSTS_PATH, {}).get(cfg["id"])
    if got:
        try:
            ipaddress.IPv4Address(str(got))
            return got
        except ValueError:
            if got not in _bad_hosts:
                _bad_hosts.add(got)
                core.log.warning(f"[webos] {WEBOS_HOSTS_PATH.name}: {cfg['id']} -> {str(got)[:48]!r} is no IPv4 address, "
                                 "devices.json host used")
    return cfg.get("host")


async def _webos_press(dev_id: str, ip: str, key: str, name: str):
    """One remote key over the TV's live session (tvbase.press): the first press after idle connects."""
    webos.check_button(name)
    await asyncio.wait_for(tvbase.press(("webos", dev_id, ip, key), lambda: webos.open_remote(ip, key),
                                        lambda socks: webos.send_button(socks, name)), 20)


async def _webos_control(cfg, code, val):
    key = _webos_keys.get(cfg["id"])
    if not key:
        raise HTTPException(400, f"TV not paired: POST /api/webos/{cfg['id']}/pair")
    ip = _webos_host(cfg)
    off = f"{cfg.get('name') or cfg['id']}: the TV is off or unreachable (power it on first)"
    val = _webos_value(cfg, code, val)
    if code != "power" and ((core.status_cache.get(cfg["id"]) or {}).get("values") or {}).get("power") is False:
        raise HTTPException(409, off)               # a TV is never "offline", it is off: say so at once
    try:
        if code == "power":
            if val:
                macs = tvbase.macs(cfg)                  # its cable MAC and its Wi-Fi one
                if not macs:
                    raise HTTPException(400, f"{cfg.get('name') or cfg['id']}: power-on needs a valid mac of the TV "
                                             "in devices.json (aa:bb:cc:dd:ee:ff)")
                _webos_quiet.pop(cfg["id"], None)       # the house's power-on: polled again at once
                for m in macs:
                    webos.wol(m.replace("-", ":"))       # one form the relay takes
            else:
                await webos.command(ip, key, "power_off")
                tvbase.drop("webos", cfg["id"])
                _webos_quiet[cfg["id"]] = time.monotonic() + QUIET_AFTER_OFF_S
        elif code == "input":
            await webos.command(ip, key, "input", (cfg.get("_webos_inputs") or {}).get(str(val), str(val)))
        elif code == "app":
            await webos.command(ip, key, "app", (cfg.get("_webos_apps") or {}).get(str(val), str(val)))
        elif code in ("volume", "mute", "media"):
            await webos.command(ip, key, code, val)
        elif code.startswith("key_") and code[4:] in webos.BUTTONS:
            await _webos_press(cfg["id"], ip, key, webos.BUTTONS[code[4:]])
        else:
            raise HTTPException(400, f"unknown webos code {code}")
    except HTTPException:
        raise
    except (OSError, asyncio.TimeoutError) as e:     # could not reach it: off since the last poll
        raise HTTPException(409 if code != "power" else 503, off if code != "power" else f"The TV does not answer. Is it on and on the network? ({type(e).__name__})")
    except Exception as e:
        raise HTTPException(503, f"The TV refused the command: {str(e) or type(e).__name__}")
    core.log.info(f"[control] {cfg['name']}/{code}={val} via webos")
    _webos_kick(cfg["id"], bool(val) if code == "power" else None)   # power: wait for exactly that


_WEBOS_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}")


def _webos_value(cfg: dict, code: str, val):
    """The value a code takes, or 400: input / app an id (or a name of the device's lists), volume
    0-100, mute and power on/off, media one of the player keys."""
    name = cfg.get("name") or cfg["id"]
    if code in ("input", "app"):
        known = cfg.get("_webos_inputs" if code == "input" else "_webos_apps") or {}
        v = str(val).strip() if isinstance(val, (str, int)) and not isinstance(val, bool) else ""
        if v in known or _WEBOS_ID.fullmatch(v):
            return v
        raise HTTPException(400, f"{name}: {code} {val!r} is not a known name or an id (letters, digits, _.:-)")
    if code == "volume":
        return tvbase.volume(name, val)
    if code in ("mute", "power"):                  # "off" is a string: never truthy here
        return tvbase.on_off(name, code, val)
    if code.startswith("key_"):
        if code[4:] not in webos.BUTTONS:
            raise HTTPException(400, f"{name}: no remote key {code[4:]!r}")
        return True
    if code == "media" and str(val) not in webos.MEDIA:
        raise HTTPException(400, f"{name}: media is one of {', '.join(sorted(webos.MEDIA))}, not {val!r}")
    return val


@core.app.post("/api/webos/{dev_id}/pair")
async def webos_pair(dev_id: str):
    cfg = tvbase.find("webos", dev_id)
    if not cfg or cfg.get("transport") != "webos":
        raise HTTPException(404, "unknown webos device")
    if _keys_broken:
        raise HTTPException(503, f"{WEBOS_KEYS_PATH.name} is unreadable: fix it (or remove it) and restart first")
    try:
        key = await webos.pair(_webos_host(cfg))
    except Exception as e:
        raise HTTPException(503, f"The TV did not pair: switch it on, press Pairing again and accept on the TV ({str(e) or type(e).__name__})")
    def keep():
        with core.settings_lock:
            _webos_keys[dev_id] = key
            try:
                tvbase.save_keys(WEBOS_KEYS_PATH, _webos_keys)
            except Exception as e:
                # the TV hands out a new key only after another confirmation on its screen: say it now
                core.log.warning(f"[webos] pair key NOT persisted: {e}")
                return {"ok": True, "paired": True, "persisted": False, "warning": f"key not saved to disk: {e}"}
        return {"ok": True, "paired": True, "persisted": True}
    out = await asyncio.to_thread(keep)             # an fsync under the lock: not on the event loop
    if not cfg.get("mac"):
        try:
            got = await webos.mac(_webos_host(cfg), key)
        except Exception as e:                      # the pairing stands; the MAC can be typed in Edit
            core.log.warning(f"[webos] {dev_id}: no MAC from the TV: {e}")
            got = ""
        if got:
            await asyncio.to_thread(_learn_mac, dev_id, got)
    return out


def _learn_mac(dev_id: str, mac: str):
    """A TV added without a MAC: the one it told at its pairing goes into its entry (power-on needs it)."""
    with _lock:
        entries = _read_json(DEVICES_PATH, [])
        d = _entry(entries, dev_id)
        if d is None or d.get("mac"):
            return
        d["mac"] = mac
        core.atomic_json_dump(DEVICES_PATH, entries, indent=1, ensure_ascii=False)
        tvbase.place(_as_me, "webos", _with_keys(d))


@core.app.get("/api/webos/tvs/{dev_id}/lists")
async def webos_lists(dev_id: str):
    """The TV's own inputs and apps ({id: label}) to pick from in Edit; when it does not answer, only those set."""
    cfg = tvbase.find("webos", dev_id)
    if not cfg or cfg.get("transport") != "webos":
        raise HTTPException(404, "unknown webos device")
    key = _webos_keys.get(dev_id)
    if key:
        try:
            got = await asyncio.wait_for(webos.lists(_webos_host(cfg), key), 15)
            return {"inputs": got["inputs"], "apps": got["apps"], "from_tv": True}
        except Exception:                            # off or refused: the lists that are set, said so
            pass
    return {"inputs": {}, "apps": {}, "from_tv": False, "why": "not paired" if not key else "the TV does not answer"}


def _row(d: dict) -> dict:
    return {"id": d["id"], "name": d.get("name") or d["id"], "host": d.get("host") or "", "live_host": _webos_host(d) or "",
            "mac": d.get("mac") or "", "wifi_host": d.get("wifi_host") or "", "wifi_mac": d.get("wifi_mac") or "", "paired": d["id"] in _webos_keys, "inputs": dict(d.get("_webos_inputs") or {}),
            "apps": dict(d.get("_webos_apps") or {})}


@core.app.get("/api/webos/tvs")
def webos_tvs(request: Request):
    """Settings -> TVs -> LG: every LG TV with its address, MAC, pairing, inputs and apps (the house token)."""
    core.house_token_only(request)
    return {"tvs": [_row(d) for d in _tvs()]}


class TvBody(core.Body):
    name: str = Field(min_length=1, max_length=60)
    host: str = Field(max_length=100)
    mac: str = Field("", max_length=17)
    wifi_host: str = Field("", max_length=64)       # a spare way in over Wi-Fi: used when its address does not answer
    wifi_mac: str = Field("", max_length=17)        # ... and woken too
    inputs: dict = {}
    apps: dict = {}


_HOST_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.\-]{0,98}")
_MAC_RE = re.compile(r"([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}")
_lock = threading.Lock()


def _pairs(m: dict, what: str) -> dict:
    """name -> id, at most 40, both short strings: the card's list of that kind."""
    if len(m) > 40 or not all(isinstance(k, str) and isinstance(v, str) and 0 < len(k) <= 40 and 0 < len(v) <= 120 for k, v in m.items()):
        raise HTTPException(400, f"{what}: up to 40 lines of name = id")
    return {k.strip(): v.strip() for k, v in m.items()}


@core.app.put("/api/webos/tvs/{dev_id}")
def webos_tv_put(dev_id: str, body: TvBody, request: Request):
    """Edit an LG TV: its devices.json entry is rewritten and the device updated (the input and app lists of its card)."""
    core.house_token_only(request)
    if not _HOST_RE.fullmatch(body.host.strip()):
        raise HTTPException(400, "address: an IP address or a host name")
    if body.mac.strip() and not _MAC_RE.fullmatch(body.mac.strip()):
        raise HTTPException(400, "MAC: aa:bb:cc:dd:ee:ff")
    inputs, apps = _pairs(body.inputs, "inputs"), _pairs(body.apps, "apps")
    with _lock:
        entries = _read_json(DEVICES_PATH, [])
        d = _entry(entries, dev_id)
        if d is None:
            raise HTTPException(404, "unknown LG TV")
        spare = tvbase.spare(body.wifi_host, body.wifi_mac)
        for k in ("wifi_host", "wifi_mac"):
            d.pop(k, None)
        d.update(name=core.check_name(body.name), host=body.host.strip(), mac=body.mac.strip().lower(), _webos_inputs=inputs, _webos_apps=apps, **spare)
        for c in d.get("controls") or []:
            if c.get("code") == "input":
                c["range"] = list(inputs)
            elif c.get("code") == "app":
                c["range"] = list(apps)
        core.atomic_json_dump(DEVICES_PATH, entries, indent=1, ensure_ascii=False)
        tvbase.place(_as_me, "webos", _with_keys(d))
    return {"tv": _row(tvbase.find("webos", dev_id))}


class NewTvBody(core.Body):
    name: str = Field(min_length=1, max_length=60)
    host: str = Field(max_length=100)
    mac: str = Field("", max_length=17)


# a new TV's lists until its own come after the pairing (Edit reads them from the TV)
NEW_INPUTS = {"HDMI 1": "HDMI_1", "HDMI 2": "HDMI_2", "HDMI 3": "HDMI_3"}
NEW_APPS = {"YouTube": "youtube.leanback.v4", "Netflix": "netflix"}


@core.app.post("/api/webos/tvs")
def webos_tv_add(body: NewTvBody, request: Request):
    """Add an LG TV (the tv plug-in's Add a TV): a devices.json entry with the usual controls, registered at once."""
    core.house_token_only(request)
    host, mac = body.host.strip(), body.mac.strip().lower()
    if not _HOST_RE.fullmatch(host):
        raise HTTPException(400, "address: an IP address or a host name")
    if mac and not _MAC_RE.fullmatch(mac):
        raise HTTPException(400, "MAC: aa:bb:cc:dd:ee:ff")
    name = core.check_name(body.name)
    with _lock:
        entries = _read_json(DEVICES_PATH, [])
        if not isinstance(entries, list):
            raise HTTPException(409, "devices.json is not a list: fix it first")
        if any(isinstance(e, dict) and e.get("transport") == "webos" and e.get("host") == host for e in entries):
            raise HTTPException(409, f"{host}: this TV is already added")
        base = "lg_" + (re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:30] or "tv") + "_" + host.split(".")[-1]
        dev_id, n = base, 2
        while dev_id in core.DEVICES or any(isinstance(e, dict) and e.get("id") == dev_id for e in entries):
            dev_id, n = f"{base}_{n}", n + 1
        d = {"id": dev_id, "name": name, "transport": "webos", "category": "tv", "model": "LG webOS", "host": host, "mac": mac,
             "_webos_inputs": dict(NEW_INPUTS), "_webos_apps": dict(NEW_APPS),
             "controls": [{"kind": "switch", "code": "power", "label": "Power"},
                          {"kind": "bright", "code": "volume", "label": "Volume", "min": 0, "max": 100},
                          {"kind": "switch", "code": "mute", "label": "Mute"},
                          {"kind": "setting_enum", "code": "input", "label": "Input", "range": list(NEW_INPUTS)},
                          {"kind": "setting_enum", "code": "app", "label": "App", "range": list(NEW_APPS)},
                          {"kind": "setting_enum", "code": "media", "label": "Media", "range": ["play", "pause", "stop"]}]}
        try:
            core.register_device(_with_keys(d))
        except ValueError as e:
            raise HTTPException(400, str(e))
        core.atomic_json_dump(DEVICES_PATH, entries + [d], indent=1, ensure_ascii=False)
    return {"tv": _row(core.DEVICES[dev_id])}


@core.app.delete("/api/webos/tvs/{dev_id}")
def webos_tv_delete(dev_id: str, request: Request):
    """Remove an LG TV: its devices.json entry and its pairing key go, and the device (a rule naming it is reported as gone)."""
    core.house_token_only(request)
    with _lock:
        entries = _read_json(DEVICES_PATH, [])
        keep = [e for e in entries if not (isinstance(e, dict) and e.get("id") == dev_id and e.get("transport") == "webos")] if isinstance(entries, list) else None
        if keep is None or len(keep) == len(entries):
            raise HTTPException(404, "unknown LG TV")
        core.atomic_json_dump(DEVICES_PATH, keep, indent=1, ensure_ascii=False)
        with core.settings_lock:
            if _webos_keys.pop(dev_id, None) is not None and not _keys_broken:
                tvbase.save_keys(WEBOS_KEYS_PATH, _webos_keys)
        if dev_id in core.DEVICES:
            core.remove_device(dev_id, "webos")
        tvbase.unpart(_as_me, "webos", {e.get("id") for e in keep if isinstance(e, dict) and e.get("transport") == "webos"})
    return {"ok": True}


def _health() -> list:
    entries = _read_json(DEVICES_PATH, [])
    tvs = [e for e in entries if isinstance(e, dict) and e.get("transport") == "webos" and isinstance(e.get("id"), str)] if isinstance(entries, list) else []
    return tvbase.health("webos", "LG webOS TV", _keys_broken and WEBOS_KEYS_PATH.name, tvs, lambda did: bool(_webos_keys.get(did)))


def _merged(old: str, new: str):
    """DEVICE_MERGED: an LG TV merged into another device is that device's part from now on (and after a restart)."""
    d = _entry(_read_json(DEVICES_PATH, []), old)
    if d is not None:
        tvbase.part(_as_me, "webos", _with_keys(d), new)


tvbase.wire("webos", _webos_apply, _webos_control, _health, lambda: {h: d.get("name") or d["id"] for d in _tvs() for h in (d.get("host"), d.get("wifi_host")) if h}, _merged)
core.STARTUP_TASKS.append(_webos_poller)
_own_name = core.own_names(lambda: _read_json(DEVICES_PATH, []), _entry,                  # one name: the TV's entry
                           lambda entries: core.atomic_json_dump(DEVICES_PATH, entries, indent=1, ensure_ascii=False), _lock)
