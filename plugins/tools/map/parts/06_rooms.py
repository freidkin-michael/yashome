# ---- the rooms are the map's: made, renamed and deleted here (the core's room routes hand them over: ROOMS_OWNER, docs/plugins.md) ----
class RoomName(core.Body):
    name: str = Field(min_length=1, max_length=40)


def _named(d: dict, name: str, rid: str = "") -> bool:
    n = name.strip().lower()
    return any(str(r.get("name", "")).strip().lower() == n and r.get("id") != rid for r in core.get_rooms()) or \
        any(z["name"].strip().lower() == n and z.get("house_room") != rid for z in d["rooms"] + d["unplaced"])


def create_room(name: str) -> dict:
    """A room with no outline yet (drawn later on the map, or never): an unplaced zone and its dashboard room. -> the room."""
    name = name.strip()
    with _lock:
        d = _load()
        if not name or _named(d, name):
            raise HTTPException(409, f"a room named '{name}' exists already")
        d["unplaced"].append({"id": "u" + uuid.uuid4().hex[:10], "name": name, "house_room": ""})
        res = _sync_rooms(d["rooms"], d["items"], d["unplaced"])
        d.update(rev=d["rev"] + 1, rooms=res["zones"], unplaced=res["unplaced"])
        _save(d)
        rid = d["unplaced"][-1]["house_room"]
    return next(r for r in core.get_rooms() if r["id"] == rid)


def rename_room(rid: str, name: str) -> dict:
    """The room's new name: its outline (or its unplaced entry) carries it."""
    name = name.strip()
    with _lock:
        d = _load()
        mine = [z for z in d["rooms"] + d["unplaced"] if z.get("house_room") == rid]
        if not mine and not any(r["id"] == rid for r in core.get_rooms()):
            raise HTTPException(404, "unknown room")
        if not name or _named(d, name, rid):
            raise HTTPException(409, f"a room named '{name}' exists already")
        if mine:
            for z in mine:
                z["name"] = name
            res = _sync_rooms(d["rooms"], d["items"], d["unplaced"])
            d.update(rev=d["rev"] + 1, rooms=res["zones"], unplaced=res["unplaced"])
            _save(d)
        else:                                                    # kept only for what names it (no tab): the name is the core's alone
            core.rooms_edit(lambda rooms: [r.update(name=name) for r in rooms if r["id"] == rid])
    return next(r for r in core.get_rooms() if r["id"] == rid)


def delete_room(rid: str) -> None:
    """The room goes, with its outline on the map; its devices are in no room after it."""
    with _lock:
        d = _load()
        if not any(z.get("house_room") == rid for z in d["rooms"] + d["unplaced"]) and not any(r["id"] == rid for r in core.get_rooms()):
            raise HTTPException(404, "unknown room")
        d["rooms"] = [z for z in d["rooms"] if z.get("house_room") != rid]
        d["unplaced"] = [u for u in d["unplaced"] if u.get("house_room") != rid]
        core.rooms_edit(lambda rooms: rooms.__setitem__(slice(None), [r for r in rooms if r["id"] != rid]))
        res = _sync_rooms(d["rooms"], d["items"], d["unplaced"])
        d.update(rev=d["rev"] + 1, rooms=res["zones"], unplaced=res["unplaced"])
        d["openings"], _ = _on_walls(d)
        _save(d)


@core.app.post("/api/map/rooms")
def map_room_new(body: RoomName, request: Request):
    _owner(request)
    return {"ok": True, "room": create_room(body.name)}


@core.app.put("/api/map/rooms/{rid}")
def map_room_rename(rid: str, body: RoomName, request: Request):
    _owner(request)
    return {"ok": True, "room": rename_room(rid, body.name)}


@core.app.delete("/api/map/rooms/{rid}")
def map_room_delete(rid: str, request: Request):
    _owner(request)
    delete_room(rid)
    return {"ok": True}


def _migrate_rooms() -> None:
    """Once: a dashboard room the map has no zone for becomes an unplaced room of the map (map.json and the rooms as they were backed up first,
    with their sha256, into plugin-state/map/rooms-migration-<UTC>/; plugin-data/map/.rooms-migrated marks it done)."""
    mark = core.plugin_data("map") / ".rooms-migrated"
    if mark.exists():
        return
    with _lock:
        d = _load()
        known = {z.get("house_room") for z in d["rooms"] + d["unplaced"]}
        loose = [r for r in core.get_rooms() if r["id"] not in known]
        try:                                                     # a house it cannot write (read-only): next start again
            out = ""
            if loose:
                out = core.plugin_state("map") / f"rooms-migration-{time.strftime('%Y%m%d-%H%M%S', time.gmtime())}"
                out.mkdir(parents=True, exist_ok=True)
                lines = []
                for name, data in (("map.json", _file().read_bytes() if _file().is_file() else None),
                                   ("rooms.json", json.dumps(core.get_rooms(), indent=1, ensure_ascii=False).encode())):
                    if data is not None:
                        (out / name).write_bytes(data)
                        lines.append(f"{hashlib.sha256(data).hexdigest()}  {name}")
                (out / "manifest.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
                d["unplaced"] += [{"id": "u" + uuid.uuid4().hex[:10], "name": r["name"], "house_room": r["id"]} for r in loose]
                d["rev"] += 1
                _save(d)
                core.log.info(f"[map] {len(loose)} rooms of the dashboard taken over as rooms with no outline yet; backup in {out}")
            core.atomic_json_dump(mark, {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "rooms": [r["name"] for r in loose], "backup": str(out)})
        except OSError as e:
            core.log.warning(f"[map] rooms not taken over yet, next start again: {e}")


def _rename_refs(d: dict, things: dict, old: str, new: str) -> dict:
    """A device key that becomes another (a rename, a merge): its icons point at the new one (an icon of the new one is
    there already: the old one's goes, one thing has one icon); things.json's entries and members too."""
    n = {"icons": 0, "things": 0}
    has_new = any(i.get("dev") == new for i in d.get("items") or [])
    items = []
    for i in d.get("items") or []:
        if i.get("dev") == old:
            n["icons"] += 1
            if has_new:
                continue
            i = {**i, "dev": new}
        items.append(i)
    d["items"] = items
    for t in things.get("things") or []:
        if isinstance(t, dict) and t.get("dev") == old:
            t["dev"] = new
            n["things"] += 1
        if isinstance(t, dict) and old in (t.get("members") or []):
            t["members"] = [m for m in t["members"] if m not in (old, t.get("dev"))]
            n["things"] += 1
    return n


def _on_rename(old: str, new: str):
    with _lock:
        d, things = _load(), _things_cfg()
        n = _rename_refs(d, things, old, new)
        if n["icons"]:
            d["rev"] = int(d.get("rev") or 0) + 1
            _save(d)
        if n["things"]:
            core.atomic_json_dump(core.plugin_data("map") / THINGS_FILE, things, indent=1, ensure_ascii=False)


def _merge_plan(old: str, new: str) -> dict:
    with _lock:
        n = _rename_refs(_load(), _things_cfg(), old, new)
    return {f"map: {k}": v for k, v in n.items() if v}


core.ON_RENAME.append(_on_rename)
core.MERGE_PLAN.append(_merge_plan)
core.ROOMS_OWNER.update(create=create_room, rename=rename_room, delete=delete_room)     # the core's room routes hand over to these
_migrate_rooms()
_lock_from_map()


def _things() -> list:
    """The physical things the owner may put on the map, one entry per thing under its human name: a TV is one entry with its remote paths as
    members, a satellite one entry with its microphone and speaker. Remotes, appliance cards, tags, people, voice cards of phones and panels are
    not things: they have no place. Kinds and merges of the house come from plugin-data/map/things.json; the name is the device's own (one
    name everywhere), a blaster without a device has the IR plug-in's, and only a panel takes a "label" from there."""
    cfg = {str(t.get("dev")): t for t in _things_cfg().get("things") or [] if isinstance(t, dict) and t.get("dev")}
    members = {m: t["dev"] for t in cfg.values() for m in t.get("members") or []}
    out, seen = [], set()

    def add(did, name, kind, room, online, mem=(), detail="", stale=False):
        if did in seen:
            return
        seen.add(did)
        label = str((cfg.get(did) or {}).get("label") or "") if did.startswith("panel:") else ""
        out.append({"id": did, "name": name, "category": kind, "kind": "panel" if did.startswith("panel:") else "device", "room": room,
                    "online": online, "members": list(mem), "detail": detail, **({"label": label} if label else {}), **({"stale": True} if stale else {})})
    for did, d in list(core.DEVICES.items()):
        if did in members:
            continue
        c = cfg.get(did) or {}
        if d.get("voice_role") or d.get("category") == "voice" or (d.get("transport") in VIRTUAL_TRANSPORTS and not c and not d.get("ir_power")
                                                                     and not d.get("ir_blaster")):          # a blaster's own device stands there
            continue
        reg = d.get("name") or did
        st = core.status_copy(did, {})
        add(did, str(reg), str(c.get("kind") or _kind_of(did, d)), _room_label(d.get("room")) or _dash_room_of(did), st.get("online") if "online" in st else None,
            c.get("members") or ())
    for t in _hook_rows(core.MAP_THINGS, "MAP_THINGS"):              # satellites, panels, bare Thread routers: their plug-ins say
        tid = str(t.get("id") or "")
        if not tid:
            continue
        c = cfg.get(tid) or {}
        add(tid, str(t.get("name") or tid), str(c.get("kind") or t.get("kind") or "other"), _room_label(t.get("room")) or _dash_room_of(tid),
            t.get("online"), c.get("members") or t.get("members") or (), str(t.get("detail") or ""), bool(t.get("stale")))
    order = ("lamp", "switch", "dimmer", "socket", "lock", "ac", "tv", "blaster", "motion", "climate", "door", "button", "speaker", "panel", "router", "other")
    return sorted(out, key=lambda x: (order.index(x["category"]) if x["category"] in order else len(order), str(x["name"]).lower()))


@core.app.get("/api/map/parts")
def map_parts(request: Request):
    """{primary: [member ids]} of the merges in things.json: a member (the remote of a TV or an air conditioner) is a part of its primary, so
    the dashboard shows it inside the primary's window and not as a card of its own."""
    _owner(request)
    return {str(t["dev"]): [m for m in t["members"] if m in core.DEVICES] for t in _things_cfg().get("things") or []
            if isinstance(t, dict) and t.get("dev") and isinstance(t.get("members"), list) and t["members"]}


@core.app.get("/api/map/phones")
def map_phones(request: Request):
    """[{uid, name, room_id}]: the phones the family plug-in placed in a room by the beacons they hear (its public
    phones_in_rooms, fresh only): the map draws each in its room. The house's own memory, never the cloud list."""
    _owner(request)
    rooms = getattr(core.use("family"), "phones_in_rooms", None)
    return list(rooms(time.time())) if callable(rooms) else []


@core.app.get("/api/map/candidates")
def map_candidates(request: Request):
    """The physical things that may be placed: [{id, name, category (the kind), room, online, members, detail}]. A thing that is not
    physical (a remote card, a tag, a person) cannot be placed: the PUT of the map refuses it."""
    _owner(request)
    return _things()
