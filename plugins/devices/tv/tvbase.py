"""What the TV plug-ins (tizen, webos, androidtv) share: the pairing file, the values a command takes, the hop onto the
main loop, the settings -> devices sync, a TV merged into another device (that device's part), the health rows and
the wiring. Each plug-in keeps its own routes, files, polling and wake.

The core names a device's owner by the calling module: core calls go through the plug-in's own `as_me(fn, *a, **k)`."""
import asyncio
import json
import os
import re

from fastapi import HTTPException

import app as core

from . import KNOWN_HOSTS

ON, OFF = {"on", "true", "1"}, {"off", "false", "0"}
_parts: dict = {}           # transport -> {TV id: the device it was merged into}
_live: dict = {}            # (transport, TV id) -> the address that answered last (its cable one or its Wi-Fi one)
MAC_RE = re.compile(r"[0-9A-Fa-f]{2}([:-])[0-9A-Fa-f]{2}(\1[0-9A-Fa-f]{2}){4}")
HOST_RE = re.compile(r"[A-Za-z0-9.-]{1,64}")
_WAKE_MAC = re.compile(r"[0-9a-f]{2}([:-]?)[0-9a-f]{2}(\1[0-9a-f]{2}){4}")


# ---- a TV reachable two ways: its address (a cable) and a spare one over Wi-Fi (wifi_host, wifi_mac) ----
def spare(wifi_host: str, wifi_mac: str) -> dict:
    """The spare Wi-Fi way of a TV's settings, checked: {wifi_host?, wifi_mac?} (empty = none), or 400."""
    h, m = (wifi_host or "").strip(), (wifi_mac or "").strip().lower()
    if h and not HOST_RE.fullmatch(h):
        raise HTTPException(400, "wifi_host: an IP address or a host name")
    if m and not MAC_RE.fullmatch(m):
        raise HTTPException(400, "wifi_mac: aa:bb:cc:dd:ee:ff")
    return {k: v for k, v in (("wifi_host", h), ("wifi_mac", m)) if v}


def addresses(transport: str, t: dict, main=None) -> list:
    """Where to look for a TV, the one that answered last first: its address (`main`, else its host), its Wi-Fi one."""
    out = []
    for h in (_live.get((transport, t.get("id"))), main or t.get("host"), t.get("wifi_host")):
        if h and h not in out:
            out.append(h)
    return out


def host(transport: str, t: dict, main=None):
    """The address to talk to a TV now: the one that answered last, else its own."""
    a = addresses(transport, t, main)
    return a[0] if a else None


def answered(transport: str, dev_id: str, h: str):
    _live[(transport, dev_id)] = h


def first(transport: str, t: dict, look, main=None):
    """look(address) on each address of a TV until one answers (remembered); the last error when none does."""
    err = None
    for h in addresses(transport, t, main):
        try:
            out = look(h)
        except Exception as e:                       # noqa: BLE001 - the next address, else this error
            err = e
            continue
        answered(transport, t["id"], h)
        return out
    raise err or OSError("no address")


async def first_async(transport: str, t: dict, look, main=None):
    err = None
    for h in addresses(transport, t, main):
        try:
            out = await look(h)
        except Exception as e:                       # noqa: BLE001
            err = e
            continue
        answered(transport, t["id"], h)
        return out
    raise err or OSError("no address")


def macs(t: dict) -> list:
    """Every MAC a power-on wakes: the cable one and the Wi-Fi one (valid ones, once each)."""
    out = []
    for m in (t.get("mac"), t.get("wifi_mac")):
        m = m.strip().lower() if isinstance(m, str) else ""
        if not _WAKE_MAC.fullmatch(m):              # aa:bb:.., aa-bb-.. or aabb..: one separator all through
            continue
        h = re.sub("[:-]", "", m)
        m = ":".join(h[i:i + 2] for i in range(0, 12, 2))
        if m not in out:
            out.append(m)
    return out


# ---- the pairing file {dev_id: token or key} ----
def load_keys(path, tag: str):
    """(keys, broken). A file that exists but cannot be read is NOT empty: a pairing would rewrite it and every other
    TV would need its confirm on the screen again."""
    try:
        keys = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(keys, dict):
            raise ValueError("not an object")
        return keys, False
    except FileNotFoundError:
        return {}, False
    except (OSError, ValueError) as e:
        core.log.error(f"[{tag}] {path.name} unreadable ({type(e).__name__}): pairing is off until it is fixed")
        return {}, True


def save_keys(path, keys: dict):
    core.atomic_json_dump(path, keys)
    os.chmod(path, 0o600)


# ---- the value a command takes, or 400 ----
def volume(name: str, val) -> int:
    try:
        f = float(val) if not isinstance(val, bool) else None
        v = int(f) if f is not None and f.is_integer() else None       # 50, 50.0 and "50.0"; not 1.5
    except (TypeError, ValueError, OverflowError):
        v = None
    if v is None or not 0 <= v <= 100:
        raise HTTPException(400, f"{name}: volume is a whole number 0-100, not {val!r}")
    return v


def on_off(name: str, code: str, val) -> bool:
    s = str(val).strip().lower()
    if isinstance(val, bool) or s in ON | OFF:
        return val if isinstance(val, bool) else s in ON
    raise HTTPException(400, f"{name}: {code} is on or off, not {val!r}")


def value(t: dict, code: str, val, media, remote, media_names):
    """A TV of the settings (inputs, apps: name -> what the TV takes): volume 0-100, mute and power on/off, a known
    media, remote key, input or app. media_names: how the 400 lists the media keys."""
    name = t.get("name") or t["id"]
    if code == "volume":
        return volume(name, val)
    if code in ("mute", "power"):
        return on_off(name, code, val)
    if code == "media":
        if str(val) not in media:
            raise HTTPException(400, f"{name}: media is one of {', '.join(media_names)}, not {val!r}")
        return str(val)
    if code.startswith("key_") and code[4:] in remote:
        return True
    if code in ("input", "app"):
        known = t.get("inputs" if code == "input" else "apps") or {}
        if str(val) in known:
            return str(val)
        raise HTTPException(400, f"{name}: {code} {val!r} is not one of {', '.join(known) or 'none set'}")
    raise HTTPException(400, f"{name}: no channel {code!r}")


def apply(control, cfg, code, val):
    """The sync transport (bindings, timers, the scheduler run in worker threads): onto the main loop."""
    loop = core.main_loop
    if loop is None or not loop.is_running():
        raise HTTPException(503, "the event loop is not running")
    return asyncio.run_coroutine_threadsafe(control(cfg, code, val), loop).result(30)


# ---- a TV's live remote: its sockets kept open across key presses ----
# One session per (transport, dev_id, host, secret): opened by the first press, reused by the next ones (one at a time,
# a lock), pinged before a reuse after PING_AFTER_S idle, closed IDLE_S after the last press and when the TV reads off.
IDLE_S, PING_AFTER_S, PING_S = 60.0, 10.0, 1.5
_sessions: dict = {}
_closing: set = set()           # close tasks, held until done


class _Session:
    def __init__(self, loop):
        self.loop, self.lock, self.socks, self.used, self.timer = loop, asyncio.Lock(), [], 0.0, None
        self.opens = 0          # how many times it connected (the tests count)

    def live(self) -> bool:
        return bool(self.socks) and all(getattr(s, "close_code", None) is None for s in self.socks)

    async def answers(self) -> bool:
        try:
            for s in self.socks:
                await asyncio.wait_for(await s.ping(), PING_S)
            return True
        except Exception:                            # noqa: BLE001 - any failure: open a new one
            return False

    async def close(self):
        socks, self.socks = self.socks, []
        for s in socks:
            try:
                await s.close()
            except Exception:                        # noqa: BLE001
                pass
            finally:
                tr = getattr(s, "transport", None)
                if tr is not None:
                    tr.abort()

    def abort(self):
        """Dropped without awaiting (its loop is gone or another one)."""
        if self.timer:
            self.timer.cancel()
        socks, self.socks = self.socks, []
        for s in socks:
            tr = getattr(s, "transport", None)
            try:
                if tr is not None:
                    tr.abort()
            except RuntimeError:                     # its loop is closed: the sockets went with it
                pass

    async def shut(self):
        async with self.lock:
            await self.close()

    def arm(self):
        if self.timer:
            self.timer.cancel()
        self.timer = self.loop.call_later(IDLE_S, lambda: _spawn(self, self._idle()))

    async def _idle(self):
        async with self.lock:
            if self.loop.time() - self.used >= IDLE_S * 0.99:
                await self.close()


def _spawn(s: _Session, coro):
    t = s.loop.create_task(coro)
    _closing.add(t)
    t.add_done_callback(_closing.discard)


def _session(key: tuple) -> _Session:
    loop = asyncio.get_running_loop()
    s = _sessions.get(key)
    if s is None or s.loop is not loop:
        if s is not None:
            s.abort()
        s = _sessions[key] = _Session(loop)
    return s


async def press(key: tuple, opener, send):
    """Send over the TV's live session: opener() -> [sockets] connects (and closes what it opened when it fails),
    send(sockets) writes the press. A reused session that fails on the send is opened again and sent once more."""
    s = _session(key)
    async with s.lock:
        try:
            await _press(s, opener, send)
        except asyncio.CancelledError:              # timed out half way: the sockets are in an unknown state
            s.abort()
            raise


async def _press(s: _Session, opener, send):
    fresh = not s.live() or (s.loop.time() - s.used > PING_AFTER_S and not await s.answers())
    if fresh:
        await s.close()
        s.socks = list(await opener())
        s.opens += 1
    try:
        await send(s.socks)
    except Exception:                            # noqa: BLE001 - ConnectionClosed, OSError: the TV dropped it
        await s.close()
        if fresh:
            raise
        s.socks = list(await opener())
        s.opens += 1
        await send(s.socks)
    s.used = s.loop.time()
    s.arm()


def drop(transport: str, dev_id: str):
    """Close the TV's sessions (it reads off, was removed, was paired again); safe from any thread."""
    for key in [k for k in _sessions if k[:2] == (transport, dev_id)]:
        s = _sessions.pop(key)
        if s.loop.is_closed() or not s.loop.is_running():
            s.abort()
        else:
            if s.timer:
                s.timer.cancel()
            s.loop.call_soon_threadsafe(_spawn, s, s.shut())


# ---- the TVs -> devices of the house; a TV merged into another device is its part ----
def part(as_me, transport: str, dev: dict, host: str):
    """The TV's channels join the device it was merged into (one physical thing = one device); a command to one of
    them reaches this transport with the TV's own settings (its id first). Its pairing stays under its id."""
    cfg = {k: v for k, v in dev.items() if k != "controls"}
    as_me(core.extend_device, host, transport, dev.get("controls") or [], transport,
          info={"tv": dev["id"], "model": dev.get("model") or ""}, cfg=cfg)
    _parts.setdefault(transport, {})[dev["id"]] = host


def place(as_me, transport: str, dev: dict):
    """A TV as a device of its own (registered or replaced), or the part of the device it was merged into."""
    host = core.merged(dev["id"])
    if host and dev["id"] not in core.DEVICES:
        return part(as_me, transport, dev, host)
    return as_me(core.update_device if dev["id"] in core.DEVICES else core.register_device, dev)


def unpart(as_me, transport: str, live: set):
    """A part whose TV is gone from the settings, or no longer merged there, leaves its device."""
    parts = _parts.setdefault(transport, {})
    for did, host in list(parts.items()):
        if did not in live or core.merged(did) != host:
            parts.pop(did)
            as_me(core.drop_part, host, transport)


def _part_cfg(transport: str, dev_id: str):
    host = (_parts.get(transport) or {}).get(dev_id)
    p = (core.PARTS.get(host) or {}).get(transport) if host else None
    return p["cfg"] if p and p["cfg"].get("id") == dev_id else None


def parted(transport: str) -> list:
    """The settings of this transport's TVs that are another device's part (each as its device would be, no controls)."""
    return [c for c in (_part_cfg(transport, did) for did in list(_parts.get(transport) or {})) if c]


def find(transport: str, dev_id: str):
    """A TV of this transport: its device, or the settings of its part when it was merged into another device."""
    d = core.DEVICES.get(dev_id)
    return d if d and d.get("transport") == transport else _part_cfg(transport, dev_id)


def sync(as_me, transport: str, tvs: list, device, forget):
    """The TVs of the settings -> devices of the house: new ones registered, changed ones replaced, removed ones
    dropped (forget(id): the plug-in's own memory of it); a merged one is its device's part."""
    live = {t["id"] for t in tvs}
    for did in [k for k, d in list(core.DEVICES.items()) if d.get("transport") == transport and k not in live]:
        as_me(core.remove_device, did, transport)
        forget(did)
    unpart(as_me, transport, live)
    for t in tvs:
        try:
            place(as_me, transport, device(t))
        except ValueError as e:
            core.log.error(f"[{transport}] {t['id']!r} skipped: {e}")


def store(transport: str, dev_id: str, st: dict):
    """core.store_status; a TV that is a part also gives its values to its device, for the channels the part owns.
    A TV that reads off loses its live remote session."""
    if (st.get("values") or {}).get("power") is False:
        drop(transport, dev_id)
    core.store_status(dev_id, st)
    host = (_parts.get(transport) or {}).get(dev_id)
    d = core.DEVICES.get(host) if host else None
    if not d:
        return
    own = {c: v for c, v in (st.get("values") or {}).items() if (d.get("_ctl", {}).get(c) or {}).get("_part") == transport}
    if own:
        cur = core.status_copy(host, {"values": {}, "raw": {}})
        cur.setdefault("values", {}).update(own)
        core.store_status(host, cur, report=False)       # a part says nothing about its device's life


# ---- health and wiring ----
def health(tag: str, title: str, broken_file, tvs, paired) -> list:
    """broken_file: the pairing file's name when it cannot be read; one warn row per TV not paired (paired(id))."""
    rows = []
    if broken_file:
        rows.append(core.health_row(tag, "bad", title, "{0} is unreadable: pairing is off", "Fix or remove it, then restart",
                                    [broken_file]))
    for t in tvs:
        if not paired(t["id"]):
            rows.append(core.health_row(f"{tag}:{t['id']}", "warn", title, "{0}: not paired", "Pair it on the TVs page",
                                        [t.get("name") or t["id"]], link="tv"))
    return rows


def wire(transport: str, sync_apply, control, health_fn, hosts, merged=None):
    """The hooks every TV plug-in sets: its transport, its health rows, the "wakes" field (the tv plug-in's hold while
    a TV wakes), the hosts Add a TV says are added, and merged(old, new) after a merge (DEVICE_MERGED)."""
    core.TRANSPORTS[transport] = lambda cfg, code, val, kind: sync_apply(cfg, code, val)
    core.ASYNC_CONTROL[transport] = control
    core.HEALTH_CHECKS.append(health_fn)
    if "wakes" not in core.DEVICE_FIELDS:
        core.DEVICE_FIELDS.append("wakes")
    KNOWN_HOSTS.append(hosts)
    if merged:
        core.DEVICE_MERGED.append(merged)
