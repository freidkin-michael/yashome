# ---- app updates: the house tells a phone to fetch the built APK and install it ----------------
_versions: dict = {}           # uid -> the versionCode its app reported over the live link
_update_sent: dict = {}        # uid -> when an update command last went to it
_meta_cache: dict = {}


def _axml_manifest(raw: bytes) -> dict:
    """The attributes of <manifest> in a binary AndroidManifest.xml: {name: int or str}."""
    pos = struct.unpack_from("<H", raw, 2)[0]                   # the file header, then the chunks
    strings, out = [], {}
    while pos + 8 <= len(raw):
        kind, hsize, size = struct.unpack_from("<HHI", raw, pos)
        if kind == 0x0001:                                      # the string pool
            count, _, flags, start = struct.unpack_from("<IIII", raw, pos + 8)
            utf8 = bool(flags & 0x100)
            for i in range(count):
                off = pos + start + struct.unpack_from("<I", raw, pos + hsize + 4 * i)[0]
                if utf8:
                    off += 2 if raw[off] & 0x80 else 1          # the char length, then the byte length
                    n = raw[off]
                    off += 1
                    if n & 0x80:
                        n, off = ((n & 0x7F) << 8) | raw[off], off + 1
                    strings.append(raw[off:off + n].decode("utf-8", "replace"))
                else:
                    n = struct.unpack_from("<H", raw, off)[0]
                    strings.append(raw[off + 2:off + 2 + 2 * n].decode("utf-16-le", "replace"))
        elif kind == 0x0102:                                    # the first start tag is <manifest>
            ext = pos + 16
            a_start, a_size, a_count = struct.unpack_from("<HHH", raw, ext + 8)
            for i in range(a_count):
                a = ext + a_start + i * a_size
                name, rawv, _, _, dtype, data = struct.unpack_from("<iiHBBI", raw, a + 4)
                out[strings[name]] = strings[rawv] if rawv >= 0 else (data if dtype == 0x10 else None)
            return out
        pos += size
    return out


def _apk_meta():
    """versionCode, versionName, size and sha256 of the built APK (cached by mtime), or None."""
    f = _apk_file()
    if f is None:
        return None
    st = f.stat()
    key = (str(f), st.st_mtime_ns, st.st_size)
    if _meta_cache.get("key") != key:
        meta = None
        try:
            with zipfile.ZipFile(f) as z:
                attrs = _axml_manifest(z.read("AndroidManifest.xml"))
            if isinstance(attrs.get("versionCode"), int):
                meta = {"code": attrs["versionCode"], "name": str(attrs.get("versionName") or ""),
                        "size": st.st_size, "sha256": hashlib.sha256(f.read_bytes()).hexdigest()}
        except (OSError, KeyError, ValueError, struct.error, zipfile.BadZipFile) as e:
            core.log.warning(f"[family] cannot read the app's version: {type(e).__name__}: {e}")
        _meta_cache.update(key=key, meta=meta)
    return _meta_cache["meta"]


def _needs_update(uid: str, meta) -> bool:
    got = _versions.get(uid)
    return bool(meta and got is not None and got < meta["code"])


def _update_cmd(meta) -> dict:
    return {"cmd": "update", "code": meta["code"], "sha256": meta["sha256"], "size": meta["size"], "path": "/plugins/family/yash.apk"}


def _send_update(uid: str, meta) -> bool:
    """The command goes down the live link; without one it waits for the phone's next pull and the phone is tickled (high priority).
    The app fetches the APK from its own house address."""
    cmd = _update_cmd(meta)
    if not _send_live(uid, cmd):
        if not CLOUD:
            return False
        _pending_cmds[uid] = [c for c in _pending_cmds.get(uid, []) if c.get("cmd") != "update"] + [cmd]
        if not _tickle(uid, True):
            return False
    _update_sent[uid] = time.time()
    return True


GUEST_CMDS_MAX = 5              # entry requests one phone keeps waiting for its next pull


def _admin_send(cmd: dict, same) -> None:
    """cmd to every administrator's phone: the live link first; without one it waits for the next pull (an older one `same`
    names is replaced, at most GUEST_CMDS_MAX of its kind) and the phone is tickled. Nothing of the house goes via Google."""
    for uid in list(_load()):
        if not _is_admin(uid):
            continue
        try:
            if _send_live(uid, cmd):
                continue
            q = _pending_cmds.get(uid, [])
            kind = [c for c in q if c.get("cmd") == cmd["cmd"] and not same(c)] + [cmd]
            _pending_cmds[uid] = [c for c in q if c.get("cmd") != cmd["cmd"]] + kind[-GUEST_CMDS_MAX:]
            if CLOUD:
                _tickle(uid, high=True)
        except Exception as e:                           # noqa: BLE001  one phone never stops the others
            core.log.warning(f"[family] {cmd['cmd']} to {uid}: {type(e).__name__}: {e}")


def _guest_send(req: dict) -> None:
    """A browser asks to come in: every administrator's phone hears it (no other may allow it). Only {id, code, browser}: no secret."""
    cmd = {"cmd": "guest", "id": str(req.get("id") or ""), "code": str(req.get("code") or ""), "ua": str(req.get("ua") or ""),
           "waiting": int(req.get("waiting") or 1), "paused_until": int(req.get("paused_until") or 0)}
    _admin_send(cmd, lambda c: True)              # one notice on the phone: a newer one replaces the waiting one


def _guest_notify(req: dict) -> None:
    threading.Thread(target=_guest_send, args=(dict(req),), daemon=True, name="family-guest").start()


core.GUEST_NOTIFY.append(_guest_notify)


def _notice_send(n: dict) -> None:
    """Something the owners must hear of (core.owner_notice): every administrator's phone shows it, in the house's language;
    a newer notice with the same key replaces the waiting one (and the one on the phone)."""
    lang = core.house_lang()
    args = n.get("args") or []
    word = lambda s: re.sub(r"\{(\d+)\}", lambda m: args[int(m[1])] if int(m[1]) < len(args) else m[0], _ui.tr(s, lang))   # noqa: E731
    cmd = {"cmd": "notice", "key": str(n.get("key") or "")[:64], "title": word(n.get("title") or "")[:80], "text": word(n.get("text") or "")[:300]}
    _admin_send(cmd, lambda c: c.get("key") == cmd["key"])


def _owner_notice(n: dict) -> None:
    threading.Thread(target=_notice_send, args=(dict(n),), daemon=True, name="family-notice").start()


core.OWNER_NOTICE.append(_owner_notice)


_seen_warned: dict = {}


def _announce_seen(uid: str) -> None:
    """The app reported: the voice plug-in's card of this phone (push-to-talk satellite) shows the app as present."""
    try:
        core.mqtt_pub(core.mqtt_client, f"voice/phone/{uid}/seen", "1")
    except Exception as e:                               # noqa: BLE001  no broker: the next report tries again
        if time.time() - _seen_warned.get(uid, 0) > 600:
            _seen_warned[uid] = time.time()
            core.log.warning(f"[family] the app report of {uid} could not be announced: {type(e).__name__}: {e}")


def _note_report(uid: str, msg: dict):
    """What the app says about itself when its network changes (every pull carries it too): its Wi-Fi gateway (home or not) and its version."""
    _announce_seen(uid)
    if "gw" in msg:
        _note_gateway(uid, msg["gw"], msg.get("ssid"), msg.get("wifi_ip"), msg.get("ssid_known", True))
    v = msg.get("v")
    if isinstance(v, int) and not isinstance(v, bool) and v > 0:
        _versions[uid] = v
        meta = _apk_meta() if AUTO_UPDATE else None
        if _needs_update(uid, meta) and time.time() - _update_sent.get(uid, 0) >= UPDATE_GAP_S:
            threading.Thread(target=_send_update, args=(uid, meta), daemon=True).start()


class UpdateBody(core.Body):
    name: str = Field("", max_length=20)          # one phone; empty = every phone with an older app


@core.app.post("/api/family/update")
async def family_update(body: UpdateBody, request: Request):
    """Tell the phones whose app is older than the built APK to fetch and install it."""
    _dashboard_only(request)
    meta = _apk_meta()
    if meta is None:
        raise HTTPException(404, "no app here yet: Family phone -> Build the app (or app/build.sh)")
    names = [_name(body.name)] if body.name else sorted(_load())
    sent, skipped = [], []
    for uid in names:
        if uid not in _load():
            raise HTTPException(404, "unknown phone")
        ok = await run_in_threadpool(_needs_update, uid, meta) and await run_in_threadpool(_send_update, uid, meta)
        (sent if ok else skipped).append(uid)
    return {"sent": sent, "skipped": skipped, "code": meta["code"]}


