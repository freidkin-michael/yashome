HERE = os.path.dirname(os.path.abspath(__file__))
LAYOUTS = core.plugin_data("panels") / "layouts.json"
PAIR_DB = core.plugin_state_file("panels", "paired.json")
PAIR_FLAG = core.plugin_state("panels") / "pairing.json"
PAIR_SEEN = core.plugin_state("panels") / "discovered.json"
PREFIX = "ypk_"
KEY_WINDOW_S = 600
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}")
NS = "panel"
core.MQTT_NAMESPACES.add(NS)
core.MQTT_SHARED_READ.extend([f"{NS}/+/sensor/#", f"{NS}/+/status"])   # a screen's own sensors as a device's

_lock = threading.RLock()


def _locked(fn):
    @functools.wraps(fn)
    def w(*args, **kw):
        with _lock:
            return fn(*args, **kw)
    return w


_BROKEN: dict = {}       # a file that did not parse -> why: nothing writes over it (the health page says so)


def _guard(path, recheck: bool = True):
    """Refuse a write over a file that did not parse; a file read fresh each time (paired, keys) is
    checked again, so fixing or removing it heals without a restart."""
    if str(path) not in _BROKEN:
        return
    if recheck:
        try:
            json.loads(path.read_text(encoding="utf-8"))
            _BROKEN.pop(str(path), None)
            return
        except FileNotFoundError:
            _BROKEN.pop(str(path), None)
            return
        except (OSError, ValueError):
            pass
    raise HTTPException(503, f"{path.name} is unreadable: fix or remove it" + ("" if recheck else ", then restart"))


def _load_layouts() -> dict:
    try:
        d = json.loads(LAYOUTS.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except ValueError as e:
        core.log.error(f"[panels] layouts.json unreadable: no layout is saved until it is fixed: {e}")
        _BROKEN[str(LAYOUTS)] = str(e)
        return {}
    if not isinstance(d, dict):
        return {}
    out = {n: ({"w": 800, "h": 480, "widgets": v} if isinstance(v, list) else v)
           for n, v in d.items() if isinstance(v, (dict, list))}
    for n, lay in out.items():                    # widgets saved with NaN before it was refused: GET failed on them
        keep = [w for w in lay.get("widgets") or [] if _finite(w)]
        if len(keep) != len(lay.get("widgets") or []):
            core.log.warning(f"[panels] {n}: {len(lay['widgets']) - len(keep)} widget(s) with NaN/infinity dropped")
            lay["widgets"] = keep
    return out


def _finite(w) -> bool:
    try:
        json.dumps(w, allow_nan=False)
        return True
    except (ValueError, OverflowError):
        return False


_layouts: dict = _load_layouts()


def _save_layouts():
    _AWAY_DEVS.clear()                        # a panel's devices may have changed
    _guard(LAYOUTS, recheck=False)            # the memory holds nothing of it: only a restart reads it again
    core.atomic_json_dump(LAYOUTS, _layouts, indent=2, ensure_ascii=False)


def _pair_load(path, default):
    try:
        return json.loads(path.read_text())
    except ValueError as e:
        if path == PAIR_DB:
            if str(path) not in _BROKEN:
                core.log.error(f"[panels] paired.json unreadable: no tablet is paired or unbound until it is fixed: {e}")
            _BROKEN[str(path)] = str(e)
        return default
    except OSError:
        return default


_db_cache = {"mtime": None, "data": {}}


def _db() -> dict:
    """paired.json, parsed again only when it changed: every request of a panel key reads it."""
    try:
        m = PAIR_DB.stat().st_mtime_ns
    except FileNotFoundError:
        _BROKEN.pop(str(PAIR_DB), None)
        return {}
    if _db_cache["mtime"] != m:
        _db_cache["data"], _db_cache["mtime"] = _pair_load(PAIR_DB, {}), m
        try:
            json.loads(PAIR_DB.read_text())
            _BROKEN.pop(str(PAIR_DB), None)            # fixed by hand: the health page sees it at once
        except (OSError, ValueError):
            pass
    return _db_cache["data"]


def _pair_save(path, data, mode=0o600):
    _guard(path)
    core.atomic_json_dump(path, data, indent=1, ensure_ascii=False)
    os.chmod(path, mode)


def _publish(name: str):
    """An ESP panel's layout, retained: after a reboot it gets the current one without a reflash."""
    cli = core.mqtt_client
    lay = _layouts.get(name)
    if cli is None or lay is None or lay.get("hw") == "android":
        return
    try:
        cli.publish(f"{NS}/{name}/layout", json.dumps(lay, ensure_ascii=False), retain=True)
    except Exception as e:                                # noqa: BLE001
        core.log.warning(f"[panels] publish layout {name}: {e}")


def _publish_all(_cli=None):
    with _lock:
        for name in list(_layouts):
            _publish(name)


core.ON_MQTT_CONNECT.append(_publish_all)

_AWAY: dict = {}            # ESP panel -> its away list as last published (retained)


_AWAY_DEVS: dict = {}       # ESP panel -> (when, house device count, its devices)
AWAY_DEVS_S = 10            # rebuilt on a layout save, a device rename, a device added or removed, or after this


def _away_devs(name: str) -> list:
    now, n = time.monotonic(), len(core.DEVICES)
    hit = _AWAY_DEVS.get(name)
    if hit is None or now - hit[0] >= AWAY_DEVS_S or hit[1] != n:
        hit = _AWAY_DEVS[name] = (now, n, sorted(_refs(name)[0]))
    return hit[2]


def _away_of(name: str) -> str:
    """panel/<name>/away: "/<device>#o/<device>#w/", the panel's devices offline or waiting for their
    report ("/" when all are live); the ESP screen greys those widgets (docs/device-state.md). An id
    is a topic level: no "/" or "#" in it, so one id never matches inside another."""
    out = []
    for dev in _away_devs(name):
        st = core.status_cache.get(dev) or {}
        out.append(f"{dev}#o/" if st.get("offline_since") else f"{dev}#w/" if st.get("waiting") else "")
    return "/" + "".join(out)


def _away_tick():
    """Publishes an ESP panel's away list when it changed; one retained topic, not one per device:
    the firmware's MQTT inbound queue (31 events) also takes the SUBACK and retained value of each."""
    cli = core.mqtt_client
    if cli is None:
        return
    with _lock:
        names = [n for n, lay in _layouts.items() if (lay or {}).get("hw") != "android"]
    for name in names:
        txt = _away_of(name)
        if _AWAY.get(name) != txt:
            try:
                cli.publish(f"{NS}/{name}/away", txt, retain=True)
                _AWAY[name] = txt
            except Exception as e:                        # noqa: BLE001
                core.log.warning(f"[panels] publish away {name}: {e}")


AWAY_TICK_S = 1


async def _away_loop():
    while True:
        _away_tick()
        _esp.words_tick()                     # the screens' words, when the house language changed
        await asyncio.sleep(AWAY_TICK_S)


core.STARTUP_TASKS.append(_away_loop)


def _away_reset(_cli):
    _AWAY.clear()                   # a broker without persistence lost them: publish again


core.ON_MQTT_CONNECT.append(_away_reset)
core.ON_RENAME.append(lambda old, new: _AWAY_DEVS.clear())


def _clear_retained(name: str, timeout: float = 2.5) -> int:
    """Every retained panel/<name>/# leftover (a short-lived client lists them) is emptied. Call it
    outside _lock: it takes up to `timeout` seconds."""
    found = {f"{NS}/{name}/layout"}
    if core.paho is not None:
        box = queue.Queue()
        cli = core.paho.Client(core.paho.CallbackAPIVersion.VERSION2, client_id=f"panels-scan-{secrets.token_hex(3)}")
        cli.on_message = lambda c, u, m: m.retain and m.payload and box.put(m.topic)
        try:
            core.mqtt_auth(cli).connect(core.MQTT_HOST, core.MQTT_PORT, keepalive=10)
            cli.subscribe(f"{NS}/{name}/#")
            cli.loop_start()
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                found.add(box.get(timeout=max(0.05, min(1.0, deadline - time.monotonic()))))
        except queue.Empty:
            pass
        except Exception as e:                            # noqa: BLE001
            core.log.warning(f"[panels] retained scan: {e}")
        finally:
            cli.loop_stop()
            cli.disconnect()
    main = core.mqtt_client
    if main is None:
        return 0
    for t in sorted(found):
        main.publish(t, None, retain=True)
    return len(found)


