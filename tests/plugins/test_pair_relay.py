"""pair through the house's relays: only while the pairing window is open, a find that every relay scans for, a relay
node only with its own broker account, the loudest ready relay first and the host last, no Wi-Fi in a node's form, a
device's own refusal stops the round; the relay's answer on <node>/provision/pair_result."""
import json
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import app as core

me = sys.modules["yashome_plugins.pair"]
pv = sys.modules["yashome_plugins.provision"]
REQ = SimpleNamespace(headers={})
MAC = "00:11:22:33:44:55"                  # the placeholder (the fake scan says it is an Espressif one)


def scan_report(*cands, ssid="air-setup", secured=True, conflict=False, bssids=(MAC,)):
    return {"aps": [{"ssid": ssid, "node": ssid[:-6], "setup": True, "secured": secured, "conflict": conflict,
                     "bssids": list(bssids), "espressif": {b: True for b in bssids},
                     "candidates": [{"via": v, "rssi": r} for v, r in cands]}],
            "relays": [{"node": "relay-a"}], "server": {"configured": True}}


@pytest.fixture
def rl(monkeypatch, tmp_path):
    monkeypatch.setattr(me, "ACCOUNTS", tmp_path / "mqtt_accounts.json")
    monkeypatch.setattr(me, "PAIRINGS", tmp_path / "pairings.json")
    monkeypatch.setattr(me, "_broker", lambda commands, wait=5.0: True)
    monkeypatch.setattr(me, "_persist", lambda: None)
    monkeypatch.setattr(core, "_house_token_only", lambda request: None)
    monkeypatch.setattr(core, "node_broker_host", lambda request: ("192.0.2.5", ""))
    monkeypatch.setattr(core, "node_broker_port", lambda: 1883)
    monkeypatch.setattr(me, "_finish", lambda node: None)
    monkeypatch.setenv("HOUSE_WIFI_SSID", "house-net")
    monkeypatch.setenv("HOUSE_WIFI_PASSWORD", "wifi-pw-not-real")
    monkeypatch.setitem(me._window, "until", 0.0)
    monkeypatch.setitem(me._window, "found", {})
    monkeypatch.setattr(pv, "_relays", {"relay-a": {}, "relay-b": {}, "shared-c": {}})
    monkeypatch.setattr(pv, "_host_there", lambda: True)
    host, nodes = [], []
    monkeypatch.setattr(me, "_host_call", lambda body, timeout: host.append(body) or {"ok": True, "reply": {"node": "air"}})
    monkeypatch.setattr(pv, "pair_via_node", lambda n, ap, bssid, code, form: nodes.append((n, ap, bssid, code, form))
                        or {"ok": True, "detail": f"{n}: ok", "reply": {"node": "air", "hash": "ab"}})
    for n in ("relay-a", "relay-b"):
        me.make_account(n, kind="relay")
    return host, nodes


def test_without_the_window_nothing_scans_or_pairs(rl, monkeypatch):
    monkeypatch.setattr(pv, "_scan", lambda: pytest.fail("scanned with the window closed"))
    for call in (lambda: me.pair_find(REQ), lambda: me.pair_start(me.StartBody(ap="air-setup", code="ABCD2345"), REQ)):
        with pytest.raises(HTTPException) as e:
            call()
        assert e.value.status_code == 409 and "pairing window" in e.value.detail
    assert rl == ([], [])


def test_the_window_opens_for_ten_minutes_and_closing_forgets_the_find(rl, monkeypatch):
    out = me.pair_window_set(me.WindowBody(open=True), REQ)
    assert out["open"] and 590 <= out["left"] <= 600
    monkeypatch.setattr(pv, "_scan", lambda: scan_report(("relay-a", -50)))
    me.pair_find(REQ)
    assert me._window["found"]
    assert me.pair_window_set(me.WindowBody(open=False), REQ) == {"open": False, "left": 0}
    assert me._window["found"] == {}


def test_find_lists_yash_setup_aps_and_who_is_ready_to_pair(rl, monkeypatch):
    me.pair_window_set(me.WindowBody(open=True), REQ)
    monkeypatch.setattr(pv, "_scan", lambda: scan_report(("relay-a", -60), ("shared-c", -40), ("server", -70)))
    (dev,) = me.pair_find(REQ)["devices"]
    assert dev["ap"] == "air-setup" and dev["node"] == "air" and dev["bssid"] == MAC and dev["espressif"] is True
    ready = {r["via"]: r["ready"] for r in dev["relays"]}
    assert ready == {"relay-a": True, "shared-c": False, "server": True}      # shared-c has no own account
    for bad in (dict(secured=False), dict(conflict=True), dict(bssids=(MAC, "AA:BB:CC:DD:EE:FF"))):
        monkeypatch.setattr(pv, "_scan", lambda b=bad: scan_report(("relay-a", -60), **b))
        assert me.pair_find(REQ)["devices"] == []


def test_auto_goes_through_the_loudest_ready_relay_with_no_wifi_in_the_form(rl, monkeypatch):
    host, nodes = rl
    me.pair_window_set(me.WindowBody(open=True), REQ)
    monkeypatch.setattr(pv, "_scan", lambda: scan_report(("relay-b", -70), ("relay-a", -45), ("shared-c", -30), ("server", -80)))
    me.pair_find(REQ)
    out = me.pair_start(me.StartBody(ap="air-setup", code="abcd2345", via="auto"), REQ)
    assert out["ok"] and out["hash"] == "ab" and host == []
    (n, ap, bssid, code, form) = nodes[0]
    assert (n, ap, bssid, code) == ("relay-a", "air-setup", MAC, "ABCD2345")
    assert "ssid" not in form and "wifi_password" not in form and form["mqtt_user"] == "dev-air"


def test_a_busy_relay_hands_over_and_a_device_refusal_stops_the_round(rl, monkeypatch):
    host, nodes = rl
    me.pair_window_set(me.WindowBody(open=True), REQ)
    monkeypatch.setattr(pv, "_scan", lambda: scan_report(("relay-a", -45), ("relay-b", -60)))
    me.pair_find(REQ)
    answers = iter([{"ok": False, "busy": True, "detail": "relay-a is busy"}, {"ok": False, "detail": "relay-b: no answer"}])
    monkeypatch.setattr(pv, "pair_via_node", lambda *a: nodes.append(a[0]) or next(answers))
    out = me.pair_start(me.StartBody(ap="air-setup", code="ABCD2345", via="auto"), REQ)
    assert nodes == ["relay-a", "relay-b"] and len(host) == 1 and out["ok"]   # both failed to deliver: the host did
    nodes.clear(), host.clear()
    monkeypatch.setattr(pv, "_scan", lambda: scan_report(("relay-a", -45), ("relay-b", -60), ssid="bee-setup"))
    me.pair_find(REQ)
    monkeypatch.setattr(pv, "pair_via_node", lambda *a: nodes.append(a[0]) or {"ok": False, "answered": True, "detail": "HTTP 403"})
    with pytest.raises(HTTPException) as e:
        me.pair_start(me.StartBody(ap="bee-setup", code="ABCD2345", via="auto"), REQ)
    assert e.value.status_code == 409 and nodes == ["relay-a"] and host == []   # the device said no: nobody else asks it
    assert me.ota_password("bee") is None                                       # and no account is left behind


def test_a_named_relay_needs_its_own_account_and_the_mac_of_the_find(rl):
    me.pair_window_set(me.WindowBody(open=True), REQ)
    with pytest.raises(HTTPException) as e:
        me.pair_start(me.StartBody(ap="air-setup", code="ABCD2345", via="shared-c", bssid=MAC), REQ)
    assert e.value.status_code == 409 and "own broker account" in e.value.detail
    with pytest.raises(HTTPException) as e:
        me.pair_start(me.StartBody(ap="air-setup", code="ABCD2345", via="relay-a"), REQ)
    assert e.value.status_code == 400 and "bssid" in e.value.detail


def test_a_relay_account_reads_only_its_own_recovery_topics(rl):
    a = next(x for x in me._load(me.ACCOUNTS) if x["user"] == "dev-relay-a")
    assert a["kind"] == "relay" and a["topics"] == ["relay-a/#", "provision/seen/relay-a", "provision/relay-a/result"]
    assert a["read"] == ["provision/scan", "provision/relay-a/do"]
    with pytest.raises(HTTPException) as e:
        me.make_account("stranger", kind="relay")
    assert e.value.status_code == 409


def test_a_relay_answer_is_matched_by_its_attempt(monkeypatch):
    sent = []
    monkeypatch.setattr(core, "_mqtt_pub", lambda cli, topic, payload=None, retain=False: sent.append((topic, payload)))
    monkeypatch.setattr(core, "_mqtt_client", object())
    monkeypatch.setattr(pv, "RELAY_POLL_S", 0.01)

    def answer():
        while not sent:
            time.sleep(0.01)
        topic, payload = sent[0]
        ap, bssid, code, attempt, form = payload.split("|", 4)
        pv._on_node_topic(["relay-a", "provision", "pair_result"],
                          json.dumps({"id": "old", "ap": ap, "ok": False, "status": 0, "detail": "a late one"}).encode(), False)
        pv._on_node_topic(["relay-a", "provision", "pair"], b"ap|x|y|z|form", False)        # its own command: ignored
        pv._on_node_topic(["relay-a", "provision", "pair_result"],
                          json.dumps({"id": attempt, "ap": ap, "ok": True, "status": 200, "detail": "took it",
                                      "reply": json.dumps({"node": "air", "hash": "ab"})}).encode(), False)
    threading.Thread(target=answer, daemon=True).start()
    out = pv.pair_via_node("relay-a", "air-setup", MAC, "ABCD2345", {"code": "ABCD2345", "mqtt_password": "p&q"})
    assert out == {"ok": True, "answered": True, "detail": "relay-a: took it", "reply": {"node": "air", "hash": "ab"}}
    topic, payload = sent[0]
    assert topic == "relay-a/provision/pair" and payload.endswith("code=ABCD2345&mqtt_password=p%26q")
