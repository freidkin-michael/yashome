"""radar: keep presence while still - the presence of a (fake) LD2410 device held ON from its first presence or moving
frame through the radar's own OFF while it sees anyone; released after the leave delay with nobody seen, through the
door gates (only when turned on) and an empty room, when a still target alone outlived the longest hold, when offline,
or by hand; the rules, bindings and history see the held value; a restart keeps it. Frames go through the core's own
MQTT ingest on a fake clock; nothing is published to a device."""
import json
import sys
from pathlib import Path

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
    later(2900)                                                    # still ON said once, 53 min ago: not "no target"
    assert presence() is True and hold.view(DEV)["held"]
    st = h.get(f"/api/radar/{DEV}/hold", headers=HOUSE).json()["state"]
    assert st["held"] and st["since"] == 50000.0 and st["still"] is True
    assert (DEV, {"presence": True}) in h.reports and h.reports.count((DEV, {"presence": False})) == 1   # the one before
    assert h.pubs == []                                            # nothing to the device


def test_a_walk_out_through_the_exit_gates_and_an_empty_room_release_it(h):
    say("number/radar_9_max_moving_gate", "5")
    say("presence", "OFF")
    on(h, empty_s=20, exit_on=True)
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
    on(h, exit_from=7, exit_to=8, exit_on=True)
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
    later(61)                                                      # 10 min of a still target and no movement at all:
    assert presence() is False and hold.view(DEV)["released"]["why"] == "max"   # not trusted, though raw is ON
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
    c = put(empty_s=1, max_s=10, silent_s=0, exit_from=9, exit_to=-1).json()["config"]
    assert (c["empty_s"], c["max_s"], c["silent_s"], c["exit_from"], c["exit_to"]) == (3, 300, 1, 0, 8)   # from > to: swapped
    assert c["exit_on"] is False and put(exit_on=True).json()["config"]["exit_on"] is True
    c = put(empty_s=9999, max_s=99999, silent_s=99999).json()["config"]
    assert (c["empty_s"], c["max_s"], c["silent_s"]) == (600, 43200, 3600)
    assert put(moving_topic="radar-9/#").status_code == 400
    assert put(still_topic="radar-9/binary_sensor/other/state").json()["config"]["still_topic"] == "radar-9/binary_sensor/other/state"
    assert h.patch("/api/radar/nobody/hold", headers=HOUSE, json={"on": True}).status_code == 404
    assert h.get(f"/api/radar/{DEV}/hold").status_code in (401, 403)
    assert h.get("/api/radar/devices", headers=HOUSE).json()["devices"][DEV] == {"calibrate": False, "module_calibrate": False, "hide": [], "zones": False, "hold": True}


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
    say("presence", "OFF")                                         # known before: the ON below is an edge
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
    later(299)                                                     # the leave delay: 300 s by default
    assert presence() is True
    later(2)
    assert presence() is False and hold.view(DEV)["released"]["why"] == "silent" and gestures(h) == ["true", "false"]


def test_a_target_still_seen_does_not_start_the_empty_clock(h):
    on(h)
    say("presence", "ON")
    say("binary_sensor/radar_9_still", "ON")
    later(700)
    assert presence() is True and hold.view(DEV)["empty_since"] is None


# ---- the two rooms: recorded-like frame sequences (tests/plugins/data/radar_<room>.json) replayed on the fake clock ----
DATA = Path(__file__).parent / "data"
ALIAS = {"presence": "presence", "moving": "binary_sensor/radar_9_moving", "still": "binary_sensor/radar_9_still",
         "dist": "sensor/radar_9_moving_distance"}


def room(name):
    return json.loads((DATA / f"radar_{name}.json").read_text(encoding="utf-8"))


def play(h, rec, scenario):
    """Turn the option on with the scenario's settings and replay its steps; every `expect` is checked when it comes."""
    say("number/radar_9_max_moving_gate", str(rec["max_move_gate"]))
    say("presence", "OFF")
    on(h, **rec["scenarios"][scenario]["settings"])
    for i, step in enumerate(rec["scenarios"][scenario]["steps"]):
        dt, what, val = step[:3]
        if dt:
            later(dt)
        if what == "expect":
            assert presence() is val, f"{rec['room']}/{scenario} step {i}: {hold.view(DEV)}"
        else:
            say(ALIAS[what], val, retain=bool(step[3]) if len(step) > 3 else False)


@pytest.mark.parametrize("name,scenario", [(n, s) for n in ("bath", "salon") for s in room(n)["scenarios"]])
def test_the_rooms_recorded_frames(h, name, scenario):
    play(h, room(name), scenario)
    assert h.pubs == []                                            # nothing to the device


def test_bath_a_still_person_at_the_far_wall_is_no_exit_and_leaving_releases_after_the_leave_delay(h):
    play(h, room("bath"), "still_at_the_sink_then_leaves")
    assert hold.view(DEV)["released"]["why"] == "silent" and gestures(h) == ["true", "false"]


def test_salon_a_moving_frame_before_the_presence_one_turns_the_presence_on_at_once(h):
    say("presence", "OFF")
    on(h)
    say(ALIAS["moving"], "ON")                                     # the first frame of someone coming in
    assert presence() is True and gestures(h) == ["true"] and hold.view(DEV)["held"]


def test_salon_a_reflection_is_released_and_the_next_entry_is_an_edge_again(h):
    play(h, room("salon"), "a_reflection_after_leaving")
    assert gestures(h) == ["true", "false", "true"] and hold.view(DEV)["held"]


def test_the_leave_delay_is_the_one_set(h):
    say("presence", "OFF")
    on(h, silent_s=45)
    say("presence", "ON")
    say(ALIAS["moving"], "ON")
    say(ALIAS["moving"], "OFF")
    say("presence", "OFF")                                         # he left: the radar sees nobody
    later(44)
    assert presence() is True
    later(2)
    assert presence() is False and hold.view(DEV)["released"]["why"] == "silent"


def test_a_target_back_in_a_broker_gap_stops_a_running_empty_clock(h):
    say("presence", "OFF")
    on(h)
    say("presence", "ON")
    say("presence", "OFF")
    later(200)
    assert hold.view(DEV)["empty_since"] is not None
    say("presence", "ON", retain=True)                             # back while the broker was away: a retained ON
    assert hold.view(DEV)["empty_since"] is None
    later(400)
    assert presence() is True and hold.view(DEV)["held"]


def test_a_presence_with_no_target_topics_is_not_limited_by_the_longest_hold(h, monkeypatch):
    topic = "room-2/occupancy"                                     # a generic presence: no moving / still beside it
    ctl = [{"code": "presence", "kind": "sensor", "vtype": "bool", "state_topic": topic}]
    monkeypatch.setitem(core.DEVICES, DEV, {"id": DEV, "transport": "mqtt", "controls": ctl})

    def said(payload):
        for c in core.DEVICES[DEV]["controls"]:
            if c.get("state_topic") == topic:
                core._handle_mqtt_state(DEV, "ctl", c["code"], payload, False)
    said(b"OFF")                                                   # known before: the ON below is an edge
    cfg = on(h, max_s=300)["config"]
    assert cfg["moving_topic"] == cfg["still_topic"] == ""
    said(b"ON")
    for _ in range(4):
        later(1000)
    assert presence() is True and hold.view(DEV)["held"] and gestures(h) == ["true"]


def test_a_moving_target_on_with_no_new_frames_is_not_released_by_the_longest_hold(h):
    say("presence", "OFF")
    on(h, max_s=300)
    say("presence", "ON")
    say(ALIAS["moving"], "ON")                                     # moving ON, then no distance frames at all
    say(ALIAS["still"], "ON")
    for _ in range(4):
        later(200)
    assert presence() is True and hold.view(DEV)["held"]
    say(ALIAS["moving"], "OFF")                                    # a still target alone from here
    later(299)
    assert presence() is True
    later(2)
    assert presence() is False and hold.view(DEV)["released"]["why"] == "max"


def test_a_hold_kept_by_an_older_version_counts_from_its_last_target(h):
    on(h, max_s=300)
    old = {DEV: {"held": True, "since": Clock.t - 7200, "exit_at": None, "empty_since": None, "last_target": Clock.t - 10,
                 "released": None, "sig": {"raw": True, "still": True, "moving": False}}}
    (h.tmp / "hold-state.json").write_text(json.dumps(old), encoding="utf-8")
    hold.load()
    later(1)
    assert hold.view(DEV)["held"] and hold.view(DEV)["last_motion"] == Clock.t - 11
    later(290)
    assert hold.view(DEV)["released"]["why"] == "max"


def test_a_target_known_at_the_tick_stops_a_running_clock(h):
    on(h)
    say("presence", "ON")
    say("presence", "OFF")
    later(100)
    hold._state(DEV)["sig"]["still"] = True                        # a target known, the clock still running
    later(1)
    assert hold.view(DEV)["empty_since"] is None
    later(400)
    assert presence() is True


def test_the_target_topics_are_the_ones_the_device_has():
    b = "air-1/binary_sensor/"
    yash = {b + "presence/state", b + "moving_target/state", b + "still_target/state", "air-1/sensor/moving_distance/state"}
    assert hold.derived(b + "presence/state", yash) == {"moving_topic": b + "moving_target/state", "still_topic": b + "still_target/state",
                                                        "distance_topic": "air-1/sensor/moving_distance/state"}   # a yashGen LD2410
    ld2420 = {b + "presence/state", "air-1/sensor/moving_distance/state"}
    assert hold.derived(b + "presence/state", ld2420) == {"moving_topic": "", "still_topic": "",
                                                          "distance_topic": "air-1/sensor/moving_distance/state"}   # no targets: the presence alone
    assert hold.derived(b + "presence/state")["moving_topic"] == b + "moving/state"   # no description: the house YAML names
