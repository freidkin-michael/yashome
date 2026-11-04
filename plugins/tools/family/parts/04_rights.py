_OPEN_WS = {("WS", "/ws"), ("WS", "/api/family/live")}
_DEV_PATH = re.compile(r"^/api/devices/([^/]+)/(status|control)$")


def _rights(uid):
    return _load().get(uid, {}).get("rights") if uid else None


def _is_admin(uid) -> bool:
    """An administrator: marked so and with full access (a new QR with fewer rights leaves the mark without effect)."""
    d = _load().get(uid) if uid else None
    return bool(d and d.get("sha256") and d.get("admin") is True and d.get("rights") is None)


def _admin_check(request) -> bool:
    return _is_admin(_caller(request))


core.ADMIN_CHECKS.append(_admin_check)


def _trim(path: str, data, rights: dict):
    if path == "/api/devices":
        return [d for d in data if d.get("id") in rights]
    if path == "/api/favorites":
        return [f for f in data if f.get("device") in rights]
    if path == "/api/tab_order" and isinstance(data, dict):        # {tab: [device ...]}
        return {t: [x for x in ids if x in rights] for t, ids in data.items() if isinstance(ids, list)}
    if path == "/api/tile_sizes" and isinstance(data, dict):       # {tab: {device: size}}
        return {t: {k: v for k, v in m.items() if k in rights} for t, m in data.items() if isinstance(m, dict)}
    if path == "/api/rooms/locked" and isinstance(data, dict):
        return {**data, "devices": [x for x in data.get("devices", []) if x in rights]}
    if path == "/api/rooms":
        rooms = [{**r, "devices": [x for x in r.get("devices", []) if x in rights],
                  **({"serves": [x for x in r["serves"] if x in rights]} if isinstance(r.get("serves"), list) else {})} for r in data]
        return [r for r in rooms if r["devices"] or r.get("serves")]
    return data


@core.app.middleware("http")
async def _family_trim(request: Request, call_next):
    """What a restricted phone may call at all is _token_check's; here its lists lose the hidden devices."""
    resp = await call_next(request)
    if request.method != "GET" or request.url.path not in _FILTERED or resp.status_code != 200:
        return resp
    rights = _rights(_caller(request))
    if rights is None:
        return resp
    body = b"".join([chunk async for chunk in resp.body_iterator])
    keep = {k: v for k, v in resp.headers.items() if k.lower() not in ("content-length", "content-type")}
    return JSONResponse(_trim(request.url.path, json.loads(body), rights), headers=keep)


def _ws_trim(websocket, payload):
    """A phone's token is checked again on every tick: revoked or re-paired, it sees nothing."""
    tok = _token_of(websocket.headers, websocket.query_params)
    if not tok.startswith(PREFIX):
        return payload
    uid = _uid_of(tok)
    if uid is None:
        return {}
    rights = _rights(uid)
    return payload if rights is None else {k: v for k, v in payload.items() if k in rights}


def _rights_rename(old: str, new: str):
    """A renamed device keeps its place: the phones' rights, their app screens and their widgets."""
    with _lock:
        data = dict(_load())
        moved, fresh = False, []
        for uid, d in data.items():
            d = dict(d)
            r = d.get("rights")
            if isinstance(r, dict) and old in r:
                d["rights"] = {(new if k == old else k): v for k, v in r.items()}
            for key in ("screen", "widgets"):
                items = d.get(key)
                if isinstance(items, list) and any(isinstance(i, dict) and i.get("dev") == old for i in items):
                    d[key] = [{**i, "dev": new} if isinstance(i, dict) and i.get("dev") == old else i for i in items]
            if d != data[uid]:
                data[uid], moved = d, True
                fresh.append(uid)
        if moved:
            _save(data)
    for uid in fresh:                 # the next tick sends the whole state, under the new id
        _widget_sent.pop(uid, None)


core.ON_RENAME.append(_rights_rename)
core.WS_FILTERS.append(_ws_trim)


class RightsBody(core.Body):
    full: bool
    admin: bool = False           # full access plus: writes NFC cards and lets guests in (forces full)
    devices: dict[str, str] = {}


@core.app.get("/api/family/{uid}/rights")
async def family_rights_get(uid: str, request: Request):
    _dashboard_only(request)
    d = _load().get(_name(uid))
    if d is None:
        raise HTTPException(404, "unknown phone")
    r = d.get("rights")
    return {"uid": uid, "name": d.get("name", uid), "full": r is None, "admin": r is None and d.get("admin") is True, "devices": r or {}}


@core.app.put("/api/family/{uid}/rights")
def family_rights_put(uid: str, body: RightsBody, request: Request):
    _dashboard_only(request)
    uid = _name(uid)
    devs = {k: v for k, v in body.devices.items() if k in core.DEVICES and v in ("view", "control")}
    with _lock:
        data = dict(_load())
        if uid not in data:
            raise HTTPException(404, "unknown phone")
        full = body.full or body.admin
        entry = {k: v for k, v in data[uid].items() if k not in ("rights", "admin")}
        if body.admin:
            entry["admin"] = True
        if not full:
            entry["rights"] = devs
        data[uid] = entry
        _save(data)
    core.log.warning(f"[family] rights {uid}: {'administrator' if body.admin else 'full' if full else f'{len(devs)} device(s)'}")
    return {"uid": uid, "full": full, "admin": body.admin, "devices": devs if not full else {}}


