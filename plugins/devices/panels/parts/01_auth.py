def _sha(tok: str) -> str:
    return hashlib.sha256(tok.encode()).hexdigest()


def _device_of(tok: str):
    """(device id, its record) of a bound panel holding this key, else (None, None)."""
    if not isinstance(tok, str) or not tok.startswith(PREFIX):
        return None, None
    h = _sha(tok)
    for did, d in list(_db().items()):
        if isinstance(d, dict) and d.get("status") == "bound" and hmac.compare_digest(h, d.get("key_sha256", "")):
            return did, d
    return None, None


def _refs(panel: str):
    """(device ids, camera ids, device ids it commands) of this panel's widgets: a panel key sees the
    first, controls only the third (a widget that only shows a sensor gives no control)."""
    devs, cams, ctl = set(), set(), set()
    owner = {t: did for did, cfg in list(core.DEVICES.items()) for c in cfg.get("controls") or [] if isinstance(c, dict)
             for k, t in c.items() if k.endswith("_topic") and isinstance(t, str) and t}
    for w in list((_layouts.get(_resolve(panel)) or {}).get("widgets") or []):
        if not isinstance(w, dict):
            continue
        if isinstance(w.get("device"), str):           # a remote / AC widget presses its device itself
            devs.add(w["device"])
            if w.get("type") in _ACTS:
                ctl.add(w["device"])
        if w.get("type") == "remote":                  # a key of an IR appliance on the TV's card: that device
            ctl |= {b["dev"] for b in w.get("buttons") or [] if isinstance(b, dict) and isinstance(b.get("dev"), str)}
        if isinstance(w.get("cam_id"), str) and w["cam_id"]:
            cams.add(w["cam_id"])
        elif w.get("type") == "camera":
            own = (_layouts.get(_resolve(panel)) or {}).get("device")
            if own:
                cams.add(f"{own}-{'back' if w.get('facing') == 'back' else 'front'}")
        for k in _TOPIC_KEYS:
            t = w.get(k)
            if not isinstance(t, str):
                continue
            lv = t.split("/")
            dev = lv[2] if len(lv) >= 3 and lv[0] == "home" and lv[1] in ("cmd", "state") else owner.get(t)
            if dev:
                devs.add(dev)
                acts = w.get("type") in _ACTS
                if acts and (k in _CMD_KEYS or (k == "state_topic" and w.get("type") in _TAP_TYPES)):
                    ctl.add(dev)
    return devs, cams, ctl


_DEV = re.compile(r"^/api/devices/([^/]+)/(status|control)$")
_CAM = re.compile(r"^/api/camera/([^/]+)/snapshot$")
_LAYOUT = re.compile(r"^/api/panels/([^/]+)/layout$")
_OPEN_GET = {"/api/devices", "/api/health", "/api/weather", "/api/cameras", "/api/panels/ui", "/api/touchmouse"}
_TRIMMED = {"/api/devices", "/api/cameras", "/api/touchmouse"}


def _allowed(panel: str, method: str, path: str) -> bool:
    """What a panel key opens: its own layout and the devices and cameras on it, the tiles' data, /ws."""
    if (method, path) in (("WS", "/ws"), ("POST", "/api/panels/heartbeat"), ("GET", "/api/panels/voice/next"),
                          ("POST", "/api/panels/voice/event")) or (method == "GET" and path in _OPEN_GET):
        return True
    m = _DEV.match(path)
    if m:
        if m.group(2) == "status":
            return method == "GET" and m.group(1) in _refs(panel)[0]
        return method == "POST" and m.group(1) in _refs(panel)[2]
    m = _CAM.match(path)
    if m:
        return method == "GET" and m.group(1) in _refs(panel)[1]
    m = _LAYOUT.match(path)
    return bool(m) and method == "GET" and bool(panel) and _resolve(m.group(1)) == _resolve(panel)


def _token_check(tok: str, method: str, path: str) -> bool:
    did, d = _device_of(tok)
    return did is not None and _allowed(d.get("panel", ""), method, path)


core.TOKEN_CHECKS.append(_token_check)


def _panel_of(headers, query=None):
    """The panel behind a panel key in these headers (or ?token= of a WebSocket); None = not a panel key."""
    tok = core.request_token(headers, query)
    if not tok.startswith(PREFIX):
        return None
    did, d = _device_of(tok)
    return d.get("panel", "") if did else ""


@core.app.middleware("http")
async def _panel_trim(request: Request, call_next):
    """The device, camera and touchmouse lists of a panel key hold only what its widgets and bar use."""
    resp = await call_next(request)
    if request.method != "GET" or request.url.path not in _TRIMMED or resp.status_code != 200:
        return resp
    panel = _panel_of(request.headers)
    if panel is None:
        return resp
    body = b"".join([chunk async for chunk in resp.body_iterator])
    devs, cams, _ctl = _refs(panel)
    lay = _layouts.get(panel) or {}
    bar = {b.get("receiver") for b in lay.get("bar") or [] if isinstance(b, dict)} | \
        {w.get("receiver") for w in lay.get("widgets") or [] if isinstance(w, dict) and w.get("type") == "touchmouse"}
    keep = {"/api/devices": devs, "/api/cameras": cams, "/api/touchmouse": bar}[request.url.path]
    data = [x for x in json.loads(body) if isinstance(x, dict) and x.get("id") in keep]
    hdrs = {k: v for k, v in resp.headers.items() if k.lower() not in ("content-length", "content-type")}
    return JSONResponse(data, headers=hdrs)


def _ws_trim(websocket, payload):
    """Checked on every tick: a key unbound, re-bound or deleted meanwhile sees nothing more."""
    panel = _panel_of(websocket.headers, websocket.query_params)
    if panel is None:
        return payload
    devs = _refs(panel)[0] if panel else set()
    return {k: v for k, v in payload.items() if k in devs}


core.WS_FILTERS.append(_ws_trim)


