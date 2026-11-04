# ---- validation of what the dashboard sends ----
class Point(core.Body):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)


class Room(core.Body):
    id: str = Field(pattern=ID_RE)
    name: str = Field(min_length=1, max_length=40)
    house_room: str = Field(default="", max_length=64)     # the dashboard room this contour is
    poly: list[Point] = Field(min_length=3, max_length=60)
    walls: list[bool] = Field(default=[], max_length=60)   # edge i (point i -> i+1) is a wall; empty: not marked yet


class Item(core.Body):
    """A device or a load. An LED strip is drawn as a line: `path` holds its points (0..1) and `smooth` says whether it is rounded."""
    id: str = Field(pattern=ID_RE)
    kind: str = Field(pattern="^(device|load)$")
    dev: str = Field(default="", max_length=64)            # a device item: its registry id (or panel:<name>)
    name: str = Field(default="", max_length=60)
    type: str = Field(default="", max_length=10)           # a load: one of LOAD_TYPES
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    room: str = Field(default="", max_length=24)
    path: list[Point] = Field(default_factory=list, max_length=400)
    smooth: bool = False                                   # straight segments unless the owner rounds it


class Link(core.Body):
    load: str = Field(pattern=ID_RE)                      # the item (a load) that is controlled
    dev: str = Field(min_length=1, max_length=64)          # by this device
    code: str = Field(default="", max_length=64)           # and this channel of it
    note: str = Field(default="", max_length=60)
    seg: list[int] = Field(default_factory=list, max_length=2)    # a part of a strip: [first point, last point] of its path; empty = the whole load


class ZoneIn(core.Body):
    id: str = Field(default="", pattern=r"^[A-Za-z0-9_-]{0,24}$")
    name: str = Field(min_length=1, max_length=40)
    poly: list[Point] = Field(min_length=3, max_length=60)


class ZonesBody(core.Body):
    zones: list[ZoneIn] = Field(max_length=60)


def _simple_polygon(pts: list) -> bool:
    """No two edges cross or touch except the neighbouring ones at their shared corner, and the outline has an area."""
    n = len(pts)

    def cross(o, a, b):
        return (a["x"] - o["x"]) * (b["y"] - o["y"]) - (a["y"] - o["y"]) * (b["x"] - o["x"])

    def hit(p, q, r, s):                                       # the segments pq and rs share a point
        d1, d2, d3, d4 = cross(p, q, r), cross(p, q, s), cross(r, s, p), cross(r, s, q)
        if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and d1 and d2 and d3 and d4:
            return True
        on = lambda a, b, c: abs(cross(a, b, c)) < 1e-12 and min(a["x"], b["x"]) - 1e-12 <= c["x"] <= max(a["x"], b["x"]) + 1e-12 and min(a["y"], b["y"]) - 1e-12 <= c["y"] <= max(a["y"], b["y"]) + 1e-12   # noqa: E731
        return on(p, q, r) or on(p, q, s) or on(r, s, p) or on(r, s, q)
    for i in range(n):
        for j in range(i + 1, n):
            a, b, c, d = pts[i], pts[(i + 1) % n], pts[j], pts[(j + 1) % n]
            if j == i + 1:
                if abs(cross(a, b, d)) < 1e-12 and ((d["x"] - b["x"]) * (a["x"] - b["x"]) + (d["y"] - b["y"]) * (a["y"] - b["y"])) > 0:
                    return False                                 # the next edge folds back over this one
                continue
            if i == 0 and j == n - 1:
                if abs(cross(c, d, b)) < 1e-12 and ((b["x"] - a["x"]) * (c["x"] - a["x"]) + (b["y"] - a["y"]) * (c["y"] - a["y"])) > 0:
                    return False
                continue
            if hit(a, b, c, d):
                return False
    return _area(pts) > 1e-6


class Wall(core.Body):
    """A wall inside a zone (the zone stays one room): a line from a to b, 0..1 of the frame."""
    id: str = Field(pattern=ID_RE)
    a: list[float] = Field(min_length=2, max_length=2)
    b: list[float] = Field(min_length=2, max_length=2)


class Opening(core.Body):
    """A door or a window drawn on a wall: its two ends (0..1 of the frame, on the wall's line), so it keeps its place whatever happens to
    the zones (an import renumbers their edges). A door opens to the left (hinge at a), to the right (hinge at b) or slides."""
    id: str = Field(pattern=ID_RE)
    a: list[float] = Field(min_length=2, max_length=2)
    b: list[float] = Field(min_length=2, max_length=2)
    kind: str = Field(pattern="^(door|window)$")
    open: str = Field(default="left", pattern="^(left|right|slide)$")
    side: bool = False                                     # the leaf lies on the other side of the wall


class MapBody(core.Body):
    model_config = ConfigDict(extra="forbid")
    rev: int
    rooms: list[Room] = Field(max_length=60)
    items: list[Item] = Field(max_length=600)
    links: list[Link] = Field(max_length=1200)
    walls: list[Wall] | None = Field(default=None, max_length=400)          # None: kept as they are (a page that does not know them)
    openings: list[Opening] | None = Field(default=None, max_length=400)


def _check(b: MapBody) -> None:
    ids = [i.id for i in b.items]
    if len(set(ids)) != len(ids) or len({r.id for r in b.rooms}) != len(b.rooms):
        raise HTTPException(400, "item and room ids must be unique")
    devs = [i.dev for i in b.items if i.kind == "device"]
    if any(not d for d in devs) or len(set(devs)) != len(devs):
        raise HTTPException(400, "a device is placed once")
    for i in b.items:
        if i.kind == "load" and (not i.name.strip() or i.type not in LOAD_TYPES):
            raise HTTPException(400, f"a load needs a name and a type of {LOAD_TYPES}")
    loads = {i.id: i for i in b.items if i.kind == "load"}
    for i in b.items:
        if i.path and (i.kind != "load" or i.type != "led" or len(i.path) < 2):
            raise HTTPException(400, "only an LED strip has a path, of at least two points")
    for w in b.walls or []:
        if not all(0 <= v <= 1 for v in w.a + w.b):
            raise HTTPException(400, "a wall lies inside the frame")
    for o in b.openings or []:
        if not all(0 <= v <= 1 for v in o.a + o.b) or o.a == o.b:
            raise HTTPException(400, "a door or window has two different ends inside the frame")
        if o.b[0] < o.a[0] - END_TIE or (abs(o.b[0] - o.a[0]) <= END_TIE and o.b[1] < o.a[1]):
            o.a, o.b = o.b, o.a                               # a lies left of (or above) b: "left" and "right" mean the same on every wall
            o.open = {"left": "right", "right": "left"}.get(o.open, o.open)      # the same door: its hinge and its leaf stay where they were
            o.side = not o.side
    if len({o.id for o in b.openings or []}) != len(b.openings or []):
        raise HTTPException(400, "door and window ids must be unique")
    for ln in b.links:
        if ln.load not in loads:
            raise HTTPException(400, "a link starts at a load of the map")
        if ln.seg:
            n = len(loads[ln.load].path)
            if len(ln.seg) != 2 or not 0 <= ln.seg[0] < ln.seg[1] < n:
                raise HTTPException(400, "a part of a strip is two of its points, in order")
