# ---- the plan of the flat under the zones (the underlay): a picture or an SVG the owner uploads, placed on the frame ----
UNDERLAY_MAX = 8 * 1024 * 1024
UNDERLAY_KINDS = {"svg": "image/svg+xml", "png": "image/png", "jpg": "image/jpeg"}


def _underlay_file(u: dict):
    f = core.plugin_data("map") / str(u.get("file") or "")
    return f if u.get("file") and f.is_file() else None


def _kind_of_bytes(raw: bytes):
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "jpg"
    return "svg" if _svg_ok(raw, UNDERLAY_MAX) else None


@core.app.get("/api/map/underlay")
def map_underlay(request: Request):
    """The underlay's file (an SVG is checked and sandboxed like the scheme)."""
    _owner(request)
    with _lock:
        u = _load().get("underlay") or {}
    f = _underlay_file(u)
    if f is None:
        raise HTTPException(404, "no plan of the flat")
    return FileResponse(f, media_type=UNDERLAY_KINDS.get(u.get("kind"), "application/octet-stream"),
                        headers={"Cache-Control": "private, max-age=60", "X-Content-Type-Options": "nosniff",
                                 "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox"})


@core.app.put("/api/map/underlay")
async def map_underlay_put(request: Request, w: float = Query(0, ge=0, le=1e6, allow_inf_nan=False), h: float = Query(0, ge=0, le=1e6, allow_inf_nan=False)):
    """Upload the plan: the body is the file (PNG, JPEG or a static SVG); w, h its size in pixels. It is fitted into the frame, shown, 0.6 opaque."""
    _owner(request)
    raw = await request.body()
    if not raw or len(raw) > UNDERLAY_MAX:
        raise HTTPException(400, "the plan: a PNG, JPEG or SVG file up to 8 MB")
    kind = await run_in_threadpool(_kind_of_bytes, raw)          # an 8 MB SVG takes a second to check: not on the event loop
    if kind is None:
        raise HTTPException(400, "the plan: a PNG, JPEG or SVG file up to 8 MB")
    if kind == "svg":
        box = await run_in_threadpool(_svg_box, raw)
        if box is None:
            raise HTTPException(400, "the SVG plan has no size: it needs a viewBox or a width and a height")
        w, h = box["w"], box["h"]
    if not (0 < w <= 1e6 and 0 < h <= 1e6):
        raise HTTPException(400, "the plan's size is not known")
    return await run_in_threadpool(_underlay_store, raw, kind, w, h)


def _underlay_store(raw: bytes, kind: str, w: float, h: float) -> dict:
    """The uploaded plan written and placed (in the threadpool: the lock and an 8 MB write stay off the event loop)."""
    with _lock:
        d = _load()
        fr = d.get("canvas") or _scheme() or dict(CANVAS)
        k = min(fr["w"] / w, fr["h"] / h)
        name = f"underlay.{kind}"
        tmp = core.plugin_data("map") / f".{name}.tmp"
        tmp.write_bytes(raw)
        tmp.replace(core.plugin_data("map") / name)
        d["canvas"] = {"x": 0, "y": 0, "w": fr["w"], "h": fr["h"]}
        d["underlay"] = {"file": name, "kind": kind, "x": (fr["w"] - w * k) / 2, "y": (fr["h"] - h * k) / 2, "w": w * k, "h": h * k,
                         "rot": 0, "opacity": 0.6, "show": True, "vw": w, "vh": h, "v": uuid.uuid4().hex[:8]}
        d["rev"] += 1
        _save(d)
    return {"rev": d["rev"], "underlay": d["underlay"]}


class UnderlayPatch(core.Body):
    model_config = ConfigDict(extra="forbid")
    x: float | None = Field(default=None, ge=-100000, le=100000)
    y: float | None = Field(default=None, ge=-100000, le=100000)
    w: float | None = Field(default=None, gt=0, le=1000000)
    h: float | None = Field(default=None, gt=0, le=1000000)
    rot: float | None = Field(default=None, ge=-360, le=360)
    opacity: float | None = Field(default=None, ge=0, le=1)
    show: bool | None = None


@core.app.patch("/api/map/underlay")
def map_underlay_patch(body: UnderlayPatch, request: Request):
    """Where the plan lies on the frame (x, y, w, h in frame units, rot in degrees around its middle), how opaque, shown or not."""
    _owner(request)
    with _lock:
        d = _load()
        if not d.get("underlay") or d["underlay"].get("removed"):
            raise HTTPException(404, "no plan of the flat")
        d["underlay"].update({k: v for k, v in body.model_dump().items() if v is not None})
        d["rev"] += 1
        _save(d)
    return {"rev": d["rev"], "underlay": d["underlay"]}


@core.app.delete("/api/map/underlay")
def map_underlay_del(request: Request):
    """The plan goes (its file too, unless it is the house's scheme.svg); zones, walls and things stay. A mark stays that it was removed,
    so the house's scheme.svg does not come back under the zones."""
    _owner(request)
    with _lock:
        d = _load()
        u = d.get("underlay") or {}
        f = _underlay_file(u)
        if f is not None and f.name != SCHEME_FILE:
            f.unlink()
        d["underlay"] = {"removed": True}
        d["rev"] += 1
        _save(d)
    return {"rev": d["rev"]}


def _edges(d: dict) -> list:
    """Every zone edge in frame units: (zone index, edge index, (ax, ay), (bx, by))."""
    fr = d.get("canvas") or _scheme() or CANVAS
    out = []
    for zi, z in enumerate(d["rooms"]):
        pts = [(p["x"] * fr["w"], p["y"] * fr["h"]) for p in z["poly"]]
        out += [(zi, i, pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]
    return out


def _axis(a, b):
    """'h' or 'v' for an edge that runs along an axis (within 3 degrees), else None; and its coordinate, its span."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    if abs(dy) <= SLANT * abs(dx) and abs(dx) > 3:
        return "h", (a[1] + b[1]) / 2, tuple(sorted((a[0], b[0])))
    if abs(dx) <= SLANT * abs(dy) and abs(dy) > 3:
        return "v", (a[0] + b[0]) / 2, tuple(sorted((a[1], b[1])))
    return None, 0, (0, 0)


def _straighten(d: dict) -> int:
    """Edges within 3 degrees of horizontal or vertical and at least 30 units long (a curve's short pieces stay) become exactly so (both
    points take the edge's middle coordinate; a corner takes one from each of its edges). A zone that would cross itself keeps its points.
    -> how many edges were slanted."""
    fr = d.get("canvas") or _scheme() or CANVAS
    want: dict = {}
    n = 0
    for zi, i, a, b in _edges(d):
        ax, c, _sp = _axis(a, b)
        if not ax or math.hypot(b[0] - a[0], b[1] - a[1]) < STRAIGHT_MIN:
            continue
        k = 1 if ax == "h" else 0
        if abs(a[k] - b[k]) > 0.01:
            n += 1
        m = len(d["rooms"][zi]["poly"])
        for pi in (i, (i + 1) % m):
            want.setdefault((zi, pi, ax), []).append(c)
    for zi, z in enumerate(d["rooms"]):
        new = [dict(p) for p in z["poly"]]
        for pi, p in enumerate(new):
            if (zi, pi, "h") in want:
                p["y"] = round(sum(want[(zi, pi, "h")]) / len(want[(zi, pi, "h")]) / fr["h"], 6)
            if (zi, pi, "v") in want:
                p["x"] = round(sum(want[(zi, pi, "v")]) / len(want[(zi, pi, "v")]) / fr["w"], 6)
        if _simple_polygon(new):
            z["poly"] = new
    return n


def _at(e, t: float) -> float:
    """An axis edge's coordinate at t along its axis (a slanted one is measured where the other edge is, not at its middle)."""
    (ax, ay), (bx, by), axis = e[2], e[3], e[4]
    u0, u1, v0, v1 = (ax, bx, ay, by) if axis == "h" else (ay, by, ax, bx)
    return v0 if u1 == u0 else v0 + (v1 - v0) * (t - u0) / (u1 - u0)


def _tidy_shared_edges(d: dict) -> int:
    """Two zones drawn each on its side of a wall leave two parallel edges a few units apart (two wall lines). Edges along one axis, of
    different zones, at most 16 units apart (a wall's thickness, a slant) and overlapping, move onto one line (their length-weighted middle): a shared boundary is one
    edge; so do edges that continue each other end to end (at most 12 units apart both ways): one straight wall has no step at a joint. A zone whose outline would cross itself keeps its points. -> how many edges moved."""
    fr = d.get("canvas") or _scheme() or CANVAS
    _straighten(d)
    E = [(zi, i, a, b, *_axis(a, b)) for zi, i, a, b in _edges(d)]
    E = [e for e in E if e[4]]
    parent = list(range(len(E)))

    def find(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k
    for x in range(len(E)):
        for y in range(x + 1, len(E)):
            e, f = E[x], E[y]
            lo, hi = max(e[6][0], f[6][0]), min(e[6][1], f[6][1])
            if e[0] == f[0] or e[4] != f[4]:
                continue
            if hi - lo > 3 and abs(_at(e, (lo + hi) / 2) - _at(f, (lo + hi) / 2)) <= JOIN_GAP:
                parent[find(x)] = find(y)                     # two sides of one wall
            elif -JOIN_END <= hi - lo <= 3 and abs(e[5] - f[5]) <= JOIN_END:
                parent[find(x)] = find(y)                     # one wall continued by the next room: no step at the joint
    groups: dict = {}
    for k in range(len(E)):
        groups.setdefault(find(k), []).append(E[k])
    want: dict = {}                                     # (zone, point, axis) -> [coordinates]
    moved = 0
    for g in groups.values():
        if len(g) < 2:
            continue
        ln = [e[6][1] - e[6][0] for e in g]
        mid = sum(e[5] * l for e, l in zip(g, ln)) / sum(ln)
        for zi, i, _a, _b, ax, c, _s in g:
            n = len(d["rooms"][zi]["poly"])
            for pi in (i, (i + 1) % n):
                want.setdefault((zi, pi, ax), []).append(mid)
            moved += abs(c - mid) > 0.01
    for zi, z in enumerate(d["rooms"]):
        new = [dict(p) for p in z["poly"]]
        for pi, p in enumerate(new):
            if (zi, pi, "h") in want:
                p["y"] = round(sum(want[(zi, pi, "h")]) / len(want[(zi, pi, "h")]) / fr["h"], 6)
            if (zi, pi, "v") in want:
                p["x"] = round(sum(want[(zi, pi, "v")]) / len(want[(zi, pi, "v")]) / fr["w"], 6)
        if _simple_polygon(new):
            z["poly"] = new
    return moved


@core.app.post("/api/map/zones/tidy")
def map_zones_tidy(request: Request):
    """Neighbour zones drawn a wall apart share one edge ("Join neighbour walls")."""
    _owner(request)
    with _lock:
        d = _load()
        moved = _tidy_shared_edges(d)
        _resnap(d)
        d["openings"], dropped = _on_walls(d)
        d["rev"] += 1
        _save(d)
    return {"rev": d["rev"], "moved": moved, "openings_dropped": dropped}


def _resnap(d: dict) -> None:
    """After "Join neighbour walls": an opening its moved wall left behind goes onto the nearest wall line within JOIN_GAP units
    (both ends projected onto it), so it moves with its edge."""
    fr = d.get("canvas") or _scheme() or CANVAS
    lines = [((p["x"] * fr["w"], p["y"] * fr["h"]), (q["x"] * fr["w"], q["y"] * fr["h"]))
             for z in d["rooms"] if len(z.get("walls") or []) == len(z["poly"])
             for i, (p, q) in enumerate(zip(z["poly"], z["poly"][1:] + z["poly"][:1])) if z["walls"][i]]
    lines += [((w["a"][0] * fr["w"], w["a"][1] * fr["h"]), (w["b"][0] * fr["w"], w["b"][1] * fr["h"])) for w in d.get("walls") or []]
    kept, _n = _on_walls(d)
    for o in d.get("openings") or []:
        if o in kept:
            continue
        a, b = (o["a"][0] * fr["w"], o["a"][1] * fr["h"]), (o["b"][0] * fr["w"], o["b"][1] * fr["h"])
        best = None
        for A, B in lines:
            dx, dy = B[0] - A[0], B[1] - A[1]
            l2 = dx * dx + dy * dy
            if l2 < 1:
                continue
            t = lambda q: ((q[0] - A[0]) * dx + (q[1] - A[1]) * dy) / l2                            # noqa: E731
            ta, tb = sorted((t(a), t(b)))
            lo, hi = max(ta, 0.0), min(tb, 1.0)
            if (hi - lo) * math.sqrt(l2) < 4:                  # the wall must cover the opening (4 units at least), not only its line
                continue
            seg = lambda q, tq: math.hypot(q[0] - A[0] - dx * tq, q[1] - A[1] - dy * tq)            # noqa: E731
            off = max(seg(a, min(max(t(a), 0), 1)), seg(b, min(max(t(b), 0), 1)))                  # to the segment, not its infinite line
            if off <= JOIN_GAP and (best is None or off < best[0]):
                best = (off, A, dx, dy, min(max(t(a), lo), hi), min(max(t(b), lo), hi))
        if best:
            _off, A, dx, dy, ca, cb = best                # each end onto the wall on its own: the door keeps its own a -> b
            na = [round((A[0] + dx * ca) / fr["w"], 6), round((A[1] + dy * ca) / fr["h"], 6)]
            nb = [round((A[0] + dx * cb) / fr["w"], 6), round((A[1] + dy * cb) / fr["h"], 6)]
            if nb[0] < na[0] - END_TIE or (abs(nb[0] - na[0]) <= END_TIE and nb[1] < na[1]):
                na, nb = nb, na                           # really turned round on the plan: the same hinge and leaf, so the words flip
                o["open"] = {"left": "right", "right": "left"}.get(o.get("open"), o.get("open"))
                o["side"] = not o.get("side")
            o["a"], o["b"] = na, nb


def _migrate_scheme():
    """Once: the house's scheme.svg becomes the plan under the zones (hidden), its size the frame."""
    with _lock:
        d = _load()
        sch = _scheme()
        if d.get("underlay") or d.get("canvas") or sch is None:
            return
        d["canvas"] = {"x": 0, "y": 0, "w": sch["w"], "h": sch["h"]}
        d["underlay"] = {"file": SCHEME_FILE, "kind": "svg", "x": 0, "y": 0, "w": sch["w"], "h": sch["h"], "rot": 0, "opacity": 1, "show": False,
                         "vw": sch["w"], "vh": sch["h"]}
        d["rev"] += 1
        _save(d)
    core.log.warning("[map] scheme.svg is now the plan under the zones (hidden)")


def _migrate_geometry():
    """Once (geo 4): near-axis edges straightened, neighbour zones a wall apart get one shared edge. A house with no zones yet only takes
    geo 4: the zones drawn later are never moved by a restart."""
    with _lock:
        d = _load()
        if d.get("geo", 0) >= 4:
            return
        moved = _tidy_shared_edges(d) if d["rooms"] else 0
        d["geo"], d["rev"] = 4, d["rev"] + 1
        _save(d)
    core.log.warning(f"[map] geometry 4: {moved} shared edges joined")
