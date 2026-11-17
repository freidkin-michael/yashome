"""panels, ESP side: layouts go onto the house bus, a panel's commands reach only its own devices, new
screens bind by their code, builds go through safe mode before the upload."""
import json
import os
import pathlib
import re
import sys
import time
import types

import pytest
from fastapi.testclient import TestClient

import app as core

me = sys.modules["yashome_plugins.panels"]
esp = sys.modules["yashome_plugins.panels._esp"]
PORT = esp._port
HOUSE = {"Authorization": "Bearer " + os.environ["DASHBOARD_TOKEN"]}
_REAL_BROKER = esp._broker


SIZES = ["RAM:   [===       ]  35.0% (used 119455 bytes from 341760 bytes)",
         "Flash: [==        ]  20.0% (used 1627731 bytes from 8126464 bytes)"]     # as a real compile prints them


class FakeBuild:
    """The build plug-in's client as the server behaves: its job names, a held job waits in "ready"."""
    NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")

    def __init__(self):
        self.jobs, self.released, self.aborted, self.end = [], [], [], "done"
        self.calls = {}

    def submit(self, name, files, main="main.yaml", ota=None):
        if not self.NAME_RE.fullmatch(name):
            raise core.HTTPException(400, "build server: name: a-z 0-9 -, 1-40 chars")
        self.jobs.append({"name": name, "files": files, "ota": ota})
        return f"job{len(self.jobs)}"

    def job(self, jid):
        n = self.calls[jid] = self.calls.get(jid, 0) + 1
        if jid not in self.released:
            return {"state": "compiling" if n == 1 else "ready", "progress": 50, "log": SIZES}
        return {"state": self.end, "progress": 100, "log": []}

    def release(self, jid, abort=False):
        assert self.job(jid)["state"] == "ready", "released before the job was ready"
        (self.aborted if abort else self.released).append(jid)


class Cli:
    def __init__(self):
        self.sent = []

    def publish(self, t, p=None, retain=False, qos=0):
        self.sent.append((t, p, retain))


@pytest.fixture(autouse=True)
def house(monkeypatch):
    monkeypatch.setattr(me, "_layouts", {})
    monkeypatch.setattr(me, "_save_layouts", lambda: None)
    fb, cli, broker, persisted, house_state = FakeBuild(), Cli(), [], [], {"broker_up": True}
    monkeypatch.setattr(esp, "_build", lambda: fb)
    monkeypatch.setattr(core, "_mqtt_client", cli)
    for k, v in (("HOUSE_WIFI_SSID", "net"), ("HOUSE_WIFI_PASSWORD", "pw-for-tests"),
                 ("MQTT_PANELS_PASSWORD", "mq-for-tests"), ("PANELS_OTA_PASSWORD", "ota-for-tests"),
                 ("PANELS_AP_PASSWORD", "ap-for-tests"), ("BIND_ADDRESS", "192.0.2.1")):
        monkeypatch.setenv(k, v)
    arp({"192.0.2.21": "a1b2c3d4e5f6", "192.0.2.22": "0a0b0c0d0e0f"})
    esp._new.clear()
    esp._ips.clear()
    esp._jobs.clear()
    esp.KEYS.unlink(missing_ok=True)
    ports = {"closes": True, "opens": True}
    monkeypatch.setattr(esp, "_port", lambda ip, port, want_open, wait: ports["opens" if want_open else "closes"])
    monkeypatch.setattr(esp, "_broker", lambda cmds: broker.append(cmds) or house_state["broker_up"])
    monkeypatch.setattr(esp, "_persist", lambda: persisted.append(1))
    esp.ACCOUNTS.unlink(missing_ok=True)
    monkeypatch.setattr(esp.threading, "Thread", lambda target, args=(), daemon=None, name=None: type("T", (), {
        "start": lambda self: target(*args)})())
    monkeypatch.setattr(esp.time, "sleep", lambda s: None)
    devs = sorted(core.DEVICES)
    yield {"fb": fb, "cli": cli, "on": devs[0], "off": devs[1], "ports": ports, "broker": broker,
           "state": house_state, "persisted": persisted}
    esp.ACCOUNTS.unlink(missing_ok=True)


def arp(table, age=0):
    (core.plugin_state("panels") / "arp.json").write_text(json.dumps({"updated": time.time() - age, "arp": table}))


def _w(**kw):
    return {"id": "w1", "type": "toggle", "x": 40, "y": 40, "w": 200, "h": 80, **kw}


def test_widget_topics_go_onto_the_house_bus(house, monkeypatch):
    on = "lamp_t"
    monkeypatch.setitem(core.DEVICES, on, {"id": on, "controls": [], "_ctl": {"state": {"kind": "switch"}}})
    monkeypatch.setitem(core.DEVICES, "thermo", {"id": "thermo", "controls": [
        {"code": "temperature", "state_topic": "zigbee2mqtt/thermo"}], "_ctl": {"temperature": {"kind": "sensor"}}})
    lay = {"hw": "waveshare7", "widgets": [
        _w(state_topic=f"home/state/{on}/state", cmd_topic=f"home/cmd/{on}/state", state_on="ON"),
        _w(id="w2", type="sensor", state_topic="zigbee2mqtt/thermo")]}
    out = esp.bus_layout("p1", lay)["widgets"]
    assert out[0]["cmd_topic"] == f"panel/p1/cmd/{on}/state" and out[0]["state_topic"] == f"home/state/{on}/state"
    assert (out[0]["state_on"], out[0]["cmd_on"], out[0]["cmd_off"]) == ("true", "true", "false")
    assert out[1]["state_topic"] == "home/state/thermo/temperature"
    monkeypatch.setitem(core.DEVICES, "door", {"id": "door", "controls": [], "_ctl": {
        "contact": {"kind": "sensor_text"}, "mode": {"kind": "setting_enum"}, "level": {"kind": "bright"}}})
    out = esp.bus_layout("p1", {"widgets": [
        _w(id="a", type="sensor", state_topic="home/state/door/contact", state_on="open"),
        _w(id="b", type="button", cmd_topic="home/cmd/door/mode", cmd_payload="cool"),
        _w(id="c", type="dimmer", state_topic="home/state/door/level", dim_topic="home/cmd/door/level",
           state_max=255, cmd_max=255)]})["widgets"]
    assert out[0]["state_on"] == "open" and out[1]["cmd_payload"] == "cool"
    monkeypatch.setitem(core.DEVICES, "vol", {"id": "vol", "controls": [], "_ctl": {"level": {"kind": "setting_enum"}}})
    btn = lambda pay: esp.bus_layout("p1", {"widgets": [_w(type="button", cmd_topic="home/cmd/lamp_t/state",
                                                         cmd_payload=pay)]})["widgets"][0]["cmd_payload"]
    assert [btn(x) for x in ("OFF", "0", "on", "1", "toggle")] == ["false", "false", "true", "true", "toggle"]
    vol = esp.bus_layout("p1", {"widgets": [_w(type="dimmer", state_topic="home/state/vol/level", state_max=30)]})
    assert vol["widgets"][0]["state_max"] == 30
    assert out[2]["state_topic"] == "home/state/door/level_pct" and (out[2]["state_max"], out[2]["cmd_max"]) == (100, 100)
    with pytest.raises(core.HTTPException):
        esp.bus_layout("p1", {"widgets": [_w(state_topic="somewhere/else")]})


def test_a_panel_command_reaches_only_what_its_widgets_send(house, monkeypatch):
    on, off = house["on"], house["off"]
    me._layouts["p1"] = {"hw": "waveshare7", "widgets": [
        _w(cmd_topic=f"home/cmd/{on}/state", state_topic=f"home/state/{on}/state"),
        _w(id="w2", type="sensor", state_topic=f"home/state/{off}/battery"),
        {"id": "w3", "type": "remote", "x": 0, "y": 0, "w": 9, "h": 9, "device": off, "buttons": [{"id": "power"}]}]}
    me._layouts["tab"] = {"hw": "android", "widgets": [_w(cmd_topic=f"home/cmd/{on}/state")]}
    seen = []
    monkeypatch.setattr(core, "mqtt_command", lambda d, c, p, t="": seen.append((d, c, p)))
    for parts, retain in ((["panel", "p1", "cmd", on, "state"], False), (["panel", "p1", "cmd", on, "other"], False),
                          (["panel", "p1", "cmd", off, "state"], False), (["panel", "p1", "cmd", off, "ir_power"], False),
                          (["panel", "p1", "cmd", on, "state"], True), (["panel", "tab", "cmd", on, "state"], False),
                          (["panel", "nope", "cmd", on, "state"], False)):
        esp._on_mqtt(parts, b"true", retain)
    assert seen == [(on, "state", b"true"), (off, "ir_power", b"true")]


def test_a_new_screen_binds_by_its_code_and_gets_its_firmware(house):
    c = TestClient(core.app)
    ann = {"hw": "waveshare7", "code": "123456", "mac": "AA:BB", "node": "panel-new", "ip": "192.0.2.21"}
    esp._on_mqtt(["panel", "_new", "A1B2C3D4E5F6"], json.dumps(ann).encode(), True)
    esp._on_mqtt(["panel", "_new", "A1B2C3D4E5F6"], json.dumps({**ann, "ip": "203.0.113.9"}).encode(), True)
    esp._on_mqtt(["panel", "_new", "A1B2C3D4E5F6"], b"", True)
    esp._on_mqtt(["panel", "_new", "A1B2C3D4E5F6"], json.dumps({**ann, "hw": "onx35"}).encode(), True)
    lst = c.get("/api/panels/discovered", headers=HOUSE).json()["esp"]
    assert lst[0]["hw"] == "waveshare7"
    assert [e["mac"] for e in lst] == ["a1b2c3d4e5f6"] and "code" not in lst[0]
    bind = lambda **kw: c.post("/api/panels/bind_esp", headers=HOUSE, json={"mac": "a1b2c3d4e5f6", "code": "123456",
                                                                           "panel": "hall-1", **kw})
    assert bind(code="000000").status_code == 400
    arp({"192.0.2.21": "ffffffffffff"})
    assert bind().status_code == 409
    arp({"192.0.2.21": "a1b2c3d4e5f6"}, age=120)
    assert bind().status_code == 503
    arp({"192.0.2.21": "a1b2c3d4e5f6"})
    esp._on_mqtt(["panel", "_new", "0A0B0C0D0E0F"], json.dumps({**ann, "ip": "192.0.2.22"}).encode(), True)
    assert bind().status_code == 409
    esp._new.pop("0a0b0c0d0e0f")
    for bad in ("Hall 1", "hall_1"):
        assert bind(panel=bad).status_code == 400 and bad not in me._layouts
    me._layouts["other"] = {"hw": "waveshare7", "widgets": [], "mac": "a1b2c3d4e5f6"}
    assert bind().status_code == 409                                     # this screen is panel "other" already
    me._layouts.pop("other")
    house["fb"].end = "error"
    assert bind().status_code == 200 and [e["mac"] for e in esp.new_list()] == ["a1b2c3d4e5f6"]
    house["fb"].end = "done"
    assert c.post("/api/panels/bind_esp", json={"mac": "a1b2c3d4e5f6", "code": "123456", "panel": "x"}).status_code == 401
    r = bind()
    assert r.status_code == 200, r.text
    job = house["fb"].jobs[-1]
    assert job["ota"] == {"address": "192.0.2.21", "hold": True} and b"panel/${name}" in job["files"]["main.yaml"]
    assert ("panel/_newcmd/A1B2C3D4E5F6/safe_mode", "123456", False) in house["cli"].sent and esp._ips["hall-1"] == "192.0.2.21"
    assert "ota-for-tests" in job["files"]["secrets.yaml"] and "panel-hall-1" in job["files"]["secrets.yaml"]   # its own account
    assert any(k.startswith("icons/") and isinstance(v, bytes) for k, v in job["files"].items())
    assert me._layouts["hall-1"]["hw"] == "waveshare7" and (me._layouts["hall-1"]["w"], me._layouts["hall-1"]["h"]) == (800, 480)
    assert ("panel/_new/A1B2C3D4E5F6", None, True) in house["cli"].sent and esp.new_list() == []
    assert "ap-for-tests" in job["files"]["secrets.yaml"] and me._layouts["hall-1"]["mac"] == "a1b2c3d4e5f6"



@pytest.mark.parametrize("hw,on", [("waveshare7", True), ("knob128", None)])
def test_a_new_screen_starts_with_its_content_fit_on_and_a_bound_panel_keeps_its_record(house, hw, on):
    c = TestClient(core.app)
    ann = {"hw": hw, "code": "123456", "mac": "AA:BB", "node": "panel-new", "ip": "192.0.2.21"}
    bind = lambda panel: c.post("/api/panels/bind_esp", headers=HOUSE, json={"mac": "a1b2c3d4e5f6",  # noqa: E731
                                                                              "code": "123456", "panel": panel})
    esp._on_mqtt(["panel", "_new", "A1B2C3D4E5F6"], json.dumps(ann).encode(), True)
    r = bind("hall-1")
    assert r.status_code == 200, r.text
    assert me._layouts["hall-1"].get("fit_content") is on                  # the knob never has it
    me._layouts.pop("hall-1")
    prof = esp.gen.profiles()[hw]
    me._layouts["hall-2"] = {"hw": hw, "w": prof["w"], "h": prof["h"], "widgets": [], "title": "Hall"}
    esp._on_mqtt(["panel", "_new", "A1B2C3D4E5F6"], json.dumps(ann).encode(), True)
    assert bind("hall-2").status_code == 200
    assert "fit_content" not in me._layouts["hall-2"]


def test_a_build_flashes_only_a_confirmed_mac_through_safe_mode(house):
    c = TestClient(core.app)
    me._layouts["p1"] = {"hw": "waveshare7", "w": 800, "h": 480, "widgets": []}
    flash = lambda: c.post("/api/panels/p1/build", headers=HOUSE, json={"ota": True})
    row = lambda: next(p for p in c.get("/api/panels", headers=HOUSE).json() if p["name"] == "p1")
    esp._on_mqtt(["panel", "p1", "ip"], b"192.0.2.22", True)
    assert flash().status_code == 409 and "mac" not in me._layouts["p1"]
    assert row()["candidate"] == {"ip": "192.0.2.22", "mac": "0a0b0c0d0e0f"}
    assert c.put("/api/panels/p1/mac", json={"mac": "0a0b0c0d0e0f"}).status_code == 401
    assert c.put("/api/panels/p1/mac", headers=HOUSE, json={"mac": "nope"}).status_code == 400
    assert c.put("/api/panels/p1/mac", headers=HOUSE, json={"mac": "0A0B0C0D0E0F"}).status_code == 200
    assert row()["mac"] == "0a0b0c0d0e0f" and row()["candidate"] is None
    house["ports"]["closes"] = False
    r = flash()
    assert r.status_code == 200 and house["fb"].jobs[-1]["ota"] == {"address": "192.0.2.22", "hold": True}
    assert house["fb"].released == [] and house["fb"].aborted == [r.json()["job"]]
    assert ("panel/p1/safe_mode/command", "PRESS", False) in house["cli"].sent
    st = c.get("/api/panels/p1/build", headers=HOUSE).json()
    assert st["phase"] == "error" and "restart" in st["error"]
    house["ports"].update(closes=True, opens=False)
    flash()
    assert house["fb"].released == [] and "safe mode" in esp._jobs["p1"]["error"]
    me._layouts["p1"]["mac"] = "0A0B0C0D0E0F"
    arp({"192.0.2.30": "0a0b0c0d0e0f"})
    house["ports"]["opens"] = True
    r = flash()
    assert house["fb"].jobs[-1]["ota"]["address"] == "192.0.2.30" and house["fb"].released == [r.json()["job"]]
    assert esp._jobs["p1"]["phase"] == "done" and json.loads(esp.JOBS.read_text())["p1"]["id"] == r.json()["job"]
    me._layouts["tab"] = {"hw": "android", "widgets": []}
    assert c.post("/api/panels/tab/build", headers=HOUSE, json={}).status_code == 400


def test_the_address_is_checked_again_before_the_upload_and_one_flash_at_a_time(house, monkeypatch):
    c = TestClient(core.app)
    me._layouts["p1"] = {"hw": "waveshare7", "w": 800, "h": 480, "widgets": [], "mac": "0a0b0c0d0e0f"}
    monkeypatch.setattr(esp, "_port", lambda ip, port, want_open, wait: (want_open or arp({"192.0.2.22": "ffffffffffff"})
                                                                          or True))
    assert c.post("/api/panels/p1/build", headers=HOUSE, json={"ota": True}).status_code == 200
    assert house["fb"].released == [] and "MAC" in esp._jobs["p1"]["error"]
    esp._jobs["p1"].update(phase="compiling", started=time.time())
    arp({"192.0.2.22": "0a0b0c0d0e0f"})
    assert c.post("/api/panels/p1/build", headers=HOUSE, json={"ota": True}).status_code == 409


def test_a_bad_or_stale_arp_file_is_no_view_of_the_network(house):
    f = core.plugin_state("panels") / "arp.json"
    for bad in ('[]', '{"updated": "x", "arp": {}}', '{"updated": 1e400, "arp": {"192.0.2.1": "a"}}',
                '{"updated": %d, "arp": []}' % time.time(), 'nope'):
        f.write_text(bad)
        assert esp._arp() == {}, bad


def test_new_screens_expire_and_are_capped(house, monkeypatch):
    for i in range(esp.NEW_MAX + 5):
        esp._on_mqtt(["panel", "_new", f"{i:012x}"], json.dumps({"hw": "waveshare7", "code": "1"}).encode(), True)
    assert len(esp.new_list()) == esp.NEW_MAX
    monkeypatch.setattr(esp.time, "time", lambda: 10 ** 10)
    assert esp.new_list() == []
    esp._on_mqtt(["panel", "nope", "ip"], b"192.0.2.5", True)
    assert "nope" not in esp._ips


def test_missing_secrets_are_named(house, monkeypatch):
    c = TestClient(core.app)
    monkeypatch.delenv("HOUSE_WIFI_SSID")
    r = c.post("/api/panels/starter/waveshare7", headers=HOUSE)
    assert r.status_code == 400 and "wifi_ssid" in r.json()["detail"]
    monkeypatch.setenv("HOUSE_WIFI_SSID", "net")
    assert c.post("/api/panels/starter/nope", headers=HOUSE).status_code == 404
    r = c.post("/api/panels/starter/waveshare7", headers=HOUSE)
    assert r.status_code == 200 and house["fb"].jobs[-1]["name"] == "starter-waveshare7"
    assert "panel/_new/" in house["fb"].jobs[-1]["files"]["main.yaml"].decode()


def test_the_hardware_list_comes_from_the_profiles():
    hw = {h["hw"]: h for h in TestClient(core.app).get("/api/panels/hw", headers=HOUSE).json()}
    assert {"waveshare7", "onx35"} <= set(hw) and (hw["onx35"]["w"], hw["onx35"]["h"]) == (480, 320)
    assert hw["onx35"]["pages_max"] == 3 and hw["waveshare7"]["pages_max"] == 3 and hw["knob128"]["pages_max"] == 1     # no key = 1


@pytest.mark.parametrize("text", ["pages_max: 3\n", "pages_max: 1\n"])
def test_a_profile_has_no_page_limit_of_its_own(monkeypatch, tmp_path, text):
    """The page engine (firmware/page_engine.py) sets the limit for every panel: a profile's own number is refused."""
    src = (me._esp.gen.PROFILES_DIR / "onx35.yaml").read_text(encoding="utf-8")
    (tmp_path / "onx35.yaml").write_text(text + src, encoding="utf-8")
    monkeypatch.setattr(me._esp.gen, "PROFILES_DIR", tmp_path)
    with pytest.raises(ValueError, match="pages_max"):
        me._esp.gen.load_profile("onx35")


def test_the_esp_screens_turn_pages_by_the_engine(monkeypatch):
    eng = me._esp.gen.pages
    monkeypatch.setitem(eng.RULES, "idle_ms", 45000)
    monkeypatch.setitem(eng.RULES, "swipe_part", 4)
    monkeypatch.setitem(eng.RULES, "swipe_ratio", 3)
    y = _pages_yaml("waveshare7")
    assert "millis() - id(g_touch_t) > 45000;" in y and "lv_indev_set_gesture_min_distance(i, 120);" in y
    assert "abs(dx) < 3 * abs(dy)) return false;" in y and "dx > -120 ||" in y


def test_one_page_changes_neither_what_a_screen_gets_nor_its_firmware(monkeypatch):
    sent = []
    monkeypatch.setattr(me, "_layouts", {})
    monkeypatch.setattr(me, "_publish", lambda name: sent.append(json.dumps(me._layouts[name], sort_keys=True)))
    monkeypatch.setattr(me, "_save_layouts", lambda: None)
    w = {"id": "c", "type": "clock", "x": 0, "y": 0, "w": 90, "h": 40}
    c = TestClient(core.app)
    base = {"hw": "onx35", "w": 480, "h": 320}
    assert c.put("/api/panels/one/layout", json={**base, "widgets": [w]}, headers=HOUSE).status_code == 200
    plain = me._esp.gen.generate("one", json.loads(sent[-1]))
    assert c.put("/api/panels/one/layout", json={**base, "widgets": [{**w, "page": "a"}], "pages": [{"id": "a", "name": "Home"}]},
                 headers=HOUSE).status_code == 200
    assert sent[0] == sent[-1] and me._esp.gen.generate("one", json.loads(sent[-1])) == plain



def test_the_screens_account_writes_its_bus_but_never_reads_new_screens(tmp_path):
    import pathlib
    import shutil
    import subprocess
    root = pathlib.Path(core.__file__).parent
    (tmp_path / "tools").mkdir()
    for f in ("mkpasswd.py", "pluginlib.py"):
        shutil.copy(root / "tools" / f, tmp_path / "tools")
    (tmp_path / "config" / "mosquitto").mkdir(parents=True)
    (tmp_path / "plugins" / "devices").mkdir(parents=True)
    shutil.copytree(pathlib.Path(me.__file__).parent, tmp_path / "plugins" / "devices" / "panels")
    (tmp_path / ".env").write_text("PLUGINS=panels\nMQTT_PASSWORD=p1\nMQTT_PANELS_PASSWORD=p2\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("MQTT_", "PLUGINS"))}
    r = subprocess.run([sys.executable, str(tmp_path / "tools" / "mkpasswd.py")], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    dyn = json.loads((tmp_path / "config/mosquitto/dynamic-security.json").read_text())
    acls = {(a["acltype"], a["topic"], a["allow"]): a["priority"]
            for a in next(x for x in dyn["roles"] if x["rolename"] == "panels")["acls"]}
    assert ("publishClientSend", "panel/#", True) in acls and ("subscribePattern", "home/state/#", True) in acls
    assert acls[("publishClientReceive", "panel/_new/#", False)] > acls[("publishClientReceive", "panel/#", True)]
    assert ("publishClientSend", "home/state/#", True) not in acls
    dev = {(a["acltype"], a["topic"], a["allow"]) for a in next(x for x in dyn["roles"] if x["rolename"] == "devices")["acls"]}
    assert ("publishClientReceive", "panel/_new/#", False) in dev


def test_a_closed_port_takes_two_failed_connects_in_a_row(monkeypatch):
    seq = iter([OSError(), None, OSError(), OSError(), OSError()])

    class Conn:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def connect(addr, timeout):
        e = next(seq)
        if e:
            raise e
        return Conn()
    monkeypatch.setattr(esp.socket, "create_connection", connect)
    monkeypatch.setattr(esp.time, "sleep", lambda s: None)
    assert PORT("192.0.2.9", 3232, False, 60)
    assert len(list(seq)) == 1          # closed, open, closed, closed: decided; the last read is not taken


def test_names_jobs_after_a_restart_and_a_deleted_panel(house, monkeypatch):
    for good, ok in (("hall-1", True), ("hall-", False), ("-hall", False), ("hall_1", False), ("a" * 24, True)):
        assert bool(esp.ESP_NAME.fullmatch(good)) is ok, good
    with pytest.raises(ValueError, match="delete it and make it again"):
        esp.gen.generate("hall-", {"hw": "waveshare7", "widgets": []})
    esp.JOBS.write_text(json.dumps({"p1": {"id": "j1", "phase": "safe_mode"}, "p2": {"id": "j2", "phase": "done"}}))
    jobs = esp._load_jobs()
    assert jobs["p1"]["phase"] == "error" and "restart" in jobs["p1"]["error"] and jobs["p2"]["phase"] == "done"
    me._layouts["p2"] = {"hw": "waveshare7", "widgets": []}
    esp._jobs.update(jobs)
    assert TestClient(core.app).delete("/api/panels/p2", headers=HOUSE).status_code == 200 and "p2" not in esp._jobs


def test_service_keys_follow_the_firmware_and_only_the_dashboard_flashes(house, monkeypatch):
    c = TestClient(core.app)
    me._layouts["p1"] = {"hw": "waveshare7", "w": 800, "h": 480, "widgets": [], "mac": "0a0b0c0d0e0f"}
    flash = lambda h=HOUSE: c.post("/api/panels/p1/build", headers=h, json={"ota": True})
    assert flash().status_code == 200
    first = esp._keys()["p1"]["live"]
    assert ("panel/p1/safe_mode/command", "PRESS", False) in house["cli"].sent
    assert first.encode() in house["fb"].jobs[-1]["files"]["main.yaml"]
    assert flash().status_code == 200
    assert ("panel/p1/safe_mode/command", first, False) in house["cli"].sent and esp._keys()["p1"]["live"] != first
    house["fb"].end = "error"
    flash()
    assert esp._keys()["p1"]["live"] != esp._keys()["p1"]["next"]
    monkeypatch.setattr(core, "TOKEN_CHECKS", core.TOKEN_CHECKS + [lambda tok, m, path: tok == "a-full-phone"])
    phone = {"Authorization": "Bearer a-full-phone"}
    assert flash(phone).status_code == 403
    for path, body in (("/api/panels/p1/mac", {"mac": "0a0b0c0d0e0f"}), ("/api/panels/bind_esp", {"mac": "x", "code": "1", "panel": "p"}),
                       ("/api/panels/starter/waveshare7", {})):
        assert c.request("PUT" if path.endswith("/mac") else "POST", path, headers=phone, json=body).status_code == 403, path


def test_a_compile_error_frees_the_panel(house):
    c = TestClient(core.app)
    me._layouts["p1"] = {"hw": "waveshare7", "w": 800, "h": 480, "widgets": [], "mac": "0a0b0c0d0e0f"}
    house["fb"].job = lambda jid: {"state": "error", "error": "compile"}
    assert c.post("/api/panels/p1/build", headers=HOUSE, json={"ota": True}).status_code == 200
    assert esp._jobs["p1"]["phase"] == "error"
    assert c.post("/api/panels/p1/build", headers=HOUSE, json={"ota": False}).status_code == 200
    assert not esp._busy("p1")


def test_a_failure_after_the_compile_calls_the_held_job_off(house, monkeypatch):
    me._layouts["p1"] = {"hw": "waveshare7", "w": 800, "h": 480, "widgets": [], "mac": "0a0b0c0d0e0f"}

    def boom(*a, **kw):
        raise OSError("broker gone")
    monkeypatch.setattr(house["cli"], "publish", boom)
    r = TestClient(core.app).post("/api/panels/p1/build", headers=HOUSE, json={"ota": True})
    assert house["fb"].aborted == [r.json()["job"]] and "broker gone" in esp._jobs["p1"]["error"]


def test_a_knob_is_built_and_flashed_like_a_screen(house, monkeypatch):
    lamp = "lamp_k"
    monkeypatch.setitem(core.DEVICES, lamp, {"id": lamp, "controls": [], "_ctl": {"state": {"kind": "switch"},
                                                                                "brightness": {"kind": "bright"}}})
    me._layouts["knob-1"] = {"hw": "knob128", "w": 240, "h": 240, "mac": "0a0b0c0d0e0f", "widgets": [
        {"id": "r1", "type": "dimmer", "x": 0, "y": 0, "w": 1, "h": 1, "text": "Lamp",
         "state_topic": f"home/state/{lamp}/brightness", "dim_topic": f"home/cmd/{lamp}/brightness",
         "onoff_topic": f"home/state/{lamp}/state", "cmd_topic": f"home/cmd/{lamp}/state"}]}
    r = TestClient(core.app).post("/api/panels/knob-1/build", headers=HOUSE, json={"ota": True})
    assert r.status_code == 200, r.text
    text = house["fb"].jobs[-1]["files"]["main.yaml"].decode()
    assert "esp32-c3" in text and "panel/knob-1/cmd/lamp_k/brightness" in text and "home/state/lamp_k/brightness_pct" in text
    assert (lamp, "state") in esp.allowed_commands("knob-1") and (lamp, "brightness") in esp.allowed_commands("knob-1")


def test_a_builder_shaped_ac_row_reads_and_sends_true_false(house, monkeypatch):
    monkeypatch.setitem(core.DEVICES, "ac_t", {"id": "ac_t", "controls": [], "_ctl": {
        "power": {"kind": "switch"}, "setpoint": {"kind": "sensor"}}})
    out = esp.bus_layout("k", {"widgets": [{"id": "r1", "type": "climate", "x": 0, "y": 0, "w": 1, "h": 1,
        "state_topic": "home/state/ac_t/setpoint", "onoff_topic": "home/state/ac_t/power",
        "cmd_topic": "home/cmd/ac_t/power", "dim_topic": "home/cmd/ac_t/setpoint",
        "state_on": "ON", "cmd_on": "ON", "cmd_off": "OFF"}]})["widgets"][0]
    assert (out["state_on"], out["cmd_on"], out["cmd_off"]) == ("true", "true", "false")


def test_an_ac_tile_power_command_is_a_switch_too(house, monkeypatch):
    monkeypatch.setitem(core.DEVICES, "ac_p", {"id": "ac_p", "controls": [], "_ctl": {"power": {"kind": "switch"}}})
    out = esp.bus_layout("p", {"widgets": [{"id": "a", "type": "ac", "x": 0, "y": 0, "w": 1, "h": 1,
        "power_cmd": "home/cmd/ac_p/power", "cmd_on": "ON", "cmd_off": "OFF"}]})["widgets"][0]
    assert (out["cmd_on"], out["cmd_off"]) == ("true", "false")


def test_a_knob_with_a_builder_made_switchless_dimmer_builds(house, monkeypatch):
    monkeypatch.setitem(core.DEVICES, "strip", {"id": "strip", "controls": [], "_ctl": {"level": {"kind": "bright"}}})
    me._layouts["knob-2"] = {"hw": "knob128", "w": 240, "h": 240, "mac": "0a0b0c0d0e0f", "widgets": [
        {"id": "r1", "type": "dimmer", "x": 0, "y": 0, "w": 1, "h": 1, "text": "Strip",
         "state_topic": "home/state/strip/level", "dim_topic": "home/cmd/strip/level"}]}
    r = TestClient(core.app).post("/api/panels/knob-2/build", headers=HOUSE, json={"ota": True})
    assert r.status_code == 200, r.text
    assert ("strip", "level") in esp.allowed_commands("knob-2")


def test_the_screens_get_the_host_port_and_never_a_loopback_broker(house, monkeypatch):
    monkeypatch.setenv("MQTT_HOST_PORT", "18830")
    c = TestClient(core.app)
    assert c.post("/api/panels/starter/waveshare7", headers=HOUSE).status_code == 200
    assert "mqtt_port: 18830" in house["fb"].jobs[-1]["files"]["secrets.yaml"]
    monkeypatch.delenv("BIND_ADDRESS")
    for base in ("http://127.0.0.1:8765", "http://0.0.0.0:8765", "http://127.1:8765", "http://home.example.org"):
        r = TestClient(core.app, base_url=base).post("/api/panels/starter/waveshare7", headers=HOUSE)
        assert r.status_code == 400 and "BIND_ADDRESS" in r.json()["detail"], base
    r = TestClient(core.app, base_url="http://192.0.2.9:8765").post("/api/panels/starter/waveshare7", headers=HOUSE)
    assert r.status_code == 200 and 'mqtt_host: "192.0.2.9"' in house["fb"].jobs[-1]["files"]["secrets.yaml"]


def test_the_old_clock_topics_are_cleared_once_connected():
    sent = []
    cli = type("Cli", (), {"publish": lambda self, t, p, retain=False: sent.append((t, p, retain))})()
    esp._old_clock_dropped.clear()
    esp._drop_old_clock(cli)
    esp._drop_old_clock(cli)
    assert sent == [("panel/_clock/time", None, True), ("panel/_clock/date", None, True)]


def test_every_clock_and_date_on_every_page_gets_the_time():
    """07.11 panel7: a Clock page's own clock stayed 00:00 and its date empty: only the first of each was subscribed."""
    w = lambda i, t, page, **k: {"id": i, "type": t, "x": 10, "y": 50, "w": 300, "h": 60, "page": page, **k}   # noqa: E731
    lay = {"hw": "waveshare7", "w": 800, "h": 480, "pages": [{"id": "main", "name": "Home"}, {"id": "clock", "name": "Clock"}],
           "widgets": [w("clk", "clock", "main"), w("dt", "date", "main"), w("big", "clock", "clock"), w("bigd", "date", "clock"),
                       w("utc", "clock", "clock", state_topic="home/clock/utc")]}
    y = me._esp.gen.generate("p7", lay)["main.yaml"].decode()
    subs = re.findall(r"  - platform: mqtt_subscribe\n    id: (\w+)\n    topic: (\S+)\n    on_value:\n      then:\n((?:        - lvgl\.label\.update:\n            id: \w+\n            text: .*\n)+)", y)
    got = {sid: (topic.strip('"'), re.findall(r"id: (\w+)", body)) for sid, topic, body in subs}
    assert got == {"mqtt_time": ("home/clock/time", ["w_clk", "w_big"]), "mqtt_time_2": ("home/clock/utc", ["w_utc"]),
                   "mqtt_date": ("home/clock/date", ["w_dt", "w_bigd"])}


def test_one_screen_one_panel():
    c = TestClient(core.app)
    me._layouts.update(p1={"hw": "waveshare7", "widgets": [], "mac": "a1b2c3d4e5f6"}, p2={"hw": "waveshare7", "widgets": []})
    try:
        assert c.put("/api/panels/p2/mac", headers=HOUSE, json={"mac": "A1B2C3D4E5F6"}).status_code == 409
        assert c.put("/api/panels/p1/mac", headers=HOUSE, json={"mac": "a1b2c3d4e5f6"}).status_code == 200
    finally:
        me._layouts.pop("p1", None); me._layouts.pop("p2", None)


def test_a_hung_build_never_writes_into_the_job_that_replaced_it(monkeypatch):
    monkeypatch.setattr(esp, "_save_jobs", lambda: None)
    old, new = {"id": "j1", "phase": "compiling"}, {"id": "j2", "phase": "compiling"}
    monkeypatch.setitem(esp._jobs, "p9", new)
    esp._set("p9", old, phase="error", error="late")
    assert esp._jobs["p9"] == {"id": "j2", "phase": "compiling"}


def test_one_unmapped_widget_leaves_the_others_commands_and_is_refused_at_save(monkeypatch):
    lamp = "lamp_u"
    monkeypatch.setitem(core.DEVICES, lamp, {"id": lamp, "controls": [], "_ctl": {"state": {"kind": "switch"}}})
    me._layouts["k9"] = {"hw": "waveshare7", "widgets": [
        {"id": "a", "type": "toggle", "x": 0, "y": 0, "w": 1, "h": 1, "cmd_topic": f"home/cmd/{lamp}/state"},
        {"id": "b", "type": "sensor", "x": 0, "y": 0, "w": 1, "h": 1, "state_topic": "nobody/owns/this"}]}
    try:
        assert (lamp, "state") in esp.allowed_commands("k9")
        c = TestClient(core.app)
        old = me._layouts["k9"]["widgets"]
        assert c.put("/api/panels/k9/layout", headers=HOUSE, json={"w": 800, "h": 480, "widgets": old}).status_code == 200
        new = old + [{"id": "c", "type": "sensor", "x": 0, "y": 0, "w": 1, "h": 1, "state_topic": "nor/this"}]
        r = c.put("/api/panels/k9/layout", headers=HOUSE, json={"w": 800, "h": 480, "widgets": new})
        assert r.status_code == 400 and "belongs to no device" in r.text      # only a new or changed widget
    finally:
        me._layouts.pop("k9", None)


class _Builder:
    def __init__(self, states):
        self.states, self.released = list(states), []

    def job(self, jid):
        return {"state": self.states.pop(0) if len(self.states) > 1 else self.states[0], "log": SIZES}

    def release(self, jid, abort=False):
        self.released.append((jid, abort))


def test_a_watch_gives_up_at_its_deadline_and_never_releases_a_replaced_job(monkeypatch):
    monkeypatch.setattr(esp, "_save_jobs", lambda: None)
    monkeypatch.setattr(esp.time, "sleep", lambda s: None)
    clock = iter(range(0, 10 ** 6, 1000))
    monkeypatch.setattr(esp.time, "time", lambda: next(clock))
    rec = {"id": "j1", "phase": "compiling"}
    monkeypatch.setitem(esp._jobs, "p8", rec)
    b = _Builder(["compiling"])
    esp._watch("p8", rec, "192.0.2.9", b, "panel/p8/safe_mode/command")
    assert rec["phase"] == "error" and "in time" in rec["error"] and b.released == [("j1", True)]
    monkeypatch.setattr(esp.time, "time", lambda: 0)
    rec2 = {"id": "j2", "phase": "compiling"}
    monkeypatch.setitem(esp._jobs, "p8", rec2)
    monkeypatch.setattr(esp, "_port", lambda *a: esp._jobs.__setitem__("p8", {"id": "j3"}) or True)
    b2 = _Builder(["ready"])
    esp._watch("p8", rec2, "192.0.2.9", b2, "panel/p8/safe_mode/command")
    assert b2.released == [("j2", True)]                                         # replaced meanwhile: aborted


def test_an_esp_panel_gets_its_own_broker_account_and_loses_it_with_the_panel(house):
    me._layouts["p5"] = {"hw": "waveshare7", "w": 800, "h": 480, "mac": "a1b2c3d4e5f6", "widgets": []}
    c = TestClient(core.app)
    r = c.post("/api/panels/p5/build", headers=HOUSE, json={"ota": False})
    assert r.status_code == 200, r.text
    text = house["fb"].jobs[-1]["files"]["secrets.yaml"]
    acct = json.loads(esp.ACCOUNTS.read_text())
    assert [a["user"] for a in acct] == ["panel-p5"] and acct[0]["topics"] == ["panel/p5/#"]
    assert "mqtt_user: \"panel-p5\"" in text and acct[0]["password"] in text and oct(esp.ACCOUNTS.stat().st_mode & 0o777) == "0o600"
    assert [x["command"] for x in house["broker"][-1]] == ["deleteClient", "deleteRole", "createRole", "createClient"]
    c.post("/api/panels/p5/build", headers=HOUSE, json={"ota": False})
    assert len(json.loads(esp.ACCOUNTS.read_text())) == 1 and len(house["broker"]) == 1      # made once
    assert c.delete("/api/panels/p5", headers=HOUSE).status_code == 200
    assert json.loads(esp.ACCOUNTS.read_text()) == [] and house["broker"][-1][0]["command"] == "deleteClient"


def test_an_account_the_broker_did_not_take_fails_the_build_and_is_sent_again(house):
    me._layouts["p6"] = {"hw": "waveshare7", "w": 800, "h": 480, "mac": "a1b2c3d4e5f7", "widgets": []}
    c = TestClient(core.app)
    house["state"]["broker_up"] = False
    r = c.post("/api/panels/p6/build", headers=HOUSE, json={"ota": False})
    assert r.status_code == 503 and "docker compose restart mosquitto" in r.text and house["persisted"]
    pw = json.loads(esp.ACCOUNTS.read_text())[0]
    assert pw["synced"] is False
    house["state"]["broker_up"] = True
    assert c.post("/api/panels/p6/build", headers=HOUSE, json={"ota": False}).status_code == 200
    acct = json.loads(esp.ACCOUNTS.read_text())[0]
    assert "synced" not in acct and acct["password"] == pw["password"] and len(house["broker"]) == 2


def test_a_starter_firmware_keeps_the_shared_account(house):
    r = TestClient(core.app).post("/api/panels/starter/waveshare7", headers=HOUSE, json={})
    assert r.status_code == 200, r.text
    assert "panel-" not in house["fb"].jobs[-1]["files"]["secrets.yaml"] and not house["broker"]
    with pytest.raises(core.HTTPException):
        esp._account("Kitchen")


class _FakeDynsec:
    """A paho stand-in that answers $CONTROL commands with mosquitto 2.1.2's own words: a client or role
    keeps existing between calls (``state``), a duplicate add is an "Internal error"."""
    state, foreign, silent = set(), None, False

    def __init__(self, *a, **k):
        self.on_message = None

    def connect(self, *a, **k):
        pass

    def subscribe(self, *a, **k):
        pass

    def loop_start(self):
        pass

    def loop_stop(self):
        pass

    def disconnect(self):
        pass

    def _one(self, c):
        st, cmd = _FakeDynsec.state, c["command"]
        kind = "Client" if "Client" in cmd else "Role"
        name = ("c:" if kind == "Client" else "r:") + (c.get("username") if kind == "Client" else c.get("rolename"))
        if cmd.startswith("create"):
            if name in st:
                return f"{kind} already exists"
            st.add(name)
        elif cmd.startswith("delete"):
            if name not in st:
                return f"{kind} not found"
            st.discard(name)
        elif cmd.startswith("add"):
            return "Internal error"
        return None

    def publish(self, topic, payload, qos=0):
        cmds = json.loads(payload)["commands"]
        msg = lambda resp: type("M", (), {"payload": json.dumps({"responses": resp}).encode()})()
        if _FakeDynsec.foreign is not None:           # another admin's answers first: never ours
            self.on_message(None, None, msg([{"command": c["command"], **_FakeDynsec.foreign} for c in cmds]))
        if _FakeDynsec.silent:
            return
        resp = []
        for c in cmds:
            err = self._one(c)
            resp.append({"command": c["command"], "correlationData": c["correlationData"], **({"error": err} if err else {})})
        self.on_message(None, None, msg(resp))


@pytest.fixture
def dynsec(monkeypatch):
    fake = type("Paho", (), {"Client": _FakeDynsec, "CallbackAPIVersion": type("V", (), {"VERSION2": 2})})
    monkeypatch.setattr(core, "_paho", fake)
    monkeypatch.setattr(core, "_mqtt_auth", lambda cli: cli)
    monkeypatch.setattr(esp.time, "sleep", lambda s: None)
    monkeypatch.setattr(_FakeDynsec, "state", set())
    monkeypatch.setattr(_FakeDynsec, "foreign", None)
    monkeypatch.setattr(_FakeDynsec, "silent", False)
    return _FakeDynsec


def test_a_panel_account_is_replaced_as_a_whole_on_the_real_wording(dynsec, monkeypatch):
    monkeypatch.setattr(esp, "_broker", _REAL_BROKER)
    acct = lambda: [{"command": "deleteClient", "username": "panel-x"}, {"command": "deleteRole", "rolename": "panel-x"},
                    {"command": "createRole", "rolename": "panel-x", "acls": []},
                    {"command": "createClient", "username": "panel-x", "password": "p", "roles": []}]
    assert _REAL_BROKER(acct(), wait=0.2) is True                         # fresh: the deletes find nothing
    assert _REAL_BROKER(acct(), wait=0.2) is True                         # a rebuild: replaced, no "exists"
    assert _REAL_BROKER([{"command": "createRole", "rolename": "panel-x"}], wait=0.2) is False
    assert _REAL_BROKER([{"command": "addClientRole", "username": "panel-x", "rolename": "panel-x"}], wait=0.2) is False


def test_only_our_answers_count(dynsec):
    dynsec.silent = True
    dynsec.foreign = {}                                                   # another admin's SUCCESS, ours missing
    assert _REAL_BROKER([{"command": "createRole", "rolename": "r"}], wait=0.2) is False
    dynsec.silent, dynsec.foreign = False, {"error": "Not authorised"}
    assert _REAL_BROKER([{"command": "createRole", "rolename": "r2"}], wait=0.2) is True


def test_a_delete_that_fails_otherwise_than_not_found_fails(dynsec, monkeypatch):
    orig = dynsec._one
    monkeypatch.setattr(dynsec, "_one", lambda self, c: "Internal error" if c["command"] == "deleteRole" else orig(self, c))
    assert _REAL_BROKER([{"command": "deleteRole", "rolename": "panel-x"}], wait=0.2) is False


def test_the_one_panel_handler_serves_both_the_esp_panels_and_the_tablets(house, monkeypatch):
    """A second handler of the prefix "panel" shadowed the ESP relay for a day (the core takes the first one): no button worked."""
    handlers = [fn for pre, fn in core.MQTT_HANDLERS if tuple(pre) == ("panel",)]
    assert len(handlers) == 1
    on = house["on"]
    me._layouts["p1"] = {"hw": "waveshare7", "widgets": [_w(cmd_topic=f"home/cmd/{on}/state", state_topic=f"home/state/{on}/state")]}
    seen = []
    monkeypatch.setattr(core, "mqtt_command", lambda d, c, p, t="": seen.append((d, c, p)))
    handlers[0](["panel", "p1", "cmd", on, "state"], b"true", False)                      # an ESP panel's button
    handlers[0](["panel", "p1", "voice", "cmd"], b'{"t": "stop/command"}', False)         # a tablet's voice command
    assert seen == [(on, "state", b"true")] and me._VQ.get("p1")


def test_the_house_sends_the_screens_words_in_its_language_once_per_change(house, monkeypatch):
    cli = Cli()
    monkeypatch.setattr(core, "_mqtt_client", cli)
    monkeypatch.setitem(core._house, "lang", "en")
    esp._words_sent["txt"] = None
    esp.words_tick()
    esp.words_tick()
    assert len(cli.sent) == 1 and cli.sent[0][0] == esp.gen.WORDS_TOPIC and cli.sent[0][2] is True     # retained, once
    sent = json.loads(cli.sent[0][1])
    assert sent["net_wifi"] == "No Wi-Fi" and sent["knob_off"] == "off" and sent["wx"]["0"] == "Clear"
    monkeypatch.setitem(core._house, "lang", "ru")
    esp.words_tick()
    assert len(cli.sent) == 2 and json.loads(cli.sent[1][1])["net_wifi"] != "No Wi-Fi"                # the language changed


def _pages_yaml(hw="onx35", rotation=None):
    """A panel of three pages with a dimmer on the second and nothing on the third, parsed the way esphome reads it (tags kept out)."""
    lay = {"hw": hw, "w": 480, "h": 320, "pages": [{"id": "a", "name": "Home"}, {"id": "b", "name": "\u041a\u0443\u0445\u043d\u044f"}, {"id": "c", "name": "Empty"}],   # i18n: a Russian page name
           "widgets": [{"id": "one", "type": "label", "text": "One", "x": 10, "y": 50, "w": 200, "h": 60, "page": "a"},
                       {"id": "plain", "type": "label", "text": "No page", "x": 10, "y": 120, "w": 200, "h": 60},
                       {"id": "dim", "type": "dimmer", "x": 10, "y": 50, "w": 200, "h": 60, "page": "b",
                        "cmd_topic": "panel/pg/lamp/set", "dim_topic": "panel/pg/lamp/level", "state_topic": "panel/pg/lamp/state"}]}
    if rotation is not None:
        lay["rotation"] = rotation
    return me._esp.gen.generate("pg", lay)["main.yaml"].decode()


def test_each_page_is_an_lvgl_page_and_the_status_is_over_them_all():
    y = _pages_yaml()
    top, pages = y[y.index("  top_layer:"):y.index("  pages:")], y[y.index("  pages:"):y.index("- id: ota_page")]
    assert re.findall(r"- id: (\w+)\n", pages) == ["main_page", "page_2", "page_3"]
    first, second, third = re.split(r"- id: \w+\n", pages)[1:]
    assert "id: w_one" in first and "id: w_plain" in first and "id: w_dim" in second and "widgets:" not in third
    for wid in ("st_wifi", "st_link", "w_motion_dot", "brand_ic", "pg_b1", "pg_b2", "pg_b3"):
        assert f"id: {wid}\n" in top and f"id: {wid}\n" not in pages
    assert top.index("id: pg_b3") < top.index("id: net_ban")               # the no-link banner stays on top
    glyphs = json.loads(re.search(r"id: f_pg, .*glyphs: (\[.*\]) }", y)[1])
    assert set("Home\u041a\u0443\u0445\u043d\u044fEmpty. ") == set(glyphs)            # a name's letters, and the dots of a long one   # i18n: a Russian page name


def test_a_tap_opens_a_page_and_the_idle_comes_back_to_the_first():
    y = _pages_yaml()
    for n, pid in ((1, "main_page"), (2, "page_2"), (3, "page_3")):
        click = y[y.index(f"id: pg_b{n}\n"):]
        click = click[click.index("on_click:"):click.index("widgets:")]
        assert f"lvgl.page.show: {pid}" in click and f"id(g_page) = {n};" in click and "script.execute: page_mark" in click
    assert "id(g_page) != 1 && millis() - id(g_touch_t) > 120000" in y and "id(g_touch_t) = millis();" in y


def test_a_dimmer_takes_touches_only_on_its_page():
    assert "if (id(g_page) == 2 && tx >= 10 &&" in _pages_yaml() and "if (id(g_page) == 2 && tx >= 10 &&" in _pages_yaml(rotation=180)


def _swipes(y):
    """{page id: {"on_swipe_left": (the page it shows, its condition), ...}} from the generated pages."""
    import yaml
    sys.path.insert(0, str(pathlib.Path(__file__).parent))
    from test_panels_gen import EspLoader
    pages = yaml.load(y, Loader=EspLoader)["lvgl"]["pages"]
    return {p["id"]: {ev: (p[ev][0]["if"]["then"][0]["lvgl.page.show"], p[ev][0]["if"]["condition"]["lambda"])
                      for ev in ("on_swipe_left", "on_swipe_right") if ev in p} for p in pages}


def test_a_swipe_turns_the_page_and_wraps_past_the_first_and_the_last():
    """Michael 07.11: from the last page a swipe to the left goes to the first, from the first to the right to the last."""
    sw = _swipes(_pages_yaml())
    assert {pid: {ev: to for ev, (to, _) in s.items()} for pid, s in sw.items()} == {
        "main_page": {"on_swipe_left": "page_2", "on_swipe_right": "page_3"},
        "page_2": {"on_swipe_left": "page_3", "on_swipe_right": "main_page"},
        "page_3": {"on_swipe_left": "main_page", "on_swipe_right": "page_2"}, "ota_page": {}}
    y = _pages_yaml()
    for to, n in (("page_2", 2), ("page_3", 3), ("main_page", 1)):           # as a tap on the name: the mark follows
        assert re.search(rf"lvgl.page.show: {to}\n\s+- lambda: 'id\(g_page\) = {n};'\n\s+- script.execute: page_mark", y)
    left, right = sw["page_2"]["on_swipe_left"][1], sw["page_2"]["on_swipe_right"][1]
    for cond in (left, right):                                                 # far enough, mostly across, the touch spent
        assert "!id(g_sw_ok)" in cond and "abs(dx) < 2 * abs(dy)" in cond and "id(g_touch_t) = millis();" in cond
        assert cond.index("return false;") < cond.index("lv_indev_wait_release(in);") < cond.index("return true;")
    assert "dx > -60 ||" in left and "dx < 60 ||" in right                    # 480 wide: an eighth
    assert sw["page_3"]["on_swipe_left"][1] == left and sw["main_page"]["on_swipe_right"][1] == right   # the wrap is the same swipe


def test_the_wrap_is_the_engines(monkeypatch):
    """swipe_wrap comes from the page engine: off, the ESP screen stops at the ends; 2 pages: both ways toggle; 1: no swipe."""
    eng = me._esp.gen.pages
    assert eng.RULES["swipe_wrap"] is True
    assert [eng.swipe_to(n, s, 3) for n, s in ((3, 1), (1, -1), (2, 1), (2, -1))] == [1, 3, 3, 1]
    assert [eng.swipe_to(n, s, 2) for n, s in ((1, 1), (1, -1), (2, 1), (2, -1))] == [2, 2, 1, 1]
    assert eng.swipe_to(1, 1, 1) is None and eng.swipe_to(1, -1, 1) is None
    gen = me._esp.gen
    two = {"hw": "onx35", "w": 480, "h": 320, "pages": [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}],
           "widgets": [{"id": "l", "type": "label", "text": "x", "x": 0, "y": 50, "w": 90, "h": 40, "page": "b"}]}
    sw = _swipes(gen.generate("two", two)["main.yaml"].decode())
    assert {pid: {ev: to for ev, (to, _) in s.items()} for pid, s in sw.items()} == {
        "main_page": {"on_swipe_left": "page_2", "on_swipe_right": "page_2"},
        "page_2": {"on_swipe_left": "main_page", "on_swipe_right": "main_page"}, "ota_page": {}}
    monkeypatch.setitem(eng.RULES, "swipe_wrap", False)
    sw = _swipes(_pages_yaml())
    assert {pid: {ev: to for ev, (to, _) in s.items()} for pid, s in sw.items()} == {
        "main_page": {"on_swipe_left": "page_2"}, "page_2": {"on_swipe_left": "page_3", "on_swipe_right": "main_page"},
        "page_3": {"on_swipe_right": "page_2"}, "ota_page": {}}


def test_a_swipe_starts_neither_on_a_dimmer_nor_on_the_status_row():
    gen = me._esp.gen
    for rot, xy in ((None, "touch.y, sy = 320 - 1 - touch.x"), (270, "480 - 1 - touch.y, sy = touch.x")):
        y = _pages_yaml(rotation=rot)
        touch = y[y.index("    on_touch:"):]
        touch = touch[:touch.index("      - lambda:", 20)]                      # the first lambda: before the dimmer's zones act
        assert f"int sx = {xy};" in touch and "id(g_sw_x) = sx; id(g_sw_y) = sy;" in touch
        assert f"id(g_sw_ok) = sy >= {gen.SWIPE_TOP} && !(id(g_page) == 2 && sx >= 10 && sx <= 210 && sy >= 50 && sy <= 110);" in touch
        assert "lv_indev_set_gesture_min_distance(i, 60);" in touch
    assert gen.SWIPE_TOP >= max(gen.RESET_BTN[3], 3 + 30)                     # below the brand icon's hold and the names


def test_the_swipe_is_the_same_on_a_wider_screen():
    """The 7 in screen, at its profile's limit of pages: the same swipes, only the distance follows the width."""
    gen = me._esp.gen
    n = gen.profiles()["waveshare7"]["pages_max"]
    assert n == 3
    lay = {"hw": "waveshare7", "w": 800, "h": 480, "pages": [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}, {"id": "c", "name": "C"}][:n],
           "widgets": [{"id": "l", "type": "label", "text": "x", "x": 0, "y": 50, "w": 90, "h": 40, "page": "b"}]}
    y = gen.generate("w7", lay)["main.yaml"].decode()
    sw = _swipes(y)
    assert {pid: {ev: to for ev, (to, _) in s.items()} for pid, s in sw.items()} == {
        "main_page": {"on_swipe_left": "page_2", "on_swipe_right": "page_3"},
        "page_2": {"on_swipe_left": "page_3", "on_swipe_right": "main_page"},
        "page_3": {"on_swipe_left": "main_page", "on_swipe_right": "page_2"}, "ota_page": {}}
    assert "dx > -100 ||" in sw["main_page"]["on_swipe_left"][1] and "id(g_sw_ok) = sy >= 40;" in y
    assert "lv_indev_set_gesture_min_distance(i, 100);" in y and gen.swipe_px(4000) == 255


def _clock_pages(sizes):
    """The page engine's Clock page as the builder asks for it (GET /api/panels/clock-page) for each (hw, W, H, top)."""
    c = TestClient(core.app)
    out = []
    for hw, W, H, top in sizes:
        r = c.get("/api/panels/clock-page", params={"hw": hw, "w": W, "h": H, "top": top, "date_chars": len("Sun 30 September")}, headers=HOUSE)
        assert r.status_code == 200, r.text
        out.append(r.json())
    return out


def test_a_clock_page_from_the_builder_fits_each_screen_and_builds():
    gen = me._esp.gen
    sizes = [("onx35", 480, 320, 0), ("onx35", 320, 480, 0), ("waveshare7", 800, 480, 36), ("android", 1024, 600, 41)]
    for (hw, W, H, own), (clock, date) in zip(sizes, _clock_pages(sizes)):
        top = 120 if hw == "android" else 40                                      # below the names / the launcher's corner
        assert clock["type"] == "clock" and date["type"] == "date" and clock["fit"] and date["fit"]
        assert top <= clock["y"] and clock["y"] + clock["h"] < date["y"] and date["y"] + date["h"] <= H
        for w in (clock, date):
            assert w["x"] * 2 + w["w"] == W
        assert gen.fit_px(clock) > 2 * gen.fit_px(date) >= 2 * 20, (W, H, gen.fit_px(clock), gen.fit_px(date))
        if W == 1024:
            continue
        lay = {"hw": hw, "w": W, "h": H, "rotation": 90 if W == 480 else 0, "pages": [{"id": "a", "name": "Home"}, {"id": "b", "name": "Clock"}],
               "widgets": [{"id": "l", "type": "label", "text": "x", "x": 10, "y": 50, "w": 90, "h": 40, "page": "a"},
                           {**clock, "id": "ck", "page": "b"}, {**date, "id": "dt", "page": "b"}]}
        y = gen.generate("clk", lay)["main.yaml"].decode()
        second = y[y.index("    - id: page_2"):y.index("- id: ota_page")]
        assert "id: w_ck" in second and "id: w_dt" in second and f"text_font: {gen.font_id(gen.fam(clock), gen.fit_px(clock))}" in second


@pytest.mark.parametrize("q", [{"hw": "knob128", "w": 240, "h": 240}, {"hw": "onx35", "w": 10, "h": 320}, {"hw": "onx35", "w": 480, "h": 320, "top": 400},
                               {"hw": "onx35", "w": 480, "h": 320, "date_chars": 0}])
def test_no_clock_page_where_it_makes_no_sense(q):
    assert TestClient(core.app).get("/api/panels/clock-page", params=q, headers=HOUSE).status_code in (400, 422)


@pytest.mark.parametrize("q", [{"hw": "onx35", "w": 480, "h": 320, "top": 319}, {"hw": "onx35", "w": 40, "h": 40},
                               {"hw": "android", "w": 1024, "h": 200, "top": 41}])
def test_no_clock_page_where_the_panel_has_no_room_for_it(q):
    r = TestClient(core.app).get("/api/panels/clock-page", params={**q, "date_chars": 16}, headers=HOUSE)
    assert r.status_code == 400 and "no room for a clock page" in r.text, r.text


def test_every_clock_page_the_route_gives_lies_inside_the_panel():
    c, n = TestClient(core.app), 0
    for hw in ("onx35", "android"):
        for W in (40, 41, 100, 320, 480, 1024):
            for H in (40, 129, 130, 131, 200, 249, 250, 251, 320, 600):
                for top in (0, 36, 90, H - 1):
                    r = c.get("/api/panels/clock-page", params={"hw": hw, "w": W, "h": H, "top": top, "date_chars": 16}, headers=HOUSE)
                    assert r.status_code in (200, 400), r.text
                    if r.status_code == 400:
                        continue
                    n += 1
                    clock, date = r.json()
                    assert 0 <= clock["x"] and clock["x"] + clock["w"] <= W and 0 <= date["x"] and date["x"] + date["w"] <= W, (hw, W, H, top, r.json())
                    assert max(top, 40) <= clock["y"] and clock["y"] + clock["h"] < date["y"] and date["y"] + date["h"] <= H, (hw, W, H, top, r.json())
    assert n > 50


def test_the_clock_page_lives_in_the_page_engine_only():
    src = (pathlib.Path(me.__file__).parent / "static" / "builder.html").read_text(encoding="utf-8")
    assert "clockPageWidgets" not in src and "/api/panels/clock-page" in src
    eng = me._esp.gen.pages
    a = eng.clock_page(800, 480, "canvas", 0, 16, 0.56)
    eng.CLOCK_PAGE["gap"] = 30
    try:
        b = eng.clock_page(800, 480, "canvas", 0, 16, 0.56)
    finally:
        eng.CLOCK_PAGE["gap"] = 10
    assert b[1]["y"] - (b[0]["y"] + b[0]["h"]) == 30 and a[1]["y"] - (a[0]["y"] + a[0]["h"]) == 10


def test_an_ota_is_left_alone_by_the_names_and_the_idle():
    y = _pages_yaml()
    begin = y[y.index("on_begin:"):y.index("on_progress:")]
    assert all(f"lvgl.widget.hide: pg_b{n}" in begin for n in (1, 2, 3)) and "id(g_page) = 1;" in begin


def test_names_stay_between_the_brand_zone_and_the_status():
    gen = me._esp.gen
    y = _pages_yaml()
    xs = [int(x) for x in re.findall(r"id: pg_b\d\n\s+x: (\d+)", y)]
    ws = [int(x) for x in re.findall(r"id: pg_b\d\n\s+x: \d+\n\s+y: 3\n\s+width: (\d+)", y)]
    assert xs[0] >= gen.RESET_BTN[2] and xs[-1] + ws[-1] <= 480 - gen.STATUS_W and xs == sorted(xs)


def test_a_one_page_panel_has_no_page_machinery_and_the_dots_follow_the_wifi_text():
    y = me._esp.gen.generate("one", {"hw": "onx35", "w": 480, "h": 320, "widgets": [
        {"id": "d", "type": "dimmer", "x": 10, "y": 50, "w": 200, "h": 60, "cmd_topic": "panel/one/lamp/set"}]})["main.yaml"].decode()
    assert not re.search(r"g_page|pg_b|page_2|f_pg|g_touch_t|g_sw_|swipe|gesture", y)
    pages = y[y.index("  pages:"):y.index("- id: ota_page")]
    assert "id: st_wifi" in pages and "width: SIZE_CONTENT" in pages and "width: 118" not in pages
    assert "lv_obj_align_to(id(st_link), id(st_wifi)" in y and "lv_obj_align_to(id(w_motion_dot), id(st_link)" in y


def test_a_widget_on_a_page_the_layout_has_not_is_no_firmware():
    with pytest.raises(ValueError, match="page"):
        me._esp.gen.generate("x", {"hw": "onx35", "w": 480, "h": 320, "pages": [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}],
                                   "widgets": [{"id": "l", "type": "label", "text": "x", "x": 0, "y": 50, "w": 90, "h": 40, "page": "z"}]})


def test_pages_saved_through_the_server_reach_the_firmware(monkeypatch):
    monkeypatch.setattr(me, "_layouts", {})
    monkeypatch.setattr(me, "_publish", lambda name: None)
    monkeypatch.setattr(me, "_save_layouts", lambda: None)
    w = {"id": "c", "type": "label", "text": "x", "x": 0, "y": 50, "w": 90, "h": 40, "page": "b"}
    r = TestClient(core.app).put("/api/panels/wall/layout", headers=HOUSE, json={"hw": "onx35", "w": 480, "h": 320, "widgets": [w],
                                 "pages": [{"id": "a", "name": "One"}, {"id": "b", "name": "Two"}]})
    assert r.status_code == 200
    y = me._esp.gen.generate("wall", me._layouts["wall"])["main.yaml"].decode()
    assert "id: page_2" in y and "id: w_c" in y[y.index("id: page_2"):y.index("id: ota_page")]


@pytest.mark.parametrize("hw,code", [("onx35", 400), ("android", 200)])
def test_a_dollar_in_a_page_name_is_refused_where_esphome_would_read_it(monkeypatch, hw, code):
    monkeypatch.setattr(me, "_layouts", {"wall": {"hw": hw, "w": 480, "h": 320, "widgets": []}})
    monkeypatch.setattr(me, "_publish", lambda name: None)
    monkeypatch.setattr(me, "_save_layouts", lambda: None)
    r = TestClient(core.app).put("/api/panels/wall/layout", headers=HOUSE, json={"w": 480, "h": 320, "widgets": [],
                                 "pages": [{"id": "a", "name": "$name"}, {"id": "b", "name": "Two"}]})
    assert r.status_code == code
    assert code == 200 or r.json()["detail"] == "page name: no $ on an ESP screen"


@pytest.mark.parametrize("extra", [{"text": "$name"}, {"text": "cost $5"}, {"suffix": "${name}"}, {"text_on": "a$b"},
                                   {"buttons": [{"id": "p", "label": "$name"}]}, {"modes": [["cool", "$x"]]}])
def test_a_dollar_in_any_text_of_a_widget_is_refused_on_an_esp_screen_only(monkeypatch, extra):
    w = {"id": "l", "type": "label", "x": 0, "y": 40, "w": 100, "h": 40, **extra}
    monkeypatch.setattr(me, "_publish", lambda n: None)
    monkeypatch.setattr(me, "_save_layouts", lambda: None)
    for hw, code in (("onx35", 400), ("android", 200)):
        monkeypatch.setattr(me, "_layouts", {"wall": {"hw": hw, "w": 480, "h": 320, "widgets": []}})
        r = TestClient(core.app).put("/api/panels/wall/layout", headers=HOUSE, json={"w": 480, "h": 320, "widgets": [w]})
        assert r.status_code == code, r.text
        assert code == 200 or r.json()["detail"] == "widget l: no $ on an ESP screen"


@pytest.mark.parametrize("name,code", [("Кухня", 200), ("Café №1", 200), ("שלום", 400), ("\U0001f600", 400)])     # i18n
def test_a_page_name_holds_only_letters_of_the_screens_font(monkeypatch, name, code):
    monkeypatch.setattr(me, "_layouts", {"wall": {"hw": "onx35", "w": 480, "h": 320, "widgets": []}})
    monkeypatch.setattr(me, "_publish", lambda n: None)
    monkeypatch.setattr(me, "_save_layouts", lambda: None)
    r = TestClient(core.app).put("/api/panels/wall/layout", headers=HOUSE, json={"w": 480, "h": 320, "widgets": [],
                                 "pages": [{"id": "a", "name": name}, {"id": "b", "name": "Two"}]})
    assert r.status_code == code
    assert code == 200 or "font" in r.json()["detail"]


def test_the_builder_and_the_server_agree_on_the_letters():
    html = (pathlib.Path(esp.HERE) / "static" / "builder.html").read_text()
    js = re.compile(re.search(r"const PAGE_LETTERS=/\^(.+?)\$/;", html)[1])
    assert all(bool(js.fullmatch(chr(c))) == bool(esp.gen.PAGE_NAME_LETTERS.fullmatch(chr(c))) for c in range(0x3000))


def test_the_server_names_the_page_names_that_will_not_fit(monkeypatch):
    monkeypatch.setattr(me, "_layouts", {"wall": {"hw": "onx35", "w": 320, "h": 480, "widgets": []}})
    monkeypatch.setattr(me, "_publish", lambda n: None)
    monkeypatch.setattr(me, "_save_layouts", lambda: None)
    pages = [{"id": "a", "name": "Abc"}, {"id": "b", "name": "Abcd"}, {"id": "c", "name": "Гостиная комната"}]     # i18n
    r = TestClient(core.app).put("/api/panels/wall/layout", headers=HOUSE, json={"w": 320, "h": 480, "widgets": [], "pages": pages})
    assert r.json()["names_cut"] == ["Abcd", "Гостиная комната"]       # 3 names at 320 wide: 34 px each     # i18n
    r = TestClient(core.app).put("/api/panels/wall/layout", headers=HOUSE, json={"w": 480, "h": 320, "widgets": [], "pages": pages})
    assert r.json()["names_cut"] == ["Гостиная комната"]               # at 480: 88 px each     # i18n


@pytest.mark.parametrize("log,word", [(SIZES, None), ([], "does not say"), (SIZES[:1], "does not say"),
                                      ([SIZES[0], "Flash: (used 8000000 bytes from 8126464 bytes)"], "partition"),
                                      (["RAM: (used 300000 bytes from 341760 bytes)", SIZES[1]], "static RAM")])
def test_a_firmware_flashes_only_when_its_size_is_known_and_fits(log, word):
    why = esp._too_big(log)
    assert why is None if word is None else word in why


def test_a_firmware_too_big_never_restarts_the_screen(monkeypatch):
    monkeypatch.setattr(esp, "_save_jobs", lambda: None)
    rec = {"id": "j1", "phase": "compiling"}
    monkeypatch.setitem(esp._jobs, "p8", rec)
    monkeypatch.setattr(esp, "_port", lambda *a: pytest.fail("the screen was touched"))
    b = _Builder(["ready"])
    b.job = lambda jid: {"state": "ready", "log": ["RAM: (used 300000 bytes from 341760 bytes)", SIZES[1]]}
    cli = Cli()
    monkeypatch.setattr(core, "mqtt_client", cli)
    esp._watch("p8", rec, "192.0.2.9", b, "panel/p8/safe_mode/command")
    assert rec["phase"] == "error" and "static RAM" in rec["error"] and b.released == [("j1", True)] and cli.sent == []


def test_low_memory_reaches_health_only_when_it_lasts_and_is_fresh(monkeypatch):
    monkeypatch.setattr(me, "_layouts", {"wall": {"hw": "onx35", "widgets": []}})
    monkeypatch.setattr(esp, "_heap", {})
    monkeypatch.setattr(esp, "_arp", lambda: {"x": 1})
    now = [1000.0]
    monkeypatch.setattr(esp.time, "time", lambda: now[0])
    rows = lambda: [r for r in esp._health() if r["id"].startswith("panel-heap")]      # noqa: E731
    esp._on_mqtt(["panel", "wall", "heap_free"], b"20000.00", True)
    assert esp._heap == {}                                             # a retained value says nothing about now
    esp._on_mqtt(["panel", "wall", "heap_free"], b"20000.00", False)
    esp._on_mqtt(["panel", "wall", "heap_block"], b"50000.00", False)
    assert rows() == []
    now[0] += esp.HEAP_LOW_S
    esp._on_mqtt(["panel", "wall", "heap_free"], b"20000.00", False)
    assert len(rows()) == 1
    now[0] += esp.HEAP_FRESH_S
    assert rows() == []                                                # it went quiet
    esp._on_mqtt(["panel", "wall", "heap_free"], b"90000.00", False)
    assert esp._heap["wall"]["low"] is None and rows() == []
    for bad in (b"nonsense", b"nan", b"inf"):
        esp._on_mqtt(["panel", "wall", "heap_block"], bad, False)
        assert esp._heap["wall"]["heap_block"] == 50000.0


def _boot(name, free, block, up_to=660, step=60):
    """One boot of a panel: uptime from 0 every 30 s, heap_free and heap_block every `step` s, as the firmware sends them."""
    up = 0
    while up <= up_to:
        esp._on_mqtt(["panel", name, "uptime"], str(up).encode(), False)
        if up % step == 0:
            esp._on_mqtt(["panel", name, "heap_free"], str(free).encode(), False)
            esp._on_mqtt(["panel", name, "heap_block"], str(block).encode(), False)
        up += 30


@pytest.fixture
def builds(monkeypatch, tmp_path):
    monkeypatch.setattr(me, "_layouts", {"wall": {"hw": "onx35", "widgets": []}})
    for k, v in (("_heap", {}), ("_win", {}), ("_builds", {}), ("_jobs", {})):
        monkeypatch.setattr(esp, k, v)
    monkeypatch.setattr(esp, "BUILDS", tmp_path / "heap_builds.json")
    monkeypatch.setattr(esp, "_arp", lambda: {"x": 1})
    return lambda: [r for r in esp._health() if r["id"] == "panel-build:wall"]


def test_a_build_that_took_memory_is_told_with_its_numbers(builds):
    _boot("wall", 135452, 88064)                                             # the firmware it runs (no flash by the house yet)
    assert esp._builds["wall"]["cur"] == {"build": "unknown", "free": 135452, "block": 88064} and builds() == []
    esp._jobs["wall"] = {"id": "j2", "phase": "done"}                       # the house flashed it: it reboots
    _boot("wall", 98000, 87000)                                             # -28 % free
    r = builds()
    assert len(r) == 1 and r[0]["state"] == "warn" and r[0]["args"] == ["wall", "96", "132", "85", "86"]
    assert json.loads(esp.BUILDS.read_text())["wall"]["prev"]["build"] == "unknown"     # kept over a restart
    esp._jobs["wall"] = {"id": "j3", "phase": "done"}
    _boot("wall", 99000, 54000)                                             # free about the same as j2, block -38 %
    assert len(builds()) == 1 and builds()[0]["args"][3:] == ["53", "85"]
    esp._jobs["wall"] = {"id": "j4", "phase": "done"}
    _boot("wall", 80000, 40000)                                             # -19 % free, -26 % block: within the margins
    assert builds() == []


def test_a_build_is_measured_once_from_its_boot_and_a_reboot_starts_the_window_again(builds):
    esp._jobs["wall"] = {"id": "j1", "phase": "done"}
    _boot("wall", 135000, 88000, up_to=300)                                 # rebooted at 5 min: half a window
    assert "wall" not in esp._builds
    _boot("wall", 120000, 80000)                                            # the next boot, a whole window
    assert esp._builds["wall"]["cur"] == {"build": "j1", "free": 120000, "block": 80000}
    _boot("wall", 60000, 30000)                                             # a later boot of the same build: not again
    assert esp._builds["wall"]["cur"]["free"] == 120000 and "prev" not in esp._builds["wall"]


def test_the_new_build_is_measured_when_its_flash_job_says_done_after_it_booted(builds, monkeypatch):
    """An OTA: safe mode, upload, the new firmware boots and sends its uptime while the job is still "uploading"; the
    job says done a little later (polled). The window is the new build's, measured once that is known."""
    t = [1000.0]
    monkeypatch.setattr(esp.time, "time", lambda: t[0])
    _boot("wall", 135000, 88000)
    assert esp._builds["wall"]["cur"]["build"] == "unknown"
    esp._jobs["wall"] = {"id": "j2", "phase": "uploading", "hold": True, "started": t[0]}
    _boot("wall", 90000, 60000, up_to=90)                                    # the new firmware's first readings, job not done
    assert "wall" not in esp._win
    esp._jobs["wall"].update(phase="done")
    for up in range(120, 690, 30):                                           # the same boot goes on
        esp._on_mqtt(["panel", "wall", "uptime"], str(up).encode(), False)
        if up % 60 == 0:
            esp._on_mqtt(["panel", "wall", "heap_free"], b"90000", False)
            esp._on_mqtt(["panel", "wall", "heap_block"], b"60000", False)
    assert esp._builds["wall"]["cur"] == {"build": "j2", "free": 90000, "block": 60000}
    assert esp._builds["wall"]["prev"]["build"] == "unknown" and len(builds()) == 1     # -33 % free: told


def test_a_job_done_inside_the_window_names_the_build_at_the_close(builds):
    esp._jobs["wall"] = {"id": "j5", "phase": "uploading", "started": 0}     # not held: a window opens
    for up in range(0, 690, 30):
        if up == 300:
            esp._jobs["wall"]["phase"] = "done"
        esp._on_mqtt(["panel", "wall", "uptime"], str(up).encode(), False)
        if up % 60 == 0:
            esp._on_mqtt(["panel", "wall", "heap_free"], b"90000", False)
            esp._on_mqtt(["panel", "wall", "heap_block"], b"60000", False)
    assert esp._builds["wall"]["cur"]["build"] == "j5"


def test_a_window_needs_its_boot_and_its_readings(builds):
    esp._on_mqtt(["panel", "wall", "uptime"], b"5000", False)               # the house came up with the panel long up
    for up in range(5000, 5700, 30):
        esp._on_mqtt(["panel", "wall", "uptime"], str(up).encode(), False)
        esp._on_mqtt(["panel", "wall", "heap_free"], b"50000", False)
        esp._on_mqtt(["panel", "wall", "heap_block"], b"20000", False)
    assert "wall" not in esp._builds                                        # not the first 10 min of a build
    _boot("wall", 50000, 20000, up_to=900, step=300)                        # readings at 0 and 300 inside the window: too few
    assert "wall" not in esp._builds
    _boot("wall", 50000, 20000, up_to=660, step=270)                        # readings at 0, 270, 540: three, just enough
    assert esp._builds["wall"]["cur"]["free"] == 50000


def test_a_first_build_must_keep_twice_the_floor(builds):
    _boot("wall", 60000, 40000)                                             # under 64 KB free
    r = builds()
    assert len(r) == 1 and r[0]["args"] == ["wall", "59", "39", "64", "32"]
    esp._builds.clear()
    _boot("wall", 70000, 40000)
    assert builds() == []


@pytest.mark.parametrize("text", ["", "[]", "{", '{"wall": {"cur": {"build": "x", "free": "1", "block": 2}}}', '{"wall": {"cur": {"build": 1, "free": 1, "block": 2}}}'])
def test_a_bad_builds_file_keeps_nothing(monkeypatch, tmp_path, text):
    f = tmp_path / "heap_builds.json"
    f.write_text(text)
    monkeypatch.setattr(esp, "BUILDS", f)
    assert esp._load_builds() in ({}, {"wall": {}})


def test_low_memory_waits_for_both_readings(monkeypatch):
    monkeypatch.setattr(me, "_layouts", {"wall": {"hw": "onx35", "widgets": []}})
    monkeypatch.setattr(esp, "_heap", {})
    monkeypatch.setattr(esp, "_arp", lambda: {"x": 1})
    now = [1000.0]
    monkeypatch.setattr(esp.time, "time", lambda: now[0])
    esp._on_mqtt(["panel", "wall", "heap_free"], b"20000.00", False)
    now[0] += esp.HEAP_LOW_S
    esp._on_mqtt(["panel", "wall", "heap_free"], b"20000.00", False)
    assert not [r for r in esp._health() if r["id"].startswith("panel-heap")]        # no "largest block 0 KB"
    esp._on_mqtt(["panel", "wall", "heap_block"], b"50000.00", False)
    assert [r["args"][2] for r in esp._health() if r["id"].startswith("panel-heap")] == ["49"]


def test_a_panel_s_old_names_lose_their_accounts_and_a_full_disk_leaves_nothing_else_behind(house, monkeypatch):
    me._layouts["p9"] = {"hw": "android", "w": 480, "h": 320, "widgets": [], "was": ["old1"]}
    asked, cleared = [], []
    real = core.use
    def full(n):
        asked.append(n)
        raise OSError("no space")
    monkeypatch.setattr(core, "use", lambda n: types.SimpleNamespace(revoke_panel=asked.append) if n == "pair" else real(n))
    assert TestClient(core.app).delete("/api/panels/p9", headers=HOUSE).status_code == 200 and asked == ["p9", "old1"]
    me._layouts["p9"] = {"hw": "android", "w": 480, "h": 320, "widgets": []}
    monkeypatch.setattr(core, "use", lambda n: types.SimpleNamespace(revoke_panel=full) if n == "pair" else real(n))
    monkeypatch.setattr(me, "_clear_retained", lambda name: cleared.append(name) or 0)
    assert TestClient(core.app, raise_server_exceptions=False).delete("/api/panels/p9", headers=HOUSE).status_code == 500
    assert cleared == ["p9"] and "p9" not in me._layouts


def test_a_deleted_panel_takes_its_paired_account_along(house, monkeypatch):
    me._layouts["p9"] = {"hw": "onx35", "w": 480, "h": 320, "widgets": []}
    asked = []
    real = core.use
    monkeypatch.setattr(core, "use", lambda n: types.SimpleNamespace(revoke_panel=asked.append) if n == "pair" else real(n))
    assert TestClient(core.app).delete("/api/panels/p9", headers=HOUSE).status_code == 200 and asked == ["p9"]
    monkeypatch.setattr(core, "use", lambda n: None if n == "pair" else real(n))
    me._layouts["p9"] = {"hw": "onx35", "w": 480, "h": 320, "widgets": []}
    assert TestClient(core.app).delete("/api/panels/p9", headers=HOUSE).status_code == 200      # the pair plug-in may be off
