"""family: the room of a phone by the house's BLE beacons - one UUID made once, a node's MAC from <node>/beacon/mac,
the loudest beacon of a node PLACED ON THE MAP decides, a node off the map counts for nothing, the dashboard sees it."""
import json
import sys
import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import app as core

me = sys.modules["yashome_plugins.family"]
mp = sys.modules["yashome_plugins.map"]
REQ = SimpleNamespace(headers={})
M = lambda n: "00:11:22:33:44:" + f"{n:02X}"     # placeholder MACs, built (the lint allows no other)
ROOMS = [{"id": "r1", "name": "Salon", "devices": ["node-salon"]}, {"id": "r2", "name": "Bedroom", "devices": ["blaster:node-bed"]},
         {"id": "r3", "name": "Yard", "devices": ["node-yard"]}]


@pytest.fixture
def bc(monkeypatch, tmp_path):
    monkeypatch.setattr(me, "BEACON", tmp_path / "beacon.json")
    monkeypatch.setattr(me, "_beacon_macs", {})
    monkeypatch.setattr(me, "_near", {})
    monkeypatch.setattr(me, "_caller", lambda request: "phone1")
    for k in ("node-salon", "blaster:node-bed", "node-yard"):
        monkeypatch.setitem(core.DEVICES, k, {"id": k})
    monkeypatch.setattr(core, "get_rooms", lambda: ROOMS)
    monkeypatch.setattr(core, "served_room", lambda dev: "r3" if dev == "node-salon" else "")   # serves the yard: not its place
    placed = [{"kind": "device", "dev": "node-salon"}, {"kind": "device", "dev": "blaster:node-bed"}]   # not the lockbridge
    monkeypatch.setattr(mp, "_load", lambda: {"items": placed})
    for node, mac in (("node-salon", M(1).lower()), ("node-bed", M(2)), ("node-yard", M(3))):
        me._on_beacon([node, "beacon", "mac"], mac.encode(), True)


def near(*heard):
    return me.family_me_near(me.NearBody(heard=[{"mac": m, "rssi": r} for m, r in heard]), REQ)["room"]


def test_one_uuid_made_once(bc):
    u = me.family_me_beacons(REQ)["uuid"]
    assert len(u) == 36 and me.family_me_beacons(REQ)["uuid"] == u == json.loads(me.BEACON.read_text())["uuid"]


def test_the_loudest_placed_node_decides(bc):
    assert near((M(1), -70), (M(2).lower(), -55)) == "Bedroom"
    assert me._near["phone1"]["node"] == "node-bed"


def test_a_node_gives_the_room_it_stands_in_not_the_room_it_serves(bc):
    assert near((M(1), -60)) == "Salon"                # node-salon stands in Salon, serves Yard (a yard-lock bridge)
    assert me._near["phone1"]["room_id"] == "r1"


def test_a_node_off_the_map_counts_for_nothing(bc):
    assert near((M(3), -30), (M(1), -80)) == "Salon"   # the lockbridge is louder, not placed
    assert near((M(3), -30)) is None and "phone1" not in me._near


def test_strangers_and_bad_readings_are_ignored(bc):
    assert near((M(9), -20), (M(2), 99)) is None
    me._on_beacon(["node-bed", "beacon", "mac"], b"", True)                       # it sends no more
    assert near((M(2), -40)) is None


def test_the_dashboard_sees_the_room_while_fresh(bc, monkeypatch):
    near((M(1), -60))
    now = time.time()
    assert me._near_now("phone1", now)["room"] == "Salon"
    assert me._near_now("phone1", now + me.NEAR_FRESH_S + 1) is None
    monkeypatch.setattr(me, "_dashboard_only", lambda request: None)
    out = me.family_beacon(REQ)
    assert {n["node"]: n["room"] for n in out["nodes"]} == {"node-salon": "Salon", "node-bed": "Bedroom", "node-yard": None}


def test_only_a_family_phone_asks(bc, monkeypatch):
    monkeypatch.setattr(me, "_caller", lambda request: None)
    for call in (lambda: me.family_me_beacons(REQ), lambda: near((M(1), -60))):
        with pytest.raises(HTTPException) as e:
            call()
        assert e.value.status_code == 404
    assert ("POST", "/api/family/me/near") in me._OPEN_FOR_RESTRICTED and ("GET", "/api/family/me/beacons") in me._OPEN_FOR_RESTRICTED


def test_phones_in_rooms_lists_fresh_rooms_only(bc, monkeypatch):
    monkeypatch.setattr(me, "_load", lambda: {"phone1": {"name": "Anna"}})
    near((M(1), -60))
    now = time.time()
    assert me.phones_in_rooms(now) == [{"uid": "phone1", "name": "Anna", "room_id": "r1"}]
    assert me.phones_in_rooms(now + me.NEAR_FRESH_S + 1) == []


# ---------------------------------------------------------------- the panels' beacons (the panels plug-in's beacon_rooms)
PANEL = {"major": 22864, "ids": {3: {"panel": "hall", "room_id": "r3", "room": "Yard"}},
         "macs": {M(7): {"panel": "esp35", "room_id": "r2", "room": "Bedroom"}}}


@pytest.fixture
def panels(bc, monkeypatch):
    monkeypatch.setitem(core.PROVIDED, "panels", SimpleNamespace(beacon_rooms=lambda: PANEL))


def near_ids(*heard):
    return me.family_me_near(me.NearBody(heard=[{"mac": m, "rssi": r, **ids} for m, r, ids in heard]), REQ)["room"]


def test_a_tablet_panel_louder_than_a_node_gives_the_panel_s_room(panels):
    tab = {"major": 22864, "minor": 3}
    assert near_ids((M(20), -50, tab), (M(1), -70, {})) == "Yard"            # a tablet's address: one never seen
    assert me._near["phone1"]["panel"] == "hall" and me._near["phone1"]["node"] is None
    assert near_ids((M(21), -80, tab), (M(1), -70, {})) == "Salon"           # the node is louder now
    assert me._near["phone1"]["node"] == "node-salon" and me._near["phone1"]["panel"] is None


def test_an_esp_panel_is_known_by_its_address_also_to_an_old_app(panels):
    assert near((M(7), -40), (M(2), -60)) == "Bedroom"                       # no major/minor in what it sends
    assert me._near["phone1"]["panel"] == "esp35"


def test_a_panel_without_a_room_or_another_major_counts_for_nothing(panels):
    assert near_ids((M(20), -40, {"major": 22864, "minor": 9})) is None      # no panel in a room has minor 9
    assert near_ids((M(20), -40, {"major": 1, "minor": 3})) is None          # another beacon of this UUID
    assert near_ids((M(20), -40, {"major": True, "minor": 3}), (M(21), -40, {"major": 22864, "minor": "3"})) is None
    assert near_ids((M(3), -30, {"major": 22864, "minor": 3})) is None       # a known node off the map stays nothing
    assert "phone1" not in me._near


def test_without_the_panels_plug_in_only_nodes_count(bc, monkeypatch):
    monkeypatch.setitem(core.PROVIDED, "panels", None)
    assert near_ids((M(20), -40, {"major": 22864, "minor": 3}), (M(1), -70, {})) == "Salon"


def test_the_dashboard_sees_which_panels_send(panels, monkeypatch):
    monkeypatch.setattr(me, "_dashboard_only", lambda request: None)
    assert me.family_beacon(REQ)["panels"] == [{"panel": "hall", "room": "Yard", "major": 22864, "minor": 3, "mac": None}]
