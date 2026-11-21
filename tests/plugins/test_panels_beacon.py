"""panels: the house's BLE beacon sent by a panel - a tablet is told it in the heartbeat answer and says its state, an ESP
screen gets it in its firmware (only a board with Bluetooth, on by default where its profile says so) and says the
address it sends from; the family plug-in counts a panel in the room its card names."""
import copy
import json
import os
import sys

import pytest
import yaml
from fastapi.testclient import TestClient

import app as core
import test_panels_gen as tg
from test_panels_esp import house  # noqa: F401  the ESP side's fixture (a fake build server and broker), autouse

me = sys.modules["yashome_plugins.panels"]
esp = sys.modules["yashome_plugins.panels._esp"]
fam = sys.modules["yashome_plugins.family"]
gen = esp.gen
HOUSE = {"Authorization": "Bearer " + os.environ["DASHBOARD_TOKEN"]}
UUID = "0f1e2d3c-4b5a-4697-8877-665544332211"
BEACON = {"uuid": UUID, "major": 22864, "minor": 7}
ROOMS = [{"id": "r1", "name": "Salon", "devices": []}, {"id": "r2", "name": "Bedroom", "devices": []}]
MAC = "00:11:22:33:44:" + "5A"


@pytest.fixture(autouse=True)
def beacon_house(monkeypatch, tmp_path):
    monkeypatch.setattr(fam, "BEACON", tmp_path / "beacon.json")
    fam.BEACON.write_text(json.dumps({"uuid": UUID}))
    monkeypatch.setattr(me, "_beacon_macs", {})
    monkeypatch.setattr(me, "_BEATS", {})
    monkeypatch.setattr(me, "_publish", lambda name: None)
    monkeypatch.setattr(core, "get_rooms", lambda: ROOMS)
    for f in (me.PAIR_DB, me.PAIR_FLAG):
        f.unlink(missing_ok=True)
    yield
    for f in (me.PAIR_DB, me.PAIR_FLAG):
        f.unlink(missing_ok=True)


class Tags(yaml.SafeLoader):
    """ESPHome's own tags (!secret, !lambda) read as plain text: the YAML must still parse."""


Tags.add_multi_constructor("!", lambda loader, suffix, node: loader.construct_scalar(node))


def main_yaml(files) -> dict:
    return yaml.load(files["main.yaml"].decode("utf-8"), Loader=Tags)


# ---------------------------------------------------------------- the generator

def test_the_boards_say_whether_they_send_it():
    p = gen.profiles()
    assert (p["onx35"]["ble"], p["waveshare7"]["ble"], p["knob128"].get("ble")) == ("on", "opt", None)


@pytest.mark.parametrize("hw", ["onx35", "waveshare7"])
def test_a_board_with_bluetooth_sends_the_beacon_and_says_its_address(hw):
    files = gen.generate(tg.NAME, tg.layout(hw), beacon=BEACON)
    doc = main_yaml(files)
    assert doc["esp32_ble_beacon"] == {"type": "iBeacon", "uuid": UUID, "major": 22864, "minor": 7}
    text = files["main.yaml"].decode()
    assert 'publish(std::string("panel/${name}/beacon/mac"), beacon_mac::text(), 0, true);' in text
    assert gen.BEACON_H in doc["esphome"]["includes"] and files[gen.BEACON_H] == (gen.HERE / gen.BEACON_H).read_bytes()
    assert "ESP_MAC_BT" in files[gen.BEACON_H].decode()
    plain = gen.generate(tg.NAME, tg.layout(hw))
    assert "esp32_ble" not in plain["main.yaml"].decode() and gen.BEACON_H not in plain and "beacon" not in plain["main.yaml"].decode()
    assert plain == gen.generate(tg.NAME, tg.layout(hw), beacon=None)


def test_no_beacon_on_a_board_without_bluetooth_a_bad_one_or_a_starter():
    with pytest.raises(ValueError, match="no Bluetooth"):
        gen.generate("knob-1", {"hw": "knob128", "widgets": []}, beacon=BEACON)
    for bad in ({**BEACON, "uuid": UUID.upper()}, {**BEACON, "minor": 70000}, {**BEACON, "major": True}, {"uuid": UUID}):
        with pytest.raises(ValueError, match="beacon"):
            gen.generate(tg.NAME, tg.layout("onx35"), beacon=bad)
    starter = gen.generate(tg.NAME, {"hw": "onx35", "widgets": []}, starter=True, beacon=BEACON)
    assert starter == gen.generate(tg.NAME, {"hw": "onx35", "widgets": []}, starter=True)


# ---------------------------------------------------------------- the house: ESP screens

def _esp_panel(name, hw, **kw):
    prof = gen.profiles()[hw]
    me._layouts[name] = {"hw": hw, "w": prof["w"], "h": prof["h"], "widgets": [], "mac": "a1b2c3d4e5f6", **kw}


def _built(house, name):
    c = TestClient(core.app)
    r = c.post(f"/api/panels/{name}/build", headers=HOUSE, json={"ota": False})
    assert r.status_code == 200, r.text
    return main_yaml(house["fb"].jobs[-1]["files"]).get("esp32_ble_beacon")


def test_an_esp_screen_sends_it_by_its_board_unless_turned_off(house):
    c = TestClient(core.app)
    _esp_panel("p35", "onx35")
    _esp_panel("p7", "waveshare7")
    assert _built(house, "p35") == {"type": "iBeacon", "uuid": UUID, "major": me.PANEL_MAJOR, "minor": 1}
    assert me._layouts["p35"]["beacon_id"] == 1
    assert _built(house, "p7") is None and "beacon_id" not in me._layouts["p7"]       # the 7 in: only when asked
    assert c.put("/api/panels/p7/beacon", headers=HOUSE, json={"on": True}).json() == {"ok": True, "panel": "p7", "beacon": True}
    assert _built(house, "p7")["minor"] == 2 and _built(house, "p35")["minor"] == 1   # each its own, kept
    assert c.put("/api/panels/p35/beacon", headers=HOUSE, json={"on": False}).status_code == 200
    assert _built(house, "p35") is None
    me._layouts["knob"] = {"hw": "knob128", "widgets": []}
    assert c.put("/api/panels/knob/beacon", headers=HOUSE, json={"on": True}).status_code == 400
    assert c.put("/api/panels/nope/beacon", headers=HOUSE, json={"on": True}).status_code == 404
    assert c.put("/api/panels/p35/beacon", headers=HOUSE, json={"on": "yes"}).status_code == 422


def test_a_new_esp_screen_gets_it_in_its_first_firmware(house):
    c = TestClient(core.app)
    ann = {"hw": "onx35", "code": "123456", "mac": "AA:BB", "node": "panel-new", "ip": "192.0.2.21"}
    esp._on_mqtt(["panel", "_new", "A1B2C3D4E5F6"], json.dumps(ann).encode(), True)
    r = c.post("/api/panels/bind_esp", headers=HOUSE, json={"mac": "a1b2c3d4e5f6", "code": "123456", "panel": "hall-1"})
    assert r.status_code == 200, r.text
    assert main_yaml(house["fb"].jobs[-1]["files"])["esp32_ble_beacon"]["minor"] == me._layouts["hall-1"]["beacon_id"] == 1


def test_the_card_shows_the_address_an_esp_screen_sends_from(house):
    c = TestClient(core.app)
    _esp_panel("p35", "onx35", room="r1", beacon_id=4)
    _esp_panel("p7", "waveshare7")
    row = lambda n: next(p for p in c.get("/api/panels", headers=HOUSE).json() if p["name"] == n)["beacon"]  # noqa: E731
    assert row("p35") == {"able": True, "on": True, "minor": 4, "state": None, "mac": None}
    esp._on_mqtt(["panel", "p35", "beacon", "mac"], MAC.lower().encode(), True)
    esp._on_mqtt(["panel", "ghost", "beacon", "mac"], MAC.encode(), True)          # no such panel: nothing kept
    assert row("p35") == {"able": True, "on": True, "minor": 4, "state": "on", "mac": MAC} and "ghost" not in me._beacon_macs
    assert row("p7") == {"able": True, "on": False, "minor": None, "state": None, "mac": None}
    assert me.beacon_rooms() == {"major": me.PANEL_MAJOR, "ids": {4: {"panel": "p35", "room_id": "r1", "room": "Salon"}},
                                 "macs": {MAC: {"panel": "p35", "room_id": "r1", "room": "Salon"}}}
    esp._on_mqtt(["panel", "p35", "beacon", "mac"], b"", True)                      # it sends no more
    assert row("p35")["mac"] is None and me.beacon_rooms()["macs"] == {}
    assert "panel/+/beacon/mac" in core.MQTT_SUBSCRIPTIONS


# ---------------------------------------------------------------- the house: Android tablets

def _tablet(c, dev="tab1", panel="hall", caps=None):
    """A tablet registered and bound; returns its heartbeat."""
    assert c.post("/api/panels/pairing", headers=HOUSE, json={"minutes": 5}).status_code == 200
    assert c.post("/api/panels/register", json={"id": dev, "code": "123456", "name": "Tab",
                                                "caps": {"screen": {"w": 600, "h": 1024}, "bt": True}}).status_code == 200
    assert c.post("/api/panels/bind", headers=HOUSE, json={"id": dev, "code": "123456", "panel": panel}).status_code == 200
    key = c.get(f"/api/panels/register/{dev}").json()["token"]

    def beat(caps=None):
        r = c.post("/api/panels/heartbeat", headers={"Authorization": "Bearer " + key},
                   json={"id": dev, **({"caps": caps} if caps is not None else {})})
        assert r.status_code == 200, r.text
        return r.json()
    return beat


def test_a_tablet_is_told_to_send_it_and_the_card_shows_what_it_says(house):
    c = TestClient(core.app)
    beat = _tablet(c)
    assert beat({"bt": True, "beacon": "off"})["beacon"] == {"uuid": UUID, "major": 22864, "minor": 1}
    assert beat()["beacon"]["minor"] == 1 and me._layouts["hall"]["beacon_id"] == 1                    # made once
    card = lambda: next(p for p in c.get("/api/panels", headers=HOUSE).json() if p["name"] == "hall")["beacon"]  # noqa: E731
    beat({"bt": True, "beacon": "on"})
    assert card() == {"able": True, "on": True, "minor": 1, "state": "on", "mac": None}
    assert "beacon" not in me._layouts["hall"].get("caps", {})       # a state, not the passport: layouts.json is not written
    assert me.beacon_rooms()["ids"] == {}                            # no room on its card: it counts for nothing
    me._layouts["hall"]["room"] = "r2"                              # its card's room (PUT /api/panels/hall/room)
    assert me.beacon_rooms()["ids"] == {1: {"panel": "hall", "room_id": "r2", "room": "Bedroom"}}


@pytest.mark.parametrize("state", ["bt_off", "no_bt", "no_perm", "unsupported", "failed:2", "failed"])
def test_a_tablet_that_cannot_send_it_says_why(house, state):
    c = TestClient(core.app)
    beat = _tablet(c)
    assert beat({"bt": state != "no_bt", "beacon": state})["beacon"]["minor"] == 1     # still asked: it may come back
    assert next(p for p in c.get("/api/panels", headers=HOUSE).json() if p["name"] == "hall")["beacon"]["state"] == state


def test_a_tablet_with_the_beacon_off_is_told_none_and_odd_states_are_not_shown(house, monkeypatch):
    c = TestClient(core.app)
    beat = _tablet(c)
    assert c.put("/api/panels/hall/beacon", headers=HOUSE, json={"on": False}).status_code == 200
    assert beat({"bt": True, "beacon": "on"})["beacon"] is None and "beacon_id" not in me._layouts["hall"]
    beat({"bt": True, "beacon": "<script>"})
    assert next(p for p in c.get("/api/panels", headers=HOUSE).json() if p["name"] == "hall")["beacon"]["state"] is None
    monkeypatch.setitem(core.PROVIDED, "family", None)               # no family plug-in: no UUID, nothing to send
    assert c.put("/api/panels/hall/beacon", headers=HOUSE, json={"on": True}).status_code == 200
    assert beat()["beacon"] is None


def test_the_launcher_advertises_what_the_heartbeat_names():
    src = gen.HERE.parent / "launcher" / "app" / "src" / "main"
    java = (src / "java" / "org" / "yashome" / "panel" / "Beacon.java").read_text()
    for needle in ("BluetoothLeAdvertiser", "isMultipleAdvertisementSupported", "BLUETOOTH_ADVERTISE", "startAdvertising",
                   "stopAdvertising", '"no_bt"', '"bt_off"', '"no_perm"', '"unsupported"', '"failed:"'):
        assert needle in java, needle
    beat = (src / "java" / "org" / "yashome" / "panel" / "Heartbeat.java").read_text()
    assert 'Beacon.apply(owner, new org.json.JSONObject(r).optJSONObject("beacon"))' in beat
    assert 'o.put("beacon", Beacon.state())' in (src / "java" / "org" / "yashome" / "panel" / "Caps.java").read_text()
    man = (src / "AndroidManifest.xml").read_text()
    assert 'android.permission.BLUETOOTH_ADVERTISE"' in man and 'android:name="android.hardware.bluetooth_le" android:required="false"' in man
    assert 'android.permission.BLUETOOTH" android:maxSdkVersion="30"' in man
    assert "new AdvertiseCallback() {" not in java and "new BroadcastReceiver() {" not in java     # d8: named classes only


def test_the_esp_fixtures_without_it_stay_as_they_were():
    for hw in tg.SCREENS:
        lay = copy.deepcopy(tg.layout(hw))
        assert gen.generate(tg.NAME, lay) == gen.generate(tg.NAME, copy.deepcopy(lay), beacon=None)
