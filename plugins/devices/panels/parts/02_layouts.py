@core.app.get("/api/panels/ui")
def ui_stamp():
    """Changes when the kiosk page changes: an open tablet reloads itself."""
    stamp = 0
    for f in ("static/view.html", "static/widgets.js", "i18n.json"):
        try:
            stamp = max(stamp, os.stat(os.path.join(HERE, f)).st_mtime_ns)
        except OSError:
            pass
    return {"stamp": str(stamp)}


def _key_of(request: Request) -> str:
    return core.request_token(request.headers)


_HW = {
    "knob128": {"label": "VIEWE knob 1.28in (ESP32-C3)", "kind": "list", "w": 240, "h": 240,
                "can": ["toggle", "dimmer", "climate"]},
}
_KNOB_HWS = {k for k, v in _HW.items() if v["kind"] == "list"}
_KNOB_WIDGETS = {"toggle", "dimmer", "climate"}
_KNOB_ONLY = {"climate"}
_KNOB_MAX_ROWS = 4
_WIDGET_TYPES = {"clock", "date", "temp", "label", "toggle", "dimmer", "button", "sensor",
                 "camera", "voice", "climate", "weather", "ac", "remote", "touchmouse"}
_ANDROID_ONLY = {"camera", "voice", "touchmouse"}
_TILE_ICONS = {"bulb", "plug", "thermo", "drop", "fan", "tv", "ac"}   # a tile's icon (widgets.js TILE_ICONS)
_ESP_ICON_TYPES = {"toggle", "dimmer", "button", "sensor", "temp"}     # the ESP widgets that draw one (gen.py ICON_TYPES)
_LEGACY_TYPES = {"temp"}     # an older name: the builder turns it into "sensor" when it loads a layout; valid, never offered
LAYOUT_CHECKS: list = []     # fn(name, body) before a layout is stored: a deployment's own limits (the public demo's)
BUILDER_LIMITS: dict = {}    # what the builder offers: {"hide": [element ids], "only": a panel, "notice": text}; empty = all
_ACTS = {"toggle", "dimmer", "button", "ac", "remote", "climate"}   # only these give a key control: a new type fails closed
_TAP_TYPES = {"toggle", "button", "dimmer"}       # the kiosk taps their state topic's device when no cmd is set
_TOPIC_KEYS = ("state_topic", "cmd_topic", "dim_topic", "onoff_topic", "temp_state", "temp_cmd", "mode_state",
               "mode_cmd", "fan_state", "fan_cmd", "room_state", "power_state", "power_cmd")
_CMD_KEYS = ("cmd_topic", "dim_topic", "temp_cmd", "mode_cmd", "fan_cmd", "power_cmd")
_RM_NAME = re.compile(r"[^/+#\"\\$\x00-\x1f\x7f]{1,64}")   # a remote key's dev and code: one topic level each


def _resolve(name: str) -> str:
    """A renamed panel answers to its old names too, until its launcher learns the new one."""
    if name in _layouts:
        return name
    return next((n for n, p in list(_layouts.items()) if name in (p.get("was") or [])), name)


def _command_topics() -> set:
    """Command topics the registered MQTT devices declare: a panel may publish there besides home/cmd/."""
    return {c["command_topic"] for cfg in list(core.DEVICES.values()) for c in cfg.get("controls") or []
            if isinstance(c, dict) and isinstance(c.get("command_topic"), str) and c["command_topic"]}


def _core_cmd(topic: str) -> bool:
    """home/cmd/<device>/<code> of a device of the house, no wildcards."""
    lv = topic.split("/")
    return (len(lv) == 4 and lv[:2] == ["home", "cmd"] and lv[2] in core.DEVICES and bool(lv[3])
            and not any(ch in topic for ch in "+#"))


def _need(name: str) -> dict:
    if name not in _layouts:
        raise HTTPException(404, "unknown panel")
    return _layouts[name]


@core.app.get("/api/panels")
def list_panels():
    live = _pair_load(PAIR_DB, {})
    with _lock:
        caps = {n: _live(p.get("device"), live.get(p.get("device")) or {}).get("caps") or p.get("caps") or {}
                for n, p in _layouts.items()}
        return [{"name": n, "title": p.get("title") or n, "hw": p.get("hw", "waveshare7"),
                 "rotation": p.get("rotation"), "w": p.get("w", 800), "h": p.get("h", 480),
                 "device": p.get("device"), "charger": p.get("charger"), "room": p.get("room"),
                 "caps": caps[n], "beacon": _beacon_view(n, p, caps[n]),
                 "seen": _live(p.get("device"), live.get(p.get("device")) or {}).get("beat"),
                 "can": p.get("can") or list(_HW.get(p.get("hw", "waveshare7"), {}).get("can") or []),
                 "pages_max": _pages_max(p.get("hw", "waveshare7")),
                 "mac": p.get("mac"), "fit_content": p.get("fit_content") is True,
                 "candidate": None if p.get("mac") or p.get("hw") not in _esp.gen.profiles() else _esp.candidate(n),
                 "widgets": len(p.get("widgets", []))} for n, p in _layouts.items()]


@core.app.get("/api/panels/hw")
def list_hw():
    return [{"hw": k, **v, "pages_max": _pages_max(k), "page_rules": _pages().RULES} for k, v in _HW.items()]


@core.app.get("/api/panels/clock-page")
def clock_page(hw: str, w: int, h: int, top: int = 0, date_chars: int = 16):
    """The builder's + Clock: the page engine's clock and date for a w x h panel of that kind (ESP and Android alike)."""
    if not (40 <= w <= 4096 and 40 <= h <= 4096 and 0 <= top < h and 1 <= date_chars <= 64):
        raise HTTPException(400, "w, h: 40-4096; top below h; date_chars 1-64")
    kind = "android" if hw == "android" else _HW.get(hw, {}).get("kind", "")
    if not _pages().draws_pages(kind):
        raise HTTPException(400, "this panel has no pages")
    try:
        return _pages().clock_page(w, h, kind, top, date_chars, _esp.gen.WFACTOR)
    except _pages().PageError as e:
        raise HTTPException(400, str(e))


@core.app.get("/api/panels/{name}/layout")
def get_layout(name: str):
    with _lock:
        lay = _need(_resolve(name))
        out = {**lay, "page_rules": _pages().RULES}     # view.html turns pages by the engine's rules
        hw = lay.get("hw")
        on = _fit().fit_on(lay, hw in _KNOB_HWS)        # the content fit, only when the panel's switch is on; never stored
        ws = json.loads(json.dumps(lay.get("widgets") or [])) if on else []
    if on:                                              # planned on a copy, outside the lock
        out["fit"] = _plans(ws, hw)
        out["fit_cfg"] = dict(_fit_cfg)
    return out


class BarItem(core.Body):
    """A status-bar button of an Android panel: the touchpad for a touchmouse receiver."""
    type: Literal["touchmouse"]
    receiver: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")

    @model_validator(mode="before")
    @classmethod
    def _old_shape(cls, v):
        # cutover-compat: layouts of the previous stack: {"type": "airmouse", "device": <receiver id>}
        if isinstance(v, dict) and v.get("type") == "airmouse":
            return {"type": "touchmouse", "receiver": v.get("device")}
        return v


class LayoutBody(core.Body):
    hw: Optional[str] = None
    w: int = 800
    h: int = 480
    widgets: list = []
    title: Optional[str] = None
    rotation: Optional[int] = None
    bar: Optional[List[BarItem]] = Field(None, max_length=4)
    pages: Optional[list] = None       # one page or none is no pages at all; None on a panel with pages: an old builder tab, refused
    fit_content: Optional[StrictBool] = None     # None keeps the stored value


def _pages():
    """The one page engine of every panel (firmware/page_engine.py): limit, idle, swipe, names; _esp comes in 07_views."""
    return _esp.gen.pages


def _pages_max(hw: str) -> int:
    return _pages().pages_max("android" if hw == "android" else _HW.get(hw, {}).get("kind", ""))


def _clean_pages(pages: list, hw: str) -> list:
    """The [{id, name}] of a request, checked by the page engine, names trimmed."""
    try:
        return _pages().clean(pages, "android" if hw == "android" else _HW.get(hw, {}).get("kind", ""),
                            None if hw == "android" else _esp.gen.PAGE_NAME_LETTERS)
    except _pages().PageError as e:
        raise HTTPException(400, str(e)) from None


def _on_pages(widgets: list, pages: list) -> list:
    try:
        return _pages().on_pages(widgets, pages)
    except _pages().PageError as e:
        raise HTTPException(400, str(e)) from None


def _strings(v):
    """Every string in a widget, however deep."""
    if isinstance(v, str):
        yield v
    elif isinstance(v, dict):
        for x in v.values():
            yield from _strings(x)
    elif isinstance(v, list):
        for x in v:
            yield from _strings(x)


def _check_widget(w, hw: str, allowed_cmd: set):
    wid, wtype = w.get("id"), w.get("type")
    if wtype not in _WIDGET_TYPES:
        raise HTTPException(400, f"bad widget type '{wtype}' for {wid}")
    if wtype in _ANDROID_ONLY and hw != "android":
        raise HTTPException(400, f"widget '{wtype}' exists only on Android panels")
    if wtype == "touchmouse" and not (isinstance(w.get("receiver"), str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", w["receiver"])):
        raise HTTPException(400, f"widget {wid}: receiver must be the id of a touchmouse receiver")
    if hw in _KNOB_HWS and wtype not in _KNOB_WIDGETS:
        raise HTTPException(400, f"the knob supports only toggle/dimmer/climate, not '{wtype}'")
    if wtype in _KNOB_ONLY and hw not in _KNOB_HWS:
        raise HTTPException(400, f"widget '{wtype}' exists only on the knob")
    for k, lo, hi in (("temp_min", -50, 100), ("temp_max", -50, 100), ("temp_step", -50, 100),
                      ("state_max", 1, 65535), ("cmd_max", 1, 65535)):
        v = w.get(k)
        if v is not None and (isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi):
            raise HTTPException(400, f"widget {wid} {k} must be an int {lo}..{hi}")
    for k in ("cmd_on", "cmd_off", "state_on", "cmd_payload", "mode", "power_on", "power_off"):
        v = w.get(k)
        if v is not None and not (isinstance(v, str) and 0 < len(v) <= 32 and "\n" not in v):
            raise HTTPException(400, f"widget {wid} {k} must be a short string")
    if hw != "android" and any("$" in s for s in _strings(w)):    # ESPHome reads it as a variable in any string of the yaml
        raise HTTPException(400, f"widget {wid}: no $ on an ESP screen")
    try:                             # NaN, infinity or a number past float anywhere in it: GET would fail on it
        json.dumps(w, allow_nan=False)
    except (ValueError, OverflowError):
        raise HTTPException(400, f"widget {wid}: numbers must be finite")
    for k in ("x", "y", "w", "h"):
        if isinstance(w.get(k), bool) or not isinstance(w.get(k), (int, float)) or not math.isfinite(w[k]) \
                or not -10000 <= w[k] <= 100000:
            raise HTTPException(400, f"widget {wid} missing numeric '{k}' (-10000..100000)")
    if w.get("icon") is not None and (w["icon"] not in _TILE_ICONS or hw in _KNOB_HWS
                                      or (hw != "android" and wtype not in _ESP_ICON_TYPES)):
        raise HTTPException(400, f"widget {wid}: icon is one of {', '.join(sorted(_TILE_ICONS))}; on an ESP screen only on a"
                                 f" {', '.join(sorted(_ESP_ICON_TYPES))}, none on the knob")
    for k in ("bg", "fg", "accent"):
        v = w.get(k)
        if v is not None and not (isinstance(v, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", v)):
            raise HTTPException(400, f"widget {wid} bad color '{k}'={v}")
    for k in _TOPIC_KEYS:
        v = w.get(k)
        if v is not None and not (isinstance(v, str) and len(v) <= 256 and v.isprintable()):
            raise HTTPException(400, f"widget {wid} {k} must be a topic")
    for k in _CMD_KEYS:              # a panel publishes there verbatim: the core's bus or a device's own topic
        v = w.get(k)
        if v is not None and not (_core_cmd(v) or v in allowed_cmd):
            raise HTTPException(400, f"widget {wid} {k} must start with home/cmd/ or be a command topic of a device")
    bl = w.get("buttons")
    if bl is not None and not (isinstance(bl, list) and 0 < len(bl) <= 48 and all(
            isinstance(b, dict) and isinstance(b.get("id"), str) and 0 < len(b["id"]) <= 32
            and isinstance(b.get("label", ""), str) and len(b.get("label", "")) <= 32
            and all(_RM_NAME.fullmatch(b[k]) if isinstance(b.get(k), str) else k not in b for k in ("dev", "code"))
            and (isinstance(b.get("value"), str) and 0 < len(b["value"]) <= 32 and b["value"].isprintable()
                 and not any(c in b["value"] for c in "\"\\$")
                 if "value" in b else True) for b in bl)):
        raise HTTPException(400, f"widget {wid} buttons must be up to 48 {{id, label, dev?, code?, value?}} entries")
    ks = w.get("keys")                # the remote's picked keys (the builder's Keys field); absent = all
    if ks is not None and not (isinstance(ks, list) and len(ks) <= 64 and all(
            isinstance(k, str) and 0 < len(k) <= 32 for k in ks)):
        raise HTTPException(400, f"widget {wid} keys must be up to 64 key ids")
    for k in ("modes", "fans"):
        lv = w.get(k)
        if lv is not None and not (isinstance(lv, list) and 0 < len(lv) <= 8 and all(
                isinstance(p, list) and len(p) == 2 and all(isinstance(s, str) and 0 < len(s) <= 16 for s in p)
                for p in lv)):
            raise HTTPException(400, f"widget {wid} {k} must be up to 8 [value, label] pairs")


def _taken_panel(name: str, but: str = "") -> bool:
    return any(k.casefold() == name.casefold() for k in _layouts if k != but)


@core.app.get("/api/panels/limits")
def builder_limits():
    """What the builder offers here (BUILDER_LIMITS): everything, unless a deployment narrowed it."""
    return BUILDER_LIMITS


SNAP_MIN, SNAP_MAX, SNAP_DEFAULT = 2, 20, 6
_builder_cfg = {"snap_px": SNAP_DEFAULT}    # how close, in screen px, a dragged widget snaps to a guide (Panels page)


def _load_builder_cfg() -> None:
    raw = core.cfg_section("panels_builder", {})
    v = raw.get("snap_px") if isinstance(raw, dict) else None
    _builder_cfg["snap_px"] = v if isinstance(v, int) and not isinstance(v, bool) and SNAP_MIN <= v <= SNAP_MAX else SNAP_DEFAULT


_load_builder_cfg()
core.SETTINGS_SECTIONS["panels_builder"] = lambda: _builder_cfg


from pydantic import StrictInt   # noqa: E402  (this part shares the plug-in's globals)


class BuilderBody(core.Body):
    snap_px: StrictInt


@core.app.get("/api/panels/builder-settings")
def builder_settings():
    return dict(_builder_cfg)


@core.app.patch("/api/panels/builder-settings")
def set_builder_settings(body: BuilderBody, request: Request):
    core.house_token_only(request)
    if not SNAP_MIN <= body.snap_px <= SNAP_MAX:
        raise HTTPException(400, f"snap_px: {SNAP_MIN}-{SNAP_MAX} px")
    _builder_cfg["snap_px"] = body.snap_px
    core.save_settings()
    return dict(_builder_cfg)


FILL_GAP = (0, 40, 10)        # min, max, default: the space the builder's fill and templates leave, in panel px
FILL_TILE = (120, 400, 180)   # the width Fill from a room aims at for one switch tile
_fill_cfg = {"gap_px": FILL_GAP[2], "tile_px": FILL_TILE[2]}


def _load_fill_cfg() -> None:
    raw = core.cfg_section("panels_fill", {})
    raw = raw if isinstance(raw, dict) else {}
    for key, (lo, hi, dflt) in (("gap_px", FILL_GAP), ("tile_px", FILL_TILE)):
        v = raw.get(key)
        _fill_cfg[key] = v if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi else dflt


_load_fill_cfg()
core.SETTINGS_SECTIONS["panels_fill"] = lambda: _fill_cfg


class FillBody(core.Body):
    gap_px: Optional[StrictInt] = None
    tile_px: Optional[StrictInt] = None


@core.app.get("/api/panels/fill-settings")
def fill_settings():
    return dict(_fill_cfg)


@core.app.patch("/api/panels/fill-settings")
def set_fill_settings(body: FillBody, request: Request):
    core.house_token_only(request)
    new = {k: v for k, v in (("gap_px", body.gap_px), ("tile_px", body.tile_px)) if v is not None}
    if not new:
        raise HTTPException(400, "nothing to set")
    if "gap_px" in new and not FILL_GAP[0] <= new["gap_px"] <= FILL_GAP[1]:
        raise HTTPException(400, f"gap_px: {FILL_GAP[0]}-{FILL_GAP[1]} px")
    if "tile_px" in new and not FILL_TILE[0] <= new["tile_px"] <= FILL_TILE[1]:
        raise HTTPException(400, f"tile_px: {FILL_TILE[0]}-{FILL_TILE[1]} px")
    _fill_cfg.update(new)
    core.save_settings()
    return dict(_fill_cfg)


# The content fit (firmware/fit_engine.py): how a widget's text, value and icon fill its box. Its tunables are
# section panels_fit; a panel's switch is its layout's fit_content (true only; absent = off, never on a knob).
FIT_DEFAULTS = {"pad_px": 8, "min_px": 12, "max_px": 800, "max_lines": 2, "icon_pct": 40}
FIT_BATCH = 200               # widgets one POST /api/panels/fit plans; a caller sends more in batches
_fit_cfg = dict(FIT_DEFAULTS)
core.SETTINGS_SECTIONS["panels_fit"] = lambda: _fit_cfg


def _fit():
    """The fit engine, as gen.py imports it; _esp comes in 07_views, so only at request time or from there."""
    return _esp.gen.fit


def _load_fit_cfg() -> None:
    _fit_cfg.update(_fit().clean_cfg(core.cfg_section("panels_fit", {})))


def _fit_kind(hw) -> str:
    return "android" if hw == "android" else "esp"


def _date_sample() -> str:
    """The date the fit measures: the generator's own widest sample, for both kinds."""
    return _esp.gen.sample_text({"type": "date"})


def _plan_of(w, hw):
    if hw in _KNOB_HWS:
        return None
    return _fit().plan(w, _fit_kind(hw), dict(_fit_cfg), _date_sample())


def _plans(widgets: list, hw) -> dict:
    """{id: plan} of the widgets that have one (a dict with a string id and a plan)."""
    out = {}
    for w in widgets:
        if isinstance(w, dict) and isinstance(w.get("id"), str):
            p = _plan_of(w, hw)
            if p is not None:
                out[w["id"]] = p
    return out


class FitCfgBody(core.Body):
    pad_px: Optional[StrictInt] = None
    min_px: Optional[StrictInt] = None
    max_px: Optional[StrictInt] = None
    max_lines: Optional[StrictInt] = None
    icon_pct: Optional[StrictInt] = None


@core.app.get("/api/panels/fit-settings")
def fit_settings():
    return dict(_fit_cfg)


@core.app.patch("/api/panels/fit-settings")
def set_fit_settings(body: FitCfgBody, request: Request):
    core.house_token_only(request)
    new = {k: v for k, v in body.model_dump().items() if v is not None}
    if not new:
        raise HTTPException(400, "nothing to set")
    for k, v in new.items():
        lo, hi = _fit().BOUNDS[k]
        if not lo <= v <= hi:
            raise HTTPException(400, f"{k}: {lo}-{hi}")
    _fit_cfg.update(new)
    core.save_settings()
    return dict(_fit_cfg)


class FitReq(core.Body):
    hw: str
    widgets: list = []


@core.app.post("/api/panels/fit")
def fit_plans(body: FitReq):
    """The plans of a batch of widgets (the builder's canvas): by id, null where a widget has none."""
    if body.hw != "android" and body.hw not in _HW:
        raise HTTPException(400, f"unknown hardware '{body.hw}'")
    if len(body.widgets) > FIT_BATCH:
        raise HTTPException(400, f"at most {FIT_BATCH} widgets a request")
    seen = set()
    for w in body.widgets:
        if not isinstance(w, dict):
            raise HTTPException(400, "widget must be an object")
        i = w.get("id")
        if not i or not isinstance(i, str):
            raise HTTPException(400, "widget id missing")
        if i in seen:
            raise HTTPException(400, "widget id duplicated")
        seen.add(i)
    return {"plans": {w["id"]: _plan_of(w, body.hw) for w in body.widgets}, "cfg": dict(_fit_cfg)}


class FitOnBody(core.Body):
    on: StrictBool


@core.app.put("/api/panels/{name}/fit")
@_locked
def set_fit(name: str, body: FitOnBody):
    """A panel's content fit on or off (its card on the Panels page)."""
    p = _need(name)
    if p.get("hw") in _KNOB_HWS:
        raise HTTPException(400, "the knob has no content fit")
    p["fit_content"] = body.on
    _save_layouts()
    _publish(name)
    return {"ok": True, "panel": name, "fit_content": body.on}


@core.app.put("/api/panels/fit-all")
@_locked
def set_fit_all(body: FitOnBody):
    """The Panels page's one switch: every panel but the knob as its own switch would set it, one save."""
    names = sorted(n for n, p in _layouts.items() if p.get("hw") not in _KNOB_HWS)
    for n in names:
        _layouts[n]["fit_content"] = body.on
    if names:
        _save_layouts()
    for n in names:
        _publish(n)
    return {"ok": True, "panels": names, "fit_content": body.on}


@core.app.put("/api/panels/{name}/layout")
def put_layout(name: str, body: LayoutBody):
    core.check_topic_name(name, "panel name")
    for fn in list(LAYOUT_CHECKS):
        fn(name, body)
    if name not in _layouts:                          # a new panel: its name becomes topics (and an ESP node's name)
        if not NAME_RE.fullmatch(name):
            raise HTTPException(400, "panel name: 1-32 latin letters, digits, - or _")
        if _taken_panel(name):
            raise HTTPException(409, f"panel '{name}' already exists")
    if not (16 <= body.w <= 4096 and 16 <= body.h <= 4096):
        raise HTTPException(400, "panel w/h out of range")
    if body.rotation is not None and body.rotation not in (0, 90, 180, 270):
        raise HTTPException(400, "rotation must be 0, 90, 180 or 270")
    allowed_cmd = _command_topics()
    with _lock:
        saved = _layouts.get(name, {})
        if body.hw is not None:
            if body.hw not in _HW:
                raise HTTPException(400, f"unknown hardware '{body.hw}'; known: {', '.join(_HW)}")
            if saved.get("hw") and body.hw != saved["hw"]:
                raise HTTPException(400, f"a panel's hardware is fixed ({saved['hw']}); create a new panel")
        hw = saved.get("hw") or body.hw
        if not hw:
            raise HTTPException(400, "a new panel needs its hardware (hw)")
        if body.bar and hw != "android":
            raise HTTPException(400, "the status bar exists only on Android panels")
        if hw in _KNOB_HWS and len(body.widgets) > _KNOB_MAX_ROWS:
            raise HTTPException(400, f"the knob takes at most {_KNOB_MAX_ROWS} rows")
        if not all(isinstance(w, dict) for w in body.widgets):
            raise HTTPException(400, "widget must be an object")
        if body.pages is None and saved.get("pages"):     # such a tab would put every widget on the first page
            raise HTTPException(400, "this panel has pages: reload the builder")
        pages = _clean_pages(body.pages or [], hw)
        widgets = _on_pages(body.widgets, pages)
        _rm_stable_ids(widgets)                       # a builder tab of before still sends in_N
        ids = [w.get("id") for w in widgets]
        if any(not i or not isinstance(i, str) for i in ids) or len(set(ids)) != len(ids):
            raise HTTPException(400, "widget id missing or duplicated")
        for w in widgets:
            _check_widget(w, hw, allowed_cmd)
        if hw in _esp.gen.profiles():         # a new or changed widget of an ESP panel must map to the house bus
            old = {w.get("id"): w for w in saved.get("widgets") or [] if isinstance(w, dict)}
            _esp.bus_layout(name, {"widgets": [w for w in widgets if old.get(w.get("id")) != w]})
        # merge, never rebuild: an entry keeps keys the builder does not know
        upd = {"w": body.w, "h": body.h, "widgets": widgets}
        if not saved.get("hw"):
            upd["hw"] = hw
        if body.title is not None:
            t = body.title.strip()
            if t and t != saved.get("title"):              # a changed title: checked, never cut
                t = core.check_name(t, "panel", [p.get("title") for k, p in _layouts.items() if k != name], most=40)
            upd["title"] = t or name
        if body.rotation is not None:
            upd["rotation"] = body.rotation
        if body.bar is not None:
            upd["bar"] = [b.model_dump() for b in body.bar]
        if hw not in _KNOB_HWS:                       # the content fit: as sent; a new panel starts on; never on a knob
            if body.fit_content is not None:
                upd["fit_content"] = body.fit_content
            elif name not in _layouts:
                upd["fit_content"] = True
        _layouts.setdefault(name, {}).update(upd)
        if len(pages) > 1:
            _layouts[name]["pages"] = pages
        else:
            _layouts[name].pop("pages", None)
        _save_layouts()
        _publish(name)
    cut = _esp.gen.page_names_cut(body.w, [p["name"] for p in pages]) if len(pages) > 1 and hw != "android" else []
    return {"ok": True, "name": name, "w": body.w, "h": body.h, "widgets": len(widgets), "names_cut": cut}


@core.app.delete("/api/panels/{name}")
def delete_panel(name: str, request: Request):
    """The layout, the tablets bound to it (their keys die with them) and its retained topics."""
    core.house_token_only(request)
    with _lock:
        _need(name)
        was = _layouts.pop(name).get("was") or []
        _save_layouts()
        db = _pair_load(PAIR_DB, {})
        gone = sorted(k for k, d in db.items() if isinstance(d, dict) and d.get("panel") == name)
        for k in gone:
            db.pop(k)
            _BEATS.pop(k, None)
        if gone:
            _pair_save(PAIR_DB, db)
    if _esp._jobs.pop(name, None) is not None:
        _esp._save_jobs()
    _esp._drop_account(name)
    keys = _esp._keys()
    if keys.pop(name, None) is not None:
        _esp._save_keys(keys)
    _AWAY.pop(name, None)
    cleared = _clear_retained(name)
    pm = core.use("pair")
    if pm is not None:                                # last: a full disk here leaves nothing else behind
        for n in [name, *was]:                        # a renamed panel's account has its old name
            pm.revoke_panel(n)
    core.log.info(f"[panels] deleted {name}: unpaired {gone or '-'}, retained {cleared}")
    return {"ok": True, "deleted": name, "unpaired": gone, "retained_cleared": cleared}


class RenameBody(core.Body):
    to: str


@core.app.post("/api/panels/{name}/rename")
def rename_panel(name: str, body: RenameBody):
    """Only an Android panel: an ESP panel's name is compiled into its firmware with all its topics."""
    to = (body.to or "").strip()
    if not NAME_RE.fullmatch(to):
        raise HTTPException(400, "panel name: 1-32 latin letters, digits, - or _")
    with _lock:
        if _need(name).get("hw") != "android":
            raise HTTPException(400, "only an Android panel can be renamed; an ESP panel's name is in its firmware")
        if to == name:
            return {"ok": True, "panel": to}
        if _taken_panel(to, but=name) or _resolve(to) != to:
            raise HTTPException(409, f"panel '{to}' already exists")
        rec = _layouts.pop(name)
        rec["was"] = sorted(set(rec.get("was") or []) | {name})
        _layouts[to] = rec
        _save_layouts()
        db = _pair_load(PAIR_DB, {})
        moved = sorted(k for k, d in db.items() if isinstance(d, dict) and d.get("panel") == name)
        for k in moved:
            db[k]["panel"] = to
        if moved:
            _pair_save(PAIR_DB, db)
    _clear_retained(name)
    core.log.info(f"[panels] renamed {name} -> {to}, devices {moved or '-'}")
    return {"ok": True, "panel": to, "devices": moved}


class RoomBody(core.Body):
    room: Optional[str] = None


@core.app.put("/api/panels/{name}/room")
@_locked
def set_room(name: str, body: RoomBody):
    """The room a panel hangs in (None = none); the Panels tab groups by it."""
    p = _need(name)
    if body.room is not None and core.find_room(body.room) < 0:
        raise HTTPException(404, "unknown room")
    if body.room is None:
        p.pop("room", None)
    else:
        p["room"] = body.room
    _save_layouts()
    return {"ok": True, "panel": name, "room": body.room}


core.ROOM_REFS.append(lambda rid: [{"kind": "panel", "name": p.get("title") or n} for n, p in _layouts.items() if p.get("room") == rid])


def panel_of(dev_id: str):
    """The panel a paired tablet shows, for other plug-ins (core.use("panels")): {name, title, room (a room id or None)}; None: none."""
    with _lock:
        return next(({"name": n, "title": p.get("title") or n, "room": p.get("room") or None} for n, p in _layouts.items()
                     if dev_id and p.get("device") == dev_id), None)


def _on_rename(old: str, new: str):
    """Widgets carry full MQTT topics (a remote's keys their devices), and a charger is a device: all follow a device rename."""
    hit = set()
    with _lock:
        for pname, lay in _layouts.items():
            for w in lay.get("widgets", []):
                if w.get("device") == old:
                    w["device"] = new
                    hit.add(pname)
                for b in w.get("buttons") or []:      # a remote key of another device (an IR appliance on a TV's card)
                    if isinstance(b, dict) and b.get("dev") == old:
                        b["dev"] = new
                        hit.add(pname)
                for k in _TOPIC_KEYS:
                    t = w.get(k)
                    if isinstance(t, str) and f"/{old}/" in t:
                        w[k] = t.replace(f"/{old}/", f"/{new}/", 1)
                        hit.add(pname)
            if (lay.get("charger") or {}).get("device") == old:
                lay["charger"]["device"] = new
                hit.add(pname)
        if hit:
            _save_layouts()
            for pname in hit:
                _publish(pname)


core.ON_RENAME.append(_on_rename)


def _merge_plan(old: str, new: str) -> dict:
    with _lock:
        n = sum(1 for lay in _layouts.values() for w in lay.get("widgets", [])
                if w.get("device") == old or any(isinstance(w.get(k), str) and f"/{old}/" in w[k] for k in _TOPIC_KEYS))
        n += sum(1 for lay in _layouts.values() if (lay.get("charger") or {}).get("device") == old)
    return {"panels: widgets": n} if n else {}


core.MERGE_PLAN.append(_merge_plan)


# ---- the home map: the panels as things, their widgets as links (core.MAP_THINGS / MAP_LINKS) ----
_MAP_KEYS = ("cmd_topic", "dim_topic", "power_cmd", "temp_cmd", "mode_cmd", "fan_cmd")


def _map_things() -> list:
    with _lock:
        names = list(_layouts)
    return [{"id": f"panel:{n}", "name": n, "kind": "panel", "online": None} for n in names]


def _map_links() -> list:
    out = []
    with _lock:
        lays = [(n, list(lay.get("widgets") or [])) for n, lay in _layouts.items()]
    for name, widgets in lays:
        for w in widgets:
            for k in _MAP_KEYS:
                m = re.fullmatch(r"(?:home/cmd|panel/[^/]+/cmd)/([^/]+)/([^/]+)", str(w.get(k) or ""))
                if m and m.group(1) in core.DEVICES:
                    out.append({"from": f"panel:{name}", "to": m.group(1), "via": "panel", "note": m.group(2)})
    return out


core.MAP_THINGS.append(_map_things)
core.MAP_LINKS.append(_map_links)
core.VIRTUAL_PREFIXES.append("panel:")        # a panel on the map is no registry device
