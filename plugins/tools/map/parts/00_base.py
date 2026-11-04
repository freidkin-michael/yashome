SCHEME_FILE = "scheme.svg"                                 # house data: plugin-data/map/scheme.svg, the one background of the map, checked every time it is read
CANVAS = {"x": 0, "y": 0, "w": 1000, "h": 700}                 # the frame of a house without a drawing: zones are drawn by hand on a grid
MAX_SVG_BYTES = 1024 * 1024
SVG_MAX_ELEMENTS, SVG_MAX_DEPTH = 200000, 64               # a plan of a flat has thousands of elements and a few levels
END_TIE = 1e-6                                            # ends this close in x: one above the other (the page uses the same)
LOAD_TYPES = ("lamp", "socket", "ac", "tv", "boiler", "led", "fan", "other")
SVG_NS = "{http://www.w3.org/2000/svg}"
SVG_TAGS = {"svg", "g", "defs", "rect", "circle", "ellipse", "line", "polyline", "polygon", "path", "text", "tspan", "title", "desc", "linearGradient", "radialGradient", "stop",
            "filter", "feDropShadow", "feGaussianBlur", "feOffset", "feFlood", "feComposite", "feMerge", "feMergeNode", "feColorMatrix", "feBlend"}
SVG_ATTRS = {"xmlns", "viewBox", "preserveAspectRatio", "width", "height", "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry", "d", "points", "transform", "id", "class",
             "fill", "fill-opacity", "fill-rule", "stroke", "stroke-width", "stroke-opacity", "stroke-linecap", "stroke-linejoin", "stroke-dasharray", "stroke-dashoffset",
             "opacity", "display", "shape-rendering", "vector-effect", "filter", "font-family", "font-size", "font-weight", "letter-spacing", "text-anchor", "dominant-baseline",
             "offset", "stop-color", "stop-opacity", "gradientUnits", "gradientTransform", "dx", "dy", "stdDeviation", "flood-color", "flood-opacity", "in", "in2", "result",
             "mode", "operator", "type", "values", "k1", "k2", "k3", "k4", "data-walls", "data-snap", "xml:space"}
SVG_VALUE = re.compile(r"^(?!.*(?:url\(|\\|&|javascript|data:|expression))", re.I)              # a value that is no url() and no escape ...
SVG_URL = re.compile(r"^url\(#[A-Za-z0-9_-]+\)$")                                                # ... except a reference to an id of the same file
ID_RE = r"^[A-Za-z0-9_-]{1,24}$"
VIRTUAL_TRANSPORTS = ("ir", "nfc", "presence", "family", "voice")    # remotes, tags, people, composites, voice cards: nothing stands there
# "Join neighbour walls" (frame units; a hand-drawn plan, not a setting): an edge within 3 degrees of an axis and STRAIGHT_MIN long is
# meant to lie on it; two zones' edges JOIN_GAP apart (a wall's thickness) are one wall, ends JOIN_END apart continue one wall.
SLANT = 0.0524                                               # tan(3 degrees)
STRAIGHT_MIN = 30
JOIN_GAP = 16
JOIN_END = 12
THINGS_FILE = "things.json"                                # house data (optional): {"things": [{dev, name, kind, members}]} names, kinds and merges
_lock = threading.RLock()


def _file():
    return core.plugin_data("map") / "map.json"


def _empty() -> dict:
    return {"v": 1, "rev": 0, "rooms": [], "unplaced": [], "items": [], "links": [], "walls": [], "openings": []}


def _load() -> dict:
    try:
        d = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _empty()
    if not isinstance(d, dict):
        return _empty()
    for old in ("plan", "plans", "plan_urls", "frame"):       # keys of an older file (the plan under the zones is "underlay" now)
        d.pop(old, None)
    if isinstance(d.get("openings"), list):                  # an opening of before sat on (zone, edge index): it has no place now
        d["openings"] = [o for o in d["openings"] if isinstance(o, dict) and "a" in o]
    return {**_empty(), **d}


def _save(d: dict) -> None:
    core.atomic_json_dump(_file(), d, indent=1, ensure_ascii=False)


def _owner(request: Request) -> None:
    core.house_token_only(request)


def _svg_ok(raw: bytes, limit: int = MAX_SVG_BYTES) -> bool:
    """A static drawing only: every element and attribute is on a short list (no script, animation, style, link, image, foreign element or prefix), a
    value is no url() but a reference to an id of the file, and there is no entity or document type."""
    if len(raw) > limit:
        return False
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return False
    if re.search(r"<!(?!--)|<\?(?!xml )", text) or len(re.findall(r"<[A-Za-z]", text)) > SVG_MAX_ELEMENTS:
        return False
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return False
    if root.tag != SVG_NS + "svg":
        return False
    stack = [(root, 1)]
    while stack:                                             # a drawing nested deeper than any plan needs is refused
        el, depth = stack.pop()
        if depth > SVG_MAX_DEPTH:
            return False
        stack.extend((c, depth + 1) for c in el)
    for el in root.iter():
        if not isinstance(el.tag, str) or not el.tag.startswith(SVG_NS) or el.tag[len(SVG_NS):] not in SVG_TAGS:
            return False
        for k, v in el.attrib.items():
            name = {"{http://www.w3.org/XML/1998/namespace}space": "xml:space"}.get(k, k)
            if name not in SVG_ATTRS or not (SVG_URL.match(v.strip()) or SVG_VALUE.match(v)):
                return False
    return True


def _scheme():
    """{w, h} of the house's scheme from its viewBox, or None when there is none (or it is not a safe drawing)."""
    f = core.plugin_data("map") / SCHEME_FILE
    try:
        raw = f.read_bytes()
    except OSError:
        return None
    if not _svg_ok(raw):
        core.log.warning("[map] scheme.svg is not a static drawing: not used")
        return None
    box = _svg_box(raw)
    if box is None:
        core.log.warning("[map] scheme.svg has no usable size (viewBox or width/height): not used")
    return box


def _num(v):
    """A finite number of an SVG attribute ("530", "530px"), else None."""
    m = re.fullmatch(r"\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(px)?\s*", str(v or ""))
    if not m:
        return None
    f = float(m.group(1))
    return f if math.isfinite(f) else None


def _svg_box(raw: bytes):
    """{x, y, w, h} of a drawing: its viewBox, else its width and height; None when neither gives a size above 0."""
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return None
    vb = [_num(v) for v in re.split(r"[\s,]+", (root.get("viewBox") or "").strip()) if v]
    if len(vb) == 4 and None not in vb and vb[2] > 0 and vb[3] > 0:
        return {"x": vb[0], "y": vb[1], "w": vb[2], "h": vb[3]}
    w, h = _num(root.get("width")), _num(root.get("height"))
    if w and h and w > 0 and h > 0:
        return {"x": 0.0, "y": 0.0, "w": w, "h": h}
    return None
