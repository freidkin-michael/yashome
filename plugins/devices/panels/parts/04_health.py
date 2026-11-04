_BEATS: dict = {}           # tablet id -> its last heartbeat (ip, seen, beat, caps): kept in memory
BEAT_SAVE_S = 1800          # written to paired.json at most this often, or when the address or the passport changes


def _live(did: str, d: dict) -> dict:
    """A paired record with its latest heartbeat."""
    return {**d, **_BEATS.get(did, {})} if isinstance(d, dict) else d


class HeartbeatBody(core.Body):
    id: str
    caps: dict = {}


def _orientation(panel: str) -> str:
    """The canvas shape picks landscape or portrait; rotation 180/270 only flips it."""
    lay = _layouts.get(panel) or {}
    base = "portrait" if (lay.get("h") or 0) > (lay.get("w") or 0) else "landscape"
    return ("reverse_" + base) if (lay.get("rotation") or 0) in (180, 270) else base


CHARGE_MIN = 40                 # the charge window of a tablet without a charger plug of its own (percent)
CHARGE_MAX = 85


def _charge_window(panel: str) -> dict:
    cfg = (_layouts.get(panel) or {}).get("charger") or {}
    return {"min": cfg.get("min", CHARGE_MIN), "max": cfg.get("max", CHARGE_MAX)}


_charger_away: set = set()       # charger plugs found offline (logged once an outage)


def _charge_decision(batt, plug_on, lo, hi):
    """True = switch the charger's plug on, False = off, None = leave it (between the thresholds)."""
    if not isinstance(batt, (int, float)) or isinstance(batt, bool):
        return None
    if batt >= hi and plug_on is not False:
        return False
    if batt <= lo and plug_on is not True:
        return True
    return None


def _charge_guard(panel: str, caps: dict):
    """A tablet without root cannot stop charging; a smart plug on its charger can."""
    cfg = (_layouts.get(panel) or {}).get("charger")
    if not cfg or cfg.get("device") not in core.DEVICES:
        return None
    dev, code = cfg["device"], cfg.get("code", "state")
    cur = ((core.status_cache.get(dev) or {}).get("values") or {}).get(code)
    want = _charge_decision(caps.get("battery"), cur, cfg.get("min", CHARGE_MIN), cfg.get("max", CHARGE_MAX))
    if want is None or core.main_loop is None:
        return None
    if (core.status_cache.get(dev) or {}).get("offline_since"):    # the plug is away: nothing would happen
        if dev not in _charger_away:
            _charger_away.add(dev)
            core.log.warning(f"[panels] {panel}: battery {caps.get('battery')} %, but the charger {dev} is offline")
        return None
    _charger_away.discard(dev)
    fut = asyncio.run_coroutine_threadsafe(core.control(dev, core.ControlBody(code=code, value=want)), core.main_loop)

    def said(f, what=f"[panels] {panel}: battery {caps.get('battery')} % -> {dev}/{code} {'on' if want else 'off'}"):
        e = f.exception()                           # a charger plug that is offline is refused (409)
        (core.log.warning(f"{what} not done: {getattr(e, 'detail', e)}") if e else core.log.info(what))
    fut.add_done_callback(said)
    return want


