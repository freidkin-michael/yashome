"""radar: where each presence ON came from - the gate (moving distance) and the distance of every raw OFF->ON of a fake
LD2410 / LD2420 / plain MQTT presence device, how long it lasted, one history event per ON, the card's list and the short
ones per gate; a gate is 70 cm on an LD2420 (0-15) and 75 cm on an LD2410 (0-8). Frames go through the core's own MQTT
ingest on a fake clock; nothing is published to a device."""
import sys
import time

import pytest
from fastapi.testclient import TestClient

import app as core

me = sys.modules["yashome_plugins.radar"]
hold = sys.modules["yashome_plugins.radar._hold"]
trig = sys.modules["yashome_plugins.radar._triggers"]
mod = sys.modules["yashome_plugins.radar._module"]
hist = sys.modules["yashome_plugins.history"]
HOUSE = {"Authorization": "Bearer test-token-not-real"}
DEV = "kit_t"
P = "radar-9/binary_sensor/radar_9_presence/state"
D = "radar-9/sensor/radar_9_moving_distance/state"
MV = "radar-9/binary_sensor/radar_9_moving_target/state"
M1 = {"code": "presence", "kind": "sensor", "vtype": "bool", "state_topic": P}


class Clock:
    t = 0.0


class FakeFw:
    """The description of a described device: an LD2420 has the Apply button, an LD2410 the per-gate roles."""
    desc = None

    @staticmethod
    def description_of(dev):
        return "radar-9", FakeFw.desc


LD2420 = {"entities": [{"role": "radar_apply", "command_topic": "radar-9/button/apply/command"}, {"role": "radar_timeout", "command_topic": "x"}]}
LD2410 = {"entities": [{"role": "radar_move_threshold", "gate": 0, "command_topic": "x", "state_topic": "y"}]}


@pytest.fixture
def rig(monkeypatch, tmp_path):
    monkeypatch.setattr(core, "PARTS", {})
    monkeypatch.setattr(core, "_status_cache", {})
    monkeypatch.setattr(core, "_sensor_last", {})
    monkeypatch.setattr(hold, "_cfg", {})
    monkeypatch.setattr(hold, "_st", {})
    monkeypatch.setattr(hold, "_cfg_path", lambda: tmp_path / "hold.json")
    monkeypatch.setattr(hold, "_st_path", lambda: tmp_path / "hold-state.json")
    monkeypatch.setattr(trig, "_path", lambda: tmp_path / "triggers.json")
    monkeypatch.setattr(me, "_settings_path", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(trig, "SETTINGS", lambda: me.settings())
    Clock.t = time.time()
    for m in (hold, trig, mod):
        monkeypatch.setattr(m, "_wall", lambda: Clock.t)
    trig._ring.clear()
    trig._info_c.clear()
    trig._cfg_c[1] = None
    mod.drop()
    monkeypatch.setitem(core.PROVIDED, "fwdesc", FakeFw)
    fired, pubs, events = [], [], []
    monkeypatch.setattr(core._bg, "submit", lambda fn, *a: fired.append(a))
    monkeypatch.setattr(core, "mqtt_pub", lambda *a, **k: pubs.append(a))
    monkeypatch.setattr(core, "_mqtt_pub", lambda *a, **k: pubs.append(a))
    core.ON_EVENT.append(events.append)

    def setup(kind="ld2420", distance=True):
        """kind: ld2420 | ld2410 | generic (no description); distance: the device has a moving-distance channel."""
        FakeFw.desc = {"ld2420": LD2420, "ld2410": LD2410, "generic": None}[kind]
        ctl = [dict(M1)]
        if distance:
            ctl.append({"code": "moving_distance", "kind": "sensor", "unit": "cm", "state_topic": D})
        if kind == "ld2410":
            ctl.append({"code": "moving_target", "kind": "sensor", "vtype": "bool", "state_topic": MV})
        monkeypatch.setitem(core.DEVICES, DEV, {"id": DEV, "name": "Kit", "transport": "mqtt", "controls": ctl})
        trig._info_c.clear()
        mod.drop()
    c = TestClient(core.app)
    c.setup, c.pubs, c.events, c.tmp = setup, pubs, events, tmp_path
    yield c
    core.ON_EVENT.remove(events.append)
    assert pubs == []                                               # nothing to a device, ever
    trig._ring.clear()


def say(topic, payload, retain=False):
    for c in core.DEVICES[DEV]["controls"]:
        if c.get("state_topic") == topic:
            core._handle_mqtt_state(DEV, "ctl", c["code"], payload.encode(), retain)


def later(s):
    Clock.t += s
    hold.tick(Clock.t)
    trig.tick(Clock.t)


def items():
    return trig._ring.get(DEV, {}).get("items", [])


def card(now=None):
    return me.live_of(DEV, now=Clock.t if now is None else now)["triggers"]


def on_hold(h, **kw):
    r = h.patch(f"/api/radar/{DEV}/hold", headers=HOUSE, json={"on": True, **kw})
    assert r.status_code == 200, r.text


def rows(h):
    return [e for e in h.events if e.get("kind") == "radar_trigger"]


def blip(h, cm, secs=5):
    say(D, str(cm))
    say(P, "ON")
    later(secs)
    say(P, "OFF")
    later(1)


def test_gate_ld2420_700cm_is_10_and_ld2410_700cm_is_8(rig):
    g = mod.gate_of
    assert g(700, {"gate_cm": 70, "max_gate": 15}) == 10 and g(700, {"gate_cm": 75, "max_gate": 8}) == 8
    assert g(None, {"gate_cm": 70, "max_gate": 15}) is None and g(float("nan"), {"gate_cm": 70, "max_gate": 15}) is None
    assert g(float("inf"), {"gate_cm": 70, "max_gate": 15}) is None and g("x", {"gate_cm": 70, "max_gate": 15}) is None
    for kind, want in (("ld2420", (10, 8, 70, "")), ("ld2410", (8, 8, 75, MV))):
        rig.setup(kind)
        on_hold(rig)
        say(D, "700")
        r = rig.get(f"/api/radar/{DEV}/hold", headers=HOUSE).json()
        assert (r["state"]["gate"], r["state"]["door_gate"], r["state"]["gate_cm"], r["config"]["moving_topic"]) == want, kind
    rig.setup("generic")
    assert mod.of(DEV) == {"module": "generic", "gate_cm": 75, "max_gate": 8}


def test_ld2410_hold_on_distance_before_blip(rig):
    rig.setup("ld2410")
    on_hold(rig)
    say(D, "160")
    later(2)
    say(P, "ON")
    later(11)
    say(P, "OFF")
    it = items()[0]
    assert (it["gate"], it["cm"], it["found"], it["s"]) == (2, 160, "before", 11)
    assert card()["blips"] == [{"gate": 2, "count": 1}]
    assert core._status_copy(DEV, {}).get("values", {}).get("presence") is True      # the hold still holds


@pytest.mark.parametrize("distance_first", [True, False])
def test_ld2420_hold_off_distance_with_normal(rig, distance_first):
    rig.setup("ld2420")
    for topic, val in ((D, "700"), (P, "ON")) if distance_first else ((P, "ON"), (D, "700")):
        say(topic, val)
    later(120)
    say(P, "OFF")
    it = items()[0]
    assert (it["gate"], it["cm"], it["found"], it["s"]) == (10, 700, "with", 120)
    assert card()["blips"] == []                                    # a normal ON is no blip
    assert len(items()) == 1


def test_observe_same_dict_distance_first(rig):
    rig.setup("ld2420")
    assert trig.observe(DEV, {"presence": True, "moving_distance": 700.0}, False) is None
    it = items()[0]
    assert (it["found"], it["gate"]) == ("with", 10)


def test_ld2420_hold_on_distance_after(rig):
    rig.setup("ld2420")
    on_hold(rig)
    say(P, "ON")
    Clock.t += 0.3
    say(D, "700")
    assert items()[0]["found"] == "with"
    later(30)
    say(P, "OFF")
    later(10)
    say(P, "ON")
    Clock.t += 2
    say(D, "420")
    it = items()[1]
    assert (it["found"], it["gate"]) == ("after", 6)
    later(30)
    say(P, "OFF")
    later(10)
    say(P, "ON")
    Clock.t += 5
    say(D, "420")                                                   # past the window of 3 s
    assert items()[2]["found"] is None
    later(0.1)
    assert (items()[2]["found"], items()[2]["gate"]) == ("never", None)


def test_window_min_is_1(rig):
    r = rig.patch("/api/radar/settings", headers=HOUSE, json={"trig_window_s": 0})
    assert r.json()["trig_window_s"] == 1


def test_ld2410_distance_never(rig):
    rig.setup("ld2410")
    say(P, "ON")
    later(5)
    say(D, "300")                                                   # too late for the window of 3 s
    say(P, "OFF")
    it = items()[0]
    assert (it["found"], it["gate"], it["cm"]) == ("never", None, None)
    ev = rows(rig)
    assert len(ev) == 1 and ev[0]["gate"] is None and ev[0]["found"] == "never"


def test_generic_no_distance_hold_on_and_off(rig):
    rig.setup("generic", distance=False)
    for state in ("off", "on"):
        if state == "on":
            on_hold(rig)
        say(P, "ON")
        later(20)
        say(P, "OFF")
        later(10)
        v = card()
        if state == "off":                                          # no distance channel until a hold adds the house YAML one
            assert v["distance"] is False
    assert [(i["gate"], i["found"]) for i in items()] == [(None, "never")] * 2
    assert v["module"] == "generic" and v["blips"] == []


def test_hold_on_and_off_record_the_same_on(rig):
    rig.setup("ld2410")
    got = []
    for hold_on in (False, True):
        if hold_on:
            on_hold(rig)
            trig._ring.clear()
        say(D, "230")
        say(P, "ON")
        later(7)
        say(P, "OFF")
        later(20)
        assert len(items()) == 1                                    # presence_raw is no second ON
        it = items()[0]
        got.append((it["gate"], it["cm"], it["found"], it["s"]))
    assert got[0] == got[1] == (3, 230, "with", 7)


def test_open_on_across_restart_is_cut_not_counted(rig):
    rig.setup("ld2410")
    say(D, "160")
    say(P, "ON")
    later(3)
    trig.load()                                                     # the house restarted with the ON open
    it = items()[0]
    assert (it["open"], it["cut"], it["s"]) == (False, True, None)
    say(P, "ON", retain=True)                                       # the broker says ON again: no new ON
    assert len(items()) == 1
    say(P, "OFF")                                                   # a live OFF adds no length
    assert items()[0]["s"] is None and card()["blips"] == []
    say(P, "ON")
    later(2)
    say(P, "OFF", retain=True)                                      # a retained OFF while open also cuts
    assert len(items()) == 2 and items()[1]["cut"] is True and items()[1]["s"] is None
    assert card()["blips"] == []
    v = card()["items"]
    assert [(x["open"], x["cut"], x["s"]) for x in v] == [(False, True, None)] * 2


def test_history_event_of_a_raw_on_has_gate_and_distance(rig, monkeypatch):
    monkeypatch.setattr(hist, "_path", lambda: rig.tmp / "history.db")
    old = hist._conn_w["c"]
    hist._conn_w["c"] = None
    for d in (hist._last, hist._seen, hist._rooms["of"], hist._log_seen):
        d.clear()
    hist._rooms["at"] = 0.0
    while not hist._q.empty():
        hist._q.get_nowait()
    monkeypatch.setattr(core, "get_rooms", lambda: [])
    try:
        rig.setup("ld2420")
        say(D, "160")
        say(P, "ON")
        later(5)
        say(P, "OFF")
        later(10)
        say(D, "700")
        say(P, "ON")
        later(5)
        say(P, "OFF")
        hist.flush()
        got = rig.get("/api/history", headers=HOUSE, params={"device": DEV, "limit": 50}).json()["events"]
        tr = [e for e in got if e["kind"] == "radar_trigger"]
        assert [(e["gate"], e["distance_cm"], e["gate_cm"], e["module"]) for e in reversed(tr)] == [(2, 160, 70, "ld2420"), (10, 700, 70, "ld2420")]
        assert len(tr) == 2 and all(e["cat"] == "states" and e["device"] == DEV for e in tr)      # none per distance reading
    finally:
        if hist._conn_w["c"]:
            hist._conn_w["c"].close()
        hist._conn_w["c"] = old


def test_trig_log_off_then_on_writes_nothing_old(rig):
    rig.setup("ld2420")
    assert rig.patch("/api/radar/settings", headers=HOUSE, json={"trig_log": 0}).json()["trig_log"] == 0
    blip(rig, 300)
    later(40)
    assert rows(rig) == [] and items()[0]["logged"] is True
    assert rig.patch("/api/radar/settings", headers=HOUSE, json={"trig_log": 1}).json()["trig_log"] == 1
    later(40)
    assert rows(rig) == []                                          # the old ON is not written later
    blip(rig, 300)
    assert len(rows(rig)) == 1 and rows(rig)[0]["gate"] == 4


@pytest.mark.parametrize("n_on, n_set, want_items, want_total", [(0, 10, 0, 0), (3, 10, 3, 3), (5, 3, 3, 5)])
def test_card_empty_few_over_n(rig, n_on, n_set, want_items, want_total):
    rig.setup("ld2420")
    rig.patch("/api/radar/settings", headers=HOUSE, json={"trig_n": n_set})
    for k in range(n_on):
        blip(rig, 100 + 100 * k)
    v = card()
    assert (len(v["items"]), v["total"]) == (want_items, want_total)
    assert [x["cm"] for x in v["items"]] == [100 + 100 * k for k in range(n_on)][::-1][:want_items]     # newest first
    if not n_on:
        assert v["blips"] == []
    api = rig.get(f"/api/radar/{DEV}/live", headers=HOUSE).json()
    assert api["triggers"]["total"] == want_total and api["gate_cm"] == 70


def test_blips_ignore_old_normal_and_cut_ones(rig):
    rig.setup("ld2420")
    blip(rig, 300)                                                  # gate 4, 5 s: a blip, but 25 h old below
    later(25 * 3600)
    blip(rig, 300)                                                  # gate 4: counted
    blip(rig, 800)                                                  # gate 11: counted
    say(D, "300")
    say(P, "ON")
    later(60)
    say(P, "OFF")                                                   # 60 s: normal
    say(P, "ON")
    trig.load()                                                     # cut by a restart
    say(P, "OFF", retain=True)
    assert card()["blips"] == [{"gate": 4, "count": 1}, {"gate": 11, "count": 1}]
    assert card()["total"] == 5


def test_trigger_settings_clamped(rig):
    for body, want in (({"trig_n": 0}, ("trig_n", 1)), ({"trig_n": 99}, ("trig_n", 50)), ({"trig_blip_s": 0}, ("trig_blip_s", 1)),
                       ({"trig_blip_s": 500}, ("trig_blip_s", 120)), ({"trig_window_s": 20}, ("trig_window_s", 10)),
                       ({"trig_log": 5}, ("trig_log", 1))):
        assert rig.patch("/api/radar/settings", headers=HOUSE, json=body).json()[want[0]] == want[1]


def test_observer_never_changes_values_or_reads_settings_per_frame(rig, monkeypatch):
    rig.setup("ld2420")
    vals = {"presence": True, "moving_distance": 700.0}
    assert trig.observe(DEV, vals, False) is None and vals == {"presence": True, "moving_distance": 700.0}
    assert core._filter_values(DEV, {"presence": True, "moving_distance": 700.0}, False) == {"presence": True, "moving_distance": 700.0}
    calls = []
    monkeypatch.setattr(trig, "SETTINGS", lambda: calls.append(1) or dict(trig.DEFAULTS))
    trig.drop_cfg()
    trig._ring.clear()
    say(P, "OFF")
    say(P, "ON")
    n = len(calls)
    for k in range(20):
        say(D, str(300 + k))
    assert len(calls) == n and n <= 2
    monkeypatch.setattr(trig, "_info", lambda d: (_ for _ in ()).throw(RuntimeError("boom")))
    assert trig.observe(DEV, {"presence": True}, False) is None       # logged, not raised


def test_forget_drops_device(rig):
    rig.setup("ld2420")
    blip(rig, 300)
    assert DEV in trig._ring
    trig.forget({})
    assert DEV in trig._ring
    trig.forget({"id": DEV})
    assert DEV not in trig._ring and DEV not in trig._info_c
    assert DEV not in trig._path().read_text()


def test_a_device_without_presence_is_ignored_and_an_unknown_one_has_an_empty_card(rig):
    assert trig.observe("nobody", {"presence": True}, False) is None and "nobody" not in trig._ring
    v = trig.view("nobody", Clock.t)
    assert v["items"] == [] and v["blips"] == [] and v["total"] == 0 and v["distance"] is False
