# ---- a tablet as a voice satellite (docs/voice.md) ----
# The voice plug-in commands a tablet on panel/<id>/voice/cmd {"t": "say/url"|"stop/command"|"volume/set"|"listen/command", "p": payload};
# the tablet holds a long-poll open (GET /api/panels/voice/next) and takes them from here; what the tablet reports (wake, player,
# listen, volume) goes out on the topics of an ESP satellite (<node>/wake, <node>/player/state, ...), so the voice plug-in sees one kind.
VOICE_TTL_S = 30                 # a command older than this is dropped: a chime that comes late is worse than none
VOICE_POLL_S = 25
_VQ: dict = {}                   # device id -> list of (time, command)
_VCOND = threading.Condition()
_VSEEN: dict = {}                # device id -> last long-poll time
_VSTATUS: dict = {}              # device id -> the status last published


def voice_node(devid: str) -> str:
    """The node name of a tablet satellite: the voice plug-in registers it under exactly this name."""
    return "panel-" + re.sub(r"[^a-z0-9_-]+", "-", devid.lower()).strip("-")


def _voice_cmd(parts, payload, retain) -> None:
    """The panel/ topics: panel/<id>/voice/cmd queues a command for that tablet, every other one is the ESP side's
    (the core hands a topic to the FIRST handler of a prefix, so this plug-in has exactly one for panel/)."""
    if not (len(parts) == 4 and parts[2:] == ["voice", "cmd"]):
        _esp._on_mqtt(parts, payload, retain)
        return
    if retain:
        return
    try:
        cmd = json.loads(payload)
        if not isinstance(cmd, dict) or not isinstance(cmd.get("t"), str):
            return
    except ValueError:
        return
    with _VCOND:
        q = _VQ.setdefault(parts[1], [])
        q.append((time.time(), {"t": cmd["t"], "p": str(cmd.get("p", ""))[:500]}))
        del q[:-20]
        _VCOND.notify_all()


core.MQTT_SUBSCRIPTIONS.append(f"{NS}/+/voice/cmd")
core.MQTT_HANDLERS.append(((NS,), _voice_cmd))


def _voice_publish(devid: str, sub: str, value: str, retain: bool = False) -> None:
    try:
        core.mqtt_pub(core.mqtt_client, f"{voice_node(devid)}/{sub}", value, retain)
    except Exception as e:                                   # noqa: BLE001  no broker: the tablet tries again with its next poll
        core.log.warning(f"[panels] voice event {devid}/{sub}: {e}")


def _voice_status(devid: str, online: bool) -> None:
    if _VSTATUS.get(devid) != online:
        _VSTATUS[devid] = online
        _voice_publish(devid, "status", "online" if online else "offline", True)


def _voice_watch() -> None:
    """A tablet that stopped polling is offline for the voice plug-in."""
    while True:
        time.sleep(10)
        for devid, seen in list(_VSEEN.items()):
            if _VSTATUS.get(devid) and time.time() - seen > VOICE_POLL_S + 15:
                _voice_status(devid, False)


threading.Thread(target=_voice_watch, daemon=True, name="panels-voice-watch").start()


def _voice_panel(request: Request, devid: str) -> None:
    """The house token, or the key of THAT panel; a bound panel only."""
    d = _pair_load(PAIR_DB, {}).get(devid)
    if not isinstance(d, dict) or d.get("status") != "bound":
        raise HTTPException(404, "unknown device")
    if not core.is_house_token(request.headers) and _device_of(_key_of(request))[0] != devid:
        raise HTTPException(403, "this key belongs to another panel")


@core.app.get("/api/panels/voice/next")
def voice_next(request: Request, id: str, wait: int = VOICE_POLL_S):
    """The tablet's long-poll: the commands the voice plug-in queued for it, or an empty list after `wait` seconds."""
    _voice_panel(request, id)
    _VSEEN[id] = time.time()
    _voice_status(id, True)
    end = time.time() + max(0, min(int(wait), VOICE_POLL_S))
    with _VCOND:
        while True:
            q = _VQ.get(id) or []
            now = time.time()
            q[:] = [(t, c) for t, c in q if now - t <= VOICE_TTL_S]
            if q or now >= end:
                _VQ[id] = []
                return {"cmds": [c for _t, c in q]}
            _VCOND.wait(min(1.0, end - now))


class VoiceEventBody(core.Body):
    id: str = Field(min_length=1, max_length=64)
    e: Literal["wake", "player", "listen", "volume"]
    v: str = Field(default="", max_length=40)


_VOICE_EVENTS = {"wake": "wake", "player": "player/state", "listen": "listen/state", "volume": "volume/state"}


@core.app.post("/api/panels/voice/event")
def voice_event(body: VoiceEventBody, request: Request):
    """What the tablet tells the voice plug-in: a wake word, the player state (playing / idle), listening ON / OFF, the volume."""
    _voice_panel(request, body.id)
    _VSEEN[body.id] = time.time()
    _voice_publish(body.id, _VOICE_EVENTS[body.e], body.v or ("wake" if body.e == "wake" else ""), body.e in ("listen", "volume"))
    return {"ok": True}


