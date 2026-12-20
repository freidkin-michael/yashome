"""thread: the house's Thread network over its border routers: computers with the role "Thread border router" (plug-in
computers, helper/roles/thread-install.sh). Each router's REST (its 127.0.0.1:8081, no auth) is reached through the helper's
ssh tunnel thread<slot> (helper:8180+slot); its fixed ctl.sh through the helper (status, restart, leader weight, TX power,
NAT64, joiner).
The house keeps the dataset (plugin-state/thread/dataset.hex, 0600, never logged or answered) and gives it to every router;
the main router leads (weight 255) and commissions; stuck routers are restarted (not while their radio is gone); nodes come
from the main router's REST.
README.md has the whole design."""
import datetime
import ipaddress
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException, Request
from pydantic import Field

import app as core

PLUGIN = {"name": "Thread", "version": "1.0.0", "icon": "network",
          "menu_group": "devices",
          "menu_order": 30,
          "menu_title": "Thread",
          "menu_expl": "The Thread network: border routers, nodes, pairing"}

ROLE = "thread"
REST_HOST = "helper"               # the helper's tunnels: helper:<SLOT_PORT + slot> -> that router's 127.0.0.1:8081
SLOT_PORT = 8180
SLOTS = 8
CHECK_S = 60                       # every router's REST read this often
STATUS_S = 300                     # ctl.sh status (leader weight, TREL peers) this often; at once when the REST or the radio fails
NODES_S = 300                      # the node list asked anew this often
SPLIT_CHECKS = 2                   # a router in another partition this many checks in a row is a split: a merge or a start passes
STUCK_CHECKS = 2                   # checks in a row a router is stuck before it is restarted
TUNNEL_CAP_S = 600                 # REST silent while ssh says the agent runs: the tunnel, no restart - until this long (a hung agent)
TUNNEL = "the house does not reach its REST; its agent runs (the tunnel?)"      # the note for that time
TUNNEL_BAD = "the house cannot reach its REST (the tunnel)"         # still so after the one restart: no more restarts
RESTART_GAP_S = 180                # at most one restart of a router in this time (a hanging radio comes back fast)
RESTART_SHOWN_S = 1800             # a restart stays on the health page this long
PAIR_S = 180
MAIN_WEIGHT, OTHER_WEIGHT = 255, 64
NATIVE_NO_NAT64 = "a native router is built without NAT64: the other border routers translate for the nodes"
IMAGE_NAMES = "fixed by the image: its agent has these names built in"
NO_RADIO = "no radio (RCP)"
TX_REFUSED = "the radio refused TX power {1} dBm at its start: it runs at its own"
FLASHING = "flashing its radio"     # tools/rcp-uf2-flash.sh at work there (ctl.sh status flashing=1): left alone
ALERT_MIN = 3                      # a router whose radio does not answer this long (Settings -> Thread): the owners hear of it, again when back
ALERT_MAX = 60
RADIO_LOST = "Thread radio not answering on {0} for {1} min: replug the nice!nano. The house restarts the border router when it is back"
RADIO_BACK = "{0}: the radio is back"
NO_LAN = "Thread border router {0}: its LAN interface has no route, the nodes cannot reach the broker through it (an address conflict on the LAN?)"
LAN_BACK = "{0}: the LAN route is back"
KICK_AFTER_S, KICK_GAP_S, KICK_MAX = 120, 300, 3   # a radio gone this long (the kernel's own tries take 2 min): its hub power-cycled, so often
DEFAULTS = {"main": "", "slots": {}, "network": {"name": "Yashome", "channel": 15}, "names": {}, "labels": {}, "told": {},
            "routers": {}, "alert_min": ALERT_MIN}
# One router's settings (Settings -> Thread): what its installer and ctl.sh are given; a missing one has its default.
# backbone/trel/data_path "" = the interface of the default route / the backbone / the installer's own dir; leader_weight
# None = by its role (MAIN_WEIGHT for the main router, OTHER_WEIGHT for the others).
ROUTER_DEFAULTS = {"backbone": "", "trel": "", "data_path": "", "vendor": "OpenThread", "model": "BorderRouter",
                   "rest_port": 8081, "debug": 5, "txpower": 20, "nat64": True, "leader_weight": None}
IFACE_RE = re.compile(r"^[A-Za-z0-9_.-]{1,15}$")
# a data dir is bind-mounted into a privileged container and made by root: only below a base of our own, never
# /opt/yashome-thread or /storage/otbr itself; /var/lib/yashome-thread[-<x>] (helper THREAD_DATA_BASES, thread-install.sh inbase)
PATH_RE = re.compile(r"^(?=.{1,200}$)(?!.*(?:^|/)\.{1,2}(?:/|$))(?:/opt/yashome-thread/[A-Za-z0-9_.-]+|/var/lib/yashome-thread(?:-[A-Za-z0-9_.-]+)?|/storage/otbr/[A-Za-z0-9_.-]+)(?:/[A-Za-z0-9_.-]+)*/?$")
WEB_PORT = 8089                    # the router's web page on its loopback: no REST port
NAME_RE = re.compile(r"^[A-Za-z0-9._:+-]{1,24}$")      # vendor, model: OTBR kMaxVendorNameLength / kMaxProductNameLength = 24
ROUTER_INTS = {"rest_port": (1024, 65535), "debug": (0, 7), "txpower": (-40, 30), "leader_weight": (0, 255)}
DATASET = core.plugin_state("thread") / "dataset.hex"
NODES_FILE = core.plugin_state("thread") / "nodes.json"     # the last node list: names and roles at once after a restart, stale
RADIO_FILE = core.plugin_state("thread") / "radio.json"     # a gone radio's count (since, kicks, told) across a home restart
RADIO_KEYS = ("radio_since", "kicks", "kicked", "radio_told", "unwell_since")
PSKD_RE = re.compile(r"^[0-9A-HJ-NPR-Y]{6,32}$")      # Thread PSKd: upper case, no I O Q Z
# the joiner code every Yash Thread firmware has (yashGen): public, like Zigbee's well-known key; the house lets such a
# node in only while a pairing is open, and the node takes the house's pair request only while it blinks blue
PUBLIC_PSKD = "YASH4THREAD"
STALE_S = 900                      # a device the router has not renewed for this long has left the network
AUTO_PAIR_AFTER_S = 120            # the pair requests go on this long after the pairing window closed (a slow join)
PROBES = 6                         # pair probes at once: a dead address takes its whole timeout (25 s on the router)
EUI_RE = re.compile(r"^[0-9a-f]{16}$")
HEX_RE = re.compile(r"^[0-9a-f]{2,508}$")
JSONAPI = "application/vnd.api+json"

_lock = threading.RLock()
_cfg: dict = {}
_routers: dict = {}                # computer id -> {name, host, user, slot, main, rest, rcp, node, status, net, bad, why, restarted, error, ts}
_nodes = {"list": [], "ts": None, "asked": 0.0}
_pair: dict = {}                   # the pairing that is open or ended last: {state, eui, until, task, slot, known, router}
_kicking: dict = {}                # router id -> the thread running its ctl.sh kick (one at a time per router)
_kicked: dict = {}                 # router id -> what its last kick said, read by the next check
_checked = {"ts": 0.0}             # the end of the last check: 0 = none since the start (the routers are not read yet)


def _load_cfg() -> None:
    raw = core.cfg_section("thread", {})
    c = json.loads(json.dumps(DEFAULTS))
    if isinstance(raw, dict):
        if isinstance(raw.get("main"), str):
            c["main"] = raw["main"]
        if isinstance(raw.get("slots"), dict):
            c["slots"] = {str(k): int(v) for k, v in raw["slots"].items() if isinstance(v, int) and 1 <= v <= SLOTS}
        net = raw.get("network") if isinstance(raw.get("network"), dict) else {}
        if isinstance(net.get("name"), str) and 1 <= len(net["name"]) <= 16:
            c["network"]["name"] = net["name"]
        if isinstance(net.get("channel"), int) and 11 <= net["channel"] <= 26:
            c["network"]["channel"] = net["channel"]
        if isinstance(raw.get("names"), dict):
            c["names"] = {str(k): str(v) for k, v in raw["names"].items()}
        if isinstance(raw.get("labels"), dict):          # the owner's name of a node that is no device of the house (a bare router)
            c["labels"] = {str(k).lower(): str(v)[:40] for k, v in raw["labels"].items() if str(v).strip()}
        if isinstance(raw.get("told"), dict):
            c["told"] = {str(k): str(v) for k, v in list(raw["told"].items())[-64:]}
        if isinstance(raw.get("alert_min"), int) and not isinstance(raw["alert_min"], bool) and 1 <= raw["alert_min"] <= ALERT_MAX:
            c["alert_min"] = raw["alert_min"]
        if isinstance(raw.get("routers"), dict):     # a bad value is dropped (its default), never kept
            c["routers"] = {str(k): _router_cfg(v, strict=False) for k, v in raw["routers"].items() if isinstance(v, dict)}
    _cfg.clear()
    _cfg.update(c)


def _router_field(k: str, v):
    """The checked value of one router setting; ValueError when it is not valid."""
    if k in ("backbone", "trel"):
        if v == "" or (isinstance(v, str) and IFACE_RE.match(v)):
            return v
        raise ValueError(f"{k}: an interface name (A-Z a-z 0-9 _ . -, up to 15) or empty")
    if k == "data_path":
        if v == "" or (isinstance(v, str) and PATH_RE.match(v)):
            return v
        raise ValueError("data_path: a folder below /opt/yashome-thread/ or /storage/otbr/, or /var/lib/yashome-thread[-<x>]"
                         " (A-Z a-z 0-9 _ . / -, no ..), or empty")
    if k in ("vendor", "model"):
        if isinstance(v, str) and NAME_RE.match(v):
            return v
        raise ValueError(f"{k}: 1-24 of A-Z a-z 0-9 . _ : + -")
    if k == "nat64":
        if isinstance(v, bool):
            return v
        raise ValueError("nat64: true or false")
    if k in ROUTER_INTS:
        lo, hi = ROUTER_INTS[k]
        if k == "leader_weight" and v is None:
            return None
        if k == "txpower" and v == "":                 # the radio's own: the way out for a radio that refuses tx-power at its start
            return ""
        if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi and not (k == "rest_port" and v == WEB_PORT):
            return v
        raise ValueError(f"{k}: {lo}-{hi}" + (" or none (by its role)" if k == "leader_weight" else "") + (" or empty (the radio's own)" if k == "txpower" else "")
                         + (f", not {WEB_PORT} (its web page)" if k == "rest_port" else ""))
    raise ValueError(f"{k}: not a router setting")


def _router_cfg(raw: dict, strict: bool = True) -> dict:
    """The settings a router keeps (only those that differ from ROUTER_DEFAULTS); strict: a bad one is a ValueError."""
    out = {}
    for k, v in raw.items():
        try:
            v = _router_field(k, v)
        except ValueError:
            if strict:
                raise
            continue
        if v != ROUTER_DEFAULTS[k]:
            out[k] = v
    return out


def router_settings(cid: str, main: bool | None = None) -> dict:
    """All settings of one router, its defaults filled in; leader_weight by its role when it has none of its own.
    "installed": what its last ctl.sh status said it was installed with ({} until one did)."""
    with _lock:
        r = {**ROUTER_DEFAULTS, **(_cfg["routers"].get(cid) or {})}
        if r["leader_weight"] is None:
            is_main = main if main is not None else cid == _cfg["main"]
            r["leader_weight"] = MAIN_WEIGHT if is_main else OTHER_WEIGHT
        r["installed"] = dict((_routers.get(cid) or {}).get("installed") or {})
        native = ((_routers.get(cid) or {}).get("status") or {}).get("native") == "1"
    r["native"], r["fixed"] = native, {}
    if native:                          # its build has no NAT64: the docker routers translate for the nodes
        r["nat64"], r["fixed"]["nat64"] = False, NATIVE_NO_NAT64
    if r["installed"].get("names") == "image":      # a wanted name could never be installed: "wanted" is what it has
        for k in ("vendor", "model"):
            r[k], r["fixed"][k] = r["installed"].get(k, r[k]), IMAGE_NAMES
    return r


def _installed(status: dict) -> dict:
    """The installed_<key> lines of ctl.sh status as settings: {rest_port, data_path, vendor, model, debug, backbone, trel},
    the radio and baud it runs on (Reinstall gives them again) and whose its names are (names: "image" or "own")."""
    names = {"restport": "rest_port", "data": "data_path", "vendor": "vendor", "model": "model", "debug": "debug",
             "backbone": "backbone", "trel": "trel", "radio": "radio", "baud": "baud", "kernel": "kernel", "names": "names"}
    out = {}
    for k, name in names.items():
        v = status.get(f"installed_{k}")
        if v is not None:
            out[name] = int(v) if name in ("rest_port", "debug", "baud") and str(v).isdigit() else v
    return out


def install_args(cid: str) -> dict:
    """The arguments of thread-install.sh from this router's settings (computers adds radio and baud): all strings."""
    r = router_settings(cid)
    return {"backbone": r["backbone"], "trel": r["trel"], "data": r["data_path"], "vendor_name": r["vendor"], "model_name": r["model"],
            "restport": str(r["rest_port"]), "debug": str(r["debug"]), "txpower": str(r["txpower"])}


def forget_router(cid: str) -> None:
    """A computer taken off the list (computers: Remove): its router settings go too."""
    with _lock:
        gone = _cfg["routers"].pop(cid, None)
    if gone is not None:
        core.save_settings()


_load_cfg()
core.SETTINGS_SECTIONS["thread"] = lambda: _cfg


# ---- the dataset: the house's own copy, never logged, never answered ----
def _dataset() -> str:
    try:
        v = DATASET.read_text(encoding="ascii").strip().lower()
    except (OSError, UnicodeDecodeError):
        return ""
    return v if HEX_RE.match(v) and len(v) % 2 == 0 else ""


def _store_dataset(hexstr: str) -> None:
    DATASET.parent.mkdir(parents=True, exist_ok=True)
    tmp = DATASET.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as f:
        f.write(hexstr.strip().lower() + "\n")
    os.replace(tmp, DATASET)


def _tlvs(hexstr: str) -> dict:
    """The dataset's TLVs: {type: bytes}; a broken one gives what was read before it."""
    out, b, i = {}, bytes.fromhex(hexstr or ""), 0
    while i + 2 <= len(b):
        t, n = b[i], b[i + 1]
        out[t] = b[i + 2:i + 2 + n]
        i += 2 + n
    return out


def _same_network(a: str, b: str) -> bool:
    """One network: the same extended PAN id (TLV 2) and network key (TLV 5); a newer timestamp is still the same."""
    ta, tb = _tlvs(a), _tlvs(b)
    return bool(ta.get(2)) and ta.get(2) == tb.get(2) and ta.get(5) == tb.get(5)


def network_info() -> dict:
    """What may be shown of the house's network: its name, channel and extended PAN id (no key)."""
    t = _tlvs(_dataset())
    ch = t.get(0) or b""
    return {"kept": bool(t), "name": (t.get(3) or b"").decode("utf-8", "replace") or None,
            "channel": int.from_bytes(ch[1:3], "big") if len(ch) == 3 else None, "extpanid": (t.get(2) or b"").hex() or None}


# ---- a router's REST through the helper's tunnel ----
def _base(slot: int) -> str:
    return f"http://{REST_HOST}:{SLOT_PORT + slot}"


def _rest(slot: int, method: str, path: str, body=None, ctype="application/json", accept="application/json", timeout=8):
    """(status, text) of one REST call; (0, why) when it does not answer."""
    data = None if body is None else (body if ctype == "text/plain" else json.dumps(body)).encode()
    req = urllib.request.Request(_base(slot) + path, data=data, method=method,
                                 headers={"Accept": accept, **({"Content-Type": ctype} if data is not None else {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except (OSError, ValueError) as e:
        return 0, str(e)[:120]


def _json(slot: int, path: str, accept="application/json"):
    code, text = _rest(slot, "GET", path, accept=accept)
    if code != 200:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return None


def _ctl(r: dict, cmd: str, timeout=30, **kw) -> dict:
    """ctl.sh on that router through the helper: {rc, out: {key: value}} (an exception when the helper refuses)."""
    return core.helper("POST", "/v1/hosts/thread", {"host": r["host"], "user": r["user"], "cmd": cmd, **kw}, timeout)


def _computers():
    return core.use("computers")


def _list() -> list:
    """The computers with the role (the computers plug-in's last check), each with its tunnel slot (kept in the settings)."""
    pcs = _computers()
    have = pcs.with_role(ROLE) if pcs else []
    with _lock:
        slots, changed = _cfg["slots"], False
        for c in have:
            if c["id"] not in slots:
                free = [n for n in range(1, SLOTS + 1) if n not in slots.values()]
                if not free:
                    continue
                slots[c["id"]], changed = free[0], True
        for cid in [k for k in slots if k not in {c["id"] for c in have}]:
            slots.pop(cid)
            changed = True
        main = _cfg["main"] if any(c["id"] == _cfg["main"] for c in have) else (have[0]["id"] if have else "")
    if changed:
        core.save_settings()
    return [{**c, "slot": slots[c["id"]], "main": c["id"] == main} for c in have if c["id"] in slots]


def _sync_tunnels(routers: list) -> None:
    """The helper's tunnel thread<slot> goes to each router; a slot no router has loses its tunnel."""
    cur = core.helper("GET", "/v1/tunnels", None, 5).get("tunnels") or {}
    want = {f"thread{r['slot']}": r for r in routers}
    for role, r in want.items():
        # the REST port it runs with (ctl.sh status): a changed setting counts only once the role is installed again
        rport = router_settings(r["id"])["installed"].get("rest_port") or 8081
        t = cur.get(role) or {}
        if t.get("host") != r["host"] or (t.get("rport") or 8081) != rport:
            core.helper("POST", "/v1/tunnels", {"role": role, "host": r["host"], "user": r["user"], "wsl": "", "rport": rport}, 15)
    for role in cur:
        if re.fullmatch(r"thread[0-9]+", role) and role not in want:
            core.helper("POST", "/v1/tunnels", {"role": role}, 15)


# ---- one check of every router ----
def _network(r: dict, st: dict) -> None:
    """The house's dataset on this router: kept / taken from the main router / formed there / given to it. st["net"] says how."""
    slot, house = r["slot"], _dataset()
    code, have = _rest(slot, "GET", "/node/dataset/active", accept="text/plain")
    have = have.strip().lower() if code == 200 and HEX_RE.match(have.strip().lower()) else ""
    if not house:
        if not r["main"]:
            st["net"] = "waits for the main router"
            return
        if have:
            _store_dataset(have)
            st["net"] = "house"
            core.log.info(f"[thread] the house keeps the network {r['name']} has")
            return
        net = _cfg["network"]
        c, _ = _rest(slot, "PUT", "/node/dataset/active", {"NetworkName": net["name"], "Channel": net["channel"]})
        if c not in (200, 201):
            st["net"], st["error"] = "none", f"forming the network failed ({c})"
            return
        _rest(slot, "PUT", "/node/state", "enable")
        c, made = _rest(slot, "GET", "/node/dataset/active", accept="text/plain")
        if c == 200 and HEX_RE.match(made.strip().lower()):
            _store_dataset(made)
            st["net"] = "house"
            core.log.info(f"[thread] network {net['name']} formed on {r['name']}")
        return
    if not have:
        c, _ = _rest(slot, "PUT", "/node/dataset/active", house, ctype="text/plain")
        if c not in (200, 201):
            st["net"], st["error"] = "none", f"giving the network failed ({c})"
            return
        _rest(slot, "PUT", "/node/state", "enable")
        st["net"] = "house"
        core.log.info(f"[thread] {r['name']} got the house's network")
        return
    st["net"] = "house" if _same_network(have, house) else "other"
    if st["net"] == "house" and (st.get("node") or {}).get("state") == "disabled":
        _rest(slot, "PUT", "/node/state", "enable")


def _status(r: dict, st: dict, old: dict, now: float, force: bool) -> None:
    if not force and now - (old.get("status_ts") or 0) < STATUS_S:
        st["status"], st["status_ts"] = old.get("status") or {}, old.get("status_ts")
        st["installed"] = old.get("installed") or {}
        return
    try:
        res = _ctl(r, "status")
        st["status"] = res.get("out") or {} if res.get("rc") == 0 else {}
    except HTTPException as e:
        st["status"], st["error"] = {}, f"the computer: {e.detail}"
    st["status_ts"] = now
    st["installed"] = _installed(st["status"]) or old.get("installed") or {}     # a failed status keeps the last one known
    if st["status"].get("routes_fixed") not in (None, "", "0"):
        core.log.warning(f"[thread] {r['name']}: {st['status']['routes_fixed']} RA route setting(s) on the LAN put right (a loop between the border routers)")


def _leader_weight(r: dict, st: dict) -> None:
    """Its leader weight (its setting; by default the main router leads, 255, the others do not compete, 64); ot-ctl does
    not keep it over a restart: set at every check."""
    s = st.get("status") or {}
    want = router_settings(r["id"], r["main"])["leader_weight"]
    if s.get("state") in ("leader", "router", "child") and s.get("leaderweight") not in (None, "", str(want)):
        try:
            if _ctl(r, "leaderweight", weight=want).get("rc") == 0:
                core.log.info(f"[thread] {r['name']}: leader weight {s.get('leaderweight')} -> {want}")
                s["leaderweight"] = str(want)
        except HTTPException as e:
            st["error"] = f"leader weight: {e.detail}"


def _run_settings(r: dict, st: dict, old: dict) -> None:
    """Its TX power and NAT64 (its settings) through ctl.sh; ot-ctl keeps neither over a restart: a status that tells
    another value is put right. A radio that caps lower answers its own number: asked once, again when the status changes;
    a call that failed or told no value says nothing about the radio: it is asked again at the next check."""
    s = st.get("status") or {}
    w = router_settings(r["id"], r["main"])
    st["asked"] = asked = dict(old.get("asked") or {})
    nat64 = w["nat64"] and s.get("native") != "1"       # its first status: router_settings does not know it is native yet
    # a radio that refused the tx-power at its start (entry.sh txfall): it runs at its own; asking it again would fail each check
    tx = "" if s.get("txpower_fallback") else str(w["txpower"])
    for key, want, arg in (("txpower", tx, {"dbm": w["txpower"]}), ("nat64", "on" if nat64 else "off", {"on": nat64})):
        have = s.get(key)
        if have in (None, "") or have == want or want == "":
            asked.pop(key, None)
            continue
        if asked.get(key) == [want, have]:
            continue
        asked.pop(key, None)
        try:
            res = _ctl(r, key, **arg)
        except HTTPException as e:
            st["error"] = f"{key}: {e.detail}"
            continue
        got = (res.get("out") or {}).get(key)
        if res.get("rc") != 0 or not got:
            st["error"] = f"{key}: it did not work"
            continue
        asked[key], s[key] = [want, got], got
        if got != have:
            core.log.info(f"[thread] {r['name']}: {key} {have} -> {got}")


def _stuck(st: dict) -> str:
    """Why this router needs a restart ('' = it does not): its agent does not answer while its container runs, its radio
    is there but silent, or out of the network while it has the house's dataset."""
    s = st.get("status") or {}
    if not st["rest"]:
        return "its border router does not answer" if s.get("running") in ("true", "false") else ""
    if not st["rcp"]:
        return NO_RADIO
    if st.get("net") == "house" and (st.get("node") or {}).get("state") in ("disabled", "detached"):
        return "not in the network"
    return ""


def _kick(r: dict, st: dict, old: dict, now: float) -> bool:
    """A nice!nano RCP hangs after a warm reboot of its computer until its power goes (07.11). ctl.sh kick power-cycles the
    hub it sits behind (a dock): after KICK_AFTER_S without it, at most KICK_MAX times KICK_GAP_S apart; "none" (on a
    root port or a first hub, a native router) is not asked again; ctl.sh seeing the radio again starts the count over.
    A radio that is there but silent (11.12: rcp_hung, its agent died of it) gets the restart first; silent again in the
    next check (the restart did not help), its hub is cycled all the same (kick hung).
    A kick takes up to 90 s: it runs in a thread of its own, one at a time per router, and the next check reads what it
    said, so the other routers' checks do not wait. The check after "back" restarts the router at once (st kick_back).
    True while a kick runs or was just started: no restart of the router meanwhile."""
    reset = st["rcp"] or st["radio_here"] and not st["rcp_hung"]
    st["kicks"], st["kicked"] = (0, None) if reset else (old.get("kicks") or 0, old.get("kicked"))
    with _lock:
        k = _kicked.pop(r["id"], None)
        busy = r["id"] in _kicking
    if k is not None:
        core.log.warning(f"[thread] {r['name']}: its radio was gone or silent; the power cycle of its hub said: {k}")
        st["kick_back"] = k == "back"
        if k == "none" and not reset:
            st["kicks"] = KICK_MAX
    if busy:
        return True
    hung = st["rcp_hung"] and bool(old.get("rcp_hung"))
    if not (st["radio_gone"] or hung) or st["kicks"] >= KICK_MAX or now - (st["kicked"] or 0) < KICK_GAP_S \
            or st["radio_gone"] and now - (st["radio_since"] or now) < KICK_AFTER_S:
        return False
    st["kicks"], st["kicked"] = st["kicks"] + 1, now
    core.log.warning(f"[thread] {r['name']}: its radio is {'silent' if hung else 'gone'}; the power cycle of its hub, try {st['kicks']}")

    def run():
        try:
            res = (_ctl(r, "kick", timeout=90, **({"hung": True} if hung else {})).get("out") or {}).get("kick") or "?"
        except HTTPException as e:
            res = f"failed: {e.detail}"
        except Exception as e:                    # noqa: BLE001  the helper away: told, never a dead thread with no word
            res = f"failed: {type(e).__name__}"
        with _lock:
            _kicked[r["id"]] = res
            _kicking.pop(r["id"], None)

    th = threading.Thread(target=run, daemon=True, name=f"thread-kick-{r['id']}")
    with _lock:
        _kicking[r["id"]] = th
    th.start()
    return True


def _unwell(st: dict) -> bool:
    """The radio does not answer for the house: gone from the computer, its RCP silent, or the router no leader or router
    (the REST's state, else ot-ctl's in ctl.sh status while its agent runs: a tunnel down is no radio down). Never while
    it is being flashed."""
    if st["flashing"]:
        return False
    if st["radio_gone"] or (st["rest"] and not st["rcp"]):
        return True
    s = st.get("status") or {}
    return (st["node"].get("state") if st["rest"] else s.get("state") if s.get("agent") == "up" else None) not in ("leader", "router")


def _tell_radio(r: dict, st: dict, old: dict, now: float) -> None:
    """A radio that does not answer alert_min (it hangs after a reboot of its computer: nobody is at the plug): the owners
    hear of it once (core.owner_notice, the family problems list), and once more when the router is well again."""
    bad = _unwell(st)
    st["unwell_since"] = (old.get("unwell_since") or now) if bad else None
    st["radio_told"] = old.get("radio_told") if bad or st["flashing"] else None
    key = "thread." + re.sub(r"[^A-Za-z0-9_.-]", "_", str(r["id"]))[:40] + ".radio"
    if bad and not st["radio_told"] and now - st["unwell_since"] >= _cfg["alert_min"] * 60:
        core.owner_notice(key, "Thread", RADIO_LOST, (r["name"], int((now - st["unwell_since"]) / 60)))
        st["radio_told"] = now
    elif not bad and not st["flashing"] and old.get("radio_told"):
        core.owner_notice(key, "Thread", RADIO_BACK, (r["name"],))


def _tell_lan(r: dict, st: dict, old: dict) -> None:
    """ctl.sh status said forward=no_lan (its backbone lost its LAN route, the nodes' MQTT through it dies): the owners
    hear of it once, and once more when the route is back. A status that failed changes nothing."""
    s = st.get("status") or {}
    st["lan_told"] = old.get("lan_told")
    if not s:
        return
    key = "thread." + re.sub(r"[^A-Za-z0-9_.-]", "_", str(r["id"]))[:40] + ".lan"
    if s.get("forward") == "no_lan" and not st["lan_told"]:
        core.owner_notice(key, "Thread", NO_LAN, (r["name"],))
        st["lan_told"] = True
    elif s.get("forward") != "no_lan" and st["lan_told"]:
        core.owner_notice(key, "Thread", LAN_BACK, (r["name"],))
        st["lan_told"] = None


def _check_router(r: dict, now: float) -> dict:
    with _lock:
        old = dict(_routers.get(r["id"]) or {})
    if not old:                               # the first check since a home restart: a gone radio's count goes on
        old.update(_radio_kept.get(str(r["id"])) or {})
    st = {"id": r["id"], "name": r["name"], "host": r["host"], "user": r["user"], "slot": r["slot"], "main": r["main"], "ts": now, "error": None,
          "restarted": old.get("restarted"), "restart_why": old.get("restart_why"), "net": old.get("net"), "apart": old.get("apart") or 0}
    node = _json(r["slot"], "/node")
    st["rest"] = isinstance(node, dict)
    st["node"] = {k: node.get(k) for k in ("state", "extAddress", "extPanId", "networkName", "rloc16", "leaderData")} if st["rest"] else {}
    code, ver = _rest(r["slot"], "GET", "/node/coprocessor/version") if st["rest"] else (0, "")
    st["rcp"] = code == 200 and ver.strip().strip('"').strip() != ""
    # status is read every STATUS_S, at once when the REST or the radio fails, right after its radio was gone, when the
    # REST answers again (a started OTBR: its settings are put right now, not in 5 min) or when its state is not the one
    # status saw (still "disabled" from before)
    seen, back = (old.get("status") or {}).get("state"), st["rest"] and old.get("rest") is False
    _status(r, st, old, now, force=not st["rcp"] or old.get("radio_gone") or back or bool(st["node"].get("state")) and seen != st["node"].get("state"))
    if st["rest"] and st["rcp"]:
        try:
            _network(r, st)
        except OSError as e:
            st["error"] = f"the dataset file: {e.strerror}"
    _leader_weight(r, st)
    _run_settings(r, st, old)
    s = st.get("status") or {}
    # its radio is being flashed (tools/rcp-uf2-flash.sh stopped the router and the radio is in its bootloader): no restart,
    # no kick, no count of a gone radio; ctl.sh says so for 10 min at most, a killed script does not hold it longer
    st["flashing"] = s.get("flashing") == "1"
    # its radio is not on the computer (ctl.sh) and nothing answers for it: a restart cannot bring it back, the house waits
    st["radio_gone"] = s.get("radio") == "no" and not st["rcp"] and not st["flashing"]
    # since when it is gone; a check that cannot tell (the computer silent) keeps the count going; ctl.sh seeing it again
    # (its agent not up yet) starts it over, as the RCP answering does
    st["radio_here"] = s.get("radio") == "yes"
    st["radio_since"] = None if st["rcp"] or st["radio_here"] or st["flashing"] else old.get("radio_since") or (now if st["radio_gone"] else None)
    # its radio is there but its agent died of it not answering (ctl.sh status read the host journal since the start)
    st["rcp_hung"] = s.get("rcp_hung") == "1" and st["radio_here"] and not st["rcp"] and not st["flashing"]
    kicking = _kick(r, st, old, now)
    st["rest_down"] = None if st["rest"] else (old.get("rest_down") or now)
    # the REST does not answer but ctl.sh over ssh says the agent runs: the helper's tunnel (it comes back after a helper or
    # home restart), not the router - no restart for TUNNEL_CAP_S; longer than that the agent hangs: restart at once
    tunnel = not st["rest"] and s.get("running") == "true" and s.get("agent") == "up" and not st["radio_gone"]
    st["outage_restarts"] = 0 if st["rest"] else (old.get("outage_restarts") or 0)   # one REST outage: at most one restart
    if st["flashing"]:
        st["note"] = FLASHING
    elif tunnel and now - st["rest_down"] < TUNNEL_CAP_S:
        st["note"] = TUNNEL
    elif tunnel and st["outage_restarts"]:
        st["note"] = TUNNEL_BAD                                      # silent again after that restart, the agent up: the tunnel
    else:
        st["note"] = None
    _tell_radio(r, st, old, now)
    _tell_lan(r, st, old)
    why = NO_RADIO if st["radio_gone"] else "" if st["note"] else _stuck(st)
    st["bad"] = (old.get("bad") or 0) + 1 if why and not st["radio_gone"] else 0
    st["why"] = why
    # agent dead with its radio, hung past the cap, or its radio just back and the router not well: at once
    need = 1 if (s.get("agent") == "down" and s.get("radio") == "yes") or tunnel or old.get("radio_gone") or st.get("kick_back") else STUCK_CHECKS
    # its agent died at the start of a tx-power the radio refused (ctl.sh status): a restart would only try it again;
    # the agent starts without it (ctl.sh txfall), at most once per restart gap, and the row tells it (txpower_fallback)
    st["txfall"] = old.get("txfall")
    if s.get("txpower_refused") and not st["flashing"] and now - (old.get("txfall") or 0) > RESTART_GAP_S:
        st["txfall"] = now
        try:
            k = (_ctl(r, "txfall", timeout=45).get("out") or {}).get("txfall") or "?"
        except HTTPException as e:
            k = f"failed: {e.detail}"
        core.log.warning(f"[thread] {r['name']}: its radio refused TX power {s['txpower_refused']} dBm at the start; without it: {k}")
        if k == "done":
            st.update(bad=0, restarted=now, restart_why=TX_REFUSED)
        else:
            st["error"] = f"txfall: {k}"
        return st                       # no restart in the same check: it would start the agent with the same tx-power
    # its hub was just cycled and the radio is back: at once, the restart gap does not hold it (the last restart found it silent)
    if why and not st["radio_gone"] and not kicking and st["bad"] >= need and (st.get("kick_back") or now - (old.get("restarted") or 0) > RESTART_GAP_S):
        try:
            res = _ctl(r, "restart", timeout=150)
            if res.get("rc") == 0:
                st.update(restarted=now, restart_why=why, bad=0, outage_restarts=st["outage_restarts"] + (1 if tunnel else 0))
                core.log.warning(f"[thread] {r['name']} restarted: {why}")
            else:
                st["error"] = "the restart did not work"
        except HTTPException as e:
            st["error"] = f"restart: {e.detail}"
    return st


def tick() -> None:
    """One check: the routers' tunnels, each router, the node list."""
    routers = _list()
    try:
        _sync_tunnels(routers)
    except HTTPException as e:
        core.log.warning(f"[thread] tunnels: {e.detail}")
    now = time.time()
    done = {}
    for r in sorted(routers, key=lambda r: not r["main"]):      # the main router first: it has the network the others get
        done[r["id"]] = _check_router(r, now)
    _count_apart(done)
    with _lock:
        _routers.clear()
        _routers.update(done)
        _checked["ts"] = time.time()
    _keep_radio(done)
    try:                                   # a status that just told another installed REST port: its tunnel follows now
        _sync_tunnels(routers)
    except HTTPException as e:
        core.log.warning(f"[thread] tunnels: {e.detail}")
    main = next((r for r in routers if r["main"]), None)
    if main and done[main["id"]]["rest"]:
        _read_nodes({**main, "node": done[main["id"]]["node"]}, now)
        _pair_follow(main)


def _loop() -> None:
    time.sleep(20)
    while True:
        try:
            tick()
        except Exception as e:  # noqa: BLE001 - the helper or a router may be down: next time
            core.log.warning(f"[thread] check failed: {getattr(e, 'detail', e)}")
        time.sleep(CHECK_S)


core.STARTUP_TASKS.append(_loop)


# ---- nodes: the main router's device collection, the routers' diagnostics, the SRP host names of every router ----
ROLES = ("leader", "router", "child", "detached", "disabled")


def _lq(margin) -> int | None:
    """Link quality 0-3 from a link margin (dB), as OpenThread counts it."""
    if not isinstance(margin, (int, float)):
        return None
    return 3 if margin > 20 else 2 if margin > 10 else 1 if margin > 2 else 0


def _items(doc) -> list:
    data = doc.get("data") if isinstance(doc, dict) else doc
    return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []


def _ip(v) -> str:
    try:
        return ipaddress.IPv6Address(str(v or "")).compressed
    except ValueError:
        return ""


def _rloc(v) -> int | None:
    try:
        return int(str(v), 0)
    except (TypeError, ValueError):
        return None


def _match(name: str, eui: str, ext: str) -> str | None:
    """The house device a node is: the owner's pick (by EUI-64 or extended address), else an ESPHome node of that host name
    (its id, esphome_node, or the first or second level of its topics: home/thread-node-a/...)."""
    pick = _cfg["names"].get(eui) or _cfg["names"].get(ext)
    if pick:
        return pick
    if not name:
        return None
    keys = {name, name.replace("-", "_"), name.replace("_", "-")}
    for d in list(core.DEVICES.values()):
        if d.get("transport", "mqtt") != "mqtt":
            continue
        if d.get("id") in keys or d.get("esphome_node") in keys:
            return d["id"]
        topics = [str(d.get("availability_topic") or "")] + [str(c.get(k) or "") for c in d.get("controls") or [] for k in ("state_topic", "command_topic")]
        if any(keys & set(t.split("/")[:2]) for t in topics if "/" in t):
            return d["id"]
    return None


def _srp_names() -> dict:
    """{IPv6 address: host name}: the SRP hosts of every border router (a node registers with any one of them)."""
    with _lock:
        lists = [(r.get("status") or {}).get("srp") or [] for r in _routers.values()]
    names: dict = {}
    for x in (x for lst in lists for x in lst):
        host, _, addr = str(x).partition(" ")
        if host and _ip(addr) and host not in names.setdefault(_ip(addr), []):
            names[_ip(addr)].append(host)
    # an address with several names: a re-flashed node's old lease stays until it expires (node-a beside
    # node-a-0a0b0c); the name of a house device wins, else the first one seen
    out = {a: next((h for h in hs if _match(h, "", "")), hs[0]) for a, hs in names.items()}
    with _lock:                       # a node's own word at pairing, where its SRP name is still held by an old key
        told = dict(_cfg.get("told") or {})
    return {**told, **{a: h for a, h in out.items() if a not in told or _match(h, "", "")}}


def _router_names() -> dict:
    """{extended address: computer name} of the border routers."""
    with _lock:
        return {str(r["node"]["extAddress"]).lower(): r["name"] for r in _routers.values() if (r.get("node") or {}).get("extAddress")}


def _epoch(stamp) -> float:
    """An ISO time of the router's REST ("2026-11-04T07:52:28+00:00") as epoch seconds, 0 when there is none."""
    try:
        return datetime.datetime.fromisoformat(str(stamp)).timestamp() if stamp else 0.0
    except ValueError:
        return 0.0


def nodes_from(devices_doc, diags_doc, srp=None, brs=None) -> list:
    """[{ext, eui, name, role, border_router, parent, lq, rssi, links, router, device}] from /api/devices, /api/diagnostics,
    the SRP hosts ({address: name}) and the border routers ({ext: name}). links: [{node, rssi, lq}] of a router, from its own
    diagnostics or (the main router: no diagnostics of itself) from its neighbours'; lq and rssi: its best link."""
    srp, brs = srp or {}, brs or {}
    # the router keeps a device that left (a node that forgot its network rejoins with a new extended address) until it
    # expires; every device collection renews the "updated" stamp of those present: older than STALE_S behind the newest = gone
    stamps = {str((x.get("attributes") or {}).get("extAddress") or "").lower(): str((x.get("attributes") or {}).get("updated") or "")
              for x in _items(devices_doc)}
    newest = max((_epoch(s) for s in stamps.values() if _epoch(s)), default=0)
    devs = {}
    for x in _items(devices_doc):
        a = x.get("attributes") or {}
        ext = str(a.get("extAddress") or x.get("id") or "").lower()
        if not ext:
            continue
        if x.get("type") != "threadBorderRouter" and ext not in brs and _epoch(stamps.get(ext)) and newest - _epoch(stamps.get(ext)) > STALE_S:
            continue
        role = a.get("state") if x.get("type") == "threadBorderRouter" and a.get("state") in ROLES else a.get("role")
        host = str(a.get("hostname") or "").split(".")[0] or srp.get(_ip(a.get("omrIpv6Address"))) or brs.get(ext)
        devs[ext] = {"ext": ext, "eui": str(a.get("eui") or "").lower() or None, "name": host or None, "role": role or None,
                     "border_router": x.get("type") == "threadBorderRouter" or ext in brs, "rloc16": _rloc(a.get("rloc16")) or None,
                     "parent": None, "lq": None, "rssi": None, "links": [], "omr": _ip(a.get("omrIpv6Address")) or None}
    seen, mine = {}, set()                 # seen: ext -> the links others report to it
    for x in _items(diags_doc):
        a = x.get("attributes") or {}
        ext, rloc = str(a.get("extAddress") or "").lower(), _rloc(a.get("rloc16"))
        me = devs.get(ext)
        if me is None or rloc is None:
            continue
        me["rloc16"] = rloc
        for nb in a.get("routerNeighbors") or []:
            other = str(nb.get("extAddress") or "").lower()
            if other not in devs or not isinstance(nb.get("averageRssi"), (int, float)):
                continue
            link = {"rssi": nb["averageRssi"], "lq": _lq(nb.get("linkMargin"))}
            me["links"].append({"node": other, **link})
            seen.setdefault(other, []).append({"node": ext, **link})
            mine.add(ext)
    by_rloc = {d["rloc16"]: d for d in devs.values() if d["rloc16"] is not None}
    for x in _items(diags_doc):
        a = x.get("attributes") or {}
        me, rloc = devs.get(str(a.get("extAddress") or "").lower()), _rloc(a.get("rloc16"))
        if me is None or rloc is None:
            continue
        for ch in a.get("childTable") or []:
            child = by_rloc.get((rloc & 0xFC00) | int(ch.get("childId") or 0))
            if child is not None and child is not me:
                child.update(parent=me["ext"], role=child["role"] or "child")
                child["lq"] = ch.get("linkQuality") if isinstance(ch.get("linkQuality"), int) else child["lq"]
    # a node paired again (its button held) rejoins with a new extended address under the same name: the old entry
    # stays in the router's list until it expires and would show the node twice; the one renewed last is the node
    newest_of = {}
    for e, d in devs.items():
        if d["name"] and not d["border_router"]:
            k = d["name"].lower()
            if k not in newest_of or _epoch(stamps.get(e)) > _epoch(stamps.get(newest_of[k])):
                newest_of[k] = e
    devs = {e: d for e, d in devs.items() if not d["name"] or d["border_router"] or newest_of.get(d["name"].lower()) == e}
    name = {e: d["name"] or e for e, d in devs.items()}
    out = []
    for e, d in devs.items():
        if e not in mine:
            d["links"] = seen.get(e, [])
        d["links"] = sorted(({**k, "node": name[k["node"]]} for k in d["links"]), key=lambda k: -k["rssi"])
        if d["links"]:
            d.update(rssi=d["links"][0]["rssi"], lq=d["links"][0]["lq"])
        d["parent"] = name.get(d["parent"]) if d["parent"] else None
        d["router"] = d["role"] in ("router", "leader")
        d["device"] = _match(d["name"] or "", d["eui"] or "", d["ext"])
        d["label"] = _cfg["labels"].get(d["ext"]) or None
        d.pop("rloc16", None)
        out.append(d)
    return sorted(out, key=lambda d: (not d["border_router"], not d["router"], d["name"] or d["ext"]))


def _ask_devices(slot: int) -> None:
    """A new device collection on the main router, on its own: in one list with network diagnostics it never ran (a
    diagnostic of the router itself fails and the tasks after it time out). The old tasks go, not while a pairing runs."""
    if _pair.get("state") != "open":
        _rest(slot, "DELETE", "/api/actions", accept=JSONAPI)
    _rest(slot, "DELETE", "/api/diagnostics", accept=JSONAPI)
    _rest(slot, "POST", "/api/actions", {"data": [{"type": "updateDeviceCollectionTask",
                                                   "attributes": {"maxAge": 30, "maxRetries": 3, "deviceCount": 64, "timeout": 60}}]},
          ctype=JSONAPI, accept=JSONAPI)


def _ask_diagnostics(slot: int, devs: list, main_ext: str) -> None:
    """The neighbours of each router but the main one (its own diagnostics fail); one task runs at a time and every
    timeout counts from now, so each next one gets more."""
    want = [d["ext"] for d in devs if (d["router"] or d["border_router"]) and d["ext"] != main_ext][:16]
    tasks = [{"type": "getNetworkDiagnosticTask", "attributes": {"destination": ext, "types": ["extAddress", "rloc16", "childTable", "routerNeighbors"],
                                                                 "timeout": 30 + 15 * i}} for i, ext in enumerate(want)]
    if tasks:
        _rest(slot, "POST", "/api/actions", {"data": tasks}, ctype=JSONAPI, accept=JSONAPI)


def _only_itself(devs: list, now: float) -> bool:
    """A router that just started holds only itself until its first device collection: no read of the network. The longer
    list stands then, and a collection is asked at once; a list of one is taken when the next one is due (a network that
    really is one router)."""
    had = _nodes["list"] if _nodes["ts"] else _nodes.get("kept") or []
    if len(devs) != 1 or len(had) < 2:
        _nodes.pop("held", None)
        return False
    if not _nodes.get("held"):
        _nodes.update(held=True, asked=0.0)
    return now - (_nodes["asked"] or now) < NODES_S


def _read_nodes(main: dict, now: float) -> None:
    """Every check: the node list from what the main router has; every NODES_S a new device collection, the check after
    it the diagnostics of the routers it found."""
    slot = main["slot"]
    devs = nodes_from(_json(slot, "/api/devices", JSONAPI), _json(slot, "/api/diagnostics", JSONAPI), _srp_names(), _router_names())
    with _lock:
        if devs and not _only_itself(devs, now):
            _nodes.update(list=devs, ts=now)
            _keep_nodes(devs)
        stage = _nodes.get("stage")
        due = now - _nodes["asked"] >= NODES_S
        _nodes["stage"] = "devices" if due else "diagnostics" if stage == "devices" else stage
        if due:
            _nodes["asked"] = now
    if due:
        _ask_devices(slot)
    elif stage == "devices":
        _ask_diagnostics(slot, devs, str((main.get("node") or {}).get("extAddress") or "").lower())


def marks() -> dict:
    """{device id: "router"}: the house devices that are Thread routers (the map marks them)."""
    with _lock:
        return {d["device"]: "router" for d in _nodes["list"] if d["device"] and d["router"] and not d["border_router"]}


# ---- pairing: the commissioner on the main router ----
def dataset() -> str:
    """The house's Thread dataset (hex TLVs) for a plug-in that commissions onto it (matter); never log or answer it."""
    return _dataset() or ""


def role_active(computer: dict) -> bool:
    """For the plug-in computers: this computer's border router answers and is on the house's network."""
    with _lock:
        r = _routers.get(computer.get("id")) or next((x for x in _routers.values() if computer.get("host") and x.get("host") == computer["host"]), None)
        return bool(r and r.get("rest") and (r.get("node") or {}).get("state") in ("leader", "router", "child"))


def routers() -> list:
    """For the watchdog: a copy of each border router's last state (see _routers)."""
    with _lock:
        return [dict(r) for r in _routers.values()]


def _main() -> dict | None:
    with _lock:
        return next((dict(r) for r in _routers.values() if r["main"]), None)


def _pair_follow(main: dict) -> None:
    """The open pairing's state: the task's status (with an EUI-64), else a node that was not there before."""
    with _lock:
        p = dict(_pair)
    if p.get("state") != "open":
        return
    now = time.time()
    if p.get("task"):
        doc = _json(p["slot"], "/api/actions/" + p["task"], JSONAPI)
        a = ((doc or {}).get("data") or {}).get("attributes") if isinstance((doc or {}).get("data"), dict) else {}
        s = (a or {}).get("status")
        state = {"completed": "joined", "stopped": "timeout", "failed": "failed"}.get(s)
    else:
        known = set(p.get("known") or [])
        new = [d for d in _nodes["list"] if d["ext"] not in known]
        state = "joined" if new else None
        if new:
            p["node"] = new[0]["name"] or new[0]["ext"]
        if not new and now - (p.get("asked") or 0) > 20:     # the device collection asked again while it is open
            _rest(p["slot"], "POST", "/api/actions", {"data": [{"type": "updateDeviceCollectionTask",
                                                                  "attributes": {"maxAge": 10, "maxRetries": 2, "deviceCount": 64, "timeout": 20}}]},
                  ctype=JSONAPI, accept=JSONAPI)
            p["asked"] = now
    if state is None and now > p["until"] + 15:
        state = "timeout"
    with _lock:
        if _pair.get("started") == p.get("started"):
            _pair.update({k: v for k, v in p.items() if k in ("asked", "node")})
            if state:
                _pair["state"] = state
                core.log.info(f"[thread] pairing on {p['router']}: {state}")


class PairBody(core.Body):
    pskd: str = ""                 # empty: the public code of the Yash firmware (one button, no code to type)
    eui: str = ""


def _srp_hosts() -> dict:
    """{host name: IPv6 address} the routers' SRP servers have now (ctl.sh status of each router that answers)."""
    out = {}
    with _lock:
        rs = [dict(r) for r in _routers.values() if r.get("rest")]
    for r in rs:
        try:
            res = _ctl(r, "status")
        except Exception:                                    # noqa: BLE001 - a router that does not answer adds none
            continue
        for line in (res.get("out") or {}).get("srp") or []:
            h, _, a = line.partition(" ")
            out.setdefault(h.lower(), a)
    return out


def _pair_one(main: dict, name: str, addr: str, pm, broker: str) -> dict | None:
    """The house's pair request to one node over Thread (plug-in pair: its account, OTA password, card); None when the node
    does not answer it at all (an older or a foreign firmware), else {node, ok, error?}."""
    def deliver(rec):
        try:
            res = _ctl(main, "pair", timeout=50, addr=addr, form=pm.thread_form(rec, broker, core.node_broker_port()))
        except Exception as e:                               # noqa: BLE001 - the helper refused or timed out
            raise RuntimeError(str(getattr(e, "detail", e))) from None
        out = res.get("out") or {}
        rep = out.get("pair_reply") or {}
        if not out.get("pair_status"):
            raise RuntimeError(rep.get("error") or "the node did not answer")
        return {"ok": out["pair_status"] == 200 and rep.get("ok") is True, "reply": rep, "error": rep.get("error") or f"HTTP {out['pair_status']}"}
    try:
        r = pm.pair_with(name, deliver, via="thread")
    except HTTPException as e:
        if e.status_code == 502:
            return None
        core.log.warning(f"[thread] pairing {name}: {e.detail}")
        return {"node": name, "ok": False, "error": str(e.detail)[:160]}
    core.log.info(f"[thread] {r['node']} paired over Thread")
    return {"node": r["node"], "ok": True}


def _remember(addr: str, name: str) -> None:
    """The name a node told at its address (the Nodes list shows it; kept for the last 64 addresses)."""
    with _lock:
        told = dict(_cfg.get("told") or {})
        told.pop(addr, None)
        told[addr] = name
        _cfg["told"] = dict(list(told.items())[-64:])
    core.save_settings()


def _probe(main: dict, addr: str) -> tuple:
    """(HTTP status, node name) of an empty pair request to that address (0: no answer); a Yash node waiting for the
    house answers 400 with its name, a paired one 409."""
    try:
        out = (_ctl(main, "pair", timeout=50, addr=addr, form={}) or {}).get("out") or {}
    except Exception:                                        # noqa: BLE001 - the helper refused or timed out
        return 0, ""
    return int(out.get("pair_status") or 0), str((out.get("pair_reply") or {}).get("node") or "").lower()


def _candidates(main: dict | None = None) -> dict:
    """{address: SRP name or ""}: every SRP host of the routers and every node's OMR address from the device collection
    (a node that forgot its network registers with a new SRP key; its old name stays held by the old one, so the SRP
    server refuses it: then only its OMR address finds it). The main router's own device list is read fresh here: the
    house's copy is up to a check (CHECK_S) old."""
    out = {a: n for n, a in _srp_hosts().items()}
    with _lock:
        for d in _nodes["list"]:
            if d.get("omr") and not d.get("border_router"):
                out.setdefault(d["omr"], "")
    doc = _json(main["slot"], "/api/devices", JSONAPI) if main else None
    for x in (doc or {}).get("data") or []:
        a = x.get("attributes") if isinstance(x, dict) else None
        ip = _ip((a or {}).get("omrIpv6Address")) if isinstance(a, dict) and a.get("role") != "leader" else None
        if ip:
            out.setdefault(ip, "")
    return out


def _auto_pair(started: float) -> None:
    """While a pairing is open (and AUTO_PAIR_AFTER_S after): a Yash node that joined is on Thread but not on the broker;
    each SRP host that is not online and not a name the house has gets the pair request once."""
    pm, broker = core.use("pair"), (os.environ.get("BIND_ADDRESS") or "").strip()
    if pm is None or not broker or broker in ("0.0.0.0", "::"):
        core.log.warning("[thread] no automatic pairing: the plug-in pair or BIND_ADDRESS is missing")
        return
    tried = set()
    while True:
        with _lock:
            p = dict(_pair)
        if p.get("started") != started or (p.get("state") == "closed" and not p.get("node")) \
                or time.time() > p.get("until", 0) + AUTO_PAIR_AFTER_S:
            return                                           # closed by pair_stop with no node in: nothing left to pair
        main = _main()
        todo = [a for a, srp_name in (_candidates(main).items() if main and main["rest"] else [])
                if a not in tried and not (srp_name and core.retained_values([f"{srp_name}/status"], timeout=2.0).get(f"{srp_name}/status") == "online")]
        # an empty request first: a Yash node waiting for the house answers 400 and its name (no record is touched);
        # nothing answers yet (still joining, an old lease, an older firmware): asked again in the next round. All at
        # once: one dead address (an old SRP lease) used to hold the new node back by its whole timeout, every round
        with ThreadPoolExecutor(PROBES) as ex:
            probes = list(zip(todo, ex.map(lambda a: _probe(main, a), todo)))
        for addr, (st, name) in probes:
            if st == 0:
                continue
            if name and pm.NODE_RE.fullmatch(name):
                _remember(addr, name)
            tried.add(addr)
            if st != 400 or not pm.NODE_RE.fullmatch(name) or pm._taken(name):   # 409: paired already; else not ours
                continue
            res = _pair_one(main, name, addr, pm, broker)
            if res:
                with _lock:
                    if _pair.get("started") == started:
                        _pair.setdefault("paired", []).append(res)
        time.sleep(4)


def _pair_view() -> dict:
    with _lock:
        p = dict(_pair)
    return {"state": p.get("state") or "idle", "eui": p.get("eui"), "router": p.get("router"), "node": p.get("node"),
            "left": max(0, int(p["until"] - time.time())) if p.get("state") == "open" else 0, "paired": list(p.get("paired") or [])}


@core.app.post("/api/thread/pair")
def api_pair(body: PairBody, request: Request):
    """The commissioner on the main router lets one device in for 3 minutes: by its EUI-64 (followed to joined / timeout)
    or any device with that PSKd. The PSKd is not kept, logged or answered."""
    core.house_token_only(request)
    pskd, eui = body.pskd.strip().upper() or PUBLIC_PSKD, body.eui.strip().lower().replace(":", "").replace("-", "")
    if not PSKD_RE.match(pskd):
        raise HTTPException(400, "PSKd: 6-32 characters, capital letters and digits, no I, O, Q or Z")
    if eui and not EUI_RE.match(eui):
        raise HTTPException(400, "EUI-64: 16 hexadecimal digits")
    return _open_pair(pskd, eui)


def _open_pair(pskd: str, eui: str) -> dict:
    main = _main()
    if not main or not main["rest"]:
        raise HTTPException(503, "the main Thread border router does not answer")
    if not _dataset():
        raise HTTPException(409, "the house has no Thread network yet")
    with _lock:
        if _pair.get("state") == "open" and time.time() < _pair["until"]:
            raise HTTPException(409, "a pairing is open already")
    p = {"state": "open", "eui": eui or None, "router": main["name"], "slot": main["slot"], "started": time.time(),
         "until": time.time() + PAIR_S, "task": None, "node": None, "public": pskd == PUBLIC_PSKD and not eui,
         "known": [d["ext"] for d in (_nodes["list"] if _nodes["ts"] else _nodes.get("kept") or [])]}     # before the first fresh read: the kept list
    if eui:
        code, text = _rest(main["slot"], "POST", "/api/actions", {"data": [{"type": "addThreadDeviceTask",
                                                                           "attributes": {"eui": eui, "pskd": pskd, "timeout": PAIR_S}}]},
                           ctype=JSONAPI, accept=JSONAPI)
        try:
            data = json.loads(text).get("data") if code in (200, 201, 202) else None
            p["task"] = str((data[0] if isinstance(data, list) else data)["id"])
        except (ValueError, TypeError, KeyError, IndexError, AttributeError):
            raise HTTPException(502, f"the border router did not take the device ({code})")
    else:
        res = _ctl(main, "joiner", pskd=pskd, eui="*")
        if res.get("rc") != 0:
            raise HTTPException(502, "the border router did not open the commissioner")
    with _lock:
        _pair.clear()
        _pair.update(p)
    core.log.info(f"[thread] pairing open on {main['name']} for {PAIR_S} s" + (f" (EUI-64 {eui})" if eui else ""))
    threading.Thread(target=_auto_pair, args=(p["started"],), daemon=True, name="thread-pair").start()
    return _pair_view()


# ---- the Add / bind window (plug-in connect): the same pairing on the public code, held while a window is open ----
def _live(p: dict) -> bool:
    """The router still lets devices in: open, or a node joined and the window has not run out."""
    return p.get("state") in ("open", "joined") and time.time() < float(p.get("until") or 0)


def pairing_open() -> bool:
    """A pairing is open now (the Thread page's or a window's)."""
    with _lock:
        return _live(_pair)


def pair_keep() -> dict:
    """Open the pairing on the public code, or keep it open: a public one is added again on the router and runs PAIR_S
    from now, the same pairing (its auto pairing and paired list go on; a node that joined counts as known). One opened
    with an EUI-64 or its own code stays as it is. Right after a start (no check yet) the state is "waiting", no error."""
    with _lock:
        p, fresh = dict(_pair), not _checked["ts"]
    main = _main()
    if fresh and not (main and main["rest"]):
        with _lock:                                          # after a start, before the first check: no error, the next renewal opens it
            if not _live(_pair):
                _pair.clear()
                _pair["state"] = "waiting"
        return _pair_view()
    if not _live(p):
        return _open_pair(PUBLIC_PSKD, "")
    if not p.get("public"):
        return _pair_view()
    if not main or not main["rest"]:
        raise HTTPException(503, "the main Thread border router does not answer")
    if _ctl(main, "joiner", pskd=PUBLIC_PSKD, eui="*").get("rc") != 0:
        raise HTTPException(502, "the border router did not open the commissioner")
    with _lock:
        if _pair.get("started") == p["started"] and _live(_pair):
            known = set(_pair.get("known") or []) | {d["ext"] for d in _nodes["list"]}
            _pair.update(state="open", until=time.time() + PAIR_S, known=sorted(known))
    return _pair_view()


def pair_stop() -> None:
    """Close the pairing in the house: the view says closed; the auto pairing ends, or finishes a node that joined (its
    AUTO_PAIR_AFTER_S). The router's joiner entry runs out by itself (PAIR_S at most; ctl.sh cannot take it back)."""
    with _lock:
        if _live(_pair):
            _pair.update(state="closed", until=time.time())
            core.log.info("[thread] pairing closed")


@core.app.get("/api/thread/pair")
def api_pair_status(request: Request):
    core.house_token_only(request)
    main = _main()
    if main and main["rest"]:
        _pair_follow(main)
    return _pair_view()


# ---- the Settings page ----
def _yash(name: str) -> bool:
    """A yashGen node: fwdesc keeps its description or pair paired it. Its card comes from pair, never from HA discovery."""
    for plug, fn in (("fwdesc", "known"), ("pair", "paired")):
        api = core.use(plug)
        try:
            if name and api and getattr(api, fn)(name):
                return True
        except Exception:                                    # noqa: BLE001 - an older plug-in without the call: not known
            continue
    return False


def _view() -> dict:
    with _lock:
        routers = sorted((dict(r) for r in _routers.values()), key=lambda r: (not r["main"], r["name"].lower()))
        nodes = [dict(n) for n in _nodes["list"]] if _nodes["ts"] else [dict(n, stale=True) for n in _nodes.get("kept") or []]
    for n in nodes:              # matched again: a card made since the last read (a paired node) shows at once
        n["device"] = _match(n.get("name") or "", n.get("eui") or "", n.get("ext") or "")
        n["yash"] = not n.get("border_router") and _yash(n.get("name") or "")
    for r in routers:
        for k in ("slot", "user"):
            r.pop(k, None)
        r["settings"] = router_settings(r["id"], r["main"])     # wanted, with "installed" (Settings -> Thread -> Network)
    return {"network": {**network_info(), "want": dict(_cfg["network"])}, "routers": routers, "nodes": nodes, "nodes_ts": _nodes["ts"],
            "main": next((r["id"] for r in routers if r["main"]), None), "pair": _pair_view(), "marks": marks(), "alert_min": _cfg["alert_min"]}


@core.app.get("/api/thread")
def api_view(request: Request):
    core.house_token_only(request)
    return _view()


@core.app.get("/api/thread/marks")
def api_marks(request: Request):
    """{device id: "router"} for the map (anyone who sees the map)."""
    return marks()


class SettingsBody(core.Body):
    main: str | None = None
    name: str | None = None
    channel: int | None = None
    alert_min: int | None = None   # a radio not answering this long: the owners' phones hear of it
    routers: dict | None = None    # {computer id: {setting: value}}: those given change, null = back to its default


@core.app.patch("/api/thread")
def api_settings(body: SettingsBody, request: Request):
    """The main router (it leads and commissions); the name and channel a new network gets (an existing one keeps its own)."""
    core.house_token_only(request)
    with _lock:
        if body.main is not None:
            if body.main and body.main not in {c["id"] for c in (_computers().with_role(ROLE) if _computers() else [])}:
                raise HTTPException(400, "not a computer with a Thread border router")
            _cfg["main"] = body.main
        if body.name is not None:
            if not 1 <= len(body.name.strip()) <= 16:
                raise HTTPException(400, "a network name of 1-16 characters")
            _cfg["network"]["name"] = body.name.strip()
        if body.channel is not None:
            if not 11 <= body.channel <= 26:
                raise HTTPException(400, "a channel 11-26")
            _cfg["network"]["channel"] = body.channel
        if body.alert_min is not None:
            if not 1 <= body.alert_min <= ALERT_MAX:
                raise HTTPException(400, f"alert_min: 1-{ALERT_MAX}")
            _cfg["alert_min"] = body.alert_min
        if body.routers is not None:
            known = {c["id"] for c in (_computers().with_role(ROLE) if _computers() else [])} | set(_cfg["routers"])
            new = {}
            for cid, ch in body.routers.items():
                if cid not in known or not isinstance(ch, dict):
                    raise HTTPException(400, f"{cid}: not a computer with a Thread border router")
                cur = dict(_cfg["routers"].get(cid) or {})
                for k, v in ch.items():
                    if k not in ROUTER_DEFAULTS:
                        raise HTTPException(400, f"{k}: not a router setting")
                    if v is None and k != "leader_weight":
                        cur.pop(k, None)
                        continue
                    try:
                        cur[k] = _router_field(k, v)
                    except ValueError as e:
                        raise HTTPException(400, f"{cid}: {e}") from None
                new[cid] = _router_cfg(cur)
            _cfg["routers"].update(new)
    core.save_settings()
    threading.Thread(target=tick, daemon=True).start()
    return _view()


class NameBody(core.Body):
    node: str                      # its EUI-64 or extended address
    device: str = ""               # the house device it is ("" = by its host name again)


@core.app.post("/api/thread/node")
def api_node(body: NameBody, request: Request):
    """Which house device a node is, picked by hand."""
    core.house_token_only(request)
    key = body.node.strip().lower()
    if not EUI_RE.match(key):
        raise HTTPException(400, "node: its EUI-64 or extended address")
    if body.device and body.device not in core.DEVICES:
        raise HTTPException(404, "no such device")
    with _lock:
        if body.device:
            _cfg["names"][key] = body.device
        else:
            _cfg["names"].pop(key, None)
        for n in _nodes["list"]:
            n["device"] = _match(n["name"] or "", n["eui"] or "", n["ext"])
    core.save_settings()
    return _view()


class LabelBody(core.Body):
    node: str                                  # its extended address
    name: str = Field(default="", max_length=40)   # "" = no name of its own


@core.app.post("/api/thread/label")
def api_label(body: LabelBody, request: Request):
    """The owner's name of a node that is no device of the house (a bare router): the Thread page and the map show it."""
    core.house_token_only(request)
    key, name = body.node.strip().lower(), " ".join(body.name.split())
    if not EUI_RE.match(key):
        raise HTTPException(400, "node: its extended address")
    with _lock:
        if name:
            _cfg["labels"][key] = name
        else:
            _cfg["labels"].pop(key, None)
        for n in _nodes["list"]:
            n["label"] = _cfg["labels"].get(n["ext"]) or None
    core.save_settings()
    return _view()


def _on_rename(old: str, new: str) -> None:
    with _lock:
        for k, v in list(_cfg["names"].items()):
            if v == old:
                _cfg["names"][k] = new


core.ON_RENAME.append(_on_rename)


# ---- health ----
def _clock(ts: float) -> str:
    return time.strftime("%H:%M", time.localtime(ts))


def _health() -> list:
    with _lock:
        routers = [dict(r) for r in _routers.values()]
    if not routers:
        pcs = _computers()
        if pcs and pcs.with_role(ROLE):
            return []                  # installed, not checked yet
        return [core.health_row("thread", "warn", "Thread", "no border router",
                                "Install the role Thread border router on a computer with a Thread radio", link="computers")]
    rows, now, many = [], time.time(), len(routers) > 1
    for r in sorted(routers, key=lambda r: (not r["main"], r["name"])):
        rid, title = f"thread:{r['id']}", "Thread border router {0}"
        s = r.get("status") or {}
        if r.get("note"):
            rows.append(core.health_row(rid, "bad" if r["note"] == TUNNEL_BAD else "warn", title, r["note"], "", (r["name"],), link="thread"))
        elif r.get("radio_gone"):
            rows.append(core.health_row(rid, "bad", title, NO_RADIO, "Is the radio plugged in? When it is back the house restarts the border router",
                                        (r["name"],), link="computers"))
        elif not r["rest"]:
            rows.append(core.health_row(rid, "bad", title, "its border router does not answer", "The house restarts it; still so: is the computer on?",
                                        (r["name"],), link="computers", cmd="sudo journalctl -t otbr-agent -n 50"))
        elif not r["rcp"]:
            rows.append(core.health_row(rid, "bad", title, NO_RADIO, "Is the radio plugged in? The house restarts the border router",
                                        (r["name"],), link="computers"))
        elif r.get("net") == "other":
            rows.append(core.health_row(rid, "bad", title, "on another Thread network", "Remove the role from the computer and install it again",
                                        (r["name"],), link="computers"))
        elif r.get("why"):
            rows.append(core.health_row(rid, "warn", title, r["why"], "", (r["name"],), link="thread"))
        elif s.get("native") == "1" and s.get("kernel") and (r.get("installed") or {}).get("kernel") not in (None, s["kernel"]):
            rows.append(core.health_row(rid, "warn", title, "its system was updated (kernel {1}, installed on {2})",
                                        "Check it still routes; install the role again if not", (r["name"], s["kernel"], r["installed"]["kernel"]),
                                        link="computers"))
        elif s.get("txpower_fallback"):
            rows.append(core.health_row(rid, "warn", title, TX_REFUSED, "Set its TX power empty (the radio's own) or to another number",
                                        (r["name"], s["txpower_fallback"]), link="thread"))
        elif many and s.get("trel_peers") == "0":
            rows.append(core.health_row(rid, "warn", title, "no other border router seen over the LAN (TREL)",
                                        "Both on the same LAN, UDP and mDNS let through the firewall", (r["name"],), link="thread"))
        elif r.get("restarted") and now - r["restarted"] < RESTART_SHOWN_S:
            rows.append(core.health_row(rid, "warn", title, "restarted by the house at {1}: {2}", "", (r["name"], _clock(r["restarted"]), r.get("restart_why") or ""),
                                        link="thread"))
        else:
            rows.append(core.health_row(rid, "ok", title, "", "", (r["name"],)))
    main = next((r for r in routers if r["main"]), None)
    if main and main["rest"]:
        rows.append(_leader_row(main, routers))
    return rows


def _partition(r: dict):
    """The partition a router that answers is in; None when it says none."""
    node = r.get("node") or {}
    return (node.get("leaderData") or {}).get("partitionId") if node.get("state") in ("leader", "router", "child") else None


def _is_apart(r: dict, mine) -> bool:
    """In another partition than the main router's; a router on another dataset is no split: it never joins again, and its
    own row says what to do."""
    return mine is not None and r.get("net") != "other" and _partition(r) not in (None, mine)


def _count_apart(done: dict) -> None:
    mine = next((_partition(r) for r in done.values() if r["main"]), None)
    for r in done.values():
        r["apart"] = r["apart"] + 1 if _is_apart(r, mine) else 0


def _leader_row(main: dict, routers: list) -> dict:
    """Any router, or a device, may lead a whole network: worth a look only when the main router is outside it or the network split."""
    state = (main.get("node") or {}).get("state")
    if state not in ("leader", "router", "child"):
        return core.health_row("thread:leader", "warn", "Thread leader", "the main border router {0} is not in the network",
                               "Thread keeps its leader while the network holds; the weight counts only if the network splits or the leader goes away",
                               (main["name"],), link="thread")
    apart = [r["name"] for r in routers if r.get("apart", 0) >= SPLIT_CHECKS]
    if apart:
        return core.health_row("thread:leader", "warn", "Thread leader", "the network is split: {1} apart from the main border router {0}",
                               "A split usually joins again by itself; if it stays, look at the radios and the channel",
                               (main["name"], ", ".join(apart)), link="thread")
    if state == "leader":
        return core.health_row("thread:leader", "ok", "Thread leader", "the main border router {0}", "", (main["name"],))
    leader = next((r for r in routers if (r.get("node") or {}).get("state") == "leader"), None)
    if leader:
        return core.health_row("thread:leader", "ok", "Thread leader", "{0} leads, not the main border router {1}", "", (leader["name"], main["name"]))
    return core.health_row("thread:leader", "ok", "Thread leader", "a Thread device leads, the main border router {0} is in the network", "", (main["name"],))


core.HEALTH_CHECKS.append(_health)


# ---- the last node list on disk: after a restart the map and the Thread page name the routers at once (stale) ----
def _keep_nodes(devs: list) -> None:
    try:
        core.atomic_json_dump(NODES_FILE, devs, indent=1, ensure_ascii=False)
    except OSError as e:
        core.log.warning(f"[thread] {NODES_FILE.name}: {e.strerror}")


def _kept_nodes() -> list:
    try:
        v = json.loads(NODES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [n for n in v if isinstance(n, dict) and n.get("ext")] if isinstance(v, list) else []


_nodes["kept"] = _kept_nodes()


# ---- a gone radio's count on disk: after a home restart its kicks are not repeated and "back" still comes ----
def _kept_radio() -> dict:
    try:
        v = json.loads(RADIO_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(v, dict):
        return {}
    return {str(k): {x: e.get(x) for x in RADIO_KEYS if isinstance(e.get(x), (int, float)) and not isinstance(e.get(x), bool)}
            for k, e in v.items() if isinstance(e, dict)}


def _keep_radio(done: dict) -> None:
    """Only routers with something to keep; written only when it changed (a check every minute, the disk left alone)."""
    keep = {str(k): {x: st[x] for x in RADIO_KEYS if st.get(x)} for k, st in done.items()}
    keep = {k: v for k, v in keep.items() if v}
    if keep == _radio_kept:
        return
    try:
        core.atomic_json_dump(RADIO_FILE, keep, indent=1)
    except OSError as e:
        core.log.warning(f"[thread] {RADIO_FILE.name}: {e.strerror}")
        return
    _radio_kept.clear()
    _radio_kept.update(keep)


_radio_kept: dict = _kept_radio()


def _map_things() -> list:
    """The home map: a Thread router or border router that is no device of the house; before the first fresh read after a
    start the kept list stands in, with no online state (stale)."""
    with _lock:
        fresh = bool(_nodes["ts"])
        nodes = [dict(n) for n in (_nodes["list"] if fresh else _nodes.get("kept") or [])]
    for n in nodes:
        n["label"] = _cfg.get("labels", {}).get(n["ext"]) or n.get("label")
    return [{"id": "thread:" + str(n["ext"]), "name": str(n.get("label") or n.get("name") or "Thread " + str(n["ext"])[-4:]), "kind": "router",
             "online": True if fresh else None, "stale": not fresh, "detail": "Thread border router" if n.get("border_router") else "Thread router"}
            for n in nodes if n.get("ext") and not n.get("device") and (n.get("router") or n.get("border_router"))]


core.MAP_THINGS.append(_map_things)
core.VIRTUAL_PREFIXES.append("thread:")       # a bare router on the map is no registry device

