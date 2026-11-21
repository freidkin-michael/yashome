@core.app.get("/panel-view")
@core.app.get("/panel-view.html")
def panel_view():
    """The address already typed into the kiosk launchers: kept. The page may show the launcher's own camera
    stream (MJPEG on its loopback port 8081): the core's img-src would block it, so this page alone allows it."""
    resp = _page("view.html")
    resp.headers["Content-Security-Policy"] = core.csp.replace("img-src 'self' data: blob:",
                                                                 "img-src 'self' data: blob: http://127.0.0.1:8081")
    return resp


@core.app.get("/panel-builder")
def panel_builder():
    return _page("builder.html")


core.OPEN_PATHS.update({"/panel-view", "/panel-view.html", "/panel-builder"})


from . import _apkinfo  # noqa: E402
from . import _esp  # noqa: E402  the ESP side needs everything above
_load_fit_cfg()
_HW.update({k: {**{key: v[key] for key in ("label", "kind", "chip", "w", "h", "can", "pages_max", "ble")}, "firmware": True}
            for k, v in _esp.gen.profiles().items()})


LAUNCHER_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "launcher")
APP_ID = (os.environ.get("PANELS_APP_ID") or "").strip() or None
_app_holder: dict = {}


def _launcher_dir():
    """The house's own launcher project (plugin-data/panels/launcher) when it has one, else the shipped one."""
    own = core.plugin_data("panels") / "launcher"
    return own if (own / "app" / "build.gradle.kts").is_file() else LAUNCHER_DIR


