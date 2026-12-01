"""Pairing a fwgen device, the house side (docs/pairing.md): a broker account of its own with a narrow ACL, made and revoked
at run time through the broker's dynamic security, and the device's own OTA password kept by the house."""
import json
import os
import queue
import re
import secrets
import subprocess
import sys
import threading
import time

from fastapi import HTTPException, Request

import app as core

PLUGIN = {"name": "Device pairing", "version": "0.1.0", "icon": "link",
          "title": "Device pairing",
          "description": ("Gives a yashGen device its own broker account, the Wi-Fi and its update password "
                          "when it is paired.")}

NODE_RE = re.compile(r"[a-z][a-z0-9_-]{0,27}")          # "dev-" + node must fit the 32 characters of a broker user
HW_RE = re.compile(r"-([0-9a-f]{6})$")                  # a yashGen node name ends with its chip's MAC tail: the board
ACCOUNTS = core.plugin_state_file("pair", "mqtt_accounts.json")      # {user, password, topics, read}: what mkpasswd writes at a start
MOVED = core.plugin_state_file("pair", "moved.json")                 # node -> when the person said it moved to another house
PAIRINGS = core.plugin_state_file("pair", "pairings.json")           # node -> {user, ota_password, house_id, state, made}
READABLE = ("home/clock/#", "home/weather")             # the only house topics a device account may be given to read
UNPAIR_WAIT_S = 3.0
_lock = threading.RLock()


def _load(path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _save(path, data) -> None:
    core.atomic_json_dump(path, data, ensure_ascii=False)
    os.chmod(path, 0o600)


def _acls(a: dict) -> list:
    rw = ("publishClientSend", "publishClientReceive", "subscribePattern", "unsubscribePattern")
    ro = ("publishClientReceive", "subscribePattern", "unsubscribePattern")
    return ([{"acltype": k, "topic": t, "allow": True, "priority": 0} for t in a["topics"] for k in rw]
            + [{"acltype": k, "topic": t, "allow": True, "priority": 0} for t in a["read"] for k in ro])


def _broker(commands: list, wait: float = 5.0) -> bool:
    """Tell the running broker (dynamic security) and wait for ITS answers; a delete or remove of something gone counts as done."""
    if core.paho is None:
        return False
    ids = [secrets.token_hex(6) for _ in commands]
    sent = [{**c, "correlationData": i} for c, i in zip(commands, ids)]
    box, got = queue.Queue(), {}
    cli = core.paho.Client(core.paho.CallbackAPIVersion.VERSION2, client_id=f"pair-acct-{secrets.token_hex(3)}")
    cli.on_message = lambda c, u, m: box.put(m.payload)
    try:
        core.mqtt_auth(cli).connect(core.MQTT_HOST, core.MQTT_PORT, keepalive=10)
        cli.subscribe("$CONTROL/dynamic-security/v1/response", qos=1)
        cli.loop_start()
        time.sleep(0.3)                                     # the SUBACK before the command
        cli.publish("$CONTROL/dynamic-security/v1", json.dumps({"commands": sent}), qos=1)
        deadline = time.time() + wait
        while len(got) < len(ids) and time.time() < deadline:
            try:
                for r in json.loads(box.get(timeout=max(0.05, deadline - time.time()))).get("responses") or []:
                    if isinstance(r, dict) and r.get("correlationData") in ids:
                        got[r["correlationData"]] = r
            except queue.Empty:
                break
            except ValueError:
                continue
    except Exception as e:                                  # noqa: BLE001  no broker, no answer
        core.log.error(f"[pair] broker account change not confirmed: {type(e).__name__}: {e}")
        return False
    finally:
        try:
            cli.loop_stop()
            cli.disconnect()
        except Exception:                                   # noqa: BLE001
            pass
    bad = []
    for c, i in zip(commands, ids):
        err = (got.get(i) or {"error": "no answer"}).get("error")
        if err and not (c["command"].startswith(("delete", "remove")) and "not found" in err):
            bad.append((c["command"], err))
    if bad:
        core.log.error(f"[pair] broker account change refused: {bad}")
    return not bad


def broker(commands: list, wait: float = 5.0) -> bool:
    """For other plug-ins (core.use("pair").broker): dynamic-security commands to the running broker, as _broker."""
    return _broker(commands, wait)


def _persist() -> None:
    """The broker's file for its next start (mkpasswd --accounts-only)."""
    def run():
        r = subprocess.run([sys.executable, str(core.CHECKOUT / "tools" / "mkpasswd.py"), "--accounts-only"], cwd=str(core.CHECKOUT),
                           capture_output=True, text=True, timeout=120)
        if r.returncode:
            core.log.error(f"[pair] broker accounts not written: {(r.stderr or r.stdout).strip()[-300:]}")
    threading.Thread(target=run, daemon=True, name="pair-mkpasswd").start()


def _levels(d: dict) -> set:
    """The names a house device answers to: its id, its esphome_node and the first level of its topics."""
    tops = [d.get("availability_topic")] + [c.get(k) for c in d.get("controls", []) for k in ("state_topic", "command_topic")]
    if isinstance(d.get("state_request"), dict):
        tops.append(d["state_request"].get("topic"))
    return {t.split("/", 1)[0] for t in tops if isinstance(t, str) and "/" in t} | {str(d.get("esphome_node") or ""), str(d.get("id") or "")}


def _device_for(node: str):
    return next((d.get("id") for d in list(core.DEVICES.values()) if node in _levels(d)), None)


RESERVED = {"home", "homeassistant", "zigbee2mqtt", "panel", "provision"}


def _taken(node: str) -> str:
    """Why this name may not be a new device's: it is a namespace of the house or of a plug-in, or the first topic level
    (or the id) of a device the house already has; '' when it is free."""
    names = set(RESERVED) | set(core.MQTT_NAMESPACES) | {t.split("/", 1)[0] for t in core.MQTT_SUBSCRIPTIONS}
    names |= {str(p[0]) for p, _fn in core.MQTT_HANDLERS if p} | set(core.NODE_SUBTOPICS)
    if node in names:
        return f"{node!r} is a topic of the house or of a plug-in"
    gone = _load(MOVED) or {}
    for d in list(core.DEVICES.values()):
        if d.get("id") == node and (d.get("made_by") == "pair" or node in gone):
            continue                                         # its own card (kept at Unpair): paired again under its name
        if node in _levels(d):
            return f"{node!r} is the name of a device the house already has"
    return ""


PANEL_READS = ["home/state/#", "home/weather", "home/clock/#"]
RELAY_TOPICS = lambda n: [f"provision/seen/{n}", f"provision/{n}/result"]   # what a relay writes besides <node>/#
RELAY_READS = lambda n: ["provision/scan", f"provision/{n}/do"]


def _prov():
    return sys.modules.get("yashome_plugins.provision")


def _relay_known(node: str) -> bool:
    pm = _prov()
    if pm is None:
        return False
    with pm._lock:
        return node in pm._relays


def relay_has_own_account(node: str) -> bool:
    """A pair command carries the new device's account: it goes only to a relay that alone reads its topic."""
    return any(a.get("user") == f"dev-{node}" and a.get("kind") == "relay" for a in (_load(ACCOUNTS) or []))      # what a panel shows: the same as the accounts the panels plug-in makes


def _panel_exists(node: str) -> bool:
    lay = _load(core.plugin_data("panels") / "layouts.json")
    return isinstance(lay, dict) and isinstance(lay.get(node), dict)


def make_account(node: str, reads=(), kind: str = "device") -> tuple:
    """The device's own broker account dev-<node>: read and write <node>/# and read what it asks of READABLE; (user, password).
    Made once and confirmed by the broker; a second call for the same node gives the same account."""
    if not NODE_RE.fullmatch(node or ""):
        raise HTTPException(400, "node: a small latin letter first, then letters, digits, - or _, at most 28")
    if kind not in ("device", "panel", "relay"):
        raise HTTPException(400, "kind: device, panel or relay")
    if kind == "relay" and not _relay_known(node):
        raise HTTPException(409, "a relay account is for a relay node of the provision plug-in (it announced on provision/seen)")
    bad = [r for r in reads if r not in READABLE]
    if bad and kind == "device":
        raise HTTPException(400, f"a device account may read only {', '.join(READABLE)}")
    if kind == "panel" and not _panel_exists(node):
        raise HTTPException(409, "a panel account is for a panel the house has: there is no layout of this name")
    user = f"dev-{node}"
    with _lock:
        lst = _load(ACCOUNTS) or []
        a = next((x for x in lst if x.get("user") == user), None)
        if a is not None:                                   # the same device paired again: its own record
            if a.get("kind", "device") != kind:
                raise HTTPException(409, f"this node was paired as a {a.get('kind', 'device')}")
            return user, a["password"]
        why = "" if kind == "relay" else _taken(node)      # a relay is a node the house has already
        if why:
            raise HTTPException(409, f"a device cannot be paired under that name: {why}")
        a = {"user": user, "password": secrets.token_urlsafe(24), "kind": kind,
             "topics": [f"panel/{node}/#"] if kind == "panel" else [f"{node}/#"], "read": PANEL_READS if kind == "panel" else list(reads)}
        if kind == "relay":
            a["topics"] += RELAY_TOPICS(node)
            a["read"] = RELAY_READS(node)
        _save(ACCOUNTS, lst + [a])
        try:
            ok = _broker([{"command": "deleteClient", "username": user}, {"command": "deleteRole", "rolename": user},
                          {"command": "createRole", "rolename": user, "acls": _acls(a)},
                          {"command": "createClient", "username": user, "password": a["password"], "roles": [{"rolename": user}]}])
            if not ok:
                _save(ACCOUNTS, lst)                         # the broker did not take it: no record of an account it lacks
                raise HTTPException(503, "the broker did not take the device's account: try again, or restart it once")
            core.log.warning(f"[pair] broker account {user} made")
        finally:
            _persist()
    return user, a["password"]


def grant(node: str, topics: list, give: bool = True) -> bool:
    """A paired device's account dev-<node> also reads and writes these topics of a plug-in's own bus (an ESP lock bridge:
    switchbot/<id>/#), or no longer (give False). The record keeps them for the broker's next start; the running broker
    gets the role's ACLs replaced in place (modifyRole: the client keeps its link to the role).
    False: no such device account, or refused."""
    if not NODE_RE.fullmatch(node or "") or any(not isinstance(t, str) or t.split("/")[0] in RESERVED | {"", "#", "+", node}
                                                 or t.startswith("$") for t in topics):
        return False
    user = f"dev-{node}"
    with _lock:
        lst = _load(ACCOUNTS) or []
        a = next((x for x in lst if x.get("user") == user), None)
        if a is None or a.get("kind", "device") != "device":
            return False
        before = list(a.get("topics") or [])
        a["topics"] = [t for t in before if t not in topics] + (list(topics) if give else [])
        if a["topics"] == before:
            return True
        _save(ACCOUNTS, lst)
        try:
            ok = _broker([{"command": "modifyRole", "rolename": user, "acls": _acls(a)}])
            if not ok:
                a["topics"] = before
                _save(ACCOUNTS, lst)
            return ok
        finally:
            _persist()


def prepare(node: str, house_id: str = "", reads=(), kind: str = "device") -> dict:
    """What the pair request carries for this node: its account and its own OTA password (the house keeps the OTA password)."""
    user, password = make_account(node, reads, kind)
    with _lock:
        pairs = _load(PAIRINGS) or {}
        rec = pairs.get(node) or {"user": user, "ota_password": secrets.token_urlsafe(24), "state": "new", "made": time.time()}
        rec["user"], rec["house_id"] = user, house_id or rec.get("house_id", "")
        pairs[node] = rec
        _save(PAIRINGS, pairs)
        gone = _load(MOVED) or {}
        if gone.pop(node, None) is not None:                # paired again: no longer "moved"
            _save(MOVED, gone)
    return {"node": node, "mqtt_user": user, "mqtt_password": password, "ota_password": rec["ota_password"], "house_id": rec["house_id"]}


def ota_password(node: str):
    """The OTA password the house keeps for a paired node (None when it never paired)."""
    return ((_load(PAIRINGS) or {}).get(node) or {}).get("ota_password")


def _retained_under(prefix: str, listen: float = 2.5, extra: tuple = ()) -> list:
    """The topics under prefix (and the extra filters) that hold a retained value."""
    return core.retained_topics((prefix + "#",) + tuple(extra), listen)


def clear_retained(node: str, kind: str = "device") -> list:
    """What a gone device left on the broker: every retained topic under its own prefix is emptied (the status, the
    pairing state, the description). A panel keeps the layout the house publishes for it; other nodes are not touched."""
    prefix = f"panel/{node}/" if kind == "panel" else f"{node}/"
    ha = () if kind == "panel" else (f"homeassistant/+/{node}/+/config",)          # the HA discovery configs of the node
    cleared = []
    for t in _retained_under(prefix, extra=ha):
        parts = t.split("/")
        own_ha = len(parts) == 5 and parts[0] == "homeassistant" and parts[2] == node and parts[4] == "config" and bool(ha)
        if not (t.startswith(prefix) or own_ha) or (kind == "panel" and t == prefix + "layout"):
            continue
        try:
            core.mqtt_pub(core.mqtt_client, t, None, retain=True)
            cleared.append(t)
        except Exception as e:                              # noqa: BLE001
            core.log.warning(f"[pair] {node}: could not clear {t}: {e}")
    return cleared


def revoke(node: str, unpair: bool = True) -> bool:
    """The device leaves: it is told to wipe its record (<node>/yash/unpair, when it is reachable), then its broker account, its file
    entries and the OTA password go. The account goes even when the device never answered."""
    if not NODE_RE.fullmatch(node or ""):
        return False
    user = f"dev-{node}"
    with _lock:
        pairs = _load(PAIRINGS) or {}
        accounts = _load(ACCOUNTS) or []
        if node not in pairs and not any(x.get("user") == user for x in accounts):
            return False
        kind = next((x.get("kind", "device") for x in accounts if x.get("user") == user), "device")
    if unpair:
        try:
            core.mqtt_pub(core.mqtt_client, f"{node}/yash/unpair", "1")
            time.sleep(UNPAIR_WAIT_S)
        except Exception as e:                              # noqa: BLE001  the broker may be down: the account goes anyway
            core.log.warning(f"[pair] {node}: could not send unpair: {e}")
    with _lock:
        _save(ACCOUNTS, [x for x in (_load(ACCOUNTS) or []) if x.get("user") != user])
        pairs = _load(PAIRINGS) or {}
        pairs.pop(node, None)
        _save(PAIRINGS, pairs)
        if not _broker([{"command": "deleteClient", "username": user}, {"command": "deleteRole", "rolename": user}]):
            core.log.warning(f"[pair] {user}: the running broker keeps it until its next start (the file has it no more)")
        _persist()
    if unpair:
        clear_retained(node, kind)
    return True


def on_removed(dev: dict) -> None:
    """A generic-MQTT device was removed from the house: a paired one is revoked (one_card revokes a merged one itself)."""
    if dev.get("id") in _merging:
        return
    pairs = _load(PAIRINGS) or {}
    nodes = [dev.get("esphome_node")] + [t.split("/", 1)[0] for c in dev.get("controls", []) for t in (c.get("state_topic"),) if isinstance(t, str) and "/" in t]
    for node in dict.fromkeys(n for n in nodes if n):
        if node in pairs:
            revoke(node)


CODE_RE = re.compile(r"[A-Z2-7]{8}")
SETUP = "-setup"
HOST_WAIT_S = 150.0


def _host_call(body: dict, timeout: float) -> dict:
    """The provision plug-in's host relay (its socket /run/yashome/provision.sock): one JSON POST to /provision."""
    if not core.hostsock.there("provision"):
        raise RuntimeError("the host relay is not installed (sudo sh tools/host-sockets.sh): it is needed to reach a setup AP")
    try:
        status, data = core.hostsock.http("provision", "POST", "/provision", body, timeout)
    except (OSError, ValueError) as e:
        raise RuntimeError(str(e)) from None
    return data if status < 400 else {**data, "ok": False}


def pair_form(rec: dict, code: str, mqtt_host: str, mqtt_port) -> dict:
    """The fields of the pair request (docs/pairing.md); the Wi-Fi is the house's own."""
    ssid, password = os.environ.get("HOUSE_WIFI_SSID") or "", os.environ.get("HOUSE_WIFI_PASSWORD") or ""
    if not ssid:
        raise HTTPException(503, "HOUSE_WIFI_SSID is not set in .env")
    return {"code": code, "house_id": rec["house_id"], "ssid": ssid, "wifi_password": password, "mqtt_host": mqtt_host,
            "mqtt_port": str(mqtt_port), "mqtt_user": rec["mqtt_user"], "mqtt_password": rec["mqtt_password"], "ota_password": rec["ota_password"]}


def node_form(rec: dict, code: str, mqtt_host: str, mqtt_port) -> dict:
    """The pair request for a relay node: no Wi-Fi in it (the node adds the network it runs on itself)."""
    return {"code": code, "house_id": rec["house_id"], "mqtt_host": mqtt_host, "mqtt_port": str(mqtt_port),
            "mqtt_user": rec["mqtt_user"], "mqtt_password": rec["mqtt_password"], "ota_password": rec["ota_password"]}


def thread_form(rec: dict, mqtt_host: str, mqtt_port) -> dict:
    """The fields of the pair request to a Thread node (docs/pairing.md): no code (it comes from inside the Thread network,
    which only the house lets a device into), no Wi-Fi."""
    return {"house_id": rec["house_id"], "mqtt_host": mqtt_host, "mqtt_port": str(mqtt_port), "mqtt_user": rec["mqtt_user"],
            "mqtt_password": rec["mqtt_password"], "ota_password": rec["ota_password"]}


def pair_with(node: str, deliver, house_id: str = "yashome", reads=(), kind: str = "device", via: str = "wifi") -> dict:
    """One pairing over any channel: the account and OTA password are made, deliver(rec) sends the request and returns the
    device's answer {ok, reply?, error?, steps?} (RuntimeError: not delivered); a refused or undelivered request leaves no
    new account behind. Then the wait for the device (_finish) runs on its own."""
    existed = ota_password(node) is not None
    rec = prepare(node, (house_id or "yashome")[:23], tuple(reads), kind)
    try:
        out = deliver(rec)
    except RuntimeError as e:
        if not existed:
            revoke(node, unpair=False)
        raise HTTPException(502, str(e))
    if out.get("ok") is not True:
        if not existed:
            revoke(node, unpair=False)
        steps = "; ".join(str(x) for x in out.get("steps") or [])[:500]        # status lines of a relay: no secrets in them
        raise HTTPException(409, str(out.get("error") or "the device refused the pairing") + (f" [{steps}]" if steps else ""))
    with _lock:
        pairs = _load(PAIRINGS) or {}
        pairs[node] = {**pairs.get(node, {}), "state": "sent", "sent": time.time(), "via": via}     # via: wifi | thread
        _save(PAIRINGS, pairs)
    threading.Thread(target=_finish, args=(node,), daemon=True, name=f"pair-{node}").start()
    return {"ok": True, "node": (out.get("reply") or {}).get("node") or node, "hash": (out.get("reply") or {}).get("hash"),
            "steps": [str(x) for x in out.get("steps") or []][:20]}


WINDOW_S = 600.0
_window = {"until": 0.0, "found": {}, "found_at": 0.0}     # found: ap -> its entry of the last find


def window_open() -> bool:
    return time.time() < _window["until"]


class WindowBody(core.Body):
    open: bool = True


@core.app.get("/api/pair/window")
def pair_window_get(request: Request):
    core.house_token_only(request)
    return {"open": window_open(), "left": max(0, int(_window["until"] - time.time()))}


@core.app.post("/api/pair/window")
def pair_window_set(body: WindowBody, request: Request):
    """Opens the pairing window for WINDOW_S (again: from now) or closes it. Only while it is open the house scans
    for setup APs and pairs; a pairing already sent finishes."""
    core.house_token_only(request)
    with _lock:
        _window["until"] = time.time() + WINDOW_S if body.open else 0.0
        if not body.open:
            _window["found"], _window["found_at"] = {}, 0.0
    return {"open": window_open(), "left": max(0, int(_window["until"] - time.time()))}


def _need_window():
    if not window_open():
        raise HTTPException(409, "open the pairing window first")


@core.app.post("/api/pair/find")
def pair_find(request: Request):
    """Every relay (node or host) scans once; the setup APs of devices that can be paired, each with who hears it. A
    relay node takes part in the pairing only with its own broker account. Nothing is paired here."""
    core.house_token_only(request)
    _need_window()
    pm = _prov()
    if pm is None:
        raise HTTPException(409, "the provision plug-in is off: it runs the relays")
    rep = pm._scan()
    with _lock:
        pairs = _load(PAIRINGS) or {}
    out = []
    for a in rep.get("aps") or []:
        if not a.get("setup") or not a.get("secured") or a.get("conflict") or len(a.get("bssids") or []) != 1:
            continue                                     # a Yash setup AP is secured with the code, one MAC
        node = a.get("node") or ""
        bssid = a["bssids"][0]
        relays = [{"via": c["via"], "rssi": c.get("rssi"),
                   "ready": c["via"] == pm.SERVER or relay_has_own_account(c["via"])} for c in a.get("candidates") or []]
        out.append({"ap": a["ssid"], "node": node, "bssid": bssid, "espressif": (a.get("espressif") or {}).get(bssid),
                    "relays": relays, "paired": (pairs.get(node) or {}).get("state") == "paired"})
    with _lock:
        _window["found"], _window["found_at"] = {e["ap"]: e for e in out}, time.time()
    return {"devices": out, "relays": rep.get("relays") or [], "server": rep.get("server")}


def _route(ap: str, via: str) -> list:
    """Who delivers, in turn: the chosen one, or (auto) the ready relays that heard it in the last find, loudest first
    (at most two), the host last when it is there."""
    pm = _prov()
    host = bool(pm and pm._host_there()) or core.hostsock.there("provision")
    if via == "server":
        return ["server"]
    if via != "auto":
        if not relay_has_own_account(via):
            raise HTTPException(409, f"{via[:64]!r} is not a relay node with its own broker account")
        return [via]
    e = _window["found"].get(ap) or {}
    ready = [r for r in e.get("relays") or [] if r["via"] != "server" and r["ready"]]
    nodes = [r["via"] for r in sorted(ready, key=lambda r: -(r["rssi"] if isinstance(r.get("rssi"), int) else -100))]
    return list(dict.fromkeys(nodes))[:2] + (["server"] if host else [])


@core.app.post("/api/pair/relays/{node}/account")
def pair_relay_account(node: str, request: Request):
    """The own broker account of a relay node (made once; the same answer later), for its firmware build: the house's
    ESPHome secrets take it (tools/relay-account.sh), then the node is built and flashed with it."""
    core.house_token_only(request)
    user, password = make_account(node, kind="relay")
    return {"user": user, "password": password}


class StartBody(core.Body):
    ap: str                      # <node>-setup
    code: str                    # the pairing code: the AP's key and the proof of owning the device
    house_id: str = ""
    bssid: str = ""
    reads: list = []
    kind: str = "device"         # "panel": an existing panel of the house (its account reads the house state)
    via: str = "server"          # "server" (the host relay), "auto" (the last find's relays, then the host) or a relay node


@core.app.post("/api/pair/start")
def pair_start(body: StartBody, request: Request):
    """Pair the device behind its setup AP: its account and OTA password are made, the host relay joins the AP and posts the
    request; a failed request leaves no account behind."""
    core.house_token_only(request)
    _need_window()
    node = body.ap[:-len(SETUP)] if body.ap.endswith(SETUP) else ""
    code = body.code.strip().upper()
    if not NODE_RE.fullmatch(node):
        raise HTTPException(400, "ap: the device's <name>-setup access point")
    if not CODE_RE.fullmatch(code):
        raise HTTPException(400, "code: 8 characters, letters A-Z and digits 2-7")
    host, _warning = core.node_broker_host(request)
    route = _route(body.ap, body.via)
    bssid = (body.bssid or (_window["found"].get(body.ap) or {}).get("bssid") or "").upper()
    if not route:
        raise HTTPException(409, "no relay can reach it: find it first (a relay node needs its own account) or install the host relay")
    if any(r != "server" for r in route) and not bssid:
        raise HTTPException(400, "bssid: a relay node pairs only the AP of the MAC the find saw")

    def via_host(rec):
        out = {"ap": body.ap, "ap_password": code, "form": pair_form(rec, code, host, core.node_broker_port())}
        if bssid:
            out["bssid"] = bssid
        try:
            return _host_call(out, HOST_WAIT_S)
        except RuntimeError as e:
            raise RuntimeError(f"host relay: {e}") from None

    def deliver(rec):
        steps = []
        for r in route:
            if r == "server":
                try:
                    out = via_host(rec)
                except RuntimeError as e:
                    steps.append(str(e))
                    continue
                return {**out, "steps": steps + list(out.get("steps") or [])}
            res = _prov().pair_via_node(r, body.ap, bssid, code, node_form(rec, code, host, core.node_broker_port()))
            steps.append(res["detail"])
            if res["ok"] or res.get("answered"):          # the device itself said yes or no: another relay hears the same
                return {"ok": res["ok"], "reply": res.get("reply") or {}, "steps": steps,
                        **({} if res["ok"] else {"error": "the device refused the pairing"})}
        raise RuntimeError("no relay delivered it: " + "; ".join(steps)[:400])
    return pair_with(node, deliver, body.house_id, body.reads, body.kind)


def _finish(node: str) -> None:
    """After the request: the device boots into the house, says it is online and describes itself; then its card is made."""
    is_panel = any(a.get("kind") == "panel" for a in _load(ACCOUNTS) or [] if a.get("user") == f"dev-{node}")
    topic = f"panel/{node}/status" if is_panel else f"{node}/status"          # a panel keeps its own topic prefix
    end = time.time() + 150
    while time.time() < end:
        st = core.retained_values([topic], timeout=3.0).get(topic)
        if st == "online":
            break
        time.sleep(3)
    else:
        core.log.warning(f"[pair] {node}: not online 150 s after the pair request")
        return
    with _lock:
        pairs = _load(PAIRINGS) or {}
        if node in pairs:
            pairs[node].update(state="paired", paired=time.time())
            _save(PAIRINGS, pairs)
    if is_panel:                                             # a panel is not a card: the panels plug-in shows it
        return
    for _ in range(20):                                      # its description lands within seconds of the connection
        if _description(node):
            try:
                make_card(node)
            except Exception as e:                           # noqa: BLE001
                core.log.warning(f"[pair] {node}: no card: {e}")
            return
        time.sleep(3)


def _resume() -> None:
    """A restart between the pair request and the first connection must not strand the record at "sent"."""
    for node, rec in list((_load(PAIRINGS) or {}).items()):
        if rec.get("state") == "sent":
            threading.Thread(target=_finish, args=(node,), daemon=True, name=f"pair-{node}").start()


def _descriptions():
    """Where fwdesc keeps each node's description (plugin-data/fwgen/devices/<node>.json)."""
    return core.plugin_data("fwgen") / "devices"


def _description(node: str):
    try:
        return json.loads((_descriptions() / f"{node}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _code_of(topic: str, node: str) -> str:
    parts = topic.split("/")
    return re.sub(r"[^a-z0-9_]", "_", (parts[-2] if len(parts) >= 3 else parts[-1]).lower())[:48] or "x"


def _num(v, default):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else default


RGB_MODES = {"rgb", "rgbw", "rgbww", "rgbct"}


def _light(code: str, label: str, t: str, cmd: str, e: dict) -> list:
    """An ESPHome light (MQTT JSON schema: one state and one command topic, {"state", "brightness" 0-255, "color" {r,g,b}}):
    on/off, a brightness and a colour on the same zone (state_/brightness_/color_<zone>: the dashboard pairs them). A
    description that names its colour modes drops what the light cannot do; one that names none is taken as RGB."""
    modes = {str(m).lower() for m in e.get("color_modes") or e.get("supported_color_modes") or []}
    out = [{"kind": "switch", "code": f"state_{code}", "label": label, "state_topic": t, "command_topic": cmd, "json_key": "state",
            "payload_on": "ON", "payload_off": "OFF"}]
    if modes != {"onoff"}:
        out.append({"kind": "bright", "code": f"brightness_{code}", "label": f"{label} brightness", "min": 0, "max": 255,
                    "state_topic": t, "command_topic": cmd, "json_key": "brightness"})
    if not modes or modes & RGB_MODES:
        out.append({"kind": "color", "code": f"color_{code}", "label": f"{label} colour", "state_topic": t, "command_topic": cmd,
                    "json_key": "color"})
    return out


def card_from_description(node: str, rec: dict) -> dict:
    """The house's card of a device that describes itself (no discovery): its entities as channels (sensor, binary_sensor,
    text_sensor, switch, light, select, text, button, number with a command topic: a setting; others are left for later),
    the topics expanded with the node's prefix. A command topic the description leaves out is ESPHome's: <...>/command
    beside the state topic."""
    d = rec["description"]
    dev = d.get("device") or {}
    controls, skipped = [], []
    for e in d.get("entities") or []:
        t = e.get("state_topic")
        if not isinstance(t, str):
            continue
        t = node + t[1:] if t.startswith("~/") else t
        cmd = e.get("command_topic") if isinstance(e.get("command_topic"), str) else ""
        cmd = node + cmd[1:] if cmd.startswith("~/") else cmd
        code, label, dom = _code_of(t, node), str(e.get("name") or "")[:60] or _code_of(t, node), e.get("domain")
        adv = e.get("role") in ("rssi", "uptime", "wifi_signal", "ip_address", "ssid", "mac_address") \
            or e.get("category") in ("config", "diagnostic")              # the device's own setting or diagnostic: folded
        own = cmd or t.rsplit("/", 1)[0] + "/command"
        if dom == "light":
            controls += [dict(c, advanced=True) if adv else c for c in _light(code, label, t, own, e)]
            continue
        if dom == "select" and isinstance(e.get("options"), list) and e["options"]:
            c = {"kind": "setting_enum", "code": code, "label": label, "state_topic": t, "command_topic": own,
                 "range": [str(o)[:64] for o in e["options"]][:64]}
        elif dom == "select":                                             # no options in the description: typed by name
            c = {"kind": "setting_text", "code": code, "label": label, "state_topic": t, "command_topic": own, "max": 64,
                 "hint": "one of the device's options, as it names it"}
        elif dom == "text":
            c = {"kind": "setting_text", "code": code, "label": label, "state_topic": t, "command_topic": own,
                 "max": int(_num(e.get("max_length"), 255))}
        elif dom == "button":                                             # a rare act (a restart, a reset): folded, asked first
            c = {"kind": "press", "code": code, "label": label, "command_topic": own,
                 "payload_press": str(e.get("payload_press") or "PRESS"), "advanced": True}
        elif dom == "sensor":
            c = {"kind": "sensor", "code": code, "label": label, "ro": True, "vtype": "num", "state_topic": t}
            if e.get("unit"):
                c["unit"] = e["unit"]
        elif dom == "binary_sensor":
            c = {"kind": "sensor", "code": code, "label": label, "ro": True, "vtype": "bool", "payload_on": "ON", "state_topic": t}
        elif dom == "text_sensor":
            c = {"kind": "sensor_text", "code": code, "label": label, "ro": True, "state_topic": t}
        elif dom == "switch":
            c = {"kind": "switch", "code": code, "label": label, "state_topic": t, "command_topic": cmd or t.rsplit("/", 1)[0] + "/command",
                 "payload_on": str(e.get("payload_on") or "ON"), "payload_off": str(e.get("payload_off") or "OFF")}
        elif dom == "number" and cmd:                                     # a setting of the device: a number field
            c = {"kind": "setting_int", "code": code, "label": label, "state_topic": t, "command_topic": cmd,
                 "min": _num(e.get("min"), 0), "max": _num(e.get("max"), 100), "step": _num(e.get("step"), 1), "unit": str(e.get("unit") or "")}
        else:
            skipped.append(f"{dom}:{code}")
            continue
        if adv:
            c["advanced"] = True
        controls.append(c)
    if not controls:
        raise ValueError("the description has no entity the house can show yet")
    has_switch = any(c["kind"] == "switch" for c in controls)
    card = {"id": node, "name": str(dev.get("friendly") or node)[:60], "transport": "mqtt", "made_by": "pair",
            "category": "switch" if has_switch else "sensor",
            "esphome_node": node, "model": str((dev.get("board") or {}).get("id") or dev.get("chip") or "")[:40],
            "availability_topic": f"{node}/status", "payload_online": "online", "payload_offline": "offline", "controls": controls}
    if rec.get("hash"):
        card["description_hash"] = str(rec["hash"])[:12]       # the build the channels come from: a new one renews them
    card["_skipped"] = skipped
    return card


def board_of(node) -> str:
    """The board a node name stands for: its chip's MAC tail (yashGen names end with it), '' when the name has none."""
    m = HW_RE.search(str(node or ""))
    return m.group(1) if m else ""


_merging: set = set()                  # old cards being merged into a board's new one: not "removed" for on_removed's bookkeeping


def one_card(node: str) -> list:
    """One board = one card: every other card of the same board (an older firmware's name: made by pairing, or kept as
    the leftovers of a removed card - Settings -> All devices -> Forgotten) moves into this node's card - its name, room,
    rules, favourites and history (migrate_device_key) - and an older live card goes (its old account with it).
    -> [old ids moved]."""
    hw = board_of(node)
    if not hw or node not in core.DEVICES:
        return []
    live = [d["id"] for d in list(core.DEVICES.values())
            if d.get("id") != node and d.get("transport") == "mqtt" and d.get("made_by") == "pair"
            and board_of(d.get("esphome_node") or d.get("id")) == hw]
    left = [x["id"] for x in core.forgotten() if x["id"] != node and board_of(x["id"]) == hw and not x.get("plugin_off")]
    moved = []
    for old in dict.fromkeys(live + left):
        touched = core.migrate_device_key(old, node)
        if old in core.DEVICES:
            _merging.add(old)
            try:
                core.mqtt_device_remove(old)
            except HTTPException as e:
                core.log.warning(f"[pair] {old}: its card stays: {e.detail}")
            finally:
                _merging.discard(old)
            revoke(old)                                      # the old firmware's account: that firmware is gone
        core.log.info(f"[pair] one board, one card: {old} -> {node} ({touched})")
        moved.append(old)
    return moved


def twins() -> dict:
    """{board: [card ids]} of the boards that have more than one card now (the cards made by pairing)."""
    out: dict = {}
    for d in list(core.DEVICES.values()):
        hw = board_of(d.get("esphome_node") or d.get("id")) if d.get("transport") == "mqtt" and d.get("made_by") == "pair" else ""
        if hw:
            out.setdefault(hw, []).append(d["id"])
    return {k: sorted(v) for k, v in out.items() if len(v) > 1}


def _newest(ids: list) -> str:
    """Of a board's cards, the one paired last (the firmware on the board now)."""
    pairs = _load(PAIRINGS) or {}
    return max(ids, key=lambda i: (float((pairs.get(i) or {}).get("paired") or (pairs.get(i) or {}).get("made") or 0), i))


@core.app.post("/api/pair/twins")
def pair_twins(request: Request, dry: bool = False):
    """The boards with more than one card: each one's older cards move into the one paired last (dry: only the list)."""
    core.house_token_only(request)
    plan = {hw: {"into": _newest(ids), "from": [i for i in ids if i != _newest(ids)]} for hw, ids in twins().items()}
    if not dry:
        for p in plan.values():
            one_card(p["into"])
    return {"boards": plan, "done": not dry}


def _renewed(have: dict, card: dict) -> dict:
    """Pair's own card with the channels and model of a new description; its name, room, category, rules and the rest stay
    (a pairing over Wi-Fi again drops an old Thread mark)."""
    kept = {k: v for k, v in have.items() if not k.startswith("_") and (k != "via" or "via" in card)}
    return {**kept, **{k: card[k] for k in ("controls", "model", "via", "description_hash") if k in card}}


def _own_card(node: str):
    """The card pair made for this node (bound from its description or paired), else None."""
    have = core.DEVICES.get(node)
    ok = bool(have) and have.get("id") == node and have.get("esphome_node") == node and have.get("made_by") == "pair"
    return have if ok else None


def follow_description(node: str) -> bool:
    """fwdesc kept a description of this node (a new build, or the same one at a connect): pair's own card follows it,
    channels and model from the description, the rest kept. Written only for a build the card was not made from
    (description_hash); True when it was."""
    have, rec = _own_card(node), _description(node)
    if have is None or not isinstance(rec, dict) or not isinstance(rec.get("description"), dict):
        return False
    try:
        card = card_from_description(node, rec)
    except ValueError:
        return False                                        # nothing the house can show: the card stays as it is
    card.pop("_skipped")
    if paired(node) and ((_load(PAIRINGS) or {}).get(node) or {}).get("via") == "thread":
        card["via"] = "thread"
    elif "via" in have:
        card["via"] = have["via"]                            # bound, not paired: how it is connected stays as it was
    if have.get("description_hash") == card.get("description_hash"):
        return False                                        # made from this build already
    new = _renewed(have, card)
    core.mqtt_devices_upsert(new)
    core.register_mqtt_device(new)
    core.mqtt_resubscribe_generic()
    core.log.info(f"[pair] card {node} follows its new description: {len(new['controls'])} channels")
    return True


def make_card(node: str) -> dict:
    """Make the house's card of a paired device from its description (the person confirms nothing here: it is the device's own list)."""
    rec = _description(node)
    if not rec:
        raise ValueError("no description of this device yet")
    pairing = (_load(PAIRINGS) or {}).get(node)
    if pairing is None:
        raise ValueError("this node is not paired through the house")
    have = core.DEVICES.get(node) or core.DEVICES.get(_device_for(node) or "")
    mine = bool(have) and have.get("id") == node and have.get("esphome_node") == node and have.get("made_by") == "pair"
    if have and not mine:                                    # a card made through HA discovery stays: the window offers the gap
        return have
    card = card_from_description(node, rec)
    skipped = card.pop("_skipped")
    if pairing.get("via") == "thread":                       # the card says how the node is connected, even when it is offline
        card["via"] = "thread"
    if mine:                                                # its own card again (a new build, a new pairing): the channels and model
        card = _renewed(have, card)
    core.mqtt_devices_upsert(card)
    core.register_mqtt_device(card)
    core.mqtt_resubscribe_generic()
    core.log.info(f"[pair] card {node}: {len(card['controls'])} channels" + (f", not shown yet: {', '.join(skipped)}" if skipped else ""))
    one_card(node)                                           # the same board under an older name: its card comes here
    return card


@core.app.post("/api/pair/{node}/card")
def pair_card(node: str, request: Request):
    core.house_token_only(request)
    try:
        card = make_card(node)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"ok": True, "id": card["id"], "channels": len(card.get("controls", []))}


CAT_RE = re.compile(r"[a-z_]{1,32}")


def unbound() -> list:
    """yashGen nodes on the network with no card: a kept description (fwdesc), online on <node>/status, not paired here and
    no device of the house answers to the name. A house board on the shared broker account is one (ESPHome discovery skips
    a node with a description, make_card wants a pairing): the Add window lists it, Bind makes its card."""
    root = _descriptions()
    pairs = _load(PAIRINGS) or {}
    cand = []
    for f in sorted(root.glob("*.json")) if root.is_dir() else []:
        node = f.stem
        if not NODE_RE.fullmatch(node) or node in pairs or _device_for(node):
            continue
        rec = _description(node)
        if isinstance(rec, dict) and isinstance(rec.get("description"), dict):
            cand.append((node, rec))
    st = core.retained_values([f"{n}/status" for n, _ in cand], timeout=2.0) if cand else {}
    out = []
    for node, rec in cand:
        if st.get(f"{node}/status") != "online":
            continue
        dev = rec["description"].get("device") or {}
        board = dev.get("board") if isinstance(dev.get("board"), dict) else {}
        try:
            cat = card_from_description(node, rec)["category"]       # the tab its card would get: the window's pick and hint
        except ValueError:
            cat = ""
        out.append({"node": node, "title": str(dev.get("friendly") or node)[:60], "board": str(board.get("id") or "")[:40],
                    "chip": str(dev.get("chip") or "")[:20], "hash": rec.get("hash"), "category": cat})
    return out


def bind_unpaired(node: str, name: str = "", category: str = "") -> dict:
    """The card of a node of unbound(), from its description. Made by pair under the node's name: a later pairing (a firmware
    with the pairing component) takes this card over, its name, room and rules stay. The node keeps the shared account: a
    house board has no pairing in its firmware, so the house cannot give it its own over the network."""
    if not NODE_RE.fullmatch(node or ""):
        raise HTTPException(400, "node: a small latin letter first, then letters, digits, - or _, at most 28")
    if category and not CAT_RE.fullmatch(category):
        raise HTTPException(400, "category: 1-32 lowercase letters or _")
    if paired(node):
        raise HTTPException(409, "this node is paired: its card comes from the pairing")
    have = _device_for(node)
    if have:
        raise HTTPException(409, "the house has a card of this node already")
    rec = _description(node)
    if not isinstance(rec, dict) or not isinstance(rec.get("description"), dict):
        raise HTTPException(404, "no description of this node: it has not described itself yet")
    if core.retained_values([f"{node}/status"], timeout=3.0).get(f"{node}/status") != "online":
        raise HTTPException(409, "the node is not online")
    try:
        card = card_from_description(node, rec)
    except ValueError as e:
        raise HTTPException(409, str(e))
    skipped = card.pop("_skipped")
    if name.strip():
        card["name"] = name.strip()[:60]
    if category:
        card["category"] = category
    core.mqtt_devices_upsert(card)
    core.register_mqtt_device(card)
    core.mqtt_resubscribe_generic()
    core.log.info(f"[pair] card {node} from its description (not paired, shared account): {len(card['controls'])} channels"
                  + (f", not shown yet: {', '.join(skipped)}" if skipped else ""))
    one_card(node)
    return {"ok": True, "id": node, "name": card["name"], "channels": len(card["controls"]), "skipped": skipped}


class BindBody(core.Body):
    name: str = ""
    category: str = ""


@core.app.get("/api/pair/unbound")
def pair_unbound(request: Request):
    core.house_token_only(request)
    return {"nodes": unbound()}


@core.app.post("/api/pair/{node}/bind")
def pair_bind(node: str, request: Request, body: BindBody = BindBody()):
    core.house_token_only(request)
    return bind_unpaired(node, body.name[:60], body.category)


def mark_moved(node: str) -> bool:
    """The person says the device now lives in another house: it is unpaired and revoked, its card stays (offline) and says so."""
    if node not in (_load(PAIRINGS) or {}):
        return False
    device = _device_for(node)
    revoke(node)
    with _lock:
        gone = _load(MOVED) or {}
        gone[node] = {"ts": time.time(), "device": device}
        _save(MOVED, gone)
    return True


@core.app.post("/api/pair/{node}/moved")
def pair_moved(node: str, request: Request):
    core.house_token_only(request)
    if not mark_moved(node):
        raise HTTPException(404, "no such pairing")
    return {"ok": True}


@core.app.get("/api/pair")
def pair_list(request: Request):
    core.house_token_only(request)
    return {"paired": [{"node": n, "user": r.get("user"), "state": r.get("state"), "house_id": r.get("house_id"), "device": _device_for(n),
                        "via": r.get("via") or "wifi"}
                       for n, r in sorted((_load(PAIRINGS) or {}).items())],
            "moved": [{"node": n, "ts": r.get("ts"), "device": r.get("device") or _device_for(n)} for n, r in sorted((_load(MOVED) or {}).items())]}


def revoke_panel(node: str) -> bool:
    """A deleted panel's account dev-<node> goes with it: nothing would ever use it again. A device of the same name stays."""
    if any(a.get("user") == f"dev-{node}" and a.get("kind") == "panel" for a in _load(ACCOUNTS) or []):
        return revoke(node, unpair=False)         # the panels plug-in clears its retained topics itself
    return False


@core.app.delete("/api/pair/{node}")
def pair_revoke(node: str, request: Request):
    core.house_token_only(request)
    if not revoke(node):
        raise HTTPException(404, "no such pairing")
    return {"ok": True}


def paired(node: str) -> bool:
    """The house paired this node (other plug-ins ask through core.use("pair"))."""
    return node in (_load(PAIRINGS) or {})


def discovery_ignore(names: set) -> bool:
    """A node paired through the house is not onboarded through HA discovery as well."""
    pairs = _load(PAIRINGS) or {}
    return any(n in pairs for n in names)


if "via" not in core.DEVICE_FIELDS:
    core.DEVICE_FIELDS.append("via")                       # the dashboard reads how the node was paired
core.DEVICE_REMOVED.append(on_removed)
core.DISCOVERY_IGNORE.append(discovery_ignore)
core.STARTUP_TASKS.append(_resume)
