class ReportBody(core.Body):
    gw: str = Field("", max_length=64)
    ssid: str = Field("", max_length=64)
    wifi_ip: str = Field("", max_length=64)
    ssid_known: bool = True          # False: the app may not read the Wi-Fi name (no location access): the name is not asked of it
    v: int = Field(0, ge=0, le=10 ** 9)


@core.app.post("/api/family/me/report")
def family_me_report(body: ReportBody, request: Request):
    """What the app says about itself when its network changes (and at its start): the Wi-Fi gateway and address, the network's name and
    its version. Home or away is decided from it and stays decided until the next report."""
    uid = _caller(request)
    if uid is None:
        raise HTTPException(404, "not a family phone")
    _note_report(uid, body.model_dump())
    return {"ok": True}


class NoteBody(core.Body):
    text: str = Field(..., min_length=1, max_length=200)


NOTE_MAX, NOTE_WINDOW_S = 20, 3600      # notes one phone may log per window
_notes: dict = {}                       # uid -> times of its notes in the window


@core.use_route
@core.app.post("/api/family/me/note")
def family_me_note(body: NoteBody, request: Request):
    """TEMPORARY (the app's rotation guard): one line from a full-access phone into the house log, NOTE_MAX an hour."""
    uid = _caller(request)
    if uid is None:
        raise HTTPException(404, "not a family phone")
    now = time.time()
    with _lock:
        seen = [t for t in _notes.get(uid, []) if now - t < NOTE_WINDOW_S]
        if len(seen) >= NOTE_MAX:
            raise HTTPException(429, "too many notes: try later")
        _notes[uid] = seen + [now]
    text = "".join(ch if ch.isprintable() else " " for ch in body.text)
    core.log.info(f"[family] note {uid}: {text}")
    return {"ok": True}


class LogBody(core.Body):
    text: str = Field(..., min_length=1, max_length=262144)


LOG_KEEP, LOG_MAX_BYTES = 5, 256 * 1024     # logs kept per phone, bytes per log
LOG_SENDS, LOG_WINDOW_S = 12, 3600          # uploads one phone may make per window
_log_sends: dict = {}                       # uid -> times of its uploads in the window
_LOG_NAME = re.compile(r"^\d{13}\.txt$")    # <epoch ms>.txt


def _logs_root() -> pathlib.Path:
    return core.plugin_state("family") / "logs"


def _logs_of(uid: str) -> list:
    """The phone's stored logs, newest first: [{"name", "t" (ms), "size"}]."""
    d = _logs_root() / uid
    names = sorted((f.name for f in d.glob("*.txt") if _LOG_NAME.match(f.name)), reverse=True) if d.is_dir() else []
    return [{"name": n, "t": int(n[:-4]), "size": (d / n).stat().st_size} for n in names]


@core.app.post("/api/family/me/log")
def family_me_log(body: LogBody, request: Request):
    """The app's "Send log": its debug log as plain text, the last LOG_KEEP per phone (plugin-state/family/logs/<uid>/)."""
    uid = _caller(request)
    if uid is None:
        raise HTTPException(404, "not a family phone")
    now = time.time()
    with _lock:
        seen = [t for t in _log_sends.get(uid, []) if now - t < LOG_WINDOW_S]
        if len(seen) >= LOG_SENDS:
            raise HTTPException(429, "too many logs: try later")
        _log_sends[uid] = seen + [now]
    text = "".join(ch if ch.isprintable() or ch in "\n\t" else " " for ch in body.text)
    data = text.encode("utf-8")[:LOG_MAX_BYTES].decode("utf-8", errors="ignore").encode("utf-8")
    d = _logs_root() / uid
    d.mkdir(parents=True, exist_ok=True)
    ms = int(now * 1000)
    while (d / f"{ms}.txt").exists():
        ms += 1
    tmp = d / f".{ms}.tmp"
    tmp.write_bytes(data)
    tmp.replace(d / f"{ms}.txt")
    for old in _logs_of(uid)[LOG_KEEP:]:
        (d / old["name"]).unlink(missing_ok=True)
    core.log.info(f"[family] log from {uid}: {len(data)} bytes")
    _log_came(uid)
    return {"ok": True, "name": f"{ms}.txt"}


@core.app.get("/api/family/{uid}/logs")
def family_logs(uid: str, request: Request):
    _dashboard_only(request)
    return _logs_of(_name(uid))


@core.app.get("/api/family/{uid}/logs/{name}")
def family_log(uid: str, name: str, request: Request):
    _dashboard_only(request)
    f = _logs_root() / _name(uid) / name
    if not _LOG_NAME.match(name) or not f.is_file():
        raise HTTPException(404, "no such log")
    return {"name": name, "t": int(name[:-4]), "text": f.read_text(encoding="utf-8", errors="replace")}


