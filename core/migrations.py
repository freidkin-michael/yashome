# The core: settings sections cleaned and migrated at start; the house language; rules switched off.
# A part of app.py, run by it in its own namespace in the order of app.CORE_PARTS: the names of the
# other parts and the imports of app.py are at hand here as they were in one file.

# ---------------------------------------------------------------------------
# Connections & cache
_status_cache: dict[str, dict] = {}
_cache_lock = threading.Lock()   # writers vs the periodic json snapshot
_status_ts: dict[str, float] = {}
_fail_count: dict[str, int] = {}
_last_control_ts: dict[str, float] = {}
# event log + dedup per device
_events: dict[str, deque] = defaultdict(lambda: deque(maxlen=EVENTS_MAX))
_events_lock = threading.Lock()
# One bounded pool for binding execution: a chattering sensor or a stuck button
# used to spawn a thread per event with no ceiling.
_bg = ThreadPoolExecutor(max_workers=8, thread_name_prefix="bind")

# bindings: src_id -> code -> gesture -> {target, code, action}
_bindings: dict = {}
_bindings_lock = _settings_lock           # one re-entrant config lock


def _clean_bindings(raw):
    """{src: {code: {gesture: binding}}}; anything of another shape is dropped with a warning."""
    clean = {}
    for src, codes in raw.items():
        if not isinstance(codes, dict):
            log.warning(f"[settings] bindings of {src!r} skipped: not an object")
            continue
        for code, gestures in codes.items():
            if not isinstance(gestures, dict):
                log.warning(f"[settings] bindings {src}/{code} skipped: not an object")
                continue
            ok = {g: b for g, b in gestures.items() if isinstance(b, dict) and isinstance(b.get("action"), str)
                  and (isinstance(b.get("target"), str) or b["action"] not in _CORE_ACTIONS)}
            if ok:
                clean.setdefault(src, {})[code] = ok
    for codes in clean.values():                # time windows: "9:00" -> "09:00"
        for gestures in codes.values():
            for b in gestures.values():
                tw = b.get("time_window")
                if isinstance(tw, dict):
                    for k in ("from", "to"):
                        if _norm_hm(tw.get(k)):
                            tw[k] = _norm_hm(tw[k])
    raw.clear(); raw.update(clean)        # keep the same object: it is the settings section
    return raw


def _migrate_bindings(v, old, new, lost):
    """As a SOURCE (top-level key) and as a TARGET / condition device."""
    n = {"bindings": 0, "conditions": 0}
    if old in v:
        dst = v.setdefault(new, {})
        for code, gestures in v.pop(old).items():
            for g, entry in gestures.items():
                if g in dst.get(code, {}):
                    lost.add(f"b|{new}|{code}|{g}")
                dst.setdefault(code, {}).setdefault(g, entry)
        n["bindings"] += 1
    for codes in v.values():
        for gestures in codes.values():
            for entry in gestures.values():
                if entry.get("target") == old:
                    entry["target"] = new
                    n["bindings"] += 1
                for c in entry.get("conditions") or []:
                    if c.get("device") == old:
                        c["device"] = new
                        n["conditions"] += 1
    return n


def _binding_refs(v):
    out = []
    for src, codes in v.items():
        out.append(("binding-source", src, src))
        for code, gestures in codes.items():
            for g, entry in gestures.items():
                if entry.get("action") in _CORE_ACTIONS:     # a plug-in action targets an id of its own
                    out.append(("binding-target", entry.get("target"), f"{src}/{code}/{g}"))
                out += [("condition", c.get("device"), f"{src}/{code}/{g}") for c in entry.get("conditions") or []]
    return out


_store("bindings", "_bindings", {}, clean=_clean_bindings, migrate=_migrate_bindings, refs=_binding_refs)


# Favorites: ordered list of channel-level pins {device_id, code, alias}.
# Insertion order is display order. Stored as list (preserves order).
_favorites: list = []
_favorites_lock = _settings_lock          # one re-entrant config lock


def _clean_favorites(raw):
    raw[:] = [f for f in raw if isinstance(f, dict) and isinstance(f.get("device"), str) and isinstance(f.get("code"), str)]
    return raw


def _migrate_favorites(v, old, new, lost):
    n, have = 0, {f.get("code") for f in v if f.get("device") == new}
    for f in list(v):
        if f.get("device") == old:
            if f.get("code") in have:
                v.remove(f)
            else:
                f["device"] = new
            n += 1
    return {"favorites": n}


_store("favorites", "_favorites", [], clean=_clean_favorites, migrate=_migrate_favorites,
       refs=lambda v: [("favorite", f.get("device"), f.get("code", "")) for f in v])


# Scenes: ordered list of {id, name, actions: [{device, code, value}]}; a scene is a named set of on/off
# channel commands, run through the normal device command path (Favourites shows a button for each).
_scenes: list = []
SCENE_MAX, SCENE_ACTIONS_MAX = 30, 50


def _clean_actions(raw) -> list:
    out = []
    for a in raw if isinstance(raw, list) else []:
        if isinstance(a, dict) and isinstance(a.get("device"), str) and isinstance(a.get("code"), str) and isinstance(a.get("value"), bool):
            out.append({"device": a["device"], "code": a["code"], "value": a["value"]})
    return out[:SCENE_ACTIONS_MAX]


def _clean_scenes(raw):
    out = []
    for s in raw if isinstance(raw, list) else []:
        if isinstance(s, dict) and isinstance(s.get("id"), str) and isinstance(s.get("name"), str):
            out.append({"id": s["id"], "name": s["name"], "actions": _clean_actions(s.get("actions"))})
    return out[:SCENE_MAX]


def _migrate_scenes(v, old, new, lost):
    n = 0
    for s in v:
        for a in s["actions"]:
            if a["device"] == old:
                a["device"] = new
                n += 1
        seen, keep = set(), []
        for a in s["actions"]:                                  # the merge may leave the same channel twice
            if (a["device"], a["code"]) not in seen:
                seen.add((a["device"], a["code"]))
                keep.append(a)
        s["actions"] = keep
    return {"scenes": n}


_store("scenes", "_scenes", [], clean=_clean_scenes, migrate=_migrate_scenes,
       refs=lambda v: [("scene", a["device"], s["name"]) for s in v for a in s["actions"]])


# Rooms (living zones): ordered list of {id, name, devices:[device ids]}.
# A device may live in any number of rooms. Insertion order is display order.
_rooms: list = []
_rooms_lock = _settings_lock              # one re-entrant config lock


def _clean_rooms(raw):
    raw[:] = [r for r in raw if isinstance(r, dict) and isinstance(r.get("id"), str)]
    for r in raw:
        r["name"] = r.get("name") if isinstance(r.get("name"), str) else r["id"]
        r["devices"] = [d for d in (r.get("devices") or []) if isinstance(d, str)] \
            if isinstance(r.get("devices"), list) else []
    return raw


def _migrate_rooms(v, old, new, lost):
    n = 0
    for r in v:
        devs = r.get("devices") or []
        if old in devs:
            r["devices"] = list(dict.fromkeys(new if x == old else x for x in devs))
            n += 1
    return {"rooms": n}


_store("rooms", "_rooms", [], clean=_clean_rooms, migrate=_migrate_rooms,
       refs=lambda v: [("room", d, r.get("name") or r.get("id", "")) for r in v for d in r.get("devices") or []])


# Per-tab manual device order on the dashboard: {tab_id: [device ids]}.
# Ids not in the list render after the listed ones, in natural order.
_tab_order: dict = {}
_tab_order_lock = _settings_lock          # one re-entrant config lock


def _migrate_tab_order(v, old, new, lost):
    n = 0
    for tab, order in v.items():
        if old in order:
            v[tab] = list(dict.fromkeys(new if x == old else x for x in order))
            n += 1
    return {"tab_order": n}


_store("tab_order", "_tab_order", {}, migrate=_migrate_tab_order,
       refs=lambda v: [("tab-order", d, tab) for tab, order in v.items() for d in order])


# Per-tab/room tile sizes: {scope: {device_id: {"w": cols, "h": min px, "col": pinned, "hn": min px, "cn": pinned on a narrow screen}}}.
# scope = tab id ("switch") or "room:<rid>"; missing entry = auto size.
_tile_sizes: dict = {}
_tile_sizes_lock = _settings_lock         # one re-entrant config lock


def _migrate_tile_sizes(v, old, new, lost):
    n = 0
    for sizes in v.values():
        if old in sizes:
            sizes.setdefault(new, sizes.pop(old))
            n += 1
    return {"tile_sizes": n}


_store("tile_sizes", "_tile_sizes", {}, migrate=_migrate_tile_sizes,
       refs=lambda v: [("tile-size", d, scope) for scope, sizes in v.items() for d in sizes])


# A room's thermometer and hygrometer chosen by hand: {rid: {"temperature": "dev/code", "humidity": "dev/code"}}; none = auto.
_room_sensors: dict = {}


def _migrate_room_sensors(v, old, new, lost):
    n = 0
    for picks in v.values():
        for kind, src in list(picks.items()):
            dev, _, code = src.rpartition("/")
            if dev == old:
                n += 1
                if lost:
                    picks.pop(kind)
                else:
                    picks[kind] = f"{new}/{code}"
    return {"room_sensors": n}


# The room a device serves when that is not where it stands (a speaker in the hall that plays for the living room):
# {device: rid}; none = the room it stands in. Voice, the room tabs and family rights go by it (served_room).
_serves: dict = {}


def _clean_serves(raw) -> dict:
    return {d: r for d, r in raw.items() if isinstance(d, str) and isinstance(r, str) and r} if isinstance(raw, dict) else {}


def _migrate_serves(v, old, new, lost):
    if old not in v:
        return {"serves": 0}
    rid = v.pop(old)
    if not lost:
        v.setdefault(new, rid)
    return {"serves": 1}


_store("serves", "_serves", {}, clean=_clean_serves, migrate=_migrate_serves, refs=lambda v: [("serves", d, rid) for d, rid in v.items()])


# The kind of a device as its owner names it (the device window's Kind field): {device: kind}, one of KIND_CHOICES;
# none = the page works it out from the channels the device declares.
KIND_CHOICES = ("Light", "Dimmable light", "Smart plug", "Smart plug with power metering", "Switch or relay", "Presence sensor",
                "Motion sensor", "Door or window contact", "Water leak sensor", "Smart lock", "Wireless button")
_kinds: dict = {}


def _clean_kinds(raw) -> dict:
    return {d: k for d, k in raw.items() if isinstance(d, str) and k in KIND_CHOICES} if isinstance(raw, dict) else {}


def _migrate_kinds(v, old, new, lost):
    if old not in v:
        return {"kinds": 0}
    k = v.pop(old)
    if not lost:
        v.setdefault(new, k)
    return {"kinds": 1}


_store("kinds", "_kinds", {}, clean=_clean_kinds, migrate=_migrate_kinds, refs=lambda v: [("kind", d, k) for d, k in v.items()])


# The dashboard tab its owner picked for a device (the Add window): {device: category}; none = its own category.
TAB_RE = re.compile(r"[a-z_]{1,32}")
_tabs: dict = {}


def _clean_tabs(raw) -> dict:
    return {d: t for d, t in raw.items() if isinstance(d, str) and isinstance(t, str) and TAB_RE.fullmatch(t)} if isinstance(raw, dict) else {}


def _migrate_tabs(v, old, new, lost):
    if old not in v:
        return {"tabs": 0}
    t = v.pop(old)
    if not lost:
        v.setdefault(new, t)
    return {"tabs": 1}


_store("tabs", "_tabs", {}, clean=_clean_tabs, migrate=_migrate_tabs, refs=lambda v: [("tab", d, t) for d, t in v.items()])


_store("room_sensors", "_room_sensors", {}, migrate=_migrate_room_sensors,
       refs=lambda v: [("room-sensor", src.rpartition("/")[0], rid) for rid, picks in v.items() for src in picks.values()])


# House-wide settings (Settings -> General): {"lang": the house language}. Voice answers, clocks and the
# dashboard of a screen where nobody picked a language follow it (English until one is picked).
_house: dict = {}


def house_langs() -> list:
    """English (the words the code is written in) and every language with a dictionary in i18n.json: a new one needs no code."""
    if RESTRICTED:
        return ["en"]
    try:
        more = json.loads((Path(__file__).parent / "i18n.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        more = {}
    return ["en"] + sorted(k for k in more if re.fullmatch(r"[a-z]{2}", k) and k != "en")


def _clean_house(v) -> dict:
    v = dict(v) if isinstance(v, dict) else {}
    if v.get("lang") not in house_langs():
        v["lang"] = "en"
    v.pop("temp_precision", None)                # an older house chose tenths: every screen shows whole numbers now
    if house_backup_at(v.get("backup_at")) is None:
        v.pop("backup_at", None)                 # unset or unreadable: BACKUP_AT of .env
    if house_demo_host(v.get("demo_host")) is None:
        v.pop("demo_host", None)
    if "rule_end_delay_s" in v and not house_end_delay_ok(v["rule_end_delay_s"]):
        v.pop("rule_end_delay_s", None)          # unreadable: absent means 0
    return v


def house_end_delay_ok(v) -> bool:
    """The default delay of a new rule's end: whole seconds, 0 .. one day."""
    return isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 86400


def house_backup_at(v) -> "str | None":
    """The nightly backup time as stored: "HH:MM" (zero-padded) or "off"; None for anything else."""
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", v.strip()) if isinstance(v, str) else None
    if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
        return f"{int(m.group(1)):02d}:{m.group(2)}"
    return "off" if v == "off" else None


def house_demo_host(v) -> "str | None":
    """A demo host to watch: a name or an address, an optional :port; "" for none; None for anything else."""
    if not isinstance(v, str):
        return None
    v = v.strip()
    return v if v == "" or re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?(?::\d{1,5})?", v) else None


def house_lang() -> str:
    return _house.get("lang") or "en"


_store("house", "_house", {}, clean=_clean_house)


# -- Unified automation rules: a facade over _bindings + _autos ---------------
# We don't keep a parallel store. A "rule" is a uniform view of an existing
# binding gesture or an automations (schedule/inching) entry, addressed by a
# stable reversible id (see _rule_* helpers below). The only new persisted state
# is a set of disabled rule-ids -- uniform enable/disable across all rule types
# without touching the proven storage semantics.
_rules_disabled: set = set()                    # stored after the automations (below)


# Every import-time device (mqtt_devices.json) is in DEVICES now.
_apply_name_overrides()


def _prune_rules_disabled():
    """A disabled id outlives its rule when the row is replaced or removed; re-adding the same
    rule later must not bring it back switched off. Caller holds _settings_lock."""
    live = {r["id"] for r in _project_rules()}
    _rules_disabled.intersection_update(live)


def _rule_enabled(rid: str) -> bool:
    return rid not in _rules_disabled
