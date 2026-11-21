"""Guest keys on the shipped plug-ins: a plug-in route is the guest's only when its plug-in lists it
(GUEST_READ, GUEST_USE); what the guest dashboard reads and uses stays open, setup and private screens do not."""
import app

READ = ("/api/weather", "/api/ir/remotes", "/api/ir/appliances", "/api/player", "/api/player/sources",
        "/api/player/recent", "/api/media", "/api/devices/x/description", "/api/tizen/tvs/x/apps", "/api/webos/tvs/x/lists")
HIDDEN = ("/api/weather/settings", "/api/weather/geocode", "/api/switchbot", "/api/switchbot/found", "/api/map",
          "/api/map/phones", "/api/thread", "/api/thread/marks", "/api/matter/commission", "/api/watchdog",
          "/api/tizen", "/api/webos/tvs", "/api/androidtv", "/api/cameras", "/api/camera/x/snapshot",
          "/api/family", "/api/history", "/api/voice/status", "/api/zigbee/gateway", "/api/zigbee/reach", "/api/zigbee/reach/pair", "/api/panels", "/api/stats",
          "/api/computers", "/api/nfc", "/api/pair", "/api/touchmouse", "/api/fwgen/builds/x", "/api/build/server",
          "/plugins/cameras/x", "/plugins/cameras/__init__.py", "/plugins/zigbee/ui/", "/plugins/zigbee/ui/index.html",
          "/api/health/report", "/api/devices/forgotten", "/api/devices/attention", "/api/devices/merge-plan")


def test_a_guest_reads_what_the_dashboard_shows_and_nothing_else():
    for scope in ("view", "no_locks"):
        for path in READ:
            assert app._guest_allowed(scope, "GET", path), (scope, path)
        for path in HIDDEN:
            assert not app._guest_allowed(scope, "GET", path), (scope, path)


def test_a_no_locks_guest_presses_an_ir_button_and_drives_the_player_but_never_a_lock(monkeypatch):
    send = "/api/ir/remotes/{}/buttons/b1/send"
    assert app._guest_allowed("no_locks", "POST", send.format("tv_remote"))
    assert not app._guest_allowed("view", "POST", send.format("tv_remote"))
    monkeypatch.setattr(app, "lock_reach", lambda: ({"gate_remote"}, set()))
    assert not app._guest_allowed("no_locks", "POST", send.format("gate_remote"))
    for path in ("/api/player/p1/play", "/api/player/p1/cmd", "/api/player/p1/next", "/api/player/resolve",
                 "/api/media/open", "/api/media/i3server/cmd"):
        assert app._guest_allowed("no_locks", "POST", path), path
        assert not app._guest_allowed("view", "POST", path), path
    assert not app._guest_allowed("no_locks", "POST", "/api/ir/learn")


def test_open_plugin_pages_still_reach_a_guest(monkeypatch):
    import hashlib
    import time
    from fastapi.testclient import TestClient
    tok = "yg_open-pages-test-key-0123456789abcdef"
    monkeypatch.setitem(app._guest_keys, "t", {"sha256": hashlib.sha256(tok.encode()).hexdigest(), "scope": "view",
                                                "expires": time.time() + 600})
    c = TestClient(app.app)
    for path in ("/nfc", "/panel-view"):
        assert c.get(path, headers={"authorization": "Bearer " + tok}).status_code not in (401, 403), path
    assert c.get("/api/switchbot", headers={"authorization": "Bearer " + tok}).status_code == 403


def test_cameras_and_the_zigbee_frontend_give_a_guest_nothing(monkeypatch):
    """/plugins/cameras/ has only the public ui.js and i18n.json (plugin_asset, open to anyone); the zigbee frontend
    is an open route that wants a pass from Settings, so a guest key alone gets its 401 and z2m is never asked."""
    import hashlib
    import time
    from fastapi.testclient import TestClient
    zig = __import__("sys").modules["yashome_plugins.zigbee"]
    asked = []
    monkeypatch.setattr(zig._ui_opener, "open", lambda *a, **k: asked.append(a) or 1 / 0)
    tok = "yg_cameras-zigbee-test-key-0123456789abcdef"
    monkeypatch.setitem(app._guest_keys, "t", {"sha256": hashlib.sha256(tok.encode()).hexdigest(), "scope": "no_locks",
                                                "expires": time.time() + 600})
    c, h = TestClient(app.app), {"authorization": "Bearer " + tok}
    for path in ("/plugins/cameras/x", "/plugins/cameras/__init__.py", "/plugins/cameras/setup/x", "/api/cameras"):
        assert c.get(path, headers=h).status_code in (403, 404), path
    assert c.get("/plugins/cameras/ui.js", headers=h).status_code == 200          # the same file anyone gets
    for path in ("/plugins/zigbee/ui/", "/plugins/zigbee/ui/index.html"):
        assert c.get(path, headers=h).status_code == 401, path
    assert asked == []
