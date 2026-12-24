class ScreenItem(core.Body):
    dev: str = Field(max_length=64)
    code: str = Field(max_length=64)


class ScreenBody(core.Body):
    items: list[ScreenItem]
    rooms: list[str] | None = Field(default=None, max_length=100)   # the room tabs this phone shows; None = every room (not sent: kept)


def _screen_get(uid: str) -> dict:
    d = _load().get(uid)
    if d is None:
        raise HTTPException(404, "unknown phone")
    return {"uid": uid, "name": d.get("name", uid), "items": d.get("screen", []), "rooms": d.get("rooms")}


def _screen_put(uid: str, body: ScreenBody) -> dict:
    rights = _rights(uid)
    items = [i.model_dump() for i in body.items
             if i.dev in core.DEVICES and (rights is None or i.dev in rights)][:60]
    with _lock:
        data = dict(_load())
        if uid not in data:
            raise HTTPException(404, "unknown phone")
        entry = {**data[uid], "screen": items}
        if "rooms" in body.model_fields_set:
            known = {r["id"] for r in core.get_rooms()}
            entry["rooms"] = None if body.rooms is None else [r for r in dict.fromkeys(body.rooms) if r in known]
        data[uid] = entry
        _save(data)
    return {"uid": uid, "items": items, "rooms": entry.get("rooms")}


@core.app.get("/api/family/me")
async def family_me(request: Request):
    uid = _caller(request)
    if uid is None:
        raise HTTPException(404, "not a family phone")
    return {**_screen_get(uid), "admin": _is_admin(uid), "prefs": _prefs_of(_load().get(uid))}


@core.app.get("/api/family/me/ui")
def family_me_ui(request: Request, lang: str = ""):
    """The app's screen for this phone (its token): tabs, cards, items, in the app's language (_ui.py)."""
    uid = _caller(request)
    if uid is None:
        raise HTTPException(404, "not a family phone")
    s = _screen_get(uid)
    out = _ui.screen(_rights(uid), s.get("items") or [], lang, s.get("rooms"))
    if pages := _app_pages(request, lang):
        out["pages"] = pages
    return out


def _app_pages(request, lang: str) -> list:
    """The plug-in pages this phone may open in the app (core.app_pages), named in the app's language; none when
    Settings -> Family -> App has them off."""
    if _settings.get("app_pages", True) is False:
        return []
    lang = lang if re.fullmatch(r"[a-z]{2}", lang or "") else core.house_lang()
    lang = "he" if lang == "iw" else lang                       # Android's old name of Hebrew
    return [{**p, "label": _ui.tr(p["label"], lang)} for p in core.app_pages(request)]


@core.app.get("/api/family/me/app")
def family_me_app(request: Request):
    """The app the house has built: what "Check for an update" in the app's settings asks; the phone compares its own
    version and fetches /plugins/family/yash.apk (the same command an update from the dashboard sends)."""
    if _caller(request) is None:
        raise HTTPException(404, "not a family phone")
    meta = _apk_meta()
    if meta is None:
        raise HTTPException(404, "no app here yet")
    return {**_update_cmd(meta), "name": meta["name"]}


@core.app.put("/api/family/me/screen")
def family_me_screen(body: ScreenBody, request: Request):
    uid = _caller(request)
    if uid is None:
        raise HTTPException(404, "not a family phone")
    return _screen_put(uid, body)


@core.app.get("/api/family/me/screen/options")
def family_me_screen_options(request: Request, lang: str = ""):
    """What this phone may put on its own Home (its rights): the app's "+" (the dashboard's Family -> phone -> Screen has the same)."""
    uid = _caller(request)
    if uid is None:
        raise HTTPException(404, "not a family phone")
    return _ui.options(_rights(uid), lang or core.house_lang())


@core.app.get("/api/family/{uid}/screen")
async def family_screen_get(uid: str, request: Request):
    if _caller(request) not in (None, uid):
        raise HTTPException(403, "another person's screen")
    return _screen_get(_name(uid))


@core.app.put("/api/family/{uid}/screen")
def family_screen_put(uid: str, body: ScreenBody, request: Request):
    if _caller(request) not in (None, uid):
        raise HTTPException(403, "another person's screen")
    return _screen_put(_name(uid), body)


# ---- the phone's home-screen widgets: their channels' state reaches the phone as it changes ----
WIDGETS_MAX = 40
WIDGET_TICK_S = 2
_widget_sent: dict = {}        # uid -> the state last delivered (live or push)
_settings: dict = dict(core.cfg_section("family", {}))
core.SETTINGS_SECTIONS["family"] = lambda: _settings


class WidgetItem(core.Body):
    dev: str = Field(max_length=64)
    code: str = Field(max_length=64)


class WidgetsBody(core.Body):
    items: list[WidgetItem] = Field(max_length=WIDGETS_MAX)


def _visible(uid: str, items: list) -> list:
    """The widget channels this phone may see now (rights change, devices go)."""
    rights = _rights(uid)
    return [i for i in items if isinstance(i, dict) and i.get("dev") in core.DEVICES
            and (rights is None or i.get("dev") in rights)]


def default_server_url() -> str:
    return f"http://{_BIND}:{os.environ.get('DASHBOARD_PORT') or 8765}" if _BIND else ""


def server_url() -> str:
    """The address the phones reach this house at (it goes into every pairing QR): the one set on the Family page, else this house's
    own on its network (BIND_ADDRESS and the dashboard's port)."""
    return (_settings.get("server_url") or default_server_url()).rstrip("/")


class FamilySettings(core.Body):
    widget_push: Optional[bool] = None
    pretty_names: Optional[bool] = None         # the page shows a person's name capitalised, not the stored id
    call_answer: Optional[bool] = None          # after a call the page says calling / answered / no answer
    app_pages: Optional[bool] = None            # the app's menu lists the plug-in pages the phone may open
    server_url: Optional[str] = Field(default=None, max_length=200)      # "" = this house's own address on its network


def _settings_view() -> dict:
    return {"widget_push": bool(_settings.get("widget_push")), "pretty_names": _settings.get("pretty_names", True) is not False,
            "call_answer": _settings.get("call_answer", True) is not False,
            "app_pages": _settings.get("app_pages", True) is not False, "cloud": CLOUD, "server_url": _settings.get("server_url") or "",
            "server_url_default": default_server_url(), "server_url_warning": _server_url_warning()}


@core.app.get("/api/family/settings")
async def family_settings_get(request: Request):
    _dashboard_only(request)
    return _settings_view()


@core.app.put("/api/family/settings")
def family_settings_put(body: FamilySettings, request: Request):
    """widget_push: a data-less Firebase message may wake a phone's widgets (it then asks the house over HTTPS; nothing of the house
    goes through Google). Off by default. server_url: the address for the phones when it is not this house's own on its network
    (a name over https, a VPN address); "" = that one again. Each field given is set."""
    core.house_token_only(request)
    if body.server_url is not None:
        url = body.server_url.strip().rstrip("/")
        if url and not re.fullmatch(r"https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~/-]*)?", url):
            raise HTTPException(400, "the address: http(s)://host[:port]")
        if url:
            _settings["server_url"] = url
        else:
            _settings.pop("server_url", None)
    if body.widget_push is not None:
        _settings["widget_push"] = body.widget_push
    if body.pretty_names is not None:
        _settings["pretty_names"] = body.pretty_names
    if body.call_answer is not None:
        _settings["call_answer"] = body.call_answer
    if body.app_pages is not None:
        _settings["app_pages"] = body.app_pages
    core.save_settings()
    return _settings_view()


@core.app.put("/api/family/me/widgets")
def family_me_widgets(body: WidgetsBody, request: Request):
    """The channels this phone's widgets show: their state is sent to it whenever it changes."""
    uid = _caller(request)
    if uid is None:
        raise HTTPException(404, "not a family phone")
    items, seen = [], set()
    for i in _visible(uid, [x.model_dump() for x in body.items]):
        if (i["dev"], i["code"]) not in seen:
            seen.add((i["dev"], i["code"]))
            items.append(i)
    with _lock:
        data = dict(_load())
        if uid not in data:
            raise HTTPException(404, "unknown phone")
        data[uid] = {**data[uid], "widgets": items}
        _save(data)
    _widget_sent.pop(uid, None)
    return {"items": items}


def _widget_state(items: list) -> dict:
    """{dev: {code: value, ..., "online": bool}} of these channels, as the dashboard reads them."""
    out: dict = {}
    for i in items:
        st = core.status_copy(i["dev"], {})
        d = out.setdefault(i["dev"], {"online": bool(st.get("online"))})
        d[i["code"]] = (st.get("values") or {}).get(i["code"])
    return out


TICKLE_GAP_S = 120              # a normal-priority tickle at most this often per phone
TICKLE_HIGH_GAP_S = 10          # a lock's state: sooner
WIDGET_INSTANT = True           # a widget shows the true state whenever the screen is looked at
TICKLE_INSTANT_GAP_S = 5        # instant: a change of a widget channel is a high-priority tickle at most this often per phone; changes inside the gap ride the next pull
TICKLE_RETRY_S = 600            # a tickle the phone has not answered with a pull is repeated at most this often
_tickled: dict = {}             # uid -> when the last tickle went
_tickle_open: dict = {}         # uid -> a tickle went and the phone has not pulled since
_tickle_n: dict = {}            # uid -> tickles in a row the phone has not answered (the gap doubles with each, up to TICKLE_RETRY_S)
_widget_pend: dict = {}         # uid -> [(t, state, when)] of the last pull answers: the one the phone acknowledges becomes the baseline
_pending_cmds: dict = {}        # uid -> commands (an app update) waiting for the phone's next pull


def _tickle(uid: str, high: bool = False) -> bool:
    """A data-less FCM message {cmd: pull}: the phone wakes and asks the house over HTTPS for what it needs. Nothing of the house goes
    through Google. High priority only for what must be instant (a lock, an update the dashboard asked for)."""
    try:
        _bridge("POST", "/tickle", {"uid": uid, "priority": "high" if high else "normal"}, timeout=3)
    except HTTPException as e:
        core.log.info(f"[family] tickle {uid}: {e.detail}")
        return False
    _tickled[uid], _tickle_open[uid] = time.time(), True
    _tickle_n[uid] = _tickle_n.get(uid, 0) + 1
    core.log.info(f"[family] tickle {uid} {'high' if high else 'normal'}")                # counted from the log: tickles per hour
    return True


def _is_lock(dev: str) -> bool:
    return any(c.get("code") in ("locked", "lock") for c in (core.DEVICES.get(dev) or {}).get("controls") or [])


def _widget_tick():
    """One look at every phone's widget channels: what changed goes down the live link (the app screen is open), else (with the
    house's consent, widget_push) a tickle through Firebase; the phone then pulls the whole change. A phone's failure never holds up the others."""
    now = time.time()
    for uid, d in list(_load().items()):
        try:
            items = _visible(uid, d.get("widgets") or [])
            if not items:
                continue
            cur = _widget_state(items)
            last = _widget_sent.get(uid)
            pend = (_widget_pend.get(uid) or [None])[-1]
            if pend and now - pend[2] < TICKLE_RETRY_S:
                last = pend[1]                                   # a pull answer is on its way to the phone: compare with what it carried
            changed = {dev: v for dev, v in cur.items() if last is None or last.get(dev) != v}
            if not changed:
                continue
            if _send_live(uid, {"cmd": "state", "values": changed, "t": int(now * 1000)}):
                _widget_sent[uid] = cur
            elif CLOUD and _settings.get("widget_push"):
                high = WIDGET_INSTANT or any(_is_lock(dev) for dev in changed)            # every channel here is on a widget of this phone
                gap = (TICKLE_INSTANT_GAP_S if WIDGET_INSTANT else TICKLE_HIGH_GAP_S) if high else TICKLE_GAP_S
                if _tickle_open.get(uid):                        # the phone has not answered the last one: a lock's gap doubles each time
                    gap = min(gap * 2 ** max(0, _tickle_n.get(uid, 0) - 1), TICKLE_RETRY_S) if high else max(gap, TICKLE_RETRY_S)

                if now - _tickled.get(uid, 0) >= gap:
                    _tickled[uid] = now                          # one try per gap, however it ends
                    _tickle(uid, high)
        except Exception as e:                                  # noqa: BLE001 - logged; the next phone goes on
            core.log.info(f"[family] widgets of {uid}: not sent ({getattr(e, 'detail', e)})")


@core.app.get("/api/family/me/pull")
def family_me_pull(request: Request, v: int = 0, all: int = 0, ack: int = 0):
    """What a tickle asked the phone to fetch: {cmds: [an app update ...], state: {the widget channels that changed}, t, srv}. The phone says
    in `ack` which answer (its `t`) it applied last: only then is that state the baseline, so an answer lost on the way is sent again. The
    network headers (X-Net-*, percent-encoded) are a report too: every pull tells the house where the phone is. `srv` is the address for
    the phones when the Family page sets one: a phone paired at another moves to it once its own token works there (app 0.32)."""
    uid = _caller(request)
    if uid is None:
        raise HTTPException(404, "not a family phone")
    _announce_seen(uid)
    h = request.headers
    if "x-net-gw" in h:
        un = lambda v: _clean_net(urllib.parse.unquote(v))        # noqa: E731 - clipped and cleaned before use or log
        _note_gateway(uid, un(h["x-net-gw"]), un(h.get("x-net-ssid", "")), un(h.get("x-net-wifi-ip", "")), h.get("x-net-ssid-known", "1") != "0")
    pends = _widget_pend.setdefault(uid, [])
    for pt, ps, _ in pends:
        if ack and ack == pt:
            _widget_sent[uid] = ps
    items = _visible(uid, (_load().get(uid) or {}).get("widgets") or [])
    cur = _widget_state(items)
    last = None if all else _widget_sent.get(uid)                 # all=1: the whole state (the phone's own 15-minute refresh)
    changed = {dev: val for dev, val in cur.items() if last is None or last.get(dev) != val}
    t = int(time.time() * 1000)
    pends.append((t, cur, time.time()))
    del pends[:-4]
    _tickle_open.pop(uid, None)
    _tickle_n.pop(uid, None)
    cmds = _pending_cmds.pop(uid, [])
    if v > 0:
        _versions[uid] = v
        meta = _apk_meta() if AUTO_UPDATE else None
        if _needs_update(uid, meta) and time.time() - _update_sent.get(uid, 0) >= UPDATE_GAP_S and not any(c.get("cmd") == "update" for c in cmds):
            cmds.append(_update_cmd(meta))
            _update_sent[uid] = time.time()
    out = {"cmds": cmds, "state": changed, "t": t}
    if _settings.get("server_url"):                               # only one set on purpose: a phone typed to a VPN address stays there
        out["srv"] = server_url()
    return out


