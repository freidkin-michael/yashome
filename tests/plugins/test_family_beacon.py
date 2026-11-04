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
