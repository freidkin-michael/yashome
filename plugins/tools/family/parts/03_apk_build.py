APP_DIR = pathlib.Path(__file__).parent / "app"
_app_holder: dict = {}


def _build_plugin():
    mod = sys.modules.get(__package__.rsplit(".", 1)[0] + ".build")
    if mod is None:
        raise HTTPException(503, "the build plug-in is off: PLUGINS in .env needs build (and a computer with the Android app builder)")
    return mod


def _app():
    """The Yash! app's build (the build plug-in's AppBuild): key and APK in plugin-state/family/."""
    mod = _build_plugin()
    if _app_holder.get("mod") is not mod:
        _app_holder.update(mod=mod, app=mod.AppBuild("family", "yash-app", APP_DIR, "yash.apk", firebase=True,
                                                     app_id=None if APP_ID == "com.yash.home" else APP_ID))
    return _app_holder["app"]


@core.app.post("/api/family/app/build")
def family_app_build(request: Request):
    """Build the Yash! app on the build server's app builder, signed with the house's key."""
    core.house_token_only(request)
    return _app().start()


@core.app.get("/api/family/app/build")
def family_app_build_state(request: Request):
    """The build's state, and the built app's version (apk_name, apk_code) for the Family row."""
    core.house_token_only(request)
    meta = _apk_meta()
    return {**_app().status(), **({"apk_name": meta["name"], "apk_code": meta["code"]} if meta else {})}


def _apk_file():
    """The built app: plugin-state (Build the app, build.sh), else an older plugin-data copy."""
    for f in (core.plugin_state("family") / "yash.apk", core.plugin_data("family") / "yash.apk"):
        if f.is_file():
            return f
    return None


def family_apk():
    """The Yash! APK (the Family card links it; the phones fetch updates here): plugin-state/family/yash.apk."""
    f = _apk_file()
    if f is None:
        raise HTTPException(404, "no app here yet: Family phone -> Build the app (or app/build.sh)")
    return FileResponse(f, media_type="application/vnd.android.package-archive", filename="yash.apk")


core.app.add_api_route("/plugins/family/yash.apk", family_apk, methods=["GET", "HEAD"])
core.open_route(family_apk)


_OPEN_FOR_RESTRICTED = {("GET", "/api/health"), ("GET", "/api/family/me"), ("GET", "/api/family/me/ui"), ("GET", "/api/family/me/app"), ("PUT", "/api/family/me/screen"), ("GET", "/api/family/me/screen/options"),
                        ("PUT", "/api/family/me/widgets"), ("GET", "/api/family/me/pull"), ("POST", "/api/family/me/report"),
                        ("POST", "/api/family/me/log"), ("GET", "/api/family/me/beacons"), ("POST", "/api/family/me/near")}
_FILTERED = {"/api/devices", "/api/rooms", "/api/favorites", "/api/tab_order", "/api/tile_sizes", "/api/rooms/locked"}
# what the dashboard needs to start on a restricted phone (the web screen): nothing of other devices in them
_OPEN_FOR_RESTRICTED |= {("GET", "/api/plugins")}
