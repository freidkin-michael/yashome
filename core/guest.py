# The core: a browser without the front door's login asks to come in; an administrator allows it.
# A part of app.py, run by it in its own namespace in the order of app.CORE_PARTS: the names of the
# other parts and the imports of app.py are at hand here as they were in one file.

# The proxy lets through without its login only /guest, the request routes and keys that start
# with yg_, so the house checks everything about guests itself. A guest key never reaches a lock:
# "no_locks" may use a short list of routes, "view" only reads.
GUEST_PREFIX = "yg_"
GUEST_SCOPES = ("no_locks", "view")
GUEST_HOURS = (1, 2, 8, 24)
GUEST_PENDING_S = 300            # a request waits 5 min for an answer
GUEST_KEEP_S = 900               # a decided request is forgotten after 15 min
GUEST_PENDING_MAX = 10
GUEST_RATE = (5, 600)            # 5 requests per IP in 10 min
GUEST_KEYS_MAX = 50
GUEST_HOUR_MAX = 10              # requests from everyone in an hour; more pause the requests for an hour (a flood)
GUEST_PAUSE_S = 3600

_guest_lock = threading.RLock()
_guest_reqs: dict = {}           # id -> {secret, code, created, ip, ua, state, token, hours}
_guest_hits: dict = {}           # ip -> [request times]
_guest_keys: dict = {}           # gid -> {sha256, scope, expires, ip, ua, created, label}
_guest_recent: list = []         # times of every request in the last hour (all addresses)
_guest_pause = {"until": 0.0}    # a flood paused the requests until then
_guest_cfg = {"accept": True}    # the administrator's switch: does the house take requests at all


def _guest_cfg_file() -> Path:
    return PLUGIN_STATE / "guest" / "settings.json"


try:
    _guest_cfg.update({k: v for k, v in json.loads(_guest_cfg_file().read_text(encoding="utf-8")).items() if k == "accept"})
except FileNotFoundError:
    pass
except Exception as e:                            # noqa: BLE001  a bad file: the default (requests taken)
    log.error(f"[guest] settings.json unreadable: {e}")


def _guest_file() -> Path:
    """plugin-state/guest/keys.json: only sha256 of each key, never the key (the directory made on the first save)."""
    return PLUGIN_STATE / "guest" / "keys.json"


def _guest_save():
    path = plugin_state("guest") / "keys.json"
    _atomic_json_dump(path, _guest_keys, indent=1)
    os.chmod(path, 0o600)


def _guest_load():
    try:
        raw = json.loads(_guest_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return
    except Exception as e:                        # noqa: BLE001  a bad file: no guest key works
        log.error(f"[guest] keys.json unreadable: {e}")
        return
    now = time.time()
    keep = {g: k for g, k in (raw if isinstance(raw, dict) else {}).items()
            if isinstance(k, dict) and k.get("scope") in GUEST_SCOPES and float(k.get("expires") or 0) > now}
    _guest_keys.update(keep)
    if len(keep) != len(raw):
        _guest_save()


try:
    _guest_load()
except Exception as e:                            # noqa: BLE001  never stops the house
    log.error(f"[guest] load: {e}")


def _guest_ua(ua: str) -> str:
    """'Chrome on Windows' from a User-Agent, at most 40 printable characters."""
    ua = ua or ""
    browser = next((n for k, n in (("Edg/", "Edge"), ("OPR/", "Opera"), ("Firefox/", "Firefox"), ("Chrome/", "Chrome"),
                                   ("Safari/", "Safari")) if k in ua), "Browser")
    osn = next((n for k, n in (("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"), ("Windows", "Windows"),
                               ("CrOS", "ChromeOS"), ("Mac OS", "Mac"), ("Linux", "Linux")) if k in ua), "")
    text = f"{browser} on {osn}" if osn else browser
    return "".join(c for c in text if " " <= c <= "~")[:40]


def _guest_ip(request: Request) -> str:
    ip = request.headers.get("x-real-ip") or (request.client.host if request.client else "?")
    return "".join(c for c in ip if c.isalnum() or c in ".:")[:45] or "?"


def _guest_sweep(now: float):
    """Pending requests turn expired after 5 min; decided ones and expired keys are dropped."""
    for rid, r in list(_guest_reqs.items()):
        if r["state"] == "pending" and now - r["created"] > GUEST_PENDING_S:
            r["state"] = "expired"
        if now - r["created"] > GUEST_KEEP_S:
            _guest_reqs.pop(rid, None)
    gone = [g for g, k in _guest_keys.items() if k["expires"] <= now]
    for g in gone:
        _guest_keys.pop(g)
    if gone:
        _guest_save()
    for ip in list(_guest_hits):
        _guest_hits[ip] = [t for t in _guest_hits[ip] if now - t < GUEST_RATE[1]]
        if not _guest_hits[ip]:
            del _guest_hits[ip]


def _guest_key_of(tok: str):
    """The live key record of a yg_ token, else None."""
    if not isinstance(tok, str) or not tok.startswith(GUEST_PREFIX):
        return None
    h = hashlib.sha256(tok.encode()).hexdigest()
    now = time.time()
    with _guest_lock:
        return next((dict(k) for k in _guest_keys.values()
                     if hmac.compare_digest(h, k.get("sha256") or "") and k["expires"] > now), None)


def _is_lockish(dev_id: str) -> bool:
    """A lock or a gate: by its category, a channel named exactly lock/locked/gate (not max_move_gate), or marked sensitive."""
    d = DEVICES.get(dev_id) or {}
    if d.get("category") in ("lock", "gate", "garage") or d.get("sensitive"):
        return True
    codes = [str(c.get("code") or "") for c in d.get("controls") or []] + list((d.get("_ctl") or {}).keys())
    return any(c.lower() in ("lock", "locked", "unlock", "gate", "door_lock") for c in codes) \
        or any(c.get("kind") == "lock" for c in d.get("controls") or [])


def lock_reach() -> tuple:
    """(device ids, rule ids) whose use can reach a lock or a gate: the locks, a switch wired to one (through any
    chain of wiring), a device or button a binding leads from to one of them, and every rule acting on them.
    Rebuilt on each call (a guest's change only): the wiring, the bindings and the rules as they are now."""
    devs = {d for d in list(DEVICES) if _is_lockish(d)}
    try:
        wires = [(e["switch"]["dev"], e["target"].get("dev") or e["target"].get("load") or "") for e in wiring()]
    except Exception:                             # noqa: BLE001  unreadable wiring: every wired switch counts
        wires = []
        devs |= {d for d in DEVICES if d}
    with _bindings_lock:
        binds = [(src, b.get("target") or "") for src, codes in _bindings.items() for gs in codes.values()
                 for b in gs.values() if isinstance(b, dict)]
    grew = True
    while grew:
        before = len(devs)
        devs |= {sw for sw, tg in wires if tg in devs}
        devs |= {src for src, tg in binds if tg in devs}
        grew = len(devs) != before
    rules = set()
    for r in _project_rules():
        touched = {t.get("device") for t in r.get("then") or []} | {w.get("device") for w in r.get("when") or []}
        if touched & devs:
            rules.add(r["id"])
    return devs, rules


# what a no_locks key may change on a core route: a device, its timer, a favourite; never one lock_reach names.
# Rules, bindings, voice and any other route could reach a lock: refused. A plug-in lists its own (GUEST_USE).
_GUEST_USE = (re.compile(r"^/api/devices/([^/]+)/control$"), re.compile(r"^/api/automation/([^/]+)/[^/]+$"),
              re.compile(r"^/api/favorites/.+$"))


# core routes never for a guest, reading included: who lets people in, the helper, the house's machinery and
# the admin's own views (the health report names addresses and faults); each one with what lies under it
_GUEST_HIDDEN = ("/api/guest", "/api/signin", "/api/helper", "/api/esphome", "/api/backups", "/api/wiring",
                 "/api/health/report", "/api/devices/forgotten", "/api/devices/attention", "/api/devices/merge-plan")


def _guest_route(method: str, path: str):
    """(route, plug-in module or None for a core route) routing hands this request to; (None, None) if none.
    A plug-in route: its endpoint lives outside the core, or a core endpoint answers under /api/<id> or
    /plugins/<id> of a loaded plug-in (only plugin_asset's public files stay core). Its package says what guests get."""
    r = _matched_route({"type": "http", "path": path, "root_path": "", "headers": [], "query_string": b"",
                        "method": "GET" if method == "HEAD" else method})
    if r is None:
        return None, None
    mod = getattr(getattr(r, "endpoint", None), "__module__", None) or ""
    if mod != __name__:
        return r, sys.modules.get(".".join(mod.split(".")[:2])) or False
    seg = path.split("/")
    owner = seg[2] if len(seg) > 2 and seg[1] in ("api", "plugins") and any(m["id"] == seg[2] for m in PLUGINS) else ""
    if not owner or (r.endpoint is plugin_asset and _OPEN_ASSET.match(path)):
        return r, None
    return r, sys.modules.get(f"{_PLUGIN_PKG}.{owner}") or False


def _guest_list(plugin, name: str) -> tuple:
    """A plug-in's GUEST_READ / GUEST_USE as a tuple of strings; one bare string counts as one entry."""
    v = getattr(plugin, name, ()) or ()
    if isinstance(v, str):
        return (v,)
    return tuple(x for x in v if isinstance(x, str)) if isinstance(v, (tuple, list, set)) else ()


def _guest_allowed(scope: str, method: str, path: str) -> bool:
    """Default-deny for plug-ins: a guest reads a plug-in route only if the plug-in lists its path in GUEST_READ,
    and a no_locks guest uses one only if it is a use_route matching a GUEST_USE pattern (group 1 = a device id)."""
    if any(path == h or path.startswith(h + "/") for h in _GUEST_HIDDEN):
        return False
    if method == "WS":
        return path == "/ws"
    route, plugin = _guest_route(method, path)
    if route is None:
        return False
    if method in ("GET", "HEAD"):
        return plugin is None or route.path in _guest_list(plugin, "GUEST_READ")
    if scope != "no_locks" or not is_use_route(method, path):
        return False
    for rx in _GUEST_USE if plugin is None else _guest_list(plugin, "GUEST_USE"):
        try:
            m = re.match(rx, path)
        except re.error:                          # a broken pattern of a plug-in opens nothing
            continue
        if m:
            return not (m.groups() and m.group(1) in lock_reach()[0])
    return False


def _guest_token_check(tok: str, method: str, path: str) -> bool:
    k = _guest_key_of(tok)
    return k is not None and _guest_allowed(k["scope"], method, path)


TOKEN_CHECKS.append(_guest_token_check)


def _guest_refusal(tok: str, method: str, path: str):
    """A live guest key on a route it may not use: 403 (the browser keeps its key), not 401."""
    k = _guest_key_of(tok)
    return "a guest may not do this" if k is not None and not _guest_allowed(k["scope"], method, path) else None


KEY_REFUSALS.append(_guest_refusal)


def _guest_ws_trim(websocket, payload):
    """The house token's screens hear of waiting browsers (_meta.guest); a guest key that ran out sees nothing."""
    tok = request_token(websocket.headers, websocket.query_params)
    if tok.startswith(GUEST_PREFIX):
        return payload if _guest_key_of(tok) else {}
    if not (DASHBOARD_TOKEN and hmac.compare_digest(tok.encode(), DASHBOARD_TOKEN.encode())):
        return payload
    with _guest_lock:
        now = time.time()
        waiting = [{"id": i, "code": r["code"], "ua": r["ua"]} for i, r in _guest_reqs.items()
                   if r["state"] == "pending" and now - r["created"] <= GUEST_PENDING_S]
    return {**payload, "_meta": {**(payload.get("_meta") or {}), "guest": waiting}} if waiting else payload


WS_FILTERS.append(_guest_ws_trim)


def _admin_only(request: Request):
    """Who answers, lists and revokes guests: an administrator (the house token, an administrator's phone), never a guest key."""
    if not is_admin_request(request):
        raise HTTPException(403, "only an administrator of the house may let guests in")


class GuestCfgBody(Body):
    accept: bool


@app.get("/api/guest/settings")
def guest_settings_get(request: Request):
    _admin_only(request)
    return {"accept": bool(_guest_cfg.get("accept", True)), "paused_until": int(_guest_pause["until"])}


@use_route
@app.put("/api/guest/settings")
def guest_settings_put(body: GuestCfgBody, request: Request):
    _admin_only(request)
    _guest_cfg["accept"] = bool(body.accept)
    if body.accept:
        _guest_pause["until"] = 0.0               # taken again: a pause from a flood ends too
    path = plugin_state("guest") / "settings.json"
    _atomic_json_dump(path, _guest_cfg, indent=1)
    return {"accept": _guest_cfg["accept"]}


@app.get("/guest")
def guest_page():
    return FileResponse(CHECKOUT / "web" / "guest.html", headers={"Cache-Control": "no-cache"})


@app.post("/api/guest/request")
def guest_request(request: Request):
    ip, now = _guest_ip(request), time.time()
    with _guest_lock:
        _guest_sweep(now)
        if not _guest_cfg.get("accept", True):
            raise HTTPException(403, "this house does not take entry requests now")
        if now < _guest_pause["until"]:
            raise HTTPException(429, "too many entry requests: they are paused for a while")
        if len(_guest_hits.setdefault(ip, [])) >= GUEST_RATE[0]:
            raise HTTPException(429, "too many requests from this address: try again in 10 minutes")
        if sum(r["state"] == "pending" for r in _guest_reqs.values()) >= GUEST_PENDING_MAX:
            raise HTTPException(429, "too many browsers are waiting: try again in a few minutes")
        _guest_recent[:] = [t for t in _guest_recent if now - t < 3600] + [now]
        paused = len(_guest_recent) > GUEST_HOUR_MAX   # a flood from many addresses: paused, the administrators told once
        if paused:
            _guest_pause["until"] = now + GUEST_PAUSE_S
    if paused:
        log.warning(f"[guest] more than {GUEST_HOUR_MAX} entry requests in an hour: paused for {GUEST_PAUSE_S // 60} min")
        for fn in list(GUEST_NOTIFY):
            try:
                fn({"id": "", "paused_until": int(_guest_pause["until"])})
            except Exception:                     # noqa: BLE001
                log.exception("[guest] a GUEST_NOTIFY hook failed")
        raise HTTPException(429, "too many entry requests: they are paused for a while")
    with _guest_lock:
        hits = _guest_hits.setdefault(ip, [])
        hits.append(now)
        rid, secret = secrets.token_urlsafe(16), secrets.token_urlsafe(32)
        code = f"{secrets.randbelow(10 ** 6):06d}"
        ua = _guest_ua(request.headers.get("user-agent", ""))
        _guest_reqs[rid] = {"secret": secret, "code": code, "created": now, "ip": ip, "ua": ua,
                            "state": "pending", "token": "", "hours": 0}
    log.warning(f"[guest] a browser asks to come in: code {code}, {ua}, from {ip}")
    _emit({"kind": "guest_request", "device": "", "id": rid, "code": code, "ua": ua, "source": "guest"})
    with _guest_lock:
        waiting = sum(r["state"] == "pending" for r in _guest_reqs.values())
    for fn in list(GUEST_NOTIFY):                 # the family phones hear of it (no secret goes along)
        try:
            fn({"id": rid, "code": code, "ua": ua, "waiting": waiting})
        except Exception:                         # noqa: BLE001  one hook never stops the request
            log.exception("[guest] a GUEST_NOTIFY hook failed")
    _bump()
    return {"id": rid, "secret": secret, "code": code}


open_route(guest_request)


@app.get("/api/guest/request/{rid}")
def guest_request_state(rid: str, secret: str = ""):
    with _guest_lock:
        _guest_sweep(time.time())
        r = _guest_reqs.get(rid)
        if r is None or not hmac.compare_digest(secret.encode(), r["secret"].encode()):
            raise HTTPException(404, "no such request")
        if r["state"] == "allowed" and r["token"]:
            tok, r["token"] = r["token"], ""          # handed out once, never again
            return {"state": "allowed", "token": tok, "hours": r["hours"]}
        return {"state": r["state"]}


open_route(guest_request_state)


@app.get("/api/guest")
def guest_list(request: Request):
    _admin_only(request)
    now = time.time()
    with _guest_lock:
        _guest_sweep(now)
        pending = [{"id": i, "code": r["code"], "ip": r["ip"], "ua": r["ua"], "age_s": int(now - r["created"])}
                   for i, r in _guest_reqs.items() if r["state"] == "pending"]
        guests = [{"gid": g, "label": k.get("label", ""), "scope": k["scope"], "expires": k["expires"],
                   "ip": k.get("ip", ""), "ua": k.get("ua", "")} for g, k in _guest_keys.items()]
    devs, _ = lock_reach()                        # what no guest key reaches, by name: the owner sees it before allowing
    off = sorted((DEVICES.get(d) or {}).get("name") or d for d in devs if d in DEVICES)
    return {"pending": pending, "guests": sorted(guests, key=lambda x: x["expires"]), "locked_out": off}


class GuestAllowBody(Body):
    hours: int = 2
    scope: str = "no_locks"


def _guest_pending(rid: str) -> dict:
    _guest_sweep(time.time())
    r = _guest_reqs.get(rid)
    if r is None:
        raise HTTPException(404, "no such request")
    if r["state"] != "pending":
        raise HTTPException(409, "this request is no longer waiting")
    return r


@use_route
@app.post("/api/guest/{rid}/allow")
def guest_allow(rid: str, body: GuestAllowBody, request: Request):
    _admin_only(request)
    if body.hours not in GUEST_HOURS:
        raise HTTPException(400, "hours: 1, 2, 8 or 24")
    if body.scope not in GUEST_SCOPES:
        raise HTTPException(400, "rights: no_locks or view")
    with _guest_lock:
        r = _guest_pending(rid)
        if len(_guest_keys) >= GUEST_KEYS_MAX:
            raise HTTPException(429, "too many guest keys: revoke some first")
        tok, gid, now = GUEST_PREFIX + secrets.token_urlsafe(32), secrets.token_urlsafe(8), time.time()
        _guest_keys[gid] = {"sha256": hashlib.sha256(tok.encode()).hexdigest(), "scope": body.scope,
                            "expires": now + body.hours * 3600, "ip": r["ip"], "ua": r["ua"], "created": now, "label": r["ua"]}
        _guest_save()
        r.update(state="allowed", token=tok, hours=body.hours)
    log.warning(f"[guest] code {r['code']} let in for {body.hours} h ({body.scope}): {r['ua']} from {r['ip']}")
    _bump()
    return {"ok": True, "gid": gid}


@use_route
@app.post("/api/guest/{rid}/deny")
def guest_deny(rid: str, request: Request):
    _admin_only(request)
    with _guest_lock:
        r = _guest_pending(rid)
        r["state"] = "denied"
    log.warning(f"[guest] code {r['code']} refused: {r['ua']} from {r['ip']}")
    _bump()
    return {"ok": True}


@use_route
@app.delete("/api/guest/keys/{gid}")
def guest_revoke(gid: str, request: Request):
    _admin_only(request)
    with _guest_lock:
        k = _guest_keys.pop(gid, None)
        if k is None:
            raise HTTPException(404, "no such guest")
        _guest_save()
    log.warning(f"[guest] key revoked: {k.get('ua')} from {k.get('ip')}")
    return {"ok": True}
