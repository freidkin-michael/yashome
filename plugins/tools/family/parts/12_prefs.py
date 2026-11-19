# ------------------------------------------- the phone's settings and its screen's choices, set from the dashboard (Family -> phone)
APP_LANGS = ("", "en", "ru")    # the app's own languages (res/xml/locales_config.xml); "" = the phone's own


class PrefsBody(core.Body):
    beacons: bool | None = None                               # room finding by the house beacons
    debug: bool | None = None                                 # the app keeps its debug log
    lang: str | None = Field(default=None, max_length=8)      # the app's language


def _prefs_of(d: dict) -> dict:
    """None: never set here, the phone keeps what it has (a phone that turned room finding on itself keeps it)."""
    p = (d or {}).get("prefs") or {}
    return {"beacons": p.get("beacons"), "debug": p.get("debug"), "lang": p.get("lang"), "log_wanted": bool((d or {}).get("log_wanted"))}


def _to_phone(uid: str, cmd: dict) -> bool:
    """cmd down the live link; else it waits for the phone's next pull (one of its kind) and the phone is tickled. True: delivered now."""
    if _send_live(uid, cmd):
        return True
    _pending_cmds[uid] = [c for c in _pending_cmds.get(uid, []) if c.get("cmd") != cmd["cmd"]] + [cmd]
    if CLOUD:
        _tickle(uid)
    return False


def _phone_entry(uid: str) -> dict:
    d = _load().get(uid)
    if d is None:
        raise HTTPException(404, "unknown phone")
    return d


@core.app.put("/api/family/{uid}/prefs")
def family_prefs_put(uid: str, body: PrefsBody, request: Request):
    """The phone's settings: what is given changes; the app applies them as they arrive (and reads them at every start, GET me)."""
    _dashboard_only(request)
    uid = _name(uid)
    if body.lang is not None and body.lang not in APP_LANGS:
        raise HTTPException(400, "language: " + ", ".join(x or "the phone's" for x in APP_LANGS))
    with _lock:
        data = dict(_load())
        if uid not in data:
            raise HTTPException(404, "unknown phone")
        p = dict(data[uid].get("prefs") or {})
        p.update({k: v for k, v in body.model_dump().items() if k in body.model_fields_set and v is not None})
        data[uid] = {**data[uid], "prefs": p}
        _save(data)
        prefs = _prefs_of(data[uid])
    now = _to_phone(uid, {"cmd": "prefs", **{k: prefs[k] for k in ("beacons", "debug", "lang") if prefs[k] is not None}})
    return {**prefs, "now": now}


@core.app.post("/api/family/{uid}/logrequest")
def family_log_request(uid: str, request: Request):
    """Ask the phone for its log: it sends it at once when it is reachable, else at its next start or pull; the flag stays until it came."""
    _dashboard_only(request)
    uid = _name(uid)
    with _lock:
        data = dict(_load())
        if uid not in data:
            raise HTTPException(404, "unknown phone")
        data[uid] = {**data[uid], "log_wanted": True}
        _save(data)
    return {"now": _to_phone(uid, {"cmd": "log"})}


def _log_came(uid: str):
    with _lock:
        data = dict(_load())
        if uid in data and data[uid].get("log_wanted"):
            data[uid] = {k: v for k, v in data[uid].items() if k != "log_wanted"}
            _save(data)


@core.app.get("/api/family/{uid}/screen/options")
def family_screen_options(uid: str, request: Request):
    """What may go on this phone's Home (its rights): a device whole, one of its channels, its remote; and the rooms it may show."""
    _dashboard_only(request)
    uid = _name(uid)
    _phone_entry(uid)
    return _ui.options(_rights(uid), core.house_lang())
