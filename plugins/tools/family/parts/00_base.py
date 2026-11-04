DB = core.plugin_state_file("family", "family_devices.json")
BRIDGE = "http://family-bridge:8790"
BRIDGE_KEY = os.environ.get("FAMILY_BRIDGE_KEY") or os.environ.get("BRIDGE_KEY", "")   # cutover-compat: BRIDGE_KEY
_BIND = (os.environ.get("BIND_ADDRESS") or "").strip()
_BIND = "" if _BIND in ("0.0.0.0", "::") else _BIND
APP_ID = os.environ.get("FAMILY_APP_ID") or "com.yash.home"
PREFIX = "yfd_"
CLAIM_PREFIX = "yfc_"
LIVE_MAX = 3
RULE_RING_GAP_S = 60
CLOUD = bool(os.environ.get("FAMILY_FIREBASE_DB"))
RING_MIN_S, RING_MAX_S = 5, 300
LIVE_CHECK_S = 30
AUTO_UPDATE = True              # a phone with an older app is told to fetch the built one (at most once an hour); it asks before installing
UPDATE_GAP_S = 3600            # an automatic update command goes to one phone at most this often
PRESENCE_GRACE_S = 600
# who is home: a phone's own Wi-Fi address in the house's network (BIND_ADDRESS's /24), or a gateway (and Wi-Fi name) the house
# learned from such a report (plugin-state/family/home_wifi.json); a phone may also take the home state of a presence device
# (the plug-in presence, by its Wi-Fi MAC): its "presence" field, set in its window on the Family page
HOME_NETS = [ipaddress.ip_network(f"{_BIND}/24", strict=False)] if _BIND else []   # else the phones' address: _home_nets
NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{1,19}$")

CLAIM_S = 3600
_lock = threading.RLock()
_cache = {"mtime": None, "data": {}, "bad": False}


def _load() -> dict:
    try:
        m = DB.stat().st_mtime_ns
    except FileNotFoundError:
        _cache.update(mtime=None, data={}, bad=False)          # a broken file removed: nothing is broken now
        return {}
    if _cache["mtime"] != m:
        try:
            _cache["data"], _cache["bad"] = json.loads(DB.read_text()), False
        except ValueError:
            core.log.error("[family] family_devices.json unreadable: no phone token is accepted, nothing is written")
            _cache["data"], _cache["bad"] = {}, True
        _cache["mtime"] = m
    return _cache["data"]


def _save(data: dict):
    _load()
    if _cache["bad"]:
        raise HTTPException(503, "family_devices.json is unreadable: fix or remove it first")
    core.atomic_json_dump(DB, data, indent=1, sort_keys=True)     # a unique 0600 temp, fsync, rename
    _cache["data"], _cache["mtime"] = data, DB.stat().st_mtime_ns


def _sha(tok: str) -> str:
    return hashlib.sha256(tok.encode()).hexdigest()


_by_sha = {"key": None, "map": {}}


def _sha_index(data: dict) -> dict:
    """sha256 of a phone token -> its uid; rebuilt when _load() hands out another dict (the file changed)."""
    key = (id(data), _cache["mtime"])
    if _by_sha["key"] != key:
        _by_sha.update(key=key, map={d["sha256"]: u for u, d in data.items() if isinstance(d, dict) and d.get("sha256")})
    return _by_sha["map"]


def _uid_of(tok: str):
    """The phone a `yfd_` token belongs to, or None. The QR never holds one: it holds a one-time code
    the app swaps for its token (/api/family/claim), so a photo of a QR opens nothing once used."""
    if not tok.startswith(PREFIX):
        return None
    data, h = _load(), _sha(tok)
    uid = _sha_index(data).get(h)
    if uid is None or not hmac.compare_digest(h, (data.get(uid) or {}).get("sha256") or ""):
        return None
    if data[uid].get("claimed") is False:     # a token from before the one-time codes, never used
        return None
    return uid


def _allowed(rights, method: str, path: str) -> bool:
    """What a phone with these rights may call. None = full access: it uses the house (reads everything, changes what
    core.use_route marks: devices, rules, favourites, the player, voice), it does not set it up (pairing, removing,
    layouts, firmware, computers, backups stay with the house token)."""
    if (method, path) in _OPEN_FOR_RESTRICTED or (method, path) in _OPEN_WS:
        return True
    if rights is None:
        return core.is_use_route(method, path)
    if method == "GET" and path in _FILTERED:
        return True
    m = _DEV_PATH.match(path)
    return bool(m) and m.group(1) in rights and (m.group(2) != "control" or rights[m.group(1)] == "control")


def _token_check(tok: str, method: str, path: str) -> bool:
    if (method, path) == ("WS", "/api/family/live") and tok.startswith(PREFIX) and _cache["bad"]:
        return True                         # the live route itself closes it 1011 ("later"), not 4401 ("revoked")
    uid = _uid_of(tok)
    return uid is not None and _allowed(_rights(uid), method, path)


core.TOKEN_CHECKS.append(_token_check)


def _key_refusal(tok: str, method: str, path: str):
    """A known phone on a route outside its rights: 403 (not for it), not 401 (its key is fine), so the web screen of a
    restricted phone does not take a list it may not read for being signed out."""
    if tok.startswith(PREFIX) and _uid_of(tok) is not None:
        return "not for this phone"
    return None


core.KEY_REFUSALS.append(_key_refusal)


def _token_of(headers, query=None) -> str:
    return core.request_token(headers, query)


def _caller(request: Request):
    """uid of the phone behind this request, or None for the house token (the dashboard)."""
    return _uid_of(_token_of(request.headers, request.query_params))


def _bridge(method: str, path: str, body=None, timeout: float = 20):
    if not BRIDGE_KEY:
        raise HTTPException(503, "FAMILY_BRIDGE_KEY is not set")
    req = urllib.request.Request(BRIDGE + path, method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"X-Bridge-Key": BRIDGE_KEY, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        raise HTTPException(502, f"bridge: {e.read().decode(errors='replace')[:200]}")
    except OSError as e:
        raise HTTPException(503, f"bridge unreachable: {e}")


class PairBody(core.Body):
    name: str = Field("", max_length=60)   # the member's name, any language; the id is made from it
    full: bool = False            # a name not listed yet: full access, else nothing until Rights gives devices
    uid: str = Field("", max_length=20)    # New QR of a listed member: its id, its name stays


class RenameBody(core.Body):
    name: str = Field(max_length=60)


class NameBody(core.Body):
    name: str
    secs: int = Field(60, ge=RING_MIN_S, le=RING_MAX_S)


def _name(n: str) -> str:
    n = (n or "").strip().lower()
    if not NAME_RE.match(n):
        raise HTTPException(400, "name: lowercase latin, 2-20 chars")
    return n


def _new_uid(display: str, have) -> str:
    """The internal id of a new member: latin letters of its name when it has some, else "member"; unique."""
    base = re.sub(r"[^a-z0-9_-]", "", display.lower())[:16]
    base = base if NAME_RE.match(base) else "member"
    uid, n = base, 2
    while uid in have:
        uid, n = f"{base}{n}", n + 1
    return uid


def _dashboard_only(request: Request):
    if _caller(request) is not None:
        raise HTTPException(403, "only the dashboard does this")


def _local_list(skip=()) -> list:
    return [{"uid": uid, "name": d.get("name", uid), "role": "", "token": False, "ack": None,
             "state": "active"} for uid, d in sorted(_load().items()) if uid not in skip]


def _link(d, now) -> str:
    if d.get("sha256") and d.get("claimed") is not False:
        return "connected"
    return "waiting" if d.get("claim_sha") and now - d.get("created", 0) <= CLAIM_S else "qr expired"


