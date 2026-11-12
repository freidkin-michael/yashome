"""radar: keep presence while still - the presence of a (fake) LD2410 device held ON through the radar's own OFF while
it sees anyone, released on a walk out through the exit gates and an empty room, after the longest hold, when the
radar sees no target for long, or by hand; the rules, bindings and history see the held value; a restart keeps it.
Frames go through the core's own MQTT ingest on a fake clock; nothing is published to a device."""
import sys

import pytest
from fastapi.testclient import TestClient

import app as core

me = sys.modules["yashome_plugins.radar"]
hold = sys.modules["yashome_plugins.radar._hold"]
HOUSE = {"Authorization": "Bearer test-token-not-real"}
DEV = "bath_t"
P = "radar-9/binary_sensor/radar_9_presence/state"


class Clock:
    t = 50000.0


@pytest.fixture
def h(monkeypatch, tmp_path):
    controls = [{"code": "presence", "kind": "sensor", "vtype": "bool", "state_topic": P},
                {"code": "max_move_gate", "kind": "setting_int", "state_topic": "radar-9/number/radar_9_max_moving_gate/state"}]
    monkeypatch.setattr(core, "PARTS", {})
    monkeypatch.setitem(core.DEVICES, DEV, {"id": DEV, "transport": "mqtt", "controls": controls})
    monkeypatch.setattr(core, "_status_cache", {})
    monkeypatch.setattr(core, "_sensor_last", {})
    monkeypatch.setattr(hold, "_cfg", {})
    monkeypatch.setattr(hold, "_st", {})
    monkeypatch.setattr(hold, "_cfg_path", lambda: tmp_path / "hold.json")
    monkeypatch.setattr(hold, "_st_path", lambda: tmp_path / "hold-state.json")
    Clock.t = 50000.0
    monkeypatch.setattr(hold, "_wall", lambda: Clock.t)
    fired, reports, pubs = [], [], []
    monkeypatch.setattr(core._bg, "submit", lambda fn, *a: fired.append(a))
    monkeypatch.setattr(core, "ON_REPORT", [lambda d, v, ts: reports.append((d, dict(v)))])
    monkeypatch.setattr(core, "mqtt_pub", lambda *a, **k: pubs.append(a))
    monkeypatch.setattr(core, "_mqtt_pub", lambda *a, **k: pubs.append(a))
    c = TestClient(core.app)
    c.fired, c.reports, c.pubs, c.tmp = fired, reports, pubs, tmp_path
    yield c


def say(topic_end, payload, retain=False):
    """One frame on a topic of the device, to every channel the core routes it to (the presence and its raw copy)."""
    topic = P if topic_end == "presence" else f"radar-9/{topic_end}/state"
    for c in core.DEVICES[DEV]["controls"]:
        if c.get("state_topic") == topic:
            core._handle_mqtt_state(DEV, "ctl", c["code"], payload.encode(), retain)


def presence():
    return core._status_copy(DEV, {}).get("values", {}).get("presence")


def raw():
    return core._status_copy(DEV, {}).get("values", {}).get("presence_raw")


def on(h, **kw):
    r = h.patch(f"/api/radar/{DEV}/hold", headers=HOUSE, json={"on": True, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def later(s):
    Clock.t += s
    hold.tick(Clock.t)


def gestures(h):
    return [a[2] for a in h.fired if a[:2] == (DEV, "presence")]


def test_the_presence_is_held_through_the_radar_s_off_while_it_sees_someone_still(h):
    say("number/radar_9_max_moving_gate", "5")
    say("presence", "OFF")                                         # what the radar said before
    cfg = on(h)["config"]
    assert cfg["exit_from"] == cfg["exit_to"] == 5 and cfg["moving_topic"] == "radar-9/binary_sensor/radar_9_moving/state"
    assert cfg["distance_topic"] == "radar-9/sensor/radar_9_moving_distance/state" and cfg["empty_s"] == 20
    codes = [c["code"] for c in core.DEVICES[DEV]["controls"]]
    assert {"presence_raw", "radar_moving", "radar_still", "radar_moving_distance"} <= set(codes)   # the raw value: a channel
    say("presence", "ON")
    say("binary_sensor/radar_9_moving", "ON")
    say("sensor/radar_9_moving_distance", "150")                  # gate 2: inside the room
    later(5)
    say("binary_sensor/radar_9_moving", "OFF")
    say("binary_sensor/radar_9_still", "ON")
    say("presence", "OFF")                                         # the radar's own timeout: ignored
    assert presence() is True and raw() is False
    later(300)                                                     # sitting still for 5 min
    assert presence() is True and gestures(h) == ["true"]
    later(3600)                                                    # still ON said once, an hour ago: not "no target"
    assert presence() is True and hold.view(DEV)["held"]
    st = h.get(f"/api/radar/{DEV}/hold", headers=HOUSE).json()["state"]
    assert st["held"] and st["since"] == 50000.0 and st["still"] is True
    assert (DEV, {"presence": True}) in h.reports and h.reports.count((DEV, {"presence": False})) == 1   # the one before
    assert h.pubs == []                                            # nothing to the device


def test_a_walk_out_through_the_exit_gates_and_an_empty_room_release_it(h):
    say("number/radar_9_max_moving_gate", "5")
    say("presence", "OFF")
    on(h, empty_s=20)
    say("presence", "ON")
    say("binary_sensor/radar_9_moving", "ON")
    say("sensor/radar_9_moving_distance", "400")                  # gate 5: the door
    later(2)
    say("binary_sensor/radar_9_moving", "OFF")
    say("presence", "OFF")
    later(19)
    assert presence() is True                                      # empty for 19 s of 20
    later(2)
    assert presence() is False and gestures(h) == ["true", "false"]   # the bath light's binding goes off
    st = h.get(f"/api/radar/{DEV}/hold", headers=HOUSE).json()["state"]
    assert not st["held"] and st["released"] == {"why": "exit", "at": Clock.t}
    assert h.reports[-1] == (DEV, {"presence": False}) and h.pubs == []


def test_moving_inside_the_room_again_after_the_door_keeps_the_hold(h):
    on(h, exit_from=7, exit_to=8)
    say("presence", "ON")
    say("binary_sensor/radar_9_moving", "ON")
    say("sensor/radar_9_moving_distance", "560")                  # gate 7
    say("sensor/radar_9_moving_distance", "100")                  # back in: gate 1
    say("binary_sensor/radar_9_moving", "OFF")
    say("presence", "OFF")
    later(60)
    assert presence() is True and hold.view(DEV)["exit_at"] is None


def test_the_longest_hold_and_a_radar_that_sees_nothing_release_it(h):
    on(h, max_s=600, silent_s=600)
    say("presence", "ON")
    say("binary_sensor/radar_9_still", "ON")
    for _ in range(9):                                             # someone still the whole time
        later(60)
        say("binary_sensor/radar_9_still", "OFF")
        say("binary_sensor/radar_9_still", "ON")
    assert presence() is True
    later(61)
    assert presence() is True and hold.view(DEV)["released"]["why"] == "max"   # the radar still sees him: raw ON
    say("binary_sensor/radar_9_still", "OFF")
    say("presence", "OFF")
    assert presence() is False                                     # not held: the radar's own value
    h.patch(f"/api/radar/{DEV}/hold", headers=HOUSE, json={"max_s": 3600})
    say("presence", "ON")                                          # a new hold
    say("presence", "OFF")
    say("binary_sensor/radar_9_still", "OFF")
    later(599)
    assert presence() is True
    later(2)
    assert presence() is False and hold.view(DEV)["released"]["why"] == "silent"


def test_a_restart_keeps_the_hold_and_its_timers(h, monkeypatch):
    on(h)
    say("presence", "ON")
    say("presence", "OFF")
    later(11)                                                      # the timers are written within SAVE_S
    monkeypatch.setattr(hold, "_cfg", {})
    monkeypatch.setattr(hold, "_st", {})
    hold.load()                                                    # the house started again
    assert hold.view(DEV)["held"] and hold.view(DEV)["since"] == 50000.0
    say("presence", "OFF", retain=True)                            # the broker's retained OFF on the reconnect
    assert presence() is True
    later(600)
    assert presence() is False and hold.view(DEV)["released"]["why"] == "silent"


def test_turning_it_off_releases_at_once_and_off_passes_the_radar_s_value(h):
    say("presence", "OFF")
    on(h)
    say("presence", "ON")
    say("presence", "OFF")
    assert presence() is True
    r = h.patch(f"/api/radar/{DEV}/hold", headers=HOUSE, json={"on": False}).json()
    assert r["state"]["released"]["why"] == "off" and presence() is False and gestures(h) == ["true", "false"]
    assert "presence_raw" not in [c["code"] for c in core.DEVICES[DEV]["controls"]]
    say("presence", "ON")
    say("presence", "OFF")
    assert presence() is False


def test_turning_it_on_while_someone_is_there_holds_from_now(h):
    say("presence", "ON")
    on(h)
    say("presence", "OFF")
    assert presence() is True and hold.view(DEV)["held"]


def test_the_settings_are_kept_within_their_ranges(h):
    def put(**kw):
        return h.patch(f"/api/radar/{DEV}/hold", headers=HOUSE, json=kw)
    c = put(empty_s=1, max_s=10, silent_s=1, exit_from=9, exit_to=-1).json()["config"]
    assert (c["empty_s"], c["max_s"], c["silent_s"], c["exit_from"], c["exit_to"]) == (3, 300, 60, 0, 8)   # from > to: swapped
    c = put(empty_s=9999, max_s=99999, silent_s=99999).json()["config"]
    assert (c["empty_s"], c["max_s"], c["silent_s"]) == (600, 43200, 3600)
    assert put(moving_topic="radar-9/#").status_code == 400
    assert put(still_topic="radar-9/binary_sensor/other/state").json()["config"]["still_topic"] == "radar-9/binary_sensor/other/state"
    assert h.patch("/api/radar/nobody/hold", headers=HOUSE, json={"on": True}).status_code == 404
    assert h.get(f"/api/radar/{DEV}/hold").status_code in (401, 403)
    assert h.get("/api/radar/devices", headers=HOUSE).json()["devices"][DEV] == {"calibrate": False, "hide": [], "zones": False, "hold": True}


def test_without_the_option_the_radar_s_value_passes(h):
    say("presence", "ON")
    say("presence", "OFF")
    assert presence() is False and gestures(h) == ["false"]       # the first reading fires nothing
    later(5)
    assert hold._st == {}


def test_a_radar_offline_counts_as_no_target_and_releases_after_that_time(h):
    say("presence", "OFF")
    on(h, silent_s=600)
    say("presence", "ON")
    say("binary_sensor/radar_9_still", "ON")                       # its last word: someone still
    core._handle_mqtt_state(DEV, "avail", None, b"offline")        # then its availability topic: offline
    later(300)
    core._handle_mqtt_state(DEV, "avail", None, b"online")         # back, and live once it reports again:
    say("binary_sensor/radar_9_still", "ON")                       # the time starts again
    later(5)
    assert hold.view(DEV)["offline_since"] is None
    core._handle_mqtt_state(DEV, "avail", None, b"offline")
    later(1)                                                       # the loop's next turn (every 2 s) sees it
    later(598)
    assert presence() is True
    later(2)
    assert presence() is False and hold.view(DEV)["released"]["why"] == "offline" and gestures(h) == ["true", "false"]


def test_a_radar_silent_for_long_offline_by_the_core_s_liveness_releases_too(h):
    say("presence", "OFF")
    on(h, silent_s=60)
    say("presence", "ON")
    say("binary_sensor/radar_9_still", "ON")
    cur = core._status_copy(DEV, {})
    cur["online"] = False                                          # what the liveness loop writes for a silent device
    core._store_status_exact(DEV, cur)
    later(1)
    later(60)
    assert hold.view(DEV)["released"]["why"] == "offline" and presence() is False


def test_a_room_left_while_the_house_was_down_still_releases_the_hold(h, monkeypatch):
    on(h)
    say("presence", "ON")
    later(11)                                                      # written while someone was there
    monkeypatch.setattr(hold, "_cfg", {})
    monkeypatch.setattr(hold, "_st", {})
    hold.load()
    say("presence", "OFF", retain=True)                            # he left meanwhile: only a retained OFF is left
    assert presence() is True and hold.view(DEV)["empty_since"] is None
    later(1)                                                       # the empty-room clock starts at the next tick
    assert hold.view(DEV)["empty_since"] == Clock.t
    later(599)
    assert presence() is True
    later(2)
    assert presence() is False and hold.view(DEV)["released"]["why"] == "silent" and gestures(h) == ["true", "false"]


def test_a_target_still_seen_does_not_start_the_empty_clock(h):
    on(h)
    say("presence", "ON")
    say("binary_sensor/radar_9_still", "ON")
    later(700)
    assert presence() is True and hold.view(DEV)["empty_since"] is None
