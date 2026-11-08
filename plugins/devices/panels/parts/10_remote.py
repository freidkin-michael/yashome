# ---- The keys of a remote widget: GET /api/panels/remote-keys/<device> (the builder, when it binds one) ----
# A TV gives its one remote (tv.remote(): network keys, player keys, the IR keys the network lacks) plus what its card has
# as rows: power (toggle; On and Off unpicked), mute, its inputs and apps. Any other device gives its IR keys. A key:
# {id, label, group, dev?, code?, value?, off?}: id = its place on the remote (an input or app: in_/app_ + a hash of
# its name, so a reordered list keeps a saved pick on its input), code/value = what a press sends (default ir_<id>,
# true), off = not picked unless chosen. The builder stores the picked keys in the widget's buttons, without group and off.

_RM_GROUPS = {"power": ("power", "on", "off"), "nav": ("up", "down", "left", "right", "ok", "back", "home"),
              "volume": ("vol_up", "vol_down", "mute"), "channels": ("ch_up", "ch_down"),
              "menu": ("menu", "info", "exit", "guide", "tools"),
              "inputs": ("source", "hdmi", "hdmi1", "hdmi2", "hdmi3", "hdmi4"),
              "player": ("prev", "rew", "playpause", "play", "pause", "stop", "ff", "next"),
              "digits": tuple(f"d{n}" for n in range(10))}
_RM_GROUP_OF = {k: g for g, ks in _RM_GROUPS.items() for k in ks}
# the groups of the IR tab's "hide" (widgets.js irGroup): a key hidden there starts unpicked
_IR_TAB_GROUP = {**{k: "power" for k in ("power", "on", "off", "source", "hdmi")},
                 **{k: "nav" for k in ("menu", "up", "down", "left", "right", "ok", "back", "home", "exit", "info")},
                 "vol_up": "volume", "vol_down": "volume", "mute": "volume", "ch_up": "channels", "ch_down": "channels",
                 **{k: "media" for k in _RM_GROUPS["player"]}}
_RM_ID = re.compile(r"[^A-Za-z0-9_]")
_RM_PRE = {"input": "in", "app": "app"}
_RM_BY_INDEX = re.compile(r"(in|app)_\d+")


def _rm_vid(code: str, value: str) -> str:
    """The key id of an input or app: from its name, never from its place in the list."""
    return f"{_RM_PRE[code]}_{hashlib.sha1(value.encode()).hexdigest()[:8]}"


def _rm_stable_ids(widgets) -> None:
    """Remote keys saved by list index (in_N, app_N) get the id of the input they send; their picks follow."""
    for w in widgets or []:
        if not isinstance(w, dict) or w.get("type") != "remote":
            continue
        ren = {}
        for b in w.get("buttons") or []:
            if isinstance(b, dict) and _RM_BY_INDEX.fullmatch(str(b.get("id"))) and isinstance(b.get("value"), str) \
                    and _RM_PRE.get(b.get("code")) == str(b["id"]).split("_")[0]:
                ren[b["id"]] = _rm_vid(b["code"], b["value"])
                b["id"] = ren[b["id"]]
        if ren and isinstance(w.get("keys"), list):
            w["keys"] = [ren.get(k, k) for k in w["keys"]]


def _rm_group(slot: str) -> str:
    if slot.startswith("in_") or slot.startswith("app_"):
        return "inputs"
    return _RM_GROUP_OF.get(slot, "other")


def _ir_keys(d: dict) -> list:
    """An appliance's IR keys, as the widget had them: id = its button (or code without ir_)."""
    out, hide = [], set(d.get("ir_hide") or [])
    has_exit = any(_esp.gen.rm_key(c.get("button") or c.get("code"), c.get("label")) == "exit"
                   for c in d.get("controls") or [] if c.get("kind") == "ir_press")
    for c in d.get("controls") or []:
        if c.get("kind") != "ir_press":
            continue
        bid = str(c.get("button") or str(c.get("code") or "").removeprefix("ir_"))
        slot = _esp.gen.rm_key(bid, c.get("label"))
        tab = "other" if slot == "info" and has_exit else _IR_TAB_GROUP.get(slot, "other")
        out.append({"id": bid, "label": str(c.get("label") or c.get("code"))[:32], "group": _rm_group(slot),
                    **({"off": True} if tab in hide else {})})
    return out


def _tv_keys(d: dict, tv) -> list:
    ctl = {c.get("code"): c for c in d.get("controls") or [] if isinstance(c, dict)}
    out = []

    def add(bid, label, code, value=None, dev=None, **extra):
        bid = _RM_ID.sub("_", str(bid))[:32]
        if bid and not any(x["id"] == bid for x in out):
            out.append({"id": bid, "label": str(label)[:32], "group": _rm_group(bid), "code": code,
                        **({"value": value} if value is not None else {}),
                        **({"dev": dev} if dev and dev != d["id"] else {}), **extra})
    if "power" in ctl:                              # On / Off: the power switch itself (WoL on an LG), picked by hand
        add("power", "Power", "power", "toggle")
        add("on", "On", "power", "on", off=True)
        add("off", "Off", "power", "off", off=True)
    if "mute" in ctl:
        add("mute", "Mute", "mute", "toggle")
    for k in tv.remote(d, core.DEVICES):
        add(k["slot"] or str(k["code"]).removeprefix("ir_"), k["label"], k["code"], k.get("value"), k["dev"])
    for code, extra in (("input", {}), ("app", {"off": True})):
        for v in (ctl.get(code) or {}).get("range") or []:
            if isinstance(v, str) and 0 < len(v) <= 32 and not any(ch in v for ch in "\"\\$"):
                add(_rm_vid(code, v), v, code, v, **extra)
    return out


@core.app.get("/api/panels/remote-keys/{dev}")
def remote_keys(dev: str):
    d = core.DEVICES.get(dev)
    if not d:
        raise HTTPException(404, "unknown device")
    tv = core.use("tv")                             # None when the TV plug-in is off: a TV gives its IR keys then
    keys = _tv_keys(d, tv) if d.get("category") == "tv" and getattr(tv, "remote", None) else _ir_keys(d)
    return {"keys": keys, "groups": list(_RM_GROUPS) + ["other"]}


_rm_stable_ids([w for lay in _layouts.values() if isinstance(lay, dict) for w in lay.get("widgets") or []])   # saved before
