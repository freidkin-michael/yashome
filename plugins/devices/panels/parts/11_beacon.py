# ---------------------------------------------------------------- the house's BLE beacon, sent by a panel
# A panel sends the family plug-in's iBeacon (its UUID) with major PANEL_MAJOR and a minor of its own (its layout's
# beacon_id, made once): a family phone that hears it louder than the other beacons is in the panel's room.
# An Android tablet advertises it (the heartbeat answer says what), an ESP screen gets it in its next firmware.
PANEL_MAJOR = 0x5950
_BEACON_STATE = re.compile(r"(on|off|no_bt|bt_off|no_perm|unsupported|failed(:-?\d{1,4})?)")
_BEACON_MAC = re.compile(r"[0-9A-F]{2}(:[0-9A-F]{2}){5}")
_beacon_macs: dict = {}        # ESP panel -> the BLE address it says it sends from (panel/<name>/beacon/mac, retained)


def _beacon_mode(lay) -> Optional[str]:
    """"on": the panel sends the beacon unless turned off; "opt": only when turned on; None: it has no Bluetooth."""
    hw = (lay or {}).get("hw", "waveshare7")
    if hw == "android":
        return "on"
    return (_HW.get(hw) or {}).get("ble")


def _beacon_on(lay) -> bool:
    mode = _beacon_mode(lay)
    v = (lay or {}).get("beacon")
    return mode is not None and (v if isinstance(v, bool) else mode == "on")


def _beacon_uuid() -> Optional[str]:
    get = getattr(core.use("family"), "beacon_uuid", None)
    return get() if get else None


def _beacon_fw(name: str, lay: dict) -> Optional[dict]:
    """{"uuid", "major", "minor"} the panel sends, or None (off, no Bluetooth, no family plug-in). The minor is made
    once, the lowest one no other panel has; it is saved with the layout when lay is the stored one."""
    if not _beacon_on(lay):
        return None
    uuid = _beacon_uuid()
    if not uuid:
        return None
    with _lock:
        if not isinstance(lay.get("beacon_id"), int):
            taken = {p.get("beacon_id") for p in _layouts.values()}
            lay["beacon_id"] = next(i for i in range(1, 65536) if i not in taken)
            if _layouts.get(name) is lay:
                _save_layouts()
        return {"uuid": uuid, "major": PANEL_MAJOR, "minor": lay["beacon_id"]}


def _beacon_view(name: str, lay: dict, caps: dict) -> dict:
    """The card's line: can it, is it on, and what the panel says (a tablet's state; an ESP screen's address)."""
    st = (caps or {}).get("beacon")
    st = st if isinstance(st, str) and _BEACON_STATE.fullmatch(st) else None
    if lay.get("hw") != "android":
        st = "on" if _beacon_macs.get(name) else None
    return {"able": _beacon_mode(lay) is not None, "on": _beacon_on(lay), "minor": lay.get("beacon_id"),
            "state": st, "mac": _beacon_macs.get(name) if lay.get("hw") != "android" else None}


def _beacon_mac_msg(name: str, payload: bytes):
    """panel/<name>/beacon/mac from an ESP screen's firmware; empty = it sends no more."""
    mac = (payload or b"").decode("utf-8", "replace").strip().upper()
    with _lock:
        if name in _layouts and _BEACON_MAC.fullmatch(mac):
            _beacon_macs[name] = mac
        else:
            _beacon_macs.pop(name, None)


core.MQTT_SUBSCRIPTIONS.append(f"{NS}/+/beacon/mac")


def beacon_rooms() -> dict:
    """For the family plug-in (core.use("panels")): the panels whose beacon is on and that hang in a room,
    {"major", "ids": {minor: entry}, "macs": {MAC: entry}}, entry {"panel", "room_id", "room"}. No room: not there."""
    rooms = {r.get("id"): r for r in core.get_rooms() if isinstance(r, dict) and r.get("id")}
    ids, macs = {}, {}
    with _lock:
        for n, p in _layouts.items():
            r = rooms.get(p.get("room"))
            if r is None or not _beacon_on(p) or not isinstance(p.get("beacon_id"), int):
                continue
            e = {"panel": n, "room_id": r["id"], "room": r.get("name") or r["id"]}
            ids[p["beacon_id"]] = e
            if p.get("hw") != "android" and _beacon_macs.get(n):
                macs[_beacon_macs[n]] = e
    return {"major": PANEL_MAJOR, "ids": ids, "macs": macs}


class BeaconOnBody(core.Body):
    on: StrictBool


@core.app.put("/api/panels/{name}/beacon")
@_locked
def set_beacon(name: str, body: BeaconOnBody):
    """"Send the house's beacon" of a panel (its card): a tablet takes it with its next heartbeat, an ESP screen with
    its next Build. 400 for a board without Bluetooth."""
    p = _need(name)
    if _beacon_mode(p) is None:
        raise HTTPException(400, "this panel's board has no Bluetooth for the house's beacon")
    p["beacon"] = body.on
    _save_layouts()
    return {"ok": True, "panel": name, "beacon": body.on}
