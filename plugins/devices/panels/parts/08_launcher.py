def _app():
    """The Home Panel launcher's build (the build plug-in's AppBuild): key and APK in plugin-state/panels/."""
    mod = core.use("build")
    if mod is None:
        raise HTTPException(503, "the build plug-in is off: PLUGINS in .env needs build (and a computer with the Android app builder)")
    if _app_holder.get("mod") is not mod:
        _app_holder.update(mod=mod, app=mod.AppBuild("panels", "home-panel", _launcher_dir(), "panel.apk", app_id=APP_ID))
    return _app_holder["app"]


@core.app.post("/api/panels/launcher")
def panels_app_build(request: Request):
    """Build the Home Panel launcher on the build server's app builder, signed with the house's key."""
    core.house_token_only(request)
    return _app().start()


@core.app.get("/api/panels/launcher")
def panels_app_build_state(request: Request):
    """The build's state, and the published launcher's version (apk_name, apk_code) for the Panels row."""
    core.house_token_only(request)
    pub = _published()
    return {**_app().status(), **({"apk_name": pub["name"], "apk_code": pub["code"]} if pub else {})}


def panels_apk():
    """The launcher for a tablet: open, like the family app (a tablet has no key before it pairs)."""
    for f in (core.plugin_state("panels") / "panel.apk", core.plugin_data("panels") / "panel.apk"):
        if f.is_file():
            return FileResponse(f, media_type="application/vnd.android.package-archive", filename="home-panel.apk")
    raise HTTPException(404, "no launcher here yet: Panels -> Build the app")


core.app.add_api_route("/plugins/panels/panel.apk", panels_apk, methods=["GET", "HEAD"])
core.open_route(panels_apk)


_published_cache: dict = {}


def _published():
    """The published launcher's {code, name, ...}, read again only when the file changes (it is hashed whole); None when there is none."""
    for f in (core.plugin_state("panels") / "panel.apk", core.plugin_data("panels") / "panel.apk"):
        if f.is_file():
            st = f.stat()
            key = (str(f), st.st_mtime_ns, st.st_size)
            if _published_cache.get("key") != key:
                try:
                    _published_cache.update(key=key, info=_apkinfo.describe(f))
                except Exception:                     # noqa: BLE001  a broken file: no update is offered
                    _published_cache.update(key=key, info=None)
            return _published_cache["info"]
    _published_cache.clear()
    return None


def _needs_update(caps: dict) -> bool:
    """The tablet's launcher is older than the published one: by build number when it sends one, else by a version name that differs.
    A newer tablet (a launcher installed by hand) is not told to update, nor one on another package (it moves instead)."""
    pub = _published()
    if not pub:
        return False
    if caps.get("pkg") and pub.get("package") and caps["pkg"] != pub["package"]:
        return False
    code = caps.get("app_code")
    if isinstance(code, int) and not isinstance(code, bool):
        return code < pub.get("code", 0)
    return isinstance(caps.get("app"), str) and bool(caps["app"]) and caps["app"] != pub.get("name")


def panels_app_version():
    """The published launcher's version, for a panel that updates itself (open: nothing secret in it; read once per file change).
    The panel compares `package` and `code` with its own, downloads /plugins/panels/panel.apk and checks size and sha256."""
    pub = _published()
    if pub is None and _published_cache.get("key"):
        raise HTTPException(500, "cannot read the launcher's version")
    if pub is None:
        raise HTTPException(404, "no launcher here yet: Panels -> Build the app")
    return pub


core.app.add_api_route("/plugins/panels/app", panels_app_version, methods=["GET"])
core.open_route(panels_app_version)


# -- launcher watchdog: a bound tablet silent for its minutes gets its launcher started again ------------------
# Per tablet in paired.json "watch": {on, after_min, every_min} (Panels -> Tablets); a try is `am start` only, at most
# once per every_min, one tablet per tick. The host's panel-start helper does it (README "Launcher watchdog").
WATCH_DEFAULT = {"on": True, "after_min": 2, "every_min": 10}
WATCH_TICK_S = 30
PANEL_START_WAIT_S = 35             # above the helper's 30 s for all its adb calls: a slow success is not "no way in"
_watch_busy = threading.Lock()      # single flight: a slow tablet never runs two passes at once
_WATCH: dict = {}                   # tablet id -> {"asked": last call, "at": last real try, "ok", "why"}; "noadb": no way in
_WATCH_SINCE = time.time()          # after a restart the beats in memory are empty: silence counts from here


def _watch_of(d: dict) -> dict:
    w = d.get("watch") if isinstance(d.get("watch"), dict) else {}
    return {**WATCH_DEFAULT, **{k: w[k] for k in WATCH_DEFAULT if k in w}}


def start_launcher(dev_id: str, rec: dict) -> dict:
    """Start the launcher on one tablet through the host's panel-start helper (its socket /run/yashome/panel-start.sock):
    {"ok", "why"}; {"noadb", "why"} when the helper or adb cannot reach it. The helper finds the tablet's address itself;
    only the id goes there."""
    if not core.hostsock.there("panel-start"):
        return {"noadb": True, "why": "the panel-start helper is not installed on this host (tools/host-sockets.sh)"}
    try:
        ans = json.loads(core.hostsock.line("panel-start", f"start-launcher {dev_id}", PANEL_START_WAIT_S) or "{}")
    except (OSError, ValueError) as e:
        return {"noadb": True, "why": f"panel-start helper: {type(e).__name__}"}
    if ans.get("refused"):
        return {"ok": False, "why": "refused: " + str(ans.get("why") or "")}
    return ans


def _watch_tick(now: float | None = None) -> list:
    """One pass: of the bound tablets due, the one tried longest ago gets one try; returns the ids tried (one or none)."""
    if not _watch_busy.acquire(blocking=False):
        return []
    try:
        return _watch_pass(time.time() if now is None else now)
    finally:
        _watch_busy.release()


