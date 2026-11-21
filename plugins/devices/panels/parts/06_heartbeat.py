@core.app.post("/api/panels/heartbeat")
@_locked
def heartbeat(body: HeartbeatBody, request: Request):
    """The tablet checks in (address, battery); it learns its panel, charge window and orientation."""
    db = _pair_load(PAIR_DB, {})
    _migrate_id(db, body.id, request)
    d = db.get(body.id)
    if not isinstance(d, dict) or d.get("status") != "bound":
        raise HTTPException(404, "unknown device")
    if not core.is_house_token(request.headers) and _device_of(_key_of(request))[0] != body.id:
        raise HTTPException(403, "this key belongs to another panel")
    now, ip = time.time(), _ip(request) or d.get("ip", "")
    caps = _small(body.caps) if body.caps else {}
    _BEATS[body.id] = {"ip": ip, "seen": now, "beat": now, **({"caps": caps} if caps else {})}
    save = ip != d.get("ip") or not d.get("cam_key") or now - float(d.get("beat") or 0) > BEAT_SAVE_S \
        or (caps and _durable(caps) != _durable(d.get("caps")))
    d["ip"], d["seen"], d["beat"] = ip, now, now
    panel = d.get("panel", "")
    if caps:
        d["caps"] = caps
        pan = _layouts.get(panel)
        if pan is not None and pan.get("caps") != _durable(caps):
            pan["caps"], pan["can"] = _durable(caps), _can(caps)
            _save_layouts()
    if not d.get("cam_key"):
        d["cam_key"] = secrets.token_urlsafe(24)       # the tablet's cameras open only to the house's proxy
    if save:                                           # a beat a minute stays in memory: no flash write each time
        _pair_save(PAIR_DB, db)
    if body.caps:
        _charge_guard(panel, body.caps)
    out = {"ok": True, "panel": panel, "charge": _charge_window(panel), "orientation": _orientation(panel), "cam_key": d["cam_key"],
           "home_pin": d.get("home_pin", True), "home_pin_seq": d.get("pin_seq", 0),   # the house's wish; a new seq = pressed again
           "beacon": _beacon_fw(panel, _layouts[panel]) if panel in _layouts else None}   # None: it sends none
    if caps and _needs_update(caps):
        out["update"] = True                           # a launcher that knows it fetches the published one now
    move = _owner_move(body.id, caps, now)
    if move:
        out["transfer_owner"] = move
    return out


MOVE_EVERY_S, MOVE_CONFIRM_S = 600, 120
_MOVES: dict = {}                                      # tablet id -> when it was last asked to move to APP_ID
_ODD_PKG: dict = {}                                    # tablet id -> a package neither the house's nor listed to move
MIGRATE_FROM = {p.strip() for p in os.environ.get("PANELS_MIGRATE_FROM", "").split(",") if p.strip()}


def _owner_move(did: str, caps: dict, now: float):
    """A launcher of a package listed in PANELS_MIGRATE_FROM is asked to hand the tablet over to the house's (it does
    nothing while that package is not installed there); asked again every MOVE_EVERY_S. One way only: a tablet on the
    house's package, or on one not listed, is never asked. The house's package beating ends it."""
    pkg = (caps or {}).get("pkg")
    if not APP_ID or not pkg:
        return None
    if pkg == APP_ID:
        _ODD_PKG.pop(did, None)
        if _MOVES.pop(did, None) is not None:
            core.log.info(f"[panels] {did}: the tablet is on {APP_ID} now")
        return None
    if pkg not in MIGRATE_FROM:
        _ODD_PKG[did] = pkg
        return None
    _ODD_PKG.pop(did, None)
    if now - _MOVES.get(did, -MOVE_EVERY_S) < MOVE_EVERY_S:
        return None
    _MOVES[did] = now
    core.log.info(f"[panels] {did}: launcher {pkg} asked to move the tablet to {APP_ID}")
    return APP_ID


def _move_health() -> list:
    """The old launcher hands over and goes quiet: the house's package must beat within MOVE_CONFIRM_S."""
    now, rows = time.time(), []
    for did, at in list(_MOVES.items()):
        if float((_BEATS.get(did) or {}).get("beat") or 0) <= at and now - at > MOVE_CONFIRM_S:
            rows.append(core.health_row(f"panels-move-{did}", "warn", "Tablet launcher move",
                                        "{0}: no heartbeat since it was asked to move to {1}",
                                        "Open the tablet over adb: is {1} installed and the device owner?", (did, APP_ID)))
    for did, pkg in list(_ODD_PKG.items()):
        rows.append(core.health_row(f"panels-pkg-{did}", "warn", "Tablet launcher package",
                                    "{0}: its launcher is {1}, neither {2} nor listed to move (PANELS_MIGRATE_FROM)",
                                    "Add {1} to PANELS_MIGRATE_FROM to move it, or install {2} there", (did, pkg, APP_ID)))
    return rows


core.HEALTH_CHECKS.append(_move_health)


CAM_PORTS = {8081}


def _gateway() -> str:
    """This container's default gateway (the docker host side): never a camera address."""
    try:
        for line in open("/proc/net/route").read().splitlines()[1:]:
            f = line.split()
            if f[1] == "00000000":
                return socket.inet_ntoa(struct.pack("<L", int(f[2], 16)))
    except (OSError, ValueError, IndexError):
        pass
    return ""


def _camera_host(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    a = getattr(a, "ipv4_mapped", None) or a
    return not (a.is_loopback or a.is_link_local or a.is_unspecified or a.is_multicast) and str(a) != _gateway()


def _panel_cameras() -> dict:
    """Cameras of the bound tablets as cameras of the house: the address is the one of the last heartbeat,
    so a DHCP move breaks nothing and unbinding removes them. The launcher serves /snapshot and /stream."""
    out = {}
    for did, d in list(_db().items()):
        d = _live(did, d)
        if not isinstance(d, dict) or d.get("status") != "bound" or not d.get("beat") \
                or not _camera_host(str(d.get("ip") or "")):
            continue
        caps = d.get("caps") or {}
        port = caps.get("cam_port") or 8081
        if isinstance(port, bool) or port not in CAM_PORTS:
            continue
        title = (_layouts.get(d.get("panel")) or {}).get("title") or d.get("name") or did
        for cam in caps.get("cameras") or []:
            f = cam.get("facing") if isinstance(cam, dict) else None
            if f not in ("front", "back"):
                continue
            base = f"http://{d['ip']}:{port}"
            out[f"{did}-{f}"] = {"name": f"{title} - {'front' if f == 'front' else 'rear'}",
                                  "snapshot": f"{base}/snapshot?cam={f}", "stream": f"{base}/stream?cam={f}",
                                  "headers": {"X-Cam-Key": d.get("cam_key", "")}}
    return out


_cameras = core.use("cameras")                 # loaded before this one: the file `after`
if _cameras is not None and hasattr(_cameras, "register_source"):
    _cameras.register_source(_panel_cameras)


class ChargerBody(core.Body):
    device: Optional[str] = None
    code: str = "state"
    max: int = CHARGE_MAX
    min: int = CHARGE_MIN


@core.app.put("/api/panels/{name}/charger")
@_locked
def set_charger(name: str, body: ChargerBody):
    """Charge thresholds; with a device, the plug of the charger that switches at them."""
    p = _need(name)
    if not (5 <= body.min < body.max <= 100):
        raise HTTPException(400, "thresholds: 5 <= min < max <= 100")
    entry = {"max": body.max, "min": body.min}
    if body.device:
        cfg = core.DEVICES.get(body.device)
        if not cfg:
            raise HTTPException(404, "unknown device")
        ctl = cfg["_ctl"].get(body.code)
        if not ctl or ctl.get("kind") != "switch" or ctl.get("ro"):
            raise HTTPException(400, f"'{body.code}' is not a switch of '{cfg.get('name') or body.device}'")
        entry.update(device=body.device, code=body.code)
    p["charger"] = entry
    _save_layouts()
    return {"ok": True, "panel": name, "charger": entry}


@core.app.delete("/api/panels/{name}/charger")
@_locked
def clear_charger(name: str):
    had = _need(name).pop("charger", None)
    _save_layouts()
    return {"ok": True, "removed": had}


def _page(fname: str):
    return FileResponse(os.path.join(HERE, "static", fname), media_type="text/html",
                        headers={"Cache-Control": "no-cache"})


