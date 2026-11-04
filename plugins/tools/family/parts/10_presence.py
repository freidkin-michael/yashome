def _person_id(uid: str) -> str:
    return "person_" + uid


def _member_of(data: dict, dev: str):
    """The record of the member a person device stands for, or None."""
    rec = data.get(dev[len("person_"):]) if dev.startswith("person_") else None
    return rec if isinstance(rec, dict) else None


def _presence_tick(now: float):
    """Register a device per paired phone (drop the revoked), publish home / not home and the event."""
    data = _load()
    paired = {u: d for u, d in data.items() if d.get("sha256") and d.get("claimed") is not False}
    for uid, d in paired.items():
        dev = _person_id(uid)
        if dev not in core.DEVICES:
            try:
                core.register_device({"id": dev, "name": str(d.get("name") or uid), "transport": "family",
                                      "category": "indicator", "virtual": "person", "controls": [
                                          {"kind": "sensor", "code": "home", "label": "At home", "ro": True,
                                           "vtype": "bool"},
                                          {"kind": "trigger_text", "code": "event", "label": "Event", "ro": True,
                                           "values": ["arrival", "departure"]}]})
            except ValueError as e:
                core.log.warning(f"[family] presence device {dev}: {e}")
                continue
            _person_devs.add(dev)
        nh = _net_home.get(uid)
        if nh and nh[0] and now - nh[1] < NET_HOME_MAX_S:
            _lan_seen[uid] = now                               # the last report said home and nothing has said otherwise
        src = d.get("presence")                               # its presence device (Family page), when it has one
        if src and core.status_copy(src, {}).get("values", {}).get("home") is True:
            _lan_seen[uid] = now
        home = now - _lan_seen.get(uid, 0) < PRESENCE_GRACE_S
        prev = _person_state.get(uid)
        if home == prev or (prev is None and not home and now - _started < PRESENCE_GRACE_S):
            continue                  # unchanged, or just started and the phone has not reconnected yet
        _person_state[uid] = home
        st = core.status_copy(dev, {"online": False, "values": {}, "raw": {}})
        st["values"], st["online"] = {**st.get("values", {}), "home": home}, True
        text = "arrival" if home else "departure"
        if prev is not None:
            st.update(last_event_ts=now, last_event={"code": "event", "value": text})
        core.store_status(dev, st)
        core.fire_sensor_triggers(dev, core.DEVICES[dev], {"home": home})
        if prev is not None:
            with core.events_lock:
                core.events[dev].append({"ts": now, "code": "event", "value": text, "t": int(now)})
            core.bg.submit(core.safe_execute_binding, dev, "event", text)
    _presence_forget(keep=set(paired))


def _presence_forget(keep=()):
    """Drop the person_<name> devices (and their state) of every phone not in keep."""
    for dev in [x for x in _person_devs if x[len("person_"):] not in keep]:
        uid = dev[len("person_"):]
        _person_devs.discard(dev)
        _person_state.pop(uid, None)
        _lan_seen.pop(uid, None)
        _away_since.pop(uid, None)
        core.remove_device(dev, "family")
    gone = [u for u in _net_home if u not in keep]             # a phone paired again must not inherit the old "home"
    for u in gone:
        del _net_home[u]
        _away_since.pop(u, None)
        _reported.pop(u, None)
    if gone:
        _net_save()


def _presence_loop():
    while True:
        try:
            _presence_tick(time.time())
        except Exception as e:                                  # noqa: BLE001 - logged, the loop goes on
            core.log.warning(f"[family] presence: {type(e).__name__}: {e}")
        time.sleep(LIVE_CHECK_S)


core.STARTUP_TASKS.append(_presence_loop)


def _health():
    if not CLOUD:
        paired = [u for u, d in _load().items() if d.get("sha256") and d.get("claimed") is not False]
        on = sum(1 for u in paired if _live.get(u))
        return [core.health_row("family", "ok" if on or not paired else "warn", "Family phones",
                                "dashboard only (no Firebase): {0} of {1} connected",
                                "" if on or not paired else "A phone reaches the house only on its network or a VPN",
                                (on, len(paired)))]
    if not BRIDGE_KEY:
        return [core.health_row("family", "warn", "Family bridge", "FAMILY_BRIDGE_KEY is not set", "An update generates it", cmd="make update")]
    try:
        _bridge("GET", "/health", timeout=4)
    except HTTPException as e:
        return [core.health_row("family", "bad", "Family bridge", "{0}",
                                "Is the family-bridge container running?", (e.detail,), cmd="docker compose logs family-bridge")]
    return [core.health_row("family", "ok", "Family bridge")]


core.HEALTH_CHECKS.append(_health)
_own_name = core.own_names(lambda: {u: dict(d) if isinstance(d, dict) else d for u, d in _load().items()}, _member_of, _save, _lock)   # one name: the member's


