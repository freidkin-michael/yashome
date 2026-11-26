"""radar: the radar entities of a (fake) yashGen description, the proposed thresholds, the zone editor, and the calibration on a
fake broker connection - engineering mode is switched off at the end, on cancel, on an error, when the window stops asking
and after a restart. No real device: every publish lands in a list."""
import json
import sys

import pytest
from fastapi.testclient import TestClient

import app as core

me = sys.modules["yashome_plugins.radar"]
fw = sys.modules["yashome_plugins.fwdesc"]
HOUSE = {"Authorization": "Bearer test-token-not-real"}
NODE = "room-radar-0a0b0c"


def entities():
    """An LD2410 module as the fwgen description contract has it (topics with ~/, mac_suffix build)."""
    out = [{"domain": "binary_sensor", "name": "Presence", "role": "presence", "state_topic": "~/binary_sensor/presence/state"},
           {"domain": "switch", "name": "Engineering mode", "role": "radar_engineering", "category": "config", "payload_on": "ON",
            "payload_off": "OFF", "state_topic": "~/switch/engineering/state", "command_topic": "~/switch/engineering/command"},
           {"domain": "button", "name": "Query params", "role": "radar_query_params", "payload_press": "PRESS",
            "command_topic": "~/button/query_params/command"},
           {"domain": "number", "name": "Max move gate", "role": "radar_max_move_gate", "category": "config", "min": 2, "max": 8, "step": 1,
            "state_topic": "~/number/max_move_gate/state", "command_topic": "~/number/max_move_gate/command"},
           {"domain": "number", "name": "Max still gate", "role": "radar_max_still_gate", "category": "config", "min": 2, "max": 8, "step": 1,
            "state_topic": "~/number/max_still_gate/state", "command_topic": "~/number/max_still_gate/command"},
           {"domain": "number", "name": "Timeout", "role": "radar_timeout", "unit": "s", "category": "config", "min": 0, "max": 65535, "step": 1,
            "state_topic": "~/number/timeout/state", "command_topic": "~/number/timeout/command"}]
    for g in range(9):
        for way in ("move", "still"):
            out.append({"domain": "number", "role": f"radar_{way}_threshold", "gate": g, "unit": "%", "min": 0, "max": 100, "step": 1,
                        "category": "config", "name": f"g{g} {way} threshold",
                        "state_topic": f"~/number/g{g}_{way}_threshold/state", "command_topic": f"~/number/g{g}_{way}_threshold/command"})
            out.append({"domain": "sensor", "role": f"radar_{way}_energy", "gate": g, "unit": "%", "category": "diagnostic",
                        "name": f"g{g} {way} energy", "state_topic": f"~/sensor/g{g}_{way}_energy/state"})
    return out


def T(rest):
    return f"{NODE}/{rest}"


class FakeBus:
    made = []

    def __init__(self, on_message):
        self.on, self.pub, self.topics, self.closed, self.fail = on_message, [], set(), False, set()
        FakeBus.made.append(self)

    def open(self, topics):
        self.topics = set(topics)

    def publish(self, topic, payload):
        if "*" in self.fail or topic in self.fail:
            raise RuntimeError("broker gone")
        self.pub.append((topic, payload))

    def close(self):
        self.closed = True


class Clock:
    """The writer's clock and sleep: a sleep moves the time on at once; `at` hooks run once the time passes them."""

    def __init__(self):
        self.t, self.at = 1000.0, []

    def now(self):
        return self.t

    def wait(self, stop, seconds):
        self.t += seconds
        for when, fn in [a for a in self.at if a[0] <= self.t]:
            self.at.remove((when, fn))
            fn()
        return stop.is_set()


class FakeRadar(FakeBus):
    """A fake LD2410 behind the bus: retained states on subscribe, a written number is kept (unless dropped) and said
    again only on query_params, like the real one. drop: command -> how many writes it loses; stuck: never takes; echo:
    the asked value is said at once (taken or not), as an optimistic number does; delay: s until the read-back comes."""
    values, drop, stuck, echo, delay = {}, {}, set(), False, 0

    def __init__(self, on_message):
        super().__init__(on_message)
        self.at = []                                          # the clock time of each publish

    def open(self, topics):
        super().open(topics)
        for t, v in FakeRadar.values.items():
            if t in self.topics:
                self.on(t, v, True)

    def publish(self, topic, payload):
        super().publish(topic, payload)
        self.at.append(CLOCK.t)
        state = topic.removesuffix("/command") + "/state"
        if topic.endswith("query_params/command"):
            said = [(t, v) for t, v in FakeRadar.values.items() if t in self.topics]
            emit = lambda: [self.on(t, v, False) for t, v in said]                 # noqa: E731
            if FakeRadar.delay:
                CLOCK.at.append((CLOCK.t + FakeRadar.delay, emit))
            else:
                emit()
        elif state in FakeRadar.values and FakeRadar.echo and state in self.topics:
            self.on(state, payload, False)
        if state in FakeRadar.values and topic not in FakeRadar.stuck:
            if FakeRadar.drop.get(topic):
                FakeRadar.drop[topic] -= 1
            else:
                FakeRadar.values[state] = payload


CLOCK = Clock()


@pytest.fixture
def rd(monkeypatch, tmp_path):
    """A paired radar device with its description kept by fwdesc; the broker is a list."""
    monkeypatch.setattr(fw, "DATA", tmp_path / "fwgen")
    desc = {"schema": 1, "device": {"name": "room-radar", "mac_suffix": True}, "entities": entities()}
    fw._save("devices", NODE, {"node": NODE, "hash": "0123456789ab", "description": desc, "received": 0})
    controls = [{"code": "g0_move_threshold", "kind": "setting_int", "state_topic": T("number/g0_move_threshold/state")},
                {"code": "g0_move_energy", "kind": "sensor", "state_topic": T("sensor/g0_move_energy/state")},
                {"code": "presence", "kind": "sensor", "state_topic": T("binary_sensor/presence/state")}]
    monkeypatch.setitem(core.DEVICES, "radar_t", {"id": "radar_t", "transport": "mqtt", "esphome_node": NODE, "controls": controls})
    monkeypatch.setattr(me, "BUS", FakeBus)
    monkeypatch.setattr(me, "_open_path", lambda: tmp_path / "open.json")
    monkeypatch.setattr(me, "_settings_path", lambda: tmp_path / "radar-settings.json")
    monkeypatch.setattr(me, "_sessions", {})
    monkeypatch.setattr(me, "_jobs", {})
    CLOCK.__init__()
    monkeypatch.setattr(me, "_clock", CLOCK.now)
    monkeypatch.setattr(me, "_wait", CLOCK.wait)
    monkeypatch.setattr(me, "_spawn", lambda fn: fn())      # the write runs at once, on the fake clock
    FakeRadar.values, FakeRadar.drop, FakeRadar.stuck, FakeRadar.echo, FakeRadar.delay = {}, {}, set(), False, 0
    sent = []
    monkeypatch.setattr(core, "mqtt_pub", lambda cli, topic, payload=None, retain=False: sent.append((topic, payload)))
    FakeBus.made = []
    c = TestClient(core.app)
    c.sent = sent
    c.tmp = tmp_path
    yield c
    for s in list(me._sessions.values()):
        s.close()


def test_the_description_s_radar_roles_are_read_with_the_node_s_prefix(rd):
    node, desc = fw.description_of(core.DEVICES["radar_t"])
    spec = me.spec_of(desc)
    assert node == NODE and sorted(spec["threshold"]["move"]) == list(range(9)) and sorted(spec["energy"]["still"]) == list(range(9))
    assert spec["threshold"]["move"][3]["command"] == T("number/g3_move_threshold/command")
    assert spec["engineering"]["command"] == T("switch/engineering/command") and [p["name"] for p in spec["presence"]] == ["Presence"]
    assert sorted(spec["one"]) == ["radar_max_move_gate", "radar_max_still_gate", "radar_timeout"]
    assert me.can_calibrate(spec)
    got = rd.get("/api/radar/devices", headers=HOUSE).json()["devices"]
    # the per-gate channels are drawn by the radar section; the presence stays in Readings
    assert got["radar_t"] == {"calibrate": True, "module_calibrate": False, "hide": ["g0_move_threshold", "g0_move_energy"], "zones": True}


def test_a_description_without_engineering_mode_edits_zones_but_does_not_calibrate():
    ents = [e for e in entities() if e["role"] != "radar_engineering"]
    spec = me.spec_of({"entities": ents})
    assert me.can_edit(spec) and not me.can_calibrate(spec)
    assert not me.can_edit(me.spec_of({"entities": [{"domain": "number", "role": "radar_move_threshold", "gate": 12,
                                                      "state_topic": "x/a/state", "command_topic": "x/a/command"}]}))


def test_the_proposal_is_the_background_peak_plus_the_margin_within_the_limits():
    peak, old = {0: 30.0, 1: 95.0, 2: 0.0}, {0: 50, 1: 50, 2: 40, 3: 25}
    assert me.propose(peak, old, 10) == {0: 40, 1: 100, 2: 10, 3: 25}          # 3 never sampled: it keeps its value
    assert me.propose(peak, old, 250) == {0: 100, 1: 100, 2: 100, 3: 25}       # the margin is 0..100
    assert me.propose(peak, old, -5) == {0: 30, 1: 95, 2: 0, 3: 25}
    assert me.propose({0: 30.4, 2: 7}, {0: 20, 1: None}, 10, lo=0, hi=60) == {0: 40, 1: None, 2: None}   # never said: not written


def test_the_zone_editor_sends_what_is_given_and_refuses_what_is_out_of_range(rd, monkeypatch):
    monkeypatch.setattr(core, "retained_values", lambda topics, timeout=4.0: {T("number/g0_move_threshold/state"): "50",
                                                                              T("number/timeout/state"): "10"})
    c = rd.get("/api/radar/radar_t", headers=HOUSE).json()
    assert c["gates"] == list(range(9)) and c["move"][0] == 50 and c["move"][1] is None and c["one"]["timeout"]["value"] == 10
    assert c["calibrate"] and c["settings"]["seconds"] == 30 and c["settings"]["margin"] == 10 and c["gate_m"] == 0.75
    monkeypatch.setattr(me, "BUS", FakeRadar)
    FakeRadar.values = {T("number/g1_move_threshold/state"): "40", T("number/g0_still_threshold/state"): "20",
                        T("number/timeout/state"): "10"}
    r = rd.post("/api/radar/radar_t", headers=HOUSE, json={"move": [None, 35], "still": [20], "timeout": 30}).json()
    # g0 still is 20 already: not written; the job ran on its own connection, read back, all taken
    assert r["state"] == "done" and r["sent"] == 2 and r["total"] == 2 and r["round"] == 1
    assert [(x["key"], x["way"], x["gate"], x["ok"], x["tries"], x["unchanged"]) for x in r["items"]] == [
        ("threshold", "move", 1, True, 1, False), ("threshold", "still", 0, True, 0, True), ("timeout", None, None, True, 1, False)]
    bus = FakeBus.made[-1]
    assert bus.pub == [(T("number/g1_move_threshold/command"), "35"), (T("number/timeout/command"), "30"),
                       (T("button/query_params/command"), "PRESS")] and bus.closed and rd.sent == []
    assert rd.get(f"/api/radar/jobs/{r['id']}", headers=HOUSE).json()["state"] == "done"
    assert rd.get("/api/radar/jobs/nope", headers=HOUSE).status_code == 404
    assert rd.post("/api/radar/radar_t", headers=HOUSE, json={"max_move_gate": 9}).status_code == 400
    assert rd.post("/api/radar/radar_t", headers=HOUSE, json={"move": [1] * 10}).status_code == 400
    assert c["one"]["timeout"]["max"] == 600                                   # the device takes 65535 s: the house offers 600
    assert rd.post("/api/radar/radar_t", headers=HOUSE, json={"timeout": 900}).status_code == 400
    assert rd.patch("/api/radar/settings", headers=HOUSE, json={"timeout_max": 1200}).json()["timeout_max"] == 1200
    r = rd.post("/api/radar/radar_t", headers=HOUSE, json={"timeout": 900}).json()
    assert r["state"] == "done" and r["sent"] == 1 and r["items"][0]["ok"] is True
    assert not any("engineering" in t for b in FakeBus.made for t, _ in b.pub)
    assert rd.get("/api/radar/nobody", headers=HOUSE).status_code == 404
    assert rd.get("/api/radar/radar_t").status_code in (401, 403)


def _start(rd, seconds=30):
    r = rd.post("/api/radar/radar_t/calibrate", headers=HOUSE, json={"seconds": seconds})
    assert r.status_code == 200, r.text
    return r.json()["id"], FakeBus.made[-1]


def test_a_whole_calibration_measures_proposes_applies_and_switches_engineering_off(rd, monkeypatch):
    monkeypatch.setattr(me, "BUS", FakeRadar)
    FakeRadar.values = {T("number/g0_move_threshold/state"): "50", T("number/g1_move_threshold/state"): "40"}
    sid, bus = _start(rd)
    eng = T("switch/engineering/command")
    assert bus.pub == [(eng, "ON")] and T("sensor/g4_still_energy/state") in bus.topics
    assert {k: v for k, v in json.loads((rd.tmp / "open.json").read_text())[sid].items() if k != "since"} == {"topic": eng, "off": "OFF"}
    bus.on(T("number/g0_move_threshold/state"), "50", True)                  # the thresholds as they are now
    bus.on(T("number/g1_move_threshold/state"), "40", True)
    bus.on(T("sensor/g0_move_energy/state"), "99", True)                      # kept from before: no reading of the room
    for v in ("12", "31", "7"):
        bus.on(T("sensor/g0_move_energy/state"), v, False)
    bus.on(T("sensor/g1_move_energy/state"), "20", False)
    bus.on(T("binary_sensor/presence/state"), "ON", False)
    v = rd.get(f"/api/radar/sessions/{sid}", headers=HOUSE).json()
    assert v["state"] == "sampling" and v["peak"]["move"][:2] == [31, 20] and v["live"]["move"][0] == 7 and v["old"]["move"][:2] == [50, 40]
    s = me._sessions[sid]
    s.t0 -= 31                                                                # the 30 s are over
    v = rd.get(f"/api/radar/sessions/{sid}", headers=HOUSE).json()
    assert v["state"] == "sampled" and v["presence"] == [{"name": "Presence", "on": True}]
    bus.on(T("sensor/g0_move_energy/state"), "80", False)                     # after the sampling: no peak any more
    p = rd.post(f"/api/radar/sessions/{sid}/propose", headers=HOUSE, json={"margin": 15}).json()
    assert p["margin"] == 15 and p["move"][:3] == [46, 35, None] and p["still"][0] is None
    assert me.settings()["margin"] == 15 and me.settings()["seconds"] == 30   # remembered for the next time
    r = rd.post(f"/api/radar/sessions/{sid}/apply", headers=HOUSE, json={"move": [46, 40, None], "still": [33]}).json()
    # gate 1 move: unchanged; gate 0 still: the device never said its value, so it is not written
    assert r["state"] == "checking" and r["job"]["state"] == "done" and r["job"]["sent"] == 1
    assert [(x["gate"], x["ok"], x["unchanged"]) for x in r["job"]["items"]] == [(0, True, False), (1, True, True)]
    assert bus.pub[-2:] == [(T("number/g0_move_threshold/command"), "46"), (T("button/query_params/command"), "PRESS")]
    v = rd.get(f"/api/radar/sessions/{sid}", headers=HOUSE).json()                # read back
    assert v["now"]["move"][0] == 46 and v["old"]["move"][:2] == [46, 40]
    assert not any(t == eng and p == "OFF" for t, p in bus.pub)                # the check needs the energies
    assert rd.delete(f"/api/radar/sessions/{sid}", headers=HOUSE).json() == {"ok": True, "off": True}
    assert bus.pub[-1] == (eng, "OFF") and bus.closed and json.loads((rd.tmp / "open.json").read_text()) == {}
    assert rd.get(f"/api/radar/sessions/{sid}", headers=HOUSE).status_code == 404


def test_retry_samples_again_and_one_device_has_one_calibration(rd):
    sid, bus = _start(rd)
    assert rd.post("/api/radar/radar_t/calibrate", headers=HOUSE, json={}).status_code == 409
    bus.on(T("sensor/g2_still_energy/state"), "60", False)
    me._sessions[sid].t0 -= 40
    rd.get(f"/api/radar/sessions/{sid}", headers=HOUSE)
    v = rd.post(f"/api/radar/sessions/{sid}/sample", headers=HOUSE, json={"seconds": 12}).json()
    assert v["state"] == "sampling" and v["seconds"] == 12 and v["peak"]["still"][2] is None


def test_an_error_while_applying_switches_engineering_off(rd):
    sid, bus = _start(rd)
    bus.on(T("number/g0_move_threshold/state"), "50", True)
    bus.fail = {T("number/g0_move_threshold/command")}
    r = rd.post(f"/api/radar/sessions/{sid}/apply", headers=HOUSE, json={"move": [10]}).json()
    assert r["state"] == "error" and r["job"]["state"] == "error" and "not sent" in r["job"]["error"]
    assert bus.pub[-1] == (T("switch/engineering/command"), "OFF") and bus.closed
    assert sid not in me._sessions and json.loads((rd.tmp / "open.json").read_text()) == {}


def _writes(bus):
    return [(t, p) for t, p in bus.pub if "threshold" in t or "timeout" in t]


def test_writes_are_paced_by_the_gap_set_on_the_dashboard(rd, monkeypatch):
    monkeypatch.setattr(me, "BUS", FakeRadar)
    FakeRadar.values = {T(f"number/g{g}_move_threshold/state"): "50" for g in range(4)}
    r = rd.post("/api/radar/radar_t", headers=HOUSE, json={"move": [10, 20, 30, 40]}).json()
    bus = FakeBus.made[-1]
    assert r["state"] == "done" and r["gap"] == 3.0 and len(bus.pub) == 5      # 4 values + query_params
    assert all(b - a >= 3.0 for a, b in zip(bus.at, bus.at[1:])), bus.at
    assert rd.patch("/api/radar/settings", headers=HOUSE, json={"gap": 1.5}).json()["gap"] == 1.5
    assert rd.patch("/api/radar/settings", headers=HOUSE, json={"gap": 0.1}).json()["gap"] == 0.5    # within 0.5-10
    assert rd.patch("/api/radar/settings", headers=HOUSE, json={"gap": 99}).json()["gap"] == 10.0
    rd.patch("/api/radar/settings", headers=HOUSE, json={"gap": 1.5})
    rd.post("/api/radar/radar_t", headers=HOUSE, json={"move": [11, 21]})
    bus = FakeBus.made[-1]
    assert [round(b - a, 2) for a, b in zip(bus.at, bus.at[1:])] == [1.5, 1.5]
    assert me.settings()["gap"] == 1.5


def test_a_dropped_write_is_written_again_and_one_that_never_takes_is_reported(rd, monkeypatch):
    monkeypatch.setattr(me, "BUS", FakeRadar)
    FakeRadar.values = {T(f"number/g{g}_move_threshold/state"): "50" for g in range(3)}
    FakeRadar.drop = {T("number/g1_move_threshold/command"): 1}                # the radar loses its first write
    FakeRadar.stuck = {T("number/g2_move_threshold/command")}                  # and never takes this one
    FakeRadar.echo, FakeRadar.delay = True, 1.0       # each write says its value at once, the read-back 1 s later
    r = rd.post("/api/radar/radar_t", headers=HOUSE, json={"move": [10, 20, 30]}).json()
    bus = FakeBus.made[-1]
    assert r["state"] == "done" and r["round"] == 3 and r["tries"] == 3 and r["sent"] == 3 + 2 + 1 and r["total"] == 6
    assert [(x["gate"], x["ok"], x["tries"]) for x in r["items"]] == [(0, True, 1), (1, True, 2), (2, False, 3)]
    assert _writes(bus) == [(T("number/g0_move_threshold/command"), "10"), (T("number/g1_move_threshold/command"), "20"),
                            (T("number/g2_move_threshold/command"), "30"), (T("number/g1_move_threshold/command"), "20"),
                            (T("number/g2_move_threshold/command"), "30"), (T("number/g2_move_threshold/command"), "30")]
    assert [p for t, p in bus.pub].count("PRESS") == 3                         # read back after each round
    assert all(b - a >= 3.0 for a, b in zip(bus.at, bus.at[1:]))                # the retries are paced too
    assert rd.post("/api/radar/radar_t", headers=HOUSE, json={"move": [10]}).json()["sent"] == 0   # took already


def test_one_write_per_device_at_a_time(rd, monkeypatch):
    monkeypatch.setattr(me, "_spawn", lambda fn: None)                         # it never ends
    assert rd.post("/api/radar/radar_t", headers=HOUSE, json={"timeout": 5}).json()["state"] == "reading"
    assert rd.post("/api/radar/radar_t", headers=HOUSE, json={"timeout": 6}).status_code == 409


def test_closing_the_session_while_it_writes_stops_the_write_before_the_off(rd, monkeypatch):
    monkeypatch.setattr(me, "BUS", FakeRadar)
    FakeRadar.values = {T(f"number/g{g}_move_threshold/state"): "50" for g in range(4)}
    sid, bus = _start(rd)
    eng = T("switch/engineering/command")
    CLOCK.at.append((CLOCK.t + 1, lambda: me._sessions[sid].close("closed")))   # the x (DELETE) while writing
    r = rd.post(f"/api/radar/sessions/{sid}/apply", headers=HOUSE, json={"move": [10, 20, 30, 40]}).json()
    assert r["job"]["state"] == "stopped" and r["job"]["sent"] == 1 and sid not in me._sessions
    assert bus.pub[-1] == (eng, "OFF") and bus.closed and len(_writes(bus)) == 1
    assert json.loads((rd.tmp / "open.json").read_text()) == {}


def test_a_session_left_while_it_writes_ends_with_engineering_off(rd, monkeypatch):
    monkeypatch.setattr(me, "BUS", FakeRadar)
    FakeRadar.values = {T(f"number/g{g}_move_threshold/state"): "50" for g in range(3)}
    FakeRadar.stuck = {T("number/g2_move_threshold/command")}
    sid, bus = _start(rd)
    s = me._sessions[sid]
    CLOCK.at.append((CLOCK.t + 10, lambda: me.reap(s.seen + me.IDLE_S + 1)))    # the window stopped asking
    r = rd.post(f"/api/radar/sessions/{sid}/apply", headers=HOUSE, json={"move": [10, 20, 30]}).json()
    assert r["job"]["state"] == "stopped" and bus.pub[-1] == (T("switch/engineering/command"), "OFF")
    sid, bus = _start(rd)                                                      # and when all is written: on at the check, off at Done
    r = rd.post(f"/api/radar/sessions/{sid}/apply", headers=HOUSE, json={"move": [11]}).json()
    assert r["job"]["state"] == "done" and not any(p == "OFF" for _t, p in bus.pub)
    assert rd.delete(f"/api/radar/sessions/{sid}", headers=HOUSE).json()["off"] is True and bus.pub[-1][1] == "OFF"


def test_a_dead_session_connection_switches_engineering_off_through_the_house_s_own(rd):
    sid, bus = _start(rd)
    bus.fail = {"*"}
    assert rd.delete(f"/api/radar/sessions/{sid}", headers=HOUSE).json()["off"] is True
    assert rd.sent == [(T("switch/engineering/command"), "OFF")]


def test_a_nan_or_inf_energy_is_no_reading_and_the_session_view_stays_json(rd):
    """26.11: the bath LD2410 said "nan" for a gate while someone walked in; float() took it, the session's view
    answered 500 (JSON has no nan) and the walk was lost. Such a value is dropped wherever a radar number is read."""
    assert [me.reading(v) for v in ("12", "nan", "-inf", "inf", "x", None, 3)] == [12.0, None, None, None, None, None, 3.0]
    sid, bus = _start(rd)
    bus.on(T("sensor/g0_move_energy/state"), "18", False)
    bus.on(T("sensor/g0_move_energy/state"), "nan", False)
    bus.on(T("sensor/g1_move_energy/state"), "inf", False)
    r = rd.get(f"/api/radar/sessions/{sid}", headers=HOUSE)
    assert r.status_code == 200, r.text
    assert r.json()["live"]["move"][:2] == [18.0, None]


def test_engineering_mode_refused_at_the_start_is_switched_off_and_leaves_no_session(rd, monkeypatch):
    class Refusing(FakeBus):
        def __init__(self, on_message):
            super().__init__(on_message)
            self.fail = {"*"}
    monkeypatch.setattr(me, "BUS", Refusing)
    r = rd.post("/api/radar/radar_t/calibrate", headers=HOUSE, json={})
    assert r.status_code == 503 and me._sessions == {} and rd.sent == [(T("switch/engineering/command"), "OFF")]
    assert json.loads((rd.tmp / "open.json").read_text()) == {}


def test_a_window_that_stops_asking_or_a_session_too_long_ends_with_engineering_off(rd):
    sid, bus = _start(rd)
    s = me._sessions[sid]
    me.reap(s.seen + 5)
    assert sid in me._sessions                                                 # still asked about
    me.reap(s.seen + me.IDLE_S + 1)
    assert sid not in me._sessions and bus.pub[-1] == (T("switch/engineering/command"), "OFF")
    sid, bus = _start(rd)
    s = me._sessions[sid]
    s.created -= me.MAX_S + 1
    me.reap(s.seen)
    assert sid not in me._sessions and bus.pub[-1] == (T("switch/engineering/command"), "OFF")


def test_after_a_restart_an_engineering_mode_left_on_is_switched_off_until_it_is_taken(rd, monkeypatch):
    (rd.tmp / "open.json").write_text(json.dumps({"old1": {"topic": T("switch/engineering/command"), "since": 1}}))

    def down(cli, topic, payload=None, retain=False):
        raise RuntimeError("broker down")
    monkeypatch.setattr(core, "mqtt_pub", down)
    me.reap()
    assert "old1" in json.loads((rd.tmp / "open.json").read_text())           # kept: tried again
    monkeypatch.setattr(core, "mqtt_pub", lambda cli, topic, payload=None, retain=False: rd.sent.append((topic, payload)))
    me.reap()
    assert rd.sent == [(T("switch/engineering/command"), "OFF")] and json.loads((rd.tmp / "open.json").read_text()) == {}


def test_the_wizard_settings_are_remembered_within_their_limits(rd):
    assert me.settings() == me.DEFAULTS
    me._remember(seconds=1, margin=500)
    assert me.settings()["seconds"] == 10 and me.settings()["margin"] == 100
    sid, _bus = _start(rd, seconds=1000)
    assert rd.get(f"/api/radar/sessions/{sid}", headers=HOUSE).json()["seconds"] == 300


def test_the_read_back_wait_and_the_tries_are_set_on_the_dashboard_within_their_ranges(rd, monkeypatch):
    def patch(**kw):
        return rd.patch("/api/radar/settings", headers=HOUSE, json=kw).json()
    assert me.settings()["readback"] == 8 and me.settings()["tries"] == 3
    assert patch(readback=1)["readback"] == 2 and patch(readback=99)["readback"] == 30 and patch(readback=12)["readback"] == 12
    assert patch(tries=0)["tries"] == 1 and patch(tries=9)["tries"] == 5 and patch(tries=1)["tries"] == 1
    monkeypatch.setattr(me, "BUS", FakeRadar)
    FakeRadar.values = {T("number/g0_move_threshold/state"): "50"}
    FakeRadar.stuck = {T("number/g0_move_threshold/command")}
    r = rd.post("/api/radar/radar_t", headers=HOUSE, json={"move": [10]}).json()
    bus = FakeBus.made[-1]
    assert r["tries"] == 1 and r["items"][0]["ok"] is False and len(_writes(bus)) == 1      # one try: not written again
    assert bus.closed and CLOCK.t - bus.at[-1] >= 12                                          # the read-back waited 12 s
    patch(tries=5)
    r = rd.post("/api/radar/radar_t", headers=HOUSE, json={"move": [10]}).json()
    assert r["round"] == 5 and r["items"][0]["tries"] == 5 and len(_writes(FakeBus.made[-1])) == 5


def test_assess_rejects_the_ceiling_warns_under_the_ratio_and_a_deaf_gate():
    noise = {0: 10.0, 1: 40.0, 2: 0.0, 3: 15.0, 4: 30.0}
    got = me.assess(noise, {0: 40, 1: 100, 2: 5, 3: 50, 4: 75, 5: 30}, {3: 70.0, 4: 45.0}, 3)
    assert got[0] == {"ratio": 4.0, "warn": None, "warns": []}                # 4x the noise: fine
    assert got[1] == {"ratio": 2.5, "warn": "ceiling", "warns": ["ceiling", "thin"]}   # the top of the scale comes first
    assert got[2] == {"ratio": None, "warn": None, "warns": []}               # no noise at all: no ratio, no warning
    assert got[3]["warn"] is None                                               # 50 < 70 seen sitting
    assert got[4] == {"ratio": 2.5, "warn": "deaf", "warns": ["deaf", "thin"]}   # 75 >= 45 sitting and 75 < 3 x 30: both
    assert 5 not in got                                                         # no noise reading there
    assert me.assess({0: 10.0}, {0: 25}, {}, 3)[0]["warn"] == "thin"
    assert me.assess({0: 10.0}, {0: 25}, {}, 2.5)[0]["warn"] is None           # the ratio is a setting
    assert me.assess({0: 10.0}, {0: None}, {}, 3) == {}


def test_the_margin_is_compared_unrounded_and_the_ceiling_needs_no_noise():
    assert me.assess({0: 30.0}, {0: 89}, {}, 3)[0] == {"ratio": 2.9, "warn": "thin", "warns": ["thin"]}   # 2.967 < 3
    assert me.assess({0: 20.0}, {0: 59}, {}, 3)[0] == {"ratio": 2.9, "warn": "thin", "warns": ["thin"]}   # 2.95 < 3
    assert me.assess({0: 30.0}, {0: 90}, {}, 3)[0]["warns"] == []                                         # exactly 3x
    assert me.assess({}, {0: 100, 1: 60}, {}, 3) == {0: {"ratio": None, "warn": "ceiling", "warns": ["ceiling"]}}
    assert me.assess({}, {0: 90}, {}, 3, {0: 90})[0]["warn"] == "ceiling"     # a gate whose max is under 100
    assert me.assess({}, {0: 89}, {}, 3, {0: 90}) == {}


def test_the_wizard_sits_still_first_then_reads_the_empty_room_after_the_leave_time(rd):
    r = rd.post("/api/radar/radar_t/calibrate", headers=HOUSE, json={"seconds": 20, "sit": True})
    sid, bus = r.json()["id"], FakeBus.made[-1]
    assert r.json()["state"] == "sitting" and r.json()["sit_seconds"] == 30
    bus.on(T("sensor/g1_still_energy/state"), "70", False)                     # the person sitting
    bus.on(T("sensor/g1_still_energy/state"), "55", False)
    bus.on(T("sensor/g1_move_energy/state"), "3", False)
    s = me._sessions[sid]
    s.t0 -= 31
    v = rd.get(f"/api/radar/sessions/{sid}", headers=HOUSE).json()
    assert v["state"] == "sat" and v["sit"]["still"][1] == 70 and v["sit"]["move"][1] == 3 and v["peak"]["still"][1] is None
    v = rd.post(f"/api/radar/sessions/{sid}/sample", headers=HOUSE, json={"seconds": 20}).json()
    assert v["state"] == "sampling" and v["grace"] == 15                       # the leave time is a setting too
    bus.on(T("sensor/g1_still_energy/state"), "60", False)                     # still walking out: not noise
    assert rd.get(f"/api/radar/sessions/{sid}", headers=HOUSE).json()["peak"]["still"][1] is None
    s.t0 -= 16
    bus.on(T("sensor/g1_still_energy/state"), "12", False)
    bus.on(T("sensor/g1_still_energy/state"), "9", False)
    assert rd.get(f"/api/radar/sessions/{sid}", headers=HOUSE).json()["peak"]["still"][1] == 12
    s.t0 -= 20
    assert rd.get(f"/api/radar/sessions/{sid}", headers=HOUSE).json()["state"] == "sampled"
    bus.on(T("number/g1_still_threshold/state"), "50", True)
    p = rd.post(f"/api/radar/sessions/{sid}/propose", headers=HOUSE, json={"margin": 10}).json()
    assert p["still"][1] == 22 and p["checks"]["still"][1] == {"ratio": 1.8, "warn": "thin", "warns": ["thin"]} and p["min_ratio"] == 3
    assert p["checks"]["move"][1] is None                                       # no move threshold said, no entry
    k = rd.post(f"/api/radar/sessions/{sid}/check", headers=HOUSE, json={"still": [None, 70]}).json()
    assert k["checks"]["still"][1] == {"ratio": 5.8, "warn": "deaf", "warns": ["deaf"]}           # 70 is what the person gave sitting
    rd.delete(f"/api/radar/sessions/{sid}", headers=HOUSE)


def test_a_threshold_at_the_scale_ceiling_is_refused_and_the_ratio_is_set_on_the_dashboard(rd, monkeypatch):
    monkeypatch.setattr(me, "BUS", FakeRadar)
    FakeRadar.values = {T("number/g0_move_threshold/state"): "50"}
    sid, bus = _start(rd)
    bus.on(T("number/g0_move_threshold/state"), "50", True)
    bus.on(T("sensor/g0_move_energy/state"), "30", False)
    me._sessions[sid].t0 -= 31
    r = rd.post(f"/api/radar/sessions/{sid}/apply", headers=HOUSE, json={"move": [100]})
    assert r.status_code == 400 and "top of the scale" in r.json()["detail"]
    assert not any(t.endswith("g0_move_threshold/command") for t, _ in bus.pub)       # nothing was written
    p = rd.post(f"/api/radar/sessions/{sid}/propose", headers=HOUSE, json={"margin": 90}).json()
    assert p["move"][0] == 100 and p["checks"]["move"][0]["warn"] == "ceiling"
    k = rd.post(f"/api/radar/sessions/{sid}/check", headers=HOUSE, json={"move": [None, 100]}).json()
    assert k["checks"]["move"][1]["warn"] == "ceiling"                          # no noise read at gate 1: refused all the same
    assert rd.post(f"/api/radar/sessions/{sid}/apply", headers=HOUSE, json={"move": [None, 100]}).status_code == 400
    assert rd.post(f"/api/radar/sessions/{sid}/apply", headers=HOUSE, json={"move": [99]}).status_code == 200
    s = rd.patch("/api/radar/settings", headers=HOUSE, json={"min_ratio": 0.2, "still_seconds": 5, "leave_s": 500, "live_s": 90}).json()
    assert (s["min_ratio"], s["still_seconds"], s["leave_s"], s["live_s"]) == (1.0, 10, 120, 60)
    assert rd.patch("/api/radar/settings", headers=HOUSE, json={"min_ratio": 4}).json()["min_ratio"] == 4.0


def test_the_live_card_says_who_is_here_why_it_holds_and_when_it_lets_go(rd, monkeypatch):
    pres = T("binary_sensor/presence/state")
    controls = [{"code": "presence", "kind": "sensor", "vtype": "bool", "state_topic": pres},
                {"code": "g0_move_energy", "kind": "sensor", "state_topic": T("sensor/g0_move_energy/state")},
                {"code": "g0_move_threshold", "kind": "setting_int", "state_topic": T("number/g0_move_threshold/state")},
                {"code": "engineering", "kind": "switch", "state_topic": T("switch/engineering/state")}]
    monkeypatch.setitem(core.DEVICES, "radar_t", {**core.DEVICES["radar_t"], "controls": controls})
    hold_mod = sys.modules["yashome_plugins.radar._hold"]
    monkeypatch.setattr(hold_mod, "_cfg", {"radar_t": {"on": True, "silent_s": 300}})
    monkeypatch.setattr(hold_mod, "_st", {"radar_t": {"held": True, "since": 1000.0, "last_motion": 1000.0, "empty_since": 1200.0,
                                                       "last_target": 1000.0, "released": None, "exit_at": None, "sig": {"raw": False}}})
    monkeypatch.setattr(core, "status_copy", lambda d, default=None: {"values": {"presence": True, "g0_move_energy": 37, "g0_move_threshold": 50, "engineering": "OFF"}})
    assert me.live_of("radar_t", now=1260.0)["energy"] is None                  # engineering off: no stale energies
    monkeypatch.setattr(core, "status_copy", lambda d, default=None: {"values": {"presence": True, "g0_move_energy": 37, "g0_move_threshold": 50, "engineering": "ON"}})
    v = me.live_of("radar_t", now=1260.0)
    assert v["present"] is True and v["held"] and v["hold_on"] and v["last_motion_s"] == 260
    assert v["release"] == {"why": "silent", "in_s": 240}                       # nobody since 1200, the delay is 300 s
    e = v["energy"]
    assert e["gates"] == list(range(9)) and e["move"][0] == 37 and e["move"][1] is None and e["move_threshold"][0] == 50
    assert rd.get("/api/radar/radar_t/live", headers=HOUSE).json()["device"] == "radar_t"
    assert rd.get("/api/radar/nobody/live", headers=HOUSE).status_code == 404
    assert rd.get("/api/radar/radar_t/live").status_code in (401, 403)
    hold_mod._st["radar_t"]["sig"] = {"moving": True}
    assert me.live_of("radar_t", now=1260.0)["release"] is None                  # a target is seen: it holds
    hold_mod._st["radar_t"]["held"] = False
    assert me.live_of("radar_t", now=1260.0)["last_motion_s"] is None


def test_the_live_card_with_the_hold_off_says_nothing_of_the_targets(rd, monkeypatch):
    controls = [{"code": "presence", "kind": "sensor", "vtype": "bool", "state_topic": T("binary_sensor/presence/state")}]
    monkeypatch.setitem(core.DEVICES, "radar_t", {**core.DEVICES["radar_t"], "controls": controls})
    hold_mod = sys.modules["yashome_plugins.radar._hold"]
    monkeypatch.setattr(hold_mod, "_cfg", {"radar_t": {"on": False}})
    monkeypatch.setattr(hold_mod, "_st", {"radar_t": {"held": False, "since": 1000.0, "last_motion": 1000.0, "empty_since": None,
                                                       "last_target": 1000.0, "released": {"why": "off", "at": 1100.0},
                                                       "exit_at": None, "sig": {"raw": False, "moving": True, "mdist": 300}}})
    monkeypatch.setattr(core, "status_copy", lambda d, default=None: {"values": {"presence": True}})
    v = me.live_of("radar_t", now=1260.0)                                       # a sig left from before the hold was off
    assert v["present"] is True and not v["hold_on"] and not v["held"]
    assert (v["raw"], v["moving"], v["still"], v["gate"]) == (None, None, None, None)
    assert v["release"] is None and v["last_motion_s"] is None
    assert rd.get("/api/radar/radar_t/live", headers=HOUSE).json()["moving"] is None


# ---- an LD2420 (fwgen 0.8): 16 gates of ~0.7 m, raw thresholds, Apply after the writes, its own calibration ----
NODE20 = "air-acba98"


def T20(rest):
    return f"{NODE20}/{rest}"


def ld2420_entities():
    out = [{"domain": "binary_sensor", "name": "Presence", "role": "presence", "state_topic": "~/binary_sensor/presence/state"},
           {"domain": "select", "name": "Operating Mode", "role": "radar_mode", "options": ["Normal", "Calibrate", "Simple"],
            "state_topic": "~/select/operating_mode/state", "command_topic": "~/select/operating_mode/command"},
           {"domain": "button", "name": "Apply Config", "role": "radar_apply", "payload_press": "PRESS",
            "state_topic": "~/button/apply_config/state", "command_topic": "~/button/apply_config/command"},
           {"domain": "text_sensor", "name": "Radar Firmware", "role": "radar_firmware", "state_topic": "~/sensor/radar_firmware/state"},
           {"domain": "number", "name": "Timeout", "role": "radar_timeout", "unit": "s", "min": 0, "max": 255, "step": 5,
            "state_topic": "~/number/timeout/state", "command_topic": "~/number/timeout/command"},
           {"domain": "number", "name": "Min Gate", "role": "radar_min_gate", "min": 0, "max": 15, "step": 1,
            "state_topic": "~/number/min_gate/state", "command_topic": "~/number/min_gate/command"}]
    for g in range(16):
        for way in ("move", "still"):
            out.append({"domain": "number", "role": f"radar_{way}_threshold", "gate": g, "min": 0, "max": 65535, "step": 25,
                        "name": f"G{g} {way} threshold", "state_topic": f"~/number/g{g}_{way}_threshold/state",
                        "command_topic": f"~/number/g{g}_{way}_threshold/command"})
    return out


class ModeBus(FakeBus):
    """The module: a mode asked is said back, unless it is an older firmware (stays Simple)."""
    old = False

    def publish(self, topic, payload):
        super().publish(topic, payload)
        if topic == T20("select/operating_mode/command"):
            self.on(T20("select/operating_mode/state"), "Simple" if ModeBus.old else payload, False)


@pytest.fixture
def kit(rd, monkeypatch):
    desc = {"schema": 1, "device": {"name": "air", "mac_suffix": True}, "entities": ld2420_entities()}
    fw._save("devices", NODE20, {"node": NODE20, "hash": "0123456789ab", "description": desc, "received": 0})
    monkeypatch.setitem(core.DEVICES, "kitchen", {"id": "kitchen", "transport": "mqtt", "esphome_node": NODE20, "controls": []})
    monkeypatch.setattr(me, "BUS", ModeBus)
    ModeBus.old = False
    return rd


def test_an_ld2420_has_16_gates_of_0_7_m_raw_thresholds_and_its_own_calibration(kit):
    spec = me.spec_of(fw.description_of(core.DEVICES["kitchen"])[1])
    assert sorted(spec["threshold"]["move"]) == list(range(16)) and me.n_gates(spec) == 16 and me.gate_m(spec) == 0.7
    assert me.can_module_calibrate(spec) and not me.can_calibrate(spec) and "radar_min_gate" in spec["one"]
    got = kit.get("/api/radar/devices", headers=HOUSE).json()["devices"]["kitchen"]
    assert (got["module_calibrate"], got["calibrate"], got["zones"]) == (True, False, True)
    c = kit.get("/api/radar/kitchen", headers=HOUSE).json()
    assert c["gates"] == list(range(16)) and c["gate_m"] == 0.7 and c["limits"]["max"] == 65535 and c["module_calibrate"]


def test_the_zones_of_an_ld2420_are_applied_after_the_writes(kit):
    body = {"move": [None] * 15 + [4000], "min_gate": 2}
    r = kit.post("/api/radar/kitchen", headers=HOUSE, json=body).json()
    pub = me._jobs[r["id"]].bus.pub if me._jobs[r["id"]].bus else []
    cmds = [p[0] for p in pub]
    assert T20("number/g15_move_threshold/command") in cmds and T20("number/min_gate/command") in cmds
    assert cmds.index(T20("button/apply_config/command")) > cmds.index(T20("number/g15_move_threshold/command"))
    assert kit.post("/api/radar/kitchen", headers=HOUSE, json={"move": [1] * 17}).status_code == 400   # 16 gates


def test_the_module_calibrates_itself_then_apply_keeps_it(kit):
    j = kit.post("/api/radar/kitchen/module-calibrate", headers=HOUSE, json={"seconds": 45}).json()
    assert j["state"] == "done" and j["seconds"] == 45 and j["mode"] == "Calibrate"
    pub = ModeBus.made[-1].pub
    assert pub == [(T20("select/operating_mode/command"), "Calibrate"), (T20("button/apply_config/command"), "PRESS")]
    assert kit.post("/api/radar/kitchen/module-calibrate", headers=HOUSE, json={"seconds": 5}).json()["seconds"] == 30   # at least 30 s


def test_an_older_module_firmware_is_said_and_left_in_normal(kit):
    ModeBus.old = True
    j = kit.post("/api/radar/kitchen/module-calibrate", headers=HOUSE, json={}).json()
    assert j["state"] == "error" and "1.5.4" in j["error"]
    assert ModeBus.made[-1].pub[-1] == (T20("select/operating_mode/command"), "Normal")        # nothing is kept
    assert kit.post("/api/radar/radar_t/module-calibrate", headers=HOUSE, json={}).status_code == 409   # an LD2410


def test_an_ld2420_gets_a_10_s_presence_timeout_once(kit, monkeypatch, tmp_path):
    monkeypatch.setattr(me, "_defaults_path", lambda: tmp_path / "module-defaults.json")
    monkeypatch.setattr(core, "_is_offline", lambda dev: False)
    assert me.module_defaults() == ["kitchen"]
    job = [j for j in me._jobs.values() if j.dev == "kitchen"][-1]
    cmds = [p for p in (job.bus.pub if job.bus else [])]
    assert (T20("number/timeout/command"), "10") in cmds or (T20("number/timeout/command"), 10) in cmds, cmds
    assert [c[0] for c in cmds][-1] == T20("button/apply_config/command")       # applied after the write
    assert me.module_defaults() == []                                           # once: a value set later stays
