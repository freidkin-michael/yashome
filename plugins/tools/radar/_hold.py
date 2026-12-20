"""Keep presence while still. A live moving target or the radar's own presence going ON starts a hold at once (a moving
frame before the presence one sets it too); while held the radar's OFF is not passed on. Motion and stillness count
apart: a still target alone keeps it `max_s` after the last movement (a radar with no target topics: no limit); no
target at all releases after the leave delay `silent_s`, or after `empty_s` when the last movement was at the door
gates (`exit_on`); an offline radar releases too. Applied in core.VALUE_FILTERS; the radar's own value stays visible
as `<presence>_raw`. Nothing is ever sent to the device."""
import json
import threading
import time

from fastapi import HTTPException, Request

import app as core

from . import _module

PART = "radar-hold"
GATE_CM = 75                    # an LD2410 gate is 0.75 m; its moving distance comes in cm
# the door gates are off by default: the farthest gate is often where people sit or stand (a sofa, a sink), and a move
# there before a still person the radar cannot see used to release the hold within seconds
DEFAULTS = {"on": False, "exit_on": False, "exit_from": None, "exit_to": None, "empty_s": 20, "max_s": 3600,
            "silent_s": 300, "moving_topic": "", "still_topic": "", "distance_topic": ""}
LIMITS = {"exit_from": (0, 8), "exit_to": (0, 8), "empty_s": (3, 600), "max_s": (300, 43200), "silent_s": (1, 3600)}
OFFLINE_MIN_S = 10                 # a radar gone from the broker lets go after the leave delay, never under this: a reconnect is no leave
TOPICS = ("moving_topic", "still_topic", "distance_topic")
SIG = {"radar_moving": "moving", "radar_still": "still", "radar_moving_distance": "mdist"}
SAVE_S = 10                     # the timers of a hold are written at most this often (a change of `held` at once)
_lock = threading.RLock()
_cfg = {}                       # device id -> its settings (plugin-data/radar/hold.json)
_st = {}                        # device id -> its hold (plugin-state/radar/hold-state.json)
_saved = [0.0]
_dirty = [False]                # timers changed since the last write


def _wall() -> float:
    return time.time()


def _cfg_path():
    return core.plugin_data("radar") / "hold.json"


def _st_path():
    return core.plugin_state("radar") / "hold-state.json"


def _read(p) -> dict:
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_cfg() -> None:
    p = _cfg_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    core.atomic_json_dump(p, _cfg, indent=1)


def _save_st() -> None:
    p = _st_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    core.atomic_json_dump(p, _st, indent=1)
    _saved[0], _dirty[0] = _wall(), False


# ---- which devices: a generic-MQTT device with a presence (a bool sensor named so) ----
def presence_of(dev: dict):
    """The presence channel of a device: the bool sensor coded `presence`, else one whose topic ends in presence/state."""
    if not dev or dev.get("transport") != "mqtt":
        return None
    own = [c for c in dev.get("controls") or [] if c.get("part") != PART and c.get("kind") == "sensor" and c.get("vtype") == "bool"]
    for c in own:
        if c.get("code") == "presence" and c.get("state_topic"):
            return c
    return next((c for c in own if str(c.get("state_topic") or "").endswith("presence/state")), None)


def candidates() -> dict:
    return {d["id"]: c["code"] for d in list(core.DEVICES.values()) if (c := presence_of(d))}


def derived(topic: str, own=None) -> dict:
    """The target topics beside the presence: yashGen's moving_target / still_target, a house YAML's moving / still
    (binary_sensor), moving_distance (sensor). own: the topics a described device has (its yashGen description);
    then only those count (an LD2420 has no target topics), else the house YAML names."""
    if not topic.endswith("presence/state"):
        return {k: "" for k in TOPICS}
    base = topic[:-len("presence/state")]
    opts = {"moving_topic": [base + "moving_target/state", base + "moving/state"],
            "still_topic": [base + "still_target/state", base + "still/state"],
            "distance_topic": [base.replace("/binary_sensor/", "/sensor/") + "moving_distance/state"]}
    if own is None:
        return {k: v[-1] for k, v in opts.items()}
    return {k: next((t for t in v if t in own), "") for k, v in opts.items()}


def _own_topics(dev: dict):
    """The state topics of a device that has a yashGen description (its own channels, not this part's), else None."""
    fw = core.use("fwdesc")
    try:
        desc = fw.description_of(dev)[1] if fw is not None and dev else None
    except Exception:                                       # noqa: BLE001 - no description: the house YAML names
        desc = None
    if not desc:
        return None
    return {str(c.get("state_topic")) for c in dev.get("controls") or [] if not str(c.get("code") or "").startswith("radar_")}


def config(dev_id: str) -> dict:
    """The settings of a device with the defaults filled in: the door gates (exit_from, exit_to) default to its farthest
    moving gate; they count only when exit_on is set (off by default)."""
    dev = core.DEVICES.get(dev_id) or {}
    c = presence_of(dev)
    out = {**DEFAULTS, **(_cfg.get(dev_id) or {})}
    top = derived(str((c or {}).get("state_topic") or ""), _own_topics(dev))
    for k in TOPICS:
        out[k] = out[k] or top[k]
    last = _last_gate(dev_id, dev)
    out["exit_from"] = last if out["exit_from"] is None else out["exit_from"]
    out["exit_to"] = last if out["exit_to"] is None else out["exit_to"]
    out["presence"] = (c or {}).get("code")
    out["presence_topic"] = (c or {}).get("state_topic")
    return out


def _last_gate(dev_id: str, dev: dict) -> int:
    vals = (core.status_copy(dev_id, {}).get("values") or {})
    for c in dev.get("controls") or []:
        if str(c.get("code") or "").endswith("max_move_gate"):
            v = vals.get(c["code"])
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                return max(0, min(8, int(v)))
    return 8


def _part(dev_id: str) -> None:
    """The radar's raw presence and its targets as channels of the device (diagnostic): the core routes their frames."""
    c = config(dev_id)
    if not (_cfg.get(dev_id) or {}).get("on") or not c["presence"]:
        core.drop_part(dev_id, PART)
        return
    ch = [{"code": f"{c['presence']}_raw", "kind": "sensor", "vtype": "bool", "label": "Presence (radar, raw)",
           "state_topic": c["presence_topic"]}]
    for code, key, extra in (("radar_moving", "moving_topic", {"vtype": "bool"}), ("radar_still", "still_topic", {"vtype": "bool"}),
                             ("radar_moving_distance", "distance_topic", {"unit": "cm"})):
        if c[key]:
            ch.append({"code": code, "kind": "sensor", "label": {"radar_moving": "Moving target", "radar_still": "Still target",
                       "radar_moving_distance": "Moving distance"}[code], "state_topic": c[key], **extra})
    core.extend_device(dev_id, PART, ch, "mqtt")


def _state(dev_id: str) -> dict:
    s = _st.setdefault(dev_id, {"held": False, "since": None, "exit_at": None, "empty_since": None,
                                "last_target": None, "released": None, "sig": {}})
    s.setdefault("offline_since", None)
    s.setdefault("last_motion", None)
    return s


def _seen(sig: dict) -> bool:
    return bool(sig.get("moving") or sig.get("still") or sig.get("raw"))


def _start(s: dict, now: float) -> None:
    s.update(held=True, since=now, exit_at=None, released=None, last_target=now, last_motion=now, empty_since=None)


# ---- the filter: every report of a held device passes here ----
def filter_values(dev_id: str, values: dict, retain: bool) -> dict:
    c = _cfg.get(dev_id)
    if not c or not c.get("on"):
        return values
    cfg = config(dev_id)
    p = cfg["presence"]
    now, keep, inject = _wall(), False, False
    with _lock:
        s = _state(dev_id)
        sig = s["sig"]
        for code, key in SIG.items():
            if code in values:
                sig[key] = values[code]
        if p in values:
            sig["raw"] = bool(values[p])
        moved = bool(sig.get("moving")) and ("radar_moving" in values or "radar_moving_distance" in values)
        if _seen(sig):                                  # also a retained frame: someone came back during a gap
            if s["empty_since"] is not None or not retain:
                _dirty[0] = True
            s["last_target"], s["empty_since"] = now, None
        elif not retain and s["empty_since"] is None:   # a retained OFF: the tick starts the clock (_empty_clock)
            s["empty_since"], _dirty[0] = now, True
        if moved and not retain:
            s["last_motion"], _dirty[0] = now, True
            g = _gate(sig.get("mdist"))
            if s["held"] and g is not None and cfg["exit_on"]:   # at the door gates, or inside the room again
                s["exit_at"] = now if cfg["exit_from"] <= g <= cfg["exit_to"] else None
        entering = (p in values and values[p]) or (moved and not retain)
        if entering and not s["held"]:
            _start(s, now)
            keep, inject = True, p not in values
        if s["held"] and (p in values or inject):
            values[p] = True
    if keep:
        _save_st()
    return values


def _gate(mdist):
    try:
        return max(0, min(8, int(float(mdist) // GATE_CM)))
    except (TypeError, ValueError):
        return None


def why_release(dev_id: str, now: float):
    cfg = config(dev_id)
    with _lock:
        s = _state(dev_id)
        if not s["held"]:
            return None
        empty = s["empty_since"] is not None and not _seen(s["sig"])
        if cfg["exit_on"] and empty and s["exit_at"] is not None and s["empty_since"] >= s["exit_at"] \
                and now - s["empty_since"] >= cfg["empty_s"]:
            return "exit"
        if empty and now - s["empty_since"] >= cfg["silent_s"]:
            return "silent"
        # only a still target with no movement (said once, then ON until it ends) is limited, and only on a radar that
        # reports its targets: a presence alone, or a moving target, keeps the hold
        sig = s["sig"]
        if cfg["still_topic"] and sig.get("still") and not sig.get("moving") \
                and now - (s["last_motion"] or s["since"] or now) >= cfg["max_s"]:
            return "max"
        if s["offline_since"] is not None and now - s["offline_since"] >= max(cfg["silent_s"], OFFLINE_MIN_S):
            return "offline"
    return None


def expected_release(dev_id: str, now: float):
    """{why, in_s} for the earliest release that is running now (the same rules as why_release), or None while a target
    is seen (nothing runs: it holds). Reads only; the hold logic is why_release."""
    cfg = config(dev_id)
    with _lock:
        s = _state(dev_id)
        if not s["held"]:
            return None
        due = []
        if s["empty_since"] is not None and not _seen(s["sig"]):
            due.append((s["empty_since"] + cfg["silent_s"], "silent"))
            if cfg["exit_on"] and s["exit_at"] is not None and s["empty_since"] >= s["exit_at"]:
                due.append((s["empty_since"] + cfg["empty_s"], "exit"))
        sig = s["sig"]
        if cfg["still_topic"] and sig.get("still") and not sig.get("moving"):
            due.append(((s["last_motion"] or s["since"] or now) + cfg["max_s"], "max"))
        if s["offline_since"] is not None:
            due.append((s["offline_since"] + max(cfg["silent_s"], OFFLINE_MIN_S), "offline"))
    if not due:
        return None
    at, why = min(due)
    return {"why": why, "in_s": max(0, round(at - now))}


def release(dev_id: str, why: str) -> None:
    """The hold ends and the rules see that edge: OFF, or the radar's own value when the option is turned off. A
    still target that never moved (max) is not trusted, else the presence stayed ON with no new edge to come."""
    p = config(dev_id)["presence"]
    with _lock:
        s = _state(dev_id)
        if not s["held"]:
            return
        s.update(held=False, exit_at=None, released={"why": why, "at": _wall()})
        raw = bool(s["sig"].get("raw")) and why == "off"
    _save_st()
    dev = core.DEVICES.get(dev_id)
    if dev is None or not p:
        return
    core.log.info(f"[radar] {dev_id}: presence hold released ({why}), now {raw}")
    cur = core.status_copy(dev_id, {"online": True, "values": {}, "raw": {}})
    if (cur.get("values") or {}).get(p) != raw:
        cur.setdefault("values", {})[p] = raw
        core.store_status(dev_id, cur, codes={p})
        core.fire_sensor_triggers(dev_id, dev, {p: raw})


def _offline(dev_id: str, now: float) -> None:
    """Offline (its availability topic, or the core's liveness: no state for long) counts as no target: its last
    still=ON must not keep a hold; released after silent_s like a radar that sees nobody."""
    online = core.status_copy(dev_id, {}).get("online")
    with _lock:
        s = _state(dev_id)
        if online is False and s["offline_since"] is None:
            s["offline_since"], _dirty[0] = now, True
        elif online is not False and s["offline_since"] is not None:
            s["offline_since"], _dirty[0] = None, True


def _empty_clock(dev_id: str, now: float) -> None:
    """A held room that no live frame marked empty (a retained OFF after a restart or an MQTT reconnect) starts its
    empty-room clock here: the radar publishes only on a change. A target seen again stops a running clock. A moving
    target still ON with no new frame counts as a movement now (not written for that alone)."""
    with _lock:
        s = _state(dev_id)
        if not s["held"]:
            return
        if s["sig"].get("moving"):
            s["last_motion"] = now
        if _seen(s["sig"]):
            if s["empty_since"] is not None:
                s["empty_since"], _dirty[0] = None, True
        elif s["empty_since"] is None:
            s["empty_since"], _dirty[0] = now, True


def tick(now: float = None) -> None:
    now = _wall() if now is None else now
    for dev_id in [d for d, c in list(_cfg.items()) if c.get("on")]:
        _offline(dev_id, now)
        _empty_clock(dev_id, now)
        why = why_release(dev_id, now)
        if why:
            release(dev_id, why)
    if _dirty[0] and now - _saved[0] >= SAVE_S:
        with _lock:
            _save_st()


def view(dev_id: str) -> dict:
    with _lock:
        s = dict(_state(dev_id))
        sig = dict(s.pop("sig", {}))
    mod = _module.of(dev_id)
    return {**s, "raw": sig.get("raw"), "moving": sig.get("moving"), "still": sig.get("still"),
            "gate": _module.gate_of(sig.get("mdist"), mod), "door_gate": _gate(sig.get("mdist")), "gate_cm": mod["gate_cm"]}


def load() -> None:
    """The settings and the holds as they were (a restart keeps a hold, its timers too)."""
    with _lock:
        _cfg.clear()
        _cfg.update({k: v for k, v in _read(_cfg_path()).items() if isinstance(v, dict)})
        _st.clear()
        _st.update({k: v for k, v in _read(_st_path()).items() if isinstance(v, dict)})
        for s in _st.values():                          # a hold kept by an older version has no last movement
            if s.get("held") and not s.get("last_motion"):
                s["last_motion"] = s.get("last_target") or _wall()


# ---- routes ----
class HoldBody(core.Body):
    on: bool | None = None
    exit_on: bool | None = None
    exit_from: int | None = None
    exit_to: int | None = None
    empty_s: int | None = None
    max_s: int | None = None
    silent_s: int | None = None
    moving_topic: str | None = None
    still_topic: str | None = None
    distance_topic: str | None = None


def _dev(dev_id: str) -> dict:
    dev = core.DEVICES.get(dev_id)
    if presence_of(dev) is None:
        raise HTTPException(404, "no such radar device")
    return dev


@core.app.get("/api/radar/{dev_id}/hold")
def api_hold(dev_id: str, request: Request):
    """The option, its settings (defaults filled in), their ranges and the hold now."""
    core.house_token_only(request)
    _dev(dev_id)
    return {"device": dev_id, "config": config(dev_id), "limits": LIMITS, "state": view(dev_id)}


@core.app.patch("/api/radar/{dev_id}/hold")
def api_hold_set(dev_id: str, body: HoldBody, request: Request):
    """Turn the option on or off (off releases a hold at once), set the door gates and exit_on, the times, the target topics."""
    core.house_token_only(request)
    _dev(dev_id)
    got = {k: v for k, v in body.model_dump().items() if v is not None}
    with _lock:
        cur = dict(_cfg.get(dev_id) or {})
        for k, v in got.items():
            if k in LIMITS:
                lo, hi = LIMITS[k]
                cur[k] = max(lo, min(hi, int(v)))
            elif k in TOPICS:
                if any(ch in v for ch in "#+\0") or len(v) > 200:
                    raise HTTPException(400, f"{k}: one topic, no wildcards")
                cur[k] = v.strip()
            else:
                cur[k] = bool(v)
        if cur.get("exit_from") is not None and cur.get("exit_to") is not None and cur["exit_from"] > cur["exit_to"]:
            cur["exit_from"], cur["exit_to"] = cur["exit_to"], cur["exit_from"]
        was_on = bool((_cfg.get(dev_id) or {}).get("on"))
        _cfg[dev_id] = cur
        _save_cfg()
    if was_on and not cur.get("on"):
        release(dev_id, "off")
    elif cur.get("on") and not was_on:
        raw = (core.status_copy(dev_id, {}).get("values") or {}).get(config(dev_id)["presence"])
        with _lock:
            s = _state(dev_id)
            s["sig"] = {"raw": bool(raw)}               # targets said before it was off are stale: unknown until a frame
            if raw:                                     # someone is there now: held from now
                _start(s, _wall())
        _save_st()
    _part(dev_id)
    core.mqtt_resubscribe_generic()
    return {"device": dev_id, "config": config(dev_id), "limits": LIMITS, "state": view(dev_id)}


def _forget(dev: dict) -> None:
    with _lock:
        a, b = _cfg.pop(dev.get("id"), None), _st.pop(dev.get("id"), None)
    if a is not None or b is not None:
        _save_cfg()
        _save_st()


def start() -> None:
    """Once the devices are known: the parts of the held devices, and their topics subscribed."""
    for dev_id in list(_cfg):
        _part(dev_id)
    core.mqtt_resubscribe_generic()


load()
core.VALUE_FILTERS.append(filter_values)
core.DEVICE_REMOVED.append(_forget)
core.STARTUP_TASKS.append(start)
