"""pair: a device's own broker account with a narrow ACL, the OTA password kept, revoke (also on removal) - against a fake broker."""
import json
import stat
import sys
import time

import pytest
from fastapi import HTTPException

import app as core

me = sys.modules["yashome_plugins.pair"]


@pytest.fixture
def pr(monkeypatch, tmp_path):
    monkeypatch.setattr(me, "ACCOUNTS", tmp_path / "mqtt_accounts.json")
    monkeypatch.setattr(me, "PAIRINGS", tmp_path / "pairings.json")
    sent, pub = [], []
    monkeypatch.setattr(me, "_broker", lambda commands, wait=5.0: sent.append(commands) or True)
    monkeypatch.setattr(me, "_persist", lambda: sent.append("persist"))
    monkeypatch.setattr(me, "UNPAIR_WAIT_S", 0)
    monkeypatch.setattr(core, "_mqtt_pub", lambda cli, topic, payload=None, retain=False: pub.append((topic, payload, retain)))
    monkeypatch.setattr(core, "_mqtt_client", object())
    yield sent, pub


def test_the_account_is_narrow_and_made_once(pr):
    sent, _ = pr
    user, pw = me.make_account("air-3f2a1c", ("home/clock/#",))
    assert user == "dev-air-3f2a1c" and len(pw) >= 24
    cmds = sent[0]
    role = next(c for c in cmds if c["command"] == "createRole")
    topics = {(a["acltype"], a["topic"]) for a in role["acls"]}
    assert ("publishClientSend", "air-3f2a1c/#") in topics and ("subscribePattern", "air-3f2a1c/#") in topics
    assert ("subscribePattern", "home/clock/#") in topics and ("publishClientSend", "home/clock/#") not in topics     # read only
    assert not any(t.startswith(("home/state", "home/cmd", "#")) for _, t in topics)                              # nothing of the house bus
    assert me.make_account("air-3f2a1c", ("home/clock/#",)) == (user, pw)                                         # the same account again
    assert len([c for c in sent if c != "persist" and any(x["command"] == "createClient" for x in c)]) == 1
    mode = stat.S_IMODE(me.ACCOUNTS.stat().st_mode)
    assert mode == 0o600


@pytest.mark.parametrize("node", ["", "Air", "1air", "air x", "a" * 29, "../x", "air/#"])
def test_a_bad_node_name_and_a_wide_read_are_refused(pr, node):
    with pytest.raises(HTTPException) as e:
        me.make_account(node)
    assert e.value.status_code == 400
    with pytest.raises(HTTPException):
        me.make_account("air", ("home/state/#",))


def test_a_broker_that_does_not_answer_leaves_no_record(monkeypatch, pr):
    monkeypatch.setattr(me, "_broker", lambda commands, wait=5.0: False)
    with pytest.raises(HTTPException) as e:
        me.make_account("air")
    assert e.value.status_code == 503
    assert (json.loads(me.ACCOUNTS.read_text()) if me.ACCOUNTS.exists() else []) == []


def test_prepare_keeps_the_ota_password_and_revoke_takes_everything_away(pr):
    sent, pub = pr
    rec = me.prepare("air", "house-1")
    assert rec["mqtt_user"] == "dev-air" and rec["house_id"] == "house-1" and len(rec["ota_password"]) >= 24
    assert me.prepare("air")["ota_password"] == rec["ota_password"]                    # the same one at a second call
    assert me.ota_password("air") == rec["ota_password"]
    assert stat.S_IMODE(me.PAIRINGS.stat().st_mode) == 0o600
    assert me.revoke("air") is True
    assert ("air/yash/unpair", "1", False) in pub                                       # the device is told to wipe its record
    last = [c for c in sent if c != "persist"][-1]
    assert {c["command"] for c in last} == {"deleteClient", "deleteRole"}
    assert me.ota_password("air") is None and json.loads(me.ACCOUNTS.read_text()) == []
    assert me.revoke("air") is False                                                    # nothing left to revoke


def test_removing_the_device_of_a_paired_node_revokes_it(pr):
    me.prepare("air")
    me.on_removed({"id": "air1", "transport": "mqtt", "controls": [{"code": "t", "state_topic": "air/sensor/t/state"}]})
    assert me.ota_password("air") is None
    me.prepare("other")
    me.on_removed({"id": "x", "transport": "mqtt", "controls": [{"code": "t", "state_topic": "unpaired/sensor/t/state"}]})
    assert me.ota_password("other") is not None                                          # an unpaired device's removal touches nothing


@pytest.mark.parametrize("node", ["home", "homeassistant", "zigbee2mqtt", "panel", "provision"])
def test_a_namespace_of_the_house_is_not_a_device_name(pr, node):
    with pytest.raises(HTTPException) as e:
        me.make_account(node)
    assert e.value.status_code == 409


def test_a_name_a_plugin_or_a_device_already_uses_is_refused_but_the_same_device_may_pair_again(pr, monkeypatch):
    plug = sorted({t.split("/", 1)[0] for t in core.MQTT_SUBSCRIPTIONS if t.split("/", 1)[0][:1].isalpha()})
    assert plug, "the harness loads plug-ins with their own topics"
    with pytest.raises(HTTPException) as e:
        me.make_account(plug[0])
    assert e.value.status_code == 409
    monkeypatch.setitem(core.DEVICES, "ac-node-card", {"id": "ac-node-card", "transport": "mqtt", "controls": [
        {"code": "power", "state_topic": "ac-node/ac/power/state", "command_topic": "ac-node/ac/power/command"}]})
    monkeypatch.setitem(core.DEVICES, "room_ac", {"id": "room_ac", "transport": "mqtt", "controls": []})
    for node in ("ac-node", "room_ac"):                  # a topic level of an existing card, and a card's id
        with pytest.raises(HTTPException) as e:
            me.make_account(node)
        assert e.value.status_code == 409
    user, pw = me.make_account("airnew")
    monkeypatch.setitem(core.DEVICES, "airnew", {"id": "airnew", "transport": "mqtt", "controls": []})   # its own card appears
    assert me.make_account("airnew") == (user, pw)          # the same node again: the same record, no 409


# ---- step B: the pair request through the host relay, the card from the description ----
from types import SimpleNamespace  # noqa: E402


@pytest.fixture
def start(monkeypatch, pr):
    monkeypatch.setenv("HOUSE_WIFI_SSID", "house-net")
    monkeypatch.setenv("HOUSE_WIFI_PASSWORD", "wifi-pw-not-real")
    monkeypatch.setattr(core, "_house_token_only", lambda request: None)
    monkeypatch.setattr(core, "node_broker_host", lambda request: ("192.0.2.5", ""))
    monkeypatch.setattr(core, "node_broker_port", lambda: 1883)
    monkeypatch.setattr(me, "_finish", lambda node: None)
    monkeypatch.setitem(me._window, "until", time.time() + 600)   # the pairing window is open
    calls = []
    monkeypatch.setattr(me, "_host_call", lambda body, timeout: calls.append(body) or {"ok": True, "reply": {"ok": True, "node": "air", "hash": "3f9a1c07be52"}, "steps": ["x"]})
    return calls


def test_pair_start_sends_the_form_through_the_relay_and_keeps_the_ota_password(start):
    out = me.pair_start(me.StartBody(ap="air-setup", code="abcd2345"), SimpleNamespace(headers={}))
    assert out["ok"] is True and out["hash"] == "3f9a1c07be52"
    body = start[0]
    assert body["ap"] == "air-setup" and body["ap_password"] == "ABCD2345"                # the code is the AP key
    f = body["form"]
    assert f["code"] == "ABCD2345" and f["mqtt_user"] == "dev-air" and f["ssid"] == "house-net" and f["mqtt_host"] == "192.0.2.5" and f["mqtt_port"] == "1883"
    assert f["ota_password"] == me.ota_password("air") and len(f["mqtt_password"]) >= 24 and len(f["house_id"]) <= 23
    assert me._load(me.PAIRINGS)["air"]["state"] == "sent"


def test_a_refused_or_unreachable_pairing_leaves_no_account(monkeypatch, start):
    monkeypatch.setattr(me, "_host_call", lambda body, timeout: {"ok": False, "error": "already paired", "steps": ["wlan0 was on: home", "joined air-setup"]})
    with pytest.raises(HTTPException) as e:
        me.pair_start(me.StartBody(ap="air-setup", code="ABCD2345"), SimpleNamespace(headers={}))
    assert e.value.status_code == 409 and me.ota_password("air") is None and me._load(me.ACCOUNTS) == []
    assert "already paired" in e.value.detail and "joined air-setup" in e.value.detail          # the relay's steps help to see where it stopped

    def down(body, timeout):
        raise RuntimeError("no relay")
    monkeypatch.setattr(me, "_host_call", down)
    with pytest.raises(HTTPException) as e:
        me.pair_start(me.StartBody(ap="air-setup", code="ABCD2345"), SimpleNamespace(headers={}))
    assert e.value.status_code == 502 and me.ota_password("air") is None


@pytest.mark.parametrize("ap,code", [("air", "ABCD2345"), ("-setup", "ABCD2345"), ("Air-setup", "ABCD2345"), ("air-setup", "SHORT"), ("air-setup", "ABCD2341")])
def test_a_bad_ap_or_code_is_a_400_before_anything_is_made(start, ap, code):
    with pytest.raises(HTTPException) as e:
        me.pair_start(me.StartBody(ap=ap, code=code), SimpleNamespace(headers={}))
    assert e.value.status_code == 400 and not start and me._load(me.ACCOUNTS) is None


DESC = {"schema": 1, "device": {"name": "air", "friendly": "Air", "mac_suffix": True, "board": {"id": "esp32-c3-supermini"}},
        "entities": [{"domain": "sensor", "name": "CO2", "role": "co2", "unit": "ppm", "state_topic": "~/sensor/co2/state"},
                     {"domain": "binary_sensor", "name": "Motion", "state_topic": "~/binary_sensor/motion/state"},
                     {"domain": "text_sensor", "name": "Mode", "state_topic": "~/text_sensor/mode/state"},
                     {"domain": "sensor", "name": "WiFi", "role": "rssi", "state_topic": "~/sensor/wifi/state"},
                     {"domain": "switch", "name": "Relay", "state_topic": "~/switch/relay/state"},
                     {"domain": "number", "name": "Gate", "state_topic": "~/number/gate/state"}]}


def test_the_card_is_made_from_the_description_with_the_nodes_own_prefix():
    card = me.card_from_description("air-3f2a1c", {"description": DESC})
    assert card["id"] == "air-3f2a1c" and card["name"] == "Air" and card["category"] == "switch" and card["model"] == "esp32-c3-supermini"
    by = {c["code"]: c for c in card["controls"]}
    assert by["co2"]["state_topic"] == "air-3f2a1c/sensor/co2/state" and by["co2"]["unit"] == "ppm"
    assert by["motion"]["vtype"] == "bool" and by["mode"]["kind"] == "sensor_text" and by["wifi"].get("advanced") is True
    assert by["relay"]["command_topic"] == "air-3f2a1c/switch/relay/command" and by["relay"]["payload_on"] == "ON"
    assert "gate" not in by and card["_skipped"] == ["number:gate"] and card["availability_topic"] == "air-3f2a1c/status"
    with pytest.raises(ValueError):
        me.card_from_description("air", {"description": {"device": {}, "entities": [{"domain": "number", "state_topic": "air/number/x/state"}]}})


def test_a_number_with_a_command_topic_is_a_setting_and_a_switch_takes_its_own_command_topic():
    desc = {"device": {"name": "radar"}, "entities": [
        {"domain": "number", "name": "Timeout", "unit": "s", "min": 0, "max": 900, "step": 5, "category": "config",
         "state_topic": "~/number/timeout/state", "command_topic": "~/number/timeout/command"},
        {"domain": "switch", "name": "Engineering", "state_topic": "~/switch/eng/state", "command_topic": "~/switch/eng/set"}]}
    by = {c["code"]: c for c in me.card_from_description("radar-0a0b0c", {"description": desc})["controls"]}
    assert by["timeout"] == {"kind": "setting_int", "code": "timeout", "label": "Timeout", "state_topic": "radar-0a0b0c/number/timeout/state",
                             "command_topic": "radar-0a0b0c/number/timeout/command", "min": 0, "max": 900, "step": 5, "unit": "s", "advanced": True}
    assert by["eng"]["command_topic"] == "radar-0a0b0c/switch/eng/set"
    assert me.paired("nobody-here") is False


def test_make_card_registers_it_once_and_only_for_a_paired_node(monkeypatch, pr, tmp_path):
    made = []
    monkeypatch.setattr(core, "_mqtt_devices_upsert", lambda e: made.append(("upsert", e["id"])))
    monkeypatch.setattr(core, "_register_mqtt_device", lambda e: made.append(("register", e["id"])))
    monkeypatch.setattr(core, "_mqtt_resubscribe_generic", lambda *a, **k: made.append(("sub",)))
    monkeypatch.setattr(me, "_description", lambda node: {"description": DESC} if node == "air-3f2a1c" else None)
    with pytest.raises(ValueError):
        me.make_card("air-3f2a1c")                                                        # not paired through the house
    me.prepare("air-3f2a1c")
    card = me.make_card("air-3f2a1c")
    assert card["id"] == "air-3f2a1c" and made == [("upsert", "air-3f2a1c"), ("register", "air-3f2a1c"), ("sub",)]
    with pytest.raises(ValueError):
        me.make_card("nodesc")


def test_a_moved_device_is_unpaired_revoked_and_marked_and_pairing_it_again_clears_the_mark(pr, monkeypatch):
    sent, pub = pr
    monkeypatch.setattr(me, "MOVED", me.PAIRINGS.with_name("moved.json"))
    monkeypatch.setattr(core, "_house_token_only", lambda request: None)
    assert me.mark_moved("air") is False                                   # never paired: nothing to do
    me.prepare("air")                                                       # (paired before its card exists, as in life)
    monkeypatch.setitem(core.DEVICES, "air", {"id": "air", "transport": "mqtt", "esphome_node": "air", "controls": [{"code": "t", "state_topic": "air/sensor/t/state"}]})
    listed = me.pair_list(SimpleNamespace(headers={}))
    assert listed["paired"][0]["device"] == "air" and listed["moved"] == []
    assert me.mark_moved("air") is True
    assert ("air/yash/unpair", "1", False) in pub and me.ota_password("air") is None
    listed = me.pair_list(SimpleNamespace(headers={}))
    assert listed["paired"] == [] and listed["moved"][0]["node"] == "air" and listed["moved"][0]["device"] == "air"   # the card stays, marked
    assert "air" in core.DEVICES
    monkeypatch.delitem(core.DEVICES, "air")                                # the card goes: the same node may pair afresh
    me.prepare("air")
    assert me.pair_list(SimpleNamespace(headers={}))["moved"] == []


def test_a_panel_account_reads_the_house_state_and_writes_only_its_own_topics(pr, monkeypatch):
    sent, _ = pr
    with pytest.raises(HTTPException) as e:
        me.make_account("panel9", kind="panel")                                 # no such panel layout
    assert e.value.status_code == 409
    monkeypatch.setattr(me, "_panel_exists", lambda node: node == "panel9")
    user, _pw = me.make_account("panel9", kind="panel")
    role = next(c for cmds in sent if cmds != "persist" for c in cmds if c["command"] == "createRole")
    acl = {(a["acltype"], a["topic"]) for a in role["acls"]}
    assert ("publishClientSend", "panel/panel9/#") in acl and ("subscribePattern", "panel/panel9/#") in acl
    assert ("subscribePattern", "home/state/#") in acl and ("publishClientSend", "home/state/#") not in acl   # reads the house state, never writes it
    assert ("publishClientSend", "panel9/#") not in acl
    with pytest.raises(HTTPException) as e:
        me.make_account("panel9", kind="device")                                # the same node as another kind: refused
    assert e.value.status_code == 409
    with pytest.raises(HTTPException):
        me.make_account("x1", kind="tablet")


def test_a_paired_panel_is_waited_for_on_its_own_topic_and_gets_no_card(pr, monkeypatch):
    monkeypatch.setattr(me, "_panel_exists", lambda node: True)
    me.make_account("knob9", kind="panel")
    me.prepare("knob9", "yashome", (), "panel")
    asked, cards = [], []
    monkeypatch.setattr(core, "_retained_values", lambda topics, timeout=3.0: asked.append(topics[0]) or {topics[0]: "online"})
    monkeypatch.setattr(me, "make_card", lambda node: cards.append(node))
    me._finish("knob9")
    assert asked == ["panel/knob9/status"] and cards == []
    assert me._load(me.PAIRINGS)["knob9"]["state"] == "paired"


def test_a_restart_resumes_the_wait_of_a_sent_record(pr, monkeypatch):
    me._save(me.PAIRINGS, {"a": {"state": "sent"}, "b": {"state": "paired"}})
    done = []
    monkeypatch.setattr(me, "_finish", lambda node: done.append(node))
    me._resume()
    for _ in range(50):
        if done:
            break
        time.sleep(0.02)
    assert done == ["a"] and me._resume in core.STARTUP_TASKS


def test_a_revoked_node_leaves_no_retained_state_and_other_nodes_keep_theirs(pr, monkeypatch):
    broker = {"air/status": "online", "air/sensor/pairing/state": "paired", "air/fwgen/hash": "abc", "air/fwgen/description": "x",
              "homeassistant/sensor/air/temp/config": "{}", "homeassistant/switch/air/relay/config": "{}",
              "homeassistant/sensor/air2/temp/config": "{}", "air2/status": "online", "panel/air/status": "online", "other/status": "online"}
    monkeypatch.setattr(me, "_retained_under", lambda prefix, listen=2.5, extra=(): sorted(t for t in broker if t.startswith(prefix) or (extra and t.startswith("homeassistant/"))))
    me.make_account("air")
    me.prepare("air", "yashome", (), "device")
    sent, pub = pr
    assert me.revoke("air") is True
    emptied = {t for t, payload, retain in pub if payload is None and retain}
    assert emptied == {"air/status", "air/sensor/pairing/state", "air/fwgen/hash", "air/fwgen/description",
                       "homeassistant/sensor/air/temp/config", "homeassistant/switch/air/relay/config"}     # air2/, panel/air/, other/ stay


def test_a_revoked_panel_clears_its_own_prefix_but_keeps_the_layout_the_house_publishes(pr, monkeypatch):
    broker = {"panel/knob9/status": "online", "panel/knob9/layout": "{}", "panel/knob9/uptime": "5", "knob9/status": "x"}
    monkeypatch.setattr(me, "_retained_under", lambda prefix, listen=2.5, extra=(): sorted(t for t in broker if t.startswith(prefix)))
    monkeypatch.setattr(me, "_panel_exists", lambda node: True)
    me.make_account("knob9", kind="panel")
    me.prepare("knob9", "yashome", (), "panel")
    _, pub = pr
    me.revoke("knob9")
    assert {t for t, payload, retain in pub if payload is None and retain} == {"panel/knob9/status", "panel/knob9/uptime"}


def test_a_paired_node_is_not_onboarded_through_discovery_and_an_existing_card_is_kept(pr, monkeypatch):
    me._save(me.PAIRINGS, {"air": {"state": "paired"}})
    assert me.discovery_ignore({"air", "x"}) and not me.discovery_ignore({"lamp"})
    monkeypatch.setattr(me, "_description", lambda node: {"description": {}})
    monkeypatch.setitem(core.DEVICES, "air_card", {"id": "air_card", "esphome_node": "air", "controls": []})      # a card made by discovery earlier
    made = []
    monkeypatch.setattr(core, "_mqtt_devices_upsert", lambda card: made.append(card))
    assert me.make_card("air")["id"] == "air_card" and made == []                                                   # no second card


def test_pair_with_keeps_how_the_device_was_paired_and_a_refusal_leaves_no_account(pr, monkeypatch):
    """pair_with over any channel: the record says via (the Unpair text follows it); a refused request revokes the account."""
    monkeypatch.setattr(me, "_finish", lambda node: None)
    out = me.pair_with("node-a", lambda rec: {"ok": True, "reply": {"node": "node-a"}}, via="thread")
    assert out["node"] == "node-a" and me._load(me.PAIRINGS)["node-a"]["via"] == "thread"
    with pytest.raises(me.HTTPException) as e:
        me.pair_with("node-b", lambda rec: {"ok": False, "error": "already paired"})
    assert e.value.status_code == 409 and "node-b" not in (me._load(me.PAIRINGS) or {})
    assert not any(a["user"] == "dev-node-b" for a in me._load(me.ACCOUNTS) or [])


def test_the_card_of_a_thread_paired_node_says_thread(monkeypatch, pr):
    monkeypatch.setattr(core, "_mqtt_devices_upsert", lambda e: None)
    monkeypatch.setattr(core, "_register_mqtt_device", lambda e: None)
    monkeypatch.setattr(core, "_mqtt_resubscribe_generic", lambda *a, **k: None)
    monkeypatch.setattr(me, "_description", lambda node: {"description": DESC})
    me.prepare("air-3f2a1c")
    assert "via" not in me.make_card("air-3f2a1c")                         # no pairing channel recorded: nothing claimed
    pairs = me._load(me.PAIRINGS)
    pairs["air-3f2a1c"]["via"] = "thread"
    me._save(me.PAIRINGS, pairs)
    assert me.make_card("air-3f2a1c")["via"] == "thread"
    pairs["air-3f2a1c"].pop("via")
    me._save(me.PAIRINGS, pairs)
    assert "via" not in me.make_card("air-3f2a1c")                         # paired again over Wi-Fi: the old mark goes


def test_via_reaches_the_device_list(monkeypatch):
    monkeypatch.setitem(core.DEVICES, "thr-node", {"id": "thr-node", "name": "n", "via": "thread", "controls": []})
    row = next(x for x in core.list_devices() if x["id"] == "thr-node")
    assert row["via"] == "thread"


def test_its_own_card_takes_the_new_channels_and_keeps_the_persons_name(monkeypatch, pr):
    """A card the pairing made is renewed from a new description (a new build, a new pairing): the channels and the model
    change, the name the person gave and the room stay; a card from discovery is never touched."""
    made = []
    monkeypatch.setattr(core, "_mqtt_devices_upsert", lambda e: made.append(e))
    monkeypatch.setattr(core, "_register_mqtt_device", lambda e: None)
    monkeypatch.setattr(core, "_mqtt_resubscribe_generic", lambda *a, **k: None)
    monkeypatch.setattr(me, "_description", lambda node: {"description": DESC})
    me.prepare("air-3f2a1c")
    own = {"id": "air-3f2a1c", "esphome_node": "air-3f2a1c", "made_by": "pair", "name": "Kitchen air", "room": "kitchen", "controls": []}
    monkeypatch.setitem(core.DEVICES, "air-3f2a1c", own)
    card = me.make_card("air-3f2a1c")
    assert (card["name"], card["room"]) == ("Kitchen air", "kitchen") and card["controls"] and made
    made.clear()
    monkeypatch.setitem(core.DEVICES, "air-3f2a1c", {**own, "made_by": None})
    assert me.make_card("air-3f2a1c")["controls"] == [] and made == []



def test_an_unpaired_device_is_paired_again_under_its_name_and_a_strange_card_still_blocks_it(pr, monkeypatch):
    """Unpair keeps the card: that card (made by the pairing, or marked moved) does not take the name; another device's
    card of that name still does."""
    monkeypatch.setattr(me, "MOVED", me.PAIRINGS.with_name("moved.json"))
    monkeypatch.setitem(core.DEVICES, "node-a", {"id": "node-a", "made_by": "pair", "controls": []})
    assert me._taken("node-a") == ""
    monkeypatch.setitem(core.DEVICES, "node-b", {"id": "node-b", "controls": []})
    assert me._taken("node-b") != ""
    me._save(me.MOVED, {"node-b": {"ts": 1}})
    assert me._taken("node-b") == ""


class _FakeBrokerClient:
    """paho stand-in: answers each dynamic-security command with the error ERRORS gives its name (None = done)."""
    ERRORS: dict = {}

    def __init__(self, *a, **k):
        self.on_message = None

    def connect(self, *a, **k): pass
    def subscribe(self, *a, **k): pass
    def loop_start(self): pass
    def loop_stop(self): pass
    def disconnect(self): pass

    def publish(self, topic, payload, qos=0):
        cmds = json.loads(payload)["commands"]
        res = [{"command": c["command"], "correlationData": c["correlationData"],
                **({"error": self.ERRORS[c["command"]]} if self.ERRORS.get(c["command"]) else {})} for c in cmds]
        self.on_message(self, None, type("M", (), {"payload": json.dumps({"responses": res}).encode()})())


@pytest.mark.parametrize("errors, ok", [
    ({"removeRoleACL": "ACL not found"}, True),                         # a remove of something gone is done
    ({"deleteClient": "Client not found"}, True),
    ({"addRoleACL": "ACL with this topic already exists"}, False),     # an add that clashes is still a refusal
])
def test_a_remove_or_delete_of_something_gone_counts_as_done(monkeypatch, errors, ok):
    paho = type("P", (), {"Client": _FakeBrokerClient, "CallbackAPIVersion": type("V", (), {"VERSION2": 2})})
    monkeypatch.setattr(core, "paho", paho)
    monkeypatch.setattr(core, "mqtt_auth", lambda cli: cli)
    monkeypatch.setattr(me.time, "sleep", lambda s: None)
    monkeypatch.setattr(_FakeBrokerClient, "ERRORS", errors)
    cmd = next(iter(errors))
    assert me._broker([{"command": cmd, "rolename": "devices"}], wait=1.0) is ok


def test_a_deleted_panel_loses_its_account_but_a_device_of_that_name_keeps_its_own(pr):
    sent, pub = pr
    me._save(me.ACCOUNTS, [{"user": "dev-wall", "kind": "panel"}, {"user": "dev-lamp", "kind": "device"}])
    assert me.revoke_panel("lamp") is False and me.revoke_panel("gone") is False
    assert me.revoke_panel("wall") is True
    assert [a["user"] for a in me._load(me.ACCOUNTS)] == ["dev-lamp"]
    assert {"command": "deleteClient", "username": "dev-wall"} in sent[0] and pub == []      # nothing told to a panel that is going


def test_one_board_one_card_the_older_card_and_a_removed_ones_leftovers_move_into_the_new_one(monkeypatch, pr):
    """The same board (its chip's MAC tail ends every yashGen node name) under a new firmware name: the older card - live,
    or removed and still listed under Forgotten - moves into the new one (name, room, rules: migrate_device_key), the live
    old card goes with its account; another board is never touched."""
    sent, _ = pr
    moved, removed = [], []
    monkeypatch.setattr(core, "_mqtt_devices_upsert", lambda e: None)
    monkeypatch.setattr(core, "_register_mqtt_device", lambda e: core.DEVICES.__setitem__(e["id"], {**e, "transport": "mqtt"}))
    monkeypatch.setattr(core, "_mqtt_resubscribe_generic", lambda *a, **k: None)
    monkeypatch.setattr(core, "migrate_device_key", lambda old, new: moved.append((old, new)) or {"rules": 1})

    def remove(dev_id):
        removed.append(dev_id)
        dev = core.DEVICES.pop(dev_id)
        me.on_removed(dev)                                   # what DEVICE_REMOVED runs
        return dev
    monkeypatch.setattr(core, "_mqtt_device_remove", remove)
    monkeypatch.setattr(core, "forgotten", lambda: [{"id": "radar-3f2a1c", "plugin_off": False}, {"id": "lamp-777777", "plugin_off": False}])
    monkeypatch.setattr(me, "_description", lambda node: {"description": DESC})
    old = {"id": "thread-kitchen-3f2a1c", "esphome_node": "thread-kitchen-3f2a1c", "made_by": "pair", "transport": "mqtt", "controls": []}
    other = {"id": "air-888888", "esphome_node": "air-888888", "made_by": "pair", "transport": "mqtt", "controls": []}
    monkeypatch.setitem(core.DEVICES, old["id"], old)
    monkeypatch.setitem(core.DEVICES, other["id"], other)
    monkeypatch.delitem(core.DEVICES, "air-3f2a1c", raising=False)
    me.prepare("thread-kitchen-3f2a1c")
    me.prepare("air-3f2a1c")
    assert me.twins() == {}                                  # one card per board so far (the new one is not made yet)
    me.make_card("air-3f2a1c")
    assert moved == [("thread-kitchen-3f2a1c", "air-3f2a1c"), ("radar-3f2a1c", "air-3f2a1c")]
    assert removed == ["thread-kitchen-3f2a1c"] and "air-888888" in core.DEVICES
    assert "thread-kitchen-3f2a1c" not in (me._load(me.PAIRINGS) or {}) and "air-3f2a1c" in me._load(me.PAIRINGS)
    assert any({"command": "deleteClient", "username": "dev-thread-kitchen-3f2a1c"} in c for c in sent if isinstance(c, list))
    core.DEVICES.pop("air-3f2a1c", None)
    assert me.board_of("thread-kitchen-3f2a1c") == "3f2a1c" and me.board_of("radar-1") == ""


def test_the_twins_already_in_the_house_merge_into_the_card_paired_last(monkeypatch, pr):
    monkeypatch.setattr(core, "migrate_device_key", lambda old, new: {})
    monkeypatch.setattr(core, "forgotten", lambda: [])
    gone = []
    monkeypatch.setattr(core, "_mqtt_device_remove", lambda i: gone.append(i) or core.DEVICES.pop(i))
    for i in ("thread-kitchen-3f2a1c", "air-3f2a1c"):
        monkeypatch.setitem(core.DEVICES, i, {"id": i, "esphome_node": i, "made_by": "pair", "transport": "mqtt", "controls": []})
        me.prepare(i)
    pairs = me._load(me.PAIRINGS)
    pairs["thread-kitchen-3f2a1c"]["paired"], pairs["air-3f2a1c"]["paired"] = 100.0, 200.0
    me._save(me.PAIRINGS, pairs)
    c = core.app
    from fastapi.testclient import TestClient
    t = TestClient(c)
    h = {"Authorization": "Bearer test-token-not-real"}
    r = t.post("/api/pair/twins?dry=true", headers=h)
    assert r.json() == {"boards": {"3f2a1c": {"into": "air-3f2a1c", "from": ["thread-kitchen-3f2a1c"]}}, "done": False} and not gone
    assert t.post("/api/pair/twins", headers=h).json()["done"] and gone == ["thread-kitchen-3f2a1c"] and me.twins() == {}
    core.DEVICES.pop("air-3f2a1c", None)


HOUSE_BOARD = {"device": {"name": "clock", "friendly": "Matrix clock", "chip": "esp32-c3", "board": {"id": "house-node-clock", "kind": "house"}},
               "entities": [{"domain": "sensor", "name": "Uptime", "role": "uptime", "unit": "s", "state_topic": "clock/sensor/uptime/state"},
                            {"domain": "switch", "name": "Power", "state_topic": "clock/switch/power/state"},
                            {"domain": "light", "name": "Matrix", "state_topic": "clock/light/matrix/state"}]}


@pytest.fixture
def kept(pr, monkeypatch, tmp_path):
    """Descriptions kept by fwdesc for: clock (online, no card), off-node (offline), card-node (has a card), paired-node
    (paired here), Bad_Name (not a node name); the broker's retained status per node; the cards made recorded."""
    d = tmp_path / "devices"
    d.mkdir()
    for n in ("clock", "off-node", "card-node", "paired-node", "Bad_Name"):
        (d / f"{n}.json").write_text(json.dumps({"node": n, "hash": "f44be9f26d3e", "description": HOUSE_BOARD}))
    (d / "broken.json").write_text("{not json")
    monkeypatch.setattr(me, "_descriptions", lambda: d)
    online = {"clock/status": "online", "off-node/status": "offline", "card-node/status": "online", "paired-node/status": "online",
              "broken/status": "online"}
    asked = []
    monkeypatch.setattr(core, "_retained_values", lambda topics, timeout=3.0: asked.append(list(topics)) or {t: online[t] for t in topics if t in online})
    monkeypatch.setitem(core.DEVICES, "card-node", {"id": "card-node", "transport": "mqtt", "esphome_node": "card-node", "controls": []})
    me.prepare("paired-node")
    made = []
    monkeypatch.setattr(core, "_mqtt_devices_upsert", lambda e: made.append(dict(e)))
    monkeypatch.setattr(core, "_register_mqtt_device", lambda e: core.DEVICES.__setitem__(e["id"], e))
    monkeypatch.setattr(core, "_mqtt_resubscribe_generic", lambda *a, **k: None)
    yield {"online": online, "made": made, "asked": asked}
    core.DEVICES.pop("clock", None)


def test_a_yashgen_node_online_with_no_card_and_not_paired_is_listed(kept):
    nodes = me.unbound()
    assert nodes == [{"node": "clock", "title": "Matrix clock", "board": "house-node-clock", "chip": "esp32-c3", "hash": "f44be9f26d3e",
                      "category": "switch"}]
    assert kept["asked"] == [["clock/status", "off-node/status"]]           # one broker read for all, only the candidates
    kept["online"]["off-node/status"] = "online"
    assert [n["node"] for n in me.unbound()] == ["clock", "off-node"]


def test_bind_makes_its_card_from_the_description_and_a_later_pairing_takes_it_over(kept, monkeypatch):
    r = me.bind_unpaired("clock", "Kitchen clock")
    assert r == {"ok": True, "id": "clock", "name": "Kitchen clock", "channels": 5, "skipped": []}
    card = kept["made"][0]
    assert card["made_by"] == "pair" and card["esphome_node"] == "clock" and card["category"] == "switch"
    assert card["availability_topic"] == "clock/status" and "_skipped" not in card
    assert [n["node"] for n in me.unbound()] == []                          # it has its card now
    with pytest.raises(HTTPException) as e:
        me.bind_unpaired("clock")
    assert e.value.status_code == 409                                       # one physical thing, one card
    assert me._taken("clock") == ""                                         # a pairing later may take the name and the card
    me.prepare("clock")
    monkeypatch.setattr(me, "_description", lambda node: {"description": HOUSE_BOARD})
    again = me.make_card("clock")
    assert again["name"] == "Kitchen clock" and len(kept["made"]) == 2      # its own card, the person's name kept


@pytest.mark.parametrize("node,status", [("off-node", 409), ("card-node", 409), ("paired-node", 409), ("nobody", 404),
                                         ("Bad_Name", 400), ("../x", 400)])
def test_bind_refuses_an_offline_paired_carded_unknown_or_bad_node(kept, node, status):
    with pytest.raises(HTTPException) as e:
        me.bind_unpaired(node)
    assert e.value.status_code == status and kept["made"] == []


def test_bind_takes_a_tab_and_refuses_a_bad_one_and_the_routes_need_the_house_token(kept):
    from fastapi.testclient import TestClient
    import os
    c = TestClient(core.app)
    house = {"Authorization": "Bearer " + os.environ["DASHBOARD_TOKEN"]}
    assert c.get("/api/pair/unbound").status_code in (401, 403)
    assert c.post("/api/pair/clock/bind", json={}).status_code in (401, 403)
    assert [n["node"] for n in c.get("/api/pair/unbound", headers=house).json()["nodes"]] == ["clock"]
    assert c.post("/api/pair/clock/bind", headers=house, json={"category": "Bad Tab"}).status_code == 400
    r = c.post("/api/pair/clock/bind", headers=house, json={"name": "", "category": "sensor"})
    assert r.status_code == 200 and r.json()["name"] == "Matrix clock" and kept["made"][0]["category"] == "sensor"



CLOCK = json.loads((__import__("pathlib").Path(__file__).parent / "descriptions" / "house_board_clock.json").read_text())


def test_the_clock_fixture_holds_no_secret_and_is_a_valid_description():
    fw = sys.modules["yashome_plugins.fwdesc"]
    assert fw.secret_in(CLOCK["description"]) == ""
    fw.check(CLOCK["description"], "demo-clock")


def test_a_house_board_clock_gets_every_zone_with_colour_and_brightness_its_mode_text_and_a_folded_button():
    card = me.card_from_description("demo-clock", CLOCK)
    by = {c["code"]: c for c in card["controls"]}
    assert [(c["kind"], c["code"]) for c in card["controls"]] == [
        ("sensor", "uptime"), ("sensor", "wifi_signal"), ("sensor", "heap_free"), ("sensor_text", "reset_reason"),
        ("switch", "state_demo_clock"), ("bright", "brightness_demo_clock"), ("color", "color_demo_clock"),
        ("switch", "state_matrix_glow"), ("bright", "brightness_matrix_glow"), ("color", "color_matrix_glow"),
        ("switch", "state_matrix_1_32x8"), ("bright", "brightness_matrix_1_32x8"), ("color", "color_matrix_1_32x8"),
        ("setting_text", "matrix_mode"), ("press", "demo_clock_factory_reset"), ("setting_text", "matrix_text")]
    assert card["_skipped"] == [] and card["category"] == "switch"
    z = [by[f"{k}_demo_clock"] for k in ("state", "brightness", "color")]
    assert {c["state_topic"] for c in z} == {"demo-clock/light/demo_clock/state"}
    assert {c["command_topic"] for c in z} == {"demo-clock/light/demo_clock/command"}        # ESPHome's, beside the state topic
    assert [c["json_key"] for c in z] == ["state", "brightness", "color"] and (z[1]["min"], z[1]["max"]) == (0, 255)
    assert by["matrix_mode"]["command_topic"] == "demo-clock/select/matrix_mode/command" and by["matrix_mode"]["hint"]   # no options known
    assert by["matrix_text"]["command_topic"] == "demo-clock/text/matrix_text/command"
    btn = by["demo_clock_factory_reset"]
    assert btn["payload_press"] == "PRESS" and btn["advanced"] is True and "state_topic" not in btn
    assert by["wifi_signal"]["advanced"] is True and by["uptime"]["advanced"] is True


def test_a_select_with_options_is_an_enum_and_colour_modes_limit_a_light():
    desc = {"device": {"name": "lamp"}, "entities": [
        {"domain": "select", "name": "Mode", "state_topic": "~/select/mode/state", "options": ["Clock", "Glow"]},
        {"domain": "light", "name": "White", "state_topic": "~/light/white/state", "color_modes": ["brightness"]},
        {"domain": "light", "name": "Relay", "state_topic": "~/light/relay/state", "color_modes": ["onoff"]},
        {"domain": "light", "name": "Strip", "state_topic": "~/light/strip/state", "command_topic": "~/light/strip/set",
         "supported_color_modes": ["rgbw"]},
        {"domain": "text", "name": "Note", "state_topic": "~/text/note/state", "max_length": 32}]}
    by = {c["code"]: c for c in me.card_from_description("lamp-0a0b0c", {"description": desc})["controls"]}
    assert by["mode"]["kind"] == "setting_enum" and by["mode"]["range"] == ["Clock", "Glow"]
    assert "brightness_white" in by and "color_white" not in by                    # brightness only
    assert "state_relay" in by and "brightness_relay" not in by and "color_relay" not in by
    assert by["color_strip"]["command_topic"] == "lamp-0a0b0c/light/strip/set"     # its own command topic wins
    assert by["note"]["kind"] == "setting_text" and by["note"]["max"] == 32


class _Cli:
    def is_connected(self):
        return True

    def publish(self, *a, **k):
        return type("R", (), {"rc": 0})()


@pytest.fixture
def clock_card(pr):
    card = me.card_from_description("demo-clock", CLOCK)
    card.pop("_skipped")
    core._register_mqtt_device(card)
    yield card
    core.DEVICES.pop("demo-clock", None)


def test_the_clock_card_drives_the_light_by_json_reads_its_state_and_sends_text_and_press(clock_card, monkeypatch):
    from fastapi.testclient import TestClient
    import os
    pub = []
    monkeypatch.setattr(core, "_mqtt_client", _Cli())
    monkeypatch.setattr(core, "_mqtt_pub", lambda cli, topic, payload=None, retain=False: pub.append((topic, payload)))
    core._handle_mqtt_state("demo-clock", "avail", None, b"online")
    frame = json.dumps({"state": "ON", "color_mode": "rgb", "brightness": 128, "color": {"r": 255, "g": 16, "b": 0}}).encode()
    core._handle_mqtt_state("demo-clock", "ctl", "state_demo_clock", frame)
    core._handle_mqtt_state("demo-clock", "ctl", "brightness_demo_clock", frame)
    core._handle_mqtt_state("demo-clock", "ctl", "color_demo_clock", frame)
    core._handle_mqtt_state("demo-clock", "ctl", "matrix_text", b"1234")
    v = core.get_status("demo-clock")["values"]
    assert v["state_demo_clock"] is True and v["brightness_demo_clock"] == 128 and v["color_demo_clock"] == "#ff1000"
    assert v["matrix_text"] == "1234"                                               # a text stays a text
    core._handle_mqtt_state("demo-clock", "ctl", "color_demo_clock", b"not json")   # a broken frame changes nothing
    assert core.get_status("demo-clock")["values"]["color_demo_clock"] == "#ff1000"
    c = TestClient(core.app)
    h = {"Authorization": "Bearer " + os.environ["DASHBOARD_TOKEN"]}
    cmd = "demo-clock/light/demo_clock/command"
    ctl = lambda code, value: c.post("/api/devices/demo-clock/control", headers=h, json={"code": code, "value": value})
    assert ctl("state_demo_clock", False).status_code == 200
    assert ctl("brightness_demo_clock", 50).status_code == 200
    assert ctl("brightness_demo_clock", 0).status_code == 200
    assert ctl("color_demo_clock", "#00ff80").status_code == 200
    assert ctl("matrix_mode", "Glow").status_code == 200
    assert ctl("matrix_text", "Hello").status_code == 200
    r = ctl("demo_clock_factory_reset", "press")
    assert r.status_code == 200 and r.json()["pressed"] is True
    sent = [(t, json.loads(p) if t == cmd else p) for t, p in pub]
    assert sent == [(cmd, {"state": "OFF"}), (cmd, {"state": "ON", "brightness": 127}), (cmd, {"state": "OFF"}),
                    (cmd, {"state": "ON", "color": {"r": 0, "g": 255, "b": 128}}),
                    ("demo-clock/select/matrix_mode/command", "Glow"), ("demo-clock/text/matrix_text/command", "Hello"),
                    ("demo-clock/button/demo_clock_factory_reset/command", "PRESS")]
    assert "demo_clock_factory_reset" not in core.get_status("demo-clock")["values"]   # a press keeps no value


def test_a_bound_card_follows_its_nodes_new_description_and_keeps_name_room_and_tab(kept, monkeypatch):
    me.bind_unpaired("clock", "Kitchen clock", "sensor")
    first = kept["made"][-1]
    assert first["description_hash"] == "f44be9f26d3e"
    assert me.follow_description("clock") is False                     # the same build: nothing written
    new = json.loads(json.dumps(HOUSE_BOARD))
    new["entities"] += [{"domain": "select", "name": "Mode", "state_topic": "clock/select/mode/state",
                         "command_topic": "clock/select/mode/command", "options": ["Clock", "Glow"]},
                        {"domain": "button", "name": "Reset", "state_topic": "clock/button/clock-reset/state",
                         "command_topic": "clock/button/clock-reset/command"}]
    (me._descriptions() / "clock.json").write_text(json.dumps({"node": "clock", "hash": "721a90cfcb25", "description": new}))
    core.DEVICES["clock"]["room_note"] = "kept"                         # anything of the card beside the channels stays
    assert me.follow_description("clock") is True
    card = kept["made"][-1]
    by = {c["code"]: c for c in card["controls"]}
    assert card["name"] == "Kitchen clock" and card["category"] == "sensor" and card["room_note"] == "kept"
    assert card["description_hash"] == "721a90cfcb25" and by["mode"]["kind"] == "setting_enum" and by["mode"]["range"] == ["Clock", "Glow"]
    assert by["clock_reset"]["command_topic"] == "clock/button/clock-reset/command"
    assert me.follow_description("clock") is False


def test_only_pairs_own_card_follows(kept, monkeypatch):
    monkeypatch.setitem(core.DEVICES, "card-node", {"id": "card-node", "transport": "mqtt", "esphome_node": "card-node", "controls": []})
    assert me.follow_description("card-node") is False                 # a card made by hand or by discovery is never touched
    assert me.follow_description("nobody") is False and kept["made"] == []


def test_fwdesc_has_pairs_card_follow_every_kept_description(monkeypatch):
    fw = sys.modules["yashome_plugins.fwdesc"]
    asked = []
    monkeypatch.setattr(me, "follow_description", lambda node: asked.append(node) or True)
    monkeypatch.setattr(fw, "_load", lambda kind, name: {"hash": "721a90cfcb25"} if kind == "devices" else None)
    monkeypatch.setattr(fw, "_save", lambda kind, name, obj: None)
    fw.process("clock", HOUSE_BOARD, "721a90cfcb25")                   # the same build again (a connect after a restart)
    fw.process("clock", HOUSE_BOARD, "0123456789ab")                   # a new build
    assert asked == ["clock", "clock"]
    monkeypatch.setattr(me, "follow_description", lambda node: (_ for _ in ()).throw(RuntimeError("boom")))
    fw.process("clock", HOUSE_BOARD, "0123456789ab")                   # a card that fails never stops the description
