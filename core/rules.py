# The core: bindings and the rules surface: list, enable, delete, run.
# A part of app.py, run by it in its own namespace in the order of app.CORE_PARTS: the names of the
# other parts and the imports of app.py are at hand here as they were in one file.

# ---------------------------------------------------------------------------
# Bindings CRUD
# ---------------------------------------------------------------------------
class BindingBody(Body):
    model_config = ConfigDict(extra="allow")   # fields of plug-in actions (BINDING_ACTIONS)
    target: str
    code: Optional[str] = None  # target code
    action: str  # on | off | toggle | bright_up | bright_down
    threshold: Optional[float] = None   # numeric-sensor gestures (below/above)
    hyst: float = 0                     # hysteresis band for numeric thresholds
    conditions: Optional[list] = None   # AND guards {device,code,op,value} checked at fire
    for_sec: Optional[int] = None       # action duration: revert after N s (on<->off)
    retrigger: Optional[str] = None     # restart | extend | ignore (default restart)
    time_window: Optional[dict] = None  # {from:'HH:MM', to:'HH:MM', days:[1..7]}
    end: Optional[dict] = None          # "when it ended": {action: on|off, delay_s: int}


# The natural end of a sensor trigger: the opposite edge of a yes/no sensor, or a numeric
# reading back past the margin. below_end / above_end are never storage keys.
END_EDGE = {"true": "false", "false": "true", "below": "below_end", "above": "above_end"}


def _end_entry(src: str, src_code: str, gesture: str, body) -> dict:
    """The checked "when it ended" part of a core rule as stored: {action, delay}."""
    e = body.end
    if not isinstance(e, dict):
        raise HTTPException(400, "end must be an object {action, delay_s}")
    if gesture not in END_EDGE:
        raise HTTPException(400, "only a sensor trigger (true, false, below, above) has an end")
    sctl = ((DEVICES.get(src) or {}).get("_ctl") or {}).get(src_code) or {}
    if sctl.get("kind") != "sensor":
        raise HTTPException(400, "an end needs the source channel to be a sensor")
    if (sctl.get("vtype") == "bool") != (gesture in ("true", "false")):
        raise HTTPException(400, "true/false is the end of a yes/no sensor, below/above of a numeric one")
    if body.action not in ("on", "off"):
        raise HTTPException(400, "an end needs the action to be on or off")
    if body.for_sec is not None:
        raise HTTPException(400, "a rule has either a duration or an end, not both")
    if e.get("action") not in ("on", "off"):
        raise HTTPException(400, "end.action must be on|off")
    d = e.get("delay_s", 0)
    if isinstance(d, bool) or not isinstance(d, (int, float)) or not math.isfinite(d) or not 0 <= d <= _MAX_DELAY:
        raise HTTPException(400, f"end.delay_s must be 0 .. {_MAX_DELAY} s")
    return {"action": e["action"], "delay": int(round(d))}


def _store_binding(src: str, src_code: str, gesture: str, body, entry: dict):
    """What every binding shares, core action or plug-in action: conditions, time window,
    threshold, then the save. A rule with an end owns the slot of its end edge: the two
    halves never both fire on one edge."""
    # common to every action kind: conditions, time window, sensor threshold
    if body.conditions:
        for c in body.conditions:
            if not isinstance(c, dict):
                raise HTTPException(400, "a condition must be an object {device, code, op, value}")
            op = c.get("op")
            if not (c.get("device") and c.get("code") and op):
                raise HTTPException(400, "each condition needs device, code and op")
            # on/off read truthiness; every other operator needs something to
            # compare against, and an empty value box arrives here as null
            if op not in ("on", "off") and c.get("value") in (None, ""):
                raise HTTPException(400, f"condition '{op}' needs a value")
        entry["conditions"] = body.conditions
    tw = _norm_time_window(body.time_window)
    if tw is not None:
        entry["time_window"] = tw
    if gesture in ("below", "above"):                       # numeric-sensor threshold trigger
        if body.threshold is None or not math.isfinite(body.threshold):
            raise HTTPException(400, "below/above gesture needs a threshold (a finite number)")
        if not (body.hyst or 0) >= 0 or not math.isfinite(body.hyst or 0):   # negative/NaN refires
            raise HTTPException(400, "hyst must be a finite number, 0 or more")
        entry["threshold"] = body.threshold
        entry["hyst"] = body.hyst or 0
        _sensor_arm.pop(f"{src}/{src_code}/{gesture}", None)  # re-seed arm on threshold change
    rid = f"b|{src}|{src_code}|{gesture}"
    with _bindings_lock:
        slots = _bindings.get(src, {}).get(src_code, {}) or {}
        opp = END_EDGE.get(gesture) if gesture in ("true", "false") else None
        if opp and entry.get("end") and opp in slots:
            raise HTTPException(409, f"a rule for the end of this trigger already exists (b|{src}|{src_code}|{opp}); merge or delete it first")
        if opp and isinstance((slots.get(opp) or {}).get("end"), dict):
            raise HTTPException(409, f"the slot is the end of rule b|{src}|{src_code}|{opp}; edit or split that rule")
        prev_end = (slots.get(gesture) or {}).get("end")
        _bindings.setdefault(src, {}).setdefault(src_code, {})[gesture] = entry
        _save_settings()
    if prev_end and prev_end != entry.get("end"):
        _cancel_deferred(f"end|{rid}")               # a changed or removed end: its waiting shot is stale
    return {"ok": True}


@use_route
@app.put("/api/bindings/{src}/{src_code}/{gesture}")
def put_binding(src: str, src_code: str, gesture: str, body: BindingBody, request: Request):
    for part, what in ((src, "source"), (src_code, "code"), (gesture, "gesture")):
        _check_topic_name(part, what)          # | would break the rule id b|src|code|gesture
    if src not in DEVICES:
        raise HTTPException(404, "unknown src device")
    _rule_guard(f"b|{src}|{src_code}|{gesture}", request)      # overwriting such a rule = deleting it
    if body.action in BINDING_ACTIONS:              # a plug-in's action checks its own fields
        if BINDING_ACTIONS[body.action].get("house_token_only"):
            _house_token_only(request)
        if body.end is not None:
            raise HTTPException(400, "a plug-in's action has no end")
        entry = BINDING_ACTIONS[body.action]["validate"](body.model_dump())
        if not (isinstance(entry, dict) and entry.get("action") == body.action and isinstance(entry.get("target"), str)):
            raise HTTPException(502, f"plug-in action {body.action}: validate() must return {{action, target, ...}}")
        try:       # stored before the save: a value JSON cannot hold would fail every later save
            json.dumps(entry, allow_nan=False)
        except (TypeError, ValueError):
            raise HTTPException(502, f"plug-in action {body.action}: validate() returned a value that is not JSON")
        return _store_binding(src, src_code, gesture, body, entry)
    if body.target not in DEVICES:
        raise HTTPException(400, "unknown target device")
    if body.action not in ("on", "off", "toggle", "bright_up", "bright_down", "press"):
        raise HTTPException(400, "action must be on|off|toggle|bright_up|bright_down|press")
    if not body.code:
        raise HTTPException(400, "target code required for device action")
    tcfg = DEVICES[body.target]
    tctl = tcfg["_ctl"].get(body.code)
    if not tctl:
        raise HTTPException(400, f"target has no code '{body.code}'")
    if tctl.get("ro") or tctl.get("kind") in ("sensor", "sensor_text", "trigger", "trigger_text"):
        raise HTTPException(400, f"target code '{body.code}' is read-only: a rule cannot set it")
    if body.action.startswith("bright_") and tctl.get("kind") != "bright":
        raise HTTPException(400, "bright_* action needs a bright target code")
    if (body.action == "press") != (tctl.get("kind") in CONTROL_KINDS):
        raise HTTPException(400, "press is the one action of a stateless channel, and only of it")
    entry = {"target": body.target, "code": body.code, "action": body.action}
    if body.for_sec is not None:
        if body.action not in ("on", "off"):
            raise HTTPException(400, "for-duration only applies to on/off actions")
        if body.for_sec <= 0 or body.for_sec > _MAX_DELAY:
            raise HTTPException(400, f"for-duration must be 1 s .. {_MAX_DELAY // 86400} days")
        entry["for"] = int(body.for_sec)
        pol = (body.retrigger or "restart").lower()
        if pol not in ("restart", "extend", "ignore"):
            raise HTTPException(400, "retrigger must be restart|extend|ignore")
        entry["retrigger"] = pol
    if body.end is not None:
        entry["end"] = _end_entry(src, src_code, gesture, body)
    return _store_binding(src, src_code, gesture, body, entry)



# ---------------------------------------------------------------------------
# Unified automation rules -- one read/manage surface over bindings + autos, each with a
# stable reversible id (b|<src>|<code>|<gesture>, a|<dev>/<code>|sched|<action>, a|<dev>/<code>|inch;
# docs/rules.md). Creation stays on PUT /api/bindings + POST /api/automation; this adds the list,
# the per-device index and uniform enable/disable/delete.
# ---------------------------------------------------------------------------
_WEEKDAYS_ALL = [1, 2, 3, 4, 5, 6, 7]
_DOW = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _dname(dev_id: str) -> str:
    return (DEVICES.get(dev_id, {}) or {}).get("name") or BY_ID_NAME.get(dev_id) or dev_id


def _gesture_label(gesture: str) -> str:
    return {"single": "press", "true": "triggered", "false": "cleared",
            "below": "below threshold", "above": "above threshold",
            "below_end": "back above threshold", "above_end": "back below threshold"}.get(
        gesture, gesture.replace("_", " "))


def _binding_rules():
    out = []
    with _bindings_lock:
        snap = {s: {c: dict(g) for c, g in cs.items()} for s, cs in _bindings.items()}
    for src, codes in snap.items():
        for scode, gestures in codes.items():
            for g, b in gestures.items():
                rid = f"b|{src}|{scode}|{g}"
                tgt = b.get("target")
                when = {"type": "button" if scode == "action" else "sensor",
                        "device": src, "device_name": _dname(src),
                        "code": scode, "gesture": g, "label": _gesture_label(g)}
                if "threshold" in b:
                    when["threshold"] = b["threshold"]
                    when["hyst"] = b.get("hyst", 0)
                if b.get("action") in BINDING_ACTIONS:      # a plug-in's action describes itself
                    try:
                        then = dict(BINDING_ACTIONS[b["action"]]["describe"](b))
                    except Exception as e:
                        log.warning(f"[plugins] describe of {b['action']} failed: {e}")
                        then = {"type": b["action"], "action": b["action"], "title": b["action"]}
                    title = f"{_dname(src)}: {_gesture_label(g)} -> {then.get('title', b['action'])}"
                elif b.get("action") not in _CORE_ACTIONS:
                    # a plug-in's action, but the plug-in is not loaded: keep it recognisable (and
                    # the dashboard keeps it out of the editor), never present it as a device rule
                    then = {"type": "plugin-absent", "action": b.get("action"), "device": tgt,
                            "device_name": tgt, "title": f"{b.get('action')} (plug-in not loaded)"}
                    title = f"{_dname(src)}: {_gesture_label(g)} -> {then['title']}"
                else:
                    then = {"type": "device", "device": tgt, "device_name": _dname(tgt),
                            "code": b.get("code", "state"), "action": b.get("action")}
                    fs = b.get("for")
                    if fs:
                        then["for"] = fs
                    title = (f"{_dname(src)}: {_gesture_label(g)} -> "
                             f"{_dname(tgt)} {b.get('action')}")
                    if fs:
                        title += f" for {fs}s"
                item = {
                    "id": rid, "kind": "binding", "enabled": _rule_enabled(rid),
                    "when": [when], "conditions": b.get("conditions") or [],
                    "then": [then],
                    "retrigger": b.get("retrigger"),
                    "time_window": b.get("time_window"),
                    "title": title,
                }
                e = b.get("end")
                if isinstance(e, dict) and g in END_EDGE and b.get("action") in _CORE_ACTIONS:
                    d = int(e.get("delay") or 0)
                    item["end"] = {"type": "device", "device": tgt, "device_name": _dname(tgt),
                                   "code": b.get("code", "state"), "action": e.get("action"),
                                   "delay": d, "gesture": END_EDGE[g]}
                    item["title"] += (f"; when it ended -> {_dname(tgt)} {e.get('action')}"
                                      + (f" after {d}s" if d else ""))
                out.append(item)
    _merge_pairs(snap, out)
    return out


def _is_pair(src: str, scode: str, gestures: dict) -> bool:
    """An old on rule and off rule of one yes/no sensor that one rule with an end does the
    same as: one target and channel, opposite on/off, no duration or end, the off rule with
    no conditions or time window (an end ignores them), both on or both off."""
    t, f = gestures.get("true"), gestures.get("false")
    if not (isinstance(t, dict) and isinstance(f, dict)):
        return False
    sctl = ((DEVICES.get(src) or {}).get("_ctl") or {}).get(scode) or {}
    if sctl.get("kind") != "sensor" or sctl.get("vtype") != "bool":
        return False
    if any(b.get("action") not in ("on", "off") or b.get("action") in BINDING_ACTIONS
           or b.get("for") or b.get("end") for b in (t, f)):
        return False
    if t.get("target") != f.get("target") or t.get("code") != f.get("code") or t["action"] == f["action"]:
        return False
    if not set(f) <= {"target", "code", "action"}:   # split rebuilds exactly these keys
        return False
    return _rule_enabled(f"b|{src}|{scode}|true") == _rule_enabled(f"b|{src}|{scode}|false")


def _merge_pairs(snap: dict, out: list):
    """Marks both rules of each detected pair with the id of the other (the Merge button)."""
    by_id = {r["id"]: r for r in out}
    for src, codes in snap.items():
        for scode, gestures in codes.items():
            if _is_pair(src, scode, gestures):
                a, b = f"b|{src}|{scode}|true", f"b|{src}|{scode}|false"
                if a in by_id and b in by_id:
                    by_id[a]["pair"], by_id[b]["pair"] = b, a


def _rule_for_edge(src: str, code: str, g_now: str, binds: Optional[dict] = None):
    """The rule a yes/no sensor's present state asks for: (record, delay, "start") when a rule
    starts on it, ({target, code, action}, delay, "end") when it is another rule's end, else
    None. binds: a snapshot of the bindings to read instead of the live ones."""
    if g_now not in ("true", "false"):
        return None
    if binds is None:
        with _bindings_lock:
            gs = {g: dict(b) for g, b in (_bindings.get(src, {}).get(code, {}) or {}).items()}
    else:
        gs = (binds.get(src) or {}).get(code) or {}
    if gs.get(g_now):
        return gs[g_now], 0, "start"
    o = gs.get(END_EDGE[g_now]) or {}
    e = o.get("end")
    if isinstance(e, dict):
        return {"target": o.get("target"), "code": o.get("code"), "action": e.get("action")}, int(e.get("delay") or 0), "end"
    return None


def _auto_rules():
    out = []
    with _autos_lock:
        snap = {k: dict(v) for k, v in _autos.items()}
    for key, a in snap.items():
        if "/" not in key:
            continue
        dev, code = key.split("/", 1)
        # one rule per schedule row (per time) -- discrete, individually managed
        for e in (a.get("schedule") or []):
            t = e.get("time")
            act = e.get("action", "on")
            days = e.get("days") or _WEEKDAYS_ALL
            rid = f"a|{key}|sched|{t}|{act}"
            dlabel = "" if len(days) == 7 else " (" + ",".join(
                _DOW[d - 1] for d in days) + ")"
            out.append({
                "id": rid, "kind": "schedule", "enabled": _rule_enabled(rid),
                "when": [{"type": "time", "times": [{"time": t, "days": days}],
                          "label": t + dlabel}],
                "conditions": [],
                "then": [{"type": "device", "device": dev, "device_name": _dname(dev),
                          "code": code, "action": act}],
                "title": f"{_dname(dev)}: {'on' if act == 'on' else 'off'} at {t}{dlabel}",
            })
        secs = _inching_sec(dev, code)
        if secs > 0:
            rid = f"a|{key}|inch"
            out.append({
                "id": rid, "kind": "inching", "enabled": _rule_enabled(rid),
                "when": [{"type": "state", "device": dev, "device_name": _dname(dev),
                          "code": code, "edge": "on", "label": "turned on"}],
                "conditions": [],
                "then": [{"type": "device", "device": dev, "device_name": _dname(dev),
                          "code": code, "action": "off", "after": secs}],
                "title": f"{_dname(dev)}: auto-off {secs}s after turning on",
            })
    return out


def _project_rules():
    return _binding_rules() + _auto_rules()


def _rule_roles_for_device(rule, dev_id) -> list:
    roles = []
    if any(w.get("device") == dev_id for w in rule["when"]):
        roles.append("trigger")
    if any(c.get("device") == dev_id for c in rule["conditions"]):
        roles.append("condition")
    if any(t.get("device") == dev_id for t in rule["then"]):
        roles.append("action")
    return roles


@app.get("/api/rules")
def get_rules():
    return _project_rules()


@app.get("/api/devices/{dev_id}/rules")
def get_device_rules(dev_id: str):
    """Reverse index: rules referencing this device, with the role(s) it plays."""
    out = []
    for r in _project_rules():
        roles = _rule_roles_for_device(r, dev_id)
        if roles:
            out.append(dict(r, roles=roles))   # the full rule: the dashboard titles it from when/then
    return out


class RuleIdBody(Body):
    id: str
    enabled: Optional[bool] = None


def _cancel_sched_retry(rid: str):
    """A schedule rule turned off or deleted takes its retry still waiting for the broker along
    (the retry of the same key with the other action belongs to another row and stays)."""
    parts = rid.split("|")
    if len(parts) < 4 or parts[0] != "a" or parts[2] != "sched":
        return
    tk = f"sched|{parts[1]}"
    with _pending_lock:
        spec = _pending.get(tk)
    if spec and bool(spec.get("value")) == (parts[-1] == "on"):
        _cancel_deferred(tk)


def _rule_guard(rid: str, request: Request):
    """A rule whose plug-in action is house_token_only is stored, run, switched and deleted by the
    dashboard's own token only (a phone with full access may not)."""
    parts = rid.split("|")
    if parts[0] == "b" and len(parts) == 4:
        b = (_bindings.get(parts[1], {}).get(parts[2], {}) or {}).get(parts[3]) or {}
        if BINDING_ACTIONS.get(b.get("action"), {}).get("house_token_only"):
            _house_token_only(request)


@use_route
@app.post("/api/rules/enable")
def rule_enable(body: RuleIdBody, request: Request):
    rid = body.id
    _rule_guard(rid, request)
    if rid not in {r["id"] for r in _project_rules()}:
        raise HTTPException(404, "no such rule")
    with _settings_lock:
        if body.enabled is False:
            _rules_disabled.add(rid)
        else:
            _rules_disabled.discard(rid)
        _save_settings()
    # disabling an inching rule should drop any armed timer immediately
    if rid.startswith("b|") and body.enabled is False:
        _cancel_deferred(f"for|{rid}")              # a disabled rule's pending revert does not land
        _cancel_deferred(f"end|{rid}")              # nor its waiting end
    if rid.startswith("a|") and rid.endswith("|inch") and body.enabled is False:
        _cancel_inching(rid.split("|", 1)[1].rsplit("|", 1)[0])
    if body.enabled is False:
        _cancel_sched_retry(rid)
    return {"ok": True, "enabled": rid not in _rules_disabled}


@use_route
@app.post("/api/rules/delete")
def rule_delete(body: RuleIdBody, request: Request):
    rid = body.id
    _rule_guard(rid, request)
    parts = rid.split("|")
    if parts[0] == "b" and len(parts) == 4:
        _, src, scode, g = parts
        with _bindings_lock:
            try:
                del _bindings[src][scode][g]
                if not _bindings[src][scode]:
                    del _bindings[src][scode]
                if not _bindings[src]:
                    del _bindings[src]
            except KeyError:
                raise HTTPException(404, "no such rule")
            _rules_disabled.discard(rid)
            _save_settings()
        _cancel_deferred(f"for|{rid}")              # its "for N min" revert goes with it
        _cancel_deferred(f"end|{rid}")              # and its waiting end
        return {"ok": True}
    if parts[0] == "a" and len(parts) >= 3:
        key = parts[1]
        with _autos_lock:
            a = _autos.get(key)
            if not a:
                raise HTTPException(404, "no such rule")
            if parts[2] == "sched":
                if len(parts) >= 5:                  # a|key|sched|<time>|<action>
                    t, act = parts[3], parts[4]
                    a["schedule"] = [e for e in (a.get("schedule") or [])
                                     if not (e.get("time") == t and e.get("action") == act)]
                else:                                 # legacy a|key|sched|<action>
                    act = parts[3] if len(parts) > 3 else None
                    a["schedule"] = [e for e in (a.get("schedule") or [])
                                     if e.get("action") != act]
            elif parts[2] == "inch":
                log.warning(f"[automation] {key}: auto-off {_inching_sec(*key.split('/', 1))}s removed by "
                            f"POST /api/rules/delete {rid} ({_who(request)})")
                a.pop("inching_sec", None)
                a.pop("inching_min", None)
                _cancel_inching(key)
            if not (a.get("schedule") or _inching_sec(*key.split("/", 1)) > 0):
                _autos.pop(key, None)
            _rules_disabled.discard(rid)
            _save_settings()
        _cancel_sched_retry(rid)
        return {"ok": True}
    raise HTTPException(400, "bad rule id")


def _bin_parts(rid: str):
    parts = rid.split("|")
    if len(parts) != 4 or parts[0] != "b":
        raise HTTPException(400, "bad rule id")
    return parts[1], parts[2], parts[3]


@use_route
@app.post("/api/rules/merge")
def rule_merge(body: RuleIdBody, request: Request):
    """An on rule and an off rule of one yes/no sensor become one rule with an end (only at
    the user's click; Split undoes it)."""
    src, scode, g = _bin_parts(body.id)
    if g not in ("true", "false"):
        raise HTTPException(400, "only the rules of a yes/no sensor merge")
    tid, fid = f"b|{src}|{scode}|true", f"b|{src}|{scode}|false"
    _rule_guard(tid, request)
    _rule_guard(fid, request)
    with _bindings_lock:
        gs = _bindings.get(src, {}).get(scode, {}) or {}
        if not _is_pair(src, scode, gs):
            raise HTTPException(409, "not a pair any more")
        gs["true"]["end"] = {"action": gs["false"]["action"], "delay": 0}
        del gs["false"]
        _rules_disabled.discard(fid)
        _save_settings()
    return {"ok": True, "id": tid}


@use_route
@app.post("/api/rules/split")
def rule_split(body: RuleIdBody, request: Request):
    """A rule with an end becomes the two rules it was: its end goes to a rule of its own on
    the opposite edge (a delay is lost)."""
    rid = body.id
    src, scode, g = _bin_parts(rid)
    _rule_guard(rid, request)
    with _bindings_lock:
        gs = _bindings.get(src, {}).get(scode, {}) or {}
        b = gs.get(g)
        if not b:
            raise HTTPException(404, "no such rule")
        e = b.get("end")
        if not isinstance(e, dict):
            raise HTTPException(400, "the rule has no end")
        if g not in ("true", "false"):
            raise HTTPException(400, "the end of a numeric trigger has no rule of its own to split into")
        og = END_EDGE[g]
        if og in gs:
            raise HTTPException(409, f"b|{src}|{scode}|{og} exists already")
        gs[og] = {"target": b.get("target"), "code": b.get("code"), "action": e.get("action")}
        b.pop("end", None)
        new = f"b|{src}|{scode}|{og}"
        if rid in _rules_disabled:
            _rules_disabled.add(new)
        _save_settings()
    _cancel_deferred(f"end|{rid}")
    return {"ok": True, "ids": [rid, new]}


async def _run_then_action(then: dict):
    """Execute one projected `then` action (used by the manual rule-run test)."""
    dev = then.get("device")
    code = then.get("code") or "state"
    action = then.get("action")
    if dev not in DEVICES:
        raise HTTPException(404, f"unknown target device {dev}")
    if action == "toggle":
        cur = (_status_cache.get(dev) or {}).get("values", {}).get(code, False)
        await control(dev, ControlBody(code=code, value=not bool(cur)))
    elif action in ("on", "off"):
        await control(dev, ControlBody(code=code, value=(action == "on")))
    else:
        raise HTTPException(400, f"cannot run action '{action}'")
    return {"target": dev, "code": code, "action": action}


def _nothing_sent_why(b: dict) -> str:
    """Why a core rule's Run sent nothing: its target is gone, its channel missing, or a step on a non-dimmer."""
    tgt, code = b.get("target"), b.get("code")
    dev = DEVICES.get(tgt)
    if not dev:
        return f"{tgt} is gone"
    name = dev.get("name") or tgt
    ctl = (dev.get("_ctl") or {}).get(code)
    if not ctl:
        return f"{name} has no channel {code}"
    return f"{name} {code} is not a dimmer"


TEST_END_S = 5     # a test run of a rule with an end: its end follows this soon when nothing holds the start


def _test_end_after(src: str, scode: str, g: str, b: dict):
    """A test run of a rule with an end whose source is not in the start state now (nobody there): its end
    follows in TEST_END_S s, so the test leaves nothing on. A real start cancels it. -> the seconds, or None."""
    e = b.get("end")
    if g not in ("true", "false") or not isinstance(e, dict) or e.get("action") not in ("on", "off"):
        return None
    v = (_status_copy(src, {}).get("values") or {}).get(scode)
    if isinstance(v, bool) and v == (g == "true"):
        return None                                  # the start state holds: the real edge ends it
    _schedule_deferred(f"end|b|{src}|{scode}|{g}", TEST_END_S, b.get("target"), b.get("code"), e["action"] == "on", "end")
    return TEST_END_S


@use_route
@app.post("/api/rules/run")
async def rule_run(body: RuleIdBody, request: Request):
    """Manually fire a rule's action(s) to test the wiring -- ignores the rule's
    enabled flag, time window and conditions. A rule with an end runs its start; its end follows in
    TEST_END_S s when the source is not in the start state now (end_in in the answer)."""
    rid = body.id
    parts = rid.split("|")
    if parts[0] == "b" and len(parts) == 4:
        _, src, scode, g = parts
        b = (_bindings.get(src, {}).get(scode, {}) or {}).get(g)
        if not b:
            raise HTTPException(404, "no such rule")
        if b.get("action") not in BINDING_ACTIONS and b.get("action") not in _CORE_ACTIONS:
            raise HTTPException(409, f"{b.get('action')}: its plug-in is not loaded")
        _rule_guard(rid, request)
        if b.get("action") not in BINDING_ACTIONS:
            _need_broker()                               # a plug-in action may not need the broker at all
        try:
            res = await run_in_threadpool(_execute_binding, src, scode, g, True)
        except HTTPException:
            raise
        except Exception as e:
            if b.get("action") in BINDING_ACTIONS:
                raise HTTPException(502, f"{b['action']}: {e}")
            raise
        if res is None:
            raise HTTPException(409, f"{_nothing_sent_why(b)}: nothing was sent (relink or edit the rule)")
        if isinstance(res, dict) and res.get("error"):
            who = BY_ID_NAME.get(res.get("target"), res.get("target") or b.get("action"))
            if res["error"] == "offline":
                raise HTTPException(409, f"{who} is {res.get('why') or 'offline'}: nothing was sent")
            raise HTTPException(502, f"{who}: {res['error']}")
        end_in = _test_end_after(src, scode, g, b)
        return {"ok": True, **(res if isinstance(res, dict) else {}), **({"end_in": end_in} if end_in else {})}
    if parts[0] == "a" and len(parts) >= 3:
        _need_broker()
        rule = next((r for r in _project_rules() if r["id"] == rid), None)
        if not rule:
            raise HTTPException(404, "no such rule")
        results = [await _run_then_action(t) for t in rule.get("then", [])]
        return {"ok": True, "results": results}
    raise HTTPException(400, "bad rule id")
