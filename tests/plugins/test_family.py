"""family: a phone token admits only that phone's rights, in REST and in /ws; only the dashboard pairs,
revokes, rings and sets rights; the app download is open; the bridge account never writes the core's bus."""
import base64
import hashlib
import json
import time
import os
import pathlib
import shutil
import struct
import subprocess
import sys
import zipfile

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import app as core

me = sys.modules["yashome_plugins.family"]
HOUSE = {"Authorization": "Bearer " + os.environ["DASHBOARD_TOKEN"]}
PHONE, FULL = "yfd_phone-token-for-tests-only-0000000000", "yfd_full-token-for-tests-only-00000000000"


def _wifi(monkeypatch, gateways=None, ssids=None):
    """The house's Wi-Fi as the phones taught it (home_wifi.json); nothing more is learned in the test."""
    w = me._home_wifi() if getattr(me._home_wifi, "_fake", False) else {"gateways": [], "ssids": []}
    w = {"gateways": sorted(gateways) if gateways is not None else w["gateways"], "ssids": sorted(ssids) if ssids is not None else w["ssids"]}
    fake = lambda: dict(w)
    fake._fake = True
    monkeypatch.setattr(me, "_home_wifi", fake)
    monkeypatch.setattr(me, "_learn_wifi", lambda gw, ssid: None)


def _phone(tok):
    return {"Authorization": "Bearer " + tok}


@pytest.fixture(autouse=True)
def phones(monkeypatch):
    devs = sorted(core.DEVICES)
    seen, ctl = devs[0], devs[1]
    me.DB.write_text(json.dumps({
        "kid": {"sha256": me._sha(PHONE), "name": "Kid", "rights": {seen: "view", ctl: "control"}},
        "adult": {"sha256": me._sha(FULL), "name": "Adult"}}))
    me._cache["mtime"] = None
    monkeypatch.setattr(me, "CLOUD", True)
    monkeypatch.setattr(me, "_net_save", lambda: None)                      # the tests never write the real network-report file
    me._net_home.clear(), me._tickled.clear(), me._tickle_open.clear(), me._pending_cmds.clear()
    calls = []
    monkeypatch.setattr(me, "_bridge", lambda m, p, b=None: calls.append((m, p, b)) or (
        [{"uid": "kid"}] if p == "/list" else {"png": "", "chars": 1}))
    yield {"seen": seen, "ctl": ctl, "hidden": devs[2], "calls": calls}
    me.DB.unlink(missing_ok=True)


def test_a_phone_sees_and_switches_only_its_rights(phones):
    c = TestClient(core.app)
    ids = {d["id"] for d in c.get("/api/devices", headers=_phone(PHONE)).json()}
    assert ids == {phones["seen"], phones["ctl"]}
    assert c.get(f"/api/devices/{phones['hidden']}/status", headers=_phone(PHONE)).status_code == 403
    r = c.post(f"/api/devices/{phones['seen']}/control", headers=_phone(PHONE), json={"code": "x", "value": 1})
    assert r.status_code == 403                  # a known phone outside its rights: not for it (401 = its key is wrong)
    for path in ("/api/settings", "/openapi.json", "/docs", f"/api/devices/{phones['seen']}/rules"):
        assert c.get(path, headers=_phone(PHONE)).status_code == 403, path
    r = c.get("/api/devices", headers=_phone(PHONE))
    assert "content-security-policy" in {k.lower() for k in r.headers}
    assert c.get("/api/family/me", headers=_phone(PHONE)).json()["uid"] == "kid"
    assert c.get("/api/devices", headers=_phone("yfd_unknown")).status_code == 401


def test_only_the_dashboard_pairs_revokes_rings_and_sets_rights(phones, monkeypatch):
    c = TestClient(core.app)
    for path in ("/api/family/revoke", "/api/family/ring"):
        assert c.post(path, headers=_phone(FULL), json={"name": "kid"}).status_code == 403      # set-up: no use_route
    assert c.get("/api/family", headers=_phone(FULL)).status_code == 403                         # a GET: the route refuses itself
    assert c.put("/api/family/kid/rights", headers=_phone(FULL), json={"full": True}).status_code == 403
    monkeypatch.setattr(me, "server_url", lambda: "")
    assert c.post("/api/family/pair", headers=HOUSE, json={"name": "new1"}).status_code == 503
    monkeypatch.setattr(me, "server_url", lambda: "https://house.example")
    assert c.post("/api/family/pair", headers=HOUSE, json={"name": "new1"}).status_code == 200
    assert phones["calls"][-1][2]["link"] == "https://house.example/plugins/family/static/pair.html"
    assert c.post("/api/family/ring", headers=HOUSE, json={"name": "kid"}).status_code == 200
    assert me._load()["new1"]["rights"] == {}
    assert c.post("/api/family/pair", headers=HOUSE, json={"name": "new2", "full": True}).status_code == 200
    assert "rights" not in me._load()["new2"]
    for name, full in (("kid", True), ("kid", True), ("new1", True), ("new2", False), ("new2", False)):
        assert c.post("/api/family/pair", headers=HOUSE, json={"name": name, "full": full}).status_code == 200
    assert me._load()["kid"]["rights"] == {phones["seen"]: "view", phones["ctl"]: "control"}
    assert me._load()["new1"]["rights"] == {} and "rights" not in me._load()["new2"]
    for full in (False, False, True):
        assert c.post("/api/family/pair", headers=HOUSE, json={"name": "adult", "full": full}).status_code == 200
        assert "rights" not in me._load()["adult"] and me._load()["adult"]["name"] == "Adult"
    assert c.put("/api/family/new2/rights", headers=HOUSE, json={"full": False, "devices": {phones["seen"]: "view"}}).status_code == 200
    assert c.post("/api/family/pair", headers=HOUSE, json={"name": "new2", "full": True}).status_code == 200
    assert me._load()["new2"]["rights"] == {phones["seen"]: "view"}
    assert c.post("/api/family/revoke", headers=HOUSE, json={"name": "kid"}).status_code == 200
    assert c.post("/api/family/pair", headers=HOUSE, json={"name": "kid"}).status_code == 200
    assert me._load()["kid"]["rights"] == {}


def test_the_list_tells_waiting_connected_and_expired_and_keeps_local_phones(phones, monkeypatch):
    data = dict(me._load())
    data["kid"] = {"claim_sha": me._sha("yfc_x"), "name": "Kid", "created": int(__import__("time").time())}
    data["adult"] = {"claim_sha": me._sha("yfc_y"), "name": "Adult", "created": 0}
    data["solo"] = {"sha256": me._sha("yfd_solo"), "name": "Solo"}
    me._save(data)
    monkeypatch.setattr(me, "_bridge", lambda m, p, b=None: [{"uid": "kid"}, {"uid": "adult"}, {"uid": "gone"}])
    got = {p["uid"]: p["link"] for p in TestClient(core.app).get("/api/family", headers=HOUSE).json()}
    assert got == {"kid": "waiting", "adult": "qr expired", "gone": None, "solo": "connected"}


def test_ws_snapshot_is_trimmed_for_a_phone_by_header_or_query(phones):
    class Ws:
        def __init__(self, headers, query):
            self.headers, self.query_params = headers, query
    snap = {d: {} for d in core.DEVICES}
    assert set(me._ws_trim(Ws({}, {"token": PHONE}), snap)) == {phones["seen"], phones["ctl"]}
    assert set(me._ws_trim(Ws({"authorization": "Bearer " + PHONE}, {}), snap)) == {phones["seen"], phones["ctl"]}
    assert me._ws_trim(Ws({}, {"token": FULL}), snap) == snap
    assert me._ws_trim(Ws({}, {"token": os.environ["DASHBOARD_TOKEN"]}), snap) == snap
    me._save({"adult": me._load()["adult"]})
    assert me._ws_trim(Ws({}, {"token": PHONE}), snap) == {}


def _qr_code(c, name, full=False):
    import base64
    monkey = me.server_url
    me.server_url = lambda: "https://house.example"
    try:
        r = c.post("/api/family/pair", headers=HOUSE, json={"name": name, "full": full})
    finally:
        me.server_url = monkey
    assert r.status_code == 200, r.text
    if "text" in r.json():
        frag = r.json()["text"].split("#")[1]
        return json.loads(base64.urlsafe_b64decode(frag + "=" * (-len(frag) % 4)))["tok"]
    return None                                         # with the cloud the bridge draws it


def test_the_qr_code_works_once_and_for_an_hour_only(phones, monkeypatch):
    monkeypatch.setattr(me, "CLOUD", False)
    c = TestClient(core.app)
    code = _qr_code(c, "new1", full=True)
    assert code.startswith("yfc_") and me._uid_of(code) is None
    assert c.get("/api/devices", headers=_phone(code)).status_code == 401
    r = c.post("/api/family/claim", json={"code": code})
    assert r.status_code == 200 and r.json()["uid"] == "new1"
    tok = r.json()["tok"]
    assert tok.startswith("yfd_") and me._uid_of(tok) == "new1" and "claim_sha" not in me._load()["new1"]
    assert c.post("/api/family/claim", json={"code": code}).status_code == 401          # a photo of the QR
    code2 = _qr_code(c, "new1")
    assert me._uid_of(tok) is None                                                       # New QR: the old token dies
    data = dict(me._load())
    data["new1"] = {**data["new1"], "created": 0}
    me._save(data)
    assert c.post("/api/family/claim", json={"code": code2}).status_code == 401          # an hour old
    for bad in ("", "yfd_x", "yfc_nope", "x" * 64):
        assert c.post("/api/family/claim", json={"code": bad}).status_code == 401
    assert c.post("/api/family/claim", json={"code": "x" * 65}).status_code == 422
    legacy = dict(me._load())
    legacy["old"] = {"sha256": me._sha("yfd_legacy"), "claimed": False, "created": 0}
    me._save(legacy)
    assert me._uid_of("yfd_legacy") is None


def test_rights_follow_a_rename_and_a_phone_screen_keeps_to_them(phones):
    me._rights_rename(phones["seen"], "renamed_dev")
    assert "renamed_dev" in me._load()["kid"]["rights"] and phones["seen"] not in me._load()["kid"]["rights"]
    me._rights_rename("renamed_dev", phones["seen"])
    c = TestClient(core.app)
    items = [{"dev": phones["hidden"], "code": "x"}, {"dev": phones["ctl"], "code": "y"}]
    assert c.put("/api/family/me/screen", headers=_phone(PHONE), json={"items": items}).json()["items"] == [items[1]]
    big = [{"dev": "x" * 65, "code": "y"}]
    assert c.put("/api/family/me/screen", headers=_phone(PHONE), json={"items": big}).status_code == 422


def test_an_unreadable_phone_list_admits_nobody_and_is_never_overwritten(phones):
    me.DB.write_text("{broken")
    assert me._uid_of(FULL) is None
    with pytest.raises(core.HTTPException):
        me._save({})
    assert me.DB.read_text() == "{broken"


def test_the_app_download_is_open():
    c = TestClient(core.app)
    apk = core.plugin_data("family") / "yash.apk"
    apk.unlink(missing_ok=True)
    assert c.get("/plugins/family/yash.apk").status_code == 404
    apk.write_bytes(b"PK")
    try:
        r = c.get("/plugins/family/yash.apk")
        assert r.status_code == 200 and r.content == b"PK"
    finally:
        apk.unlink()


def test_the_bridge_account_reads_the_mirror_and_writes_only_its_bus(tmp_path):
    core_dir = pathlib.Path(core.__file__).parent
    (tmp_path / "tools").mkdir()
    for f in ("mkpasswd.py", "pluginlib.py"):
        shutil.copy(core_dir / "tools" / f, tmp_path / "tools")
    (tmp_path / "config" / "mosquitto").mkdir(parents=True)
    (tmp_path / "plugins" / "tools").mkdir(parents=True)
    shutil.copytree(pathlib.Path(me.__file__).parent, tmp_path / "plugins" / "tools" / "family")
    (tmp_path / ".env").write_text("PLUGINS=family\nMQTT_PASSWORD=p1\nMQTT_FAMILY_PASSWORD=p2\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("MQTT_", "PLUGINS"))}
    run = lambda: subprocess.run([sys.executable, str(tmp_path / "tools" / "mkpasswd.py")], env=env,
                                 capture_output=True, text=True)
    assert run().returncode == 0
    dyn = json.loads((tmp_path / "config/mosquitto/dynamic-security.json").read_text())
    acls = {(a["acltype"], a["topic"]) for a in next(r for r in dyn["roles"] if r["rolename"] == "family-bridge")["acls"]}
    assert ("publishClientSend", "family/#") in acls and ("subscribePattern", "home/state/#") in acls
    assert ("publishClientSend", "home/state/#") not in acls
    b = tmp_path / "plugins/tools/family/setup/broker.json"
    for bad in ('"home/#"', '"$share/g/home/#"', '"#"'):
        b.write_text(b.read_text().replace('"family/#"', bad))
        r = run()
        assert r.returncode != 0 and "own bus only" in r.stderr, bad
        b.write_text(b.read_text().replace(bad, '"family/#"'))


def test_without_firebase_the_qr_holds_address_and_token_and_the_list_is_local(phones, monkeypatch):
    import base64
    monkeypatch.setattr(me, "CLOUD", False)
    monkeypatch.setattr(me, "server_url", lambda: "http://192.0.2.10:8765")
    c = TestClient(core.app)
    r = c.post("/api/family/pair", headers=HOUSE, json={"name": "new1"}).json()
    link, frag = r["text"].split("#")
    assert link == "http://192.0.2.10:8765/plugins/family/static/pair.html"
    data = json.loads(base64.urlsafe_b64decode(frag + "=" * (-len(frag) % 4)))
    assert data["srv"] == "http://192.0.2.10:8765" and data["tok"].startswith("yfc_") and "ct" not in data
    assert c.post("/api/family/claim", json={"code": data["tok"]}).json()["uid"] == "new1"
    got = {p["uid"]: p for p in c.get("/api/family", headers=HOUSE).json()}
    assert set(got) == {"kid", "adult", "new1"} and got["kid"]["live"] is False and got["kid"]["cloud"] is False
    assert c.get("/api/family/names", headers=HOUSE).json()[0] == {"uid": "adult", "name": "Adult"}
    assert c.get("/api/family/names", headers=_phone(FULL)).status_code == 403
    assert phones["calls"] == []
    r = c.post("/api/family/ring", headers=HOUSE, json={"name": "kid"})
    assert r.status_code == 409 and "not connected" in r.json()["detail"]
    assert c.post("/api/family/ring", headers=HOUSE, json={"name": "kid", "secs": 1000}).status_code == 422
    assert c.post("/api/family/revoke", headers=HOUSE, json={"name": "new1"}).status_code == 200
    assert phones["calls"] == [] and "new1" not in me._load()


def test_a_ring_goes_down_the_live_socket_and_the_ack_comes_back(phones, monkeypatch):
    from starlette.websockets import WebSocketDisconnect
    monkeypatch.setattr(me, "CLOUD", False)
    monkeypatch.setattr(me, "LIVE_CHECK_S", 120)                # revoke itself must close it, not the re-check
    c = TestClient(core.app)
    with pytest.raises(WebSocketDisconnect):
        with c.websocket_connect("/api/family/live", headers=_phone("yfd_unknown")) as ws:
            ws.receive_json()
    with c.websocket_connect("/api/family/live", headers=_phone(PHONE)) as ws:
        for _ in range(50):
            if me._live.get("kid"):
                break
            __import__("time").sleep(0.05)
        assert c.get("/api/family", headers=HOUSE).json()[0]["live"] is True or me._live.get("kid")
        assert me._ring("kid", 1000) == {"ok": True, "via": ["live"]}
        assert ws.receive_json() == {"cmd": "ring", "secs": 300}
        assert c.post("/api/family/stop", headers=HOUSE, json={"name": "kid"}).json()["via"] == ["live"]
        assert ws.receive_json() == {"cmd": "stop"}
        ws.send_bytes(b"binary")                                  # ignored, the link stays
        ws.send_json({"ack": 1})
        for _ in range(50):
            if me._acks.get("kid"):
                break
            __import__("time").sleep(0.05)
        assert me._acks["kid"] > 0 and "ack" not in me._load()["kid"]
        assert c.get("/api/family", headers=HOUSE).json()[1]["ack"] == me._acks["kid"]
        assert c.post("/api/family/revoke", headers=HOUSE, json={"name": "kid"}).status_code == 200
        with pytest.raises(WebSocketDisconnect) as gone:
            ws.receive_json()
        assert gone.value.code == 4401                  # the app stops its link only on this code
    assert not me._live.get("kid")


def test_with_firebase_a_ring_is_a_push_too(phones):
    assert me._ring("kid", 30) == {"ok": True, "via": ["push"]}
    assert phones["calls"][-1] == ("POST", "/ring", {"uid": "kid", "secs": 30})


def test_the_ring_rule_action(phones, monkeypatch):
    act = core.BINDING_ACTIONS["ring"]
    assert act["validate"]({"target": "kid", "secs": 999}) == {"action": "ring", "target": "kid", "cmd": "ring", "secs": 300}
    assert act["validate"]({"target": "kid"})["secs"] == 60 and act["validate"]({"target": "kid", "secs": 0})["secs"] == 5
    assert act["validate"]({"target": "kid", "cmd": "stop"})["cmd"] == "stop"
    for bad in ({"target": "nobody"}, {"target": "kid", "secs": "x"}, {"target": "Kid Two"}):
        with pytest.raises(core.HTTPException):
            act["validate"](bad)
    assert act["describe"]({"target": "kid", "secs": 30})["type"] == "family-ring"
    me._rule_rings.clear()
    monkeypatch.setattr(me, "CLOUD", False)
    with pytest.raises(core.HTTPException):
        act["run"]({"target": "kid", "secs": 30})                               # not reachable: no minute starts
    assert "kid" not in me._rule_rings
    monkeypatch.setattr(me, "CLOUD", True)
    assert act["run"]({"target": "kid", "secs": 30})["via"] == ["push"]
    assert act["run"]({"target": "kid", "secs": 30})["skipped"]                 # a flapping rule rings once a minute
    assert act["run"]({"target": "kid", "secs": 30, "_forced": True})["via"] == ["push"]
    assert act["run"]({"target": "kid", "cmd": "stop"})["via"] == ["push"]      # a stop is never held back
    src = sorted(core.DEVICES)[0]
    c = TestClient(core.app)
    body = {"target": "kid", "action": "ring", "secs": 30}
    assert c.put(f"/api/bindings/{src}/probe/single", headers=_phone(FULL), json=body).status_code == 403
    assert c.put(f"/api/bindings/{src}/probe/single", headers=HOUSE, json=body).status_code == 200
    rid = f"b|{src}|probe|single"
    assert c.post("/api/rules/run", headers=_phone(FULL), json={"id": rid}).status_code == 403
    assert c.post("/api/rules/enable", headers=_phone(FULL), json={"id": rid, "enabled": False}).status_code == 403
    assert c.post("/api/rules/delete", headers=_phone(FULL), json={"id": rid}).status_code == 403
    assert c.post("/api/rules/run", headers=HOUSE, json={"id": rid}).status_code == 200
    assert c.post("/api/rules/run", headers=HOUSE, json={"id": rid}).json()["via"] == ["push"]
    assert c.post("/api/rules/delete", headers=HOUSE, json={"id": rid}).status_code == 200


def test_the_qr_library_is_served_and_ascii():
    r = TestClient(core.app).get("/plugins/family/static/qrcode.js")
    assert r.status_code == 200 and r.content.isascii() and b"Kazuhiko Arase" in r.content


def test_a_restricted_phone_opens_only_its_two_sockets():
    assert me._allowed({}, "WS", "/ws") and me._allowed({}, "WS", "/api/family/live")
    assert not me._allowed({}, "WS", "/api/family/live/x") and not me._allowed({}, "WS", "/api/other")


def test_a_new_qr_closes_the_old_link_and_sockets_are_capped(phones, monkeypatch):
    from starlette.websockets import WebSocketDisconnect
    monkeypatch.setattr(me, "CLOUD", False)
    monkeypatch.setattr(me, "LIVE_CHECK_S", 120)
    c = TestClient(core.app)
    with c.websocket_connect("/api/family/live", headers=_phone(FULL)) as ws:
        for _ in range(50):
            if me._live.get("adult"):
                break
            __import__("time").sleep(0.05)
        _qr_code(c, "adult")
        with pytest.raises(WebSocketDisconnect) as gone:
            ws.receive_json()
        assert gone.value.code == 4401
    data = dict(me._load())
    data["adult"] = {"sha256": me._sha(FULL), "name": "Adult"}
    me._save(data)
    socks = [c.websocket_connect("/api/family/live", headers=_phone(FULL)) for _ in range(me.LIVE_MAX + 1)]
    for s in socks:
        s.__enter__()
    try:
        for _ in range(50):
            if len(me._live.get("adult", {})) == me.LIVE_MAX:
                break
            __import__("time").sleep(0.05)
        assert len(me._live["adult"]) == me.LIVE_MAX
    finally:
        for s in socks:
            try:
                s.__exit__(None, None, None)
            except Exception:  # noqa: BLE001 - the one closed as the oldest
                pass


def test_health_counts_paired_phones_only(phones, monkeypatch):
    monkeypatch.setattr(me, "CLOUD", False)
    data = dict(me._load())
    data["fresh"] = {"claim_sha": me._sha("yfc_z"), "name": "Fresh", "created": 0}
    me._save(data)
    row = me._health()[0]
    assert row["state"] == "warn" and row["args"] == ["0", "2"]
    me._save({})
    assert me._health()[0]["state"] == "ok"


def test_an_unreadable_phone_list_is_not_a_revoke_for_the_live_link(phones, monkeypatch):
    from starlette.websockets import WebSocketDisconnect
    monkeypatch.setattr(me, "CLOUD", False)
    monkeypatch.setattr(me, "LIVE_CHECK_S", 0.2)
    c = TestClient(core.app)
    with c.websocket_connect("/api/family/live", headers=_phone(PHONE)) as ws:
        assert ws.receive_json() == {"cmd": "ping"}
        me.DB.write_text("{broken")
        with pytest.raises(WebSocketDisconnect) as gone:
            for _ in range(20):
                ws.receive_json()
        assert gone.value.code == 1011
    with pytest.raises(WebSocketDisconnect) as gone:
        with c.websocket_connect("/api/family/live", headers=_phone(PHONE)) as ws:
            ws.receive_json()
    assert gone.value.code == 1011


def test_with_firebase_the_sign_in_comes_with_the_claim_not_the_qr(phones, monkeypatch):
    sent = []

    def bridge(m, p, b=None, timeout=20):
        sent.append((p, b))
        return {"ct": "custom-token"} if p == "/custom_token" else {"png": "", "chars": 1}
    monkeypatch.setattr(me, "_bridge", bridge)
    monkeypatch.setattr(me, "server_url", lambda: "https://house.example")
    c = TestClient(core.app)
    assert c.post("/api/family/pair", headers=HOUSE, json={"name": "new1"}).status_code == 200
    code = sent[-1][1]["tok"]
    assert code.startswith("yfc_")
    r = c.post("/api/family/claim", json={"code": code}).json()
    assert r["ct"] == "custom-token" and sent[-1] == ("/custom_token", {"uid": "new1"})
    assert c.post("/api/family/claim", json={"code": code}).status_code == 401


def test_a_full_phone_cannot_overwrite_a_ring_rule_and_forced_is_never_stored(phones):
    c = TestClient(core.app)
    src = sorted(core.DEVICES)[0]
    body = {"target": "kid", "action": "ring", "secs": 30, "_forced": True, "cmd": "ring"}
    assert c.put(f"/api/bindings/{src}/probe2/single", headers=HOUSE, json=body).status_code == 200
    stored = core._bindings[src]["probe2"]["single"]
    assert "_forced" not in stored
    other = {"target": sorted(core.DEVICES)[1], "action": "on", "code": "x"}
    assert c.put(f"/api/bindings/{src}/probe2/single", headers=_phone(FULL), json=other).status_code == 403
    assert core._bindings[src]["probe2"]["single"]["action"] == "ring"
    assert c.post("/api/rules/delete", headers=HOUSE, json={"id": f"b|{src}|probe2|single"}).status_code == 200


def test_a_bad_file_admits_a_bogus_token_to_the_live_socket_only_and_its_removal_heals(phones):
    c = TestClient(core.app)
    me.DB.write_text("{broken")
    assert c.get("/api/devices", headers=_phone("yfd_bogus")).status_code == 401
    assert me._token_check("yfd_bogus", "WS", "/api/family/live") is True
    assert me._token_check("yfd_bogus", "WS", "/ws") is False
    me.DB.unlink()
    assert me._load() == {} and me._cache["bad"] is False
    assert me._token_check("yfd_bogus", "WS", "/api/family/live") is False
    me._save({"kid": {"sha256": me._sha(PHONE), "name": "Kid"}})
    assert me._uid_of(PHONE) == "kid"


def test_a_claim_with_a_broken_bridge_still_hands_over_the_token(phones, monkeypatch):
    import base64

    def bridge(m, p, b=None, timeout=20):
        if p == "/custom_token":
            raise ValueError("not JSON")
        return {"png": "", "chars": 1}
    monkeypatch.setattr(me, "_bridge", bridge)
    monkeypatch.setattr(me, "CLOUD", False)
    monkeypatch.setattr(me, "server_url", lambda: "https://house.example")
    c = TestClient(core.app)
    frag = c.post("/api/family/pair", headers=HOUSE, json={"name": "new1"}).json()["text"].split("#")[1]
    code = json.loads(base64.urlsafe_b64decode(frag + "=" * (-len(frag) % 4)))["tok"]
    monkeypatch.setattr(me, "CLOUD", True)
    r = c.post("/api/family/claim", json={"code": code})
    assert r.status_code == 200 and r.json()["no_cloud"] is True and r.json()["tok"].startswith("yfd_")


def _fake_builder(monkeypatch, states=None, fail_polls=0):
    """The build plug-in's job functions faked: AppBuild itself is the real one."""
    bm = sys.modules["yashome_plugins.build"]
    calls = {"submit": [], "polls": 0, "dropped": []}
    states = states or [{"state": "done"}]

    def job(jid):
        calls["polls"] += 1
        if calls["polls"] <= fail_polls:
            raise OSError("builder restarting")
        return states.pop(0) if len(states) > 1 else states[0]

    def submit_apk(name, project, password, keystore=None, google_services=None, app_id=None, alias="home"):
        calls["submit"].append((name, project, password, keystore, google_services, app_id, alias))
        return f"a{len(calls['submit'])}"
    monkeypatch.setattr(bm, "submit_apk", submit_apk)
    monkeypatch.setattr(bm, "job", job)
    monkeypatch.setattr(bm, "artifact", lambda jid, name: {"release.keystore": b"NEWKEY", "app.apk": b"PK-APK"}[name])
    monkeypatch.setattr(bm, "drop_artifact", lambda jid, name: calls["dropped"].append((jid, name)))
    monkeypatch.setattr(bm.AppBuild, "POLL_S", 0.01)
    return calls


def _settle(c, path, want):
    for _ in range(300):
        st = c.get(path, headers=HOUSE).json()
        if st.get("state") == want and not st.get("busy"):
            return st
        __import__("time").sleep(0.02)
    raise AssertionError(c.get(path, headers=HOUSE).json())


def test_the_family_app_is_built_with_the_house_key_made_once(phones, monkeypatch):
    calls = _fake_builder(monkeypatch)
    me._app_holder.clear()
    st_dir = core.plugin_state("family")
    for f in ("app.keystore", "app.keystore.pass", "yash.apk"):
        (st_dir / f).unlink(missing_ok=True)
    c = TestClient(core.app)
    assert c.post("/api/family/app/build", headers=_phone(FULL)).status_code == 403
    assert c.get("/api/family/app/build", headers=_phone(FULL)).status_code == 403
    assert c.post("/api/family/app/build", headers=HOUSE).json()["new_key"] is True
    st = _settle(c, "/api/family/app/build", "done")
    assert st["apk"] and st["key"] and calls["dropped"] == [("a1", "release.keystore")]
    assert (st_dir / "app.keystore").read_bytes() == b"NEWKEY"
    assert c.get("/plugins/family/yash.apk").content == b"PK-APK"
    name, project, password, key, gs, app_id, alias = calls["submit"][0]
    assert name == "yash-app" and project == me.APP_DIR and key is None and alias == "home"
    assert c.post("/api/family/app/build", headers=HOUSE).json()["new_key"] is False
    _settle(c, "/api/family/app/build", "done")
    assert calls["submit"][1][3] == b"NEWKEY" and calls["submit"][1][2] == password
    for f in ("app.keystore", "app.keystore.pass", "yash.apk"):
        (st_dir / f).unlink(missing_ok=True)


def test_without_the_build_plugin_the_app_build_says_so(monkeypatch):
    monkeypatch.delitem(sys.modules, "yashome_plugins.build", raising=False)
    me._app_holder.clear()
    r = TestClient(core.app).post("/api/family/app/build", headers=HOUSE)
    assert r.status_code == 503 and "build" in r.json()["detail"]
    me._app_holder.clear()


def test_widgets_get_their_channels_state_when_it_changes(phones, monkeypatch):
    c = TestClient(core.app)
    seen, hidden = phones["seen"], phones["hidden"]
    items = [{"dev": seen, "code": "state"}, {"dev": hidden, "code": "state"}, {"dev": "nope", "code": "x"},
             {"dev": seen, "code": "state"}]
    r = c.put("/api/family/me/widgets", headers=_phone(PHONE), json={"items": items})
    assert r.json()["items"] == [{"dev": seen, "code": "state"}]          # rights, existing devices, once
    assert c.put("/api/family/me/widgets", headers=HOUSE, json={"items": []}).status_code == 404
    assert c.put("/api/family/me/widgets", headers=_phone(PHONE), json={"items": [items[0]] * 41}).status_code == 422
    sent, tickles = [], []
    monkeypatch.setattr(me, "_send_live", lambda uid, msg: sent.append((uid, msg)) or True)
    monkeypatch.setattr(core, "_status_copy", lambda dev, default: {"online": True, "values": {"state": state["v"]}})
    state = {"v": True}
    me._widget_sent.clear()
    me._widget_tick()
    assert [(u, {k: v for k, v in m.items() if k != "t"}) for u, m in sent] == [
        ("kid", {"cmd": "state", "values": {seen: {"online": True, "state": True}}})]
    assert sent[0][1]["t"] > 0                                              # the house time orders the updates
    me._widget_tick()
    assert len(sent) == 1                                                   # nothing changed: nothing sent
    state["v"] = False
    me._widget_tick()
    assert sent[-1][1]["values"][seen]["state"] is False
    monkeypatch.setattr(me, "_send_live", lambda uid, msg: False)          # the app screen is not open
    monkeypatch.setattr(me, "_bridge", lambda m, p, b=None, timeout=20: tickles.append((p, b)) or {"id": "x"})
    monkeypatch.setitem(me._settings, "widget_push", False)
    state["v"] = True
    me._widget_tick()
    assert tickles == []                                                    # the house did not allow it
    monkeypatch.setitem(me._settings, "widget_push", True)
    monkeypatch.setattr(me, "WIDGET_INSTANT", False)                       # the old rule: only a lock is instant
    me._widget_tick()
    state["v"] = False
    me._widget_tick()                                                       # within the gap: held back
    assert tickles == [("/tickle", {"uid": "kid", "priority": "normal"})]   # a tickle carries no data at all
    monkeypatch.setattr(me, "_is_lock", lambda dev: True)                   # a lock's state is wanted at once
    state["v"] = True
    me._tickled["kid"] = time.time() - me.TICKLE_HIGH_GAP_S - 1
    me._widget_tick()
    assert tickles[-1] == ("/tickle", {"uid": "kid", "priority": "high"})
    monkeypatch.setattr(me, "CLOUD", False)
    me._tickled.clear(), me._tickle_open.clear()
    me._widget_tick()
    n = len(tickles)
    state["v"] = False
    me._widget_tick()
    assert len(tickles) == n                                                # no cloud, no tickle


def test_a_failed_tickle_is_retried_and_one_phone_never_blocks_another(phones, monkeypatch):
    seen = phones["seen"]
    monkeypatch.setattr(core, "_status_copy", lambda dev, default: {"online": True, "values": {"state": True}})
    data = dict(me._load())
    data["kid"] = {**data["kid"], "widgets": [{"dev": seen, "code": "state"}]}
    data["adult"] = {**data["adult"], "widgets": [{"dev": seen, "code": "state"}]}
    me._save(data)
    monkeypatch.setattr(me, "_send_live", lambda uid, msg: False)
    monkeypatch.setitem(me._settings, "widget_push", True)
    calls = []

    def bridge(m, p, b=None, timeout=20):
        calls.append(b["uid"])
        if len(calls) == 1:
            raise core.HTTPException(502, "no token yet")                  # the first phone fails ...
        return {"id": "x"}
    monkeypatch.setattr(me, "_bridge", bridge)
    me._widget_sent.clear()
    me._widget_tick()
    assert len(calls) == 2                                                  # ... the second still gets its tickle
    first = calls[0]
    assert not me._tickle_open.get(first) and me._tickle_open.get(calls[1])
    me._tickled[first] = 0
    me._widget_tick()
    assert calls[-1] == first and me._tickle_open.get(first)               # tried again after the gap


def test_a_phone_pulls_what_changed_once_over_https(phones, monkeypatch):
    c = TestClient(core.app)
    seen = phones["seen"]
    state = {"v": True}
    monkeypatch.setattr(core, "_status_copy", lambda dev, default: {"online": True, "values": {"state": state["v"]}})
    c.put("/api/family/me/widgets", headers=_phone(PHONE), json={"items": [{"dev": seen, "code": "state"}]})
    assert c.get("/api/family/me/pull", headers=HOUSE).status_code == 404                      # not a family phone
    me._tickle_open["kid"] = True
    r = c.get("/api/family/me/pull", headers=_phone(PHONE)).json()
    assert r["state"] == {seen: {"online": True, "state": True}} and r["cmds"] == [] and r["t"] > 0
    assert "kid" not in me._tickle_open                                                          # the tickle was answered
    assert c.get("/api/family/me/pull", headers=_phone(PHONE)).json()["state"] == r["state"]      # not acknowledged: the same change comes again
    assert c.get(f"/api/family/me/pull?ack={r['t']}", headers=_phone(PHONE)).json()["state"] == {}   # applied: nothing changed since
    state["v"] = False
    r = c.get("/api/family/me/pull", headers=_phone(PHONE)).json()
    assert r["state"][seen]["state"] is False
    assert c.get("/api/family/me/pull?all=1", headers=_phone(PHONE)).json()["state"][seen]["state"] is False       # the whole state on request
    me._pending_cmds["kid"] = [{"cmd": "update", "code": 99}]
    assert c.get("/api/family/me/pull", headers=_phone(PHONE)).json()["cmds"] == [{"cmd": "update", "code": 99}]
    assert c.get("/api/family/me/pull", headers=_phone(PHONE)).json()["cmds"] == []               # handed over once


def test_a_pull_names_the_address_for_the_phones_only_when_the_family_page_sets_one(phones, monkeypatch):
    c = TestClient(core.app)
    monkeypatch.setattr(me, "_settings", {})
    assert "srv" not in c.get("/api/family/me/pull", headers=_phone(PHONE)).json()              # the house's own LAN default: a typed VPN address stays
    monkeypatch.setattr(me, "_settings", {"server_url": "https://house.example/"})
    assert c.get("/api/family/me/pull", headers=_phone(PHONE)).json()["srv"] == "https://house.example"   # the app moves to it (0.32)


def test_an_update_waits_for_the_pull_when_no_live_link_is_open(phones, tmp_path, monkeypatch):
    monkeypatch.setattr(me, "_apk_file", lambda: _apk(tmp_path, 31))
    tickles = []
    monkeypatch.setattr(me, "_send_live", lambda uid, msg: False)
    monkeypatch.setattr(me, "_bridge", lambda m, p, b=None, timeout=20: tickles.append((p, b)) or {"id": "x"})
    meta = me._apk_meta()
    assert me._send_update("kid", meta) is True
    assert tickles == [("/tickle", {"uid": "kid", "priority": "high"})] and me._pending_cmds["kid"][0]["code"] == 31
    c = TestClient(core.app)
    cmds = c.get("/api/family/me/pull?v=30", headers=_phone(PHONE)).json()["cmds"]
    assert cmds[0]["cmd"] == "update" and cmds[0]["path"] == "/plugins/family/yash.apk" and me._versions["kid"] == 30
    monkeypatch.setattr(me, "CLOUD", False)
    assert me._send_update("kid", meta) is False                                                 # no cloud, no live link: nothing can be sent


def test_a_phone_note_goes_to_the_house_log_and_changes_nothing_else(phones, people, monkeypatch):
    lines = []
    monkeypatch.setattr(core.log, "info", lambda m, *a: lines.append(m))
    c = TestClient(core.app)
    monkeypatch.setattr(me, "_notes", {})
    assert c.post("/api/family/me/note", headers=HOUSE, json={"text": "x"}).status_code == 404
    assert c.post("/api/family/me/note", headers=_phone(FULL), json={"text": ""}).status_code == 422
    assert c.post("/api/family/me/note", headers=_phone(FULL), json={"text": "x" * 201}).status_code == 422
    assert c.post("/api/family/me/note", headers=_phone(PHONE), json={"text": "x"}).status_code in (401, 403)   # restricted
    assert c.post("/api/family/me/note", headers=_phone(FULL), json={"text": "auto-rotate\nON"}).json() == {"ok": True}
    assert "[family] note adult: auto-rotate ON" in lines and "adult" not in me._net_home
    for _ in range(me.NOTE_MAX - 1):
        assert c.post("/api/family/me/note", headers=_phone(FULL), json={"text": "x"}).status_code == 200
    assert c.post("/api/family/me/note", headers=_phone(FULL), json={"text": "x"}).status_code == 429   # per phone, per hour


def test_a_network_report_is_a_state_home_holds_until_a_report_says_otherwise(phones, people, monkeypatch):
    _wifi(monkeypatch, gateways={"192.0.2.1"})
    c = TestClient(core.app)
    assert c.post("/api/family/me/report", headers=HOUSE, json={"gw": "192.0.2.1"}).status_code == 404
    assert c.post("/api/family/me/report", headers=_phone(PHONE), json={"gw": "192.0.2.1", "ssid": "x", "v": 30}).json() == {"ok": True}
    assert me._net_home["kid"][0] is True and me._versions["kid"] == 30
    me._started = 0.0
    t = time.time()
    me._lan_seen.clear()
    me._presence_tick(t)
    assert core.get_status("person_kid")["values"]["home"] is True
    me._presence_tick(t + 5 * me.PRESENCE_GRACE_S)                                              # hours without a report: still home
    assert core.get_status("person_kid")["values"]["home"] is True
    c.post("/api/family/me/report", headers=_phone(PHONE), json={"gw": ""})                       # left the Wi-Fi: the network is gone
    assert me._net_home["kid"][0] is False
    me._presence_tick(t + 6 * me.PRESENCE_GRACE_S)
    me._presence_tick(t + 8 * me.PRESENCE_GRACE_S)
    assert core.get_status("person_kid")["values"]["home"] is False
    me._net_home["kid"] = [True, t]                                                               # a home report older than 24 h is not believed
    me._lan_seen.clear()
    me._presence_tick(t + me.NET_HOME_MAX_S + 10)
    assert core.get_status("person_kid")["values"]["home"] is False


def test_a_live_socket_from_a_home_address_does_not_undo_a_newer_away_report(phones, people, monkeypatch):
    _wifi(monkeypatch, gateways={"192.0.2.1"})
    monkeypatch.setattr(me, "_is_home_addr", lambda host: True)
    me._lan_seen.clear(), me._away_since.clear()
    c = TestClient(core.app)
    with c.websocket_connect("/api/family/live", headers=_phone(PHONE)) as ws:
        assert "kid" in me._lan_seen                                                              # the socket alone says home
        ws.send_json({"gw": ""})                                                                  # an away report over the same link
        ws.send_json({"ack": 1})                                                                  # a later frame must not flip it back
        ws.send_json({"ack": 1})
        assert "kid" in me._away_since and "kid" not in me._lan_seen
        c.get("/api/family/me/pull", headers={**_phone(PHONE), "X-Net-Gw": ""})                   # an away pull keeps it away
        assert "kid" not in me._lan_seen
        c.get("/api/family/me/pull", headers={**_phone(PHONE), "X-Net-Gw": "192.0.2.1"})          # a home pull says otherwise
        assert "kid" not in me._away_since and "kid" in me._lan_seen
    me._away_since["kid"] = 1.0
    me._lan_seen.clear()
    with c.websocket_connect("/api/family/live", headers=_phone(PHONE)):
        pass
    assert "kid" not in me._lan_seen                                                              # the connect and the close respect it too


def test_the_home_hold_is_24_hours_and_survives_a_restart(phones, people, monkeypatch, tmp_path):
    assert me.NET_HOME_MAX_S == 24 * 3600
    f = tmp_path / "net_home.json"
    monkeypatch.setattr(me, "_net_file", lambda: f)
    t = time.time()
    f.write_text(json.dumps({"kid": [True, t], "bad1": "x", "bad2": [1, t], "bad3": [True]}))
    me._net_load()                                                                               # what a restart reads back
    assert me._net_home == {"kid": [True, t]}                                                    # entries of another shape are not believed
    me._started = 0.0
    me._lan_seen.clear()
    me._presence_tick(t + me.NET_HOME_MAX_S - 10)
    assert core.get_status("person_kid")["values"]["home"] is True
    me._presence_tick(t + me.NET_HOME_MAX_S + 10 + me.PRESENCE_GRACE_S)                          # past the hour and the grace: away
    assert core.get_status("person_kid")["values"]["home"] is False
    f.write_text("[1, 2]")
    me._net_home.clear()
    me._net_load()                                                                               # a file of the wrong shape is ignored
    assert me._net_home == {}


def test_rights_cut_and_a_live_reconnect(phones, monkeypatch):
    seen, ctl = phones["seen"], phones["ctl"]
    monkeypatch.setattr(core, "_status_copy", lambda dev, default: {"online": True, "values": {"state": True}})
    data = dict(me._load())
    data["kid"] = {**data["kid"], "widgets": [{"dev": seen, "code": "state"}, {"dev": ctl, "code": "state"}]}
    me._save(data)
    sent = []
    monkeypatch.setattr(me, "_send_live", lambda uid, msg: sent.append((uid, msg)) or True)
    me._widget_sent.clear()
    me._widget_tick()
    assert set(sent[-1][1]["values"]) == {seen, ctl}
    data = dict(me._load())
    data["kid"] = {**data["kid"], "rights": {seen: "view"}}                  # Rights now hide ctl
    me._save(data)
    me._widget_sent.pop("kid")                                             # as a live reconnect does
    me._widget_tick()
    assert set(sent[-1][1]["values"]) == {seen}


def test_the_same_phone_paired_again_keeps_its_entry_and_its_old_token_dies(phones, monkeypatch):
    c = TestClient(core.app)
    monkeypatch.setattr(me, "CLOUD", False)
    dev = "and-0123456789abcdef"
    tok1 = c.post("/api/family/claim", json={"code": _qr_code(c, "phone_1", full=True), "device_id": dev}).json()["tok"]
    assert "rights" not in me._load()["phone_1"]                              # full
    r = c.post("/api/family/claim", json={"code": _qr_code(c, "phone_2"), "device_id": dev}).json()
    assert r["uid"] == "phone_1" and "phone_2" not in me._load()             # the QR's new name did not stay
    assert me._load()["phone_1"]["rights"] == {}                            # the restricted QR's rights, not the old full ones
    assert "fresh" not in me._load()["phone_1"]
    assert me._uid_of(r["tok"]) == "phone_1" and me._uid_of(tok1) is None
    assert me._load()["phone_1"]["device_id"] == dev
    other = c.post("/api/family/claim", json={"code": _qr_code(c, "phone_3"), "device_id": "and-fedcba9876543210"}).json()
    assert other["uid"] == "phone_3"                                           # another phone, its own entry
    assert c.post("/api/family/claim", json={"code": "yfc_x", "device_id": "not-an-id"}).status_code == 422
    _qr_code(c, "phone_4")
    code = _qr_code(c, "phone_4")                                            # a lost QR made again: still new
    r = c.post("/api/family/claim", json={"code": code, "device_id": dev}).json()
    assert r["uid"] == "phone_1"
    code = _qr_code(c, "phone_3")                                            # a listed phone's New QR
    assert c.post("/api/family/claim", json={"code": code, "device_id": dev}).status_code == 409
    assert "phone_3" in me._load() and me._load()["phone_1"]["sha256"] == me._sha(r["tok"])


def test_an_old_app_without_an_id_still_pairs_and_is_flagged(phones, monkeypatch):
    c = TestClient(core.app)
    monkeypatch.setattr(me, "CLOUD", False)
    assert c.post("/api/family/claim", json={"code": _qr_code(c, "old1")}).status_code == 200
    rows = {p["uid"]: p for p in c.get("/api/family", headers=HOUSE).json()}
    assert rows["old1"]["old_app"] is True and rows["kid"]["old_app"] is True


def test_delete_takes_the_rules_that_ring_it_and_a_firebase_only_row(phones, monkeypatch):
    c = TestClient(core.app)
    src = sorted(core.DEVICES)[0]
    assert c.put(f"/api/bindings/{src}/probe/single", headers=HOUSE, json={"target": "kid", "action": "ring"}).status_code == 200
    assert c.put(f"/api/bindings/{src}/probe/double", headers=HOUSE, json={"target": "adult", "action": "ring"}).status_code == 200
    assert c.post("/api/family/revoke", headers=_phone(FULL), json={"name": "kid"}).status_code == 403
    monkeypatch.setattr(core, "TOKEN_CHECKS", core.TOKEN_CHECKS + [lambda tok, m, path: tok == "another-key"])
    assert c.post("/api/family/revoke", headers=_phone("another-key"), json={"name": "kid"}).status_code == 403
    assert c.post("/api/family/revoke", headers=HOUSE, json={"name": "kid"}).json() == {"ok": True, "rules": 1}
    assert "single" not in core._bindings.get(src, {}).get("probe", {}) and "kid" not in me._load()
    assert core._bindings[src]["probe"]["double"]["target"] == "adult"            # another phone's rule stays
    assert ("POST", "/revoke", {"uid": "kid"}) in phones["calls"]
    assert c.post("/api/family/revoke", headers=HOUSE, json={"name": "ghost"}).status_code == 200
    assert ("POST", "/revoke", {"uid": "ghost"}) in phones["calls"]


def test_a_rename_keeps_the_phones_rights_screen_and_widgets(phones):
    data = me._load()
    data["kid"] = {**data["kid"], "rights": {"lamp_old": "view"}, "screen": [{"dev": "lamp_old", "code": "s"}],
                   "widgets": [{"dev": "lamp_old", "code": "s"}, {"dev": "x", "code": "y"}]}
    me._save(data)
    me._widget_sent["kid"] = {"lamp_old": {"s": 1}}
    me._rights_rename("lamp_old", "lamp_new")
    assert "kid" not in me._widget_sent                              # the whole state goes out again
    kid = me._load()["kid"]
    assert kid["rights"] == {"lamp_new": "view"} and kid["screen"][0]["dev"] == "lamp_new"
    assert [w["dev"] for w in kid["widgets"]] == ["lamp_new", "x"]


@pytest.fixture
def people():
    me._lan_seen.clear(), me._person_state.clear()
    yield
    me._presence_forget()


def test_a_phone_on_the_home_network_is_at_home_and_the_event_follows(phones, people):
    me._started = 0.0
    t = 1_000_000.0
    me._lan_seen["kid"] = t
    me._presence_tick(t)
    st = core.get_status("person_kid")
    assert st["values"]["home"] is True and "last_event" not in st          # the first reading is no arrival
    me._presence_tick(t + me.PRESENCE_GRACE_S - 1)
    assert core.get_status("person_kid")["values"]["home"] is True          # within the grace: still home
    me._presence_tick(t + me.PRESENCE_GRACE_S + 1)
    st = core.get_status("person_kid")
    assert st["values"]["home"] is False and st["last_event"]["value"] == "departure"
    me._lan_seen["kid"] = t + 2000
    me._presence_tick(t + 2001)
    assert core.get_status("person_kid")["last_event"]["value"] == "arrival"
    assert "person_adult" in core.DEVICES                                    # every paired phone has its device


def test_a_restart_does_not_fake_an_absence_or_an_arrival(phones, people):
    me._started = 1_000_000.0
    me._presence_tick(1_000_100.0)                  # just started, no link yet: nothing is published
    assert "home" not in core.get_status("person_kid").get("values", {})
    me._lan_seen["kid"] = 1_000_200.0
    me._presence_tick(1_000_201.0)
    assert core.get_status("person_kid")["values"]["home"] is True and "last_event" not in core.get_status("person_kid")


def test_a_revoked_phone_loses_its_presence_device(phones, people):
    me._started = 0.0
    me._presence_tick(2_000_000.0)
    assert "person_kid" in core.DEVICES
    me.DB.write_text(json.dumps({"adult": {"sha256": me._sha(FULL), "name": "Adult"}}))
    me._cache["mtime"] = None
    me._presence_tick(2_000_001.0)
    assert "person_kid" not in core.DEVICES and "person_adult" in core.DEVICES
    assert "kid" not in me._person_state


@pytest.mark.parametrize("host, home", [("192.0.2.9", True), ("::ffff:192.0.2.5", True), ("198.51.100.3", False),
                                         ("8.8.8.8", False), ("not-an-address", False), ("", False)])
def test_only_a_home_address_counts(host, home, monkeypatch):
    monkeypatch.setattr(me, "HOME_NETS", [me.ipaddress.ip_network("192.0.2.0/24")])
    assert me._is_home_addr(host) is home


def test_the_wifi_gateway_the_app_reports_counts_only_when_it_is_the_house_router(monkeypatch, people):
    _wifi(monkeypatch, gateways={"192.0.2.1"})
    assert me._note_gateway("kid", "192.0.2.1") is True and me._lan_seen["kid"] > 0
    me._lan_seen.clear()
    for bad in ("198.51.100.1", "", None, 5, "192.0.2.1x"):
        assert me._note_gateway("kid", bad) is False
    assert "kid" not in me._lan_seen


def test_the_wifi_name_must_match_too_when_the_house_sets_it(monkeypatch, people):
    _wifi(monkeypatch, gateways={"192.0.2.1"})
    _wifi(monkeypatch, ssids={"house-wifi"})
    monkeypatch.setattr(me, "_reported", {})
    assert me._note_gateway("kid", "192.0.2.1", "house-wifi") is True
    me._lan_seen.clear()
    for gw, ssid in (("192.0.2.1", "elsewhere"), ("192.0.2.1", ""), ("192.0.2.1", None), ("198.51.100.1", "house-wifi")):
        assert me._note_gateway("kid", gw, ssid) is False, (gw, ssid)         # the gateway alone is not enough
    assert "kid" not in me._lan_seen
    _wifi(monkeypatch, ssids=set())
    assert me._note_gateway("kid", "192.0.2.1", None) is True                  # no names configured: the gateway counts as before


def test_the_phones_own_wifi_address_counts_with_the_name_not_the_socket(monkeypatch, people):
    _wifi(monkeypatch, gateways=set())
    monkeypatch.setattr(me, "HOME_NETS", [me.ipaddress.ip_network("192.0.2.0/24")])
    _wifi(monkeypatch, ssids={"house-wifi"})
    monkeypatch.setattr(me, "_reported", {})
    assert me._note_gateway("kid", "192.0.2.1", "house-wifi", "192.0.2.77") is True        # its Wi-Fi address in the house subnet + the name
    me._lan_seen.clear()
    for gw, ssid, ip in (("192.0.2.1", "elsewhere", "192.0.2.77"),        # the same subnet in another place: the name differs
                         ("192.0.2.1", "", "192.0.2.77"),                 # no location permission: no name, no home
                         ("198.51.100.1", "house-wifi", "198.51.100.40"),  # the right name on a foreign subnet
                         ("", "house-wifi", ""),                          # off Wi-Fi
                         ("", "house-wifi", "203.0.113.7")):                 # a VPN's address is never a Wi-Fi address
        assert me._note_gateway("kid", gw, ssid, ip) is False, (gw, ssid, ip)
    assert "kid" not in me._lan_seen


def test_a_change_of_the_reported_network_is_logged_once(monkeypatch, people, caplog):
    import logging
    _wifi(monkeypatch, gateways={"192.0.2.1"})
    _wifi(monkeypatch, ssids=set())
    monkeypatch.setattr(me, "_reported", {})
    with caplog.at_level(logging.INFO):
        me._note_gateway("kid", "192.0.2.1", "w1")
        me._note_gateway("kid", "192.0.2.1", "w1")
        me._note_gateway("kid", "198.51.100.9", "w2")
    lines = [r.getMessage() for r in caplog.records if "reports Wi-Fi gateway" in r.getMessage()]
    assert len(lines) == 2 and "'w1'" in lines[0] and "not the house network" in lines[1]


def test_the_report_carries_the_ssid_to_the_check(monkeypatch, people):
    seen = []
    monkeypatch.setattr(me, "_note_gateway", lambda uid, gw, ssid=None: seen.append((uid, gw, ssid)))
    monkeypatch.setattr(me, "_note_gateway", lambda uid, gw, ssid=None, wifi_ip=None, ssid_known=True: seen.append((uid, gw, ssid, wifi_ip)))
    me._note_report("kid", {"gw": "192.0.2.1", "ssid": "house-wifi", "wifi_ip": "192.0.2.77", "v": 33})
    assert seen == [("kid", "192.0.2.1", "house-wifi", "192.0.2.77")]


def _axml(code, name):
    """A tiny binary AndroidManifest.xml: <manifest versionCode=code versionName=name>."""
    strs = ["manifest", "versionCode", "versionName", name]
    pool = b"".join(struct.pack("<H", len(x)) + x.encode("utf-16-le") + b"\0\0" for x in strs)
    offs, o = [], 0
    for x in strs:
        offs.append(o)
        o += 2 + 2 * len(x) + 2
    pool += b"\0" * (-len(pool) % 4)
    start = 28 + 4 * len(strs)
    sp = struct.pack("<HHIIIIII", 1, 28, start + len(pool), len(strs), 0, 0, start, 0) \
        + b"".join(struct.pack("<I", x) for x in offs) + pool
    attrs = struct.pack("<iiiHBBI", -1, 1, -1, 8, 0, 0x10, code) + struct.pack("<iiiHBBI", -1, 2, 3, 8, 0, 3, 3)
    st = struct.pack("<HHIII", 0x102, 16, 16 + 20 + len(attrs), 1, 0xFFFFFFFF) \
        + struct.pack("<iiHHHHHH", -1, 0, 20, 20, 2, 0, 0, 0) + attrs
    body = sp + st
    return struct.pack("<HHI", 3, 8, 8 + len(body)) + body


def _apk(tmp, code, name="1.2.3"):
    f = tmp / "yash.apk"
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("AndroidManifest.xml", _axml(code, name))
    return f


def test_the_apk_version_is_read_from_its_manifest(tmp_path, monkeypatch):
    f = _apk(tmp_path, 31)
    monkeypatch.setattr(me, "_apk_file", lambda: f)
    meta = me._apk_meta()
    assert (meta["code"], meta["name"], meta["size"]) == (31, "1.2.3", f.stat().st_size)
    assert meta["sha256"] == hashlib.sha256(f.read_bytes()).hexdigest()
    f.write_bytes(b"not a zip")
    assert me._apk_meta() is None                                  # unreadable: no update goes out


def test_the_app_row_gets_the_built_version(tmp_path, monkeypatch):
    monkeypatch.setattr(me, "_apk_file", lambda: None)
    c = TestClient(core.app)
    assert "apk_name" not in c.get("/api/family/app/build", headers=HOUSE).json()
    f = _apk(tmp_path, 31)
    monkeypatch.setattr(me, "_apk_file", lambda: f)
    r = c.get("/api/family/app/build", headers=HOUSE).json()
    assert (r["apk_name"], r["apk_code"]) == ("1.2.3", 31)


def test_only_the_dashboard_updates_and_only_an_older_phone_gets_the_command(phones, people, tmp_path, monkeypatch):
    monkeypatch.setattr(me, "_apk_file", lambda: _apk(tmp_path, 31))
    sent = []
    monkeypatch.setattr(me, "_send_live", lambda uid, msg: sent.append((uid, msg)) or True)
    me._versions.clear()
    me._versions.update(kid=30, adult=31)
    c = TestClient(core.app)
    assert c.post("/api/family/update", headers=_phone(FULL), json={}).status_code == 403
    r = c.post("/api/family/update", headers=HOUSE, json={}).json()
    assert r["sent"] == ["kid"] and r["skipped"] == ["adult"] and r["code"] == 31
    uid, msg = sent[0]
    assert uid == "kid" and msg["cmd"] == "update" and msg["code"] == 31 and msg["path"] == "/plugins/family/yash.apk"
    assert len(msg["sha256"]) == 64 and msg["size"] > 0
    assert c.post("/api/family/update", headers=HOUSE, json={"name": "nobody"}).status_code == 404
    me._versions.pop("kid")                                        # an app that never reported: nothing is sent
    assert c.post("/api/family/update", headers=HOUSE, json={"name": "kid"}).json()["sent"] == []


def test_an_automatic_update_is_rate_limited(phones, tmp_path, monkeypatch):
    """An older app is told of the built one by itself (the phone still asks before installing), at most once in UPDATE_GAP_S."""
    monkeypatch.setattr(me, "_apk_file", lambda: _apk(tmp_path, 31))
    calls = []
    monkeypatch.setattr(me, "_send_update", lambda uid, meta: calls.append(uid))
    me._update_sent.clear()
    assert me.AUTO_UPDATE is True
    me._note_report("kid", {"v": True})                           # a bool is no version
    me._note_report("kid", {"v": 31})                             # up to date
    assert calls == []
    me._note_report("kid", {"v": 30})
    import time as _t
    _t.sleep(0.2)
    assert calls == ["kid"]
    me._update_sent["kid"] = _t.time()
    me._note_report("kid", {"v": 30})
    _t.sleep(0.2)
    assert calls == ["kid"]                                         # within the gap: once


def test_the_family_list_says_who_is_home(phones, people):
    c = TestClient(core.app)
    assert c.get("/api/family", headers=HOUSE).json()[0]["home"] is None            # nothing published yet
    me._person_state["kid"], me._lan_seen["kid"] = True, 1_700_000_000.0
    row = [p for p in c.get("/api/family", headers=HOUSE).json() if p["uid"] == "kid"][0]
    assert row["home"] is True and row["home_ts"] == 1_700_000_000_000


def test_a_phone_without_a_live_link_borrows_a_presence_device(phones, people, monkeypatch):
    monkeypatch.setitem(core.DEVICES, "presence", {"id": "presence", "name": "Phones", "transport": "presence"})
    c = TestClient(core.app)
    assert c.put("/api/family/kid/presence", headers=HOUSE, json={"device": "nope"}).status_code == 400
    assert c.put("/api/family/kid/presence", headers=_phone(FULL), json={"device": "presence"}).status_code in (401, 403)
    assert c.put("/api/family/kid/presence", headers=HOUSE, json={"device": "presence"}).json() == {"uid": "kid", "presence": "presence"}
    assert [p for p in c.get("/api/family", headers=HOUSE).json() if p["uid"] == "kid"][0]["presence"] == "presence"
    assert {"id": "presence", "name": "Phones"} in c.get("/api/family/presence/devices", headers=HOUSE).json()
    real = core.status_copy
    shown = {"home": True}
    monkeypatch.setattr(core, "status_copy",
                        lambda dev, default=None: {"values": dict(shown)} if dev == "presence" else real(dev, default))
    me._started = 0.0
    me._lan_seen.clear(), me._person_state.clear()
    me._presence_tick(3_000_000.0)
    assert me._person_state["kid"] is True                  # the device says home: no live link needed
    shown["home"] = False
    me._presence_tick(3_000_000.0 + me.PRESENCE_GRACE_S + 1)
    assert me._person_state["kid"] is False                 # and after the grace, away


def test_ask_the_house_and_push_to_talk_are_for_the_house_and_full_access_phones(phones, monkeypatch):
    vm = sys.modules["yashome_plugins.voice"]
    monkeypatch.setattr(vm, "_vad_post", lambda path, body, timeout=25.0: {"said": "ok"})
    c = TestClient(core.app)
    for path, body in (("/api/voice/ask", {"text": "light"}), ("/api/voice/ask/confirm", {"token": "t", "yes": False}),
                       ("/api/voice/chat", {"text": "hi"}), ("/api/voice/tts", {"text": "hi"}), ("/api/voice/say", {"text": "hi", "target": "x"})):
        assert c.post(path, headers=_phone(PHONE), json=body).status_code == 403, path          # rights of one device: refused by the core
    assert c.post("/api/voice/ask", headers=_phone(FULL), json={"text": "light"}).status_code == 200
    assert c.post("/api/voice/ask", headers=HOUSE, json={"text": "light"}).status_code == 200
    assert c.post("/api/voice/say", headers=_phone(FULL), json={"text": "hi", "target": "x"}).status_code == 403   # the speakers: the house only (no use_route)
    assert c.post("/api/voice/ptt?sat=x", headers=_phone(PHONE), content=b"\x00\x00").status_code == 403


def test_every_report_of_the_app_is_announced_for_the_voice_card(monkeypatch, people):
    seen = []
    monkeypatch.setattr(me, "_announce_seen", lambda uid: seen.append(uid))
    me._note_report("kid", {"gw": "198.51.100.1", "v": 34})
    assert seen == ["kid"]


def test_every_pull_is_a_network_report_too(phones, people, monkeypatch):
    _wifi(monkeypatch, gateways={"192.0.2.1"})
    _wifi(monkeypatch, ssids={"house-wifi"})
    c = TestClient(core.app)
    pull = lambda **h: c.get("/api/family/me/pull", headers={**_phone(PHONE), **h})      # noqa: E731
    pull(**{"X-Net-Gw": "192.0.2.1", "X-Net-Ssid": "house-wifi", "X-Net-Ssid-Known": "1"})
    assert me._net_home["kid"][0] is True
    pull(**{"X-Net-Gw": "192.0.2.1", "X-Net-Ssid": "other", "X-Net-Ssid-Known": "1"})            # the same address, another name: away
    assert me._net_home["kid"][0] is False
    pull(**{"X-Net-Gw": "192.0.2.1", "X-Net-Ssid": "", "X-Net-Ssid-Known": "0"})                  # no location access: the address alone
    assert me._net_home["kid"][0] is True
    pull(**{"X-Net-Gw": "", "X-Net-Ssid-Known": "0"})                                              # left the Wi-Fi: the next pull says so
    assert me._net_home["kid"][0] is False
    assert me.NET_HOME_MAX_S == 24 * 3600                                                          # only a day without contact drops home


def test_an_unanswered_tickle_backs_off_and_a_revoked_phone_forgets_its_home(phones, people, monkeypatch):
    monkeypatch.setattr(me, "WIDGET_INSTANT", False)                       # the lock rule (10 s, doubling) is the one without FAMILY_WIDGET_INSTANT
    seen = phones["seen"]
    monkeypatch.setattr(core, "_status_copy", lambda dev, default: {"online": True, "values": {"state": True, "locked": True}})
    monkeypatch.setattr(me, "_is_lock", lambda dev: True)
    data = dict(me._load())
    data["kid"] = {**data["kid"], "widgets": [{"dev": seen, "code": "state"}]}
    me._save(data)
    monkeypatch.setattr(me, "_send_live", lambda uid, msg: False)
    monkeypatch.setitem(me._settings, "widget_push", True)
    monkeypatch.setattr(me, "_bridge", lambda m, p, b=None, timeout=20: {"id": "x"})
    me._widget_sent.clear(), me._widget_pend.clear(), me._tickled.clear(), me._tickle_open.clear(), me._tickle_n.clear()
    me._widget_tick()
    assert me._tickle_n["kid"] == 1
    for n, (young, old) in enumerate([(5, 15), (15, 25), (35, 45)], start=1):          # a phone that never answers: the gap is 10, 20, 40 s ...
        me._tickled["kid"] = time.time() - young
        me._widget_tick()
        assert me._tickle_n["kid"] == n
        me._tickled["kid"] = time.time() - old
        me._widget_tick()
        assert me._tickle_n["kid"] == n + 1
    me._net_home["kid"] = [True, time.time()]
    me._presence_forget(keep=())
    assert "kid" not in me._net_home


@pytest.mark.parametrize("url,cloud,warns", [("https://1.1.1.1:8443", True, False), ("http://192.0.2.5", True, True), ("http://198.51.100.5:8765", True, True),
                                             ("https://house.example.org", True, False), ("http://nas.local", True, True), ("http://192.0.2.5", False, False)])
def test_a_firebase_house_with_a_lan_only_server_address_is_warned(monkeypatch, url, cloud, warns):
    monkeypatch.setattr(me, "server_url", lambda: url)
    monkeypatch.setattr(me, "CLOUD", cloud)
    assert bool(me._server_url_warning()) is warns


def test_a_home_phone_stays_home_in_doze_and_a_positive_away_report_drops_it_at_once(phones, people, monkeypatch):
    _wifi(monkeypatch, gateways={"192.0.2.1"})
    me._started = 0.0
    me._note_gateway("kid", "192.0.2.1")
    t = time.time()
    me._presence_tick(t)
    assert core.get_status("person_kid")["values"]["home"] is True
    me._presence_tick(t + 5 * 3600)                                                               # 5 h of Doze, no contact: still home
    assert core.get_status("person_kid")["values"]["home"] is True
    me._note_gateway("kid", "")                                                                   # an away pull: away with no grace
    me._presence_tick(time.time() + 1)
    assert core.get_status("person_kid")["values"]["home"] is False


def test_network_headers_are_clipped_and_stripped_before_use(phones, people, monkeypatch):
    _wifi(monkeypatch, gateways={"192.0.2.1"})
    logged = []
    monkeypatch.setattr(core.log, "info", lambda m, *a, **k: logged.append(str(m)))
    c = TestClient(core.app)
    c.get("/api/family/me/pull", headers={**_phone(PHONE), "X-Net-Gw": "192.0.2.1", "X-Net-Ssid": "ab%0d%0aINJECT%00" + "x" * 500})
    ssid = me._reported["kid"][1]
    assert len(ssid) <= 64 and ssid.startswith("abINJECT") and not any(ord(ch) < 32 for ch in ssid)
    assert not any("\n" in m or "\r" in m or len(m) > 400 for m in logged if "reports Wi-Fi" in m)


def test_with_instant_widgets_every_change_of_a_widget_channel_is_a_high_tickle_coalesced_per_phone(phones, monkeypatch):
    seen = phones["seen"]
    state = {"v": True}
    monkeypatch.setattr(core, "_status_copy", lambda dev, default: {"online": True, "values": {"state": state["v"]}})
    data = dict(me._load())
    data["kid"] = {**data["kid"], "widgets": [{"dev": seen, "code": "state"}]}
    me._save(data)
    tickles = []
    monkeypatch.setattr(me, "_send_live", lambda uid, msg: False)
    monkeypatch.setattr(me, "_bridge", lambda m, p, b=None, timeout=20: tickles.append(b) or {"id": "x"})
    monkeypatch.setitem(me._settings, "widget_push", True)
    monkeypatch.setattr(me, "_is_lock", lambda dev: False)                  # not a lock: it is instant all the same
    assert me.WIDGET_INSTANT is True and me.TICKLE_INSTANT_GAP_S == 5     # on by default
    me._widget_sent.clear(), me._widget_pend.clear(), me._tickled.clear(), me._tickle_open.clear(), me._tickle_n.clear()
    me._widget_tick()
    assert tickles == [{"uid": "kid", "priority": "high"}]
    me._tickle_open.clear(), me._tickle_n.clear()                           # the phone pulled
    state["v"] = False
    me._widget_tick()
    assert len(tickles) == 1                                                # a second change inside 5 s rides the next pull
    me._tickled["kid"] = time.time() - 6
    me._widget_tick()
    assert len(tickles) == 2 and tickles[-1]["priority"] == "high"


def test_a_new_qr_keeps_all_but_the_pairing(phones, monkeypatch):
    monkeypatch.setattr(me, "CLOUD", False)
    c = TestClient(core.app)
    code = _qr_code(c, "new1", full=True)
    assert c.post("/api/family/claim", json={"code": code, "device_id": "and-0123456789ab"}).status_code == 200
    data = dict(me._load())
    data["new1"] = {**data["new1"], "presence": "phone_mac", "widgets": [{"dev": "lamp"}], "screen": ["lamp"]}
    me._save(data)
    _qr_code(c, "new1")
    d = me._load()["new1"]
    assert (d["presence"], d["widgets"], d["screen"]) == ("phone_mac", [{"dev": "lamp"}], ["lamp"])
    assert "sha256" not in d and "device_id" not in d and d["claim_sha"]       # the claiming phone sets its own id


def test_a_member_is_named_in_any_language_its_id_is_made_and_a_rename_keeps_the_id(phones, monkeypatch):
    c = TestClient(core.app)
    monkeypatch.setattr(me, "CLOUD", False)
    monkeypatch.setattr(me, "server_url", lambda: "https://house.example")
    for name in ("Миша", "Маша", "Ann Lee"):   # i18n
        assert c.post("/api/family/pair", headers=HOUSE, json={"name": name}).status_code == 200
    db = me._load()
    assert (db["member"]["name"], db["member2"]["name"], db["annlee"]["name"]) == ("Миша", "Маша", "Ann Lee")   # i18n
    assert c.post("/api/family/pair", headers=HOUSE, json={"name": "миша"}).status_code == 409             # one name, one member   # i18n
    assert c.post("/api/family/pair", headers=HOUSE, json={"uid": "member"}).status_code == 200             # New QR: id and name stay
    assert me._load()["member"]["name"] == "Миша" and "member3" not in me._load()   # i18n
    assert c.put("/api/family/kid/name", headers=HOUSE, json={"name": "Малыш"}).json() == {"uid": "kid", "name": "Малыш"}   # i18n
    assert me._load()["kid"]["name"] == "Малыш" and me._load()["kid"]["rights"]                         # rights untouched   # i18n
    assert c.put("/api/family/kid/name", headers=HOUSE, json={"name": "Маша"}).status_code == 409   # i18n
    assert c.put("/api/family/nobody/name", headers=HOUSE, json={"name": "X"}).status_code == 404
    assert c.put("/api/family/kid/name", headers=_phone(PHONE), json={"name": "X"}).status_code in (401, 403)


def test_a_phone_asks_which_app_the_house_has_built(phones, people, tmp_path, monkeypatch):
    """The app's "Check for an update": the same command an update from the dashboard sends; a phone only."""
    c = TestClient(core.app)
    monkeypatch.setattr(me, "_apk_file", lambda: None)
    assert c.get("/api/family/me/app", headers=_phone(FULL)).status_code == 404       # nothing built yet
    monkeypatch.setattr(me, "_apk_file", lambda: _apk(tmp_path, 31))
    r = c.get("/api/family/me/app", headers=_phone(FULL)).json()
    assert (r["cmd"], r["code"], r["name"], r["path"]) == ("update", 31, "1.2.3", "/plugins/family/yash.apk") and len(r["sha256"]) == 64
    assert c.get("/api/family/me/app", headers=HOUSE).status_code == 404                # the dashboard is not a phone


def test_the_house_learns_its_wifi_from_a_phone_at_home(phones, tmp_path, monkeypatch):
    """Nothing to set: a report from the house's network teaches the gateway and the name; then a phone behind a VPN is home by its
    gateway, and a router elsewhere with the same address is not (another name)."""
    monkeypatch.setattr(me, "_wifi_file", lambda: tmp_path / "home_wifi.json")
    monkeypatch.setattr(me, "HOME_NETS", [me.ipaddress.ip_network("192.0.2.0/24")])
    assert me._home_wifi() == {"gateways": [], "ssids": []}
    assert me._note_gateway("kid", "192.0.2.1", "house-wifi", "192.0.2.77") is True
    assert me._home_wifi() == {"gateways": ["192.0.2.1"], "ssids": ["house-wifi"]}
    assert me._note_gateway("kid", "192.0.2.1", "house-wifi", "") is True                  # behind a VPN: the gateway says home
    assert me._note_gateway("kid", "192.0.2.1", "cafe", "") is False                     # the same address elsewhere: not home
    assert me._note_gateway("kid", "198.51.100.1", "cafe", "203.0.113.9") is False
    assert me._home_wifi() == {"gateways": ["192.0.2.1"], "ssids": ["house-wifi"]}       # nothing learned away from home
    assert me._note_gateway("kid", "192.0.2.1", "friend", "192.0.2.78") is False         # a friend's router, same subnet and address
    assert me._home_wifi() == {"gateways": ["192.0.2.1"], "ssids": ["house-wifi"]}       # teaches nothing: its name failed
    assert me._note_gateway("kid", "192.0.2.1", "friend", "") is False


def test_a_report_that_failed_the_name_teaches_no_gateway(phones, tmp_path, monkeypatch):
    monkeypatch.setattr(me, "_wifi_file", lambda: tmp_path / "home_wifi.json")
    monkeypatch.setattr(me, "HOME_NETS", [me.ipaddress.ip_network("192.0.2.0/24")])
    me._wifi_file().write_text(json.dumps({"gateways": [], "ssids": ["house-wifi"]}))
    assert me._note_gateway("kid", "192.0.2.1", "friend", "192.0.2.78") is False
    assert me._note_gateway("kid", "192.0.2.1", "", "192.0.2.78", ssid_known=False) is True   # no name to read: address alone
    assert me._home_wifi() == {"gateways": [], "ssids": ["house-wifi"]}                     # neither teaches the gateway
    assert me._note_gateway("kid", "192.0.2.1", "house-wifi", "192.0.2.78") is True
    assert me._home_wifi() == {"gateways": ["192.0.2.1"], "ssids": ["house-wifi"]}


def test_the_house_network_without_bind_address(phones, monkeypatch):
    monkeypatch.setattr(me, "HOME_NETS", [])
    monkeypatch.setattr(me, "_BIND", "")
    monkeypatch.setattr(me, "_settings", {})
    assert me._is_home_addr("198.51.100.20") is False                   # no source: no guessed range
    monkeypatch.setattr(me, "_settings", {"server_url": "http://192.0.2.2:8765"})
    assert me._is_home_addr("192.0.2.40") is True and me._is_home_addr("198.51.100.20") is False
    monkeypatch.setattr(me, "_settings", {"server_url": "https://home.example.org"})
    assert me._is_home_addr("192.0.2.40") is False


def test_the_address_for_the_phones_is_the_houses_own_unless_set(phones, monkeypatch):
    c = TestClient(core.app)
    monkeypatch.setattr(me, "_BIND", "192.0.2.10")
    monkeypatch.setattr(me, "_settings", {})
    monkeypatch.setattr(core, "save_settings", lambda: None)
    assert me.server_url() == "http://192.0.2.10:8765"
    r = c.put("/api/family/settings", headers=HOUSE, json={"server_url": "https://house.example.org/"}).json()
    assert me.server_url() == "https://house.example.org" and r["server_url_default"] == "http://192.0.2.10:8765"
    assert c.put("/api/family/settings", headers=HOUSE, json={"server_url": "ftp://x"}).status_code == 400
    assert c.put("/api/family/settings", headers=_phone(FULL), json={"server_url": ""}).status_code in (401, 403)
    c.put("/api/family/settings", headers=HOUSE, json={"server_url": ""})
    assert me.server_url() == "http://192.0.2.10:8765" and "server_url" not in me._settings


def test_a_full_phone_uses_the_house_but_does_not_set_it_up(phones):
    """Full access = use: it reads every GET and changes only core.use_route routes; set-up stays with the house token."""
    c = TestClient(core.app)
    dev = sorted(core.DEVICES)[0]
    assert c.get("/api/devices", headers=_phone(FULL)).status_code == 200
    assert c.get(f"/api/devices/{dev}/status", headers=_phone(FULL)).status_code == 200
    for method, path in (("POST", f"/api/devices/{dev}/control"), ("POST", "/api/rules/run"), ("POST", "/api/rules/enable"),
                         ("POST", "/api/rules/delete"), ("PUT", f"/api/bindings/{dev}/x/single"), ("POST", f"/api/automation/{dev}/x"),
                         ("PUT", f"/api/favorites/{dev}/x"), ("DELETE", f"/api/favorites/{dev}/x"), ("POST", "/api/favorites/reorder"),
                         ("POST", "/api/voice/ask"), ("POST", "/api/voice/ptt"), ("POST", "/api/voice/record/delete"),
                         ("POST", "/api/ir/remotes/r/buttons/b/send"), ("POST", "/api/player/p/play"), ("DELETE", "/api/player/recent"),
                         ("PUT", "/api/family/me/screen"), ("WS", "/ws"), ("WS", "/api/family/live")):
        assert me._allowed(None, method, path), (method, path)
    for method, path in (("POST", "/api/panels/pairing"), ("PUT", "/api/panels/p1/layout"), ("POST", "/api/zigbee/device/remove"),
                         ("POST", "/api/esphome/remove"), ("POST", "/api/devices/relink"), ("POST", f"/api/devices/{dev}/rename"),
                         ("POST", "/api/ir/remotes"), ("DELETE", "/api/ir/remotes/r"), ("PUT", "/api/rooms/r1"), ("POST", "/api/rooms"),
                         ("POST", "/api/computers"), ("POST", "/api/computers/c/roles/build"), ("PUT", "/api/voice/config"),
                         ("PUT", "/api/player/folders"), ("POST", "/api/connect/start"), ("DELETE", "/api/history"),
                         ("PUT", "/api/map"), ("POST", "/api/resync"), ("PUT", "/api/wiring"), ("WS", "/plugins/zigbee/ui/api")):
        assert not me._allowed(None, method, path), (method, path)
    # the same through the core: refused before the route runs, the house token goes on
    assert c.post("/api/panels/pairing", headers=_phone(FULL), json={"minutes": 1}).status_code == 403
    assert c.post("/api/panels/pairing", headers=HOUSE, json={"off": True}).status_code == 200
    assert c.post(f"/api/devices/{dev}/control", headers=_phone(FULL), json={"code": "nope", "value": True}).status_code != 401


def test_use_route_marks_only_a_route_of_the_plug_in_itself():
    import app as core_app
    route = next(r for r in core_app.app.router.routes if getattr(r, "path", "") == "/api/devices/{dev_id}/control")
    assert id(route) in core_app.USE_ROUTES
    assert core_app.is_use_route("POST", "/api/devices/x/control") and not core_app.is_use_route("POST", "/api/devices/x/rename")
    assert core_app.is_use_route("GET", "/api/anything") and core_app.is_use_route("WS", "/ws")


def test_the_qr_landing_page_is_served_without_a_token():
    """The QR's link opens /plugins/family/static/pair.html on a phone that has no key yet (it was a 404: .html was no public type)."""
    r = TestClient(core.app).get("/plugins/family/static/pair.html")
    assert r.status_code == 200 and "<html" in r.text.lower()
    assert TestClient(core.app).get("/plugins/family/__init__.py").status_code in (401, 404)   # the package's code stays closed


def _make_admin(uid="adult", on=True):
    data = json.loads(me.DB.read_text())
    data[uid] = {**{k: v for k, v in data[uid].items() if k != "admin"}, **({"admin": True} if on else {})}
    me.DB.write_text(json.dumps(data))
    me._cache["mtime"] = None


def test_an_entry_request_goes_to_administrators_only_live_first_else_queued_and_tickled(phones, monkeypatch):
    live, tickles = [], []
    me._guest_send({"id": "r0", "code": "111111", "ua": "x"})                                        # no administrator: nobody
    assert me._pending_cmds == {}
    _make_admin()
    monkeypatch.setattr(me, "_send_live", lambda uid, msg: live.append((uid, msg)) or True)
    monkeypatch.setattr(me, "_tickle", lambda uid, high=False: tickles.append((uid, high)) or True)
    req = {"id": "r1", "code": "123456", "ua": "Chrome on Windows", "waiting": 1, "paused_until": 0}
    me._guest_send(req)
    assert live == [("adult", {"cmd": "guest", **req})] and tickles == [] and me._pending_cmds == {}   # the restricted kid never
    monkeypatch.setattr(me, "_send_live", lambda uid, msg: False)                                       # no live link: queued for the pull
    me._pending_cmds["adult"] = [{"cmd": "update", "code": 99}]
    me._guest_send(req)
    me._guest_send({**req, "code": "654321"})                                                         # the same request again: replaced
    for i in range(6):
        me._guest_send({**req, "id": f"x{i}"})
    q = me._pending_cmds["adult"]
    assert q[0] == {"cmd": "update", "code": 99} and len(q) == 2                                       # an update is never pushed out
    assert [c["id"] for c in q[1:]] == ["x5"] and "kid" not in me._pending_cmds                         # one notice: the newest
    assert tickles == [("adult", True)] * 8
    c = TestClient(core.app)
    assert [x["cmd"] for x in c.get("/api/family/me/pull", headers=_phone(FULL)).json()["cmds"]] == ["update", "guest"]


def test_an_entry_request_reaches_the_family_plug_in_through_the_core_hook(phones, monkeypatch):
    sent = []
    monkeypatch.setattr(me, "_guest_send", sent.append)
    monkeypatch.setattr(me.threading, "Thread", lambda target, args, **kw: type("T", (), {"start": lambda self: target(*args)})())
    assert me._guest_notify in core.GUEST_NOTIFY
    me._guest_notify({"id": "r2", "code": "000001", "ua": "Firefox"})
    assert sent == [{"id": "r2", "code": "000001", "ua": "Firefox"}]


def test_an_owner_notice_goes_to_administrators_in_the_house_language_and_its_key_replaces_the_waiting_one(phones, monkeypatch):
    live = []
    _make_admin()
    monkeypatch.setattr(me.threading, "Thread", lambda target, args, **kw: type("T", (), {"start": lambda self: target(*args)})())
    monkeypatch.setattr(core, "house_lang", lambda: "ru")
    monkeypatch.setattr(me._ui, "_table", lambda lang: {"{0}: the radio is back": "{0}: back (ru)"} if lang == "ru" else {})
    monkeypatch.setattr(me, "_send_live", lambda uid, msg: live.append((uid, msg)) or True)
    monkeypatch.setattr(me, "_tickle", lambda uid, high=False: True)
    assert me._owner_notice in core.OWNER_NOTICE
    core.owner_notice("thread.bedroom.radio", "Thread", "{0}: the radio is back", ("Bedroom",))
    assert live == [("adult", {"cmd": "notice", "key": "thread.bedroom.radio", "title": "Thread", "text": "Bedroom: back (ru)"})]
    monkeypatch.setattr(me, "_send_live", lambda uid, msg: False)                                      # no live link: queued
    me._pending_cmds.clear()
    core.owner_notice("thread.bedroom.radio", "Thread", "{0}: no radio (RCP) for {1} min", ("Bedroom", 10))
    core.owner_notice("thread.dell.radio", "Thread", "{0}: no radio (RCP) for {1} min", ("Dell", 10))
    core.owner_notice("thread.bedroom.radio", "Thread", "{0}: the radio is back", ("Bedroom",))
    q = me._pending_cmds["adult"]
    assert [(c["key"], c["text"]) for c in q] == [("thread.dell.radio", "Dell: no radio (RCP) for 10 min"),
                                                  ("thread.bedroom.radio", "Bedroom: back (ru)")]
    assert "kid" not in me._pending_cmds                                                                # administrators only


def test_an_owner_notice_hook_that_raises_stops_nobody(monkeypatch):
    heard = []
    monkeypatch.setattr(core, "OWNER_NOTICE", [lambda n: 1 / 0, heard.append])
    core.owner_notice("k", "T", "{0} and {2}", ("a",))
    assert heard == [{"key": "k", "title": "T", "text": "{0} and {2}", "args": ["a"]}]


def test_only_an_administrator_phone_answers_entry_requests(phones, monkeypatch):
    monkeypatch.setattr(me, "_guest_send", lambda req: None)
    core._guest_reqs.clear(), core._guest_hits.clear()
    c = TestClient(core.app)
    try:
        ask = lambda: c.post("/api/guest/request", headers={"x-real-ip": "203.0.113.9"}).json()["id"]   # noqa: E731
        rid = ask()
        for tok in (FULL, PHONE):                                                                  # full access is not enough
            r = c.post(f"/api/guest/{rid}/allow", headers=_phone(tok), json={"hours": 1, "scope": "view"})
            assert r.status_code in (401, 403) and c.post(f"/api/guest/{rid}/deny", headers=_phone(tok)).status_code in (401, 403)
        assert "administrator" in c.post(f"/api/guest/{rid}/allow", headers=_phone(FULL), json={"hours": 1}).json()["detail"]
        assert c.get("/api/guest", headers=_phone(FULL)).status_code == 403
        assert c.get("/api/family/me", headers=_phone(FULL)).json()["admin"] is False
        _make_admin()
        assert c.get("/api/family/me", headers=_phone(FULL)).json()["admin"] is True
        assert c.get("/api/guest", headers=_phone(FULL)).json()["pending"][0]["id"] == rid
        r = c.post(f"/api/guest/{rid}/allow", headers=_phone(FULL), json={"hours": 1, "scope": "view"})
        assert r.status_code == 200, r.text
        assert c.delete(f"/api/guest/keys/{r.json()['gid']}", headers=_phone(FULL)).status_code == 200
        assert c.post(f"/api/guest/{ask()}/deny", headers=_phone(FULL)).status_code == 200
        data = json.loads(me.DB.read_text())                                                       # the mark without full access counts for nothing
        data["adult"]["rights"] = {}
        me.DB.write_text(json.dumps(data)); me._cache["mtime"] = None
        assert c.post(f"/api/guest/{ask()}/deny", headers=_phone(FULL)).status_code in (401, 403)
    finally:
        core._guest_reqs.clear(), core._guest_hits.clear(), core._guest_keys.clear()


def test_rights_administrator_forces_full_access_and_the_list_names_the_level(phones):
    c = TestClient(core.app)
    r = c.put("/api/family/kid/rights", headers=HOUSE, json={"admin": True, "full": False, "devices": {phones["seen"]: "view"}}).json()
    assert r["full"] is True and r["admin"] is True and r["devices"] == {}
    assert c.get("/api/family/kid/rights", headers=HOUSE).json() == {"uid": "kid", "name": "Kid", "full": True, "admin": True, "devices": {}}
    assert me._is_admin("kid") and me._admin_check(type("R", (), {"headers": {"authorization": "Bearer " + PHONE}, "query_params": {}})())
    rows = {p["uid"]: p for p in c.get("/api/family", headers=HOUSE).json()}
    assert (rows["kid"]["admin"], rows["kid"]["full"]) == (True, True) and (rows["adult"]["admin"], rows["adult"]["full"]) == (False, True)
    r = c.put("/api/family/kid/rights", headers=HOUSE, json={"full": False, "devices": {phones["seen"]: "view"}}).json()
    assert r["admin"] is False and not me._is_admin("kid") and "admin" not in json.loads(me.DB.read_text())["kid"]
    assert {p["uid"]: p["devices_n"] for p in c.get("/api/family", headers=HOUSE).json()}["kid"] == 1


def test_the_member_row_says_the_level_in_words():
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    src = (pathlib.Path(me.__file__).parent / "ui.js").read_text(encoding="utf-8")
    fn = src[src.index("function memberLevel("):src.index("\n}\n", src.index("function memberLevel(")) + 3]
    js = ("const i18n = (s, ...a) => s.replace(/\\{(\\d)\\}/g, (_, i) => a[i]);\n" + fn +
          "console.log(JSON.stringify([memberLevel({server: true, admin: true, full: true}), memberLevel({server: true, full: true}),"
          " memberLevel({server: true, devices_n: 3}), memberLevel({server: false})]))")
    out = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=20)
    assert json.loads(out.stdout) == ["administrator", "full access", "limited: 3 devices", ""], out.stderr


def test_what_a_restricted_phone_s_dashboard_may_read(phones, monkeypatch):
    c = TestClient(core.app)
    seen, hidden = phones["seen"], phones["hidden"]
    assert c.get("/api/plugins", headers=_phone(PHONE)).status_code == 200
    for path in ("/api/tab_order", "/api/tile_sizes", "/api/rooms/locked"):
        r = c.get(path, headers=_phone(PHONE))
        assert r.status_code == 200, path
        assert hidden not in json.dumps(r.json()), path
    assert me._trim("/api/tab_order", {"fav": [hidden, seen]}, {seen: "view"}) == {"fav": [seen]}
    assert me._trim("/api/tile_sizes", {"fav": {hidden: {"w": 2}, seen: {"w": 1}}}, {seen: "view"}) == {"fav": {seen: {"w": 1}}}
    assert me._trim("/api/rooms/locked", {"devices": [hidden, seen], "rooms": ["r1"]}, {seen: "view"}) == {"devices": [seen], "rooms": ["r1"]}
    assert c.get("/api/rules", headers=_phone(PHONE)).status_code == 403                 # rules name other devices: not for it
    assert c.get("/api/rules", headers=_phone("yfd_unknown")).status_code == 401         # an unknown key: signed out


def test_the_app_s_screen_is_made_by_the_house_for_the_phone_s_token(phones, monkeypatch):
    c = TestClient(core.app)
    seen, ctl, hidden = phones["seen"], phones["ctl"], phones["hidden"]
    assert c.get("/api/family/me/ui", headers=_phone("yfd_unknown")).status_code == 401
    full = c.get("/api/family/me/ui", headers=_phone(FULL)).json()
    kid = c.get("/api/family/me/ui?lang=ru", headers=_phone(PHONE)).json()
    assert full["v"] == kid["v"] == 1 and kid["lang"] == "ru"
    ids = lambda scr: {x["id"] for t in scr["tabs"] for x in t["cards"]}
    assert ids(kid) <= {seen, ctl} and hidden not in ids(kid) and hidden in ids(full)       # its rights, no more
    every = {x["id"]: x for t in kid["tabs"] for x in t["cards"]}
    assert all(i.get("ro") for i in every.get(seen, {}).get("items", []))               # view only: the items say so
    assert not any(i.get("ro") for i in every.get(ctl, {}).get("items", []))
    assert next(t for t in kid["tabs"] if t["id"] == "all")["title"] == "Все устройства"   # the app's language  # i18n
    assert c.get("/api/family/me/ui?lang=../x", headers=_phone(PHONE)).json()["lang"] == core.house_lang()
    ui = sys.modules["yashome_plugins.family._ui"]
    d = {"id": "t1", "category": "tv", "controls": [
        {"kind": "switch", "code": "power", "label": "Power"}, {"kind": "bright", "code": "volume", "label": "Volume", "min": 0, "max": 100},
        {"kind": "setting_enum", "code": "temp", "label": "Temperature", "range": [str(x) for x in range(16, 31)]},
        {"kind": "setting_enum", "code": "media", "label": "Media", "range": ["play", "pause"]},
        {"kind": "switch", "code": "x", "label": "-"},
        {"kind": "tv_key", "code": "key_ok", "key": "ok", "label": "OK"},
        {"kind": "ir_press", "code": "ir_power_on", "label": "On", "part": "ir"},
        {"kind": "ir_press", "code": "ir_tools", "label": "Tools", "part": "ir"}]}
    items = ui._items(d, "en")
    assert [i["t"] for i in items] == ["switch", "slider", "slider", "remote"]               # the hidden channel and the media go
    assert items[2]["values"][0] == "16" and items[1]["pct"] is True
    assert [(k["slot"], k["code"], k.get("value")) for k in items[3]["keys"]] == \
        [("ok", "key_ok", None), ("play", "media", "play"), ("pause", "media", "pause")]    # IR power and stray IR chips stay off
    assert ui.slot("ir_power_on") == "on" and ui.slot("ir_x", "up") == "up" and ui.slot("ir_tools") == ""


def test_the_phone_s_room_tabs_and_the_rooms_it_reads_go_by_the_room_a_device_serves(monkeypatch):
    """A speaker standing in the hall that serves the living room is on the living room's tab of the phone, not the hall's."""
    monkeypatch.setattr(core, "_save_settings", lambda: None)
    for d in ("sv_spk", "sv_lamp"):
        monkeypatch.setitem(core.DEVICES, d, {"id": d, "name": d, "category": "switch", "controls": [{"code": "state", "kind": "switch"}]})
    old_rooms, old_serves = [dict(r) for r in core._rooms], dict(core._serves)
    core._rooms.extend([{"id": "sv_h", "name": "Hall", "devices": ["sv_spk", "sv_lamp"]}, {"id": "sv_l", "name": "Living", "devices": []}])
    core._serves["sv_spk"] = "sv_l"
    try:
        tabs = {t["id"]: [c["id"] for c in t["cards"]] for t in me._ui.screen(None, [], "en")["tabs"]}
        assert tabs["room:sv_h"] == ["sv_lamp"] and tabs["room:sv_l"] == ["sv_spk"]
        rooms = [{"id": "sv_h", "devices": ["sv_spk", "sv_lamp"], "serves": ["sv_lamp"]}, {"id": "sv_l", "devices": [], "serves": ["sv_spk"]}]
        assert me._trim("/api/rooms", rooms, {"sv_spk": "view"}) == [{"id": "sv_h", "devices": ["sv_spk"], "serves": []},
                                                                    {"id": "sv_l", "devices": [], "serves": ["sv_spk"]}]
    finally:
        core._rooms[:] = old_rooms
        core._serves.clear()
        core._serves.update(old_serves)


@pytest.fixture
def logs_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(me, "_logs_root", lambda: tmp_path / "logs")
    me._log_sends.clear()
    return tmp_path / "logs"


def test_a_phone_log_is_kept_five_deep_and_only_the_dashboard_reads_it(phones, logs_dir):
    c = TestClient(core.app)
    for i in range(7):                                   # a restricted phone may send too
        assert c.post("/api/family/me/log", headers=_phone(PHONE), json={"text": f"log {i}\nline\x07"}).status_code == 200
    names = sorted(p.name for p in (logs_dir / "kid").iterdir())
    assert len(names) == me.LOG_KEEP
    listed = c.get("/api/family/kid/logs", headers=HOUSE).json()
    assert [x["name"] for x in listed] == sorted(names, reverse=True) and listed[0]["t"] == int(names[-1][:-4])
    texts = [c.get("/api/family/kid/logs/" + x["name"], headers=HOUSE).json()["text"] for x in listed]
    assert texts == [f"log {i}\nline " for i in (6, 5, 4, 3, 2)]   # newest first; a control character becomes a space
    assert c.get("/api/family/kid/logs", headers=_phone(FULL)).status_code == 403
    assert c.get("/api/family/kid/logs/" + names[0], headers=_phone(PHONE)).status_code == 403
    assert c.get("/api/family/kid/logs/..%2Fx.txt", headers=HOUSE).status_code == 404
    assert c.get("/api/family/kid/logs/nope.txt", headers=HOUSE).status_code == 404


def test_a_log_from_an_unknown_token_or_the_dashboard_is_refused_and_a_big_one_is_cut(phones, logs_dir):
    c = TestClient(core.app)
    assert c.post("/api/family/me/log", headers=_phone("yfd_unknown"), json={"text": "x"}).status_code == 401
    assert c.post("/api/family/me/log", headers={}, json={"text": "x"}).status_code == 401
    assert c.post("/api/family/me/log", headers=HOUSE, json={"text": "x"}).status_code == 404
    assert not logs_dir.exists()
    assert c.post("/api/family/me/log", headers=_phone(FULL), json={"text": "a" * 262144}).status_code == 200
    (f,) = (logs_dir / "adult").iterdir()
    assert f.stat().st_size == me.LOG_MAX_BYTES
    assert c.post("/api/family/me/log", headers=_phone(FULL), json={"text": "a" * 262145}).status_code == 422


def test_a_phone_may_send_only_so_many_logs_an_hour(phones, logs_dir):
    c = TestClient(core.app)
    for _ in range(me.LOG_SENDS):
        assert c.post("/api/family/me/log", headers=_phone(PHONE), json={"text": "x"}).status_code == 200
    assert c.post("/api/family/me/log", headers=_phone(PHONE), json={"text": "x"}).status_code == 429
    assert len(list((logs_dir / "kid").iterdir())) == me.LOG_KEEP


def test_the_token_index_follows_the_phone_list_file(phones):
    assert me._uid_of(PHONE) == "kid" and me._uid_of(FULL) == "adult" and me._uid_of("yfd_nobody") is None
    data = json.loads(me.DB.read_text())
    data["kid"]["sha256"] = me._sha("yfd_newtoken")
    me.DB.write_text(json.dumps(data))
    me._cache["mtime"] = None                                    # as after a write by another path
    assert me._uid_of(PHONE) is None and me._uid_of("yfd_newtoken") == "kid"
    assert not me._allowed({}, "POST", "/api/devices/x/control")              # the dead second test is gone, the rest holds


def test_a_part_runs_in_the_plugin_and_a_traceback_names_its_own_file_and_line():
    """The plug-in is split into parts/NN_<name>.py run in its one namespace: the names stay on the module (tests and
    core.use see them), the joined parts are what was one file, and an error points at the part file and its line."""
    import traceback
    parts = pathlib.Path(me.__file__).parent / "parts"
    assert sorted(p.stem for p in parts.glob("*.py")) == sorted(me.PARTS)
    assert me._sha.__module__ == me.__name__ and me._sha.__code__.co_filename == str(parts / "00_base.py")
    with pytest.raises(AttributeError) as e:
        me._sha(None)
    last = traceback.extract_tb(e.value.__traceback__)[-1]
    assert last.filename == str(parts / "00_base.py")
    assert "tok.encode()" in (parts / "00_base.py").read_text(encoding="utf-8").splitlines()[last.lineno - 1]


def test_a_tv_s_remote_on_the_phone_comes_through_core_use(monkeypatch):
    """The phone's TV card asks the TV plug-in for its one remote through core.use("tv"); with the TV plug-in off the
    remote keys fall back to the device's own keys."""
    import types
    ui = sys.modules["yashome_plugins.family._ui"]
    d = {"id": "t9", "category": "tv", "controls": [{"kind": "tv_key", "code": "key_ok", "key": "ok", "label": "OK"}]}
    seen = []

    def remote(dev, devices):
        seen.append(dev["id"])
        return [{"slot": "up", "dev": "t9", "code": "key_up", "label": "Up"}]
    monkeypatch.setitem(core.PROVIDED, "tv", types.SimpleNamespace(remote=remote))
    keys = ui._items(d, "en")[-1]["keys"]
    assert seen == ["t9"] and [(k["slot"], k["code"]) for k in keys] == [("up", "key_up")]
    monkeypatch.delitem(core.PROVIDED, "tv")
    keys = ui._items(d, "en")[-1]["keys"]
    assert ui._tv() is None and seen == ["t9"] and [(k["slot"], k["code"]) for k in keys] == [("ok", "key_ok")]


def test_display_options_are_settings(monkeypatch):
    monkeypatch.setattr(me, "_settings", {})
    monkeypatch.setattr(core, "save_settings", lambda: None)
    c = TestClient(core.app)
    v = c.get("/api/family/settings", headers=HOUSE).json()
    assert v["pretty_names"] is True and v["call_answer"] is True
    r = c.put("/api/family/settings", headers=HOUSE, json={"pretty_names": False, "call_answer": False}).json()
    assert r["pretty_names"] is False and r["call_answer"] is False
    assert c.put("/api/family/settings", headers=HOUSE, json={"call_answer": True}).json()["pretty_names"] is False


def _page(id, label="A page", icon="chart", route="/api/devices", allow=lambda request: True):
    return {"id": id, "label": label, "icon": icon, "route": route, "allow": allow}


@pytest.fixture
def pages(monkeypatch):
    """core.APP_PAGES of the test alone, and the plug-in's settings empty (never saved)."""
    monkeypatch.setattr(core, "APP_PAGES", [])
    monkeypatch.setattr(me, "_settings", {})
    monkeypatch.setattr(core, "save_settings", lambda: None)
    return core.APP_PAGES


def _ui_of(tok, lang="en"):
    r = TestClient(core.app).get("/api/family/me/ui", params={"lang": lang}, headers=_phone(tok))
    assert r.status_code == 200, r.text
    return r


def test_a_phone_is_offered_only_the_pages_its_rights_open(phones, pages):
    """The gate of the page's route and the page's own allow, both for this key; a page refused is not even named."""
    pages += [_page("open", "Open page"), _page("rules", "Rules page", route="/api/rules"),
              _page("chief", "Chief page", allow=core.is_admin_request)]
    ids = lambda tok: [p["id"] for p in _ui_of(tok).json().get("pages", [])]
    kid = _ui_of(PHONE)
    assert kid.json()["pages"] == [{"id": "open", "label": "Open page", "icon": "chart"}]
    assert not any(x in kid.text for x in ("Rules page", "Chief page", "chief", "/api/rules"))
    adult = _ui_of(FULL)
    assert [p["id"] for p in adult.json()["pages"]] == ["open", "rules"] and "hief" not in adult.text
    _make_admin()
    assert ids(FULL) == ["open", "rules", "chief"]
    _make_admin(on=False)                                        # the next request already hears of the change
    assert ids(FULL) == ["open", "rules"]
    r = TestClient(core.app).put("/api/family/adult/rights", headers=HOUSE, json={"full": False, "devices": {phones["seen"]: "view"}})
    assert r.status_code == 200 and ids(FULL) == ["open"]
    r = TestClient(core.app).get("/api/family/me/ui", headers=_phone("yfd_unknown"))
    assert r.status_code == 401 and "pages" not in r.text


def test_the_list_of_pages_none_one_several_twice_and_a_broken_one(phones, pages, monkeypatch):
    before = _ui_of(FULL).json()
    assert "pages" not in before                                 # no plug-in offers one: the answer of today
    pages.append(_page("one"))
    got = _ui_of(FULL).json()
    assert [p["id"] for p in got.pop("pages")] == ["one"] and got == before

    def broken(request):
        raise RuntimeError("no")
    pages += [_page("nowhere", route="/api/no/such/route"), _page("broken", allow=broken), _page("truthy", allow=lambda r: "yes"),
              _page("two", "Second"), _page("one", "One again"), _page("three")]
    assert [(p["id"], p["label"]) for p in _ui_of(FULL).json()["pages"]] == [("one", "A page"), ("two", "Second"), ("three", "A page")]
    pages[:] = [_page("late", "Refused", allow=lambda r: False), _page("late", "Allowed")]
    assert [p["label"] for p in _ui_of(FULL).json()["pages"]] == ["Allowed"]      # the first allowed entry of an id
    monkeypatch.setattr(core, "RESTRICTED", True)                                 # the demo offers none
    assert core.app_pages(type("R", (), {"headers": _phone(FULL)})()) == []


def test_a_page_is_named_in_the_apps_language(phones, pages, monkeypatch):
    pages.append(_page("one", "Aquarium"))
    words = {"ru": {"Aquarium": "ru:Aquarium"}, "he": {"Aquarium": "he:Aquarium"}}
    monkeypatch.setattr(me._ui, "_table", lambda lang: words.get(lang, {}))
    label = lambda lang: _ui_of(FULL, lang).json()["pages"][0]["label"]
    assert [label(x) for x in ("en", "ru", "he", "iw")] == ["Aquarium", "ru:Aquarium", "he:Aquarium", "he:Aquarium"]
    monkeypatch.setattr(core, "house_lang", lambda: "ru")
    assert label("") == label("../x") == "ru:Aquarium"


def test_the_pages_in_the_app_are_a_setting_of_the_dashboard(phones, pages):
    pages.append(_page("one"))
    c = TestClient(core.app)
    assert c.get("/api/family/settings", headers=HOUSE).json()["app_pages"] is True
    assert c.put("/api/family/settings", headers=_phone(FULL), json={"app_pages": False}).status_code == 403
    assert "pages" in _ui_of(FULL).json()
    r = c.put("/api/family/settings", headers=HOUSE, json={"app_pages": False}).json()
    assert r["app_pages"] is False and r["call_answer"] is True and me._settings == {"app_pages": False}
    assert "pages" not in _ui_of(FULL).json()
    assert c.put("/api/family/settings", headers=HOUSE, json={"pretty_names": True}).json()["app_pages"] is False
    assert c.put("/api/family/settings", headers=HOUSE, json={"app_pages": True}).json()["app_pages"] is True
    assert "pages" in _ui_of(FULL).json()


def _ws_item(key):
    return "yash.key." + base64.urlsafe_b64encode(key.encode()).decode().rstrip("=")


def _ws_close(c, url="/ws", **kw):
    """The code a refused WebSocket closes with."""
    with pytest.raises(WebSocketDisconnect) as e:
        with c.websocket_connect(url, **kw) as ws:
            ws.receive_text()
    return e.value.code


def test_a_page_of_the_app_carries_its_key_in_the_websocket_subprotocol(phones):
    c = TestClient(core.app)
    want = {phones["seen"], phones["ctl"]}
    with c.websocket_connect("/ws", subprotocols=["yash", _ws_item(PHONE)]) as ws:
        assert ws.accepted_subprotocol == "yash"                                  # never the item with the key
        assert set(json.loads(ws.receive_text())) - {"_meta"} == want
    with c.websocket_connect("/ws", subprotocols=[_ws_item(PHONE)]) as ws:         # yash not offered: not answered
        assert ws.accepted_subprotocol is None
    with c.websocket_connect("/ws", subprotocols=["yash", _ws_item(FULL)]) as ws:
        assert set(core.DEVICES) <= set(json.loads(ws.receive_text()))
    for bad in (_ws_item("yfd_unknown"), "yash.key.", "yash.key.a", "yash.key.!!!!", _ws_item(PHONE + " x"), _ws_item("\u00e9" * 8),
                _ws_item("x" * 300), "yash.key." + "A" * 1025):
        assert _ws_close(c, subprotocols=["yash", bad]) == 4401, bad[:40]
    assert _ws_close(c, subprotocols=["yash", _ws_item(FULL)], headers=_phone("yfd_unknown")) == 4401      # a header wins
    with c.websocket_connect("/ws", subprotocols=["yash", _ws_item("yfd_unknown")], headers=_phone(PHONE)) as ws:
        assert set(json.loads(ws.receive_text())) - {"_meta"} == want
    with c.websocket_connect("/ws?token=" + PHONE) as ws:                          # the clients of today
        assert ws.accepted_subprotocol is None and set(json.loads(ws.receive_text())) - {"_meta"} == want
    with c.websocket_connect("/ws", subprotocols=["other"], headers=_phone(PHONE)) as ws:
        assert ws.accepted_subprotocol is None


def test_the_key_item_leaves_the_scope_and_a_scope_without_one_is_untouched():
    plain = {"type": "websocket", "headers": [(b"sec-websocket-protocol", b"a, b")], "subprotocols": ["a", "b"]}
    assert core._ws_key_scope(plain) is plain
    item = _ws_item(PHONE)
    http = {"type": "http", "headers": [(b"sec-websocket-protocol", item.encode())]}
    assert core._ws_key_scope(http) is http
    scope = {"type": "websocket", "headers": [(b"host", b"x"), (b"sec-websocket-protocol", f"yash, {item}".encode())], "subprotocols": ["yash", item]}
    got = core._ws_key_scope(scope)
    assert got["subprotocols"] == ["yash"] and item in scope["subprotocols"]
    assert got["headers"] == [(b"host", b"x"), (b"sec-websocket-protocol", b"yash"), (b"authorization", b"Bearer " + PHONE.encode())]


def test_an_http_request_never_takes_its_key_from_the_websocket_header(phones):
    c = TestClient(core.app)
    for key in (PHONE, FULL, os.environ["DASHBOARD_TOKEN"]):
        r = c.get("/api/devices", headers={"Sec-WebSocket-Protocol": "yash, " + _ws_item(key)})
        assert r.status_code == 401, r.text


def test_names_and_call_answers_in_words():
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    src = (pathlib.Path(me.__file__).parent / "ui.js").read_text(encoding="utf-8")
    parts = []
    for name in ("whoName", "callText"):
        i = src.index("function " + name + "(")
        parts.append(src[i:src.index("\n}\n", i) + 3])
    js = ("const i18n = (s, ...a) => s.replace(/\\{(\\d)\\}/g, (_, i) => a[i]);\n" + "".join(parts) +
          "console.log(JSON.stringify([whoName('kid_phone', true), whoName('kid', false), whoName('', true), whoName('anna', true, s => s),"
          " callText('Kid', 'sent'), callText('Kid', 'reached'), callText('Kid', 'none')]))")
    out = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=20)
    assert json.loads(out.stdout) == ["Kid phone", "kid", "", "Anna", "Calling Kid", "The call reached Kid", "No sign from Kid yet"], out.stderr


def test_home_is_the_phone_s_own_items_else_the_house_favourites_and_no_favourites_tab(phones, monkeypatch):
    """Home (tab my) shows what the dashboard chose for the phone; nothing chosen: the house favourites in their order."""
    c = TestClient(core.app)
    seen, ctl = phones["seen"], phones["ctl"]
    monkeypatch.setattr(core, "favorites", [{"device": ctl, "code": "", "alias": "Fav one"}, {"device": phones["hidden"], "code": ""}])
    kid = c.get("/api/family/me/ui", headers=_phone(PHONE)).json()
    home = kid["tabs"][0]
    assert home["id"] == "my" and home.get("from") == "favourites" and [x["id"] for x in home["cards"]] == [ctl], home   # its rights still
    assert home["cards"][0]["title"] == "Fav one" and "my" not in home["cards"][0]
    assert home["cards"][0]["fav"] == {"dev": ctl, "code": ""}                     # the app's edit starts from what Home shows
    assert "fav" not in [t["id"] for t in kid["tabs"]]
    assert c.get("/api/family/me/ui?lang=ru", headers=_phone(PHONE)).json()["tabs"][0]["title"] == "Главная"     # i18n
    assert c.put("/api/family/kid/screen", headers=HOUSE, json={"items": [{"dev": seen, "code": ""}]}).status_code == 200
    home = c.get("/api/family/me/ui", headers=_phone(PHONE)).json()["tabs"][0]
    assert "from" not in home and [x["id"] for x in home["cards"]] == [seen] and home["cards"][0]["my"] == {"dev": seen, "code": ""}


def test_the_phone_edits_its_own_home_with_the_options_of_its_rights(phones):
    """The app's "+" asks GET /api/family/me/screen/options (only what its rights see, even a restricted phone) and saves
    PUT /api/family/me/screen: the same screen the dashboard edits; a device outside its rights is dropped."""
    c = TestClient(core.app)
    seen, hidden = phones["seen"], phones["hidden"]
    r = c.get("/api/family/me/screen/options?lang=ru", headers=_phone(PHONE))
    assert r.status_code == 200, r.text
    devs = [d["dev"] for d in r.json()["devices"]]
    assert seen in devs and hidden not in devs
    assert c.get("/api/family/me/screen/options").status_code in (401, 403, 404)
    r = c.put("/api/family/me/screen", headers=_phone(PHONE), json={"items": [{"dev": hidden, "code": ""}, {"dev": seen, "code": ""}]})
    assert r.status_code == 200 and r.json()["items"] == [{"dev": seen, "code": ""}], r.text
    assert c.get("/api/family/kid/screen", headers=HOUSE).json()["items"] == [{"dev": seen, "code": ""}]


def test_the_phone_s_rooms_are_chosen_in_the_dashboard_and_the_phone_s_own_put_keeps_them(phones, monkeypatch):
    monkeypatch.setattr(core, "_save_settings", lambda: None)
    seen, ctl = phones["seen"], phones["ctl"]
    old = [dict(r) for r in core._rooms]
    core._rooms.extend([{"id": "rm_a", "name": "A", "devices": [seen]}, {"id": "rm_b", "name": "B", "devices": [ctl]}, {"id": "rm_c", "name": "C", "devices": []}])
    try:
        c = TestClient(core.app)
        tabs = lambda: [t["id"] for t in c.get("/api/family/me/ui", headers=_phone(PHONE)).json()["tabs"] if t["id"].startswith("room:rm_")]
        assert tabs() == ["room:rm_a", "room:rm_b"]                                            # none chosen: every room it sees
        r = c.put("/api/family/kid/screen", headers=HOUSE, json={"items": [], "rooms": ["rm_b", "nope", "rm_b"]}).json()
        assert r["rooms"] == ["rm_b"] and tabs() == ["room:rm_b"]                               # an unknown room and a twin go
        assert c.get("/api/family/kid/screen", headers=HOUSE).json()["rooms"] == ["rm_b"]
        assert c.put("/api/family/me/screen", headers=_phone(PHONE), json={"items": []}).json()["rooms"] == ["rm_b"]   # the app's own PUT keeps them
        assert c.put("/api/family/kid/screen", headers=HOUSE, json={"items": [], "rooms": None}).json()["rooms"] is None and len(tabs()) == 2
        opt = c.get("/api/family/kid/screen/options", headers=HOUSE).json()
        assert {d["dev"] for d in opt["devices"]} == {seen, ctl} and [r["id"] for r in opt["rooms"] if r["id"].startswith("rm_")] == ["rm_a", "rm_b"]
        assert next(d for d in opt["devices"] if d["dev"] == seen)["room"] == "A"
        assert c.get("/api/family/kid/screen/options", headers=_phone(FULL)).status_code == 403
        assert c.get("/api/family/nobody/screen/options", headers=HOUSE).status_code == 404
    finally:
        core._rooms[:] = old


def test_options_offer_a_whole_card_its_channels_and_one_remote():
    ui = sys.modules["yashome_plugins.family._ui"]
    d = {"id": "o_tv", "name": "TV", "category": "tv", "controls": [{"kind": "switch", "code": "power", "label": "Power"},
         {"kind": "ir_press", "code": "ir_ok", "label": "OK", "part": "ir"}, {"kind": "ir_press", "code": "ir_up", "label": "Up", "part": "ir"}]}
    old = dict(core.DEVICES)
    core.DEVICES.clear(); core.DEVICES["o_tv"] = d
    try:
        dev = ui.options(None, "en")["devices"][0]
        assert dev["dev"] == "o_tv" and [i["code"] for i in dev["items"]] == ["power", "*ir"]
    finally:
        core.DEVICES.clear(); core.DEVICES.update(old)


def test_phone_settings_are_set_by_the_dashboard_sent_to_the_phone_and_read_by_it(phones, monkeypatch):
    c = TestClient(core.app)
    sent, calls = [], []
    monkeypatch.setattr(me, "_send_live", lambda uid, cmd: sent.append((uid, cmd)) or uid == "adult")
    monkeypatch.setattr(me, "_bridge", lambda m, p, b=None, **kw: calls.append((m, p, b)) or ([{"uid": "kid"}] if p == "/list" else {}))
    me_ = lambda h: c.get("/api/family/me", headers=h).json()["prefs"]
    assert me_(_phone(PHONE)) == {"beacons": None, "debug": None, "lang": None, "log_wanted": False}     # not set here: the phone's own
    r = c.put("/api/family/kid/prefs", headers=HOUSE, json={"beacons": True, "lang": "ru"}).json()
    assert r["beacons"] is True and r["lang"] == "ru" and r["debug"] is None and r["now"] is False
    assert sent[-1] == ("kid", {"cmd": "prefs", "beacons": True, "lang": "ru"})                        # only what was set
    assert me._pending_cmds["kid"] == [sent[-1][1]] and ("POST", "/tickle", {"uid": "kid", "priority": "normal"}) in calls
    c.put("/api/family/kid/prefs", headers=HOUSE, json={"debug": True})
    assert [x["cmd"] for x in me._pending_cmds["kid"]] == ["prefs"] and me._pending_cmds["kid"][0]["debug"] is True   # one of its kind waits
    assert me_(_phone(PHONE))["beacons"] is True and me_(_phone(PHONE))["lang"] == "ru"
    assert c.put("/api/family/adult/prefs", headers=HOUSE, json={"debug": True}).json()["now"] is True            # live: no queue
    assert "adult" not in me._pending_cmds
    assert c.put("/api/family/kid/prefs", headers=HOUSE, json={"lang": "xx"}).status_code == 400
    assert c.put("/api/family/kid/prefs", headers=_phone(FULL), json={"debug": True}).status_code == 403
    assert c.put("/api/family/nobody/prefs", headers=HOUSE, json={"debug": True}).status_code == 404
    listed = {p["uid"]: p for p in c.get("/api/family", headers=HOUSE).json()}
    assert listed["kid"]["prefs"]["beacons"] is True


def test_the_dashboard_asks_for_the_log_and_the_flag_stays_until_it_comes(phones, logs_dir, monkeypatch):
    c = TestClient(core.app)
    monkeypatch.setattr(me, "_send_live", lambda uid, cmd: False)
    monkeypatch.setattr(me, "_bridge", lambda m, p, b=None, **kw: {})
    assert c.post("/api/family/kid/logrequest", headers=HOUSE).json() == {"now": False}
    assert me._pending_cmds["kid"] == [{"cmd": "log"}]
    assert c.get("/api/family/me", headers=_phone(PHONE)).json()["prefs"]["log_wanted"] is True
    assert c.post("/api/family/kid/logrequest", headers=_phone(FULL)).status_code == 403
    assert c.post("/api/family/me/log", headers=_phone(PHONE), json={"text": "the log"}).status_code == 200
    assert c.get("/api/family/me", headers=_phone(PHONE)).json()["prefs"]["log_wanted"] is False
