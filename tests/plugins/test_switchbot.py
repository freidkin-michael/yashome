"""switchbot: a lock is a generic MQTT device on switchbot/<id>/; only the house token adds one, and only
a SwitchBot device is replaced; the health rows; the bridge's settings, commands and state."""
import importlib.util
import json
import os
import pathlib
import stat
import sys
import types

import pytest
from fastapi.testclient import TestClient

import app as core

me = sys.modules["yashome_plugins.switchbot"]
HOUSE = {"Authorization": "Bearer " + os.environ["DASHBOARD_TOKEN"]}
HOST = pathlib.Path(me.__file__).parent / "host"


@pytest.fixture(autouse=True)
def devices(monkeypatch):
    saved = []
    monkeypatch.setattr(core, "DEVICES", dict(core.DEVICES))
    monkeypatch.setattr(core, "_mqtt_devices_upsert", saved.append)
    monkeypatch.setattr(core, "_mqtt_resubscribe_generic", lambda: 0)
    return saved


def test_a_running_bridge_is_found_so_its_id_is_never_typed(devices, monkeypatch):
    """The Add window offers the bridges the broker holds an availability of; a lock in the house already is not offered."""
    seen = ["switchbot/front_lock/availability", "switchbot/yard/availability", "switchbot/Bad Id/availability", "switchbot/x/y/availability"]
    monkeypatch.setattr(core, "_retained_topics", lambda filters, listen=2.5: list(seen))
    c = TestClient(core.app)
    assert c.get("/api/switchbot/found", headers=HOUSE).json() == {"found": ["front_lock", "yard"]}
    assert c.put("/api/switchbot/locks/yard", headers=HOUSE, json={"name": "Yard", "model": "lock"}).status_code == 200
    assert c.get("/api/switchbot/found", headers=HOUSE).json() == {"found": ["front_lock"]}


def test_a_lock_is_added_as_a_generic_device(devices, monkeypatch):
    c = TestClient(core.app)
    r = c.put("/api/switchbot/locks/front_lock", headers=HOUSE, json={"name": "Yard", "model": "lock_ultra"})
    assert r.status_code == 200 and devices[-1]["id"] == "front_lock"
    d = core.DEVICES["front_lock"]
    lock = d["_ctl"]["locked"]
    assert lock["payload_on"] == "LOCKED" and lock["command_topic"] == "switchbot/front_lock/set"
    assert d["availability_topic"] == "switchbot/front_lock/availability" and d["switchbot"] == {"model": "lock_ultra"}
    assert [k["id"] for k in c.get("/api/switchbot", headers=HOUSE).json()] == ["front_lock"]
    assert c.put("/api/switchbot/locks/front_lock", json={"name": "x"}).status_code == 401
    phone = "yfd_" + "p" * 40
    monkeypatch.setattr(core, "TOKEN_CHECKS", [lambda tok, method, path: tok == phone])
    assert c.put("/api/switchbot/locks/front_lock", headers={"Authorization": "Bearer " + phone},
                 json={"name": "x"}).status_code == 403


class Broker:
    def __init__(self):
        self.sent = []

    def is_connected(self):
        return True

    def publish(self, topic, payload=None, retain=False):
        self.sent.append((topic, payload))


def test_a_lock_command_never_shows_locked_before_the_lock_says_so(devices, monkeypatch):
    c = TestClient(core.app)
    broker = Broker()
    monkeypatch.setattr(core, "_mqtt_client", broker)
    assert c.put("/api/switchbot/locks/front_lock", headers=HOUSE, json={}).status_code == 200
    real = {"online": False, "offline_since": 1.0, "values": {"locked": False}}
    monkeypatch.setattr(core, "_status_cache", {"front_lock": real})
    r = c.post("/api/devices/front_lock/control", headers=HOUSE, json={"code": "locked", "value": True})
    sent = lambda: [m for m in broker.sent if m[0].startswith("switchbot/")]
    assert r.status_code == 409 and not sent()
    real["online"] = True
    real.pop("offline_since")
    r = c.post("/api/devices/front_lock/control", headers=HOUSE, json={"code": "locked", "value": True})
    assert r.status_code == 200 and sent() == [("switchbot/front_lock/set", "LOCKED")]
    assert core.get_status("front_lock") == {"online": True, "values": {"locked": False}}


def test_a_rule_on_the_lock_never_shows_locked_before_the_lock_says_so(devices, monkeypatch):
    broker = Broker()
    monkeypatch.setattr(core, "_mqtt_client", broker)
    core._register_mqtt_device(me.entry("front_lock", "Front", "lock"))
    monkeypatch.setattr(core, "_status_cache", {"front_lock": {"online": True, "values": {"locked": False}}})
    monkeypatch.setitem(core._bindings, "nfc", {"card": {"lock": {"target": "front_lock", "code": "locked", "action": "on"}}})
    core._execute_binding("nfc", "card", "lock")
    assert ("switchbot/front_lock/set", "LOCKED") in broker.sent
    assert core.get_status("front_lock")["values"] == {"locked": False}


def test_an_offline_rule_is_logged_as_skipped_not_fired(devices, monkeypatch):
    monkeypatch.setattr(core, "_execute_binding", lambda *a: {"target": "front_lock", "code": "locked",
                                                             "value": True, "error": "offline"})
    monkeypatch.setitem(core._events, "nfc", [{"code": "card", "value": "lock"}])
    monkeypatch.setitem(core.BY_ID_NAME, "front_lock", "Front")
    assert core._safe_execute_binding("nfc", "card", "lock")["error"] == "offline"
    assert core._events["nfc"][-1]["fired"] == "skipped: Front offline"


def test_a_rule_on_an_offline_lock_is_not_sent(devices, monkeypatch):
    broker = Broker()
    monkeypatch.setattr(core, "_mqtt_client", broker)
    core._register_mqtt_device(me.entry("front_lock", "Front", "lock"))
    monkeypatch.setattr(core, "_status_cache", {"front_lock": {"online": False, "offline_since": 1.0,
                                                               "values": {"locked": False}}})
    monkeypatch.setitem(core._bindings, "nfc", {"card": {"lock": {"target": "front_lock", "code": "locked", "action": "on"}}})
    assert core._execute_binding("nfc", "card", "lock")["error"] == "offline"
    assert not [m for m in broker.sent if m[0].startswith("switchbot/")]


def test_a_device_with_availability_is_not_made_online_by_a_command(devices, monkeypatch):
    core.DEVICES["plug"] = {**me.entry("plug", "plug", "lock"), "switchbot": None}
    core.DEVICES["plug"]["_ctl"] = {"locked": {**core.DEVICES["plug"]["controls"][0], "confirm": False}}
    monkeypatch.setattr(core, "_status_cache", {"plug": {"online": False, "values": {}}})
    core._optimistic("plug", "locked", True)
    assert core.get_status("plug")["values"]["locked"] is True and core.get_status("plug")["online"] is False


def test_only_a_switchbot_device_is_replaced(devices):     # cutover-compat: the hand-made old entry
    c = TestClient(core.app)
    core.DEVICES["old_lock"] = {"id": "old_lock", "transport": "mqtt", "model": "SwitchBot Lock Ultra", "controls": []}
    core.DEVICES["lamp"] = {"id": "lamp", "transport": "mqtt", "model": "Sonoff", "controls": []}
    assert c.put("/api/switchbot/locks/old_lock", headers=HOUSE, json={}).status_code == 200
    assert core.DEVICES["old_lock"]["_ctl"]["locked"]["state_topic"] == "switchbot/old_lock/state"
    assert c.put("/api/switchbot/locks/lamp", headers=HOUSE, json={}).status_code == 409


@pytest.mark.parametrize("lid, body", [("Bad Id", {}), ("x" * 33, {}), ("ok", {"model": "door"})])
def test_bad_locks_are_refused(lid, body):
    assert TestClient(core.app).put(f"/api/switchbot/locks/{lid}", headers=HOUSE, json=body).status_code == 400


def test_health_rows(monkeypatch):
    rows = {"a": {"online": False}, "b": {"online": True, "values": {"battery": "12"}},
            "c": {"online": True, "values": {"battery": 80}}}
    for lid in rows:
        core.DEVICES[lid] = me.entry(lid, lid, "lock")
    monkeypatch.setattr(core, "get_status", lambda lid: rows.get(lid, {}))
    got = {r["id"]: r["state"] for r in me._health()}
    assert got == {"switchbot-a": "bad", "switchbot-b": "warn", "switchbot-c": "ok"}


@pytest.fixture
def bridge(monkeypatch):
    """The host bridge with its BLE and MQTT libraries stubbed out."""
    model = types.SimpleNamespace(LOCK="lock", LOCK_PRO="pro", LOCK_ULTRA="ultra")
    stubs = {"paho": types.ModuleType("paho"), "paho.mqtt": types.ModuleType("paho.mqtt"),
             "paho.mqtt.client": types.ModuleType("paho.mqtt.client"), "bleak": types.ModuleType("bleak"),
             "switchbot": types.ModuleType("switchbot"), "switchbot.const": types.ModuleType("switchbot.const"),
             "switchbot.devices": types.ModuleType("switchbot.devices")}
    stubs["bleak"].BleakScanner = object
    stubs["switchbot"].parse_advertisement_data = None
    stubs["switchbot.const"].SwitchbotModel = model
    stubs["switchbot.devices"].lock = None
    for k, v in stubs.items():
        monkeypatch.setitem(sys.modules, k, v)
    spec = importlib.util.spec_from_file_location("switchbot_lock_host", HOST / "switchbot-lock.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


GOOD = {"SWITCHBOT_LOCK_ID": "front_lock", "SWITCHBOT_LOCK_MAC": "aa:bb:cc:dd:ee:ff",
        "SWITCHBOT_LOCK_KEY_ID": "ff", "SWITCHBOT_LOCK_ENC_KEY": "0" * 32}


def test_bridge_settings(bridge):
    cfg = bridge.config(GOOD)
    assert cfg["base"] == "switchbot/front_lock" and cfg["mac"] == "AA:BB:CC:DD:EE:FF" and cfg["model"] == "ultra"
    for bad in ({"SWITCHBOT_LOCK_ENC_KEY": ""}, {"SWITCHBOT_LOCK_ID": "a/b"}, {"SWITCHBOT_LOCK_ID": "Front.Lock"},
                {"SWITCHBOT_LOCK_MAC": "aa:bb"},
                {"SWITCHBOT_LOCK_ENC_KEY": "zz"}, {"SWITCHBOT_LOCK_MODEL": "door"}):
        with pytest.raises(SystemExit) as e:
            bridge.config({**GOOD, **bad})
        assert e.value.code == 2


def test_bridge_commands_and_state(bridge):
    assert [bridge.command(p) for p in ("LOCKED", " unlock\n", "on", "open", "")] == ["lock", "unlock", "lock", None, None]
    assert bridge.state_of({"status": "LockStatus.LOCKED", "battery": 90, "door_open": True}) == \
        {"state": "LOCKED", "battery": 90, "door": "open", "calibrated": None}
    assert bridge.state_of({"status": "UNLOCKED"})["door"] is None


def test_a_retained_command_never_moves_the_bolt(bridge):
    queued = []
    b = types.SimpleNamespace(loop=types.SimpleNamespace(call_soon_threadsafe=lambda f, x: f(x)),
                              cmd_q=types.SimpleNamespace(put_nowait=queued.append))
    msg = lambda retain: types.SimpleNamespace(retain=retain, payload=b"unlock")
    bridge.Bridge._on_mq_message(b, None, None, msg(True))
    bridge.Bridge._on_mq_message(b, None, None, msg(False))
    assert queued == ["unlock"]


def test_a_lock_name_is_a_device_name(devices, monkeypatch):
    c = TestClient(core.app)
    core.DEVICES["nm_gate"] = {"id": "nm_gate", "name": "Gate", "transport": "mqtt", "controls": []}
    assert c.put("/api/switchbot/locks/front_lock", headers=HOUSE, json={"name": " gate ", "model": "lock_ultra"}).status_code == 409
    assert c.put("/api/switchbot/locks/front_lock", headers=HOUSE, json={"name": "Yard\x07", "model": "lock_ultra"}).status_code == 400


# ---------------------------------------------------------------- an ESP32 node as the bridge (made-up keys only)
KEYS = {"mac": "00:11:22:33:44:55", "key_id": "A5", "key": "2B7E151628AED2A6ABF7158809CF4F3C"}


@pytest.fixture
def esp(devices, monkeypatch, tmp_path):
    pm = sys.modules["yashome_plugins.pair"]
    monkeypatch.setattr(pm, "ACCOUNTS", tmp_path / "mqtt_accounts.json")
    monkeypatch.setattr(pm, "PAIRINGS", tmp_path / "pairings.json")
    monkeypatch.setattr(me, "BRIDGES", tmp_path / "bridges.json")
    sent, pub = [], []
    monkeypatch.setattr(pm, "_broker", lambda commands, wait=5.0: sent.append(commands) or True)
    monkeypatch.setattr(pm, "_persist", lambda: None)
    rec = lambda cli, topic, payload=None, retain=False: pub.append((topic, payload, retain))
    # only the real names: core.mqtt_pub / mqtt_client are aliases resolved on each use; patching an alias leaves it
    # bound to the old function after the test and breaks the next plug-in's tests
    monkeypatch.setattr(core, "_mqtt_pub", rec)
    monkeypatch.setattr(core, "_mqtt_client", Broker())
    for node in ("lockbridge-a1b2c3", "other-d4e5f6"):
        pm.make_account(node)
        pm._save(pm.PAIRINGS, {**(pm._load(pm.PAIRINGS) or {}), node: {"state": "paired"}})
    sent.clear()
    c = TestClient(core.app)
    assert c.put("/api/switchbot/locks/gate_lock", headers=HOUSE, json={"name": "Yard", "model": "lock_ultra"}).status_code == 200
    return c, pm, sent, pub


def test_an_esp_node_gets_its_lock_and_keys_on_its_own_account(esp):
    c, pm, sent, pub = esp
    r = c.put("/api/switchbot/locks/gate_lock/bridge", headers=HOUSE, json={"node": "lockbridge-a1b2c3", **KEYS})
    assert r.status_code == 200 and r.json() == {"id": "gate_lock", "node": "lockbridge-a1b2c3"}
    acct = next(a for a in pm._load(pm.ACCOUNTS) if a["user"] == "dev-lockbridge-a1b2c3")
    assert acct["topics"] == ["lockbridge-a1b2c3/#", "switchbot/gate_lock/#"]
    role = next(x for cmds in sent for x in cmds if x["command"] == "modifyRole")
    mine = [x["command"] for cmds in sent for x in cmds if x.get("rolename") == "dev-lockbridge-a1b2c3"]
    assert mine == ["modifyRole"]   # the client keeps its role link: no delete+create+add
    assert ("publishClientSend", "switchbot/gate_lock/#") in {(a["acltype"], a["topic"]) for a in role["acls"]}
    hide = [x for cmds in sent for x in cmds if x["command"] == "addRoleACL"]
    assert {(x["rolename"], x["topic"], x["allow"]) for x in hide} == {("devices", "switchbot/+/config", False)}
    batch = next(cmds for cmds in sent if any(x["command"] == "addRoleACL" for x in cmds))   # idempotent: remove, then add
    assert [x["command"] for x in batch] == ["removeRoleACL"] * 2 + ["addRoleACL"] * 2
    cfg = json.loads(next(p for t, p, keep in pub if t == "switchbot/gate_lock/config" and keep))
    assert cfg == {"model": "lock_ultra", "mac": "00:11:22:33:44:55", "key_id": "a5", "key": KEYS["key"].lower()}
    assert ("lockbridge-a1b2c3/switchbot/lock", "gate_lock", True) in pub
    assert stat.S_IMODE(me.BRIDGES.stat().st_mode) == 0o600
    listed = c.get("/api/switchbot", headers=HOUSE).json()
    assert listed[0]["bridge"] == "lockbridge-a1b2c3" and "key" not in json.dumps(listed)       # never the keys


def test_moving_the_bridge_keeps_the_keys_and_takes_the_old_node_s_rights(esp):
    c, pm, sent, pub = esp
    c.put("/api/switchbot/locks/gate_lock/bridge", headers=HOUSE, json={"node": "lockbridge-a1b2c3", **KEYS})
    pub.clear()
    assert c.put("/api/switchbot/locks/gate_lock/bridge", headers=HOUSE, json={"node": "other-d4e5f6"}).status_code == 200
    old = next(a for a in pm._load(pm.ACCOUNTS) if a["user"] == "dev-lockbridge-a1b2c3")
    assert old["topics"] == ["lockbridge-a1b2c3/#"] and ("lockbridge-a1b2c3/switchbot/lock", None, True) in pub
    assert ("other-d4e5f6/switchbot/lock", "gate_lock", True) in pub
    assert json.loads(pub[-2][1])["key"] == KEYS["key"].lower()
    assert c.delete("/api/switchbot/locks/gate_lock/bridge", headers=HOUSE).status_code == 200
    assert ("switchbot/gate_lock/config", None, True) in pub and ("switchbot/gate_lock/availability", "offline", True) in pub
    assert me._bridges() == {}


def test_a_bridge_needs_a_paired_node_good_keys_and_the_house_token(esp):
    c, pm, sent, pub = esp
    put = lambda body, h=HOUSE, lid="gate_lock": c.put(f"/api/switchbot/locks/{lid}/bridge", headers=h, json=body).status_code
    assert put({"node": "stranger", **KEYS}) == 409
    assert put({"node": "lockbridge-a1b2c3"}) == 400                                          # no keys known yet
    assert put({"node": "lockbridge-a1b2c3", **KEYS, "key": "00"}) == 400
    assert put({"node": "lockbridge-a1b2c3", **KEYS}, lid="nolock") == 404
    assert put({"node": "lockbridge-a1b2c3", **KEYS}, h={}) == 401
    assert not [p for p in pub if p[0].endswith("/config")] and not me._bridges()


def test_a_bridge_node_going_offline_takes_its_lock_offline(esp, monkeypatch):
    c, pm, sent, pub = esp
    c.put("/api/switchbot/locks/gate_lock/bridge", headers=HOUSE, json={"node": "lockbridge-a1b2c3", **KEYS})
    core.DEVICES["lockbridge"] = {"id": "lockbridge", "esphome_node": "lockbridge-a1b2c3", "controls": []}
    pub.clear()
    me._on_event({"kind": "offline", "device": "lockbridge"})
    assert pub == [("switchbot/gate_lock/availability", "offline", True)]
    pub.clear()
    me._on_event({"kind": "online", "device": "lockbridge"})
    me._on_event({"kind": "offline", "device": "lamp"})
    assert pub == []


def test_grant_never_touches_the_house_bus(esp):
    _, pm, _, _ = esp
    assert not pm.grant("lockbridge-a1b2c3", ["home/cmd/#"]) and not pm.grant("lockbridge-a1b2c3", ["#"])
    assert not pm.grant("nobody", ["switchbot/x/#"])


def test_the_move_script_sends_the_env_file_keys_for_the_node(tmp_path):
    spec = importlib.util.spec_from_file_location("switchbot_to_esp", HOST / "switchbot-to-esp.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    env = tmp_path / "lock.env"
    env.write_text("# made up\nSWITCHBOT_LOCK_MAC=00:11:22:33:44:55\nSWITCHBOT_LOCK_KEY_ID=a5\nSWITCHBOT_LOCK_ENC_KEY='" + "0" * 32 + "'\n")
    assert mod.body(mod.read_env(str(env)), "lockbridge-a1b2c3") == \
        {"node": "lockbridge-a1b2c3", "mac": "00:11:22:33:44:55", "key_id": "a5", "key": "0" * 32}


def test_a_refused_hide_batch_sends_the_adds_again_and_logs_it(monkeypatch):
    """remove went through, an add failed: the deny rule may be gone, so the adds go once more, logged as an error."""
    calls, logged = [], []
    answers = iter([False, True])

    class PM:
        @staticmethod
        def broker(commands, wait=5.0):
            calls.append([c["command"] for c in commands])
            return next(answers)
    real_use = core.use
    monkeypatch.setattr(core, "use", lambda name: PM if name == "pair" else real_use(name))
    monkeypatch.setattr(core.log, "error", lambda msg, *a: logged.append(msg))
    me._hide_keys()
    assert calls == [["removeRoleACL"] * 2 + ["addRoleACL"] * 2, ["addRoleACL"] * 2]
    assert logged and "restored" in logged[0]
    calls.clear(), logged.clear()
    answers = iter([False, False])
    me._hide_keys()
    assert len(calls) == 2 and "STILL MISSING" in logged[0]
