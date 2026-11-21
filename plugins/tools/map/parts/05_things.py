# ---- what can be put on the map ----
def _hook_rows(hooks: list, what: str) -> list:
    """The rows of every plug-in's MAP_THINGS / MAP_LINKS; one that fails is skipped (logged), the others stay."""
    out = []
    for fn in list(hooks):
        try:
            out += [r for r in fn() or [] if isinstance(r, dict)]
        except Exception as e:  # noqa: BLE001 - one plug-in's answer must not empty the map
            core.log.warning(f"[map] {what} {getattr(fn, '__module__', fn)}: {type(e).__name__}: {e}")
    return out


def _things_cfg() -> dict:
    try:
        d = json.loads((core.plugin_data("map") / THINGS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


RELAY_CODES = {"thread_recoveries", "light_indicator_level", "linkquality"}     # a Zigbee or Thread repeater reports only these


def _kind_of(did: str, d: dict) -> str:
    """What a registry device is on a wall: switch, dimmer, socket, lock, motion, climate (a thermometer), door, button, ac, tv, blaster, other."""
    codes = {c.get("code") for c in d.get("controls") or []}
    model = str(d.get("model") or "").lower()
    cat = d.get("category") or ""
    ir = core.use("ir")
    if cat == "tv":
        return "tv"
    if cat == "climate":
        return "ac"
    if d.get("ir_power"):                         # an IR fixture on a wall switch (a lamp with a fan): a lamp of the house
        return "lamp"
    if did.startswith("blaster:") or did in {b.get("node") for b in (getattr(ir, "BLASTERS", None) or [])}:
        return "blaster"
    if cat == "button":
        return "button"
    if cat == "sensor" and codes and codes <= RELAY_CODES:      # a radio relay: nothing but its own health
        return "router"
    if cat == "sensor":
        if codes & {"occupancy", "presence"}:
            return "motion"
        if codes & {"contact", "door"}:
            return "door"
        return "climate" if codes & {"temperature", "humidity"} else "other"
    if cat == "switch":
        if "locked" in codes or "lock" in codes:
            return "lock"
        if any(str(c).startswith("brightness") for c in codes):
            return "dimmer"
        return "socket" if ("plug" in model or codes & {"power", "current", "voltage"}) else "switch"
    return "other"


def _room_label(v) -> str:
    """A room as the owner reads it: a satellite's `room` may hold a dashboard room id."""
    v = str(v or "")
    return next((str(r.get("name") or v) for r in core.get_rooms() or [] if r.get("id") == v), v)


def _dash_room_of(did: str) -> str:
    for r in core.get_rooms() or []:
        if did in (r.get("devices") or []):
            return str(r.get("name") or "")
    return ""


def _area(poly: list) -> float:
    return abs(sum(a["x"] * b["y"] - b["x"] * a["y"] for a, b in zip(poly, poly[1:] + poly[:1]))) / 2


def _zone_of(x: float, y: float, zones: list):
    """The smallest zone (outline) that contains the point, or None."""
    best = None
    for z in zones:
        pts = [(p["x"], p["y"]) for p in z["poly"]]
        inside, j = False, len(pts) - 1
        for i in range(len(pts)):
            if ((pts[i][1] > y) != (pts[j][1] > y)) and x < (pts[j][0] - pts[i][0]) * (y - pts[i][1]) / (pts[j][1] - pts[i][1] or 1e-12) + pts[i][0]:
                inside = not inside
            j = i
        if inside and (best is None or _area(z["poly"]) < _area(best["poly"])):
            best = z
    return best


def _room_referenced(room: dict) -> bool:
    """Something that names the room (by id or name) keeps it from disappearing: a rule, a binding, a favourite, the order of its tab, a satellite."""
    blob = json.dumps([core.cfg_section(k, []) for k in ("automations", "bindings", "favorites", "tab_order")], ensure_ascii=False)
    if any(json.dumps(k, ensure_ascii=False) in blob for k in (room.get("id"), "room:" + str(room.get("id")), room.get("name")) if k):
        return True
    return any(r.get("kind") != "rule" for r in core.room_refs(room["id"])) if room.get("id") else False     # a satellite, a panel ... (ROOM_REFS)


def _new_room_id(taken: set) -> str:
    rid = "z" + uuid.uuid4().hex[:10]
    return rid if rid not in taken else _new_room_id(taken)


def _sync_rooms(zones: list, items: list, unplaced=()) -> dict:
    """The map's zones ARE the dashboard rooms, and so are its rooms with no outline yet (unplaced). A zone takes the room it names (the same name
    keeps the room's id, so rules, voice and favourites keep working) or makes a new one; a device standing in a zone is in that room only; an
    unplaced room whose room got an outline leaves the list; a room with neither stays while a device is left in it and goes when it holds none
    (while something names it, it stays without a tab); with no zone drawn no room goes. Nothing drawn or unplaced: the rooms are left alone.
    -> {zones, unplaced, kept: [rooms kept because something names them], removed: [rooms that went]}"""
    kept, removed = [], []
    unplaced = [dict(u) for u in unplaced or ()]
    if not zones and not unplaced:
        core.set_room_locked((), (), ())
        return {"zones": zones, "unplaced": [], "kept": kept, "removed": removed}
    placed, things = [], set()
    for i in items:
        if i["kind"] == "device":
            if i["dev"] not in core.DEVICES:             # a thing that is no device of the house (an IR blaster): no room member
                things.add(i["dev"])
                continue
            z = _zone_of(i["x"], i["y"], zones)
            if z is not None:
                placed.append((i["dev"], z))

    def apply(rooms):
        by_id = {r["id"]: r for r in rooms}
        by_name = {str(r["name"]).strip().lower(): r for r in rooms}
        wanted = {}                                              # room id -> the name its zone gives it
        for z in zones + unplaced:
            z["name"] = z["name"].strip()
            r = by_id.get(z.get("house_room")) or by_name.get(z["name"].lower())
            if r is None:
                r = {"id": _new_room_id(set(by_id)), "name": z["name"], "devices": []}
                rooms.append(r)
                by_id[r["id"]] = r
                by_name[z["name"].lower()] = r
            z["house_room"] = r["id"]
            wanted.setdefault(r["id"], z["name"])               # two outlines of one room: the first name
        names = {}                                               # the names after the renames: no two alike (swapping two names is fine)
        for r in rooms:
            n = wanted.get(r["id"], r["name"])
            if n.lower() in names and names[n.lower()] != r["id"] and (r["id"] in wanted or names[n.lower()] in wanted):
                raise HTTPException(409, f"a room named '{n}' exists already")
            names[n.lower()] = r["id"]
        for r in rooms:
            r["name"] = wanted.get(r["id"], r["name"])
        for r in rooms:                                         # what an older sync put there
            if things & set(r["devices"]):
                r["devices"] = [d for d in r["devices"] if d not in things]
        for dev, z in placed:                                   # exactly one room: where the icon stands
            for r in rooms:
                if r["id"] == z["house_room"]:
                    if dev not in r["devices"]:
                        r["devices"].append(dev)
                elif dev in r["devices"]:
                    r["devices"].remove(dev)
        zone_rooms = {z["house_room"] for z in zones}
        unplaced[:] = [u for u in unplaced if u["house_room"] not in zone_rooms]     # drawn now: the outline is its place
        loose = {u["house_room"] for u in unplaced}             # no outline yet: always a tab, so it can be found
        hidden = set()
        for r in list(rooms):
            if zones and r["id"] not in zone_rooms | loose and not r["devices"]:   # no zone, no device: the map has no place for it (none drawn: none goes)
                if _room_referenced(r):
                    kept.append({"room": r["name"], "why": "a rule, a favourite or a satellite names it"})
                    hidden.add(r["id"])                            # kept for what names it, but no tab
                else:
                    rooms.remove(r)
                    removed.append(r["name"])
        core.set_room_locked({dev for dev, _ in placed}, zone_rooms, hidden)       # under the lock the room API reads them with
    core.rooms_edit(apply)
    try:                                                         # the rooms live in settings.json: a copy beside the map keeps what the map changed recoverable
        core.atomic_json_dump(core.plugin_data("map") / "rooms.json", core.get_rooms(), indent=1, ensure_ascii=False)
    except OSError as e:
        core.log.warning(f"[map] rooms snapshot not saved: {e}")
    return {"zones": zones, "unplaced": unplaced, "kept": kept, "removed": removed}


def _lock_from_map() -> None:
    """After a start: the placed devices that stand in a zone keep their room from the map, and the zones' rooms stay."""
    d = _load()
    if d["rooms"] or d["unplaced"]:
        zone_rooms = {z.get("house_room") for z in d["rooms"] if z.get("house_room")}
        loose = {u.get("house_room") for u in d["unplaced"]}
        core.set_room_locked((i["dev"] for i in d["items"] if i["kind"] == "device" and _zone_of(i["x"], i["y"], d["rooms"]) is not None), zone_rooms,
                             (r["id"] for r in core.get_rooms() if r["id"] not in zone_rooms | loose and not r.get("devices") and _room_referenced(r)))


def _repair_rooms() -> int:
    """A device standing in a zone that its room does not list (it became a device of the house after the map was saved, so
    the room stayed locked to the map yet empty of it): the map's own sync puts it there. -> how many were missing."""
    with _lock:
        d = _load()
        if not d["rooms"]:
            return 0
        members = {r["id"]: set(r.get("devices") or []) for r in core.get_rooms()}
        miss = []
        for i in d["items"]:
            if i["kind"] != "device" or i["dev"] not in core.DEVICES:
                continue
            z = _zone_of(i["x"], i["y"], d["rooms"])
            if z is not None and z.get("house_room") and i["dev"] not in members.get(z["house_room"], set()):
                miss.append(i["dev"])
        if miss:
            _sync_rooms(d["rooms"], d["items"], d["unplaced"])
            core.log.info(f"[map] rooms: {', '.join(miss)} put into the room of the zone it stands in")
        return len(miss)


async def _repair_loop():
    """A minute after the start (the transports' devices are in by then), then every 10 min."""
    await asyncio.sleep(60)
    while True:
        try:
            await asyncio.to_thread(_repair_rooms)
        except Exception as e:                       # noqa: BLE001 - a bad map file must not stop the loop
            core.log.warning(f"[map] rooms repair: {e}")
        await asyncio.sleep(600)


core.STARTUP_TASKS.append(_repair_loop)
