"""fwdesc: the reader (valid, invalid, oversized, gzip, secret payloads), the three cases, a hash mismatch, the rate limit,
removal clearing the retained topics, and build registration recomputing the hash."""
import base64
import gzip
import json
import sys

import pytest
from fastapi import HTTPException

import app as core

me = sys.modules["yashome_plugins.fwdesc"]


def desc(node="radar-1", extra=None):
    d = {"schema": 1, "fwgen": {"version": "0.4"}, "build": {"hash": "x", "date": "2026-10-18"},
         "device": {"name": node, "topic_prefix": node, "chip": "esp32-c3"},
         "entities": [{"domain": "sensor", "name": "T", "role": "temperature", "state_topic": f"{node}/sensor/t/state"}]}
    d.update(extra or {})
    return d


def wire(d, packed=False):
    raw = json.dumps(d).encode()
    if packed:
        return json.dumps({"enc": "gzip+base64", "data": base64.b64encode(gzip.compress(raw)).decode()}).encode()
    return raw


@pytest.fixture
def fw(monkeypatch, tmp_path):
    monkeypatch.setattr(me, "DATA", tmp_path)
    monkeypatch.setattr(me, "REBUILD_RETRY_S", ())                # the retries: test_a_lost_first_ask_is_retried
    for d in (me._pending, me._want, me._seen, me._asked):
        d.clear()
    me._warned.clear()
    monkeypatch.setattr(me, "_house_secrets", lambda: {"hunter2-secret-value"})
    yield tmp_path


def feed(node, d, h=None, packed=False):
    me.on_node([node, "fwgen", "description"], wire(d, packed), True)
    me.on_node([node, "fwgen", "hash"], (h or me.canonical_hash(d)).encode(), True)


def test_the_hash_is_the_canonical_one_without_build_hash_and_date():
    a = desc()
    b = desc()
    b["build"] = {"hash": "other", "date": "2027-01-01"}
    assert me.canonical_hash(a) == me.canonical_hash(b) and len(me.canonical_hash(a)) == 12
    b["device"]["chip"] = "esp32"
    assert me.canonical_hash(a) != me.canonical_hash(b)
    c = desc()
    del c["build"]["hash"], c["build"]["date"]               # an empty build stays: the same bytes
    assert me.canonical_hash(c) == me.canonical_hash(a)


def test_case_two_then_case_one_and_the_order_of_the_two_topics_does_not_matter(fw):
    d = desc()
    h = me.canonical_hash(d)
    me.on_node(["radar-1", "fwgen", "hash"], h.encode(), True)           # the hash first
    assert not (fw / "devices" / "radar-1.json").exists()
    me.on_node(["radar-1", "fwgen", "description"], wire(d), True)
    rec = json.loads((fw / "devices" / "radar-1.json").read_text())
    assert rec["hash"] == h and rec["state"] == "yash" and rec["build_known"] is False and rec["history"] == []
    me._seen.clear()
    feed("radar-1", d)                                                    # the same hash again: nothing is replaced
    assert json.loads((fw / "devices" / "radar-1.json").read_text())["history"] == []


def test_an_old_pending_description_is_not_paired_with_a_new_hash(fw, monkeypatch):
    old, new = desc(), desc(extra={"modules": [{"uid": "a1"}]})
    me.on_node(["radar-1", "fwgen", "description"], wire(old), True)
    monkeypatch.setattr(me.time, "time", lambda: 1e10)                   # long after: a later connect
    me.on_node(["radar-1", "fwgen", "hash"], me.canonical_hash(new).encode(), True)   # the new hash first
    assert not (fw / "devices" / "radar-1.json").exists()
    me.on_node(["radar-1", "fwgen", "description"], wire(new), True)
    rec = json.loads((fw / "devices" / "radar-1.json").read_text())
    assert rec["hash"] == me.canonical_hash(new) and rec["description"] == new and rec["mismatch"] is False
    assert "radar-1" not in me._pending


def test_a_new_hash_replaces_the_copy_and_keeps_the_old_one_in_the_history(fw):
    feed("radar-1", desc())
    first = me.canonical_hash(desc())
    me._seen.clear()
    d2 = desc(extra={"modules": [{"uid": "a1"}]})
    feed("radar-1", d2)
    rec = json.loads((fw / "devices" / "radar-1.json").read_text())
    assert rec["hash"] == me.canonical_hash(d2) and rec["history"][0]["hash"] == first


def test_gzip_wrapper_is_read_and_a_bomb_is_not(fw):
    feed("radar-1", desc(), packed=True)
    assert (fw / "devices" / "radar-1.json").exists()
    big = {"enc": "gzip+base64", "data": base64.b64encode(gzip.compress(b'{"a":"' + b"0" * 200000 + b'"}')).decode()}
    assert len(json.dumps(big)) < me.MAX_WIRE
    with pytest.raises(ValueError):
        me.decode(json.dumps(big).encode())


@pytest.mark.parametrize("bad", [b"not json", b"[1]", b'{"schema": "1"}', b"x" * 30000,
                                 json.dumps({"enc": "gzip+base64", "data": "!!"}).encode()])
def test_invalid_payloads_store_nothing(fw, bad):
    me.on_node(["radar-1", "fwgen", "description"], bad, True)
    me.on_node(["radar-1", "fwgen", "hash"], b"3f9a1c07be52", True)
    assert not (fw / "devices" / "radar-1.json").exists()


def test_another_nodes_prefix_a_bad_hash_and_a_foreign_topic_are_refused(fw):
    d = desc("radar-1")
    me.on_node(["radar-2", "fwgen", "description"], wire(d), True)       # names radar-1, arrives under radar-2
    me.on_node(["radar-2", "fwgen", "hash"], me.canonical_hash(d).encode(), True)
    me.on_node(["radar-1", "fwgen", "hash"], b"NOT-A-HASH", True)
    me.on_node(["Bad Node", "fwgen", "hash"], b"3f9a1c07be52", True)
    me.on_node(["radar-1", "fwgen", "other"], b"x", True)
    assert not list((fw / "devices").glob("*.json")) if (fw / "devices").exists() else True


def test_the_secrets_file_counts_by_key_name_and_a_missing_one_is_said(tmp_path, monkeypatch):
    f = tmp_path / "secrets.yaml"
    f.write_text("wifi_password: \"correct-horse-battery\"\nmqtt_host: 192.0.2.20\nota_password: abcdef123\n# api_key: commentedout\n")
    monkeypatch.setattr(me, "SECRETS_FILE", str(f))
    vals, why = me._secrets_from_file()
    assert vals == {"correct-horse-battery", "abcdef123"} and why == ""
    assert me.secret_in({"broker": "192.0.2.20"}, vals) == ""            # not a secret: allowed
    assert "house secret" in me.secret_in({"x": "abcdef123"}, vals)
    monkeypatch.setattr(me, "SECRETS_FILE", str(tmp_path / "missing.yaml"))
    vals2, why2 = me._secrets_from_file()
    assert vals2 == set() and "FileNotFoundError" in why2
    assert me._health()                                                     # the health page says it


def test_mac_suffix_accepts_the_name_with_its_hex_tail_and_nothing_else():
    d = {"schema": 1, "device": {"name": "air", "mac_suffix": True}}
    for ok in ("air", "air-3f2a1c"):
        me.check(d, ok)
    for bad in ("air-3F2A1C", "air-3f2a1", "air-3f2a1cd", "airx-3f2a1c", "other", "air-3f2a1c-1"):
        with pytest.raises(ValueError):
            me.check(d, bad)
    for no in ({"name": "air"}, {"name": "air", "mac_suffix": False}, {"name": "air", "mac_suffix": "yes"}):
        with pytest.raises(ValueError):                                   # no topic_prefix and no mac_suffix: refused as before
            me.check({"schema": 1, "device": no}, "air")
    me.check({"schema": 1, "device": {"name": "air", "topic_prefix": "air-7"}}, "air-7")


def test_with_mac_suffix_the_state_topics_start_with_tilde_and_are_expanded():
    d = {"schema": 1, "device": {"name": "air", "mac_suffix": True},
         "entities": [{"name": "CO2", "state_topic": "~/sensor/co2/state"}, {"name": "No topic"}]}
    me.check(d, "air-3f2a1c")
    assert me._topics_of(d, "air-3f2a1c") == {"air-3f2a1c/sensor/co2/state"}
    for bad in ("air/sensor/co2/state", "sensor/co2/state", "~sensor/co2/state", 5):
        with pytest.raises(ValueError):
            me.check({**d, "entities": [{"name": "CO2", "state_topic": bad}]}, "air")
    plain = {"schema": 1, "device": {"name": "air", "topic_prefix": "air"}, "entities": [{"state_topic": "air/sensor/x/state"}]}
    me.check(plain, "air")                                                 # without mac_suffix topics stay full
    assert me._topics_of(plain, "air") == {"air/sensor/x/state"}


def test_a_mac_suffix_description_matches_its_card_and_the_window_sees_real_topics(fw, monkeypatch):
    d = {"schema": 1, "device": {"name": "air", "mac_suffix": True},
         "entities": [{"name": "CO2", "state_topic": "~/sensor/co2/state"}]}
    card = {"id": "air1", "transport": "mqtt", "controls": [{"code": "co2", "state_topic": "air-3f2a1c/sensor/co2/state"}]}
    monkeypatch.setitem(core.DEVICES, "air1", card)
    feed("air-3f2a1c", d)
    rec = json.loads((fw / "devices" / "air-3f2a1c.json").read_text())
    assert rec["changes"] == {} and rec["card_gap"]["missing"] == []          # a first description: no change; nothing the card lacks once "~" is the prefix
    out = me.describe(card)
    assert out["description"]["entities"][0]["state_topic"] == "air-3f2a1c/sensor/co2/state"
    assert rec["description"]["entities"][0]["state_topic"] == "~/sensor/co2/state"   # the stored copy keeps what the hash covers


def test_secrets_are_refused_by_key_and_by_value(fw):
    for extra in ({"wifi": {"password": "abcdef"}}, {"mqtt": {"api_key": "zzzzzzzz"}}, {"note": "hunter2-secret-value"},
                  {"net": {"ssid": "home"}}):
        me._pending.clear()
        me.on_node(["radar-1", "fwgen", "description"], wire(desc(extra=extra)), True)
        assert "radar-1" not in me._pending
    assert me.secret_in(desc()) == ""


def test_a_hash_that_does_not_match_its_description_is_stored_but_flagged(fw):
    feed("radar-1", desc(), h="0" * 12)
    assert json.loads((fw / "devices" / "radar-1.json").read_text())["mismatch"] is True


def test_the_rate_limit_ignores_a_repeat_within_ten_seconds(fw):
    d = desc()
    feed("radar-1", d)
    before = (fw / "devices" / "radar-1.json").read_text()
    me.on_node(["radar-1", "fwgen", "hash"], me.canonical_hash(d).encode(), True)
    assert (fw / "devices" / "radar-1.json").read_text() == before


def test_the_window_cases(fw, monkeypatch):
    dev = {"id": "r1", "transport": "mqtt", "esphome_node": "radar-1", "controls": []}
    assert me.describe(dev)["case"] == 3                                  # no hash topic ever seen
    d = desc()
    feed("radar-1", d)
    out = me.describe(dev)
    assert out["case"] == 2 and out["build"] == {"known": False} and out["hash"] == me.canonical_hash(d)
    monkeypatch.setattr(me.time, "time", lambda: 9e12)                    # long after: the plain "known build" line
    assert me.describe(dev)["case"] == 1


def test_removal_clears_both_retained_topics_and_the_copy(fw, monkeypatch):
    sent = []
    monkeypatch.setattr(core, "_mqtt_pub", lambda cli, topic, payload=None, retain=False: sent.append((topic, payload, retain)))
    monkeypatch.setattr(core, "_mqtt_client", object())
    ha = ["homeassistant/sensor/radar-1/temp/config", "homeassistant/switch/radar-1/relay/config", "homeassistant/sensor/radar-10/temp/config"]
    monkeypatch.setattr(core, "_retained_topics", lambda filters, listen=2.5: list(ha))        # what the broker replays for the filter
    feed("radar-1", desc())
    me.on_removed({"id": "r1", "transport": "mqtt", "esphome_node": "radar-1", "controls": []})
    assert ("radar-1/fwgen/description", None, True) in sent and ("radar-1/fwgen/hash", None, True) in sent
    assert {t for t, p, r in sent if t.startswith("homeassistant/")} == set(ha[:2])            # its own HA configs, not radar-10's
    assert not (fw / "devices" / "radar-1.json").exists()


def test_registration_recomputes_the_hash_and_is_idempotent(fw, monkeypatch):
    monkeypatch.setattr(core, "is_house_token", lambda headers: True)
    from types import SimpleNamespace
    req = SimpleNamespace(headers={}, method="POST", url=SimpleNamespace(path="/api/fwgen/builds"))
    d = desc()
    h = me.canonical_hash(d)
    ok = me.register_build(me.BuildBody(hash=h, date="2026-10-18", fwgen={"version": "0.4"}, description=d, svg="<svg></svg>"), req)
    assert ok == {"ok": True, "known": False}
    assert me.register_build(me.BuildBody(hash=h, description=d), req) == {"ok": True, "known": True}
    assert me.get_build(h, req)["svg"] == "<svg></svg>"
    with pytest.raises(HTTPException) as e:
        me.register_build(me.BuildBody(hash="0" * 12, description=d), req)
    assert e.value.status_code == 400
    for bad in ("<svg><script>x</script></svg>", '<svg><a href="http://x"/></svg>', "<svg onload=\"x()\"></svg>"):
        with pytest.raises(HTTPException):
            me.register_build(me.BuildBody(hash=h, description=desc(extra={"n": bad[:3]}), svg=bad), req)
    with pytest.raises(HTTPException):
        me.register_build(me.BuildBody(hash=me.canonical_hash(desc(extra={"wifi": {"password": "abcdef"}})),
                                       description=desc(extra={"wifi": {"password": "abcdef"}})), req)


def test_only_the_house_or_the_builder_may_register(fw, monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setenv("FWGEN_BUILDER_TOKEN", "builder-token-0123456789")
    assert me._builder_token("builder-token-0123456789", "POST", "/api/fwgen/builds")
    assert me._builder_token("builder-token-0123456789", "GET", "/api/fwgen/builds/3f9a1c07be52")
    assert not me._builder_token("builder-token-0123456789", "POST", "/api/devices/x/control")
    assert not me._builder_token("wrong", "POST", "/api/fwgen/builds")
    monkeypatch.setattr(core, "is_house_token", lambda headers: False)
    req = SimpleNamespace(headers={"authorization": "Bearer nope"}, method="POST", url=SimpleNamespace(path="/api/fwgen/builds"))
    with pytest.raises(HTTPException) as e:
        me.get_build("3f9a1c07be52", req)
    assert e.value.status_code == 403


def test_a_hand_written_card_gets_a_calm_gap_and_only_a_real_change_an_alarm(fw, monkeypatch):
    card = {"id": "r1", "transport": "mqtt", "controls": [{"code": "t", "state_topic": "radar-1/sensor/t/state"}]}
    monkeypatch.setitem(core.DEVICES, "r1", card)
    d1 = desc("radar-1")
    d1["entities"] = [{"state_topic": "radar-1/sensor/t/state"}, {"state_topic": "radar-1/sensor/u/state"}]
    feed("radar-1", d1)
    rec = json.loads((fw / "devices" / "radar-1.json").read_text())
    assert rec["changes"] == {} and rec["card_gap"]["missing"] == ["radar-1/sensor/u/state"]      # an offer, no alarm
    me._seen.clear()
    d2 = copy_of(d1)
    d2["entities"].append({"state_topic": "radar-1/sensor/v/state"})
    d2["modules"] = [{"uid": "x"}]
    feed("radar-1", d2)
    rec = json.loads((fw / "devices" / "radar-1.json").read_text())
    assert rec["changes"] == {"added": ["radar-1/sensor/v/state"], "removed": []}


def copy_of(d):
    return json.loads(json.dumps(d))


def test_an_old_record_and_the_gap_on_read(fw, monkeypatch):
    card = {"id": "r1", "transport": "mqtt", "esphome_node": "radar-1", "controls": [{"code": "t", "state_topic": "radar-1/sensor/t/state"}]}
    monkeypatch.setitem(core.DEVICES, "r1", card)
    d = desc("radar-1")
    d["entities"] = [{"state_topic": "radar-1/sensor/t/state"}, {"state_topic": "radar-1/sensor/u/state"}]
    old = {"node": "radar-1", "state": "yash", "hash": me.canonical_hash(d), "description": d, "received": 1.0, "seen": 1.0, "mismatch": False,
           "build_known": True, "history": [], "changes": {"added": ["x"] * 7, "removed": ["y"] * 18, "device": "r1"}}     # before the rule: no "v"
    (fw / "devices").mkdir(parents=True, exist_ok=True)
    (fw / "devices" / "radar-1.json").write_text(json.dumps(old))
    out = me.describe(card)
    assert out["changes"] == {} and out["card_gap"]["missing"] == ["radar-1/sensor/u/state"]


def test_a_node_with_a_description_is_ignored_by_discovery(monkeypatch):
    monkeypatch.setattr(me, "_load", lambda kind, name: {"v": 2} if (kind, name) == ("devices", "air-3f2a1c") else None)
    assert me.discovery_ignore({"espname", "air-3f2a1c"}) and not me.discovery_ignore({"plain", "Bad Name"})
    assert me.discovery_ignore in core.DISCOVERY_IGNORE


def test_a_device_this_house_paired_makes_its_own_build_record_and_another_does_not(fw, monkeypatch):
    """No builder registration needed: the description of a device the house paired itself becomes its build record;
    an unpaired device stays "not from this house", and a description that does not match its hash never counts."""
    import types
    monkeypatch.setitem(core.PROVIDED, "pair", types.SimpleNamespace(ota_password=lambda n: "x" if n == "node-a" else None))
    d = desc("node-a")
    feed("node-a", d)
    assert json.loads((fw / "devices" / "node-a.json").read_text())["build_known"] is True
    assert json.loads((fw / "builds" / f"{me.canonical_hash(d)}.json").read_text())["from"] == "paired device"
    e = desc("node-b", {"entities": []})
    feed("node-b", e)
    assert json.loads((fw / "devices" / "node-b.json").read_text())["build_known"] is False
    f = desc("node-a", {"entities": []})
    me._seen.clear()
    feed("node-a", f, h="0123456789ab")                                  # not its own hash: no record from it
    assert not (fw / "builds" / "0123456789ab.json").exists()


def test_other_plug_ins_ask_whether_a_node_is_described_and_get_its_topics_expanded(fw, monkeypatch):
    d = desc("air", {"device": {"name": "air", "mac_suffix": True},
                     "entities": [{"domain": "number", "role": "radar_timeout", "state_topic": "~/number/t/state", "command_topic": "~/number/t/command"}]})
    assert me.known("air-0a0b0c") is False and me.known("../x") is False
    feed("air-0a0b0c", d)
    assert me.known("air-0a0b0c") is True
    node, got = me.description_of({"id": "air", "esphome_node": "air-0a0b0c", "controls": []})
    assert node == "air-0a0b0c" and got["entities"][0]["command_topic"] == "air-0a0b0c/number/t/command"
    assert got["entities"][0]["state_topic"] == "air-0a0b0c/number/t/state"
    assert me._load("devices", "air-0a0b0c")["description"]["entities"][0]["command_topic"] == "~/number/t/command"   # the copy stays as sent
    assert me.description_of({"id": "x", "controls": []}) == (None, None)


# ---- rebuild bundles (fwgen docs/rebuild-bundle.md)
def bundle(name="presence", h="abcdef012345", bid="0123456789ab", sealed=True, extra=None):
    body = {"v": 1, "name": name, "build": {"hash": h, "id": bid}, "role": {"transport": "thread"},
            "device_yaml": f"name: {name}\n", "yaml": "ota:\n- password: !secret ota_password\n",
            "sealed": {"alg": "A256GCM", "kid": "0badc0de", "nonce": "AAAA", "ct": "BBBB"} if sealed else None}
    body.update(extra or {})
    data = base64.b64encode(gzip.compress(json.dumps(body).encode())).decode()
    return json.dumps({"fwrb": 1, "name": name, "hash": h, "id": bid, "enc": "gzip+base64", "data": data}).encode()


def test_a_new_build_asks_for_its_rebuild_bundle_once_and_keeps_the_answer(fw, monkeypatch):
    sent = []
    monkeypatch.setattr(core, "_mqtt_pub", lambda cli, topic, payload=None, retain=False: sent.append((topic, payload, retain)))
    monkeypatch.setattr(core, "_mqtt_client", object())
    d = desc("presence-abc123")
    feed("presence-abc123", d)
    assert sent == [("presence-abc123/fwgen/rebuild/get", "1", False)]
    me._seen.clear()
    feed("presence-abc123", d)                                            # a reconnect within the hour: not asked again
    assert len(sent) == 1
    h = me.canonical_hash(d)
    me.on_node(["presence-abc123", "fwgen", "rebuild"], bundle(h=h), False)
    rec = me.rebuild_of("presence-abc123")
    assert rec["hash"] == h and rec["id"] == "0123456789ab" and rec["sealed"] and rec["kid"] == "0badc0de"
    assert rec["line"] == bundle(h=h).decode() and rec["role"] == {"transport": "thread"} and not rec["empty"]
    me._asked.clear()
    me._seen.clear()
    feed("presence-abc123", d)                                            # its bundle is kept: never asked again
    assert len(sent) == 1


def test_rebuild_bundles_refused_kept_empty_and_removed(fw, monkeypatch):
    monkeypatch.setattr(core, "_mqtt_pub", lambda cli, topic, payload=None, retain=False: None)
    monkeypatch.setattr(core, "_mqtt_client", object())
    put = lambda node, raw: me.on_node([node, "fwgen", "rebuild"], raw, False)
    put("presence-abc123", bundle(name="other-node"))                  # another device's bundle
    put("presence-abc123", bundle(extra={"yaml": "password: hunter2-secret-value\n"}))   # a house secret in the open
    put("presence-abc123", b"x" * (me.REBUILD_MAX_WIRE + 1))
    put("presence-abc123", b'{"fwrb":1,"enc":"gzip+base64","data":"!!"}')
    bomb = base64.b64encode(gzip.compress(b" " * (me.REBUILD_MAX_DECODED + 10))).decode()
    put("presence-abc123", json.dumps({"fwrb": 1, "name": "presence", "enc": "gzip+base64", "data": bomb}).encode())
    assert me.rebuild_of("presence-abc123") is None
    put("presence-abc123", b'{"fwrb":1,"name":"presence","empty":true}')
    assert me.rebuild_of("presence-abc123")["empty"] is True
    put("presence-abc123", bundle(sealed=False))
    assert me.rebuild_of("presence-abc123")["sealed"] is False
    me.on_node(["presence-abc123", "fwgen", "rebuild", "get"], b"1", False)  # the house's own ask: not a bundle
    assert me.rebuild_of("presence-abc123")["sealed"] is False
    feed("presence-abc123", desc("presence-abc123"))
    me.on_removed({"id": "k", "transport": "mqtt", "esphome_node": "presence-abc123", "controls": []})
    assert me.rebuild_of("presence-abc123") is None


def test_a_new_build_within_the_hour_is_asked_at_once(fw, monkeypatch):
    sent = []
    monkeypatch.setattr(core, "_mqtt_pub", lambda cli, topic, payload=None, retain=False: sent.append(topic))
    monkeypatch.setattr(core, "_mqtt_client", object())
    feed("presence-abc123", desc("presence-abc123"))                     # the old firmware: asked, never answers
    me._seen.clear()
    feed("presence-abc123", desc("presence-abc123", extra={"modules": [{"uid": "a1"}]}))   # reflashed minutes later
    assert sent == ["presence-abc123/fwgen/rebuild/get"] * 2


def test_a_lost_first_ask_is_retried_until_the_bundle_comes(fw, monkeypatch):
    sent, timers = [], []
    monkeypatch.setattr(core, "_mqtt_pub", lambda cli, topic, payload=None, retain=False: sent.append(topic))
    monkeypatch.setattr(core, "_mqtt_client", object())
    monkeypatch.setattr(me, "REBUILD_RETRY_S", (30.0, 120.0))

    class Timer:                                                          # run by hand, in order
        def __init__(self, delay, fn, args):
            timers.append((delay, fn, args))
        def start(self):
            pass
    monkeypatch.setattr(me.threading, "Timer", Timer)
    d = desc("presence-abc123")
    feed("presence-abc123", d)
    assert sent == ["presence-abc123/fwgen/rebuild/get"] and [t[0] for t in timers] == [30.0, 120.0]
    timers[0][1](*timers[0][2])                                           # 30 s: still no bundle -> asked again
    assert len(sent) == 2
    me.on_node(["presence-abc123", "fwgen", "rebuild"], bundle(h=me.canonical_hash(d)), False)
    timers[1][1](*timers[1][2])                                           # 120 s: the bundle came -> not asked
    assert len(sent) == 2
