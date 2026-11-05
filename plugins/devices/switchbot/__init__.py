"""SwitchBot locks (BLE only): a bridge on a host near the lock (host/switchbot-lock.py) or an ESP32 node (yashGen part
switchbot_lock) speaks MQTT on switchbot/<id>/...; this plug-in adds the lock as a generic MQTT device of that shape
(Add -> SwitchBot lock), lists the locks, gives an ESP bridge its lock and keys, and puts the bridge's and the
battery's state on the health page."""
import json
import re
import sys

from fastapi import HTTPException, Request
from pydantic import Field

import app as core

PLUGIN = {"name": "SwitchBot", "version": "1.0.0", "icon": "lock",
          "title": "SwitchBot lock",
          "description": ("A SwitchBot lock through a Bluetooth bridge on a computer near the door: lock, "
                          "unlock, battery, door.")}

MODELS = {"lock": "SwitchBot Lock", "lock_pro": "SwitchBot Lock Pro", "lock_ultra": "SwitchBot Lock Ultra"}
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
LOW_BATTERY = 20
MAC_RE = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$")
KEY_ID_RE = re.compile(r"^[0-9a-f]{2}$")
KEY_RE = re.compile(r"^[0-9a-f]{32}$")
BRIDGES = core.plugin_state_file("switchbot", "bridges.json")   # lock id -> {node, mac, key_id, key}: its ESP bridge (0600)
HIDDEN = "switchbot/+/config"      # the lock keys: only the bridge node's own account reads them (setup/broker.json)
core.DEVICE_FIELDS.append("switchbot")


def entry(lid: str, name: str, model: str) -> dict:
    """The generic MQTT device of a lock behind the bridge; a switch with payload_on LOCKED is what the
    Yash! lock tile and widgets look for. "confirm": the house shows Locked only once the lock says so."""
    b = f"switchbot/{lid}"
    return {"id": lid, "name": name, "transport": "mqtt", "category": "switch", "model": MODELS[model],
            "switchbot": {"model": model},
            "availability_topic": b + "/availability", "payload_online": "online", "payload_offline": "offline",
            "controls": [
                {"kind": "switch", "code": "locked", "label": "Lock", "text_on": "Locked", "text_off": "Unlocked",
                 "confirm": True,
                 "state_topic": b + "/state", "command_topic": b + "/set",
                 "payload_on": "LOCKED", "payload_off": "UNLOCKED"},
                {"kind": "sensor_text", "code": "state", "label": "State", "ro": True, "state_topic": b + "/state"},
                {"kind": "sensor", "code": "battery", "label": "Battery", "unit": "%", "ro": True,
                 "state_topic": b + "/battery"},
                {"kind": "sensor_text", "code": "door", "label": "Door", "ro": True, "state_topic": b + "/door"}]}


def _ours(d) -> bool:
    return isinstance(d, dict) and isinstance(d.get("switchbot"), dict)


def locks() -> list:
    out = []
    for d in list(core.DEVICES.values()):
        if not _ours(d):
            continue
        st = core.get_status(d["id"])
        v = st.get("values") or {}
        out.append({"id": d["id"], "name": d.get("name") or d["id"], "model": d["switchbot"].get("model"),
                    "online": bool(st.get("online")), "state": v.get("state"), "battery": v.get("battery"),
                    "door": v.get("door"), "bridge": (_bridges().get(d["id"]) or {}).get("node")})
    return out


@core.app.get("/api/switchbot")
def switchbot_list():
    """The locks behind a bridge, with what the bridge last told."""
    return locks()


@core.app.get("/api/switchbot/found")
def switchbot_found():
    """The bridges heard on the broker (their retained switchbot/<id>/availability) whose lock is not in the house yet:
    the Add window offers them, so the id is never typed."""
    ids = {t.split("/")[1] for t in core.retained_topics(("switchbot/+/availability",)) if t.count("/") == 2}
    return {"found": sorted(i for i in ids if ID_RE.match(i) and not _ours(core.DEVICES.get(i)))}


class Lock(core.Body):
    name: str = Field("", max_length=40)
    model: str = "lock_ultra"


@core.app.put("/api/switchbot/locks/{lid}")
def switchbot_put(lid: str, body: Lock, request: Request):
    """Add or rename a lock. An existing device of that id is replaced only when it is a SwitchBot lock
    already (ours, or a hand-made entry whose model says SwitchBot: the move from older setups)."""
    core.house_token_only(request)
    if not ID_RE.match(lid):
        raise HTTPException(400, "id: lowercase latin letters, digits, - and _ (it becomes the bridge's topic)")
    if body.model not in MODELS:
        raise HTTPException(400, "model: " + " | ".join(MODELS))
    old = core.DEVICES.get(lid)
    if old is not None and not (_ours(old) or str(old.get("model", "")).startswith("SwitchBot")):   # cutover-compat
        raise HTTPException(409, f"id '{lid}' is taken by another device")
    name = body.name.strip()
    if name:
        name = core.check_name(name, "device", [d.get("name") for k, d in list(core.DEVICES.items()) if k != lid], most=40)
    e = entry(lid, name or lid, body.model)
    core.mqtt_devices_upsert(e)
    core.register_mqtt_device(e)
    core.mqtt_resubscribe_generic()
    if old is not None and old.get("name") != e["name"]:
        core.set_device_name(lid, e["name"])         # one name: the device window shows it, an older rename there yields
    return {"id": lid, "name": e["name"], "model": body.model}


# ---------------------------------------------------------------- an ESP32 node as the lock's bridge

def _bridges() -> dict:
    try:
        b = json.loads(BRIDGES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return b if isinstance(b, dict) else {}


def _save_bridges(b: dict) -> None:
    core.atomic_json_dump(BRIDGES, b)
    BRIDGES.chmod(0o600)


def _pair():
    return sys.modules.get("yashome_plugins.pair")


def _publish(lid: str, rec: dict, model: str, cli=None) -> None:
    """The node's lock (<node>/switchbot/lock) and the lock's config (switchbot/<id>/config), both retained."""
    cli = cli or core.mqtt_client
    cfg = {"model": model, "mac": rec["mac"], "key_id": rec["key_id"], "key": rec["key"]}
    core.mqtt_pub(cli, f"switchbot/{lid}/config", json.dumps(cfg), retain=True)
    core.mqtt_pub(cli, f"{rec['node']}/switchbot/lock", lid, retain=True)


def _release(lid: str, node: str) -> None:
    """The node bridges this lock no more: its lock topic and the keys are emptied, its account loses switchbot/<id>/#."""
    core.mqtt_pub(core.mqtt_client, f"{node}/switchbot/lock", None, retain=True)
    core.mqtt_pub(core.mqtt_client, f"switchbot/{lid}/config", None, retain=True)
    pm = _pair()
    if pm is not None and not pm.grant(node, [f"switchbot/{lid}/#"], give=False):
        core.log.warning(f"[switchbot] {node}: its account keeps switchbot/{lid}/# until its next pairing")


def _hide_keys() -> None:
    """The shared device accounts never read the keys: what setup/broker.json says for the broker's next start,
    told to the running broker too. Remove then add, in one batch (the broker runs it in order, nothing in between):
    the same rule every time. A refused batch may have removed the rule: the adds go once more on their own."""
    pm = core.use("pair")
    if pm is not None:
        kinds = ("publishClientReceive", "subscribePattern")
        add = [{"command": "addRoleACL", "rolename": "devices", "acltype": k, "topic": HIDDEN, "allow": False,
                "priority": 10} for k in kinds]
        if not pm.broker([{"command": "removeRoleACL", "rolename": "devices", "acltype": k, "topic": HIDDEN}
                          for k in kinds] + add):
            ok = pm.broker(add)
            core.log.error(f"[switchbot] key-hiding rule: batch refused, adds sent again: {'restored' if ok else 'STILL MISSING'}")


class BridgeBody(core.Body):
    node: str = Field(..., max_length=28)
    mac: str = Field("", max_length=17)
    key_id: str = Field("", max_length=2)
    key: str = Field("", max_length=32)


@core.app.put("/api/switchbot/locks/{lid}/bridge")
def switchbot_bridge_put(lid: str, body: BridgeBody, request: Request):
    """An ESP32 node paired with the house (yashGen part switchbot_lock) bridges this lock: its account gets switchbot/<id>/#,
    it gets the lock id and the lock's MAC and keys (retained, hidden from other device accounts). Keys left empty: the
    ones the house has for this lock. Stop the host bridge of the lock first (README "ESP32 bridge")."""
    core.house_token_only(request)
    d = core.DEVICES.get(lid)
    if not _ours(d):
        raise HTTPException(404, "no SwitchBot lock of this id")
    pm = _pair()
    if pm is None:
        raise HTTPException(409, "the pair plug-in is off: the bridge node needs its own account")
    node = body.node.strip()
    if node not in (pm._load(pm.PAIRINGS) or {}):
        raise HTTPException(409, f"{node!r} is not a node paired with the house")
    bridges = _bridges()
    old = bridges.get(lid) or {}
    mac = body.mac.strip().upper() or old.get("mac", "")
    kid = body.key_id.strip().lower() or old.get("key_id", "")
    key = body.key.strip().lower() or old.get("key", "")
    if not MAC_RE.match(mac) or not KEY_ID_RE.match(kid) or not KEY_RE.match(key):
        raise HTTPException(400, "mac AA:BB:CC:DD:EE:FF, key_id 2 hex digits, key 32 hex digits (switchbot-get-key.py)")
    if any(lk != lid and b.get("node") == node for lk, b in bridges.items()):
        raise HTTPException(409, f"{node!r} bridges another lock: one lock per node")
    if old.get("node") and old["node"] != node:
        _release(lid, old["node"])
    if not pm.grant(node, [f"switchbot/{lid}/#"]):
        raise HTTPException(503, "the broker did not widen the node's account: try again")
    _hide_keys()
    rec = {"node": node, "mac": mac, "key_id": kid, "key": key}
    bridges[lid] = rec
    _save_bridges(bridges)
    _publish(lid, rec, d["switchbot"].get("model", "lock_ultra"))
    return {"id": lid, "node": node}


@core.app.delete("/api/switchbot/locks/{lid}/bridge")
def switchbot_bridge_delete(lid: str, request: Request):
    """The lock has no ESP bridge any more (the keys stay with the house only if it is given a node again with them)."""
    core.house_token_only(request)
    bridges = _bridges()
    rec = bridges.pop(lid, None)
    if rec is None:
        raise HTTPException(404, "this lock has no ESP bridge")
    _release(lid, rec["node"])
    core.mqtt_pub(core.mqtt_client, f"switchbot/{lid}/availability", "offline", retain=True)
    _save_bridges(bridges)
    return {"id": lid, "node": None}


def _on_connect(cli) -> None:
    for lid, rec in _bridges().items():
        d = core.DEVICES.get(lid)
        if _ours(d):
            _publish(lid, rec, d["switchbot"].get("model", "lock_ultra"), cli)


def _on_event(ev: dict) -> None:
    """A bridge node went offline: its lock is offline too (the node's last will is its own status topic)."""
    if ev.get("kind") != "offline":
        return
    pm, dev = _pair(), core.DEVICES.get(ev.get("device"))
    if pm is None or not isinstance(dev, dict):
        return
    names = pm._levels(dev)
    for lid, rec in _bridges().items():
        if rec.get("node") in names:
            core.mqtt_pub(core.mqtt_client, f"switchbot/{lid}/availability", "offline", retain=True)


core.ON_MQTT_CONNECT.append(_on_connect)
core.ON_EVENT.append(_on_event)


def _battery(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _health() -> list:
    rows = []
    for k in locks():
        rid, bat = "switchbot-" + k["id"], _battery(k["battery"])
        if not k["online"] and k.get("bridge"):
            rows.append(core.health_row(rid, "bad", "SwitchBot lock", "{0}: the bridge or the lock is silent",
                                        "Is the ESP bridge {1} online and near the lock?", (k["id"], k["bridge"])))
        elif not k["online"]:
            rows.append(core.health_row(rid, "bad", "SwitchBot lock", "{0}: the bridge or the lock is silent",
                                        "Is the bridge running on its host?", (k["id"],), cmd="systemctl status switchbot-lock@{0}"))
        elif bat is not None and bat < LOW_BATTERY:
            rows.append(core.health_row(rid, "warn", "SwitchBot lock", "{0}: battery {1}%",
                                        "Change the lock's batteries", (k["id"], bat)))
        else:
            rows.append(core.health_row(rid, "ok", "SwitchBot lock", "{0}", args=(k["id"],)))
    return rows


core.HEALTH_CHECKS.append(_health)
