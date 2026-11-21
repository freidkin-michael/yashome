class PairingBody(core.Body):
    minutes: int = 5
    off: bool = False


@core.app.post("/api/panels/pairing")
def pairing(body: PairingBody):
    """The discovery module (discover.py) invites panels while this window is open; the word ties answers to it."""
    until = 0 if body.off else time.time() + max(1, min(30, body.minutes)) * 60
    _pair_save(PAIR_FLAG, {"until": until, "magic": "" if body.off else secrets.token_hex(8)}, 0o644)
    return {"ok": True, "seconds": max(0, int(until - time.time()))}


@core.app.get("/api/panels/discovered")
def discovered():
    d = _pair_load(PAIR_SEEN, {})
    flag = _pair_load(PAIR_FLAG, {})
    return {"devices": d.get("devices") or [], "updated": d.get("updated"),
            "pairing": max(0, int(float(flag.get("until") or 0) - time.time())),
            "registered": [{**_public(_live(k, r)), "watch": _watch_of(r), "watch_last": _WATCH.get(k)}
                           for k, r in _pair_load(PAIR_DB, {}).items() if isinstance(r, dict)],
            "esp": _esp.new_list()}


def _public(r: dict) -> dict:
    """A paired record as the dashboard sees it: no key, no code; a bound tablet asking to pair again
    shows as pending (its old binding works until a human checks the new code)."""
    out = {k: v for k, v in r.items() if k not in ("key_sha256", "code", "repair", "cam_key")}
    if isinstance(r.get("repair"), dict):
        out.update(status="pending", repairs=r.get("panel", ""), ip=r["repair"].get("ip"))
    return out


class RegisterBody(core.Body):
    id: str = Field(max_length=64)
    code: str = Field(max_length=16)
    name: str = Field("", max_length=64)
    model: str = Field("", max_length=64)
    android: str = Field("", max_length=32)
    w: int = 0
    h: int = 0
    cams: list = Field([], max_length=8)
    mic: bool = False
    caps: dict = {}


CAPS_MAX = 4096
MAX_PENDING = 20


PENDING_PER_IP = 5
_CAPS_KEYS = {"screen", "cameras", "mic", "speaker", "battery", "charging", "ip", "hold", "app", "app_code", "update_error", "owner", "home_pinned", "android", "ram",
              "sensors", "bt", "cam_port", "charge_ctl", "features", "multitouch", "voice", "voice_port", "wake",
              "sdk", "dpi", "inch", "model", "adb", "dnd", "front", "pkg", "beacon"}


def _small(caps: dict, cams: list = ()) -> dict:
    """The passport's known keys only, and small."""
    caps = {k: v for k, v in caps.items() if k in _CAPS_KEYS}
    if len(json.dumps([caps, list(cams)])) > CAPS_MAX:
        raise HTTPException(413, f"caps: at most {CAPS_MAX} bytes")
    return caps


def _direct(request: Request):
    """Pairing goes by the tablet's own address: through a reverse proxy every tablet has the proxy's."""
    if any(h in request.headers for h in ("x-forwarded-for", "forwarded", "x-real-ip")):
        raise HTTPException(403, "pair a tablet with the dashboard's own address, not through a reverse proxy")


def _ip(request: Request) -> str:
    return request.client.host if request.client else ""


@core.app.post("/api/panels/register")
@_locked
def register(body: RegisterBody, request: Request):
    """The tablet introduces itself with its passport (caps). No key here: a human checks its code first."""
    _direct(request)
    if time.time() > float(_pair_load(PAIR_FLAG, {}).get("until", 0)):
        raise HTTPException(403, "pairing is off")
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", body.id) or not re.fullmatch(r"[A-Za-z0-9]{1,16}", body.code):
        raise HTTPException(400, "bad id or code")
    caps = _small(body.caps, body.cams)
    db = _pair_load(PAIR_DB, {})
    now, ip = time.time(), _ip(request)
    for k in [k for k, d in db.items() if isinstance(d, dict) and d.get("status") != "bound"
              and now - float(d.get("seen") or 0) > KEY_WINDOW_S]:
        db.pop(k)
    for d in db.values():                         # a pairing again nobody confirmed: the record stays as it was
        if isinstance(d, dict) and isinstance(d.get("repair"), dict) and now - float(d["repair"].get("seen") or 0) > KEY_WINDOW_S:
            d.pop("repair")
    pending = sorted((float(d.get("seen") or 0), k, d.get("ip")) for k, d in db.items()
                     if isinstance(d, dict) and d.get("status") != "bound" and k != body.id)
    if body.id not in db and sum(1 for p in pending if p[2] == ip) >= PENDING_PER_IP:
        raise HTTPException(429, f"at most {PENDING_PER_IP} devices waiting per address")
    for t, k, _ip_ in pending[:max(0, len(pending) - MAX_PENDING + 1)]:
        if now - t < 60:
            raise HTTPException(429, "too many devices waiting: try again in a minute")
        db.pop(k)
    old = db.get(body.id) or {}
    if old.get("status") == "bound":
        rep = old.get("repair") if isinstance(old.get("repair"), dict) else None
        if rep is None and body.code == old.get("code") and not old.get("key_sha256"):
            return {"status": "bound"}            # the bound tablet's own register, before its next poll
        if rep is not None and rep.get("ip") != ip and now - float(rep.get("seen") or 0) < KEY_WINDOW_S:
            raise HTTPException(409, "this id was just registered from another address")
        # the same tablet again (reinstalled): its record, in place, once a human checks the new code
        old["repair"] = {"code": body.code, "name": body.name, "caps": caps, "cams": body.cams, "ip": ip, "seen": now}
        _pair_save(PAIR_DB, db)
        return {"status": "pending"}
    if old.get("ip") not in (None, _ip(request)) and time.time() - float(old.get("seen") or 0) < KEY_WINDOW_S:
        raise HTTPException(409, "this id was just registered from another address")
    db[body.id] = {**body.model_dump(), "caps": caps, "ip": ip, "seen": now, "status": "pending"}
    _pair_save(PAIR_DB, db)
    return {"status": "pending"}


core.open_route(register)


@core.app.get("/api/panels/register/{dev_id}")
@_locked
def register_poll(dev_id: str, request: Request):
    """Open (the tablet has no key yet): the key goes out once, within KEY_WINDOW_S of the bind,
    and only to the address the tablet registered from. A device id alone gets nothing."""
    _direct(request)
    db = _pair_load(PAIR_DB, {})
    d = db.get(dev_id)
    if not isinstance(d, dict):
        raise HTTPException(404, "unknown device")
    if d.get("status") != "bound" or isinstance(d.get("repair"), dict):
        return {"status": "pending" if d.get("repair") else d.get("status", "pending")}
    out = {"status": "bound", "panel": d.get("panel", ""), "url": str(request.base_url).rstrip("/")}
    fresh = time.time() - float(d.get("bound_at") or 0) < KEY_WINDOW_S
    if (d.get("key_sha256") and not d.get("rekey")) or not fresh or not d.get("ip") or d.get("ip") != _ip(request):
        return out
    key = PREFIX + secrets.token_urlsafe(32)
    d["key_sha256"], d["key_given"] = _sha(key), time.time()
    d.pop("rekey", None)
    _pair_save(PAIR_DB, db)
    core.log.warning(f"[panels] key handed to {dev_id} at {_ip(request)}")
    return {**out, "token": key}


core.open_route(register_poll)


_CAPS_VOLATILE = ("battery", "charging", "ip", "hold", "adb", "dnd", "front", "beacon")


def _durable(caps):
    """The passport without what changes all the time (that stays in paired.json only)."""
    return {k: v for k, v in (caps or {}).items() if k not in _CAPS_VOLATILE}


def _can(caps):
    can = ["clock", "date", "label", "sensor", "toggle", "dimmer", "button", "weather", "ac", "remote", "touchmouse"]
    return can + (["camera"] if caps.get("cameras") else []) + (["voice"] if caps.get("mic") else [])


class BindBody(core.Body):
    id: str
    code: str
    panel: str
    keep_key: bool = False      # a bound tablet moved to a panel: its key stays, it learns the panel from its heartbeat


@core.app.post("/api/panels/bind")
@_locked
def bind(body: BindBody, request: Request):
    """A human checked the code against the tablet's screen. The canvas is the tablet's own screen,
    landscape; portrait is the layout's rotation. A tablet paired again (the same id) keeps its record:
    a new key, the old one revoked."""
    core.house_token_only(request)
    db = _pair_load(PAIR_DB, {})
    d = db.get(body.id)
    if not isinstance(d, dict):
        raise HTTPException(404, "unknown device")
    rep = d.get("repair") if isinstance(d.get("repair"), dict) else None
    if not hmac.compare_digest(str((rep or d).get("code", "")).encode(), body.code.encode()):
        raise HTTPException(400, "code mismatch")
    if not NAME_RE.fullmatch(body.panel):
        raise HTTPException(400, "panel name: 1-32 latin letters, digits, - or _")
    if (_layouts.get(body.panel) or {}).get("hw", "android") != "android":
        raise HTTPException(409, f"panel '{body.panel}' is an ESP panel")
    if rep:
        d.update({k: rep[k] for k in ("code", "caps", "cams", "ip", "seen") if k in rep},
                 name=d.get("name") if d.get("name_set") else rep.get("name") or d.get("name"))   # a name set in the house stays
        d.pop("repair")
        core.log.warning(f"[panels] {body.id} paired again: the same record, a new key")
    short = body.id[:12]                          # cutover-compat: its record from an older launcher (short id)
    if short != body.id and body.id.startswith("and-") and isinstance(db.get(short), dict):
        gone = db.pop(short)
        _rename_refs(short, body.id)
        core.log.warning(f"[panels] {short} (an older launcher's id, panel {gone.get('panel', '-')}) is {body.id}: "
                         "its old record and key go")
    for name, lay in _layouts.items():            # a tablet serves one panel: off the one it served before
        if name != body.panel and lay.get("device") == body.id:
            for k in ("device", "caps", "can"):
                lay.pop(k, None)
    keep = body.keep_key and d.get("status") == "bound" and not rep and bool(d.get("key_sha256"))
    d.update(status="bound", panel=body.panel, bound_at=time.time())
    if keep:
        d["rekey"] = True                         # its key works on; should it poll from its pairing screen, it gets a new one
    else:
        d.pop("key_sha256", None)                 # a new bind, a new key: the old one dies here
        d.pop("rekey", None)
    _pair_save(PAIR_DB, db)
    caps = d.get("caps") or {}
    sc = caps.get("screen") or {}
    w, h = int(sc.get("w") or d.get("w") or 1024), int(sc.get("h") or d.get("h") or 600)
    w, h = max(16, min(4096, max(w, h))), max(16, min(4096, min(w, h)))
    new = body.panel not in _layouts
    p = _layouts.setdefault(body.panel, {})
    p.setdefault("title", str(d.get("name") or d.get("model") or body.panel)[:40])
    p.setdefault("widgets", [])
    if new:
        p["fit_content"] = True                   # a new panel's content fits its widgets; an existing one keeps its look
    p.update(hw="android", w=w, h=h, device=body.id, caps=_durable(caps), can=_can(caps))
    _save_layouts()
    return {"ok": True, "panel": body.panel, "w": w, "h": h, "can": _can(caps)}


class HomePinBody(core.Body):
    home_pin: Optional[bool] = None
    name: Optional[str] = None           # the tablet's name in the house (it outlives a new pairing)


@core.app.patch("/api/panels/bind/{dev_id}")
@_locked
def home_pin(dev_id: str, body: HomePinBody, request: Request):
    """Settings -> Panels: the tablet keeps its launcher as HOME (pinned, as a device owner) or releases it (another HOME may be chosen);
    the launcher takes it at its next heartbeat."""
    core.house_token_only(request)
    db = _pair_load(PAIR_DB, {})
    d = db.get(dev_id)
    if not isinstance(d, dict) or d.get("status") != "bound":
        raise HTTPException(404, "unknown device")
    if body.home_pin is None and body.name is None:
        raise HTTPException(400, "nothing to change")
    if body.name is not None:
        d["name"] = core.check_name(body.name, "tablet", [x.get("name") for k, x in db.items() if k != dev_id and isinstance(x, dict)], most=64)
        d["name_set"] = True
    if body.home_pin is not None:
        d["home_pin"], d["pin_seq"] = body.home_pin, int(d.get("pin_seq") or 0) + 1  # pressed again: taken even if it equals the last wish
    _pair_save(PAIR_DB, db)
    return {"ok": True, "home_pin": d.get("home_pin", True), "name": d.get("name")}


@core.app.delete("/api/panels/bind/{dev_id}")
@_locked
def unbind(dev_id: str, request: Request):
    core.house_token_only(request)
    db = _pair_load(PAIR_DB, {})
    if db.pop(dev_id, None) is None:
        raise HTTPException(404, "unknown device")
    _BEATS.pop(dev_id, None)
    _pair_save(PAIR_DB, db)
    for p in _layouts.values():
        if p.get("device") == dev_id:
            for k in ("device", "caps", "can"):
                p.pop(k, None)
            _save_layouts()
    return {"ok": True}


def _migrate_id(db: dict, dev_id: str, request: Request):
    """cutover-compat: launchers before the full ANDROID_ID sent "and-" + its first 8 characters. A bound
    record under that short id, whose own key this request holds, takes the full id in place."""
    short = dev_id[:12]
    old = db.get(short)
    if dev_id == short or dev_id in db or not dev_id.startswith("and-") or not isinstance(old, dict):
        return
    if old.get("status") != "bound" or _device_of(_key_of(request))[0] != short:
        return
    db[dev_id] = db.pop(short)
    if short in _BEATS:
        _BEATS[dev_id] = _BEATS.pop(short)
    _rename_refs(short, dev_id)
    _save_layouts()
    _pair_save(PAIR_DB, db)
    core.log.warning(f"[panels] {short} is {dev_id} now (the full ANDROID_ID)")


def _rename_refs(old: str, new: str):
    """A tablet's id changed: the layouts follow (the tablet a panel shows on, the cameras widgets use)."""
    for p in _layouts.values():
        if p.get("device") == old:
            p["device"] = new
        for w in p.get("widgets") or []:
            if isinstance(w, dict) and isinstance(w.get("cam_id"), str) and w["cam_id"].startswith(old + "-"):
                w["cam_id"] = new + w["cam_id"][len(old):]


