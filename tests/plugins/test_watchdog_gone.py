"""The watchdog's gone and radios checks: a device offline longer than its kind allows is a red issue and one owner notice, its return
one more; a battery sensor gets its long window, a button never; a bridge, the broker or a border router down is one issue and one
notice for all its devices; the zigbee and thread plug-ins' own notices are never doubled; notices can be switched off. A fake clock."""
import json
import os
import sys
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
    """What the zigbee plug-in offers by core.use; the test changes online, since, notify and told_of on the way."""
    zb = types.SimpleNamespace(online=online, since=since, notify=notify, told_of=set(told), z2m_ids=lambda: list(ids))
    zb.bridge_state = lambda: (zb.online, zb.since)
    zb.notices_on = lambda: bool(zb.notify)
    zb.told = lambda did: did in zb.told_of
    h.mp.setitem(core.PROVIDED, "zigbee", zb)
    h.mp.setattr(core, "plugins", core.plugins + [{"id": "zigbee"}])
    return zb


def _thread(h, routers):
    th = types.SimpleNamespace(routers=lambda: [dict(r) for r in routers])
    h.mp.setitem(core.PROVIDED, "thread", th)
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
    zb.online = True                                                                        # back; zb0 still does not answer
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
    zb.notify = False                                                                       # its notices off, but zb1 was told already
    zb.told_of = {"zb1"}
    wd._issues.clear()
    wd.run_once(T0 + 45)
    assert [t[0] for t in house.told] == ["watchdog.gone_zb2"]
    zb.online, zb.since, zb.notify = False, T0, True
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


@pytest.mark.parametrize("r, text", [
    ({"rest": True, "rcp": True, "radio_gone": False}, "Thread border router Dell is no leader or router for 3 min"),
    ({"rest": True, "rcp": False, "radio_gone": True}, "Thread border router Dell: its radio is gone for 3 min"),
    ({"rest": False, "rcp": False, "radio_gone": False}, "Thread border router Dell does not answer for 3 min")])
def test_a_thread_radio_the_thread_plug_in_told_of_is_on_the_watchdog_page_at_once_and_never_told_twice(house, r, text):
    """The thread plug-in counts an outage (unwell_since) and tells after its alert_min: the watchdog's issue opens with its
    notice (the family problems list then has it) on the thread plug-in's clock, and stays quiet: one notice per outage."""
    r = {"id": "dell", "name": "Dell", **r, "unwell_since": T0 - 120, "radio_told": None}
    _thread(house, [r])
    wd.run_once(T0)
    assert not wd._issues                                                                   # counted, not told, not radio_s yet
    r["radio_told"] = T0 + 60
    wd.run_once(T0 + 60)
    assert set(wd._issues) == {"radio:thread:dell"} and wd._issues["radio:thread:dell"]["text"] == text
    assert wd.problems(T0 + 60)["open"][0]["key"] == "radio:thread:dell"
    wd.run_once(T0 + 400)
    r.update(rest=True, rcp=True, radio_gone=False, unwell_since=None, radio_told=None)
    wd.run_once(T0 + 500)
    wd.run_once(T0 + 500 + wd.FLAP_S)
    assert not wd._issues and house.told == []                                              # the thread plug-in told both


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
    zb, th = core.use("zigbee"), core.use("thread")
    if zb is None or th is None:
        pytest.skip("zigbee or thread not loaded in this house")
    assert all(callable(getattr(zb, n, None)) for n in ("bridge_state", "z2m_ids", "notices_on", "told"))
    assert callable(getattr(th, "routers", None)) and isinstance(th.routers(), list)
    assert isinstance(zb.notices_on(), bool) and len(zb.bridge_state()) == 2 and isinstance(zb.told("no-such-device"), bool)


def _tablet(h, room="r1"):
    """A tablet's microphone and speaker, parts of its panel (core.device_parts), the panel in `room`."""
    h.mp.setattr(core, "_rooms", [{"id": "r1", "name": "Bedroom", "devices": []}])
    part = {"primary": "panel:zte", "name": "ZTE tablet", "room": room}
    h.mp.setattr(core, "DEVICE_PARTS", [lambda now: {"zte_mic": part, "zte_spk": part}])


def test_both_parts_of_a_tablet_offline_are_one_issue_and_one_notice_naming_it_back_one(house):
    _tablet(house)
    house.add("zte_mic", offline_min=20, transport="voice", category="voice")
    house.add("zte_spk", offline_min=20, transport="voice", category="voice")
    wd.run_once(T0)
    assert set(wd._issues) == {"gone:panel:zte"}
    i = wd._issues["gone:panel:zte"]
    assert i["text"].startswith("ZTE tablet (Bedroom): offline for 20 min") and "(voice)" in i["text"]
    assert house.told == [("watchdog.gone_panel_zte", wd.GONE, i["parts"][0][1])]
    wd.run_once(T0 + 300)
    assert len(house.told) == 1
    house.back("zte_mic", T0 + 600)
    house.back("zte_spk", T0 + 600)
    wd.run_once(T0 + 600)
    assert not wd._issues and len(house.told) == 1
    wd.run_once(T0 + 600 + wd.BACK_SETTLE_S)
    assert house.told[1] == ("watchdog.gone_panel_zte", wd.GONE_BACK, ["ZTE tablet (Bedroom)", "30"])
    assert len(house.told) == 2


def test_the_parts_of_a_tablet_crossing_the_limit_in_two_loops_are_still_one_notice(house):
    _tablet(house)
    house.add("zte_mic", offline_min=16, transport="voice", category="voice")
    house.add("zte_spk", offline_min=14, transport="voice", category="voice")             # the second one later: past it next loop
    wd.run_once(T0)
    assert set(wd._issues) == {"gone:panel:zte"} and len(house.told) == 1
    wd.run_once(T0 + 120)
    assert set(wd._issues) == {"gone:panel:zte"} and len(house.told) == 1


def test_a_part_alone_offline_its_sibling_up_is_one_issue_naming_the_part_in_its_primarys_room(house):
    _tablet(house)
    house.add("zte_mic", offline_min=20, transport="voice", category="voice")
    house.add("zte_spk", transport="voice", category="voice")
    wd.run_once(T0)
    assert set(wd._issues) == {"gone:zte_mic"}
    assert wd._issues["gone:zte_mic"]["text"].startswith("Zte_mic (Bedroom): offline for 20 min")
    assert house.told == [("watchdog.gone_zte_mic", wd.GONE, wd._issues["gone:zte_mic"]["parts"][0][1])]


def test_two_tablets_offline_with_a_plug_are_three_issues_one_burst_notice(house):
    h = house
    h.mp.setattr(core, "_rooms", [])
    a, b = {"primary": "panel:a", "name": "Tablet A", "room": ""}, {"primary": "panel:b", "name": "Tablet B", "room": ""}
    h.mp.setattr(core, "DEVICE_PARTS", [lambda now: {"a_mic": a, "a_spk": a, "b_mic": b, "b_spk": b}])
    for did in ("a_mic", "a_spk", "b_mic", "b_spk"):
        h.add(did, offline_min=20, transport="voice", category="voice")
    h.add("plug", offline_min=20)
    wd.run_once(T0)
    assert set(wd._issues) == {"gone:panel:a", "gone:panel:b", "gone:plug"}
    assert house.told == [("watchdog.gone", wd.GONE_MANY, ["3", "Tablet A, Tablet B, Plug"])]


def test_a_part_that_moves_with_its_owner_a_phone_is_never_gone(house):
    """A phone's microphone is offline whenever the phone is away: no issue, no notice."""
    house.mp.setattr(core, "_rooms", [])
    part = {"primary": "phone_ann", "name": "Ann's phone", "room": "", "moves": True}
    house.mp.setattr(core, "DEVICE_PARTS", [lambda now: {"phone_ann_mic": part}])
    house.add("phone_ann_mic", offline_min=120, transport="voice", category="voice")
    wd.run_once(T0)
    assert not wd._issues and house.told == []
