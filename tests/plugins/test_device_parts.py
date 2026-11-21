"""A device that is a part of another thing (core.device_parts): a tablet's microphone and speaker have the room of the panel the
tablet shows, a phone's microphone the room its beacons place it in while fresh; Settings -> All devices -> Attention lists such a
part as "no room" only when its primary has none, a phone's never. Nothing is written to the rooms."""
import copy
import os
import sys
import time

import pytest
from fastapi.testclient import TestClient

import app as core

HOUSE = {"Authorization": "Bearer " + os.environ["DASHBOARD_TOKEN"]}
voice = sys.modules["yashome_plugins.voice"]
panels = sys.modules["yashome_plugins.panels"]
fam = sys.modules["yashome_plugins.family"]
NOW = time.time()


def _dev(did, name, sat, role):
    return {"id": did, "name": name, "category": "voice", "transport": "voice", "controls": [], "voice_sat": sat, "voice_role": role}


DEVICES = {
    "zte_mic": _dev("zte_mic", "ZTE tablet (mic)", "zte", "mic"),
    "zte_spk": _dev("zte_spk", "ZTE tablet (speaker)", "zte", "spk"),
    "s5_spk": _dev("s5_spk", "S5 tablet (speaker)", "s5", "spk"),
    "phone_ann_mic": _dev("phone_ann_mic", "Ann phone (mic)", "phone_ann", "mic"),
    "lamp": {"id": "lamp", "name": "Desk lamp", "category": "switch", "transport": "mqtt", "controls": []},
}
SATS = [{"id": "zte", "name": "ZTE tablet", "panel": "dev-zte", "node": "panel-dev-zte", "mic": True, "player": True},
        {"id": "s5", "name": "S5 tablet", "panel": "dev-s5", "node": "panel-dev-s5", "player": True},
        {"id": "phone_ann", "name": "Ann phone", "phone": True, "node": "phone-phone-ann", "mic": True}]
LAYOUTS = {"zte": {"title": "Bedroom screen", "device": "dev-zte", "room": "r1", "widgets": []},
           "s5": {"title": "S5", "device": "dev-s5", "widgets": []}}
ROOMS = [{"id": "r1", "name": "Bedroom", "devices": ["lamp"]}, {"id": "r2", "name": "Salon", "devices": []}]


@pytest.fixture
def house(monkeypatch):
    monkeypatch.setattr(core, "DEVICES", copy.deepcopy(DEVICES))
    monkeypatch.setattr(core, "_status_cache", {k: {"online": True, "values": {}} for k in DEVICES})
    monkeypatch.setattr(core, "_rooms", copy.deepcopy(ROOMS))
    monkeypatch.setitem(voice._cfg, "satellites", copy.deepcopy(SATS))
    monkeypatch.setattr(panels, "_layouts", copy.deepcopy(LAYOUTS))
    monkeypatch.setattr(fam, "_near", {})
    monkeypatch.setattr(core, "health_report", lambda: {"rows": [], "worst": "ok", "ts": NOW})
    return monkeypatch


def _by(out):
    return {i["id"]: i for i in out["items"]}


def _near(uid, room_id, age):
    fam._near[uid] = {"room_id": room_id, "room": room_id, "node": "node-x", "rssi": -60, "ts": NOW - age}


def test_a_tablet_part_has_the_room_of_its_panel_and_is_not_listed_as_no_room(house):
    parts = core.device_parts(NOW)
    assert parts["zte_mic"] == parts["zte_spk"] == {"primary": "panel:zte", "name": "ZTE tablet", "room": "Bedroom", "moves": False}
    by = _by(core.attention(NOW))
    assert "zte_mic" not in by and "zte_spk" not in by
    core._status_cache["zte_spk"] = {"online": False, "offline_since": NOW - 3600, "values": {}}
    it = _by(core.attention(NOW))["zte_spk"]
    assert it["why"] == ["offline"] and it["room"] == "Bedroom"                             # the panel's room, not "no room"
    assert core._rooms == ROOMS                                                             # nothing is written to the rooms


def test_a_tablet_part_whose_panel_has_no_room_is_listed_as_no_room(house):
    assert core.device_parts(NOW)["s5_spk"] == {"primary": "panel:s5", "name": "S5 tablet", "room": "", "moves": False}
    it = _by(core.attention(NOW))["s5_spk"]
    assert it["why"] == ["no_room"] and it["actions"] == ["card"] and it["room"] == ""


def test_a_panel_the_map_lists_in_a_room_gives_its_parts_that_room(house):
    core._rooms[1]["devices"].append("panel:s5")
    assert core.device_parts(NOW)["s5_spk"]["room"] == "Salon"
    assert "s5_spk" not in _by(core.attention(NOW))


def test_a_part_in_a_room_of_its_own_keeps_it(house):
    core._rooms[1]["devices"].append("zte_mic")
    core._status_cache["zte_mic"] = {"online": False, "offline_since": NOW - 3600, "values": {}}
    assert _by(core.attention(NOW))["zte_mic"]["room"] == "Salon"


def test_a_phone_part_with_a_fresh_beacon_room_has_that_room(house):
    _near("ann", "r2", 10)
    assert core.device_parts(NOW)["phone_ann_mic"] == {"primary": "phone_ann", "name": "Ann phone", "room": "Salon", "moves": True}
    core._status_cache["phone_ann_mic"] = {"online": False, "offline_since": NOW - 3600, "values": {}}
    it = _by(core.attention(NOW))["phone_ann_mic"]
    assert it["why"] == ["offline"] and it["room"] == "Salon"


@pytest.mark.parametrize("age", [None, fam.NEAR_FRESH_S + 5])
def test_a_phone_part_with_no_or_a_stale_beacon_room_has_none_and_is_never_no_room(house, age):
    if age is not None:
        _near("ann", "r2", age)
    assert core.device_parts(NOW)["phone_ann_mic"] == {"primary": "phone_ann", "name": "Ann phone", "room": "", "moves": True}
    assert "phone_ann_mic" not in _by(core.attention(NOW))
    r = TestClient(core.app).get("/api/devices/attention", headers=HOUSE)
    assert r.status_code == 200 and "phone_ann_mic" not in _by(r.json())


def test_a_device_that_is_no_part_with_no_room_is_still_listed(house):
    core._rooms[0]["devices"].remove("lamp")
    assert "lamp" not in core.device_parts(NOW)
    assert _by(core.attention(NOW))["lamp"]["why"] == ["no_room"]


def test_a_plug_in_whose_parts_fail_hides_nobody_elses(house):
    def broken(now):
        raise RuntimeError("boom")
    house.setattr(core, "DEVICE_PARTS", [broken] + list(core.DEVICE_PARTS))
    assert core.device_parts(NOW)["zte_mic"]["room"] == "Bedroom"
