# ---------------------------------------------------------------- the room of a phone by the house's BLE beacons
BEACON = core.plugin_state_file("family", "beacon.json")    # {"uuid"}: the house's iBeacon UUID, made once
NEAR_FRESH_S = 180.0
NEAR_MAX = 20
_MAC = re.compile(r"[0-9A-F]{2}(:[0-9A-F]{2}){5}")
_beacon_macs: dict = {}      # node -> its BLE MAC (<node>/beacon/mac, retained)
_near: dict = {}             # uid -> {"room", "room_id", "node", "rssi", "ts"}


def beacon_uuid() -> str:
    """The UUID every beacon of this house sends (its firmware build takes it); the app hears only these."""
    with _lock:
        try:
            u = json.loads(BEACON.read_text(encoding="utf-8")).get("uuid")
        except (OSError, ValueError, AttributeError):
            u = None
        if not (isinstance(u, str) and re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", u)):
            import uuid
            u = str(uuid.uuid4())
            core.atomic_json_dump(BEACON, {"uuid": u})
        return u


def _on_beacon(parts, payload, retain):
    """<node>/beacon/mac: the BLE address the node's beacon sends from; empty = it sends no more."""
    if len(parts) != 3 or parts[2] != "mac":
        return
    mac = (payload.decode("utf-8", "replace") if isinstance(payload, (bytes, bytearray)) else str(payload or "")).strip().upper()
    with _lock:
        if _MAC.fullmatch(mac):
            _beacon_macs[parts[0]] = mac
        else:
            _beacon_macs.pop(parts[0], None)


def _placed() -> set:
    mp = sys.modules.get("yashome_plugins.map")
    if mp is None:
        return set()
    return {i.get("dev") for i in mp._load().get("items") or [] if isinstance(i, dict) and i.get("kind") == "device" and i.get("dev")}


def _node_room(node: str, placed: set):
    """The room a beacon node STANDS in: one of its devices placed on the map, in the room that lists it (the map keeps
    that list); None when it is not on the map. Never the room it serves: a yard-lock bridge in the salon is in the salon."""
    ids = [k for k, d in list(core.DEVICES.items()) if k == node or k.endswith(":" + node)
           or (isinstance(d, dict) and d.get("esphome_node") == node)]
    rooms = core.get_rooms()
    for k in ids:
        if k not in placed:
            continue
        r = next((r for r in rooms if k in (r.get("devices") or [])), None)
        if r is not None:
            return r["id"], r.get("name") or r["id"]
    return None


def _panel_beacons() -> dict:
    """The panels plug-in's beacons of panels in a room ({"major", "ids", "macs"}); empty without that plug-in."""
    get = getattr(core.use("panels"), "beacon_rooms", None)
    return get() if get else {"major": None, "ids": {}, "macs": {}}


def _u16(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 65535 else None


def _near_now(uid: str, now: float):
    n = _near.get(uid)
    return n if n and now - n["ts"] < NEAR_FRESH_S else None


def phones_in_rooms(now: float) -> list:
    """[{uid, name, room_id}]: the phones placed in a room by the beacons they hear, fresh only (the map draws them)."""
    with _lock:
        uids = list(_near)
    names = _load()
    out = []
    for uid in uids:
        n = _near_now(uid, now)
        if n and n.get("room_id"):
            out.append({"uid": uid, "name": str((names.get(uid) or {}).get("name") or uid), "room_id": n["room_id"]})
    return out


@core.app.get("/api/family/beacon")
def family_beacon(request: Request):
    """For the firmware builds: the house's beacon UUID; and which nodes send and where they stand."""
    _dashboard_only(request)
    placed, pb = _placed(), _panel_beacons()
    with _lock:
        macs = dict(_beacon_macs)
    by_panel = {e["panel"]: m for m, e in pb["macs"].items()}
    return {"uuid": beacon_uuid(), "nodes": [{"node": n, "mac": m, "room": (_node_room(n, placed) or (None, None))[1]}
                                            for n, m in sorted(macs.items())],
            "panels": [{"panel": e["panel"], "room": e["room"], "major": pb["major"], "minor": k, "mac": by_panel.get(e["panel"])}
                       for k, e in sorted(pb["ids"].items())]}


@core.app.get("/api/family/me/beacons")
def family_me_beacons(request: Request):
    """The app (when its owner turned room finding on) listens for this UUID only."""
    if _caller(request) is None:
        raise HTTPException(404, "not a family phone")
    return {"uuid": beacon_uuid()}


class NearBody(core.Body):
    heard: list = []             # [{"mac": "AA:..", "rssi": -60, "major"?, "minor"?}] of this house's beacons, the app's last scan


@core.app.post("/api/family/me/near")
def family_me_near(body: NearBody, request: Request):
    """The phone says which beacons it hears; its room is the room of the loudest node placed on the map or panel
    hanging in a room (the panel by its address or by its major/minor: a tablet's address changes). The others, nodes
    not on the map and panels without a room, count for nothing. Nothing heard: no room."""
    uid = _caller(request)
    if uid is None:
        raise HTTPException(404, "not a family phone")
    with _lock:
        by_mac = {m: n for n, m in _beacon_macs.items()}
    placed, best, pb = _placed(), None, _panel_beacons()
    for h in body.heard[:NEAR_MAX]:
        if not isinstance(h, dict) or not isinstance(h.get("rssi"), int) or not -127 <= h["rssi"] <= 20:
            continue
        mac = str(h.get("mac") or "").upper()
        node, panel = by_mac.get(mac), None
        room = _node_room(node, placed) if node else None
        if room is None and not node:
            by_id = pb["major"] is not None and _u16(h.get("major")) == pb["major"]
            e = pb["macs"].get(mac) or (pb["ids"].get(_u16(h.get("minor"))) if by_id else None)
            room, panel = ((e["room_id"], e["room"]), e["panel"]) if e else (None, None)
        if room and (best is None or h["rssi"] > best["rssi"]):
            best = {"room_id": room[0], "room": room[1], "node": node, "panel": panel, "rssi": h["rssi"]}
    with _lock:
        if best:
            _near[uid] = {**best, "ts": time.time()}
        else:
            _near.pop(uid, None)
    return {"room": best["room"] if best else None}


core.NODE_SUBTOPICS["beacon"] = _on_beacon         # <node>/beacon/mac
