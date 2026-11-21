"""Zigbee through zigbee2mqtt: the devices of the coordinator's retained bridge/devices become
devices of transport "z2m" (their friendly_name is the id), controlled via zigbee2mqtt/<name>/set,
state from zigbee2mqtt/<name>. Pairing, renaming the key and removing are routes under /api/zigbee/.
The zigbee2mqtt container, its broker account and secret.yaml come from setup/."""
import asyncio
import collections
import json
import os
import queue
import pathlib
import re
import secrets
import socket
import threading
import time
from typing import Optional

import urllib.error
import urllib.parse
import urllib.request

from fastapi import HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response
from pydantic import Field

import app as core

PLUGIN = {"name": "Zigbee", "version": "2.0.0", "icon": "network",
          "title": "Zigbee",
          "description": ("The Zigbee network through zigbee2mqtt: the gateway, pairing and renaming "
                          "sensors, switches and remotes."),
          "menu_group": "devices",
          "menu_order": 20,
          "menu_title": "Zigbee",
          "menu_expl": "The gateway, its devices, pairing"}
TRANSPORT = "z2m"
NS = "zigbee2mqtt"
log = core.log

_serial = os.environ.get("Z2M_SERIAL")
ENABLED = _serial is None or _serial.strip().strip("\"'").lower() not in ("", "none")

_seen: dict = {}         # friendly_name -> monotonic of its last live frame (retained replays do not count)
_asked: dict = {}        # did -> monotonic of the last /get sent to it
GET_SKIP_SEC = 90
GET_BACKOFF_SEC = 600    # an unanswered /get: a 10 s ZCL timeout on a weak link, so not every cycle
_last_action: dict = {}
_gone: dict = {}         # did -> monotonic of its removal: its kept state is a rejoin's only within GONE_KEEP_SEC
_gone_dev: dict = {}     # did -> {"dev": its record, "left": monotonic}, until it is back or gone for good (DEVICE_REMOVED)
_list_suspect = False    # the last device list was empty or lost half: nobody is told a device is gone meanwhile
GONE_KEEP_SEC = 600
GONE_PATH = core.plugin_data("zigbee") / "gone.json"     # the gone records with wall-clock leave times: a restart keeps them
_gone_saved = None
_loaded = False
_sync_lock = threading.Lock()
_devices_cv = threading.Condition()
_bridge_online = None    # zigbee2mqtt/bridge/state: True / False / None = not heard yet
_bridge_since = None     # when it last changed (wall clock)
_bridge_info: dict = {}  # zigbee2mqtt/bridge/info: coordinator, network, serial (the gateway page)
_pairing = {"active": False, "until": 0.0}
_pairing_found: dict = {}
_pairing_lock = threading.Lock()
PERMIT_JOIN_SEC = 254

# A device that stops answering (Settings -> Zigbee -> Not answering): asks and set/get failures counted per device,
# one owner notice with the steps, Open for pairing on its card, and a rate-limited join window for a lost router.
ASK_ANSWER_S = 30        # a /get with no live frame within this long failed (z2m: a 10 s ZCL timeout plus retries)
DOWN_ASK_S = 120         # the re-ask period of a device that failed (GET_SKIP_SEC < this < GET_BACKOFF_SEC)
HUMAN_EXTEND_S = 10      # z2m's permit_join_end later than our window by more than this: someone extended it
REACH_PATH = core.plugin_state("zigbee") / "reach.json"
REACH_DEFAULTS = {"fails": 2, "notify": True, "notify_min": 15, "heal": True, "heal_min": 10, "window_s": 180, "every_min": 30}
REACH_BOUNDS = {"fails": (1, 10), "notify_min": (1, 1440), "heal_min": (1, 1440), "window_s": (30, PERMIT_JOIN_SEC),
                "every_min": (5, 1440)}
_FAIL_RE = re.compile(r"Publish '(set|get)' '[^']*' to '(.+?)' failed")
ZB_LOST_ROUTER = ("{0} ({1}) is not answering for {2} min. Hold the plug's button about 5 s until it blinks fast, then press "
                  "Open for pairing on its card or in Settings - Zigbee - Not answering.")
ZB_LOST_END = ("{0} ({1}) is not answering for {2} min. Press its button (or replace the battery) until it blinks fast, then "
               "press Open for pairing on its card or in Settings - Zigbee - Not answering.")
ZB_BACK = "{0} ({1}) answers again."
ZB_BRIDGE_LOST = "Zigbee is offline for {0} min: no device of it can be reached."
ZB_BRIDGE_BACK = "Zigbee is back."
_reach_lock = threading.RLock()
_cfg: dict = {"reach": dict(REACH_DEFAULTS)}
_reach: dict = {}        # did -> {fails, ask (wall), down (wall), by: home | z2m, told}
_heal = {"until": 0.0, "last": 0.0, "for": [], "open": False, "why": ""}     # our one join window (card or heal)
_heals = collections.deque(maxlen=20)                                         # the last windows, for the page
_bridge_told = False
_restart_close = False   # a window of ours was open when home stopped: the first tick closes it
_reach_saved = None

_SENSOR_LABELS = {
    "occupancy":   ("Motion", ""),
    "illuminance": ("Illuminance", "lx"),
    "temperature": ("Temperature", "\u00b0C"),
    "humidity":    ("Humidity", "%"),
    "contact":     ("Contact", ""),
    "water_leak":  ("Water leak", ""),
    "smoke":       ("Smoke", ""),
    "gas":         ("Gas", ""),
    "vibration":   ("Vibration", ""),
    "tamper":      ("Tamper", ""),
    "presence":    ("Presence", ""),
    "pressure":    ("Pressure", ""),
    "co2":         ("CO2", ""),
    "voc":         ("Air quality", ""),
    "pm25":        ("Fine dust", ""),
    "soil_moisture": ("Soil moisture", ""),
    "power":       ("Power", ""),
    "energy":      ("Energy", ""),
    "voltage":     ("Voltage", ""),
    "current":     ("Current", ""),
    "battery_low": ("Battery low", ""),
    "carbon_monoxide": ("Carbon monoxide", ""),
    "rain":        ("Rain", ""),
}

# the name a new device gets from what it is (its exposes), not its model code: the first match wins
_KIND_TYPES = (("light", "Light"), ("cover", "Curtain"), ("climate", "Thermostat"), ("lock", "Lock"), ("fan", "Fan"),
               ("switch", "Switch"))
_KIND_PROPS = (("action", "Wireless button"), ("smoke", "Smoke sensor"), ("water_leak", "Leak sensor"),
               ("contact", "Door sensor"), ("occupancy", "Motion sensor"), ("presence", "Presence sensor"),
               ("vibration", "Vibration sensor"), ("temperature", "Thermometer"), ("illuminance", "Light sensor"))


def kind_name(exposes) -> str:
    """'Light', 'Wireless button', 'Door sensor'... from a z2m definition's exposes; '' when nothing is known."""
    types = {e.get("type") for e in exposes or []}
    props = {e.get("property") for e in exposes or []}
    for t, name in _KIND_TYPES:
        if t in types:
            return name
    for p, name in _KIND_PROPS:
        if p in props:
            return name
    return "Sensor" if props - {None, "linkquality", "battery"} else ""


# ---- automatic names: "<Room> <kind>" ("Hallway motion sensor"); one follows its device to another room, a typed one never changes ----
def _words(lang: str) -> dict:
    try:
        return json.loads((pathlib.Path(__file__).parent / "i18n.json").read_text(encoding="utf-8")).get(lang) or {}
    except (OSError, ValueError):
        return {}


def auto_name(kind: str, room: str = "", lang: str = "") -> str:
    """The name the house gives a device of `kind`: "Hallway motion sensor" in a room, "Motion sensor" in none; '' with no kind."""
    if not kind:
        return ""
    word = _words(lang or core.house_lang()).get(kind, kind)
    if room and len(word) > 1 and not word[1].isupper():          # "IR blaster" keeps its capitals
        word = word[0].lower() + word[1:]
    return f"{room} {word}" if room else word


def is_auto_name(name: str, kind: str, rooms=()) -> bool:
    """A name the house gave (in English or the house language, maybe numbered) or zigbee2mqtt's 0x... address: never one typed."""
    base = re.sub(r" \d+$", "", (name or "").strip())
    if re.fullmatch(r"0x[0-9a-fA-F]+", base):
        return True
    return bool(kind) and any(base == auto_name(kind, r, lg) for lg in {"en", core.house_lang()} for r in ("", *rooms))


def free_name(base: str, did: str = "") -> str:
    """`base`, numbered when another device has that name or key already."""
    taken = {k for k in core.DEVICES if k != did} | {d.get("name") for k, d in list(core.DEVICES.items()) if k != did}
    name, n = base, 2
    while name in taken:
        name, n = f"{base} {n}", n + 1
    return name


def on_room_move(did: str, old_rooms: list, new_room: str) -> None:
    """A device came into a room: its automatic name follows the room; a name the user typed stays."""
    d = core.DEVICES.get(did) or {}
    kind = d.get("z2m_kind") or ""
    if d.get("transport") != TRANSPORT or not kind or not is_auto_name(d.get("name"), kind, old_rooms):
        return
    want = auto_name(kind, new_room)
    if re.sub(r" \d+$", "", d.get("name") or "") == want:
        return                                   # named for this room already (the pairing did it)
    core.set_device_name(did, free_name(want, did))


def _cli():
    return core.mqtt_client


def _need_bridge():
    if _cli() is None:
        raise HTTPException(503, "MQTT bridge not connected")
    if _bridge_online is False:
        raise HTTPException(503, "zigbee2mqtt is offline")


def _chan_label(raw: str) -> str:
    """Channel suffix of a multi-gang property -> a short label: '_l2' -> '2', '_left' -> 'left'.
    Dimmers use l1/l2/..., the switch modules in houses left/center/right: both survive."""
    s = raw.lstrip("_")
    if len(s) > 1 and s[0] == "l" and s[1:].isdigit():
        return s[1:]
    return s


def controls_from_exposes(exposes):
    """Channels of a z2m definition. Brightness by prefix (a 2-gang dimmer has brightness_l1/_l2;
    min_/max_brightness are config), read-only top-level binary/numeric exposes are sensors
    (writable ones, access bit 2, are device config), linkquality is signal meta."""
    controls = []
    for e in exposes or []:
        etype = e.get("type")
        if etype in ("switch", "light"):
            for f in e.get("features", []):
                p = f.get("property")
                if not p:
                    continue
                if f.get("type") == "binary" and str(p).startswith("state"):
                    controls.append({"kind": "switch", "code": p,
                                     "label": _chan_label(str(p)[len("state"):])})
                elif f.get("type") == "numeric" and str(p).startswith("brightness"):
                    sfx = _chan_label(str(p)[len("brightness"):])
                    controls.append({"kind": "bright", "code": p,
                                     "label": f"Brightness {sfx}" if sfx else "Brightness",
                                     "min": 0,
                                     "max": int(f.get("value_max") or 254)})
        elif etype == "enum" and e.get("property") == "action":
            controls.append({"kind": "trigger_text", "code": "action",
                             "label": "Buttons", "ro": True, "values": e.get("values") or []})
        elif etype == "numeric" and e.get("property") == "battery":
            controls.append({"kind": "sensor", "code": "battery",
                             "label": "Battery", "unit": "%", "scale": 1, "ro": True,
                             "vtype": "num"})
        elif (etype in ("binary", "numeric") and e.get("property")
              and e.get("property") != "linkquality" and not (e.get("access", 0) & 2)):
            p = e["property"]
            label, unit = _SENSOR_LABELS.get(p, (p.replace("_", " ").capitalize(), ""))
            controls.append({"kind": "sensor", "code": p, "label": label,
                             "unit": unit, "scale": 1, "ro": True,
                             "vtype": "bool" if etype == "binary" else "num"})
    return controls


def device_from_z2m(z) -> "dict | None":
    """One entry of bridge/devices as a core device dict; None for the coordinator or a name with
    / (a sub-topic in z2m, two path segments in the REST API) or | (the separator of rule ids).
    A device z2m failed to identify exposes linkquality only: registered anyway (Other, a signal
    readout, `unsupported`), or a fresh pairing would vanish without a way to remove it. An
    EF00-only (manuSpecificTuya) device has nothing readable: never /get it (_skip_get)."""
    fname = z.get("friendly_name")
    if not fname or z.get("type") == "Coordinator":
        return None
    if "/" in fname or "|" in fname:
        log.warning(f"[z2m] '{fname}' skipped: rename it in zigbee2mqtt without '/' or '|'")
        return None
    defn = z.get("definition") or {}
    controls = core.safe_controls(fname, controls_from_exposes(defn.get("exposes")))
    clusters = set()
    for ep in (z.get("endpoints") or {}).values():
        clusters.update((ep.get("clusters") or {}).get("input") or [])
    skip_get = "manuSpecificTuya" in clusters and not clusters & {"genOnOff", "genLevelCtrl"}
    unsupported = not controls
    if unsupported:
        controls = [{"kind": "sensor", "code": "linkquality",
                     "label": "Signal", "unit": "lqi", "scale": 1, "ro": True, "vtype": "num"}]
    has_ctrl = any(c["kind"] in ("switch", "bright") for c in controls)
    has_action = any(c["kind"] == "trigger_text" for c in controls)
    category = "switch" if has_ctrl else ("button" if has_action else "sensor")
    return {"id": fname, "name": fname, "transport": TRANSPORT,
            "ieee": z.get("ieee_address"), "model": defn.get("model"), "vendor": defn.get("vendor"),
            "description": defn.get("description"),
            "category": category, "controls": controls, "unsupported": unsupported,
            "z2m_kind": kind_name(defn.get("exposes")), "_skip_get": skip_get, "_z2m_router": z.get("type") == "Router"}


def _register(z) -> bool:
    """Add or update one device. A paired device counts as online (battery remotes only talk on
    a press); bridge/devices is no news about THIS device, so its availability stays in force."""
    d = device_from_z2m(z)
    if d is None:
        return False
    did = d["id"]
    cur = core.DEVICES.get(did)
    try:
        if cur is None:
            left = _gone.pop(did, None)
            _gone_dev.pop(did, None)            # back: not gone, whatever an older list or the last run said
            if left is not None and time.monotonic() - left > GONE_KEEP_SEC:
                with core.cache_lock:          # a different device under an old name: nothing of the old one
                    core.status_cache.pop(did, None)
            core.register_device(d)
        elif cur.get("transport") == TRANSPORT:
            core.update_device(d)
        else:
            log.warning(f"[z2m] '{did}' skipped: the id is taken by a {cur.get('transport')} device; rename one of them")
            return False
    except ValueError as e:
        log.warning(f"[z2m] '{did}' skipped: {e}")
        return False
    prev = core.status_copy(did, {"values": {}, "raw": {}})
    if prev.get("waiting") and _bridge_online is not False:   # since the start: its own word decides
        core.mqtt_publish_state(did)   # the mirror says so too (not yesterday's retained online)
        return True
    prev["online"] = prev.get("availability", "online") == "online" and _bridge_online is not False
    prev.pop("stale", None)
    core.store_status_exact(did, prev)
    return True


def sync_devices(devs) -> int:
    """Register every device of `devs`, drop the z2m devices no longer in it (left or renamed). Called under _sync_lock;
    the caller sweeps after letting it go (_sweep_gone tells the plug-ins)."""
    global _list_suspect
    present = set()
    for z in devs:
        if _register(z):
            present.add(z.get("friendly_name"))
    had = _z2m_ids()
    missing = [k for k in had if k not in present]
    known = set(had) | set(_gone_dev)                     # a record still waiting (this run's or the last's) is a device we know
    lacks = [k for k in known if k not in present]
    _list_suspect = bool(lacks) and (not present or len(lacks) * 2 > len(known))   # an empty or half list: a wrong volume, a restore
    if _list_suspect:
        log.warning(f"[z2m] the device list lacks {len(lacks)} of {len(known)} known devices: nobody is told they are gone")
    now = time.monotonic()
    for did in missing:
        if not _list_suspect:
            _gone_dev[did] = {"dev": dict(core.DEVICES.get(did) or {"id": did, "transport": TRANSPORT}), "left": now}
        core.remove_device(did, TRANSPORT, keep_state=True)   # a leave-and-rejoin or a relink keeps the last values
        _gone[did] = now
    _save_gone()
    return len(present)


def _save_gone():
    """Write the gone records when they changed (under _sync_lock): {did: {"left": epoch, "dev": record}}."""
    global _gone_saved
    mono, wall = time.monotonic(), time.time()
    snap = {did: {"left": round(wall - (mono - g["left"]), 1), "dev": g["dev"]} for did, g in _gone_dev.items()}
    if _gone_saved is not None and set(snap) == _gone_saved:
        return
    try:
        core.atomic_json_dump(GONE_PATH, snap, ensure_ascii=False, default=str)
        _gone_saved = set(snap)
    except OSError as e:
        log.warning(f"[z2m] {GONE_PATH.name} not saved: {e}")


def _load_gone():
    """At start: the gone records of the last run, their time counted on. Only _gone_dev: a device in the first list is
    back (no state wiped), and the sweep tells the plug-ins only after a list that is not suspect."""
    global _gone_saved
    try:
        snap = json.loads(GONE_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return
    except (OSError, ValueError) as e:
        log.warning(f"[z2m] {GONE_PATH.name} unreadable, ignored: {e}")
        return
    if not isinstance(snap, dict):
        log.warning(f"[z2m] {GONE_PATH.name} is not an object, ignored")
        return
    mono, wall = time.monotonic(), time.time()
    for did, g in snap.items():
        if isinstance(g, dict) and isinstance(g.get("dev"), dict) and isinstance(g.get("left"), (int, float)):
            _gone_dev[did] = {"dev": g["dev"], "left": mono - max(0.0, wall - g["left"])}
    _gone_saved = set(_gone_dev)


def _sweep_gone(now: float = None) -> list:
    """A device out of the z2m list for GONE_KEEP_SEC and not back (a rejoin or a rename brings it back sooner) left for good: the
    plug-ins hear DEVICE_REMOVED once, outside the lock (a plug-in may wait on the broker); none while the last list is suspect."""
    now = time.monotonic() if now is None else now
    done = []
    with _sync_lock:                                      # the minute loop and an unpair race a bridge/devices sync
        for did, g in list(_gone_dev.items()):
            if did in core.DEVICES:
                del _gone_dev[did]
            elif not _list_suspect and now - g["left"] > GONE_KEEP_SEC:
                done.append((did, _gone_dev.pop(did)["dev"]))
        _save_gone()
    for did, dev in done:
        for fn in list(core.DEVICE_REMOVED):
            try:
                fn(dev)
            except Exception as e:                        # noqa: BLE001  one plug-in must not stop the others
                log.error(f"[z2m] on-removed {getattr(fn, '__name__', fn)}: {e}")
    return [did for did, _ in done]


async def _sweep_loop():
    while True:
        await asyncio.sleep(60)
        if _loaded:                                       # a record restored at start waits for the first device list
            await asyncio.to_thread(_sweep_gone)          # a sync may hold the lock: not on the event loop
        try:
            await asyncio.to_thread(_reach_tick)
        except Exception as e:                            # noqa: BLE001  the loop must go on
            log.error(f"[z2m] reach tick: {type(e).__name__}: {e}")


def _mark_loaded():
    global _loaded
    _loaded = True
    core.registry_ready("zigbee")


def load_devices():
    """The retained device list once, on a short-lived client: the first direct pull at start.
    The main client applies bridge/devices too; whichever comes first wins."""
    if core.paho is None:
        return
    if not ENABLED:
        log.info("[z2m] no zigbee2mqtt (Z2M_SERIAL empty or none): skipping the device list")
        return
    box = queue.Queue()
    cli = core.paho.Client(core.paho.CallbackAPIVersion.VERSION2, client_id=f"home-z2m-loader-{secrets.token_hex(3)}")
    cli.on_message = lambda c, u, m: box.put((m.topic, m.payload))
    try:
        core.mqtt_auth(cli).connect(core.MQTT_HOST, core.MQTT_PORT, keepalive=10)
        cli.subscribe(f"{NS}/bridge/devices")
        cli.subscribe(f"{NS}/bridge/state")
        cli.loop_start()
        end = time.time() + 8
        while True:
            topic, payload = box.get(timeout=max(0.1, end - time.time()))
            if topic.endswith("/state"):
                if b"offline" in payload:
                    log.warning("[z2m] zigbee2mqtt reports offline: devices load when it is back")
                    return
                continue
            devs = json.loads(payload.decode("utf-8", "replace"))
            break
    except queue.Empty:
        log.warning("[z2m] no zigbee2mqtt/bridge/devices within 8 s (zigbee2mqtt down or still starting)")
        return
    except Exception as e:
        log.warning(f"[z2m] device load failed: {e!r}")
        return
    finally:
        try:
            cli.loop_stop(); cli.disconnect()
        except Exception:                         # noqa: BLE001  closing a one-off client: what it says no longer matters
            pass
    with _sync_lock:
        if _loaded:
            log.info("[z2m] device list already live from the broker; the loader's copy is not needed")
            return
        n = sync_devices(devs)
        _mark_loaded()
    _sweep_gone()
    log.info(f"[z2m] registered {n} devices")


def wait_devices(pred, timeout: float = 8.0) -> bool:
    """Wait until pred() holds after zigbee2mqtt republished its device list (a rename, a leave);
    a bridge that is down will not answer, so no wait then."""
    end = time.time() + timeout
    with _devices_cv:
        while not pred() and _bridge_online is not False:
            left = end - time.time()
            if left <= 0:
                break
            _devices_cv.wait(left)
    return pred()


def on_message(parts, payload, retain):
    if len(parts) == 3 and parts[2] == "availability":
        on_availability(parts[1], payload, retain)
    elif len(parts) >= 2 and parts[1] == "bridge":
        on_bridge(parts, payload)
    else:
        on_state(parts, payload, retain)


def _ingest(name, cfg, d, retain):
    """State values of a frame into the cache. A frame means alive, unless availability said
    offline and this is only the retained copy, or zigbee2mqtt itself is down. Auto-off windows
    arm on OFF<->ON edges of ANY turn-on; a retained ON after our downtime arms one too."""
    values, raw = {}, {}
    for c in cfg["controls"]:
        code = c["code"]
        if c["kind"] == "trigger_text" or code not in d:
            continue
        rawv = d[code]
        values[code] = ((rawv == "ON") if isinstance(rawv, str) else bool(rawv)) if c["kind"] == "switch" else rawv
        raw[code] = rawv
    if not values:
        return
    prev = core.status_copy(name, {})
    prev_vals = prev.get("values") or {}
    avail = prev.get("availability")
    if (retain and avail == "offline") or _bridge_online is False:
        online = False
    else:
        online, avail = True, (avail and "online")
    st = {"online": online, "values": {**prev_vals, **values}, "raw": {**(prev.get("raw") or {}), **raw}}
    if avail:
        st["availability"] = avail
    if not online and prev.get("no_reply"):          # still the house's own "not answering" mark
        st["no_reply"] = True
    if online:
        # a z2m frame carries every exposed channel: only the ones that changed answer a command in flight
        core.store_status(name, st, codes={c for c in values if values[c] != prev_vals.get(c)})
    else:
        core.store_status_exact(name, st)
    if not retain:
        core.fire_sensor_triggers(name, cfg, values)
    for c in cfg["controls"]:
        code = c["code"]
        if c.get("kind") != "switch" or code not in values:
            continue
        newv = bool(values[code])
        if code in prev_vals and bool(prev_vals[code]) == newv:
            continue
        if not retain:
            core.inching_hook(name, code, newv)
        elif newv and not core.deferred_active(f"inch|{name}/{code}"):
            core.inching_hook(name, code, True)


def on_state(parts, payload, retain=False):
    """zigbee2mqtt/<friendly_name>: state into the cache; a button `action` into the rule engine
    (src=friendly_name, code="action", gesture=<action>). Only names zigbee2mqtt registered: anyone
    with its account could otherwise invent devices or pose as a generic one and fire its rules.
    An action comes empty on republishes, stale when retained, and twice for one press."""
    if len(parts) != 2 or parts[1] == "bridge":
        return
    name = parts[1]
    try:
        d = core.json_state(payload.decode("utf-8", "replace"))
    except ValueError:                            # not a state frame
        return
    cfg = core.DEVICES.get(name)
    if not isinstance(d, dict) or (cfg or {}).get("transport") != TRANSPORT:
        return
    if not retain:
        _seen[name] = time.monotonic()
    _ingest(name, cfg, d, retain)
    if not retain:
        _note_ok(name, time.time())
    action = d.get("action")
    if not action or retain:
        return
    now = time.time()
    last = _last_action.get(name)
    if last and last[0] == action and now - last[1] < 0.8:
        return
    _last_action[name] = (action, now)
    with core.events_lock:
        core.events[name].append({"ts": now, "code": "action", "value": action, "t": int(now)})
    cur = core.status_copy(name, {"online": True, "values": {}, "raw": {}})
    cur["online"] = True
    cur["last_event_ts"] = now
    cur["last_event"] = {"code": "action", "value": action}
    core.store_status(name, cur)
    core.bg.submit(core.safe_execute_binding, name, "action", str(action))


def on_availability(name: str, payload: bytes, retain: bool = False):
    """z2m 2.x: {"state": "online"|"offline"}; older: a bare word. zigbee2mqtt saying a device is
    gone is not a guess: stored without the grace period. A retained "online" is old news: it
    does not lift the house's own "not answering" mark."""
    if (core.DEVICES.get(name) or {}).get("transport") != TRANSPORT:
        return
    raw = payload.decode("utf-8", "replace").strip()
    if not raw:                                     # a retained message cleared: no word about it
        return
    try:
        raw = (json.loads(raw) or {}).get("state", raw) if raw.startswith("{") else raw
    except ValueError:
        pass
    cur = core.status_copy(name, {"values": {}, "raw": {}})
    said = str(raw).lower() == "online"
    cur["availability"] = "online" if said else "offline"
    cur["online"] = said and _bridge_online is not False     # its bridge down: its own word does not reach
    cur.pop("stale", None)
    now, keep = time.time(), False
    if said:
        cur.pop("no_reply", None)
        with _reach_lock:
            r = _reach.get(name)
            keep = bool(retain and r and r["down"] and r["by"] == "home")
        if keep:
            cur.update(availability="offline", online=False, no_reply=True)
    core.store_status_exact(name, cur)
    if said and not keep:
        _note_ok(name, now)
    elif not said:
        fx = []
        with _reach_lock:
            if not _rec(name)["down"]:
                _mark_down(name, now, "z2m", "zigbee2mqtt availability", fx)
        _flush(fx)


def _z2m_ids():
    """The devices this plug-in registered (another plug-in may use transport z2m too)."""
    return [k for k, d in list(core.DEVICES.items())
            if d.get("transport") == TRANSPORT and core.device_owner.get(k) == "zigbee"]


def _on_bridge_state(raw):
    """Back after an outage: bridge/devices is not replayed to a running subscriber, so bring back
    what the devices' own availability does not contradict. Down (every time, not only on the
    change): none of its devices can be reached, whatever they said last."""
    global _bridge_online
    try:
        st = (json.loads(raw) or {}).get("state") if raw.startswith("{") else raw
    except ValueError:
        st = raw
    global _bridge_since
    was = _bridge_online
    _bridge_online = str(st).lower() == "online"
    if was != _bridge_online:
        _bridge_since = time.time()
    if _bridge_online and was is False:
        for did in _z2m_ids():
            cur = core.status_copy(did, {"values": {}, "raw": {}})
            if not cur.get("online") and cur.get("availability", "online") == "online":
                cur["online"] = True
                core.store_status_exact(did, cur)
        log.info("[z2m] zigbee2mqtt is back online")
    if _bridge_online is False:
        with _reach_lock:                                # an ask that went into an outage says nothing of its device
            for r in _reach.values():
                r["ask"] = None
        for did in _z2m_ids():
            cur = core.status_copy(did, {"values": {}, "raw": {}})
            if cur.get("online") or cur.get("waiting"):     # a device waiting since the start too
                cur["online"] = False
                core.store_status_exact(did, cur)
        log.warning("[z2m] zigbee2mqtt reports offline: its devices are marked offline")
    with _devices_cv:
        _devices_cv.notify_all()


def _on_join_event(data):
    """bridge/event device_joined / device_interview -> the pairing modal's list; a completed
    interview is never downgraded by a later event."""
    d = data.get("data") or {}
    ieee = d.get("ieee_address") or d.get("friendly_name")
    if not ieee or data.get("type") not in ("device_joined", "device_interview"):
        return
    defn = d.get("definition") or {}
    status = d.get("status")
    interview = "done" if status == "successful" else "failed" if status == "failed" else "pending"
    with _pairing_lock:
        cur = _pairing_found.get(ieee, {})
        cur.update({
            "ieee": ieee,
            "friendly_name": d.get("friendly_name") or cur.get("friendly_name") or ieee,
            "model": defn.get("model") or cur.get("model"),
            "vendor": defn.get("vendor") or cur.get("vendor"),
            "description": defn.get("description") or cur.get("description"),
            "kind": kind_name(defn.get("exposes")) or cur.get("kind") or "",
        })
        if cur.get("interview") != "done":
            cur["interview"] = interview
        _pairing_found[ieee] = cur


def on_bridge(parts, payload):
    """Bridge traffic: zigbee2mqtt's own state, the live device list, pairing joins."""
    topic = parts[1] if len(parts) > 1 else ""
    sub = parts[2] if len(parts) > 2 else ""
    raw = payload.decode("utf-8", "replace").strip()
    if topic == "bridge" and sub == "state":
        _on_bridge_state(raw)
        return
    if topic == "bridge" and sub == "logging":          # busy: only a failure line is decoded
        if b"failed" in payload:
            try:
                data = json.loads(raw)
            except ValueError:
                return
            if isinstance(data, dict):
                _on_logging(str(data.get("message") or ""))
        return
    try:
        data = json.loads(raw)
    except ValueError:                            # a plain-text bridge topic: nothing to read
        return
    if topic == "bridge" and sub == "info" and isinstance(data, dict):
        cfg = data.get("config") or {}
        _bridge_info.clear()
        _bridge_info.update({"coordinator": data.get("coordinator") or {}, "network": data.get("network") or {},
                             "serial": cfg.get("serial") or {}, "version": data.get("version") or "", "at": time.time(),
                             "permit_join": data.get("permit_join"), "permit_join_end": data.get("permit_join_end")})
        return
    if topic == "bridge" and sub == "devices" and isinstance(data, list):
        with _sync_lock:
            sync_devices(data)
            _mark_loaded()
        _sweep_gone()
        with _devices_cv:
            _devices_cv.notify_all()
    elif topic == "bridge" and sub == "event" and isinstance(data, dict):
        _on_join_event(data)
        _on_heal_join(data)
        name = (data.get("data") or {}).get("friendly_name")
        if data.get("type") == "device_announce" and name in _z2m_ids():
            ask(name)                                   # back on the network: its answer lifts the mark


def publish_set(cfg, code, val, kind):
    """The topic carries the friendly_name, which IS the id - never cfg["name"], a display label."""
    cli = _cli()
    if cli is None or not cli.is_connected():
        raise HTTPException(503, "broker not reachable")
    payload = {code: int(val)} if kind == "bright" else {code: ("ON" if val else "OFF")}
    core.mqtt_pub(cli, f"{NS}/{cfg['id']}/set", json.dumps(payload))
    log.info(f"[control] {cfg['name']}/{code}={val} via z2m")


def binding(src_id, code, gesture, b):
    """A rule's target in zigbee2mqtt: standard-cluster commands the device does itself (a relative
    brightness step on the gang's own endpoint, TOGGLE). None = the core's generic path: an
    EF00-only device has no genOnOff/genLevelCtrl and gets absolute values from the cached level."""
    target = b["target"]
    cli = _cli()
    if (core.DEVICES.get(target) or {}).get("_skip_get") or cli is None:
        return None
    z_code = b.get("code") or "state"
    sfx = "_" + core.chan_of(z_code) if core.chan_of(z_code) else ""
    payload = {
        "on": {z_code: "ON"},
        "off": {z_code: "OFF"},
        "toggle": {z_code: "TOGGLE"},
        "bright_up": {f"brightness_step_onoff{sfx}": 25},
        "bright_down": {f"brightness_step_onoff{sfx}": -25},
    }.get(b.get("action"))
    if payload is None:
        return None
    try:
        core.mqtt_pub(cli, f"{NS}/{target}/set", json.dumps(payload))
    except Exception as e:
        log.warning(f"[binding] z2m publish failed {target}: {e}")
        return {"target": target, "code": z_code, "error": "publish failed"}
    if b.get("action") in ("on", "off", "toggle"):
        core.cancel_deferred(f"sched|{target}/{z_code}")
    log.info(f"[binding] {src_id}/{code}={gesture} -> z2m {target} {payload}")
    return {"target": target, "code": z_code, "value": payload}


def ask(did: str) -> bool:
    """One device back after an outage (or waiting since the start): /get it once (docs/device-state.md);
    False for one that cannot be read (a sleeping remote, EF00-only, no switch or brightness)."""
    c, cli = core.DEVICES.get(did) or {}, _cli()
    codes = [ctl["code"] for ctl in c.get("controls", []) if ctl.get("kind") in ("switch", "bright") and not ctl.get("ro")]
    if c.get("_skip_get") or not codes or cli is None:
        return False
    cli.publish(f"{NS}/{did}/get", json.dumps({code: "" for code in codes}))
    _asked[did] = time.monotonic()
    _note_ask(did, time.time())
    return True


def get_all(cli, force=False) -> int:
    """Ask the controllable devices to report now (zigbee2mqtt/<name>/get). Skipped: sleeping
    remotes, EF00-only devices, a device that reported by itself within GET_SKIP_SEC (mains devices
    re-report every 8-20 s), one whose last ask is unanswered (for GET_BACKOFF_SEC). force
    (/api/resync) asks everyone."""
    n = 0
    for did, c in list(core.DEVICES.items()):
        if c.get("transport") != TRANSPORT or c.get("_skip_get"):
            continue
        codes = [ctl["code"] for ctl in c.get("controls", []) if ctl.get("kind") in ("switch", "bright") and not ctl.get("ro")]
        if not codes:
            continue
        seen, asked = _seen.get(did), _asked.get(did)      # None = never (monotonic may be small after boot)
        if not force and seen is not None and time.monotonic() - seen < GET_SKIP_SEC:
            continue
        limit = DOWN_ASK_S if _reach_hot(did) else GET_BACKOFF_SEC    # one that failed is asked sooner
        if not force and asked is not None and (seen is None or seen < asked) \
                and time.monotonic() - asked < limit:
            continue
        try:
            cli.publish(f"{NS}/{did}/get", json.dumps({code: "" for code in codes}))
            _asked[did] = time.monotonic()
            _note_ask(did, time.time())
            n += 1
        except Exception as e:                    # noqa: BLE001  one device's ask must not stop the others
            core.log.warning(f"[z2m] state ask {did}: {type(e).__name__}: {e}")
    return n


def on_rename(old, new):
    for d in (_seen, _asked, _last_action):
        if old in d:
            d.setdefault(new, d.pop(old))
    with _reach_lock:
        if old in _reach:
            _reach.setdefault(new, _reach.pop(old))
        swap = lambda xs: [new if x == old else x for x in xs or []]     # noqa: E731
        _heal["for"] = swap(_heal["for"])
        for h in _heals:
            for k in ("for", "back", "missing"):
                h[k] = swap(h.get(k))
    _save_reach()


# ---- not answering: detection, the notice, the join window ----
def _rs(key):
    return _cfg["reach"][key]


# ---- for other plug-ins (core.use("zigbee")): the watchdog reads its bridge and whom it told ----
def z2m_ids() -> list:
    """The devices this plug-in registered."""
    return _z2m_ids()


def bridge_state() -> tuple:
    """(online: True / False / None = not heard yet, when that last changed or None)."""
    return _bridge_online, _bridge_since


def notices_on() -> bool:
    """This plug-in tells the owner of a device that does not answer and of its bridge."""
    return bool(_rs("notify"))


def told(did: str) -> bool:
    """This plug-in told the owner already that device `did` does not answer."""
    with _reach_lock:
        return bool((_reach.get(did) or {}).get("told"))


def _dname(did) -> str:
    return (core.DEVICES.get(did) or {}).get("name") or did


def _is_router(did) -> bool:
    return bool((core.DEVICES.get(did) or {}).get("_z2m_router"))


def _room_name(did) -> str:
    """The room the device stands in (as on the map and in its window); '-' for none."""
    return next((r.get("name") or r["id"] for r in core.get_rooms() if did in (r.get("devices") or [])), "-")


def _rec(did) -> dict:
    return _reach.setdefault(did, {"fails": 0, "ask": None, "down": None, "by": "", "told": False})


def _reach_hot(did) -> bool:
    with _reach_lock:
        r = _reach.get(did)
        return bool(r and (r["fails"] or r["down"]))


def _flush(fx) -> None:
    """The side effects gathered under _reach_lock (publishes, notices, status writes), run after it is let go."""
    for fn in fx:
        try:
            fn()
        except Exception as e:                    # noqa: BLE001  one effect must not stop the others
            log.warning(f"[z2m] {type(e).__name__}: {e}")
    _save_reach()


def _note_ask(did, now) -> None:
    with _reach_lock:
        if _bridge_online is True:
            r = _rec(did)
            if r["ask"] is None:
                r["ask"] = now


def _note_fail(did, now, why, fx) -> None:
    """One failed try (under the lock): `fails` of them in a row with the bridge online mark it down."""
    r = _rec(did)
    r["fails"] += 1
    r["ask"] = None
    if r["fails"] >= _rs("fails") and _bridge_online is True and not r["down"]:
        _mark_down(did, now, "home", why, fx)


def _mark_down(did, now, by, why, fx) -> None:
    """Under the lock. by home: the house writes the offline mark; by z2m: its availability already did."""
    r = _rec(did)
    r["down"], r["by"] = now, by
    if by == "home":
        fx.append(lambda: _write_down(did, why))


def _write_down(did, why) -> None:
    with _reach_lock:
        r = _reach.get(did)
        if not r or not r["down"] or r["by"] != "home":        # it answered meanwhile
            return
    cur = core.status_copy(did, {"values": {}, "raw": {}})
    cur.update(availability="offline", online=False, no_reply=True)
    for k in ("stale", "waiting", "waiting_since"):     # nothing may count it back to live but its own answer
        cur.pop(k, None)
    core.store_status_exact(did, cur)
    log.warning(f"[z2m] {_dname(did)} does not answer ({why}): marked offline")


def _write_up(did, home) -> None:
    """Back: the mark goes (a frame with no control value did not store online by itself)."""
    cur = core.status_copy(did, {"values": {}, "raw": {}})
    if _bridge_online is False or (not cur.get("no_reply") and (cur.get("online") or not home)):
        return
    cur.pop("no_reply", None)
    cur.update(availability="online", online=True)
    core.store_status(did, cur)


def _note_ok(did, now) -> None:
    """A live frame or an online word: the count starts again, a marked device is back, a told one is told back."""
    fx = []
    with _reach_lock:
        r = _reach.get(did)
        if r is None:
            return
        if r["down"]:
            fx.append(lambda h=(r["by"] == "home"): _write_up(did, h))
            fx.append(lambda: log.info(f"[z2m] {_dname(did)} answers again"))
        if r["told"]:
            args = (_dname(did), _room_name(did))
            fx.append(lambda: core.owner_notice(_notice_key(did), "Zigbee", ZB_BACK, args))
        _reach.pop(did, None)
    _flush(fx)


def _notice_key(did) -> str:
    ieee = (core.DEVICES.get(did) or {}).get("ieee") or did
    return "zigbee." + re.sub(r"[^A-Za-z0-9_.-]", "_", str(ieee))[:48]


def _on_logging(msg: str) -> None:
    """zigbee2mqtt's log: "Publish 'set' 'state' to 'AC light' failed: ... Delivery failed". A get counts once (it
    closes its ask), a get with no ask of ours nothing, a set one."""
    m = _FAIL_RE.search(msg)
    if not m or m.group(2) not in _z2m_ids():
        return
    did, fx = m.group(2), []
    with _reach_lock:
        r = _rec(did)
        if m.group(1) == "set" or r["ask"] is not None:
            _note_fail(did, time.time(), f"{m.group(1)} failed", fx)
    _flush(fx)


def _since(r) -> float:
    """Down since; a device missing through an outage counts from the bridge's return."""
    return max(r["down"], _bridge_since or 0.0) if _bridge_online is True else r["down"]


def _reach_tick(now=None) -> None:
    """Every minute: unanswered asks count, notices go out, the join window opens or closes."""
    now = time.time() if now is None else now
    fx = []
    with _reach_lock:
        if _restart_close:
            _heal_close(now, "restart", fx)
        if _loaded:
            for did in [d for d in _reach if d not in core.DEVICES]:
                _reach.pop(did, None)
            for did, r in list(_reach.items()):
                if r["ask"] is None:
                    continue
                if _bridge_online is not True:
                    r["ask"] = None
                elif now - r["ask"] >= ASK_ANSWER_S:
                    _note_fail(did, now, "no reply", fx)
            _tell(now, fx)
            _heal_tick(now, fx)
    _flush(fx)


def _tell(now, fx) -> None:
    """Under the lock: one notice per device after notify_min (none while the bridge is down: one for the bridge)."""
    global _bridge_told
    if not _rs("notify"):
        return
    after = _rs("notify_min") * 60
    if _bridge_online is False and not _bridge_told and _bridge_since and now - _bridge_since >= after:
        mins = int((now - _bridge_since) / 60)
        fx.append(lambda: core.owner_notice("zigbee.bridge", "Zigbee", ZB_BRIDGE_LOST, (mins,)))
        _bridge_told = True
    elif _bridge_online is True and _bridge_told:
        fx.append(lambda: core.owner_notice("zigbee.bridge", "Zigbee", ZB_BRIDGE_BACK))
        _bridge_told = False
    if _bridge_online is not True:
        return
    for did, r in list(_reach.items()):
        if r["down"] and not r["told"] and now - _since(r) >= after:
            text = ZB_LOST_ROUTER if _is_router(did) else ZB_LOST_END
            args = (_dname(did), _room_name(did), int((now - _since(r)) / 60))
            fx.append(lambda k=_notice_key(did), t=text, a=args: core.owner_notice(k, "Zigbee", t, a))
            r["told"] = True


def _pj_end():
    """z2m 2.x bridge/info permit_join_end: epoch ms -> seconds; None when not given."""
    v = _bridge_info.get("permit_join_end")
    return v / 1000.0 if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _human_join(now) -> str:
    """Joining someone else opened: 'pairing' (Add Zigbee), 'extended' (ours, made longer elsewhere), 'info' (open, not by us)."""
    if _pairing.get("active") and _pairing.get("until", 0) > now:
        return "pairing"
    if _heal["open"]:
        end = _pj_end()
        return "extended" if end is not None and end > _heal["until"] + HUMAN_EXTEND_S else ""
    return "info" if _bridge_info.get("permit_join") is True else ""


def _human_until(now, how) -> float:
    return _pairing.get("until", now) if how == "pairing" else (_pj_end() or now)


def _start_timer(sec, fn):
    t = threading.Timer(sec, fn)
    t.daemon = True
    t.start()
    return t


_timer = _start_timer      # tests put a recorder here


def _publish_join(sec):
    """permit_join for sec seconds (0 closes); None when the broker is away, else the publish's rc."""
    cli = _cli()
    if cli is None or not cli.is_connected():
        return None
    return getattr(cli.publish(f"{NS}/bridge/request/permit_join", json.dumps({"time": int(sec)})), "rc", 0)


def _heal_tick(now, fx) -> None:
    """Under the lock: our window ends; or a router down heal_min opens one (at most once per every_min)."""
    if _heal["open"]:
        if now >= _heal["until"]:
            _heal_close(now, "window", fx)
        return
    cli = _cli()
    if (not _rs("heal") or _bridge_online is not True or cli is None or not cli.is_connected() or _human_join(now)
            or now - _heal["last"] < _rs("every_min") * 60):
        return
    dids = [d for d, r in _reach.items() if r["down"] and _is_router(d) and now - _since(r) >= _rs("heal_min") * 60]
    if dids:
        w = _heal_open(now, dids, "heal", fx)
        fx.append(lambda: _publish_join(w))
        fx.append(lambda: _timer(w, _heal_close_due))


def _heal_open(now, dids, why, fx) -> int:
    """Under the lock: our window is open from now (the caller publishes); -> its length."""
    w = _rs("window_s")
    mins = int((now - min(_since(_reach[d]) for d in dids)) / 60) if all(_reach.get(d, {}).get("down") for d in dids) else 0
    _heal.update(until=now + w, last=now, open=True, why=why, **{"for": list(dids)})
    _heals.append({"ts": now, "for": list(dids), "why": why, "window": w, "closed": None, "end": "",
                   "back": [], "missing": [], "joined": []})
    names = ", ".join(_dname(d) for d in dids)
    fx.append(lambda: log.warning(f"[z2m] joining open {w} s for {names} ({why}: no answer for {mins} min)"))
    return w


def _heal_close_due() -> None:
    """The window's timer: the same close as the tick's; whichever comes second finds it closed."""
    fx = []
    with _reach_lock:
        now = time.time()
        if _heal["open"] and now >= _heal["until"] - 1:
            _heal_close(now, "window", fx)
    _flush(fx)


def _heal_close(now, why, fx) -> None:
    """Under the lock: our window ends; joining someone else holds open (Add Zigbee, extended) is left alone."""
    global _restart_close
    if not _heal["open"] and not _restart_close:
        return
    human = _human_join(now) in ("pairing", "extended")
    _heal["open"] = False
    _restart_close = False
    rec = _heals[-1] if _heals else None
    if rec is not None and rec.get("closed") is None:
        rec["closed"], rec["end"] = now, why
        rec["back"] = [d for d in rec.get("for") or [] if not (_reach.get(d) or {}).get("down")]
        rec["missing"] = [d for d in rec.get("for") or [] if d not in rec["back"]]
    if human:
        fx.append(lambda: log.info("[z2m] joining stays open: it was opened or extended by hand"))
        return
    w = (rec or {}).get("window") or _rs("window_s")

    def send():
        if _publish_join(0) is None:
            log.warning(f"[z2m] joining: close not sent (broker down); z2m closes it after {w} s")
        else:
            log.info(f"[z2m] joining closed ({why})")
    fx.append(send)


def _on_heal_join(data) -> None:
    """A device that joined while our window is open: a new one (an ieee the house does not know) is listed."""
    if data.get("type") != "device_joined":
        return
    ieee = (data.get("data") or {}).get("ieee_address")
    if not ieee or any(d.get("ieee") == ieee for d in list(core.DEVICES.values())):
        return
    with _reach_lock:
        if _heal["open"] and _heals and ieee not in _heals[-1]["joined"]:
            _heals[-1]["joined"].append(ieee)
    _save_reach()


def _reach_snap() -> dict:
    return {"reach": {d: {"down": r["down"], "by": r["by"], "told": r["told"]} for d, r in _reach.items() if r["down"] or r["told"]},
            "heal": {k: _heal[k] for k in ("until", "last", "open", "for", "why")}, "heals": list(_heals),
            "bridge_told": _bridge_told}


def _save_reach() -> None:
    """reach.json when it changed: the marks, the window and its history survive a restart."""
    global _reach_saved
    with _reach_lock:
        snap = _reach_snap()
        text = json.dumps(snap, sort_keys=True, default=str)
        if text == _reach_saved:
            return
        try:
            core.atomic_json_dump(REACH_PATH, snap, ensure_ascii=False, default=str)
            _reach_saved = text
        except OSError as e:
            log.warning(f"[z2m] {REACH_PATH.name} not saved: {e}")


def _load_reach() -> None:
    """At start: the last run's marks and window; a window left open is closed by the first tick."""
    global _bridge_told, _restart_close, _reach_saved
    try:
        snap = json.loads(REACH_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return
    except (OSError, ValueError) as e:
        log.warning(f"[z2m] {REACH_PATH.name} unreadable, ignored: {e}")
        return
    if not isinstance(snap, dict):
        return
    num = lambda v: float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None     # noqa: E731
    with _reach_lock:
        for did, r in (snap.get("reach") if isinstance(snap.get("reach"), dict) else {}).items():
            if isinstance(r, dict):
                _reach[str(did)] = {"fails": 0, "ask": None, "down": num(r.get("down")),
                                    "by": str(r.get("by") or ""), "told": bool(r.get("told"))}
        h = snap.get("heal") if isinstance(snap.get("heal"), dict) else {}
        _heal.update(until=num(h.get("until")) or 0.0, last=num(h.get("last")) or 0.0, open=h.get("open") is True,
                     why=str(h.get("why") or ""), **{"for": [str(x) for x in h.get("for") or [] if isinstance(x, str)]})
        _heals.clear()
        _heals.extend(x for x in snap.get("heals") or [] if isinstance(x, dict))
        _bridge_told = snap.get("bridge_told") is True
        _restart_close = _heal["open"]
        _reach_saved = json.dumps(_reach_snap(), sort_keys=True, default=str)


def _reach_value(key, v):
    d = REACH_DEFAULTS[key]
    if isinstance(d, bool):
        return v if isinstance(v, bool) else d
    lo, hi = REACH_BOUNDS[key]
    return v if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi else d


def _load_cfg() -> None:
    """Settings -> Zigbee (plugin-data/zigbee/settings.json): a bad or out-of-range value is its default."""
    raw = core.cfg_section("zigbee", {})
    r = raw.get("reach") if isinstance(raw.get("reach"), dict) else {}
    with _reach_lock:
        _cfg["reach"] = {k: _reach_value(k, r.get(k)) for k in REACH_DEFAULTS}


def reach_view(now=None) -> dict:
    """What Settings -> Zigbee -> Not answering and a device window show."""
    now = time.time() if now is None else now
    with _reach_lock:
        down = [{"id": d, "name": _dname(d), "room": _room_name(d), "router": _is_router(d), "since": _since(r),
                 "by": r["by"], "told": r["told"]} for d, r in _reach.items() if r["down"]]
        how = _human_join(now)
        ours = _heal["open"]
        until = _heal["until"] if ours else (_human_until(now, how) if how else 0.0)
        heal = {"open": bool(ours or how), "until": until, "remaining": max(0, int(round(until - now))) if (ours or how) else 0,
                "last": _heal["last"], "why": _heal["why"] if ours else ("human" if how else ""), "human": bool(how) and not ours}
        return {"settings": dict(_cfg["reach"]), "defaults": dict(REACH_DEFAULTS),
                "bounds": {k: list(v) for k, v in REACH_BOUNDS.items()}, "down": down, "heal": heal,
                "heals": [dict(h) for h in reversed(_heals)]}


class PairAdd(core.Body):
    ieee: str
    friendly_name: str = ""
    name: str = ""
    room: str = ""          # a room id: the device goes there, and with no name typed it is called "<Room> <kind>"


class RenameBody(core.Body):
    id: str
    to: str


class RemoveBody(core.Body):
    id: str
    force: bool = False


@core.app.post("/api/zigbee/pair/start")
def pair_start():
    if _cli() is None:
        raise HTTPException(503, "MQTT bridge not connected")
    if not ENABLED:
        raise HTTPException(503, "no zigbee2mqtt configured (Z2M_SERIAL)")
    if _bridge_online is False:
        raise HTTPException(503, "zigbee2mqtt is offline: pairing cannot start")
    with _pairing_lock:
        if not (_pairing.get("active") and _pairing.get("until", 0) > time.time()):
            _pairing_found.clear()                    # a new window; one kept open (renewed) keeps what joined so far
        _pairing["active"] = True
        _pairing["until"] = time.time() + PERMIT_JOIN_SEC
    r = _cli().publish(f"{NS}/bridge/request/permit_join", json.dumps({"value": True, "time": PERMIT_JOIN_SEC}))
    if r.rc != 0 or not _cli().is_connected():
        with _pairing_lock:
            _pairing["active"] = False
        raise HTTPException(503, "broker not reachable: pairing not started")
    return {"active": True, "remaining": PERMIT_JOIN_SEC}


@core.app.post("/api/zigbee/pair/stop")
def pair_stop():
    """z2m needs the time field: {"value": false} alone is rejected as invalid."""
    with _pairing_lock:
        _pairing["active"] = False
    if _cli() is not None:
        _cli().publish(f"{NS}/bridge/request/permit_join", json.dumps({"value": False, "time": 0}))
    return {"active": False}


@core.app.get("/api/zigbee/pair/status")
def pair_status():
    """What joined in this window, plus leftovers of earlier attempts z2m could not identify
    (orphans): listed so a bad pairing can be removed and retried."""
    now = time.time()
    rooms = core.get_rooms()
    with _pairing_lock:
        active = bool(_pairing["active"] and now < _pairing["until"])
        remaining = max(0, int(_pairing["until"] - now)) if active else 0
        found = []
        for ieee, info in _pairing_found.items():
            fn = info.get("friendly_name") or ieee
            reg = core.DEVICES.get(fn)
            found.append({
                "ieee": ieee, "friendly_name": fn,
                "model": info.get("model"), "vendor": info.get("vendor"),
                "description": info.get("description"),
                "kind": info.get("kind") or "",
                "names": {r["id"]: free_name(auto_name(info.get("kind") or "", r.get("name") or ""), fn)
                          for r in rooms} if info.get("kind") else {},
                "interview": info.get("interview"),
                "registered": bool(reg),
                "name": (reg or {}).get("name", fn),
                "category": (reg or {}).get("category"),
                "unsupported": bool((reg or {}).get("unsupported")),
            })
    seen = {f["friendly_name"] for f in found}
    orphans = [{"id": did, "name": d.get("name", did), "ieee": d.get("ieee")}
               for did, d in list(core.DEVICES.items())
               if d.get("transport") == TRANSPORT and d.get("unsupported") and did not in seen]
    return {"active": active, "remaining": remaining, "found": found, "orphans": orphans}


@core.app.post("/api/zigbee/pair/add")
def pair_add(body: PairAdd):
    """Take a joined device, optionally under a new name: that becomes the id and a topic level,
    so it is checked like a rename and never one that is taken."""
    _need_bridge()
    cur = (body.friendly_name or body.ieee).strip()
    room = next((r for r in core.get_rooms() if r.get("id") == body.room), None) if body.room else None
    if body.room and room is None:
        raise HTTPException(404, "unknown room")
    with _pairing_lock:
        kind = (_pairing_found.get(body.ieee) or {}).get("kind") or ""
    auto = free_name(auto_name(kind, room["name"]), cur) if room and kind else ""
    want = (body.name or "").strip() or auto or cur
    if want != cur:
        want = _check_key(want, but=cur)
        _cli().publish(f"{NS}/bridge/request/device/rename", json.dumps({"from": cur, "to": want}))
    done = wait_devices(lambda: want in core.DEVICES and (want == cur or cur not in core.DEVICES))
    dev = core.DEVICES.get(want)
    if not done or not dev or dev.get("transport") != TRANSPORT:
        log.warning(f"[z2m] '{want}' did not register (rename or interview)")
        raise HTTPException(504 if want != cur else 500, "The device did not show up: wait a minute and press again, or pair it again closer to the gateway")
    with _pairing_lock:
        if body.ieee in _pairing_found:
            _pairing_found[body.ieee]["friendly_name"] = want
    if room and want not in core.ROOM_LOCKED:
        core.rooms_edit(lambda rooms: [r.__setitem__("devices", [x for x in r.get("devices") or [] if x != want]
                                                     + ([want] if r["id"] == room["id"] else [])) for r in rooms])
    return {"id": want, "name": dev.get("name"), "category": dev.get("category"),
            "unsupported": bool(dev.get("unsupported"))}


Z2M_WORDS = {"bridge", "set", "get", "availability"}     # topic levels zigbee2mqtt keeps for itself


def _check_key(name, but: str = "") -> str:
    """A friendly_name as zigbee2mqtt allows it (Cyrillic and spaces are fine): checked like any name, new among the
    device ids in any case (it becomes one), no / + # |, not one of zigbee2mqtt's own words. -> the trimmed name."""
    n = core.check_name(name, "device", [k for k in list(core.DEVICES) if k != but], most=64)
    core.check_topic_name(n)
    if n.casefold() in Z2M_WORDS:
        raise HTTPException(400, f"'{n}' is a word zigbee2mqtt keeps for itself")
    return n


def _ask_rename(old, new):
    """The rename request, sent only once the broker confirmed the subscription for the answer
    (sent earlier, z2m's answer could beat it: a 504 while z2m had renamed the device)."""
    box: list = []
    waiter = core.paho.Client(core.paho.CallbackAPIVersion.VERSION2, client_id=f"home-rename-{secrets.token_hex(3)}")
    waiter.on_message = lambda c, u, m: box.append(m.payload)
    subacked = threading.Event()
    waiter.on_subscribe = lambda *a: subacked.set()
    try:
        core.mqtt_auth(waiter).connect(core.MQTT_HOST, core.MQTT_PORT, keepalive=10)
        waiter.subscribe(f"{NS}/bridge/response/device/rename")
        waiter.loop_start()
        if not subacked.wait(5):
            raise HTTPException(504, "the broker did not confirm the subscription for the rename answer")
        core.mqtt_pub(_cli(), f"{NS}/bridge/request/device/rename", json.dumps({"from": old, "to": new}))
        deadline = time.time() + 10
        while not box and time.time() < deadline:
            time.sleep(0.2)
    finally:
        try:
            waiter.loop_stop(); waiter.disconnect()
        except Exception:                         # noqa: BLE001  closing a one-off client: what it says no longer matters
            pass
    if not box:
        raise HTTPException(504, "z2m did not answer the rename request")
    try:
        resp = json.loads(box[-1].decode("utf-8", "replace"))
    except Exception:
        resp = {}
    if resp.get("status") != "ok":
        raise HTTPException(502, f"z2m refused: {resp.get('error') or resp}")


@core.app.post("/api/zigbee/device/rename")
def device_rename(body: RenameBody):
    """Rename FOR REAL: the friendly_name in zigbee2mqtt (the id and every MQTT topic), then every
    reference moves with it, whatever the device list says by then (z2m renamed it already).
    POST /api/devices/{id}/rename only sets a display label."""
    old, new = body.id, (body.to or "").strip()
    if "settings" in core.load_failed:
        raise HTTPException(503, f"{core.settings_bad()}: fix it before renaming")
    if _cli() is None:
        raise HTTPException(503, "MQTT bridge not connected")
    cfg = core.DEVICES.get(old)
    if not cfg:
        raise HTTPException(404, "unknown device")
    if cfg.get("transport") != TRANSPORT:
        raise HTTPException(400, "only z2m devices have a renameable key; "
                                 "use /api/devices/{id}/rename for a display name")
    new = _check_key(new, but=old)
    if new == old:
        raise HTTPException(400, "same name")
    before = core.status_copy(old, {})
    _gone.pop(new, None)                    # the new name's own past must not wipe the state moved to it
    with core.cache_lock:
        core.status_cache.pop(new, None)   # nor may a long-gone device of that name lend it its values
    _ask_rename(old, new)
    wait_devices(lambda: new in core.DEVICES and old not in core.DEVICES)
    touched = core.migrate_device_key(old, new)
    if before.get("values"):
        core.store_status_exact(new, before)          # the renamed device's own state, not a leftover of the name
    log.info(f"[rename] {old} -> {new}: {touched}")
    if new not in core.DEVICES:
        log.warning(f"[rename] '{new}' is not in the device list yet; it appears with the next bridge/devices")
        return {"ok": True, "id": new, "from": old, "migrated": touched, "pending": True}
    core.mqtt_publish_state(new)
    return {"ok": True, "id": new, "from": old, "migrated": touched}


@core.app.post("/api/zigbee/device/remove")
def device_remove(body: RemoveBody):
    """Unpair (a failed-interview leftover must leave before it can pair cleanly); force drops it
    from z2m's database even when the device does not answer."""
    _need_bridge()
    dev = core.DEVICES.get(body.id)
    if not dev or dev.get("transport") != TRANSPORT:
        raise HTTPException(404, f"no z2m device '{body.id}'")
    r = _cli().publish(f"{NS}/bridge/request/device/remove", json.dumps({"id": body.id, "force": bool(body.force)}))
    if r.rc != 0 or not _cli().is_connected():
        raise HTTPException(503, "broker not reachable: nothing removed")
    wait_devices(lambda: body.id not in core.DEVICES)
    if body.id not in core.DEVICES and body.id in _gone:      # unpaired by the owner: gone for good now, not after the rejoin window
        _gone[body.id] = time.monotonic() - GONE_KEEP_SEC - 1
        with _sync_lock:
            if body.id in _gone_dev:
                _gone_dev[body.id]["left"] = _gone[body.id]
        _sweep_gone()
    return {"ok": True, "id": body.id, "removed": body.id not in core.DEVICES, "force": bool(body.force)}


_load_gone()
_load_cfg()
core.SETTINGS_SECTIONS["zigbee"] = lambda: _cfg
_load_reach()
core.MQTT_NAMESPACES.add(NS)
# in this order: the broker replays retained messages in subscription order, registry first
core.MQTT_SUBSCRIPTIONS.extend([f"{NS}/bridge/state", f"{NS}/bridge/info", f"{NS}/bridge/devices", f"{NS}/bridge/event",
                                f"{NS}/bridge/logging", f"{NS}/+/availability", f"{NS}/+"])
core.MQTT_HANDLERS.append(((NS,), on_message))
core.TRANSPORTS[TRANSPORT] = publish_set
core.TRANSPORT_BINDINGS[TRANSPORT] = binding
core.STATE_ASK[TRANSPORT] = ask
core.RESYNC_HOOKS.append(get_all)
core.ON_RENAME.append(on_rename)
core.ON_ROOM_MOVE.append(on_room_move)
core.STARTUP_TASKS.append(load_devices)
core.STARTUP_TASKS.append(_sweep_loop)
if ENABLED:
    core.registry_pending("zigbee")


def _data_dir() -> pathlib.Path:
    """zigbee2mqtt's data (configuration.yaml, coordinator_backup.json): Z2M_DATA_DIR, relative to the checkout."""
    return pathlib.Path(core.CHECKOUT) / (os.environ.get("Z2M_DATA_DIR") or "config/zigbee2mqtt")


def _backup() -> dict:
    try:
        return json.loads((_data_dir() / "coordinator_backup.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _conf_serial() -> dict:
    """serial: port / adapter of configuration.yaml (zigbee2mqtt down: the page still shows what it is set to)."""
    try:
        text = (_data_dir() / "configuration.yaml").read_text(encoding="utf-8")
    except OSError:
        return {}
    m = re.search(r"^serial:[^\n]*\n((?:[ \t]+[^\n]*\n)*)", text, re.M)
    return {k: v.strip().strip("\"'") for k, v in re.findall(r"^[ \t]+(port|adapter):[ \t]*([^#\n]*)", m.group(1) if m else "", re.M)}


def gateway() -> dict:
    """What the gateway page shows: the coordinator and its network as zigbee2mqtt reports them, else from its files."""
    info, back, conf = dict(_bridge_info), _backup(), _conf_serial()
    co, net, ser = info.get("coordinator") or {}, info.get("network") or {}, info.get("serial") or {}
    pan = net.get("pan_id") if net.get("pan_id") is not None else (int(back["pan_id"], 16) if back.get("pan_id") else None)
    ext = net.get("extended_pan_id") or (("0x" + back["extended_pan_id"]) if back.get("extended_pan_id") else "")
    return {"port": ser.get("port") or conf.get("port") or "", "adapter": ser.get("adapter") or conf.get("adapter") or "",
            "coordinator": co.get("type") or "", "firmware": (co.get("meta") or {}).get("revision") or "",
            "ieee": co.get("ieee_address") or back.get("coordinator_ieee") or "", "channel": net.get("channel") or back.get("channel"),
            "pan_id": pan, "ext_pan_id": ext, "key_set": bool((back.get("network_key") or {}).get("key")),
            "version": info.get("version") or "", "online": _bridge_online, "since": _bridge_since, "info_at": info.get("at")}


@core.app.get("/api/zigbee/gateway")
def api_gateway(request: Request):
    core.house_token_only(request)
    return gateway()


@core.app.get("/api/zigbee/gateway/key")
def api_gateway_key(request: Request):
    """The network key, on "Show" only (never in the page's first answer)."""
    core.house_token_only(request)
    key = (_backup().get("network_key") or {}).get("key")
    if not key:
        raise HTTPException(404, "no network key in zigbee2mqtt's coordinator backup")
    return {"key": key}


class ReachBody(core.Body):
    fails: Optional[int] = Field(None, ge=REACH_BOUNDS["fails"][0], le=REACH_BOUNDS["fails"][1])
    notify: Optional[bool] = None
    notify_min: Optional[int] = Field(None, ge=REACH_BOUNDS["notify_min"][0], le=REACH_BOUNDS["notify_min"][1])
    heal: Optional[bool] = None
    heal_min: Optional[int] = Field(None, ge=REACH_BOUNDS["heal_min"][0], le=REACH_BOUNDS["heal_min"][1])
    window_s: Optional[int] = Field(None, ge=REACH_BOUNDS["window_s"][0], le=REACH_BOUNDS["window_s"][1])
    every_min: Optional[int] = Field(None, ge=REACH_BOUNDS["every_min"][0], le=REACH_BOUNDS["every_min"][1])


class ReachPairBody(core.Body):
    id: str = Field(max_length=200)


@core.app.get("/api/zigbee/reach")
def api_reach(request: Request):
    core.house_token_only(request)
    return reach_view()


@core.app.put("/api/zigbee/reach")
def api_reach_set(body: ReachBody, request: Request):
    core.house_token_only(request)
    with _reach_lock:
        _cfg["reach"].update({k: v for k, v in body.model_dump().items() if v is not None})
    core.save_settings()
    return reach_view()


@core.app.post("/api/zigbee/reach/pair")
def api_reach_pair(body: ReachPairBody, request: Request):
    """Open for pairing on a device that does not answer: joining opens window_s once (shared with the
    self-heal window), the tick or a timer closes it; a window someone else holds is left as it is."""
    core.house_token_only(request)
    cli = _cli()
    if cli is None or not cli.is_connected():
        raise HTTPException(503, "MQTT bridge not connected")
    if not ENABLED:
        raise HTTPException(503, "no zigbee2mqtt configured (Z2M_SERIAL)")
    if _bridge_online is not True:
        raise HTTPException(503, "zigbee2mqtt is offline: joining cannot open")
    if body.id not in _z2m_ids():
        raise HTTPException(404, "no such Zigbee device")
    now, fx = time.time(), []
    with _reach_lock:
        if not (_reach.get(body.id) or {}).get("down"):
            raise HTTPException(409, "this device answers: nothing to pair")
        if _heal["open"]:
            return {"open": True, "until": _heal["until"], "remaining": max(0, int(round(_heal["until"] - now))), "by": "house"}
        how = _human_join(now)
        if how:
            until = _human_until(now, how)
            return {"open": True, "until": until, "remaining": max(0, int(round(until - now))), "by": "human"}
        last = _heal["last"]
        w = _heal_open(now, [body.id], "card", fx)
    rc = _publish_join(w)
    if rc != 0:
        with _reach_lock:
            if _heal["open"] and _heal["why"] == "card" and _heal["until"] == now + w:
                _heal.update(open=False, last=last)
                if _heals and _heals[-1].get("closed") is None:
                    _heals[-1].update(closed=now, end="failed", missing=list(_heals[-1]["for"]))
        _save_reach()
        raise HTTPException(503, "broker not reachable: joining not opened")
    _timer(w, _heal_close_due)
    _flush(fx)
    return {"open": True, "until": now + w, "remaining": w, "by": "house"}


class GatewayCheckBody(core.Body):
    port: str = Field("", max_length=200)          # empty: the one in use


@core.app.post("/api/zigbee/gateway/check")
def api_gateway_check(body: GatewayCheckBody, request: Request):
    """A network coordinator: a TCP connect to it (3 s); the one in use while zigbee2mqtt is online needs none."""
    core.house_token_only(request)
    port = body.port.strip() or gateway()["port"]
    if not body.port.strip() and _bridge_online:
        return {"ok": True, "how": "zigbee2mqtt is connected through it"}
    m = re.fullmatch(r"tcp://([A-Za-z0-9.\-]+):(\d{1,5})", port)
    if not m:
        return {"ok": None, "how": "a USB stick is checked by zigbee2mqtt itself"}
    try:
        socket.create_connection((m.group(1), int(m.group(2))), timeout=3).close()
        return {"ok": True, "how": "it answers on {0}", "args": [f"{m.group(1)}:{m.group(2)}"]}
    except OSError as e:
        return {"ok": False, "how": "no answer from {0}: {1}", "args": [f"{m.group(1)}:{m.group(2)}", type(e).__name__]}


# zigbee2mqtt's own page, through the dashboard's port: the container publishes no port (only the compose network reaches
# it; compose.yml sets its frontend.base_url to UI). The page is opened from Settings -> Zigbee -> Gateway, which asks for a
# pass (a cookie for UI only, 12 h, kept in memory: a restart asks again); the house fills in zigbee2mqtt's own token.
UI = "/plugins/zigbee/ui"
Z2M = "zigbee2mqtt:8080"
UI_PASS_S = 12 * 3600
_ui_passes: dict = {}                 # pass -> its end (time.time())
_UI_CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https:; "
           "font-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'self'")


def _ui_pass_ok(cookies) -> bool:
    now = time.time()
    for k in [k for k, end in _ui_passes.items() if end < now]:
        _ui_passes.pop(k, None)
    return (cookies.get("z2m_pass") or "") in _ui_passes


@core.app.post("/api/zigbee/ui")
def api_ui_open(request: Request):
    """A pass for zigbee2mqtt's page (the house token only): the answer sets the cookie, the page opens UI/."""
    core.house_token_only(request)
    tok = secrets.token_urlsafe(32)
    _ui_passes[tok] = time.time() + UI_PASS_S
    r = JSONResponse({"url": UI + "/"})
    r.set_cookie("z2m_pass", tok, max_age=UI_PASS_S, path=UI, httponly=True, samesite="strict")
    return r


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


_ui_opener = urllib.request.build_opener(_NoRedirect)


@core.app.get(UI + "/{p:path}")
def ui_page(p: str, request: Request):
    """GET UI/<path>: zigbee2mqtt's page and files, with a pass; its answer as it is (a redirect too), the page's own CSP."""
    if not _ui_pass_ok(request.cookies):
        return Response("Open it from Settings -> Zigbee -> Gateway.", status_code=401, media_type="text/plain")
    if ".." in p.split("/"):
        return Response("not found", status_code=404, media_type="text/plain")
    url = f"http://{Z2M}{UI}/{p}" + (f"?{request.url.query}" if request.url.query else "")
    try:
        r = _ui_opener.open(urllib.request.Request(url, headers={"Accept-Encoding": "identity"}), timeout=15)
    except urllib.error.HTTPError as e:
        r = e
    except OSError:
        return Response("zigbee2mqtt does not answer", status_code=502, media_type="text/plain")
    with r:
        body = r.read()
        keep = {k: v for k, v in r.headers.items() if k.lower() in ("content-type", "location", "cache-control", "etag", "last-modified")}
    keep["Content-Security-Policy"] = _UI_CSP
    return Response(body, status_code=r.status if hasattr(r, "status") else r.code, headers=keep)


@core.app.websocket(UI + "/api")
async def ui_socket(ws: WebSocket):
    """zigbee2mqtt's live link for its page, with a pass; the house adds zigbee2mqtt's token."""
    if not _ui_pass_ok(ws.cookies):
        await ws.close(code=4401)
        return
    from websockets.asyncio.client import connect
    tok = os.environ.get("Z2M_AUTH_TOKEN") or ""
    try:
        up = await connect(f"ws://{Z2M}{UI}/api" + (f"?token={urllib.parse.quote(tok)}" if tok else ""), max_size=None, open_timeout=10)
    except (OSError, Exception):          # noqa: BLE001  any failure to reach it is the same answer
        await ws.close(code=1011)
        return
    await ws.accept()

    async def down():
        async for m in up:
            await (ws.send_text(m) if isinstance(m, str) else ws.send_bytes(m))

    async def upward():
        while True:
            m = await ws.receive()
            if m["type"] == "websocket.disconnect":
                return
            await up.send(m["text"] if m.get("text") is not None else m.get("bytes") or b"")

    tasks = [asyncio.create_task(down()), asyncio.create_task(upward())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except WebSocketDisconnect:
        pass
    finally:
        for t in tasks:
            t.cancel()
        await up.close()
        try:
            await ws.close()
        except RuntimeError:
            pass


core.open_route(ui_page)
core.open_route(ui_socket)


# ---- zigbee2mqtt that hangs: restarted by itself ----
# 19.11 20:58 its coordinator (an SLZB over the LAN) sent a fatal error, zigbee2mqtt stopped (restart=false) and its
# container stayed up, unhealthy, for 80 minutes: nothing restarts an unhealthy container. Every minute: its bridge
# offline or its container unhealthy for HANG_S -> the helper restarts that one service (at most every RESTART_EVERY_S;
# the helper allows it only for zigbee2mqtt and at most every 10 min). ZIGBEE_AUTORESTART=0 turns it off.
AUTORESTART = (os.environ.get("ZIGBEE_AUTORESTART") or "1").strip() != "0"
HANG_S = 180
RESTART_EVERY_S = 900
_hang = {"unhealthy_since": None, "last": 0.0, "done": None}


def _hang_check(now: float, health: str) -> str:
    """Why zigbee2mqtt counts as hung now ("" = it does not); health is its container's (healthy / unhealthy / ...)."""
    if health == "unhealthy":
        _hang["unhealthy_since"] = _hang["unhealthy_since"] or now
    else:
        _hang["unhealthy_since"] = None
    if _bridge_online is False and _bridge_since and now - _bridge_since >= HANG_S:
        return f"its bridge has been offline for {int(now - _bridge_since)} s"
    if _hang["unhealthy_since"] and now - _hang["unhealthy_since"] >= HANG_S:
        return f"its container has been unhealthy for {int(now - _hang['unhealthy_since'])} s"
    return ""


def _autorestart_once() -> None:
    now = time.time()
    try:
        cs = core.helper("GET", "/v1/containers", None, 15).get("containers") or []
    except HTTPException:
        return
    c = next((x for x in cs if x.get("service") == "zigbee2mqtt"), None)
    if c is None:
        return
    why = _hang_check(now, str(c.get("health") or ""))
    if not why or now - _hang["last"] < RESTART_EVERY_S:
        return
    _hang["last"] = now
    log.warning(f"[z2m] zigbee2mqtt looks hung ({why}): restarting it")
    try:
        core.helper("POST", "/v1/containers/restart", {"service": "zigbee2mqtt"}, 120)
        _hang["done"] = (now, why, "")
        _hang["unhealthy_since"] = None
    except HTTPException as e:
        _hang["done"] = (now, why, str(e.detail))
        log.warning(f"[z2m] the restart did not go: {e.detail}")


async def _autorestart_loop():
    while True:
        await asyncio.sleep(60)
        if AUTORESTART:
            try:
                await asyncio.to_thread(_autorestart_once)
            except Exception as e:  # noqa: BLE001 - the helper away: next minute
                log.warning(f"[z2m] autorestart check: {e}")


core.STARTUP_TASKS.append(_autorestart_loop)


def _health():
    if _bridge_online is True:
        done = _hang.get("done")
        if done and time.time() - done[0] < 86400:      # the last day: say it was restarted by itself
            return [core.health_row("zigbee", "ok", "Zigbee (zigbee2mqtt)", "restarted by itself at {0}",
                                    args=(time.strftime("%H:%M", time.localtime(done[0])),))]
        return [core.health_row("zigbee", "ok", "Zigbee (zigbee2mqtt)")]
    if _bridge_online is False:
        return [core.health_row("zigbee", "bad", "Zigbee (zigbee2mqtt)", "offline",
                                "Is the coordinator on and reachable?", link="zigbee/gateway", cmd="docker compose logs zigbee2mqtt")]
    return [core.health_row("zigbee", "warn", "Zigbee (zigbee2mqtt)", "not heard from yet",
                            "Is the zigbee2mqtt container running?", link="zigbee/gateway", cmd="docker compose ps")]


core.HEALTH_CHECKS.append(_health)
