"""Where each presence ON of a radar came from: on every raw OFF->ON the gate of the moving distance at that moment (or
the first reading within a short window after it) and how long the ON lasted. One history event per ON (kind
radar_trigger), a ring of the last ones for the card, and the short ones (blips) counted per gate for 24 h. A read-only
observer in core.VALUE_FILTERS, first, so it sees the radar's own value whether the hold is on or off. Nothing is sent."""
import json
import math
import threading
import time

import app as core

from . import _hold, _module

DEFAULTS = {"trig_n": 10, "trig_blip_s": 15, "trig_window_s": 3, "trig_log": 1}
LIMITS = {"trig_n": (1, 50), "trig_blip_s": (1, 120), "trig_window_s": (1, 10), "trig_log": (0, 1)}
CACHE_S = 30
WITH_S = 0.5                    # a distance this close to the ON is "with" it (below the smallest window)
MIN_CM, MAX_CM = 0, 5000        # a distance of 0 means no target; the longest range is 16 x 70 cm
KEEP_S = 86400
KEEP_N = 50                     # the newest ones are kept whatever their age
RING_MAX = 500
_lock = threading.RLock()
_ring = {}                      # device id -> {raw, last_cm, items}
_info_c = {}                    # device id -> (read at, number of controls, answer)
_cfg_c = [0.0, None]
SETTINGS = lambda: dict(DEFAULTS)       # noqa: E731 - the plug-in puts its settings() here


def _wall() -> float:
    return time.time()


def _path():
    return core.plugin_state("radar") / "triggers.json"


def _save() -> None:
    with _lock:
        data = {d: {"raw": r.get("raw"), "last_cm": r.get("last_cm"), "items": r["items"]} for d, r in _ring.items()}
        p = _path()
        p.parent.mkdir(parents=True, exist_ok=True)
        core.atomic_json_dump(p, data, indent=None)


def _cfg() -> dict:
    now = _wall()
    with _lock:
        if _cfg_c[1] is not None and 0 <= now - _cfg_c[0] < CACHE_S:
            return _cfg_c[1]
    try:
        raw = SETTINGS()
    except Exception:                                       # noqa: BLE001 - the defaults
        raw = {}
    out = {}
    for k, (lo, hi) in LIMITS.items():
        v = raw.get(k, DEFAULTS[k])
        v = v if isinstance(v, (int, float)) and not isinstance(v, bool) else DEFAULTS[k]
        out[k] = int(max(lo, min(hi, v)))
    with _lock:
        _cfg_c[0], _cfg_c[1] = now, out
    return out


def drop_cfg() -> None:
    with _lock:
        _cfg_c[1] = None


def _info(dev_id: str):
    """(presence code, distance codes, module) of a device, or None when it has no presence; kept CACHE_S seconds."""
    now = _wall()
    dev = core.DEVICES.get(dev_id) or {}
    n = len(dev.get("controls") or [])
    with _lock:
        got = _info_c.get(dev_id)
        if got and got[1] == n and 0 <= now - got[0] < CACHE_S:
            return got[2]
    pres = _hold.presence_of(dev)
    out = None
    if pres:
        top = _hold.config(dev_id).get("distance_topic")
        codes = {c["code"] for c in dev.get("controls") or [] if top and c.get("state_topic") == top and c.get("code")}
        out = (pres["code"], codes, _module.of(dev_id))
    with _lock:
        _info_c[dev_id] = (now, n, out)
    return out


def _num(v):
    if isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) and MIN_CM < x <= MAX_CM else None


def _open_item(r: dict):
    it = r["items"][-1] if r["items"] else None
    return it if it is not None and it.get("open") else None


def _resolve(it: dict, found: str, cm, mod: dict) -> None:
    it["found"] = found
    it["cm"] = None if cm is None else round(cm)
    it["gate"] = None if cm is None else _module.gate_of(cm, mod)


def _prune(r: dict, now: float) -> None:
    items = r["items"]
    keep = [it for i, it in enumerate(items) if now - it["at"] < KEEP_S or i >= len(items) - KEEP_N]
    r["items"] = keep[-RING_MAX:]


def _log(dev_id: str, it: dict) -> None:
    """The history event of a resolved ON; with trig_log off nothing is written, now or later."""
    try:
        with _lock:
            if it.get("logged") or it.get("found") is None:
                return
        if _cfg()["trig_log"]:
            i = _info(dev_id)
            if i is None:
                return
            mod = _module.of(dev_id)
            core.emit_event({"kind": "radar_trigger", "device": dev_id, "code": i[0], "new": it.get("gate"), "gate": it.get("gate"),
                             "distance_cm": it.get("cm"), "gate_cm": mod["gate_cm"], "module": mod["module"],
                             "found": it["found"], "source": "device", "ts": it["at"]})
        with _lock:
            it["logged"] = True
    except Exception as e:                                  # noqa: BLE001 - tried again by the tick
        core.log.warning(f"[radar] trigger event of {dev_id}: {e}")


def observe(dev_id: str, values: dict, retain: bool) -> None:
    try:
        _observe(dev_id, values, retain)
    except Exception as e:                                  # noqa: BLE001 - a filter must never hurt the report
        core.log.warning(f"[radar] triggers {dev_id}: {type(e).__name__}: {e}")
    return None


def _observe(dev_id: str, values: dict, retain: bool) -> None:
    i = _info(dev_id)
    if i is None:
        return
    p, dcodes, mod = i
    has_p = p in values
    cm = next((x for x in (_num(values.get(c)) for c in dcodes if c in values) if x is not None), None)
    if not has_p and (cm is None or retain):
        return
    now = _wall()
    todo, changed = [], False
    with _lock:
        r = _ring.setdefault(dev_id, {"raw": None, "last_cm": None, "items": []})
        if cm is not None and not retain:
            r["last_cm"] = [cm, now]
            it = r["items"][-1] if r["items"] else None
            if it is not None and it.get("found") is None:
                d = now - it["at"]
                if d <= WITH_S:
                    _resolve(it, "with", cm, mod)
                elif d <= it["win"]:
                    _resolve(it, "after", cm, mod)
                if it["found"] is not None:
                    todo.append(it)
                    changed = True
        if has_p:
            on = bool(values[p])
            if retain:
                r["raw"] = on
                it = _open_item(r)
                if it is not None and not on:
                    it.update(open=False, cut=True)
                    changed = True
            elif on and r["raw"] is not True:
                r["raw"] = True
                it = {"at": now, "win": _cfg()["trig_window_s"], "gate": None, "cm": None, "found": None, "s": None,
                      "open": True, "cut": False, "logged": False}
                last = r["last_cm"]
                if last and 0 <= now - last[1] <= WITH_S:
                    _resolve(it, "with", last[0], mod)
                elif last and 0 <= now - last[1] <= it["win"]:
                    _resolve(it, "before", last[0], mod)
                if it["found"] is not None:
                    todo.append(it)
                r["items"].append(it)
                _prune(r, now)
                changed = True
            elif not on:
                r["raw"] = False
                it = _open_item(r)
                if it is not None:
                    if it["found"] is None:
                        _resolve(it, "never", None, mod)
                        todo.append(it)
                    it.update(open=False, s=max(0.0, now - it["at"]))
                    changed = True
    for it in todo:
        _log(dev_id, it)
    if changed:
        _save()


def tick(now: float = None) -> None:
    now = _wall() if now is None else now
    todo, changed = [], False
    with _lock:
        for dev_id, r in _ring.items():
            for it in r["items"]:
                if it.get("found") is None and now - it["at"] > it["win"]:
                    _resolve(it, "never", None, _module.of(dev_id))
                    changed = True
                if it.get("found") is not None and not it.get("logged"):
                    todo.append((dev_id, it))
            n = len(r["items"])
            _prune(r, now)
            changed = changed or n != len(r["items"])
    for dev_id, it in todo:
        _log(dev_id, it)
    if changed or todo:
        _save()


def forget(dev: dict) -> None:
    dev_id = (dev or {}).get("id")
    if not dev_id:
        return
    with _lock:
        had = _ring.pop(dev_id, None) is not None
        _info_c.pop(dev_id, None)
    _module.drop(dev_id)
    drop_cfg()
    if had:
        _save()


def view(dev_id: str, now: float = None) -> dict:
    """The card's list: the last `trig_n` ONs newest first, the short ones counted per gate over 24 h, and what the
    device offers (a distance channel at all, the module's gate width)."""
    now = _wall() if now is None else now
    cfg = _cfg()
    try:
        i = _info(dev_id)
    except Exception:                                       # noqa: BLE001 - an unknown device: an empty card
        i = None
    mod = i[2] if i else _module.of(dev_id)
    with _lock:
        items = [dict(it) for it in (_ring.get(dev_id) or {}).get("items", [])]
    blips = {}
    for it in items:
        if it.get("s") is not None and not it.get("cut") and not it.get("open") and it["s"] < cfg["trig_blip_s"] and it["at"] >= now - KEEP_S:
            blips[it.get("gate")] = blips.get(it.get("gate"), 0) + 1
    order = sorted(blips, key=lambda g: (g is None, g if g is not None else 0))
    shown = [{"at": it["at"], "gate": it.get("gate"), "cm": it.get("cm"), "found": it.get("found"),
              "s": None if it.get("s") is None else round(it["s"], 1), "open": bool(it.get("open")), "cut": bool(it.get("cut"))}
             for it in reversed(items[-cfg["trig_n"]:])]
    return {"items": shown, "total": len(items), "blips": [{"gate": g, "count": blips[g]} for g in order],
            "n": cfg["trig_n"], "blip_s": cfg["trig_blip_s"], "window_s": cfg["trig_window_s"], "log": cfg["trig_log"],
            "distance": bool(i and i[1]), "module": mod["module"], "gate_cm": mod["gate_cm"], "max_gate": mod["max_gate"]}


def load() -> None:
    """The ring as it was: an ON open at the restart is cut (its length unknown), a pending one resolves to never."""
    try:
        raw = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    with _lock:
        _ring.clear()
        _info_c.clear()
        for dev_id, r in (raw.items() if isinstance(raw, dict) else ()):
            items = [it for it in (r.get("items") if isinstance(r, dict) else None) or [] if isinstance(it, dict) and "at" in it]
            for it in items:
                if it.get("open"):
                    it.update(open=False, cut=True, s=None)
                if it.get("found") is None:
                    it.update(found="never", logged=False)
            _ring[dev_id] = {"raw": None, "last_cm": None, "items": items}


load()
core.VALUE_FILTERS.insert(0, observe)
core.DEVICE_REMOVED.append(forget)
