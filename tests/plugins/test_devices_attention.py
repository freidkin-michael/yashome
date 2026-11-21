"""Settings -> All devices -> Attention, its route: GET /api/devices/attention lists every device that needs a look (offline
over 10 min, a zigbee device the house marked as not answering, a low battery, a weak zigbee signal, no name, no room), each
with all its reasons, red ones first, and the house's own radios and bridges that are not fine; the house token only."""
import os
import sys
import time

import pytest
from fastapi.testclient import TestClient

import app as core

HOUSE = {"Authorization": "Bearer " + os.environ["DASHBOARD_TOKEN"]}
zig = sys.modules["yashome_plugins.zigbee"]
NOW = time.time()
IEEE = "0x00124b0029aabbcc"


def _dev(did, name, transport="z2m", **kw):
    return {"id": did, "name": name, "category": "sensor", "transport": transport, "controls": [], **kw}


DEVICES = {
    "gone": _dev("gone", "Thread bedroom", "thread"),
    "blink": _dev("blink", "Hall plug"),
    "mute": _dev("mute", "Porch plug"),
    "low": _dev("low", "Door sensor"),
    "half": _dev("half", "Window sensor"),
    "weak": _dev("weak", "Garage sensor"),
    "strong": _dev("strong", "Bath sensor"),
    IEEE: _dev(IEEE, IEEE, ieee=IEEE),
    "blank": _dev("blank", "  "),
    "lost": _dev("lost", "Spare lamp"),
    "many": _dev("many", "many", ieee="0x00124b00ffffffff"),
    "fine": _dev("fine", "Kitchen lamp"),
    "who": _dev("who", "Michael", "presence", virtual="person"),
}
STATUS = {
    "gone": {"online": False, "offline_since": NOW - 12 * 86400, "values": {}},
    "blink": {"online": False, "offline_since": NOW - 120, "values": {}},
    "mute": {"online": False, "offline_since": NOW - 3600, "no_reply": True, "values": {}},
    "low": {"online": True, "values": {"battery": 10}},
    "half": {"online": True, "values": {"battery": 50}},
    "weak": {"online": True, "values": {"linkquality": 20}},
    "strong": {"online": True, "values": {"linkquality": 120, "battery": 90}},
    "many": {"online": False, "offline_since": NOW - 7200, "values": {"battery": 5, "linkquality": 3}},
    "fine": {"online": True, "values": {"battery": 100, "linkquality": 200}},
    "tizen:tv1": {"online": False, "offline_since": NOW - 86400, "values": {}},       # its plug-in is off: no device of it
}
ROOMED = [d for d in DEVICES if d not in ("lost", "many", "who")]
OK_ROWS = [core.health_row("broker", "ok", "Broker"), core.health_row("zigbee", "ok", "Zigbee (zigbee2mqtt)"),
           core.health_row("thread:dell", "ok", "Thread border router {0}", args=("Dell",)),
           core.health_row("backup", "warn", "Backup", "none yet")]          # not a radio: never in the infra group


@pytest.fixture
def house(monkeypatch):
    # NOW is taken at collection: a long run reaches this test minutes later, so the attention code's clock is NOW too
    class _Clock:
        def __getattr__(self, k):
            return getattr(time, k)

        def time(self):
            return NOW
    monkeypatch.setattr(sys.modules[core.attention.__module__], "time", _Clock())
    monkeypatch.setattr(core, "DEVICES", {k: dict(v) for k, v in DEVICES.items()})
    monkeypatch.setattr(core, "_status_cache", {k: dict(v) for k, v in STATUS.items()})
    monkeypatch.setattr(core, "_rooms", [{"id": "r1", "name": "Bedroom", "devices": list(ROOMED)}])
    owner = {k: "zigbee" for k, v in DEVICES.items() if v["transport"] == "z2m"}
    monkeypatch.setattr(core, "_DEVICE_OWNER", {**core._DEVICE_OWNER, **owner})
    rows = list(OK_ROWS)
    monkeypatch.setattr(core, "health_report", lambda: {"rows": list(rows), "worst": "ok", "ts": NOW})
    return rows


def _get():
    r = TestClient(core.app).get("/api/devices/attention", headers=HOUSE)
    assert r.status_code == 200, r.text
    return r.json()


def _by(out):
    return {i["id"]: i for i in out["items"]}


def test_only_the_house_token_reads_it_and_a_guest_never():
    c = TestClient(core.app)
    assert c.get("/api/devices/attention").status_code in (401, 403)
    assert not core._guest_allowed("view", "GET", "/api/devices/attention")
    assert not core._guest_allowed("no_locks", "GET", "/api/devices/attention")


def test_offline_over_10_min_is_red_with_its_time_and_under_10_min_is_not_listed(house):
    by = _by(_get())
    g = by["gone"]
    assert g["level"] == "bad" and g["why"] == ["offline"] and g["since"] == pytest.approx(NOW - 12 * 86400)
    assert g["name"] == "Thread bedroom" and g["room"] == "Bedroom" and g["transport"] == "thread" and g["actions"] == []
    assert "blink" not in by
    assert core.ATTN_OFFLINE_S == 600


def test_a_zigbee_device_not_answering_is_red_and_offers_pairing(house):
    m = _by(_get())["mute"]
    assert m["level"] == "bad" and m["why"] == ["no_reply"] and m["actions"] == ["pair"]
    assert m["since"] == pytest.approx(NOW - 3600)


def test_a_device_not_answering_of_another_transport_has_no_pairing(house, monkeypatch):
    core._status_cache["gone"]["no_reply"] = True
    g = _by(_get())["gone"]
    assert g["why"] == ["no_reply"] and g["actions"] == []


def test_a_low_battery_is_amber_with_its_value_and_a_half_one_is_not_listed(house):
    by = _by(_get())
    assert by["low"]["level"] == "warn" and by["low"]["why"] == ["battery"] and by["low"]["args"] == {"battery": [10]}
    assert by["low"]["since"] is None and "half" not in by
    assert core.ATTN_BATTERY_LOW == 20


def test_a_weak_zigbee_signal_is_amber_and_a_strong_one_is_not_listed(house):
    by = _by(_get())
    assert by["weak"]["level"] == "warn" and by["weak"]["why"] == ["signal"] and by["weak"]["args"] == {"signal": [20]}
    assert "strong" not in by
    assert core.ATTN_LQI_WEAK == 30


def test_a_name_that_is_its_address_or_empty_is_amber_and_leads_to_names(house):
    by = _by(_get())
    for did in (IEEE, "blank"):
        assert by[did]["level"] == "warn" and by[did]["why"] == ["no_name"] and by[did]["actions"] == ["names"], did


def test_no_room_is_amber_and_leads_to_the_card(house):
    lost = _by(_get())["lost"]
    assert lost["level"] == "warn" and lost["why"] == ["no_room"] and lost["actions"] == ["card"] and lost["room"] == ""


def test_several_reasons_at_once_in_one_item(house):
    m = _by(_get())["many"]
    assert m["level"] == "bad" and m["why"] == ["offline", "battery", "signal", "no_name", "no_room"]
    assert m["args"] == {"battery": [5], "signal": [3]} and m["actions"] == ["names", "card"]


def test_a_healthy_device_a_person_and_a_device_of_a_plug_in_switched_off_are_not_listed(house):
    by = _by(_get())
    assert not {"fine", "who", "tizen:tv1", "half", "strong", "blink"} & set(by)


def test_red_first_then_the_oldest_then_by_name(house):
    ids = [i["id"] for i in _get()["items"]]
    assert ids[:3] == ["gone", "many", "mute"]                    # red, the longest gone first
    assert sorted(ids[3:], key=lambda d: DEVICES[d]["name"].strip().lower()) == ids[3:]
    assert set(ids[3:]) == {"low", "weak", IEEE, "blank", "lost"}


def test_infra_a_thread_row_warn_and_the_zigbee_bridge_offline_are_listed(house, monkeypatch):
    monkeypatch.setattr(zig, "_bridge_online", False)
    house[:] = [core.health_row("broker", "ok", "Broker"), *zig._health(),
                core.health_row("thread:dell", "warn", "Thread border router {0}", "its radio was lost {1} times", args=("Dell", 12)),
                core.health_row("thread:leader", "ok", "Thread leader"), core.health_row("disk", "bad", "Disk", "{0} GB free", args=(0.1,))]
    infra = _get()["infra"]
    assert [r["id"] for r in infra] == ["zigbee", "thread:dell"]
    z, t = infra
    assert z["state"] == "bad" and z["detail"] == "offline" and z["link"] == "zigbee/gateway"
    assert t["state"] == "warn" and t["args"] == ["Dell", "12"]


def test_infra_all_ok_gives_no_infra_rows(house):
    out = _get()
    assert out["infra"] == []


def test_nothing_needs_attention(house, monkeypatch):
    monkeypatch.setattr(core, "DEVICES", {"fine": dict(DEVICES["fine"])})
    assert _get() == {"items": [], "infra": []}
