"""zigbee: a device that stops answering. Asks and logged set/get failures mark it offline (no_reply), one owner
notice after the threshold and one on its return, Open for pairing (permit_join for the window, closed after), the
rate-limited self-heal window for a router, the settings and the screens. MQTT frames as fixtures, a fake clock, a
fake broker client that records: no broker, no device, no real permit_join."""
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import threading
import types

import pytest

import app as core
from tools.webpage import plugin_ui_js
from tools.webpage import page as _dashboard_page

me = sys.modules["yashome_plugins.zigbee"]
ROOT = pathlib.Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "plugins" / "transports" / "zigbee"
T0 = 1_800_000_000.0
SWITCH = {"type": "switch", "features": [{"type": "binary", "property": "state", "access": 7}]}
ACTION = {"type": "enum", "property": "action", "values": ["single"]}
BATTERY = {"type": "numeric", "property": "battery", "access": 1}
IDS = ("AC light", "Relay", "Btn", "Plug")
HOUSE = {"Authorization": "Bearer " + os.environ.get("DASHBOARD_TOKEN", "")}
STEPS = "Hold the plug's button about 5 s until it blinks fast, then press Open for pairing"


def z(name, typ="Router", exposes=(SWITCH,)):
    return {"friendly_name": name, "ieee_address": "0x" + name.encode().hex()[:16].ljust(16, "0"), "type": typ,
            "definition": {"model": "TS011F", "exposes": list(exposes)}}


def _clean():
    for k in IDS:
        for d in (core._status_cache, me._seen, me._asked, me._gone, me._gone_dev):
            d.pop(k, None)
    me._reach.clear()
    me._heals.clear()
    me._heal.update(until=0.0, last=0.0, open=False, why="", **{"for": []})


@pytest.fixture
def zb(monkeypatch, tmp_path):
    ns = types.SimpleNamespace(sent=[], notices=[], timers=[], conn={"up": True, "rc": 0}, clk={"t": T0, "m": 100000.0})

    def pub(t, p=None, **k):
        ns.sent.append((t, p))
        return types.SimpleNamespace(rc=ns.conn["rc"])
    cli = types.SimpleNamespace(publish=pub, is_connected=lambda: ns.conn["up"])
    monkeypatch.setattr(core, "_mqtt_client", cli)
    monkeypatch.setattr(core, "_mqtt_pub", lambda c, t, p=None, **k: ns.sent.append((t, p)))
    monkeypatch.setattr(me, "time", types.SimpleNamespace(time=lambda: ns.clk["t"], monotonic=lambda: ns.clk["m"], sleep=lambda s: None))
    monkeypatch.setattr(me, "_bridge_online", True)
    monkeypatch.setattr(me, "_bridge_since", T0 - 3600)
    monkeypatch.setattr(me, "_loaded", True)
    monkeypatch.setattr(me, "REACH_PATH", tmp_path / "reach.json")
    monkeypatch.setattr(me, "_reach_saved", None)
    monkeypatch.setattr(me, "_bridge_told", False)
    monkeypatch.setattr(me, "_restart_close", False)
    monkeypatch.setattr(me, "_timer", lambda s, fn: ns.timers.append((s, fn)))
    monkeypatch.setattr(me, "_bridge_info", {})
    monkeypatch.setattr(me, "_pairing", {"active": False, "until": 0.0})
    monkeypatch.setitem(me._cfg, "reach", dict(me.REACH_DEFAULTS))
    monkeypatch.setattr(core, "get_rooms", lambda: [{"id": "salon", "name": "Salon", "devices": ["AC light", "Btn", "Plug"]}])
    _clean()
    core.OWNER_NOTICE.append(ns.notices.append)
    me.sync_devices([z("AC light"), z("Relay"), z("Btn", "EndDevice", (ACTION, BATTERY))])
    for k in ("AC light", "Relay"):
        frame(k, {"state": "ON"})
    ns.sent.clear()
    yield ns
    core.OWNER_NOTICE.remove(ns.notices.append)
    me.sync_devices([])
    _clean()


def frame(name, d, retain=False):
    me.on_message(["zigbee2mqtt", name], json.dumps(d).encode(), retain)


def avail(name, word, retain=False):
    me.on_message(["zigbee2mqtt", name, "availability"], json.dumps({"state": word}).encode(), retain)


def bridge(word):
    me.on_message(["zigbee2mqtt", "bridge", "state"], json.dumps({"state": word}).encode(), False)


def logline(msg):
    me.on_message(["zigbee2mqtt", "bridge", "logging"], json.dumps({"level": "error", "message": msg}).encode(), False)


def at(ns, t):
    ns.clk["t"] = t
    me._reach_tick()


def joins(ns):
    return [json.loads(p) for t, p in ns.sent if t == "zigbee2mqtt/bridge/request/permit_join"]


def st(name):
    return core._status_cache.get(name) or {}


def mark_down(ns, name="AC light"):
    """Two unanswered gets: the router is marked not answering."""
    for _ in range(2):
        me.ask(name)
        at(ns, ns.clk["t"] + me.ASK_ANSWER_S + 1)
    assert me._reach[name]["down"], me._reach
    return me._reach[name]["down"]


def client():
    from fastapi.testclient import TestClient
    return TestClient(core.app)


# ---- detection ----
def test_two_unanswered_gets_mark_a_router_not_answering(zb):
    assert me.ask("AC light")
    at(zb, T0 + 31)
    assert me._reach["AC light"]["fails"] == 1 and st("AC light")["online"] is True
    me.ask("AC light")
    at(zb, T0 + 62)
    s = st("AC light")
    assert s["online"] is False and s["no_reply"] is True and s["availability"] == "offline"
    assert s.get("offline_since") and "waiting" not in s and "stale" not in s
    core._liveness_tick(T0 + 4000)
    assert st("AC light")["online"] is False and st("AC light")["no_reply"]
    r = client().post("/api/devices/AC%20light/control", json={"code": "state", "value": True}, headers=HOUSE)
    assert r.status_code == 409 and not [t for t, _ in zb.sent if t.endswith("/set")]


def test_the_threshold_is_the_setting(zb, monkeypatch):
    monkeypatch.setitem(me._cfg["reach"], "fails", 3)
    for i in range(2):
        me.ask("AC light")
        at(zb, T0 + 31 * (i + 1))
    assert st("AC light")["online"] is True and not me._reach["AC light"]["down"]
    me.ask("AC light")
    at(zb, T0 + 100)
    assert st("AC light")["online"] is False


def test_a_logged_delivery_failure_counts_once_per_get(zb, monkeypatch):
    me.ask("AC light")
    logline("Publish 'get' 'state' to 'AC light' failed: 'Error: ZCL command failed (Delivery failed for '1234')'")
    assert me._reach["AC light"]["fails"] == 1 and me._reach["AC light"]["ask"] is None
    at(zb, T0 + 40)
    assert me._reach["AC light"]["fails"] == 1                           # the ask it closed counts no more
    logline("Publish 'get' 'state' to 'AC light' failed: no ask of ours")
    assert me._reach["AC light"]["fails"] == 1
    logline("Publish 'set' 'state' to 'AC light' failed: 'Error: Delivery failed'")
    assert me._reach["AC light"]["down"] and st("AC light")["no_reply"]
    loads = []
    monkeypatch.setattr(me, "json", types.SimpleNamespace(loads=lambda s: loads.append(s) or {}, dumps=json.dumps))
    me.on_message(["zigbee2mqtt", "bridge", "logging"], b'{"level":"info","message":"MQTT publish: topic x"}', False)
    assert loads == []
    logline("Publish 'set' 'state' to 'Unknown thing' failed")             # not one of ours: nothing
    assert "Unknown thing" not in me._reach


def test_a_live_frame_or_availability_brings_it_back(zb):
    mark_down(zb)
    frame("AC light", {"state": "OFF"})
    s = st("AC light")
    assert s["online"] is True and "no_reply" not in s and "AC light" not in me._reach
    mark_down(zb)
    frame("AC light", {"linkquality": 60})                               # no control value: the mark still goes
    assert st("AC light")["online"] is True and "no_reply" not in st("AC light")
    mark_down(zb)
    frame("AC light", {"state": "ON"}, retain=True)                     # a retained copy is old news
    assert st("AC light")["online"] is False and st("AC light")["no_reply"] and me._reach["AC light"]["down"]
    avail("AC light", "online", retain=True)                            # so is a retained availability
    assert st("AC light")["online"] is False and st("AC light")["no_reply"] and me._reach["AC light"]["down"]
    avail("AC light", "online")
    assert st("AC light")["online"] is True and "no_reply" not in st("AC light") and "AC light" not in me._reach
    avail("AC light", "offline")                                        # zigbee2mqtt's own word: its mark
    assert me._reach["AC light"]["by"] == "z2m" and st("AC light")["online"] is False
    avail("AC light", "online", retain=True)
    assert "AC light" not in me._reach and "no_reply" not in st("AC light")


def test_failures_while_the_bridge_is_offline_do_not_count(zb):
    me.ask("AC light")
    bridge("offline")
    at(zb, T0 + 40)
    assert me._reach.get("AC light", {}).get("fails", 0) == 0
    me.ask("AC light")
    at(zb, T0 + 80)
    assert me._reach.get("AC light", {}).get("fails", 0) == 0
    bridge("online")
    mark_down(zb)
    bridge("offline")
    bridge("online")                                                     # the bridge back: our mark stays
    assert st("AC light")["online"] is False and st("AC light")["no_reply"]


def test_silent_router_is_asked_and_marked_fast(zb):
    cli = core._mqtt_client
    me._seen.pop("AC light", None)
    me._seen.pop("Relay", None)
    assert me.get_all(cli) == 2
    me._reach.pop("Relay")                                               # Relay: an answering device's ask
    at(zb, T0 + 31)
    assert me._reach["AC light"]["fails"] == 1
    gets = lambda: [t for t, _ in zb.sent if t.endswith("/get")]        # noqa: E731
    n = len(gets())
    zb.clk["m"] += me.DOWN_ASK_S - 1
    assert me.get_all(cli) == 0 and len(gets()) == n
    zb.clk["m"] += 1
    assert me.get_all(cli) == 1 and gets()[-1] == "zigbee2mqtt/AC light/get"
    zb.clk["m"] += me.GET_BACKOFF_SEC - me.DOWN_ASK_S - 1
    assert "zigbee2mqtt/Relay/get" not in gets()[n:]
    zb.clk["m"] += me.DOWN_ASK_S + 1
    me.get_all(cli)
    assert "zigbee2mqtt/Relay/get" in gets()[n:]


def test_device_announce_asks_it(zb):
    mark_down(zb)
    zb.sent.clear()
    me.on_message(["zigbee2mqtt", "bridge", "event"],
                  json.dumps({"type": "device_announce", "data": {"friendly_name": "AC light", "ieee_address": "0x1"}}).encode(), False)
    assert [t for t, _ in zb.sent] == ["zigbee2mqtt/AC light/get"]
    frame("AC light", {"state": "ON"})
    assert st("AC light")["online"] is True


def test_concurrent_frames_and_tick_are_safe(zb):
    names = [f"zr{i}" for i in range(50)]
    me.sync_devices([z("AC light"), z("Relay"), z("Btn", "EndDevice", (ACTION, BATTERY))] + [z(n) for n in names])
    errors = []

    def frames(part):
        try:
            for _ in range(5):
                for n in part:
                    me.ask(n)
                    frame(n, {"state": "ON"})
        except Exception as e:                                           # noqa: BLE001
            errors.append(e)

    def ticks():
        try:
            for i in range(20):
                me._reach_tick(T0 + i)
        except Exception as e:                                           # noqa: BLE001
            errors.append(e)
    th = [threading.Thread(target=frames, args=(names[i::4],)) for i in range(4)] + [threading.Thread(target=ticks)]
    for t in th:
        t.start()
    for t in th:
        t.join(30)
    assert not errors and not [n for n in names if (me._reach.get(n) or {}).get("down")]
    for n in names:
        core._status_cache.pop(n, None)
    mark_down(zb)
    with me._reach_lock:
        fx = []
        w = me._heal_open(zb.clk["t"], ["AC light"], "heal", fx)
    zb.clk["t"] += w
    th = [threading.Thread(target=me._heal_close_due), threading.Thread(target=me._reach_tick)]
    for t in th:
        t.start()
    for t in th:
        t.join(10)
    assert joins(zb) == [{"time": 0}]


# ---- report ----
def test_one_notice_after_the_threshold_with_room_and_steps_and_one_on_recovery(zb, monkeypatch):
    monkeypatch.setitem(me._cfg["reach"], "heal", False)
    t = mark_down(zb)
    at(zb, t + 14 * 60)
    assert zb.notices == []
    at(zb, t + 15 * 60)
    assert len(zb.notices) == 1
    n = zb.notices[0]
    assert n["key"] == "zigbee." + core.DEVICES["AC light"]["ieee"] and n["text"] == me.ZB_LOST_ROUTER
    assert n["args"] == ["AC light", "Salon", "15"]
    assert STEPS in n["text"] and "Not answering" in n["text"]
    assert "Power-cycle" not in n["text"] and "automatically" not in n["text"]
    at(zb, t + 16 * 60)
    at(zb, t + 60 * 60)
    assert len(zb.notices) == 1
    frame("AC light", {"state": "ON"})
    assert len(zb.notices) == 2 and zb.notices[1]["text"] == me.ZB_BACK and zb.notices[1]["args"] == ["AC light", "Salon"]
    assert zb.notices[1]["key"] == n["key"]
    t = mark_down(zb, "Relay")                                          # in no room
    at(zb, t + 15 * 60)
    assert zb.notices[-1]["args"] == ["Relay", "-", "15"]


def test_no_device_notice_while_the_bridge_is_offline_one_bridge_notice(zb, monkeypatch):
    monkeypatch.setitem(me._cfg["reach"], "heal", False)
    mark_down(zb)
    mark_down(zb, "Relay")
    bridge("offline")
    t = zb.clk["t"]
    for m in range(1, 21):
        at(zb, t + m * 60)
    assert [n["key"] for n in zb.notices] == ["zigbee.bridge"] and zb.notices[0]["text"] == me.ZB_BRIDGE_LOST
    assert zb.notices[0]["args"] == ["15"]
    bridge("online")
    back = zb.clk["t"]
    at(zb, back + 60)
    assert [n["text"] for n in zb.notices] == [me.ZB_BRIDGE_LOST, me.ZB_BRIDGE_BACK]
    at(zb, back + 14 * 60)
    assert len(zb.notices) == 2                                         # the devices count from the bridge's return
    at(zb, back + 15 * 60)
    assert sorted(n["args"][0] for n in zb.notices[2:]) == ["AC light", "Relay"]


def test_flapping_does_not_spam(zb):
    t = T0
    for _ in range(12):                                                 # down and back every 5 min for an hour
        zb.clk["t"] = t
        mark_down(zb)
        for m in range(1, 5):
            at(zb, t + m * 60)
        frame("AC light", {"state": "ON"})
        t += 5 * 60
    assert zb.notices == []
    for i in range(20):                                                 # the bridge every 3 min
        zb.clk["t"] = t + i * 180
        bridge("offline" if i % 2 == 0 else "online")
        at(zb, t + i * 180 + 60)
        at(zb, t + i * 180 + 120)
    assert zb.notices == []


def test_battery_end_device_reported_never_healed(zb):
    avail("Btn", "offline")
    t = zb.clk["t"]
    assert me._reach["Btn"]["by"] == "z2m"
    for m in range(1, 61):
        at(zb, t + m * 60)
    assert [n["text"] for n in zb.notices] == [me.ZB_LOST_END]
    assert zb.notices[0]["args"] == ["Btn", "Salon", "15"]
    assert joins(zb) == []
    assert not me.ask("Btn")                                            # a battery device is never asked


def test_notify_off_sends_nothing(zb, monkeypatch):
    monkeypatch.setitem(me._cfg["reach"], "notify", False)
    t = mark_down(zb)
    bridge("offline")
    for m in range(1, 40):
        at(zb, t + m * 60)
    assert zb.notices == []


def test_told_survives_a_restart(zb, monkeypatch):
    monkeypatch.setitem(me._cfg["reach"], "heal", False)
    t = mark_down(zb)
    at(zb, t + 15 * 60)
    assert len(zb.notices) == 1
    me._reach.clear()
    me._load_reach()
    assert me._reach["AC light"]["told"] is True and me._reach["AC light"]["down"] == t
    at(zb, t + 30 * 60)
    assert len(zb.notices) == 1
    frame("AC light", {"state": "ON"})
    assert zb.notices[-1]["text"] == me.ZB_BACK


# ---- heal (secondary) ----
def test_heal_opens_once_closes_after_the_window_and_respects_the_interval(zb):
    t = mark_down(zb)
    at(zb, t + 9 * 60)
    assert joins(zb) == []
    at(zb, t + 10 * 60)
    assert joins(zb) == [{"time": 180}] and zb.timers[-1][0] == 180
    assert me._heal["open"] and me._heals[-1]["why"] == "heal" and me._heals[-1]["for"] == ["AC light"]
    at(zb, t + 10 * 60 + 179)
    assert joins(zb) == [{"time": 180}]
    at(zb, t + 10 * 60 + 180)
    assert joins(zb) == [{"time": 180}, {"time": 0}] and not me._heal["open"]
    for m in range(11, 40):
        at(zb, t + m * 60)
    assert joins(zb) == [{"time": 180}, {"time": 0}]
    at(zb, t + 40 * 60)
    assert joins(zb) == [{"time": 180}, {"time": 0}, {"time": 180}]


def test_two_devices_share_one_window(zb):
    t = mark_down(zb)
    mark_down(zb, "Relay")
    at(zb, zb.clk["t"] + 10 * 60)
    assert joins(zb) == [{"time": 180}] and sorted(me._heal["for"]) == ["AC light", "Relay"]
    assert len(me._heals) == 1 and t


def test_heal_disabled_bridge_offline_or_broker_down_never_opens(zb, monkeypatch):
    t = mark_down(zb)
    monkeypatch.setitem(me._cfg["reach"], "heal", False)
    for m in range(1, 40):
        at(zb, t + m * 60)
    assert joins(zb) == []
    monkeypatch.setitem(me._cfg["reach"], "heal", True)
    me._bridge_online = False
    at(zb, t + 41 * 60)
    me._bridge_online = True
    zb.conn["up"] = False
    at(zb, t + 42 * 60)
    assert joins(zb) == []
    zb.conn["up"] = True
    at(zb, t + 43 * 60)
    assert joins(zb) == [{"time": 180}]
    zb.conn["up"] = False                                               # the broker gone at the close: nothing sent
    at(zb, t + 43 * 60 + 180)
    assert joins(zb) == [{"time": 180}] and not me._heal["open"] and me._heals[-1]["closed"]


def test_never_touches_a_window_the_human_opened(zb, monkeypatch):
    t = mark_down(zb)
    me._pairing.update(active=True, until=t + 3600)                      # (a) Add Zigbee is listening
    at(zb, t + 10 * 60)
    assert joins(zb) == []
    me._pairing.update(active=False)
    me._bridge_info["permit_join"] = True                               # (b) open, not by us
    at(zb, t + 11 * 60)
    assert joins(zb) == []
    me._bridge_info["permit_join"] = False
    at(zb, t + 12 * 60)
    assert joins(zb) == [{"time": 180}]
    me._pairing.update(active=True, until=t + 12 * 60 + 254)            # (c) pair_start during ours
    at(zb, t + 12 * 60 + 180)
    assert joins(zb) == [{"time": 180}] and not me._heal["open"]
    me._pairing.update(active=False)
    me._heal["last"] = 0.0
    zb.sent.clear()
    at(zb, t + 20 * 60)
    until = me._heal["until"]
    me._bridge_info["permit_join_end"] = (until + 120) * 1000           # (d) extended in zigbee2mqtt's page
    at(zb, until)
    assert joins(zb) == [{"time": 180}]
    me._heal["last"] = 0.0
    zb.sent.clear()
    at(zb, t + 30 * 60)
    until = me._heal["until"]
    me._bridge_info["permit_join"] = True
    me._bridge_info["permit_join_end"] = until * 1000                   # (e) our own end, in ms: closed
    at(zb, until)
    assert joins(zb) == [{"time": 180}, {"time": 0}]


def test_card_and_heal_share_one_window(zb, monkeypatch):
    t = mark_down(zb)
    mark_down(zb, "Relay")
    zb.clk["t"] = t + 9 * 60 + 30                                       # pressed just before heal is due
    c = client()
    r = c.post("/api/zigbee/reach/pair", json={"id": "AC light"}, headers=HOUSE).json()
    assert joins(zb) == [{"time": 180}] and r["by"] == "house"
    at(zb, t + 10 * 60 + 60)                                            # (f) heal is due, a card window is open: nothing
    assert joins(zb) == [{"time": 180}]
    me._pairing.update(active=True, until=zb.clk["t"] + 254)            # pair_start during it: no close of ours
    at(zb, me._heal["until"])
    assert joins(zb) == [{"time": 180}]
    me._pairing.update(active=False)
    for m in range(1, 30):                                              # the card window set `last`: no heal before every_min
        at(zb, t + 10 * 60 + m * 60)
    assert joins(zb) == [{"time": 180}]
    me._heal["last"] = 0.0
    at(zb, zb.clk["t"] + 60)
    assert joins(zb) == [{"time": 180}, {"time": 180}] and me._heal["why"] == "heal"
    until = me._heal["until"]
    r = c.post("/api/zigbee/reach/pair", json={"id": "Relay"}, headers=HOUSE).json()   # a heal window: the card publishes nothing
    assert joins(zb) == [{"time": 180}, {"time": 180}] and r["until"] == until and r["by"] == "house"


def test_window_ends_with_no_device_is_logged(zb):
    t = mark_down(zb)
    at(zb, t + 10 * 60)
    me.on_message(["zigbee2mqtt", "bridge", "event"],
                  json.dumps({"type": "device_joined", "data": {"friendly_name": "0xabc", "ieee_address": "0x00000000000abcde"}}).encode(), False)
    me.on_message(["zigbee2mqtt", "bridge", "event"],                   # a device of the house rejoining: not new
                  json.dumps({"type": "device_joined", "data": {"friendly_name": "Relay", "ieee_address": core.DEVICES["Relay"]["ieee"]}}).encode(), False)
    at(zb, t + 10 * 60 + 180)
    h = me._heals[-1]
    assert h["missing"] == ["AC light"] and h["back"] == [] and h["joined"] == ["0x00000000000abcde"] and h["end"] == "window"
    v = client().get("/api/zigbee/reach", headers=HOUSE).json()
    assert v["heals"][0]["missing"] == ["AC light"]


def test_device_back_after_a_window(zb, monkeypatch):
    monkeypatch.setitem(core._bindings, "Btn", {"action": {"single": {"target": "AC light", "code": "state", "action": "toggle"}}})
    monkeypatch.setitem(core._autos, "AC light/state", {"inching_min": 5})
    rules = lambda: client().get("/api/devices/AC%20light/rules", headers=HOUSE).json()
    rules_before = rules()
    assert {r["id"] for r in rules_before} >= {"b|Btn|action|single", "a|AC light/state|inch"}, rules_before
    before = dict(core.DEVICES["AC light"])
    t = mark_down(zb)
    at(zb, t + 10 * 60)
    frame("AC light", {"state": "ON"})
    at(zb, t + 10 * 60 + 180)
    h = me._heals[-1]
    assert h["back"] == ["AC light"] and h["missing"] == []
    d = core.DEVICES["AC light"]
    assert (d["id"], d["name"], d["ieee"]) == (before["id"], before["name"], before["ieee"]) and me._room_name("AC light") == "Salon"
    assert st("AC light")["online"] is True
    assert core._bindings["Btn"] == {"action": {"single": {"target": "AC light", "code": "state", "action": "toggle"}}}
    assert core._autos["AC light/state"] == {"inching_min": 5} and rules() == rules_before


@pytest.mark.parametrize("why", ["heal", "card"])
def test_restart_with_a_window_open_closes_it(zb, why):
    mark_down(zb)
    with me._reach_lock:
        me._heal_open(zb.clk["t"], ["AC light"], why, [])
    me._save_reach()
    last = me._heal["last"]
    me._heal.update(open=False, last=0.0)                               # home stops; the next start reads the file
    me._load_reach()
    assert me._restart_close and me._heal["open"] and me._heal["last"] == last
    me._loaded = False                                                  # before the device list: still closed
    at(zb, zb.clk["t"] + 60)
    assert joins(zb) == [{"time": 0}] and not me._heal["open"] and not me._restart_close
    assert me._heals[-1]["end"] == "restart" and me._heal["last"] == last


def test_rename_moves_reach_and_heal_records(zb):
    mark_down(zb)
    with me._reach_lock:
        me._heal_open(zb.clk["t"], ["AC light"], "heal", [])
    me.on_rename("AC light", "Plug")
    assert "Plug" in me._reach and "AC light" not in me._reach
    assert me._heal["for"] == ["Plug"] and me._heals[-1]["for"] == ["Plug"]


def test_answering_devices_unchanged(zb):
    cli = core._mqtt_client
    me._seen.pop("Relay", None)
    me.get_all(cli)
    frame("Relay", {"state": "ON"})
    at(zb, T0 + 120)
    assert "Relay" not in me._reach and st("Relay")["online"] is True and "no_reply" not in st("Relay")
    zb.clk["m"] += me.GET_SKIP_SEC - 1
    zb.sent.clear()
    me.get_all(cli)
    assert "zigbee2mqtt/Relay/get" not in [t for t, _ in zb.sent]       # it reported: GET_SKIP_SEC as before
    assert core.DEVICES["Relay"]["_z2m_router"] is True and core.DEVICES["Btn"]["_z2m_router"] is False
    subs = [t for t in core.MQTT_SUBSCRIPTIONS if t.startswith("zigbee2mqtt/")]
    assert "zigbee2mqtt/bridge/logging" in subs and subs.index("zigbee2mqtt/bridge/devices") < subs.index("zigbee2mqtt/+")


# ---- settings ----
def test_reach_settings_defaults_bounds_and_put(zb, monkeypatch):
    assert me.REACH_DEFAULTS == {"fails": 2, "notify": True, "notify_min": 15, "heal": True, "heal_min": 10,
                                 "window_s": 180, "every_min": 30}
    assert me.REACH_BOUNDS["window_s"] == (30, 254)
    c = client()
    assert c.get("/api/zigbee/reach").status_code in (401, 403)
    v = c.get("/api/zigbee/reach", headers=HOUSE).json()
    assert v["settings"] == me.REACH_DEFAULTS and v["defaults"] == me.REACH_DEFAULTS and v["bounds"]["fails"] == [1, 10]
    assert c.put("/api/zigbee/reach", json={"window_s": 255}, headers=HOUSE).status_code == 422
    assert c.put("/api/zigbee/reach", json={"every_min": 4}, headers=HOUSE).status_code == 422
    r = c.put("/api/zigbee/reach", json={"notify_min": 20, "heal": False}, headers=HOUSE)
    assert r.status_code == 200 and r.json()["settings"]["notify_min"] == 20 and r.json()["settings"]["heal"] is False
    saved = json.loads((core.plugin_data("zigbee") / "settings.json").read_text(encoding="utf-8"))
    assert saved["zigbee"]["reach"]["notify_min"] == 20 and saved["zigbee"]["reach"]["heal"] is False
    assert core._SECTION_FILE["zigbee"] == "zigbee"
    monkeypatch.setitem(core._cfg, "zigbee", {"reach": {"fails": 99, "notify": "yes", "window_s": 60, "heal_min": True}})
    me._load_cfg()
    assert me._cfg["reach"] == {**me.REACH_DEFAULTS, "window_s": 60}
    monkeypatch.setitem(core._cfg, "zigbee", {"reach": dict(me.REACH_DEFAULTS)})
    me._load_cfg()
    c.put("/api/zigbee/reach", json=me.REACH_DEFAULTS, headers=HOUSE)
    ex = json.loads((PLUGIN / "setup" / "settings.example.json").read_text(encoding="utf-8"))
    assert ex == {"zigbee": {"reach": me.REACH_DEFAULTS}}


# ---- Open for pairing ----
@pytest.mark.parametrize("name", ["AC light", "Btn"])
def test_open_for_pairing_on_the_card_opens_once_counts_down_and_closes(zb, monkeypatch, name):
    if name == "Btn":
        avail("Btn", "offline")
    else:
        mark_down(zb)
    monkeypatch.setitem(me._cfg["reach"], "heal", False)
    c, t = client(), zb.clk["t"]
    r = c.post("/api/zigbee/reach/pair", json={"id": name}, headers=HOUSE)
    assert r.status_code == 200 and r.json()["remaining"] == 180 and r.json()["by"] == "house"
    assert joins(zb) == [{"time": 180}] and zb.timers[-1][0] == 180
    r2 = c.post("/api/zigbee/reach/pair", json={"id": name}, headers=HOUSE).json()
    assert joins(zb) == [{"time": 180}] and r2["until"] == r.json()["until"]
    zb.clk["t"] = t + 60
    h = c.get("/api/zigbee/reach", headers=HOUSE).json()["heal"]
    assert h["open"] is True and h["remaining"] == 120 and h["why"] == "card"
    at(zb, t + 180)
    assert joins(zb) == [{"time": 180}, {"time": 0}]
    zb.timers[-1][1]()                                                  # the timer after the tick: nothing more
    assert joins(zb) == [{"time": 180}, {"time": 0}]
    h = c.get("/api/zigbee/reach", headers=HOUSE).json()
    assert h["heal"]["open"] is False and h["heals"][0]["why"] == "card" and h["heals"][0]["end"] == "window"
    monkeypatch.setitem(me._cfg["reach"], "window_s", 60)
    c.post("/api/zigbee/reach/pair", json={"id": name}, headers=HOUSE)
    assert joins(zb)[-1] == {"time": 60}
    zb.clk["t"] += 60
    zb.timers[-1][1]()                                                  # the timer closes it as well
    assert joins(zb)[-1] == {"time": 0} and not me._heal["open"]


def test_open_for_pairing_refusals(zb, monkeypatch):
    import hashlib
    c = client()
    tok = "yg_zigbee-reach-test-key-0123456789abcdef"
    monkeypatch.setitem(core._guest_keys, "t", {"sha256": hashlib.sha256(tok.encode()).hexdigest(), "scope": "no_locks",
                                                 "expires": zb.clk["t"] + 10 ** 9})
    for path in ("/api/zigbee/reach", "/api/zigbee/reach/pair"):
        r = c.post(path, json={"id": "AC light"}, headers={"authorization": "Bearer " + tok}) if path.endswith("pair") \
            else c.get(path, headers={"authorization": "Bearer " + tok})
        assert r.status_code == 403, path
    pair = lambda i: c.post("/api/zigbee/reach/pair", json={"id": i}, headers=HOUSE)    # noqa: E731
    assert pair("AC light").status_code == 409 and joins(zb) == []
    assert pair("Nothing").status_code == 404
    mark_down(zb)
    me._bridge_online = False
    assert pair("AC light").status_code == 503
    me._bridge_online = True
    zb.conn["up"] = False
    assert pair("AC light").status_code == 503
    zb.conn["up"] = True
    zb.conn["rc"] = 4
    r = pair("AC light")
    assert r.status_code == 503 and r.json()["detail"] == "broker not reachable: joining not opened"
    assert not me._heal["open"] and me._heals[-1]["end"] == "failed" and me._heal["last"] == 0.0 and zb.timers == []
    zb.conn["rc"] = 0
    zb.sent.clear()
    me._bridge_info.update(permit_join=True, permit_join_end=(zb.clk["t"] + 100) * 1000)
    r = pair("AC light").json()
    assert joins(zb) == [] and r["by"] == "human" and r["remaining"] == 100
    me._bridge_info.clear()
    monkeypatch.setitem(me._cfg["reach"], "heal", False)
    assert pair("AC light").json()["by"] == "house" and joins(zb) == [{"time": 180}]


def test_every_new_text_has_a_russian_one():
    ru = json.loads((PLUGIN / "i18n.json").read_text(encoding="utf-8"))["ru"]
    js = plugin_ui_js(PLUGIN)
    keys = set(re.findall(r"\bT\('((?:[^'\\]|\\.)*)'\)", js)) | set(re.findall(r"i18n\('((?:[^'\\]|\\.)*)'", js))
    keys |= {"Hold the plug's button about 5 s until it blinks fast, then press Open for pairing.",
             "Press its button (or replace the battery) until it blinks fast, then press Open for pairing.",
             "Open for pairing", "self-heal", "by hand", "mains", "battery"}
    keys |= {me.ZB_LOST_ROUTER, me.ZB_LOST_END, me.ZB_BACK, me.ZB_BRIDGE_LOST, me.ZB_BRIDGE_BACK}
    keys |= {"zigbee2mqtt is offline: joining cannot open", "no such Zigbee device", "this device answers: nothing to pair",
             "broker not reachable: joining not opened", "MQTT bridge not connected"}
    core_words = {json.loads(k) for k in re.findall(r'^\s*("(?:[^"\\]|\\.)*")\s*:', (ROOT / "i18n.js").read_text(encoding="utf-8"), re.M)}
    keys = {re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), k.replace("\\'", "'")) for k in keys}
    assert not sorted(k for k in keys if k not in ru and k not in core_words)
    assert "not answering since" in core_words and "not answering" in core_words
    assert ru["Not answering"]                                                  # the Settings -> Zigbee tab
    assert json.loads((ROOT / "plugins" / "tools" / "map" / "i18n.json").read_text(encoding="utf-8"))["ru"]["not answering"]
    src = (PLUGIN / "__init__.py").read_text(encoding="utf-8") + js
    assert all(ord(ch) < 128 for ch in src)


# ---- the screens (node over the plug-in's ui.js, a fake DOM and a fake api) ----
UI_PRE = r"""
const ivs = [];
globalThis.setInterval = fn => { ivs.push(fn); return ivs.length; };
globalThis.clearInterval = id => { if(id) ivs[id - 1] = null; };
const second = () => ivs.forEach(f => f && f());
const flush = () => new Promise(r => setTimeout(r, 0));
const i18n = (k, ...a) => String(k).replace(/\{(\d)\}/g, (m, i) => a[+i]);
function parse(html){
  const out = [], re = /<(button|input|span|div|section|h3|select)\b([^>]*)>/g; let m;
  while((m = re.exec(html))){
    const attrs = {}, ar = /([\w-]+)(?:="([^"]*)")?/g; let a;
    while((a = ar.exec(m[2]))) attrs[a[1]] = a[2] === undefined ? '' : a[2];
    const cls = new Set((attrs.class || '').split(/\s+/).filter(Boolean)), dataset = {};
    for(const k in attrs) if(k.startsWith('data-')) dataset[k.slice(5)] = attrs[k];
    out.push({tag: m[1], attrs, id: attrs.id || '', dataset, textContent: '', disabled: false, type: attrs.type || '',
              value: attrs.value || '', checked: 'checked' in attrs, onclick: null,
              classList: {add: c => cls.add(c), contains: c => cls.has(c), s: cls}});
  }
  return out;
}
function match(el, sel){
  let m;
  if((m = /^\.([\w-]+)$/.exec(sel))) return el.classList.contains(m[1]);
  if((m = /^#([\w-]+)$/.exec(sel))) return el.id === m[1];
  if((m = /^([a-z]+)?\[data-([\w-]+)(?:="([^"]*)")?\]$/.exec(sel)))
    return (!m[1] || el.tag === m[1]) && m[2] in el.dataset && (m[3] === undefined || el.dataset[m[2]] === m[3]);
  throw new Error('selector ' + sel);
}
function mkBox(){
  return {kids: [], hidden: false, dataset: {}, _h: '',
    set innerHTML(h){ this._h = h; this.kids = parse(h); }, get innerHTML(){ return this._h; },
    querySelectorAll(sel){ return this.kids.filter(k => match(k, sel)); },
    querySelector(sel){ return this.querySelectorAll(sel)[0] || null; }};
}
const gone = new Set();
const document = {body: {contains: b => !gone.has(b)}};
const calls = [], toasts = [];
let VIEW = null, FAIL = null;
const Home = {
  escapeHtml: s => String(s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c])),
  i18n, toast: m => toasts.push(m), devices: () => [], roomOf: () => '', icon: () => '', modalId: () => null,
  api: async (path, opts) => {
    calls.push([path, (opts && opts.method) || 'GET', opts && opts.body ? JSON.parse(opts.body) : null]);
    if(FAIL) throw new Error(FAIL);
    if(path === '/api/zigbee/reach/pair') return {open: true, until: 0, remaining: 180, by: 'house'};
    return VIEW;
  },
};
const regs = [];
const HomePlugins = {register: c => regs.push(c)};
const CSS = {escape: s => s};
"""

UI_RUN = r"""
(async () => {
  const out = {};
  const cfg = regs.find(c => c.modalSections), sect = cfg.modalSections[0];
  const tab = cfg.settings[0].tabs.find(t => t.id === 'reach');
  const DOWN = {id: 'AC light', name: 'AC light', room: 'Salon', router: true, since: 1800000000, by: 'home', told: true};
  VIEW = {settings: {fails: 2, notify: true, notify_min: 15, heal: true, heal_min: 10, window_s: 180, every_min: 30},
          bounds: {fails: [1, 10], notify_min: [1, 1440], heal_min: [1, 1440], window_s: [30, 254], every_min: [5, 1440]},
          down: [DOWN, {...DOWN, id: 'Btn', name: 'Btn', router: false}], heal: {open: false, remaining: 0}, heals: []};
  const d = {id: 'AC light', transport: 'z2m'};
  out.match = [sect.match(d), sect.match({id: 'x', transport: 'mqtt'}), sect.match({id: 't', transport: 'thread'})];
  // the device window of a router not answering
  const box = mkBox(); box.innerHTML = sect.html(d); sect.wire(box, d);
  out.hidden0 = box.hidden;
  sect.update(box, d, {online: false}); await flush();
  out.shown = !box.hidden;
  out.steps = box.querySelector('.zr-steps').textContent;
  const n0 = calls.length;
  sect.update(box, d, {online: false, values: {x: 1}}); await flush();
  out.no_refetch = calls.length === n0;
  const btn = box.querySelector('.zr-pair');
  let stopped = false;
  btn.onclick({stopPropagation(){ stopped = true; }}); await flush();
  out.posts = calls.filter(c => c[0] === '/api/zigbee/reach/pair').map(c => [c[1], c[2]]);
  out.stopped = stopped;
  out.left = [box.querySelector('.zr-left').textContent];
  second(); out.left.push(box.querySelector('.zr-left').textContent);
  out.disabled = [btn.disabled, btn.textContent];
  for(let i = 0; i < 179; i++) second();
  await flush();
  out.left.push(box.querySelector('.zr-left').textContent);
  out.enabled = [btn.disabled, btn.textContent];
  // a battery device: its own steps
  const b2 = mkBox(), db = {id: 'Btn', transport: 'z2m'}; b2.innerHTML = sect.html(db); sect.wire(b2, db);
  sect.update(b2, db, {online: false}); await flush();
  out.steps_end = b2.querySelector('.zr-steps').textContent;
  // a device that answers, and a guest
  const b3 = mkBox(), da = {id: 'Relay', transport: 'z2m'}; b3.innerHTML = sect.html(da); sect.wire(b3, da);
  sect.update(b3, da, {online: true}); await flush();
  out.answering_hidden = b3.hidden;
  FAIL = '403 forbidden';
  const b4 = mkBox(); b4.innerHTML = sect.html(d); sect.wire(b4, d); sect.update(b4, d, {online: false}); await flush();
  out.guest_hidden = b4.hidden;
  FAIL = null;
  // Settings -> Zigbee -> Not answering
  const page = mkBox(); await tab.render(page);
  const pairs = page.querySelectorAll('[data-zr="pair"]');
  out.page_pairs = pairs.map(p => p.dataset.id);
  calls.length = 0;
  pairs[1].onclick({stopPropagation(){}}); await flush();
  out.page_post = calls.filter(c => c[0] === '/api/zigbee/reach/pair').map(c => c[2]);
  out.page_left = page.querySelector('.zr-left').textContent;
  out.page_disabled = page.querySelectorAll('[data-zr="pair"]').map(p => p.disabled);
  page.querySelector('[data-zr="fails"]').value = '3';
  page.querySelector('[data-zr="heal"]').checked = false;
  calls.length = 0;
  await page.querySelector('[data-zr="save"]').onclick(); await flush();
  out.put = calls.filter(c => c[1] === 'PUT').map(c => c[2]);
  out.inputs = page.querySelectorAll('input[data-zr]').map(i => i.dataset.zr);
  console.log(JSON.stringify(out));
})();
"""


def _node():
    node = shutil.which("node")
    if not node:
        print("SKIPPED: no node - the zigbee reach screens were not run")
    return node


def test_reach_ui_by_node():
    node = _node()
    if not node:
        pytest.skip("no node")
    r = subprocess.run([node, "-"], input=UI_PRE + plugin_ui_js(PLUGIN) + UI_RUN, capture_output=True, text=True, timeout=40)
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout.strip().splitlines()[-1])
    assert o["match"] == [True, False, False]
    assert o["hidden0"] is True and o["shown"] is True and o["no_refetch"] is True
    assert o["steps"] == "Hold the plug's button about 5 s until it blinks fast, then press Open for pairing."
    assert o["posts"] == [["POST", {"id": "AC light"}]] and o["stopped"] is True
    assert o["left"] == ["Joining open: 3:00", "Joining open: 2:59", "Joining closed"]
    assert o["disabled"] == [True, "Joining is open"] and o["enabled"] == [False, "Open for pairing"]
    assert o["steps_end"].startswith("Press its button (or replace the battery)")
    assert o["answering_hidden"] is True and o["guest_hidden"] is True
    assert o["page_pairs"] == ["AC light", "Btn"] and o["page_post"] == [{"id": "Btn"}]
    assert o["page_left"] == "Joining open: 3:00" and o["page_disabled"] == [True, True]
    assert o["inputs"] == ["fails", "notify", "notify_min", "heal", "heal_min", "window_s", "every_min"]
    assert o["put"] == [{"fails": 3, "notify": True, "notify_min": 15, "heal": False, "heal_min": 10, "window_s": 180, "every_min": 30}]


def test_card_word_by_node():
    node = _node()
    if not node:
        pytest.skip("no node")
    page = _dashboard_page()
    src = "".join(re.search(r"^function %s\(.*?$" % f, page, re.M).group(0) + "\n" for f in ("hhmm", "offlineWord"))
    run = src + r"""
const i18n = s => s;
const t = 1800000000;
console.log(JSON.stringify([`${offlineWord({no_reply: true, offline_since: t})} ${hhmm(t)}`,
                            `${offlineWord({offline_since: t})} ${hhmm(t)}`, offlineWord(null)]));
"""
    r = subprocess.run([node, "-"], input=run, capture_output=True, text=True, timeout=40)
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout.strip().splitlines()[-1])
    assert re.fullmatch(r"not answering since \d\d:\d\d", o[0]) and re.fullmatch(r"offline since \d\d:\d\d", o[1])
    assert o[2] == "offline since"
    assert "${offlineWord(st)} ${hhmm(st.offline_since)}" in page                 # the card
    assert "offlineWord(st) + ' ' + hhmm(st.offline_since)" in page               # the device window


def test_favorites_and_device_list_word_by_node():
    node = _node()
    if not node:
        pytest.skip("no node")
    page = _dashboard_page()
    src = re.search(r"^function offlineShort\(.*?$", page, re.M).group(0) + "\n"
    run = src + r"""
const i18n = s => s;
console.log(JSON.stringify([offlineShort({online: false, no_reply: true}), offlineShort({online: false}), offlineShort(undefined)]));
"""
    r = subprocess.run([node, "-"], input=run, capture_output=True, text=True, timeout=40)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout.strip().splitlines()[-1]) == ["not answering", "offline", "offline"]
    assert "if(sw) sw.textContent = offlineShort(st);" in page                    # a favourite's card
    assert "escapeHtml(on ? '' : offlineShort(st))" in page                       # Settings -> Devices list
    assert "hhmm(st.offline_since) : offlineShort(st)}" in page                   # the device window, no time known


def _panel_status(zb):
    """AC light as the house serves it once it is marked not answering."""
    mark_down(zb)
    r = client().get("/api/devices/AC%20light/status", headers=HOUSE)
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["online"] is False and s["no_reply"] is True and s.get("offline_since")
    return s


def test_esp_panel_tile_greys_a_device_not_answering(zb, monkeypatch):
    pn = sys.modules.get("yashome_plugins.panels")
    if pn is None:
        pytest.skip("panels plug-in not loaded")
    monkeypatch.setattr(pn, "_AWAY_DEVS", {})
    monkeypatch.setitem(pn._layouts, "esp_zr", {"hw": "onx35", "widgets": [
        {"id": "a", "type": "toggle", "state_topic": "home/state/AC light/state"},
        {"id": "b", "type": "toggle", "state_topic": "home/state/Relay/state"}]})
    assert pn._away_of("esp_zr") == "/"                                          # both answer
    _panel_status(zb)
    assert pn._away_of("esp_zr") == "/AC light#o/"                               # greyed, not shown as on/off
    frame("AC light", {"state": "ON"})
    assert pn._away_of("esp_zr") == "/"


def test_android_panel_tile_greys_a_device_not_answering(zb):
    node = _node()
    if not node:
        pytest.skip("no node")
    s = _panel_status(zb)
    view = (ROOT / "plugins" / "devices" / "panels" / "static" / "view.html").read_text(encoding="utf-8")
    fn = re.search(r"^function lifeClass\(w\) \{.*?^\}\n", view, re.M | re.S).group(0)
    run = "const LIVE = " + json.dumps({"AC light": s, "Relay": {"online": True, "values": {"state": True}}}) + ";\n" \
        + "const refOf = w => ({id: w.device, code: 'state'});\n" + fn + r"""
console.log(JSON.stringify([lifeClass({device: 'AC light'}), lifeClass({device: 'Relay'})]));
"""
    r = subprocess.run([node, "-"], input=run, capture_output=True, text=True, timeout=40)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout.strip().splitlines()[-1]) == ["dev-off", ""]
    assert ".w.dev-off { opacity:.4; pointer-events:none; }" in view             # greyed and not pressable
