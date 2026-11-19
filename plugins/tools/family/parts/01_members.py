@core.app.get("/api/family")
async def family_list(request: Request):
    _dashboard_only(request)
    phones = await run_in_threadpool(_bridge, "GET", "/list") if CLOUD else []
    phones += _local_list({p["uid"] for p in phones})      # paired here without the cloud: still listed
    local = _load()
    now = time.time()
    meta = _apk_meta()
    for p in phones:
        d = local.get(p["uid"])
        p["server"] = d is not None
        p["old_app"] = bool(d is not None and d.get("sha256") and not d.get("device_id"))
        p["link"] = None if d is None else _link(d, now)
        p["live"] = bool(_live.get(p["uid"]))
        p["cloud"] = CLOUD
        p["ack"] = max(filter(None, (p.get("ack"), _acks.get(p["uid"]))), default=None)
        p["home"] = _person_state.get(p["uid"])                # True / False, None until published
        p["home_ts"] = int(_lan_seen[p["uid"]] * 1000) if p["uid"] in _lan_seen else None
        p["app"] = _versions.get(p["uid"])
        p["update"] = _needs_update(p["uid"], meta)
        p["presence"] = (d or {}).get("presence") or ""
        p["prefs"] = _prefs_of(d) if d is not None else None
        p["near"] = _near_now(p["uid"], now)
        r = (d or {}).get("rights")
        p["admin"], p["full"] = d is not None and r is None and d.get("admin") is True, d is not None and r is None
        p["devices_n"] = len(r) if isinstance(r, dict) else 0
    return phones


class PresenceBody(core.Body):
    device: str = Field(default="", max_length=64)            # "" = none


@core.app.get("/api/family/presence/devices")
def family_presence_devices(request: Request):
    """The presence devices a phone may take its home state from (the plug-in presence: a phone's Wi-Fi MAC seen on the house Wi-Fi)."""
    _dashboard_only(request)
    return [{"id": d, "name": x.get("name") or d} for d, x in sorted(core.DEVICES.items()) if x.get("transport") == "presence"]


@core.app.put("/api/family/{uid}/presence")
def family_presence_put(uid: str, body: PresenceBody, request: Request):
    """The phone takes the home state of that presence device too (a phone paired through the cloud has no live link)."""
    core.house_token_only(request)
    uid = _name(uid)
    dev = body.device.strip()
    if dev and (dev not in core.DEVICES or core.DEVICES[dev].get("transport") != "presence"):
        raise HTTPException(400, "not a presence device")
    with _lock:
        data = dict(_load())
        if uid not in data:
            raise HTTPException(404, "unknown phone")
        entry = {k: v for k, v in data[uid].items() if k != "presence"}
        if dev:
            entry["presence"] = dev
        data[uid] = entry
        _save(data)
    return {"uid": uid, "presence": dev}


@core.app.get("/api/family/names")
async def family_names(request: Request):
    """The paired phones, from this house alone (no bridge call): the rule editor's list."""
    _dashboard_only(request)
    return [{"uid": uid, "name": d.get("name", uid)} for uid, d in sorted(_load().items())]


# what a New QR drops: the old token dies, and the phone that claims the code sets its own device id (family_claim)
_PAIRING_KEYS = ("claim_sha", "sha256", "claimed", "created", "name", "device_id")


@core.app.post("/api/family/pair")
async def family_pair(body: PairBody, request: Request):
    _dashboard_only(request)
    if not server_url():
        raise HTTPException(503, "no address for the phones: BIND_ADDRESS, or Settings -> Family -> App")
    have = _load()
    if body.uid or body.name.strip() in have:                    # New QR of a listed member: its id and name stay
        uid = _name(body.uid or body.name)
        display = have.get(uid, {}).get("name") or uid
    else:
        display = core.check_name(body.name, "family member", [d.get("name") for d in have.values()], most=30)
        uid = _new_uid(display, have)
    code = CLAIM_PREFIX + secrets.token_urlsafe(24)               # one use: /api/family/claim swaps it for the token
    link = server_url() + "/plugins/family/static/pair.html" + ("" if APP_ID == "com.yash.home" else "?app=" + APP_ID)
    if CLOUD:
        res = await run_in_threadpool(_bridge, "POST", "/pair", {
            "uid": uid, "srv": server_url(), "tok": code, "display": display, "link": link})
    else:                                                       # the browser draws this QR (static/qrcode.js)
        data = json.dumps({"srv": server_url(), "tok": code, "name": display}, separators=(",", ":")).encode()
        res = {"text": link + "#" + base64.urlsafe_b64encode(data).decode().rstrip("=")}
    def keep():
        with _lock:
            data = dict(_load())
            old = data.get(uid)                                 # a listed name keeps all but the pairing: rights, presence...
            data[uid] = {"claim_sha": _sha(code), "name": display, "created": int(time.time()),
                         **({k: v for k, v in old.items() if k not in _PAIRING_KEYS} if old is not None
                            else {"fresh": True} if body.full else {"rights": {}, "fresh": True})}
            _save(data)
    await run_in_threadpool(keep)
    core.log.warning(f"[family] paired {uid} ({display}): new QR, new server token")
    _close_live(uid)
    return res


@core.app.put("/api/family/{uid}/name")
async def family_rename(uid: str, body: RenameBody, request: Request):
    """A member's name as people see it (any language): the header, Health, voice answers and rules show it; the id stays."""
    _dashboard_only(request)

    def keep():
        with _lock:
            data = dict(_load())
            if uid not in data:
                raise HTTPException(404, "no such family member")
            name = core.check_name(body.name, "family member", [d.get("name") for u, d in data.items() if u != uid], most=30)
            data[uid] = {**data[uid], "name": name}
            _save(data)
            return name
    name = await run_in_threadpool(keep)
    dev = _person_id(uid)
    if dev in core.DEVICES:
        core.set_device_name(dev, name)
    return {"uid": uid, "name": name}


class ClaimBody(core.Body):
    code: str = Field(max_length=64)
    device_id: str = Field("", max_length=40, pattern=r"^(|and-[0-9a-f]{8,32})$")   # the phone's ANDROID_ID


def family_claim(body: ClaimBody):
    """The app's first call: the QR's one-time code for the phone's own token. The code dies here, and
    an hour after the QR anyway; only the new token's sha256 is kept."""
    h = _sha(body.code) if body.code.startswith(CLAIM_PREFIX) else ""
    with _lock:
        data = dict(_load())
        uid = next((u for u, d in data.items() if h and hmac.compare_digest(h, d.get("claim_sha") or "")), None)
        if uid is None or time.time() - data[uid].get("created", 0) > CLAIM_S:
            raise HTTPException(401, "this QR is used or expired: make a new one in the dashboard")
        tok = PREFIX + secrets.token_urlsafe(32)
        entry = {k: v for k, v in data[uid].items() if k not in ("claim_sha", "claimed", "fresh")}
        same = next((u for u, d in data.items() if u != uid and body.device_id
                     and d.get("device_id") == body.device_id), None)
        if same is not None:
            if not data[uid].get("fresh"):              # a listed phone's New QR: never folded into another one
                raise HTTPException(409, f"this phone is paired as {same} already: delete one of the two, then pair")
            # this phone was paired before: its own entry (name, widgets, rules); rights from this QR, the admin's latest choice
            ph = data.pop(uid)
            placeholder, uid = uid, same
            entry = {k: v for k, v in data[uid].items()
                     if k not in ("claim_sha", "claimed", "sha256", "rights", "screen", "fresh")}
            entry.update({k: ph[k] for k in ("rights", "screen") if k in ph})
        data[uid] = {**entry, "sha256": _sha(tok), **({"device_id": body.device_id} if body.device_id else {})}
        _save(data)
    if same is not None:
        _close_live(uid)                # the old token is dead: its sockets close
        if CLOUD:
            _bridge_quiet("/revoke", placeholder)
        core.log.warning(f"[family] {placeholder}'s QR claimed by {uid}'s phone: the same entry, a new token")
    core.log.warning(f"[family] {uid} claimed its QR")
    out = {"tok": tok, "uid": uid, "name": data[uid].get("name", uid)}
    if CLOUD:                       # the Firebase sign-in rides the one-time claim, never the QR itself
        try:
            out["ct"] = _bridge("POST", "/custom_token", {"uid": uid}, timeout=10)["ct"]
        except Exception as e:                  # noqa: BLE001 - the code is spent: still hand over the token
            core.log.warning(f"[family] {uid}: no Firebase sign-in with the claim: {getattr(e, 'detail', e)}")
            out["no_cloud"] = True
    return out


core.app.add_api_route("/api/family/claim", family_claim, methods=["POST"])
core.open_route(family_claim)


def _bridge_quiet(path: str, uid: str):
    try:
        _bridge("POST", path, {"uid": uid})
    except HTTPException as e:
        core.log.warning(f"[family] bridge {path} {uid}: {e.detail}")


def _drop_rings(uid: str):
    """The rules that ring this phone go with it: (how many, saved). A failed save is logged, the delete goes on."""
    n, saved = 0, True
    try:
        with core.bindings_lock:
            for src, codes in core.bindings.items():
                for code, gestures in codes.items():
                    for g in [g for g, b in gestures.items() if b.get("action") == "ring" and b.get("target") == uid]:
                        gestures.pop(g)
                        n += 1
            if n:
                core.save_settings()
    except HTTPException as e:
        saved = False
        core.log.error(f"[family] {uid}: its ring rules not saved as dropped: {e.detail}")
    return n, saved


@core.app.post("/api/family/revoke")
async def family_revoke(body: NameBody, request: Request):
    """Delete a phone for good: its entry (token, QR code, widgets, rights), its open sockets, its
    Firebase sign-in and push token, the rules that ring it. Also a Firebase-only row (no entry here)."""
    _dashboard_only(request)
    core.house_token_only(request)
    uid = _name(body.name)

    def drop():
        with _lock:
            data = dict(_load())
            data.pop(uid, None)
            _save(data)
        shutil.rmtree(_logs_root() / uid, ignore_errors=True)       # its sent logs go with it
    await run_in_threadpool(drop)
    _close_live(uid)
    _widget_sent.pop(uid, None)
    _acks.pop(uid, None)
    _rule_rings.pop(uid, None)
    rules, saved = _drop_rings(uid)
    if CLOUD:
        await run_in_threadpool(_bridge, "POST", "/revoke", {"uid": uid})
    core.log.warning(f"[family] deleted {uid} (rules that rang it: {rules})")
    return {"ok": True, "rules": rules, **({} if saved else {"rules_saved": False})}


