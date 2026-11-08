# ---- the map ----
@core.app.get("/api/map")
def map_get(request: Request):
    _owner(request)
    with _lock:
        d = _load()
        d["links"] = _links(d)
    d["load_types"] = list(LOAD_TYPES)
    d["ui_v"] = core.plugin_ui_v(pathlib.Path(__file__).parent)                     # the build of the screen the page should be running
    d["scheme"] = d.get("canvas") or _scheme() or dict(CANVAS)       # {w, h}: the frame of every coordinate; without a drawing a blank one
    u = d.get("underlay")
    d["scheme_img"] = bool(u.get("show") and _underlay_file(u)) if u else _scheme() is not None   # a drawing is shown (the plan, or a scheme not moved yet)
    if u and u.get("removed"):                               # the owner removed the plan: the house's scheme does not come back under the zones
        d["underlay"] = None
    return d


@core.app.put("/api/map")
def map_put(body: MapBody, request: Request):
    """The whole map (the dashboard sends what it has; rev is the revision it started from: a stale one is refused with 409)."""
    _owner(request)
    _check(body)
    with _lock:
        cur = _load()
        if body.rev != cur["rev"]:
            raise HTTPException(409, f"the map changed meanwhile (revision {cur['rev']})")
        for r in body.rooms:
            r.name = core.check_name(r.name, "zone", most=40)   # zones of one name are one room: no uniqueness here
            if not _simple_polygon([p.model_dump() for p in r.poly]):
                raise HTTPException(400, f"the outline of '{r.name}' crosses itself or has no area")
            if r.walls and len(r.walls) != len(r.poly):
                raise HTTPException(400, f"'{r.name}': one wall mark per edge")
        allowed = {t["id"] for t in _things()} | {i["dev"] for i in cur["items"] if i["kind"] == "device"}      # what is already placed stays
        bad = [i.dev for i in body.items if i.kind == "device" and i.dev not in allowed]
        if bad:
            raise HTTPException(400, f"not a physical thing that can stand somewhere: {bad[0]}")
        items = [i.model_dump() for i in body.items]
        for i in items:
            if not i["path"]:
                del i["path"]                                   # only a strip has a path
            else:                                    # the handle of a strip (its icon, its room) is the middle of its path
                i["x"], i["y"] = i["path"][len(i["path"]) // 2]["x"], i["path"][len(i["path"]) // 2]["y"]
        was = {i["id"]: i.get("name") for i in cur["items"]}
        loads = [i for i in items if i.get("kind") == "load"]
        for i in loads:                                 # a new or renamed lamp: checked like every name
            if i.get("name") != was.get(i["id"]):
                i["name"] = core.check_name(i.get("name"), "lamp", [x.get("name") for x in loads if x is not i])
        res = _sync_rooms([{k: v for k, v in r.model_dump().items() if k != "walls" or v} for r in body.rooms], items, cur["unplaced"])
        new = {**cur, "rev": cur["rev"] + 1, "rooms": res["zones"], "unplaced": res["unplaced"],
               "items": items, "links": cur["links"] if core.wiring_owns("map") else [ln.model_dump() for ln in body.links]}
        if body.walls is not None:
            new["walls"] = [w.model_dump() for w in body.walls]
        if body.openings is not None:
            new["openings"] = [o.model_dump() for o in body.openings]
        new["openings"], dropped = _on_walls(new)
        _wiring_links([ln.model_dump() for ln in body.links])
        _save(new)
    return {"rev": new["rev"], "kept": res["kept"], "removed": res["removed"], "openings_dropped": dropped,
            "zones": [{"id": z["id"], "house_room": z["house_room"]} for z in res["zones"]]}


@core.app.put("/api/map/zones")
def map_zones(body: ZonesBody, request: Request):
    """The owner's data import: the zones (an outline and a name each) of the house, replacing the zones of the map; the dashboard rooms follow."""
    _owner(request)
    with _lock:
        cur = _load()
        old = {z["id"]: z for z in cur["rooms"]}
        marks = _edge_marks(cur)
        zones = []
        for i, z in enumerate(body.zones):
            zid = z.id or f"z{i}"
            poly = [p.model_dump() for p in z.poly]
            zones.append({"id": zid, "name": z.name, "house_room": (old.get(zid) or {}).get("house_room", ""), "poly": poly,
                          **({"walls": w} if (w := _marks_for(poly, marks, cur, zid)) else {})})
        if len({z["id"] for z in zones}) != len(zones):
            raise HTTPException(400, "zone ids must be unique")
        res = _sync_rooms(zones, cur["items"], cur["unplaced"])
        new = {**cur, "rev": cur["rev"] + 1, "rooms": res["zones"], "unplaced": res["unplaced"]}
        new["openings"], dropped = _on_walls(new)
        _save(new)
    return {"rev": new["rev"], "kept": res["kept"], "removed": res["removed"], "openings_dropped": dropped,
            "zones": [{"id": z["id"], "house_room": z["house_room"]} for z in res["zones"]]}


def _on_walls(d: dict):
    """The openings that still lie on a wall (a zone edge marked wall, or a free wall; both ends within a unit of its line, inside it);
    one whose wall went open, moved or was removed goes. -> (kept, how many went)."""
    fr = d.get("canvas") or _scheme() or CANVAS
    lines = [((p["x"] * fr["w"], p["y"] * fr["h"]), (q["x"] * fr["w"], q["y"] * fr["h"]))
             for z in d["rooms"] if len(z.get("walls") or []) == len(z["poly"])
             for i, (p, q) in enumerate(zip(z["poly"], z["poly"][1:] + z["poly"][:1])) if z["walls"][i]]
    lines += [((w["a"][0] * fr["w"], w["a"][1] * fr["h"]), (w["b"][0] * fr["w"], w["b"][1] * fr["h"])) for w in d.get("walls") or []]

    def on(pt, A, B):
        dx, dy = B[0] - A[0], B[1] - A[1]
        l2 = dx * dx + dy * dy
        if l2 < 1:
            return False
        t = ((pt[0] - A[0]) * dx + (pt[1] - A[1]) * dy) / l2
        return -0.01 <= t <= 1.01 and abs((pt[0] - A[0]) * dy - (pt[1] - A[1]) * dx) / math.sqrt(l2) <= 1
    kept = []
    for o in d.get("openings") or []:
        a, b = (o["a"][0] * fr["w"], o["a"][1] * fr["h"]), (o["b"][0] * fr["w"], o["b"][1] * fr["h"])
        if any(on(a, A, B) and on(b, A, B) for A, B in lines):
            kept.append(o)
    return kept, len(d.get("openings") or []) - len(kept)


def _edge_key(a: dict, b: dict, fr: dict) -> tuple:
    """An edge by its ends in frame units (to half a unit), whichever way it runs."""
    p = (round(a["x"] * fr["w"] * 2), round(a["y"] * fr["h"] * 2))
    q = (round(b["x"] * fr["w"] * 2), round(b["y"] * fr["h"] * 2))
    return (p, q) if p <= q else (q, p)


def _edge_marks(d: dict) -> list:
    """[(edge key, wall?, zone id, length)] of every marked zone edge of the map."""
    fr = d.get("canvas") or _scheme() or CANVAS
    out = []
    for z in d["rooms"]:
        w, pts = z.get("walls") or [], z["poly"]
        if len(w) == len(pts):
            for i in range(len(pts)):
                k = _edge_key(pts[i], pts[(i + 1) % len(pts)], fr)
                out.append((k, bool(w[i]), z["id"], math.hypot(k[1][0] - k[0][0], k[1][1] - k[0][1]) / 2))
    return out


def _pick(cands: list, zid: str):
    """One mark of the known edges that fit: the zone's own first, then the shortest; two that disagree there: open."""
    if not cands:
        return None
    own = [c for c in cands if c[2] == zid]
    pool = own or cands
    best = min(c[3] for c in pool)
    marks = {c[1] for c in pool if c[3] <= best + 0.5}
    return marks.pop() if len(marks) == 1 else False


def _on_old_edge(a, b, marks: list, zid: str = ""):
    """The mark of the known edge this one lies on (both ends within a unit of its line, overlapping it; see _pick), else None."""
    hits = []
    for (p, q), m, z, _ln in marks:
        P, Q = (p[0] / 2, p[1] / 2), (q[0] / 2, q[1] / 2)
        dx, dy = Q[0] - P[0], Q[1] - P[1]
        ln = math.hypot(dx, dy)
        if ln < 1:
            continue
        off = lambda x, y: abs((x - P[0]) * dy - (y - P[1]) * dx) / ln      # noqa: E731
        t = lambda x, y: ((x - P[0]) * dx + (y - P[1]) * dy) / ln / ln     # noqa: E731
        if off(*a) <= 1 and off(*b) <= 1 and min(max(t(*a), t(*b)), 1) - max(min(t(*a), t(*b)), 0) > 0.01:
            hits.append(((p, q), m, z, _ln))
    return _pick(hits, zid)


def _marks_for(poly: list, marks: list, d: dict, zid: str = "") -> list:
    """The wall marks of an imported outline: an edge the map had keeps its mark, a part of one (split, shortened) takes that edge's
    mark, any other is open (never a wall by default: the Opening tool snaps to walls); none known: unmarked ([])."""
    fr = d.get("canvas") or _scheme() or CANVAS
    pt = lambda p: (p["x"] * fr["w"], p["y"] * fr["h"])      # noqa: E731
    got = []
    for i in range(len(poly)):
        a, b = poly[i], poly[(i + 1) % len(poly)]
        k = _edge_key(a, b, fr)
        exact = [c for c in marks if c[0] == k]
        own = [c for c in exact if c[2] == zid]
        m = _pick(own, zid) if own else _on_old_edge(pt(a), pt(b), [c for c in marks if c[2] == zid], zid)   # the zone's own edges first, both ways
        if m is None:
            m = _pick(exact, zid) if exact else _on_old_edge(pt(a), pt(b), marks, zid)
        got.append(m)
    return [bool(m) for m in got] if any(m is not None for m in got) else []
