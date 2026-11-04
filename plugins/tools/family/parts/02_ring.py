# Phones without Firebase: the app's service keeps /api/family/live open; uid -> {websocket: its loop}
_live: dict = {}
_live_lock = threading.Lock()
_acks: dict = {}               # uid -> ms of the last ack over the live link (memory only: no disk write per ring)
_rule_rings: dict = {}         # uid -> when a rule last rang it


def _send_live(uid: str, msg: dict) -> bool:
    """msg down every live socket of this phone (from a worker thread, never the event loop's)."""
    with _live_lock:
        socks = list(_live.get(uid, {}).items())
    sent = False
    for ws, loop in socks:
        fut = asyncio.run_coroutine_threadsafe(ws.send_json(msg), loop)
        try:
            fut.result(timeout=5)
            sent = True
        except Exception as e:                              # noqa: BLE001 - a dead socket: the others may work
            fut.cancel()
            with _live_lock:
                _live.get(uid, {}).pop(ws, None)
            asyncio.run_coroutine_threadsafe(ws.close(code=1011), loop)
            core.log.info(f"[family] live {uid}: not sent, socket dropped: {e!r}")
    return sent


def _close_live(uid: str):
    """A revoked or re-paired phone's open sockets close (the old token is dead)."""
    with _live_lock:
        socks = list(_live.pop(uid, {}).items())
    for ws, loop in socks:
        asyncio.run_coroutine_threadsafe(ws.close(code=4401), loop)


def _ring(uid: str, secs: int = 60, cmd: str = "ring") -> dict:
    """A ring (or stop) down every way this house has: the live socket and, with Firebase, a push."""
    if uid not in _load():
        raise HTTPException(404, "unknown phone")
    secs = max(RING_MIN_S, min(RING_MAX_S, int(secs)))
    via, err = [], None
    msg = {"cmd": cmd, "secs": secs} if cmd == "ring" else {"cmd": cmd}
    if _send_live(uid, msg):
        via.append("live")
    if CLOUD:
        try:
            _bridge("POST", "/" + cmd, {"uid": uid, "secs": secs})
            via.append("push")
        except HTTPException as e:
            err = e.detail
    if not via:
        raise HTTPException(409, err or "the phone is not connected: without Firebase the app reaches the "
                                        "house only on its network (or a VPN)")
    return {"ok": True, "via": via}


def _ack(uid: str):
    _acks[uid] = int(time.time() * 1000)


@core.app.post("/api/family/ring")
async def family_ring(body: NameBody, request: Request):
    _dashboard_only(request)
    return await run_in_threadpool(_ring, _name(body.name), body.secs)


@core.app.post("/api/family/stop")
async def family_stop(body: NameBody, request: Request):
    _dashboard_only(request)
    return await run_in_threadpool(_ring, _name(body.name), body.secs, "stop")


@core.app.websocket("/api/family/live")
async def family_live(websocket: WebSocket):
    """The phone's own channel: rings and stops come down, {"ack": 1} goes up. Its token (a header) is
    checked again every LIVE_CHECK_S: revoked or re-paired, the socket closes."""
    tok = _token_of(websocket.headers)
    uid = _uid_of(tok) if core.same_origin(websocket.headers) else None
    if uid is None:
        if _cache["bad"] and core.same_origin(websocket.headers):
            await websocket.accept()                # the phone list is unreadable: try later, not "revoked"
            await websocket.close(code=1011)
        else:
            await websocket.close(code=4401)
        return
    await websocket.accept()
    lan = _is_home_addr(websocket.client.host if websocket.client else "")
    if lan and uid not in _away_since:
        _lan_seen[uid] = time.time()
    _widget_sent.pop(uid, None)                                 # the widgets get the whole state at the next tick
    with _live_lock:
        socks = _live.setdefault(uid, {})
        while len(socks) >= LIVE_MAX:                           # the oldest goes: a phone needs one, a reconnect two
            old = next(iter(socks))
            socks.pop(old)
            asyncio.ensure_future(old.close(code=1000))
        socks[websocket] = asyncio.get_running_loop()
    code = 1011                                                 # 4401 only for a dead token: the app stops then
    try:
        while True:
            try:
                frame = await asyncio.wait_for(websocket.receive(), LIVE_CHECK_S)
            except asyncio.TimeoutError:
                frame = None
            if lan and uid not in _away_since:                  # a newer away report is not undone by the socket
                _lan_seen[uid] = time.time()
            if frame is not None and frame["type"] == "websocket.disconnect":
                raise WebSocketDisconnect(frame.get("code", 1000))
            msg = _frame_json(frame)
            if _uid_of(tok) != uid:
                code = 1011 if _cache["bad"] else 4401      # a broken file is not a revoke
                break
            if isinstance(msg, dict) and ("gw" in msg or "v" in msg):
                _note_report(uid, msg)
            elif isinstance(msg, dict) and msg.get("ack"):
                _ack(uid)
            elif isinstance(msg, dict) and "err" in msg:          # the phone got it but could not ring
                core.log.warning(f"[family] {uid}: ring not started on the phone: {str(msg['err'])[:80]}")
            elif frame is None:
                await websocket.send_json({"cmd": "ping"})
    except WebSocketDisconnect:
        code = None
    except (RuntimeError, ValueError, KeyError):
        pass
    finally:
        if lan and uid not in _away_since:
            _lan_seen[uid] = time.time()
        with _live_lock:
            socks = _live.get(uid, {})
            socks.pop(websocket, None)
            if not socks:
                _live.pop(uid, None)
        if code is not None:
            try:
                await websocket.close(code=code)
            except RuntimeError:
                pass


def _frame_json(frame):
    """A text frame's JSON object; a binary frame or anything else is ignored (None)."""
    try:
        return json.loads(frame["text"]) if frame and frame.get("text") else None
    except ValueError:
        return None


def _ring_validate(body: dict) -> dict:
    uid = _name(str(body.get("target") or ""))
    if uid not in _load():
        raise HTTPException(400, "unknown phone")
    try:
        secs = int(body.get("secs", 60))
    except (TypeError, ValueError):
        raise HTTPException(400, "secs: a number")
    cmd = "stop" if body.get("cmd") == "stop" else "ring"
    return {"action": "ring", "target": uid, "cmd": cmd, "secs": max(RING_MIN_S, min(RING_MAX_S, secs))}


def _ring_rule(b: dict) -> dict:
    """A rule's ring: at most one per RULE_RING_GAP_S and phone, so a flapping rule cannot restart it."""
    uid, cmd = b["target"], b.get("cmd", "ring")
    held = cmd == "ring" and not b.get("_forced")          # Run in the rule list is never held back
    if held:
        with _lock:                                         # two triggers at once: one rings
            before = _rule_rings.get(uid, 0)
            if time.time() - before < RULE_RING_GAP_S:
                return {"action": "ring", "skipped": "rang less than a minute ago"}
            _rule_rings[uid] = time.time()
    try:
        res = _ring(uid, b.get("secs", 60), cmd)
    except Exception:
        if held:
            if before:                                      # it did not go out: the minute is not used
                _rule_rings[uid] = before
            else:
                _rule_rings.pop(uid, None)
        raise
    return {**res, "action": "ring"}


core.BINDING_ACTIONS["ring"] = {
    "validate": _ring_validate,
    "run": _ring_rule,
    "house_token_only": True,                  # a phone, even with full access, rings no other phone
    "describe": lambda b: {"type": "family-ring", "action": "ring", "target": b.get("target"), "secs": b.get("secs", 60),
                           "cmd": b.get("cmd", "ring"), "name": _load().get(b.get("target"), {}).get("name", b.get("target")),
                           "title": f"{b.get('cmd', 'ring')} {b.get('target')}"},
}


