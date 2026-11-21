"""The watchdog's gone and radios checks: a device offline longer than its kind allows is a red issue and one owner notice, its return
one more; a battery sensor gets its long window, a button never; a bridge, the broker or a border router down is one issue and one
notice for all its devices; the zigbee and thread plug-ins' own notices are never doubled; notices can be switched off. A fake clock."""
import json
import os
import sys
import threading
import time
import types

import pytest
from fastapi.testclient import TestClient

import app as core

HOUSE = {"Authorization": "Bearer " + os.environ["DASHBOARD_TOKEN"]}
wd = sys.modules["yashome_plugins.watchdog"]
T0 = 1_800_000_000.0
SAVE = wd._save


@pytest.fixture(autouse=True)
def _api_names_resolve_again():
    yield
    for name in core.PLUGIN_API:
        vars(core).pop(name, None)


@pytest.fixture
def house(monkeypatch, tmp_path):
    for d in (wd._issues, wd._closed, wd._told, wd._bad_since, wd._hold, wd._backs):
        d.clear()
    wd._quiet.clear()
    wd._resolved.clear()
    devices, told, ids = {}, [], []
    monkeypatch.setattr(core, "DEVICES", devices)
    monkeypatch.setattr(core, "plugins", [{"id": "watchdog"}])
    monkeypatch.setattr(core, "plugin_data", lambda name: tmp_path)
    monkeypatch.setattr(core, "mqtt_client", None)
    monkeypatch.setattr(core, "owner_notice", lambda key, title, text, args=(): told.append((key, text, [str(a) for a in args])))
    monkeypatch.setattr(wd, "_save", lambda: None)
    monkeypatch.setattr(wd, "CHECKS", tuple(c for c in wd.CHECKS if c[0] in ("radios", "gone")))
    h = types.SimpleNamespace(devices=devices, told=told, ids=ids, tmp=tmp_path, mp=monkeypatch)

    def add(did, offline_min=None, transport="mqtt", category="switch", battery=False, now=T0, **extra):
        ctl = [{"code": "state", "kind": "switch"}] + ([{"code": "battery", "kind": "sensor"}] if battery else [])
        devices[did] = {"id": did, "name": did.capitalize(), "category": category, "transport": transport, "controls": extra.pop("controls", ctl), **extra}
        ids.append(did)
        if offline_min is None:
            core.status_cache[did] = {"online": True, "values": {}, "last_seen": now}
        else:
            core.status_cache[did] = {"online": False, "values": {}, "offline_since": now - offline_min * 60}
    h.add = add
    h.back = lambda did, now: core.status_cache.__setitem__(did, {"online": True, "values": {}, "last_seen": now})
    yield h
    for did in ids:
        core.status_cache.pop(did, None)
    for d in (wd._issues, wd._closed, wd._told, wd._bad_since, wd._hold, wd._backs):
        d.clear()
    wd._quiet.clear()


def _settings(h, **gone):
    (h.tmp / "settings.json").write_text(json.dumps({"gone": gone}), encoding="utf-8")


def _zigbee(h, ids, online=True, since=None, notify=False, told=()):
    zb = types.SimpleNamespace(_bridge_online=online, _bridge_since=since, _z2m_ids=lambda: list(ids),
                               _rs=lambda k: notify if k == "notify" else None, _reach={d: {"told": True} for d in told})
    h.mp.setitem(sys.modules, "yashome_plugins.zigbee", zb)
    h.mp.setattr(core, "plugins", core.plugins + [{"id": "zigbee"}])
    return zb


def _thread(h, routers):
    th = types.SimpleNamespace(_lock=threading.Lock(), _routers={r["id"]: r for r in routers})
    h.mp.setitem(sys.modules, "yashome_plugins.thread", th)
    h.mp.setattr(core, "plugins", core.plugins + [{"id": "thread"}])
    return th


def test_a_mains_device_offline_16_min_is_a_red_issue_and_one_notice_14_min_nothing(house):
    house.add("plug", offline_min=14)
    wd.run_once(T0)
    assert not wd._issues and house.told == []
    wd.run_once(T0 + 120)                                                                   # 16 min now
    i = wd._issues["gone:plug"]
    assert i["level"] == "alert" and i["check"] == "gone" and "Plug: offline for 16 min" in i["text"] and "(mqtt)" in i["text"]
    assert wd.status(T0 + 120) == "red"
    assert house.told == [("watchdog.gone_plug", wd.GONE, i["parts"][0][1])]
    for k in range(5):                                                                      # no repeat while open
        wd.run_once(T0 + 180 + 45 * k)
    assert len(house.told) == 1


def test_back_closes_the_issue_with_its_duration_and_one_back_notice(house):
    house.add("plug", offline_min=20)
    wd.run_once(T0)
    house.back("plug", T0 + 300)
    wd.run_once(T0 + 300)
    assert "gone:plug" not in wd._issues and wd._resolved[0]["key"] == "gone:plug" and wd._resolved[0]["seconds"] == 300
    assert len(house.told) == 1                                                             # the back notice waits a while: a flap is no storm
    wd.run_once(T0 + 300 + wd.BACK_SETTLE_S)
    assert house.told[1] == ("watchdog.gone_plug", wd.GONE_BACK, ["Plug", "25"])
    wd.run_once(T0 + 2000)
    assert len(house.told) == 2


def test_a_device_flapping_within_the_hour_is_one_counted_issue_and_no_notice_storm(house):
    house.add("plug", offline_min=20)
    t = T0
    for k in range(12):                                                                     # gone and back twelve times in 1.5 h
        house.add("plug", offline_min=16, now=t)
        wd.run_once(t)
        house.back("plug", t + 200)
        wd.run_once(t + 200)
        t += 450
    assert wd._resolved[0]["opened"] == 12
    assert len(house.told) == 1                                                             # told once; still flapping: no back yet
    wd.run_once(t + wd.FLAP_S)
    assert len(house.told) == 2 and house.told[1][1] == wd.GONE_BACK


def test_a_battery_sensor_within_its_window_is_not_gone_a_button_never(house):
    house.add("temp", offline_min=180, category="sensor", battery=True)                    # 3 h: within fresh's 6 h battery window
    house.add("knob", offline_min=60 * 48, category="button", battery=True)
    house.add("remote", offline_min=60 * 48, category="remote", controls=[{"code": "action", "kind": "trigger"}])
    wd.run_once(T0)
    assert not wd._issues and house.told == []
    wd.run_once(T0 + 4 * 3600)                                                              # 7 h: past it
    assert set(wd._issues) == {"gone:temp"}


def test_a_device_of_a_switched_off_plug_in_is_not_checked(house):
    house.add("tv1", offline_min=600, transport="tizen")
    house.mp.setitem(core.device_owner, "tv1", "tizen")                                     # tizen is not loaded
    house.add("phone", offline_min=600, transport="family")
    wd.run_once(T0)
    assert not wd._issues and house.told == []
    house.mp.setattr(core, "plugins", core.plugins + [{"id": "tizen"}])
    wd.run_once(T0 + 45)
    assert set(wd._issues) == {"gone:tv1"}


def test_the_zigbee_bridge_offline_is_one_issue_and_one_notice_not_one_per_device(house):
    zids = [f"zb{n}" for n in range(10)]
    for d in zids:
        house.add(d, offline_min=20, transport="z2m")
    zb = _zigbee(house, zids, online=False, since=T0 - 20 * 60)
    wd.run_once(T0)
    assert set(wd._issues) == {"radio:zigbee"} and wd._issues["radio:zigbee"]["level"] == "alert"
    assert house.told == [("watchdog.radio_zigbee", wd.RADIO_ZB, ["10", "20"])]
    assert wd._issues["radio:zigbee"]["text"] == "zigbee2mqtt offline: 10 devices, for 20 min"
    zb._bridge_online = True                                                                # back; zb0 still does not answer
    for d in zids[1:]:
        house.back(d, T0 + 60)
    wd.run_once(T0 + 60)
    assert not wd._issues                                                                   # its devices count from the bridge's return
    wd.run_once(T0 + 60 + 16 * 60)
    assert set(wd._issues) == {"gone:zb0"}


def test_the_zigbee_plug_ins_own_notice_is_the_one_for_its_devices_and_bridge(house):
    house.add("zb1", offline_min=30, transport="z2m")
    house.add("zb2", offline_min=30, transport="z2m")
    zb = _zigbee(house, ["zb1", "zb2"], notify=True)
    wd.run_once(T0)
    assert set(wd._issues) == {"gone:zb1", "gone:zb2"} and house.told == []                # issues, no second notice
    zb._rs = lambda k: False                                                                # its notices off, but zb1 was told already
    zb._reach = {"zb1": {"told": True}}
    wd._issues.clear()
    wd.run_once(T0 + 45)
    assert [t[0] for t in house.told] == ["watchdog.gone_zb2"]
    zb._bridge_online, zb._bridge_since, zb._rs = False, T0, (lambda k: True)
    wd.run_once(T0 + 600)
    assert "radio:zigbee" in wd._issues and len(house.told) == 1


def test_a_thread_border_router_s_radio_gone_and_not_answering_are_issues_closed_when_back(house):
    r1 = {"id": "dell", "name": "Dell", "rest": True, "rcp": False, "radio_gone": True}
    r2 = {"id": "bed", "name": "Bedroom", "rest": False, "rcp": False, "radio_gone": False}
    _thread(house, [r1, r2])
    wd.run_once(T0)
    assert not wd._issues                                                                   # not before radio_s
    wd.run_once(T0 + 301)
    assert set(wd._issues) == {"radio:thread:dell", "radio:thread:bed"}
    assert all(i["level"] == "alert" for i in wd._issues.values())
    assert wd._issues["radio:thread:dell"]["text"] == "Thread border router Dell: its radio is gone for 5 min"
    assert house.told == [("watchdog.radio_thread_bed", wd.RADIO_THREAD_REST, ["Bedroom", "5"])]   # the lost radio: the thread plug-in tells
    r1.update(rcp=True, radio_gone=False)
    r2.update(rest=True, rcp=True)
    wd.run_once(T0 + 400)
    assert not wd._issues and {r["key"] for r in wd._resolved} == {"radio:thread:dell", "radio:thread:bed"}
    wd.run_once(T0 + 400 + wd.BACK_SETTLE_S)
    assert house.told[1:] == [("watchdog.radio_thread_bed", wd.RADIO_THREAD_BACK, ["Bedroom"])]


def test_the_broker_unreachable_is_one_issue_its_devices_wait_for_it(house):
    house.add("esp", offline_min=60)
    house.mp.setattr(core, "mqtt_client", types.SimpleNamespace(is_connected=lambda: False))
    wd.run_once(T0)
    wd.run_once(T0 + 400)
    assert set(wd._issues) == {"radio:broker"} and house.told == [("watchdog.radio_broker", wd.RADIO_BROKER, ["6"])]


def test_many_devices_lost_at_once_are_one_notice(house):
    for n in range(5):
        house.add(f"lamp{n}", offline_min=30)
    wd.run_once(T0)
    assert len(wd._issues) == 5
    assert house.told == [("watchdog.gone", wd.GONE_MANY, ["5", "Lamp0, Lamp1, Lamp2, Lamp3, Lamp4"])]
    for n in range(5):
        house.back(f"lamp{n}", T0 + 60)
    wd.run_once(T0 + 60)
    wd.run_once(T0 + 60 + wd.BACK_SETTLE_S)
    assert house.told[1:] == [("watchdog.gone", wd.GONE_BACK_MANY, ["5", "Lamp0, Lamp1, Lamp2, Lamp3, Lamp4"])]


def test_notices_off_the_issues_still_open(house):
    _settings(house, notify=False)
    house.add("plug", offline_min=30)
    wd.run_once(T0)
    assert "gone:plug" in wd._issues and house.told == []


def test_the_thresholds_are_settings_and_a_check_can_be_off(house):
    _settings(house, mains_s=3600)
    house.add("plug", offline_min=30)
    wd.run_once(T0)
    assert not wd._issues
    (house.tmp / "settings.json").write_text(json.dumps({"checks": {"gone": False}}), encoding="utf-8")
    wd.run_once(T0 + 45)
    assert not wd._issues


def test_the_offline_settings_route_for_the_owner(house):
    c = TestClient(core.app)
    assert c.get("/api/watchdog/gone").status_code in (401, 403)
    assert c.get("/api/watchdog/gone", headers=HOUSE).json() == {"mains_min": 15, "battery_h": 6.0, "radio_min": 5, "notify": True}
    r = c.put("/api/watchdog/gone", headers=HOUSE, json={"mains_min": 30, "battery_h": 12, "notify": False})
    assert r.json() == {"mains_min": 30, "battery_h": 12.0, "radio_min": 5, "notify": False}
    assert wd._settings()["gone"]["mains_s"] == 1800 and wd._settings()["gone"]["battery_s"] == 43200
    assert c.put("/api/watchdog/gone", headers=HOUSE, json={"mains_min": 0}).status_code == 422


def test_a_told_issue_is_not_told_again_after_a_restart(house):
    house.mp.setattr(wd, "_state_file", lambda: house.tmp / "state.json")
    house.mp.setattr(wd, "_lat_file", lambda: house.tmp / "latency.json")
    house.add("plug", offline_min=30)
    wd.run_once(T0)
    SAVE()
    assert "gone:plug" in json.loads((house.tmp / "state.json").read_text(encoding="utf-8"))["told"]
    wd._issues.clear()
    wd._closed.clear()
    wd._told.clear()
    wd._load()                                                                              # the house starts again
    wd.run_once(T0 + 600)
    assert "gone:plug" in wd._issues and len(house.told) == 1


def test_the_zigbee_and_thread_plug_ins_still_have_what_the_watchdog_reads():
    zb, th = sys.modules.get("yashome_plugins.zigbee"), sys.modules.get("yashome_plugins.thread")
    if zb is None or th is None:
        pytest.skip("zigbee or thread not loaded in this house")
    assert all(hasattr(zb, n) for n in ("_bridge_online", "_bridge_since", "_z2m_ids", "_rs", "_reach"))
    assert all(hasattr(th, n) for n in ("_lock", "_routers")) and isinstance(zb._rs("notify"), bool)
