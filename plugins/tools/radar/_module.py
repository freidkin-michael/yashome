"""Which radar module a device carries and so how wide its gates are: an LD2420 (its description has the radar_apply
button) has 16 gates of ~0.7 m, an LD2410 or a device with no description 9 gates of 0.75 m. Read only."""
import threading
import time

import app as core

CACHE_S = 30
MODULES = {"ld2420": (70, 15), "ld2410": (75, 8), "generic": (75, 8)}     # gate width in cm, the last gate
_lock = threading.Lock()
_cache = {}                     # device id -> (read at, answer)


def _wall() -> float:
    return time.time()


def _read(dev_id: str) -> str:
    dev = core.DEVICES.get(dev_id)
    fw = core.use("fwdesc")
    if not dev or fw is None:
        return "generic"
    try:
        desc = fw.description_of(dev)[1]
    except Exception:                                       # noqa: BLE001 - no usable description: a generic radar
        return "generic"
    ents = [e for e in (desc or {}).get("entities") or [] if isinstance(e, dict)]
    if any(e.get("role") == "radar_apply" and e.get("command_topic") for e in ents):
        return "ld2420"
    return "ld2410" if any(str(e.get("role") or "").startswith("radar_") for e in ents) else "generic"


def of(dev_id: str) -> dict:
    """{module, gate_cm, max_gate} of a device, kept CACHE_S seconds."""
    now = _wall()
    with _lock:
        got = _cache.get(dev_id)
        if got and now - got[0] < CACHE_S:
            return got[1]
    name = _read(dev_id)
    out = {"module": name, "gate_cm": MODULES[name][0], "max_gate": MODULES[name][1]}
    with _lock:
        _cache[dev_id] = (now, out)
    return out


def drop(dev_id: str = None) -> None:
    with _lock:
        if dev_id is None:
            _cache.clear()
        else:
            _cache.pop(dev_id, None)


def gate_of(cm, mod: dict):
    """The gate of a distance in cm within the module's gates; None for a value that is no number."""
    try:
        return max(0, min(mod["max_gate"], int(float(cm) // mod["gate_cm"])))
    except (TypeError, ValueError, OverflowError):
        return None
