"""The watchdog's on_long check: a switch with an auto-off on longer than the auto-off plus the grace, or a channel on longer than
its longest on, is a red issue and one owner notice per ON period; it closes when the channel is off (one "off again" notice); the
ON period survives a restart; a channel without either is never judged. The watchdog never switches anything. A fake clock."""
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
STATES = (wd._issues, wd._closed, wd._on_since, wd._on_told)


@pytest.fixture(autouse=True)
def _api_names_resolve_again():
    yield
    for name in core.PLUGIN_API:
        vars(core).pop(name, None)


@pytest.fixture
def house(monkeypatch, tmp_path):
    for d in STATES:
        d.clear()
    wd._resolved.clear()
    devices, told, sent, ids = {}, [], [], []
    monkeypatch.setattr(core, "DEVICES", devices)
    monkeypatch.setattr(core, "plugins", [{"id": "watchdog"}])
    monkeypatch.setattr(core, "plugin_data", lambda name: tmp_path)
    monkeypatch.setattr(core, "owner_notice", lambda key, title, text, args=(): told.append((key, text, [str(a) for a in args])))
    monkeypatch.setattr(core, "_rules_disabled", set())
    monkeypatch.setattr(wd, "_save", lambda: None)
    monkeypatch.setattr(wd, "_state_file", lambda: tmp_path / "state.json")
    monkeypatch.setattr(wd, "_lat_file", lambda: tmp_path / "latency.json")
    monkeypatch.setattr(wd, "CHECKS", tuple(c for c in wd.CHECKS if c[0] == "on_long"))
    monkeypatch.setattr(core, "control", lambda *a, **k: sent.append(a))           # a command from the check would land here
    h = types.SimpleNamespace(devices=devices, told=told, sent=sent, tmp=tmp_path, mp=monkeypatch)

    def add(did, inching=0):
        devices[did] = {"id": did, "name": did.capitalize(), "category": "switch", "transport": "mqtt", "controls": [{"code": "state", "kind": "switch"}]}
        ids.append(did)
        if inching:
            monkeypatch.setitem(core._autos, f"{did}/state", {"inching_sec": inching, "schedule": []})
        core.status_cache[did] = {"online": True, "values": {"state": False}, "last_seen": T0}
    h.add = add
    h.set = lambda did, v: core.status_cache[did]["values"].__setitem__("state", v)
    yield h
    for did in ids:
        core.status_cache.pop(did, None)
    for d in STATES:
        d.clear()
    wd._resolved.clear()


def _settings(h, **on_long):
    (h.tmp / "settings.json").write_text(json.dumps({"on_long": on_long}), encoding="utf-8")


def test_an_auto_off_within_its_window_and_grace_is_no_issue_past_it_one_red_issue_and_one_notice(house):
    house.add("boiler", inching=1800)
    house.set("boiler", True)
    wd.run_once(T0)
    wd.run_once(T0 + 1800 + 590)                                                            # 30 min auto-off + 10 min grace: not yet
    assert not wd._issues and house.told == []
    wd.run_once(T0 + 2460)                                                                  # 41 min
    i = wd._issues["on_long:boiler/state"]
    assert i["level"] == "alert" and i["check"] == "on_long" and i["text"] == "Boiler: on for 41 min, longer than 40 min"
    assert wd.status(T0 + 2460) == "red"
    assert house.told == [("watchdog.on_long_boiler_state", wd.ON_LONG, ["Boiler", "41", "40"])]
    for k in range(10):                                                                     # no repeat while it stays on
        wd.run_once(T0 + 2500 + 45 * k)
    assert len(house.told) == 1 and house.sent == []                                         # never switched by the watchdog


def test_off_closes_it_with_one_off_notice_and_the_next_on_period_is_told_again(house):
    house.add("boiler", inching=1800)
    house.set("boiler", True)
    wd.run_once(T0)
    wd.run_once(T0 + 3000)
    house.set("boiler", False)
    wd.run_once(T0 + 3060)
    assert "on_long:boiler/state" not in wd._issues and wd._resolved[0]["key"] == "on_long:boiler/state"
    assert house.told[1] == ("watchdog.on_long_boiler_state", wd.ON_LONG_OFF, ["Boiler", "51"])
    wd.run_once(T0 + 3200)
    assert len(house.told) == 2
    house.set("boiler", True)                                                               # a new ON period
    wd.run_once(T0 + 4000)
    wd.run_once(T0 + 4000 + 2401)
    assert len(house.told) == 3 and house.told[2][1] == wd.ON_LONG and house.told[2][2] == ["Boiler", "40", "40"]


def test_an_on_period_and_its_notice_survive_a_restart(house):
    house.add("boiler", inching=1800)
    house.set("boiler", True)
    wd.run_once(T0)
    SAVE()
    assert json.loads((house.tmp / "state.json").read_text(encoding="utf-8"))["on_since"] == {"boiler/state": T0}
    for d in STATES:
        d.clear()
    wd._load()                                                                              # the house starts again, the auto-off is replayed
    wd.run_once(T0 + 2460)
    assert wd._issues["on_long:boiler/state"]["text"].startswith("Boiler: on for 41 min") and len(house.told) == 1
    SAVE()
    for d in STATES:
        d.clear()
    wd._load()                                                                              # and once more, after it was told
    wd.run_once(T0 + 2600)
    assert "on_long:boiler/state" in wd._issues and len(house.told) == 1


def test_a_channel_without_an_auto_off_and_without_a_longest_on_is_never_judged(house):
    house.add("lamp")
    house.set("lamp", True)
    for t in (T0, T0 + 86400, T0 + 7 * 86400):
        wd.run_once(t)
    assert not wd._issues and house.told == [] and not wd._on_since


def test_a_disabled_auto_off_rule_is_not_judged_an_offline_channel_keeps_its_period(house):
    house.add("boiler", inching=1800)
    house.set("boiler", True)
    house.mp.setattr(core, "_rules_disabled", {"a|boiler/state|inch"})
    wd.run_once(T0)
    wd.run_once(T0 + 5000)
    assert not wd._issues and not wd._on_since
    house.mp.setattr(core, "_rules_disabled", set())
    wd.run_once(T0 + 6000)
    core.status_cache["boiler"]["online"] = False
    house.mp.setattr(core, "is_offline", lambda did: did == "boiler")
    wd.run_once(T0 + 9000)                                                                  # offline: not judged, its period goes on
    assert not wd._issues and wd._on_since == {"boiler/state": T0 + 6000}
    house.mp.setattr(core, "is_offline", lambda did: False)
    wd.run_once(T0 + 9045)
    assert "on_long:boiler/state" in wd._issues


def test_a_longest_on_set_from_the_device_window_is_judged_and_cleared(house):
    house.add("pump")
    c = TestClient(core.app)
    assert c.get("/api/watchdog/on-long").status_code in (401, 403)
    assert c.get("/api/watchdog/on-long", headers=HOUSE).json() == {"grace_min": 10, "notify": True, "max_on": []}
    r = c.put("/api/watchdog/on-long", headers=HOUSE, json={"device": "pump", "code": "state", "max_on_min": 60})
    assert r.json()["max_on"] == [{"device": "pump", "code": "state", "name": "Pump", "minutes": 60}]
    assert c.put("/api/watchdog/on-long", headers=HOUSE, json={"device": "nope", "code": "state", "max_on_min": 60}).status_code == 400
    house.set("pump", True)
    wd.run_once(T0)
    wd.run_once(T0 + 3590)
    assert not wd._issues
    wd.run_once(T0 + 3660)
    assert wd._issues["on_long:pump/state"]["text"] == "Pump: on for 61 min, longer than 60 min" and len(house.told) == 1
    c.put("/api/watchdog/on-long", headers=HOUSE, json={"device": "pump", "code": "state", "max_on_min": 0})
    wd.run_once(T0 + 3700)                                                                  # no longest on now: closed, it is not "off again"
    assert not wd._issues and len(house.told) == 1


def test_with_an_auto_off_and_a_longest_on_the_shorter_wins_grace_and_notices_from_the_dashboard(house):
    house.add("boiler", inching=1800)
    c = TestClient(core.app)
    r = c.put("/api/watchdog/on-long", headers=HOUSE, json={"grace_min": 5, "notify": False})
    assert r.json() == {"grace_min": 5, "notify": False, "max_on": []}
    house.set("boiler", True)
    wd.run_once(T0)
    wd.run_once(T0 + 2160)                                                                  # 36 min: past 30 + 5
    assert "on_long:boiler/state" in wd._issues and house.told == []                       # notices off: the issue still opens
    _settings(house, grace_s=600, max_on={"boiler/state": 1200})
    assert wd.on_limit("boiler", "state", wd._settings()["on_long"]) == 1200


def test_the_family_list_has_the_issue_under_its_notice_key(house):
    house.add("boiler", inching=60)
    house.set("boiler", True)
    wd.run_once(T0)
    wd.run_once(T0 + 700)
    row = wd.problems(T0 + 700)["open"][0]
    assert row["check"] == "on_long" and row["notice"] == house.told[0][0] and row["device"] == "boiler"
