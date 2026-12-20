# ---- the house's problems on an administrator's phone: the list behind its notices (the watchdog's issues) ----------
# What a check is about, as the list heads a problem that names no thing; the rest is the watchdog's own words.
PROBLEM_TITLES = {"gone": "Device offline", "radios": "Radio down", "rules": "A rule did not hold", "fresh": "No report",
                  "commands": "A command did not work", "refs": "Leftover data", "ghosts": "Leftover data", "presence": "Presence disagrees",
                  "on_long": "On too long"}
PROBLEM_TITLE = "House problem"
_LEVELS = ("alert", "retry", "warn", "info")
_SAFE_KEY = re.compile(r"[^A-Za-z0-9_.-]")


def _problem_words(parts, lang: str) -> str:
    """The watchdog's [[template, [args]] ...] in this language; an argument that is a known word (home, on) too, as on its card."""
    table, out = _ui._table(lang), []
    for p in parts or []:
        if not (isinstance(p, (list, tuple)) and p and isinstance(p[0], str)):
            continue
        args = [str(a) for a in (p[1] if len(p) > 1 and isinstance(p[1], (list, tuple)) else [])]
        args = [table.get(a, a) for a in args]
        out.append(re.sub(r"\{(\d+)\}", lambda m: args[int(m[1])] if int(m[1]) < len(args) else m[0], _ui.tr(p[0], lang)))
    return "".join(out)


def _room_name(did: str) -> str:
    return next((str(r.get("name") or r.get("id") or "") for r in core.get_rooms() if did in (r.get("devices") or [])), "")


def _problem_row(i: dict, solved: bool, lang: str) -> dict:
    did = str(i.get("device") or "")
    did = did if did in core.DEVICES else ""
    parts, room = i.get("parts") or [], _room_name(did) if did else ""
    if i.get("check") == "gone" and parts and parts[0][1:2] and parts[0][1]:
        name = str(parts[0][1][0])                                       # the thing as people name it: a tablet, not its microphone
    elif did:
        name = str(core.DEVICES[did].get("name") or did)
        name = f"{name} ({room})" if room and room.lower() not in name.lower() else name
    else:
        name = ""
    level = "ok" if solved else (i.get("level") if i.get("level") in _LEVELS else "warn")
    return {"key": str(i.get("key") or ""), "notice": str(i.get("notice") or ""), "check": str(i.get("check") or ""), "level": level,
            "resolved": solved, "since": int(i.get("since") or 0), "until": int(i["until"]) if solved and i.get("until") else None,
            "title": _ui.tr(PROBLEM_TITLES.get(i.get("check"), PROBLEM_TITLE), lang), "name": name,
            "text": _problem_words(parts, lang), "hint": _problem_words([i["hint"]], lang) if i.get("hint") else "", "device": did, "room": room}


def _problem_focus(key: str, rows: list) -> dict:
    """The problem a notice's key names: its own key (the watchdog's), a Zigbee device's or bridge's, a border router's radio;
    an open one before a solved one. A burst of lost devices (watchdog.gone) names none: open while any device is lost."""
    want, dev = "", ""
    if key.startswith("zigbee."):
        tail = key[len("zigbee."):]
        if tail == "bridge":
            want = "radio:zigbee"
        else:
            dev = next((d for d, x in core.DEVICES.items() if _SAFE_KEY.sub("_", str(x.get("ieee") or d))[:48] == tail), "")
    elif key.startswith("thread.") and key.endswith(".radio"):
        rid = key[len("thread."):-len(".radio")]
        want = next((r["key"] for r in rows if r["key"].startswith("radio:thread:") and _SAFE_KEY.sub("_", r["key"][13:])[:40] == rid), "")
    if key == "watchdog.gone":
        return {"notice": key, "problem": "", "device": "", "open": any(r["check"] == "gone" and not r["resolved"] for r in rows)}
    hit = next((r for r in rows if r["notice"] == key or (want and r["key"] == want) or (dev and r["device"] == dev)), None)
    if hit is None:
        return {"notice": key, "problem": "", "device": "", "open": False}
    return {"notice": key, "problem": hit["key"], "device": hit["device"], "open": not hit["resolved"]}


@core.app.get("/api/family/me/problems")
def family_me_problems(request: Request, key: str = ""):
    """The house's problems for an administrator's phone (the one its notices go to), in the house's language: the open ones and
    those solved in the last day; with ?key= (a notice's) also the problem it names (focus). Without the watchdog: none."""
    if not _is_admin(_caller(request)):
        raise HTTPException(403, "administrators' phones only")
    wd, got = core.use("watchdog"), None
    try:
        got = wd.problems() if wd is not None and callable(getattr(wd, "problems", None)) else None
    except Exception as e:                               # noqa: BLE001  its inside changed: the list is empty, the app still opens
        core.log.warning(f"[family] the watchdog's problems: {type(e).__name__}: {e}")
    got = got if isinstance(got, dict) else {}
    lang, key = core.house_lang(), key[:64]
    rows = [_problem_row(i, False, lang) for i in got.get("open") or []] + [_problem_row(i, True, lang) for i in got.get("resolved") or []]
    return {"count": sum(not r["resolved"] and r["level"] != "info" for r in rows), "problems": rows,
            "focus": _problem_focus(key, rows) if key else None}
