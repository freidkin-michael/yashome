"""thread: the house's Thread network over its border routers (role "Thread border router" of plug-in computers). Fake OTBR
REST servers stand behind the tunnel slots, a fake helper answers ctl.sh; the role's install script is rendered with stub
commands. The dataset is the house's: it must never show in an answer, a health row or the log."""
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

import app as core

me = sys.modules["yashome_plugins.thread"]
REPO = Path(__file__).resolve().parents[2]
HOUSE = {"Authorization": "Bearer test-token-not-real"}
# made-up datasets: TLV 0 channel 15, 2 extended PAN id, 3 name, 5 network key
NET_A = "000300000f" + "0208" + "1111111111111111" + "0307" + b"Yashome".hex() + "0510" + "aa" * 16
NET_B = "000300000f" + "0208" + "2222222222222222" + "0307" + b"Yashome".hex() + "0510" + "bb" * 16
KEY_A = "aa" * 16
# made-up extended addresses: the two border routers and two ESP32-C6 routers (bench, kitchen)
EXT_DELL, EXT_BED, EXT_BENCH, EXT_KITCHEN = "0011223344550001", "0011223344550002", "0011223344550003", "0011223344550004"


class Otbr:
    """One fake border router: the REST paths the plug-in uses in the shapes the live OTBR answers, every request recorded.
    Its device collection holds only itself (as at its start) until an updateDeviceCollectionTask copies `network` in;
    a list of tasks with a network diagnostic of the router itself fails as a whole, as on the live one."""

    def __init__(self, ext, dataset="", state="disabled"):
        self.ext, self.dataset, self.state, self.up, self.rcp, self.partition = ext, dataset, state, True, True, 1
        self.calls, self.actions, self.diags = [], {}, []
        self.devices = [{"id": ext, "type": "threadBorderRouter", "attributes": {
            "extAddress": ext, "mlEidIid": "0000000000000000", "omrIpv6Address": "::", "hostname": "", "role": "", "state": "disabled",
            "rloc16": "0x0000", "extPanId": "1111111111111111", "baState": "enabled"}}]
        self.network, self.diag_of = None, {}        # what a device collection finds; {ext: networkDiagnostics attributes}
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body=None, ctype="application/json"):
                data = b"" if body is None else (body if isinstance(body, str) else json.dumps(body)).encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _do(self, method):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n).decode() if n else ""
                fake.calls.append((method, self.path, self.headers.get("Content-Type"), body))
                if not fake.up:
                    return self._send(502)
                p = self.path
                if (method, p) == ("GET", "/node"):
                    return self._send(200, {"baId": "00112233445566770011223344556677", "baState": "", "state": fake.state, "routerCount": 4,
                                            "rlocAddress": "fd00:db8::ff:fe00:e000", "extAddress": fake.ext, "networkName": "Yashome" if fake.dataset else "",
                                            "rloc16": "0xe000", "routerId": 56, "leaderData": {"partitionId": fake.partition, "weighting": 255, "dataVersion": 1,
                                                                                              "stableDataVersion": 1, "leaderRouterId": 56},
                                            "extPanId": "1111111111111111"})
                if (method, p) == ("GET", "/node/coprocessor/version"):
                    return self._send(200, json.dumps("OPENTHREAD/RCP 2.5.3")) if fake.rcp else self._send(500)
                if p == "/node/dataset/active":
                    if method == "GET":
                        return self._send(200, fake.dataset, "text/plain") if fake.dataset else self._send(204)
                    if fake.dataset and fake.state not in ("disabled", "detached"):
                        return self._send(409)
                    fake.dataset = NET_A if body.startswith("{") else body.strip()
                    return self._send(201)
                if (method, p) == ("PUT", "/node/state"):
                    fake.state = "leader" if json.loads(body) == "enable" else "disabled"
                    return self._send(200)
                if p == "/api/actions":
                    if method == "DELETE":
                        fake.actions.clear()
                        return self._send(204)
                    out, batch = [], json.loads(body)["data"]
                    broken = any(t["type"] == "getNetworkDiagnosticTask" and t["attributes"]["destination"] == fake.ext for t in batch)
                    for t in batch:
                        tid = f"t{len(fake.actions) + 1}"
                        fake.actions[tid] = {**t, "id": tid, "attributes": {**t["attributes"], "status": "pending"}}
                        out.append(json.loads(json.dumps(fake.actions[tid])))
                        fake.actions[tid]["attributes"]["status"] = fake._run(t, broken)
                    return self._send(200, {"data": out})
                m = re.fullmatch(r"/api/actions/(\w+)", p)
                if m and m.group(1) in fake.actions:
                    return self._send(200, {"data": fake.actions[m.group(1)]})
                if p == "/api/devices":
                    return self._send(200, {"data": fake.devices})
                if p == "/api/diagnostics":
                    if method == "DELETE":
                        fake.diags.clear()
                        return self._send(204)
                    return self._send(200, {"data": fake.diags})
                return self._send(404)

            def do_GET(self):
                self._do("GET")

            def do_PUT(self):
                self._do("PUT")

            def do_POST(self):
                self._do("POST")

            def do_DELETE(self):
                self._do("DELETE")

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def _run(self, t, broken):
        if t["type"] == "addThreadDeviceTask":
            return "pending"
        if broken:
            return "failed" if t["type"] == "getNetworkDiagnosticTask" else "stopped"
        if t["type"] == "updateDeviceCollectionTask":
            if self.network is not None:
                self.devices = json.loads(json.dumps(self.network))
            return "completed"
        a = self.diag_of.get(t["attributes"]["destination"])
        if a is None:
            return "failed"
        self.diags.append({"id": f"d{len(self.diags) + 1}", "type": "networkDiagnostics", "attributes": a})
        return "completed"

    def puts(self, path):
        return [c for c in self.calls if c[0] in ("PUT", "POST") and c[1] == path]


PCS = [{"id": "dell", "name": "Dell", "host": "192.0.2.10", "user": "tester", "wsl": ""},
       {"id": "bedroom", "name": "Bedroom", "host": "192.0.2.33", "user": "tester", "wsl": ""}]


@pytest.fixture
def net(monkeypatch, tmp_path):
    """Two routers (slot 1 = the Dell, 2 = the bedroom) behind fake REST servers; the helper's ctl.sh status per host."""
    otbrs = {1: Otbr(EXT_DELL), 2: Otbr(EXT_BED)}
    status = {"192.0.2.10": {"running": "true", "state": "leader", "leaderweight": "255", "trel_peers": "1"},
              "192.0.2.33": {"running": "true", "state": "router", "leaderweight": "64", "trel_peers": "1"}}
    calls, caps, kicks = [], {}, {}  # caps: {host: the TX power its radio stops at}; kicks: {host: what ctl.sh kick says}

    def helper(method, path, body=None, timeout=15):
        calls.append((path, body))
        if path == "/v1/tunnels":
            return {"tunnels": {}}
        if path == "/v1/hosts/thread":
            if body["cmd"] == "status":
                return {"rc": 0, "out": dict(status[body["host"]])}
            if body["cmd"] == "leaderweight":
                status[body["host"]]["leaderweight"] = str(body["weight"])
            if body["cmd"] == "txpower":
                status[body["host"]]["txpower"] = str(min(body["dbm"], caps.get(body["host"], 30)))
                return {"rc": 0, "out": {"txpower": status[body["host"]]["txpower"]}}
            if body["cmd"] == "nat64":
                status[body["host"]]["nat64"] = "on" if body["on"] else "off"
                return {"rc": 0, "out": {"nat64": status[body["host"]]["nat64"]}}
            if body["cmd"] == "kick":
                return {"rc": 0, "out": {"kick": kicks.get(body["host"], "gone")}}
            if body["cmd"] == "txfall":
                return {"rc": 0, "out": {"txfall": "done"}}
            return {"rc": 0, "out": {}}
        return {}
    pcs = sys.modules["yashome_plugins.computers"]
    monkeypatch.setattr(core, "_helper", helper)
    monkeypatch.setattr(pcs, "with_role", lambda role: [dict(c) for c in PCS] if role == "thread" else [])
    monkeypatch.setattr(me, "_base", lambda slot: otbrs[slot].url)
    monkeypatch.setattr(me, "DATASET", tmp_path / "state" / "dataset.hex")
    monkeypatch.setattr(core, "save_settings", lambda: None)
    monkeypatch.setattr(me, "_cfg", json.loads(json.dumps(me.DEFAULTS)))
    monkeypatch.setattr(me, "_routers", {})
    monkeypatch.setattr(me, "_pair", {})
    monkeypatch.setattr(me, "_nodes", {"list": [], "ts": None, "asked": 0.0})
    monkeypatch.setattr(me, "RADIO_FILE", tmp_path / "state" / "radio.json")
    monkeypatch.setattr(me, "_radio_kept", {})
    monkeypatch.setattr(me, "_kicking", {})
    monkeypatch.setattr(me, "_kicked", {})
    c = TestClient(core.app)
    c.auto_pair = me._auto_pair
    monkeypatch.setattr(me, "_auto_pair", lambda started: None)     # no pair requests of its own in the tests
    c.otbrs, c.status, c.calls, c.caps, c.kicks = otbrs, status, calls, caps, kicks
    yield c
    _kicks_done()
    for o in otbrs.values():
        o.srv.shutdown()


def _kicks_done():
    """The kicks a check started (each in a thread of its own) have said what came of it."""
    for th in list(me._kicking.values()):
        th.join(5)


def _tick():
    me.tick()
    _kicks_done()


def _all_text(client, caplog) -> str:
    return json.dumps(client.get("/api/thread", headers=HOUSE).json()) + json.dumps(me._health()) + caplog.text


def test_the_first_router_forms_the_network_and_the_second_gets_it(net, caplog):
    caplog.set_level("INFO")
    me.tick()
    put = net.otbrs[1].puts("/node/dataset/active")
    assert json.loads(put[0][3]) == {"NetworkName": "Yashome", "Channel": 15}
    assert me.DATASET.read_text().strip() == NET_A and stat.S_IMODE(me.DATASET.stat().st_mode) == 0o600
    given = net.otbrs[2].puts("/node/dataset/active")
    assert given[0][2] == "text/plain" and given[0][3] == NET_A and net.otbrs[2].puts("/node/state")
    v = net.get("/api/thread", headers=HOUSE).json()
    assert v["network"] == {"kept": True, "name": "Yashome", "channel": 15, "extpanid": "1111111111111111", "want": {"name": "Yashome", "channel": 15}}
    assert [r["net"] for r in v["routers"]] == ["house", "house"] and v["main"] == "dell"
    assert NET_A not in _all_text(net, caplog) and KEY_A not in _all_text(net, caplog)
    assert net.get("/api/thread").status_code in (401, 403)


def test_the_house_keeps_the_network_its_main_router_already_has(net, caplog):
    net.otbrs[1].dataset, net.otbrs[1].state = NET_A, "leader"
    me.tick()
    assert me._dataset() == NET_A and not net.otbrs[1].puts("/node/dataset/active")
    assert KEY_A not in _all_text(net, caplog)


def test_a_router_on_another_network_is_reported_never_overwritten(net):
    net.otbrs[1].dataset, net.otbrs[1].state = NET_A, "leader"
    net.otbrs[2].dataset, net.otbrs[2].state = NET_B, "leader"
    me.tick()
    assert not net.otbrs[2].puts("/node/dataset/active") and net.otbrs[2].dataset == NET_B
    row = next(r for r in me._health() if r["id"] == "thread:bedroom")
    assert row["state"] == "bad" and row["detail"] == "on another Thread network"


def test_the_main_router_gets_leader_weight_255_and_the_others_64(net):
    net.status["192.0.2.10"]["leaderweight"] = "65"
    net.status["192.0.2.33"]["leaderweight"] = "255"
    me.tick()
    sent = {b["host"]: b["weight"] for p, b in net.calls if p == "/v1/hosts/thread" and b["cmd"] == "leaderweight"}
    assert sent == {"192.0.2.10": 255, "192.0.2.33": 64}
    net.calls.clear()
    me._cfg["main"] = "bedroom"                                   # the owner picks the other one as main
    net.status["192.0.2.10"]["leaderweight"], net.status["192.0.2.33"]["leaderweight"] = "255", "64"
    for r in me._routers.values():
        r["status_ts"] = 0
    me.tick()
    sent = {b["host"]: b["weight"] for p, b in net.calls if p == "/v1/hosts/thread" and b["cmd"] == "leaderweight"}
    assert sent == {"192.0.2.10": 64, "192.0.2.33": 255}


def test_each_router_has_its_own_tunnel_slot(net):
    me.tick()
    posts = [b for p, b in net.calls if p == "/v1/tunnels" and b]
    assert {(b["role"], b["host"]) for b in posts} == {("thread1", "192.0.2.10"), ("thread2", "192.0.2.33")}


def test_a_stuck_router_is_restarted_once_and_the_restart_is_reported(net):
    net.otbrs[1].dataset, net.otbrs[1].state = NET_A, "leader"
    me.tick()
    net.otbrs[2].up = False                                        # its agent hangs, its container runs
    for _ in range(me.STUCK_CHECKS):
        me.tick()
    restarts = [b["host"] for p, b in net.calls if p == "/v1/hosts/thread" and b["cmd"] == "restart"]
    assert restarts == ["192.0.2.33"]
    for _ in range(me.STUCK_CHECKS):
        me.tick()
    assert [b["host"] for p, b in net.calls if p == "/v1/hosts/thread" and b["cmd"] == "restart"] == ["192.0.2.33"]   # not again soon
    net.otbrs[2].up = True
    me.tick()
    row = next(r for r in me._health() if r["id"] == "thread:bedroom")
    assert row["state"] == "warn" and row["detail"].startswith("restarted by the house at") and "its border router does not answer" in row["args"]


def test_a_router_that_answers_again_is_asked_its_status_at_once(net):
    """An OTBR that came back (restarted, its radio replugged): ctl.sh status runs in that same check - what it tells
    puts the router's settings right - instead of up to STATUS_S later."""
    net.otbrs[1].dataset, net.otbrs[1].state = NET_A, "leader"
    net.otbrs[2].dataset, net.otbrs[2].state = NET_A, "router"
    me.tick()
    net.otbrs[2].up = False
    me.tick()
    asked = lambda: len([c for c in net.calls if c[0] == "/v1/hosts/thread" and c[1]["cmd"] == "status" and c[1]["host"] == "192.0.2.33"])
    n = asked()
    net.otbrs[2].up = True                                          # back, in the same state its last status saw
    me.tick()
    assert asked() == n + 1
    me.tick()
    assert asked() == n + 1                                        # then cached again


def test_a_router_whose_agent_died_with_its_radio_back_is_restarted_at_the_first_check(net):
    """otbr-agent exits when its radio is replugged ("RCP device disconnected") and the container keeps running: with the
    radio there again the house restarts it at once, not after STUCK_CHECKS minutes; a dead agent with no radio is left alone."""
    net.otbrs[1].dataset, net.otbrs[1].state = NET_A, "leader"
    net.otbrs[2].dataset, net.otbrs[2].state = NET_A, "router"
    me.tick()
    restarts = lambda: [b["host"] for p, b in net.calls if p == "/v1/hosts/thread" and b["cmd"] == "restart"]
    net.otbrs[2].up = False
    net.status["192.0.2.33"].update(agent="down", radio="no")
    me.tick()
    assert restarts() == []                                        # no radio: no restart
    net.otbrs[2].up = True
    net.status["192.0.2.33"].update(agent="up", radio="yes")
    me.tick()                                                      # well again: the count starts over
    net.otbrs[2].up = False
    net.status["192.0.2.33"]["agent"] = "down"
    me.tick()
    assert restarts() == ["192.0.2.33"]                           # radio there, agent dead: the first check restarts it


def test_a_router_unreached_while_its_agent_runs_is_the_tunnel_and_is_restarted_only_after_the_cap(net, monkeypatch):
    """After a helper or home restart the REST tunnel comes back late: ssh ctl.sh says the agent runs, so no restart (a
    healthy leader once came one check from it); a REST silent past TUNNEL_CAP_S with agent=up is a hung agent: restarted."""
    net.otbrs[1].dataset, net.otbrs[1].state = NET_A, "leader"
    net.otbrs[2].dataset, net.otbrs[2].state = NET_A, "router"
    me.tick()
    restarts = lambda: [b["host"] for p, b in net.calls if p == "/v1/hosts/thread" and b["cmd"] == "restart"]
    clock = [1_000_000.0]
    monkeypatch.setattr(me.time, "time", lambda: clock[0])
    net.otbrs[2].up = False
    net.status["192.0.2.33"].update(running="true", agent="up", radio="yes")
    for _ in range(me.STUCK_CHECKS + 3):
        clock[0] += me.CHECK_S
        me.tick()
    assert restarts() == []
    row = next(r for r in me._health() if r["id"] == "thread:bedroom")
    assert row["state"] == "warn" and "tunnel" in row["detail"]
    clock[0] += me.TUNNEL_CAP_S
    me.tick()
    assert restarts() == ["192.0.2.33"]                            # silent past the cap: the agent hangs
    for _ in range(int(me.TUNNEL_CAP_S / me.CHECK_S) + 5):        # still silent after it, the agent up again: the tunnel
        clock[0] += me.CHECK_S
        me.tick()
    assert restarts() == ["192.0.2.33"]                            # one restart in one outage, never a loop
    row = next(r for r in me._health() if r["id"] == "thread:bedroom")
    assert row["state"] == "bad" and row["detail"] == me.TUNNEL_BAD
    net.otbrs[2].up = True                                         # the REST answers: a new outage may restart again
    clock[0] += me.CHECK_S
    me.tick()
    assert me._routers["bedroom"]["outage_restarts"] == 0


def _restarts(net):
    return [b["host"] for p, b in net.calls if p == "/v1/hosts/thread" and b["cmd"] == "restart"]


def _asked(net, cmd, host="192.0.2.33"):
    return [b for p, b in net.calls if p == "/v1/hosts/thread" and b["cmd"] == cmd and b["host"] == host]


def _two_up(net):
    net.otbrs[1].dataset, net.otbrs[1].state = NET_A, "leader"
    net.otbrs[2].dataset, net.otbrs[2].state = NET_A, "router"
    me.tick()


@pytest.mark.parametrize("agent, running", [("down", "true"), (None, "false")])     # its agent dead; a native unit that keeps failing
def test_a_router_whose_radio_is_gone_is_not_restarted_and_says_so(net, agent, running):
    _two_up(net)
    net.otbrs[2].up = False
    net.status["192.0.2.33"].update(running=running, radio="no")
    net.status["192.0.2.33"].pop("agent", None)
    if agent:
        net.status["192.0.2.33"]["agent"] = agent
    n = len(_asked(net, "status"))
    for _ in range(me.STUCK_CHECKS + 3):
        me.tick()
    assert _restarts(net) == [] and len(_asked(net, "status")) == n + me.STUCK_CHECKS + 3       # read at every check
    row = next(r for r in me._health() if r["id"] == "thread:bedroom")
    assert (row["state"], row["detail"]) == ("bad", "no radio (RCP)") and "When it is back" in row["fix"]
    assert me._routers["bedroom"]["why"] == "no radio (RCP)" and me._routers["bedroom"]["bad"] == 0


def test_a_radio_gone_alert_min_reaches_the_owners_once_and_its_return_too(net, monkeypatch):
    """07.11, 08.12: nice!nano RCPs hung after a reboot and nobody heard of it. The owners' phones hear of a radio gone
    alert_min once; a check that cannot tell (no radio= from ctl.sh) keeps the count; back: once more."""
    told = []
    monkeypatch.setattr(core, "owner_notice", lambda *a: told.append(a))
    _two_up(net)
    net.otbrs[2].up = False
    net.status["192.0.2.33"].update(agent="down", radio="no")
    me.tick()
    me.tick()
    assert told == [] and me._routers["bedroom"]["radio_gone"] is True               # not yet: a replug at hand is no news
    me._routers["bedroom"]["unwell_since"] -= me.ALERT_MIN * 60 - 1
    me.tick()
    assert told == []
    me._routers["bedroom"]["unwell_since"] -= 1
    me.tick()
    assert told == [("thread.bedroom.radio", "Thread", me.RADIO_LOST, ("Bedroom", me.ALERT_MIN))]
    assert me.RADIO_LOST.startswith("Thread radio not answering on {0}") and "replug the nice!nano" in me.RADIO_LOST
    since = me._routers["bedroom"]["unwell_since"]
    net.status["192.0.2.33"].pop("radio")                                             # the computer cannot tell
    me.tick()
    net.status["192.0.2.33"]["radio"] = "no"
    me.tick()
    assert len(told) == 1 and me._routers["bedroom"]["unwell_since"] == since        # told once, the count goes on
    assert me._routers["dell"]["unwell_since"] is None and me._routers["dell"]["radio_told"] is None
    net.otbrs[2].up = True
    net.status["192.0.2.33"].update(agent="up", radio="yes")
    me.tick()
    me.tick()
    assert told[1:] == [("thread.bedroom.radio", "Thread", me.RADIO_BACK, ("Bedroom",))]
    assert me._routers["bedroom"]["unwell_since"] is None and me._routers["bedroom"]["radio_told"] is None


def _told(monkeypatch):
    told = []
    monkeypatch.setattr(core, "owner_notice", lambda *a: told.append(a))
    return told


def _age(rid, s):
    """The thread plug-in's own clock moved back: its outage began s seconds earlier."""
    for k in ("unwell_since", "radio_since"):
        if me._routers[rid].get(k):
            me._routers[rid][k] -= s


def test_a_radio_there_and_a_leader_is_never_told(net, monkeypatch):
    told = _told(monkeypatch)
    _two_up(net)
    for _ in range(3):
        me.tick()
    assert told == [] and all(r["unwell_since"] is None and r["radio_told"] is None for r in me._routers.values())
    assert me._routers["dell"]["node"]["state"] == "leader"


def test_a_radio_missing_at_boot_is_told_once_after_alert_min(net, monkeypatch):
    """08.12: after the night reboot the RCP never enumerated (no /dev/serial/by-id): the first check of the house already
    sees it gone; the owners hear of it once alert_min later, never again while it stays gone, and no restart."""
    told = _told(monkeypatch)
    net.otbrs[1].dataset, net.otbrs[1].state = NET_A, "leader"
    net.otbrs[2].up = False
    net.status["192.0.2.33"].update(running="true", agent="down", radio="no", state="")
    me.tick()
    assert me._routers["bedroom"]["radio_gone"] is True and told == []
    _age("bedroom", me.ALERT_MIN * 60)
    for _ in range(4):
        me.tick()
    assert told == [("thread.bedroom.radio", "Thread", me.RADIO_LOST, ("Bedroom", me.ALERT_MIN))] and _restarts(net) == []


@pytest.mark.parametrize("reconnects", [False, True])
def test_a_radio_that_returns_restarts_the_router_only_when_its_agent_does_not_reconnect(net, monkeypatch, caplog, reconnects):
    caplog.set_level("WARNING")
    told = _told(monkeypatch)
    _radio_gone(net)
    _age("bedroom", me.ALERT_MIN * 60)
    me.tick()
    assert len(told) == 1
    net.status["192.0.2.33"]["radio"] = "yes"                                         # replugged by hand
    if reconnects:
        net.otbrs[2].up = True                                                        # the agent took it again by itself
        net.status["192.0.2.33"]["agent"] = "up"
    me.tick()
    assert _restarts(net) == ([] if reconnects else ["192.0.2.33"])
    assert ("[thread] Bedroom restarted" in caplog.text) is (not reconnects)          # the house logs its restart
    if not reconnects:
        net.otbrs[2].up = True                                                        # the restart brought it up
        net.status["192.0.2.33"]["agent"] = "up"
        me.tick()
    assert told[1:] == [("thread.bedroom.radio", "Thread", me.RADIO_BACK, ("Bedroom",))]
    me.tick()
    assert len(told) == 2


def test_a_radio_that_vanishes_again_later_is_a_new_outage_told_again(net, monkeypatch):
    told = _told(monkeypatch)
    _radio_gone(net)
    _age("bedroom", me.ALERT_MIN * 60)
    me.tick()
    net.otbrs[2].up = True
    net.status["192.0.2.33"].update(agent="up", radio="yes")
    me.tick()
    net.otbrs[2].up = False
    net.status["192.0.2.33"].update(agent="down", radio="no")
    me.tick()
    _age("bedroom", me.ALERT_MIN * 60)
    me.tick()
    assert [t[2] for t in told] == [me.RADIO_LOST, me.RADIO_BACK, me.RADIO_LOST]


@pytest.mark.parametrize("why", ["rcp", "detached", "child"])
def test_a_router_up_whose_radio_is_silent_or_that_is_no_leader_or_router_is_told(net, monkeypatch, why):
    """ot-ctl state fails (the RCP silent: no coprocessor version) or the router is not leader|router for alert_min."""
    told = _told(monkeypatch)
    _two_up(net)
    if why == "rcp":
        net.otbrs[2].rcp = False
    else:
        net.otbrs[2].state = why
    me.tick()
    assert told == [] and me._routers["bedroom"]["unwell_since"] is not None
    _age("bedroom", me.ALERT_MIN * 60)
    me.tick()
    assert told == [("thread.bedroom.radio", "Thread", me.RADIO_LOST, ("Bedroom", me.ALERT_MIN))]


@pytest.mark.parametrize("state, agent, bad", [("leader", "up", False), ("router", "up", False), ("leader", "down", True), ("", "up", True)])
def test_a_router_the_house_cannot_reach_counts_by_ot_ctl_state_in_its_status(net, monkeypatch, state, agent, bad):
    """REST silent (the helper's tunnel): ctl.sh status over ssh tells ot-ctl state; a leader whose agent runs is no outage."""
    _told(monkeypatch)
    _two_up(net)
    net.otbrs[2].up = False
    net.status["192.0.2.33"].update(running="true", agent=agent, radio="yes", state=state)
    me.tick()
    assert (me._routers["bedroom"]["unwell_since"] is not None) is bad


def test_a_flashed_radio_is_no_outage_and_tells_nothing(net, monkeypatch):
    told = _told(monkeypatch)
    _two_up(net)
    net.otbrs[2].up = False
    net.status["192.0.2.33"].update(running="false", agent="down", radio="no", flashing="1")
    for _ in range(3):
        me._routers["bedroom"]["unwell_since"] = time.time() - me.ALERT_MIN * 60 - 1
        _tick()
    assert told == [] and me._routers["bedroom"]["unwell_since"] is None


def test_alert_min_is_a_setting_of_the_dashboard(net, monkeypatch):
    told = _told(monkeypatch)
    assert net.get("/api/thread", headers=HOUSE).json()["alert_min"] == me.ALERT_MIN == 3
    for bad in (0, 61, "x"):
        assert net.patch("/api/thread", headers=HOUSE, json={"alert_min": bad}).status_code in (400, 422), bad
    r = net.patch("/api/thread", headers=HOUSE, json={"alert_min": 10})
    assert r.status_code == 200 and r.json()["alert_min"] == 10 and me._cfg["alert_min"] == 10
    _radio_gone(net)
    _age("bedroom", me.ALERT_MIN * 60)
    me.tick()
    assert told == []                                                                  # 3 min is not 10 now
    _age("bedroom", 7 * 60)
    me.tick()
    assert told == [("thread.bedroom.radio", "Thread", me.RADIO_LOST, ("Bedroom", 10))]
    for raw, want in (({"alert_min": 7}, 7), ({"alert_min": 0}, 3), ({"alert_min": True}, 3), ({"alert_min": "5"}, 3), ({}, 3)):
        monkeypatch.setattr(core, "cfg_section", lambda name, default, raw=raw: raw)
        me._load_cfg()
        assert me._cfg["alert_min"] == want, raw


def _radio_gone(net):
    _two_up(net)
    net.otbrs[2].up = False
    net.status["192.0.2.33"].update(agent="down", radio="no")
    me.tick()


def test_a_radio_gone_two_minutes_gets_its_hub_power_cycled_three_times_at_most(net):
    """07.11: the dock's nice!nano came back only when the hub it sits behind was power-cycled (ctl.sh kick)."""
    _radio_gone(net)
    assert _asked(net, "kick") == []                                                  # the kernel's own tries first
    me._routers["bedroom"]["radio_since"] -= me.KICK_AFTER_S
    _tick()
    _tick()
    assert len(_asked(net, "kick")) == 1                                               # KICK_GAP_S apart
    for _ in range(4):
        me._routers["bedroom"]["kicked"] -= me.KICK_GAP_S
        _tick()
    assert len(_asked(net, "kick")) == me.KICK_MAX and _asked(net, "kick", "192.0.2.10") == []
    net.otbrs[2].up = True
    net.status["192.0.2.33"].update(agent="up", radio="yes")
    _tick()
    assert (me._routers["bedroom"]["kicks"], me._routers["bedroom"]["kicked"]) == (0, None)   # back: a next loss starts over


def test_a_radio_seen_again_before_its_router_answers_starts_the_count_over(net):
    _radio_gone(net)
    me._routers["bedroom"]["radio_since"] -= me.KICK_AFTER_S
    _tick()
    assert len(_asked(net, "kick")) == 1 and me._routers["bedroom"]["kicks"] == 1
    net.status["192.0.2.33"].update(radio="yes")                                       # back on USB, its agent not up yet
    _tick()
    assert (me._routers["bedroom"]["radio_since"], me._routers["bedroom"]["kicks"], me._routers["bedroom"]["kicked"]) == (None, 0, None)
    net.status["192.0.2.33"].update(radio="no")                                        # gone again: the 2 minutes again
    _tick()
    assert len(_asked(net, "kick")) == 1 and me._routers["bedroom"]["radio_since"] is not None


def test_a_kick_runs_beside_the_checks_one_at_a_time(net, caplog):
    """A kick takes up to 90 s (5 s off, 60 s wait): the other router's check, the node list and the next checks go on."""
    caplog.set_level("WARNING")
    go, helper = threading.Event(), core._helper

    def slow(method, path, body=None, timeout=15):
        if path == "/v1/hosts/thread" and body["cmd"] == "kick":
            assert go.wait(10)
        return helper(method, path, body, timeout)
    core._helper = slow
    try:
        _radio_gone(net)
        me._routers["bedroom"]["radio_since"] -= me.KICK_AFTER_S
        t0 = time.monotonic()
        me.tick()
        assert time.monotonic() - t0 < 5 and "bedroom" in me._kicking                 # the check did not wait for it
        dell = me._routers["dell"]["ts"]
        me._routers["bedroom"]["kicked"] -= me.KICK_GAP_S
        me.tick()                                                                      # still running: not a second one
        assert me._routers["dell"]["ts"] > dell and me._routers["bedroom"]["kicks"] == 1   # the other router was checked
        go.set()
        _kicks_done()
        assert me._kicked == {"bedroom": "gone"} and len(_asked(net, "kick")) == 1
        me._routers["bedroom"]["kicked"] = time.time()                                 # the next one not due yet
        me.tick()
        assert me._kicked == {} and "its hub said: gone" in caplog.text and len(_asked(net, "kick")) == 1
    finally:
        go.set()
        core._helper = helper


def test_a_gone_radio_s_count_survives_a_home_restart(net, monkeypatch):
    """After a home restart the kicks are not repeated and the owners still hear that it is back."""
    told, writes, dump = [], [], core.atomic_json_dump
    monkeypatch.setattr(core, "owner_notice", lambda *a: told.append(a))
    monkeypatch.setattr(core, "atomic_json_dump", lambda f, v, **kw: writes.append(f.name) or dump(f, v, **kw))
    _radio_gone(net)
    me._routers["bedroom"]["radio_since"] -= me.ALERT_MIN * 60
    me._routers["bedroom"]["unwell_since"] -= me.ALERT_MIN * 60
    for _ in range(me.KICK_MAX):
        _tick()
        me._routers["bedroom"]["kicked"] -= me.KICK_GAP_S
    _tick()
    assert len(_asked(net, "kick")) == me.KICK_MAX and len(told) == 1
    kept = json.loads(me.RADIO_FILE.read_text())
    assert set(kept) == {"bedroom"} and set(kept["bedroom"]) == set(me.RADIO_KEYS) and kept["bedroom"]["kicks"] == me.KICK_MAX
    n = writes.count("radio.json")
    _tick()
    assert writes.count("radio.json") == n                                           # nothing changed: not written
    me._routers.clear()                                                               # a home restart
    monkeypatch.setattr(me, "_radio_kept", me._kept_radio())
    _tick()
    assert len(_asked(net, "kick")) == me.KICK_MAX and len(told) == 1                 # no new kicks, no second "gone"
    me._routers.clear()
    monkeypatch.setattr(me, "_radio_kept", me._kept_radio())
    net.otbrs[2].up = True
    net.status["192.0.2.33"].update(agent="up", radio="yes")
    _tick()
    assert told[1:] == [("thread.bedroom.radio", "Thread", me.RADIO_BACK, ("Bedroom",))]
    assert json.loads(me.RADIO_FILE.read_text()) == {}                                # nothing left to keep


@pytest.mark.parametrize("text", ["", "[]", "{", '{"bedroom": 5}', '{"bedroom": {"kicks": "3", "radio_told": true}}'])
def test_a_bad_radio_file_keeps_nothing(net, text):
    me.RADIO_FILE.parent.mkdir(parents=True, exist_ok=True)
    me.RADIO_FILE.write_text(text)
    assert me._kept_radio() in ({}, {"bedroom": {}})


def test_a_router_whose_radio_is_flashed_is_left_alone(net):
    """tools/rcp-uf2-flash.sh stopped the router and the radio sits in its bootloader (ctl.sh status flashing=1): the house
    neither restarts it nor kicks its hub nor counts a gone radio, and says why; once the flash is done all of it again."""
    _two_up(net)
    net.otbrs[2].up = False
    net.status["192.0.2.33"].update(running="false", agent="down", radio="yes", flashing="1")       # stopped, before the touch
    _tick()
    b = me._routers["bedroom"]
    assert _restarts(net) == [] and b["note"] == me.FLASHING and b["why"] == "" and b["flashing"] is True
    net.status["192.0.2.33"]["radio"] = "no"                                        # in the bootloader
    for _ in range(3):
        b = me._routers["bedroom"]                                                   # a kick and a notice would be due by now
        b.update(kicked=None, status_ts=0, radio_since=time.time() - me.ALERT_MIN * 60 - 1, unwell_since=time.time() - me.ALERT_MIN * 60 - 1)
        _tick()
    b = me._routers["bedroom"]
    assert _restarts(net) == [] and _asked(net, "kick") == [] and b["radio_since"] is None and b["radio_gone"] is False
    row = [x for x in me._health() if x.get("detail") == me.FLASHING]
    assert len(row) == 1 and row[0]["state"] == "warn"
    net.status["192.0.2.33"].pop("flashing")                                        # the script's trap took the file away
    net.status["192.0.2.33"].update(radio="yes", agent="down")
    _tick()
    assert _restarts(net) == ["192.0.2.33"] and me._routers["bedroom"]["note"] is None   # its radio back, its agent down: at once


def test_a_radio_with_no_hub_to_cycle_is_kicked_once(net):
    net.kicks["192.0.2.33"] = "none"                                                   # a root port (the n150), a native router
    _radio_gone(net)
    me._routers["bedroom"]["radio_since"] -= me.KICK_AFTER_S
    _tick()
    me._routers["bedroom"]["kicked"] -= me.KICK_GAP_S
    _tick()
    assert len(_asked(net, "kick")) == 1


def test_a_radio_gone_while_the_rest_answers_is_seen_at_the_next_check_and_stops_the_restarts(net):
    """The agent lives on, only the RCP is silent: the cached status said radio=yes, so the house must ask again."""
    _two_up(net)
    net.status["192.0.2.33"].update(agent="up", radio="no")
    net.otbrs[2].rcp = False
    for _ in range(me.STUCK_CHECKS + 2):
        me.tick()
    assert _restarts(net) == [] and me._routers["bedroom"]["radio_gone"] is True


def test_a_radio_gone_is_no_tunnel_past_the_cap(net, monkeypatch):
    _two_up(net)
    net.otbrs[2].up = False
    net.status["192.0.2.33"].update(agent="up", radio="no")
    me.tick()
    assert me._routers["bedroom"]["note"] is None                # not "the tunnel?": the row says the radio is gone
    monkeypatch.setattr(me, "TUNNEL_CAP_S", 0)
    for _ in range(3):
        me.tick()
    assert _restarts(net) == [] and me._routers["bedroom"]["note"] is None


@pytest.mark.parametrize("rest, status", [(False, {"agent": "down"}), (False, {"running": "false"}), (True, {"agent": "up"})])
def test_a_radio_that_came_back_gets_its_router_restarted_at_that_check(net, rest, status):
    """Y22: the agent exited with its radio (a dead agent, a stopped router) or sits there with a silent RCP."""
    _two_up(net)
    net.otbrs[2].up, net.otbrs[2].rcp = rest, False
    net.status["192.0.2.33"].update(agent="down", radio="no")
    me.tick()
    me.tick()
    assert _restarts(net) == []
    net.status["192.0.2.33"].update(radio="yes", **status)
    me.tick()
    assert _restarts(net) == ["192.0.2.33"]
    assert me._routers["bedroom"]["radio_gone"] is False and me._routers["bedroom"]["restart_why"]


def test_a_radio_that_came_back_to_a_well_router_needs_no_restart(net):
    _two_up(net)
    net.otbrs[2].rcp = False
    net.status["192.0.2.33"].update(agent="up", radio="no")
    me.tick()
    n = len(_asked(net, "status"))
    net.otbrs[2].rcp = True                     # the RCP answers again
    net.status["192.0.2.33"]["radio"] = "yes"
    me.tick()
    assert len(_asked(net, "status")) == n + 1                       # the stale radio=no is not kept for 5 minutes
    me.tick()
    assert _restarts(net) == [] and me._routers["bedroom"]["why"] == ""
    assert next(r for r in me._health() if r["id"] == "thread:bedroom")["state"] == "ok"


def test_a_radio_there_but_silent_is_still_restarted(net):
    _two_up(net)
    net.status["192.0.2.33"].update(agent="up", radio="yes")
    net.otbrs[2].rcp = False
    for _ in range(me.STUCK_CHECKS):
        me.tick()
    assert _restarts(net) == ["192.0.2.33"]


def test_radio_no_with_an_rcp_that_answers_is_not_gone(net):
    """Only the RCP's silence with it: a file check alone never stops a restart the router needs."""
    _two_up(net)
    net.status["192.0.2.33"].update(radio="no", agent="up")
    net.otbrs[2].state = "detached"
    for _ in range(me.STUCK_CHECKS + 1):
        me.tick()
    assert _restarts(net) == ["192.0.2.33"]


def test_tx_power_and_nat64_follow_the_settings_and_a_restart(net):
    net.status["192.0.2.33"].update(txpower="20", nat64="on")
    _two_up(net)
    assert _asked(net, "txpower") == [] and _asked(net, "nat64") == []       # as wanted: nothing is sent
    net.patch("/api/thread", headers=HOUSE, json={"routers": {"bedroom": {"txpower": 8, "nat64": False}}})
    me.tick()
    assert [b["dbm"] for b in _asked(net, "txpower")] == [8] and [b["on"] for b in _asked(net, "nat64")] == [False]
    assert me._routers["bedroom"]["status"]["txpower"] == "8" and me._routers["bedroom"]["status"]["nat64"] == "off"
    me.tick()
    assert len(_asked(net, "txpower")) == 1 and len(_asked(net, "nat64")) == 1
    net.otbrs[2].up = False                                                  # restarted: the radio and NAT64 start over
    me.tick()
    net.status["192.0.2.33"].update(txpower="0", nat64="on")
    net.otbrs[2].up = True
    me.tick()
    assert [b["dbm"] for b in _asked(net, "txpower")] == [8, 8] and [b["on"] for b in _asked(net, "nat64")] == [False, False]
    net.patch("/api/thread", headers=HOUSE, json={"routers": {"bedroom": {"nat64": True}}})
    me.tick()
    assert _asked(net, "nat64")[-1]["on"] is True


def test_an_empty_tx_power_is_the_radio_s_own_nothing_is_asked_and_the_installer_gets_none(net):
    net.otbrs[1].dataset, net.otbrs[1].state = NET_A, "leader"
    net.otbrs[2].dataset, net.otbrs[2].state = NET_A, "router"
    me.tick()
    r = net.patch("/api/thread", headers=HOUSE, json={"routers": {"bedroom": {"txpower": ""}}})
    assert r.status_code == 200 and me.router_settings("bedroom")["txpower"] == ""
    assert me.install_args("bedroom")["txpower"] == ""
    net.status["192.0.2.33"].update(txpower="0")
    before = len(_asked(net, "txpower"))
    for x in me._routers.values():
        x["status_ts"] = 0
    me.tick()
    assert len(_asked(net, "txpower")) == before
    assert net.patch("/api/thread", headers=HOUSE, json={"routers": {"bedroom": {"txpower": "x"}}}).status_code == 400


def test_a_radio_that_caps_lower_is_asked_once_until_its_status_changes(net):
    net.status["192.0.2.33"]["txpower"] = "5"
    net.caps["192.0.2.33"] = 19
    _two_up(net)
    assert [b["dbm"] for b in _asked(net, "txpower")] == [20] and me._routers["bedroom"]["status"]["txpower"] == "19"
    for _ in range(3):
        with me._lock:
            me._routers["bedroom"]["status_ts"] = 0          # a new status each time
        me.tick()
    assert len(_asked(net, "txpower")) == 1
    net.status["192.0.2.33"]["txpower"] = "0"                # its radio started over
    with me._lock:
        me._routers["bedroom"]["status_ts"] = 0
    me.tick()
    assert len(_asked(net, "txpower")) == 2


@pytest.mark.parametrize("key, have", [("txpower", "5"), ("nat64", "off")])
@pytest.mark.parametrize("answer", [{"rc": 1, "out": {}}, {"rc": 0, "out": {"txpower": "", "nat64": ""}}, {"rc": 1, "out": {"txpower": "20", "nat64": "on"}}])
def test_a_call_that_failed_or_told_nothing_is_no_cap_and_is_asked_again(net, monkeypatch, key, have, answer):
    """An ot-ctl timeout or an agent still starting must not look like a radio that caps lower."""
    net.status["192.0.2.33"][key] = have
    real, down = core._helper, [True]

    def helper(method, path, body=None, timeout=15):
        if path == "/v1/hosts/thread" and body["cmd"] == key and down[0]:
            net.calls.append((path, body))
            return answer
        return real(method, path, body, timeout)
    monkeypatch.setattr(core, "_helper", helper)
    _two_up(net)
    r = me._routers["bedroom"]
    assert r["asked"] == {} and r["error"] == f"{key}: it did not work" and r["status"][key] == have
    me.tick()
    assert len(_asked(net, key)) == 2                                # the next check, not the next change of its status
    down[0] = False
    me.tick()
    r = me._routers["bedroom"]
    assert len(_asked(net, key)) == 3 and r["status"][key] != have and r["error"] is None
    me.tick()
    assert len(_asked(net, key)) == 3


def test_a_status_that_does_not_tell_them_sends_nothing(net):
    """An older ctl.sh (no nat64 line), an agent that gave no answer, a native router (its nat64 is off, as fixed)."""
    net.status["192.0.2.10"].update(txpower="", nat64="")
    net.status["192.0.2.33"].update(txpower="20", nat64="off", native="1")
    _two_up(net)
    me.tick()
    assert [b for p, b in net.calls if p == "/v1/hosts/thread" and b["cmd"] in ("txpower", "nat64")] == []


def test_a_refused_setting_is_an_error_of_that_router_and_the_check_goes_on(net, monkeypatch):
    net.status["192.0.2.33"]["txpower"] = "5"
    real = core._helper

    def helper(method, path, body=None, timeout=15):
        if path == "/v1/hosts/thread" and body["cmd"] == "txpower":
            raise core.HTTPException(400, "cmd: not known")
        return real(method, path, body, timeout)
    monkeypatch.setattr(core, "_helper", helper)
    _two_up(net)
    assert me._routers["bedroom"]["error"] == "txpower: cmd: not known"


def test_names_built_into_the_image_are_fixed_and_never_need_a_reinstall(net):
    net.status["192.0.2.33"].update(installed_names="image", installed_vendor="OpenThread", installed_model="BorderRouter")
    net.status["192.0.2.10"].update(installed_names="own", installed_vendor="Yashome", installed_model="BR-1")
    net.patch("/api/thread", headers=HOUSE, json={"routers": {"bedroom": {"vendor": "Mine"}, "dell": {"vendor": "Mine"}}})
    _two_up(net)
    s = me.router_settings("bedroom")
    assert (s["vendor"], s["model"]) == ("OpenThread", "BorderRouter") and s["fixed"] == {"vendor": me.IMAGE_NAMES, "model": me.IMAGE_NAMES}
    assert me.install_args("bedroom")["vendor_name"] == "OpenThread"
    assert me._cfg["routers"]["bedroom"] == {"vendor": "Mine"}                  # the owner's value stays stored
    d = me.router_settings("dell")
    assert d["vendor"] == "Mine" and d["fixed"] == {}                           # an agent that takes them: a reinstall will
    got = next(r for r in net.get("/api/thread", headers=HOUSE).json()["routers"] if r["id"] == "bedroom")
    assert got["settings"]["fixed"]["model"] == me.IMAGE_NAMES
    net.status["192.0.2.33"] = {}                                               # a failed status: the last one known stays
    with me._lock:
        me._routers["bedroom"]["status_ts"] = 0
    me.tick()
    assert me.router_settings("bedroom")["fixed"] == {"vendor": me.IMAGE_NAMES, "model": me.IMAGE_NAMES}


def test_names_are_not_fixed_before_a_status_told_whose_they_are(net):
    net.status["192.0.2.33"].update(installed_vendor="OpenThread", installed_model="BorderRouter")
    net.patch("/api/thread", headers=HOUSE, json={"routers": {"bedroom": {"vendor": "Mine"}}})
    _two_up(net)
    assert me.router_settings("bedroom")["vendor"] == "Mine" and me.router_settings("bedroom")["fixed"] == {}


def test_health_rows_trel_and_the_leader(net):
    net.otbrs[1].dataset, net.otbrs[1].state = NET_A, "leader"
    net.otbrs[2].dataset, net.otbrs[2].state = NET_A, "router"
    me.tick()
    rows = {r["id"]: r for r in me._health()}
    assert rows["thread:dell"]["state"] == rows["thread:bedroom"]["state"] == rows["thread:leader"]["state"] == "ok"
    net.status["192.0.2.33"]["trel_peers"] = "0"
    net.otbrs[1].state, net.otbrs[2].state = "router", "leader"
    for r in me._routers.values():
        r["status_ts"] = 0
    me.tick()
    rows = {r["id"]: r for r in me._health()}
    assert rows["thread:bedroom"]["state"] == "warn" and "TREL" in rows["thread:bedroom"]["detail"]
    assert rows["thread:leader"]["state"] == "ok" and rows["thread:leader"]["args"] == ["Bedroom", "Dell"]
    net.otbrs[1].state = "detached"                  # the main router outside the network is what the row warns about
    for r in me._routers.values():
        r["status_ts"] = 0
    me.tick()
    row = {r["id"]: r for r in me._health()}["thread:leader"]
    assert row["state"] == "warn" and row["detail"] == "the main border router {0} is not in the network" and row["fix"]


def _leader_row(net, main, other):
    net.otbrs[1].dataset = net.otbrs[2].dataset = NET_A
    net.otbrs[1].state, net.otbrs[2].state = main, other
    for r in me._routers.values():
        r["status_ts"] = 0
    me.tick()
    return {r["id"]: r for r in me._health()}["thread:leader"]


@pytest.mark.parametrize("main", ["router", "child"])
def test_a_main_router_in_the_network_is_fine_when_a_device_leads_and_the_row_asks_nothing(net, main):
    row = _leader_row(net, main, "router")
    assert row["state"] == "ok" and row["detail"] == "a Thread device leads, the main border router {0} is in the network"
    assert row["fix"] == "" and row["link"] == ""


def test_a_main_router_that_a_house_router_leads_gets_an_ok_row_with_no_hint(net):
    row = _leader_row(net, "router", "leader")
    assert row["state"] == "ok" and row["args"] == ["Bedroom", "Dell"] and row["fix"] == ""


@pytest.mark.parametrize("main,other", [("router", "leader"), ("leader", "leader"), ("leader", "router")])
def test_a_split_network_warns_however_the_roles_fall(net, main, other):
    net.otbrs[2].partition = 2
    assert _leader_row(net, main, other)["state"] == "ok"            # one check: a merge, or a router that just formed alone
    row = _leader_row(net, main, other)
    assert row["state"] == "warn" and "split" in row["detail"] and row["args"] == ["Dell", "Bedroom"]


def test_a_partition_that_merged_between_two_checks_never_warns_and_counts_anew(net):
    net.otbrs[2].partition = 2
    assert _leader_row(net, "leader", "router")["state"] == "ok"
    net.otbrs[2].partition = 1
    assert _leader_row(net, "leader", "router")["state"] == "ok"
    net.otbrs[2].partition = 2
    assert _leader_row(net, "leader", "router")["state"] == "ok"
    assert _leader_row(net, "leader", "router")["state"] == "warn"
    net.otbrs[2].partition = 1
    assert _leader_row(net, "leader", "router")["state"] == "ok"


def test_a_router_on_another_dataset_is_no_split_its_own_row_says_what_to_do(net):
    net.otbrs[1].dataset, net.otbrs[1].state = NET_A, "leader"
    net.otbrs[2].dataset, net.otbrs[2].state, net.otbrs[2].partition = NET_B, "leader", 2
    me.tick()
    me.tick()
    rows = {r["id"]: r for r in me._health()}
    assert rows["thread:leader"]["state"] == "ok" and rows["thread:bedroom"]["detail"] == "on another Thread network"


def test_a_router_out_of_the_network_is_no_split(net):
    net.otbrs[2].partition = 2
    _leader_row(net, "leader", "detached")
    assert _leader_row(net, "leader", "detached")["state"] == "ok"


def test_a_main_router_that_tells_no_state_is_not_in_the_network(net):
    net.otbrs[1].dataset, net.otbrs[1].state = NET_A, "leader"
    me.tick()
    me._routers[next(k for k, r in me._routers.items() if r["main"])]["node"] = {}
    row = {r["id"]: r for r in me._health()}["thread:leader"]
    assert row["state"] == "warn"


def test_no_border_router_is_a_warning_with_the_way_to_one(net, monkeypatch):
    monkeypatch.setattr(sys.modules["yashome_plugins.computers"], "with_role", lambda role: [])
    rows = me._health()
    assert rows[0]["id"] == "thread" and rows[0]["state"] == "warn" and rows[0]["link"] == "computers"


def test_pairing_by_eui_follows_the_task_to_joined(net, caplog):
    caplog.set_level("INFO")
    net.otbrs[1].dataset, net.otbrs[1].state = NET_A, "leader"
    me.tick()
    assert net.post("/api/thread/pair", headers=HOUSE, json={"pskd": "io12345"}).status_code == 400        # I and O are not PSKd letters
    assert net.post("/api/thread/pair", headers=HOUSE, json={"pskd": "PSKD0AAA11", "eui": "nothex"}).status_code == 400
    r = net.post("/api/thread/pair", headers=HOUSE, json={"pskd": "pskd0aaa11", "eui": "00:11:22:33:44:55:66:77"})
    assert r.status_code == 200 and r.json()["state"] == "open" and r.json()["left"] > 170
    task = json.loads(net.otbrs[1].puts("/api/actions")[-1][3])["data"][0]
    assert task == {"type": "addThreadDeviceTask", "attributes": {"eui": "0011223344556677", "pskd": "PSKD0AAA11", "timeout": 180}}
    assert net.post("/api/thread/pair", headers=HOUSE, json={"pskd": "PSKD0AAA11"}).status_code == 409
    tid = next(k for k, t in net.otbrs[1].actions.items() if t["type"] == "addThreadDeviceTask")
    net.otbrs[1].actions[tid]["attributes"]["status"] = "completed"
    assert net.get("/api/thread/pair", headers=HOUSE).json()["state"] == "joined"
    assert "PSKD0AAA11" not in caplog.text and "PSKD0AAA11" not in json.dumps(net.get("/api/thread", headers=HOUSE).json())


def test_pairing_without_eui_opens_the_commissioner_and_sees_the_new_node(net):
    net.otbrs[1].dataset, net.otbrs[1].state = NET_A, "leader"
    me.tick()
    r = net.post("/api/thread/pair", headers=HOUSE, json={"pskd": "PSKD0BBB22"})
    assert r.status_code == 200
    j = next(b for p, b in net.calls if p == "/v1/hosts/thread" and b["cmd"] == "joiner")
    assert j == {"host": "192.0.2.10", "user": "tester", "cmd": "joiner", "pskd": "PSKD0BBB22", "eui": "*"}
    assert net.get("/api/thread/pair", headers=HOUSE).json()["state"] == "open"
    net.otbrs[1].devices = [{"id": "0011223344556688", "type": "threadDevice", "attributes": {"extAddress": "0011223344556688", "hostname": "kitchen-c6.local", "role": "router"}}]
    me.tick()
    p = net.get("/api/thread/pair", headers=HOUSE).json()
    assert p["state"] == "joined" and p["node"] == "kitchen-c6"



def test_one_button_pairing_uses_the_public_code_and_pairs_the_new_yash_node_over_thread(net, monkeypatch):
    """Let it in with no code: the commissioner opens for * with the public code; each SRP host that is not on the broker
    and not a name the house has gets the pair request once, through ctl.sh pair on the main router; a node that does
    not answer it is left alone (no card, no line)."""
    import types
    net.otbrs[1].dataset, net.otbrs[1].state = NET_A, "leader"
    me.tick()
    srp = ["node-on fd00:db8:1:1::4", "node-old fd00:db8:1:1::5", "taken fd00:db8:1:1::6"]   # node-a: no SRP name (an old key holds it)
    with me._lock:
        me._nodes["list"] = [{"ext": "0011223344550003", "omr": "fd00:db8:1:1::3", "border_router": False}]
    sent, made, probes = [], [], []
    real = core._helper

    def helper(method, path, body=None, timeout=15):
        if path == "/v1/hosts/thread" and body["cmd"] == "status":
            out = real(method, path, body, timeout)
            return {**out, "out": {**out["out"], "srp": srp if body["host"] == "192.0.2.10" else []}}
        if path == "/v1/hosts/thread" and body["cmd"] == "pair" and not body["form"]:     # the probe: only node-a waits for the house
            probes.append(body["addr"])
            if body["addr"].endswith("::3") and probes.count(body["addr"]) > 1:   # it answers from the second round on
                return {"rc": 0, "out": {"pair_status": 400, "pair_reply": {"ok": False, "error": "bad or missing field", "node": "node-a-0a0b0c"}}}
            if body["addr"].endswith("::6"):                                    # a node the house has: refused by its name
                return {"rc": 0, "out": {"pair_status": 400, "pair_reply": {"ok": False, "node": "taken"}}}
            return {"rc": 0, "out": {"pair_status": 0}}
        if path == "/v1/hosts/thread" and body["cmd"] == "pair":
            sent.append((body["host"], body["addr"], body["form"]))
            if body["addr"].endswith("::3"):
                return {"rc": 0, "out": {"pair_status": 200, "pair_reply": {"ok": True, "node": "node-a-0a0b0c", "hash": "0123456789ab"}}}
            return {"rc": 0, "out": {"pair_status": 0, "pair_reply": {"ok": False, "error": "connection refused"}}}
        return real(method, path, body, timeout)

    def pair_with(node, deliver, house_id="yashome", reads=(), kind="device", via="wifi"):
        assert via == "thread"
        made.append(node)
        out = deliver({"house_id": house_id, "mqtt_user": f"dev-{node}", "mqtt_password": "pw not real", "ota_password": "ota not real"})
        if out.get("ok") is not True:
            raise me.HTTPException(409, out.get("error"))
        return {"ok": True, "node": out["reply"]["node"]}

    def undelivered(node, deliver, **kw):
        try:
            return pair_with(node, deliver, **kw)
        except RuntimeError as e:
            raise me.HTTPException(502, str(e))
    pm = types.SimpleNamespace(NODE_RE=re.compile(r"[a-z][a-z0-9_-]{0,27}"), _taken=lambda n: "a device of the house" if n == "taken" else "",
                               thread_form=lambda rec, host, port: {"house_id": rec["house_id"], "mqtt_host": host, "mqtt_port": str(port),
                                                                   "mqtt_user": rec["mqtt_user"], "mqtt_password": rec["mqtt_password"],
                                                                   "ota_password": rec["ota_password"]},
                               pair_with=undelivered)
    monkeypatch.setattr(core, "_helper", helper)
    monkeypatch.setitem(core.PROVIDED, "pair", pm)
    monkeypatch.setenv("BIND_ADDRESS", "192.0.2.10")
    monkeypatch.setattr(core, "_retained_values", lambda topics, timeout=3.0: {t: "online" for t in topics if t == "node-on/status"})
    r = net.post("/api/thread/pair", headers=HOUSE, json={})
    assert r.status_code == 200
    j = next(b for p, b in net.calls if p == "/v1/hosts/thread" and b["cmd"] == "joiner")
    assert (j["pskd"], j["eui"]) == (me.PUBLIC_PSKD, "*")
    with me._lock:
        me._pair["until"] = me.time.time() - me.AUTO_PAIR_AFTER_S + 0.3            # a few passes, then the loop ends
    monkeypatch.setattr(me.time, "sleep", lambda s: None)
    net.auto_pair(me._pair["started"])                                      # here, not in its own thread
    assert made == ["node-a-0a0b0c"]                     # not the one online, not a taken name, not one that never answers
    assert [(h, a) for h, a, _ in sent] == [("192.0.2.10", "fd00:db8:1:1::3")]
    assert probes.count("fd00:db8:1:1::3") == 2 and probes.count("fd00:db8:1:1::5") >= 2   # no answer: asked again later
    assert "fd00:db8:1:1::4" not in probes and probes.count("fd00:db8:1:1::6") == 1        # online: never asked; taken: once
    assert sent[0][2]["mqtt_host"] == "192.0.2.10" and "ssid" not in sent[0][2] and "code" not in sent[0][2]
    assert net.get("/api/thread/pair", headers=HOUSE).json()["paired"] == [{"node": "node-a-0a0b0c", "ok": True}]

def test_the_add_window_holds_the_pairing_on_the_public_code_and_closes_it(net, monkeypatch):
    """connect's way: pair_keep opens the joiner on the public code, renews the same pairing (the router gets the joiner
    again, the paired list and a joined node stay), pair_stop closes it in the house; a pairing with an EUI-64 or its own
    code (the Thread page's) is never renewed or replaced by it."""
    net.otbrs[1].dataset, net.otbrs[1].state = NET_A, "leader"
    me.tick()
    joiners = lambda: [b for p, b in net.calls if p == "/v1/hosts/thread" and b["cmd"] == "joiner"]
    assert me.pairing_open() is False
    v = me.pair_keep()
    assert v["state"] == "open" and me.pairing_open() and [(j["pskd"], j["eui"]) for j in joiners()] == [(me.PUBLIC_PSKD, "*")]
    started = me._pair["started"]
    with me._lock:
        me._pair.update(state="joined", node="kitchen-c6", until=me.time.time() + 5, paired=[{"node": "kitchen-c6", "ok": True}])
    net.otbrs[1].devices = []
    with me._lock:
        me._nodes["list"] = [{"ext": "0011223344556688", "name": "kitchen-c6"}]
    assert me.pairing_open() is True                                  # joined: the router still lets devices in
    v = me.pair_keep()
    assert len(joiners()) == 2 and me._pair["started"] == started and v["state"] == "open" and v["left"] > 170
    assert v["paired"] == [{"node": "kitchen-c6", "ok": True}] and v["node"] == "kitchen-c6"
    assert "0011223344556688" in me._pair["known"]                    # the node that joined is no new one next time
    me.pair_stop()
    assert me.pairing_open() is False and net.get("/api/thread/pair", headers=HOUSE).json()["state"] == "closed"
    me.pair_stop()                                                    # twice: nothing more
    assert me._pair["state"] == "closed"
    v = me.pair_keep()                                                # closed: a new pairing
    assert me._pair["started"] != started and v["paired"] == [] and len(joiners()) == 3
    me.pair_stop()
    r = net.post("/api/thread/pair", headers=HOUSE, json={"pskd": "PSKD0BBB22"})        # the Thread page, its own code
    assert r.status_code == 200 and me._pair["public"] is False
    until = me._pair["until"]
    assert me.pair_keep()["state"] == "open" and len(joiners()) == 4 and me._pair["until"] == until   # left as it is
    with me._lock:
        me._pair["until"] = me.time.time() - 1
    assert me.pairing_open() is False


def test_the_window_waits_for_the_routers_after_a_start_and_opens_at_its_next_renewal(net, monkeypatch):
    net.otbrs[1].dataset, net.otbrs[1].state = NET_A, "leader"
    monkeypatch.setitem(me._checked, "ts", 0.0)                       # just started: no check has read the routers
    joiners = lambda: [b for p, b in net.calls if p == "/v1/hosts/thread" and b["cmd"] == "joiner"]
    v = me.pair_keep()
    assert v["state"] == "waiting" and joiners() == [] and me.pairing_open() is False
    me.tick()                                                         # the first check
    assert me._checked["ts"] > 0
    assert me.pair_keep()["state"] == "open" and len(joiners()) == 1  # the next renewal opens it
    me.pair_stop()
    net.otbrs[1].up = False                                           # a main router that does not answer after a check
    me.tick()
    with pytest.raises(me.HTTPException) as e:
        me.pair_keep()
    assert e.value.status_code == 503


def test_a_closed_pairing_ends_the_auto_pairing_unless_a_node_joined(net, monkeypatch):
    net.otbrs[1].dataset, net.otbrs[1].state = NET_A, "leader"
    me.tick()
    asked = []
    monkeypatch.setattr(me, "_candidates", lambda main=None: asked.append(1) or {})
    monkeypatch.setattr(me.time, "sleep", lambda s: me._pair.update(until=0))     # one round, then the loop runs out
    monkeypatch.setenv("BIND_ADDRESS", "192.0.2.10")
    me.pair_keep()
    me.pair_stop()
    net.auto_pair(me._pair["started"])
    assert asked == []                                                # closed with nothing in: no request
    with me._lock:
        me._pair.update(node="kitchen-c6", until=me.time.time())
    net.auto_pair(me._pair["started"])
    assert asked == [1]                                               # a node joined before the close: it is still paired


def _dev(ext, kind="threadDevice", omr="::", **a):
    """A /api/devices entry as the live OTBR gives it (hostname empty: the nodes registered with the other router's SRP)."""
    return {"id": ext, "type": kind, "attributes": {"extAddress": ext, "mlEidIid": "0011223344556677", "omrIpv6Address": omr, "hostname": "",
                                                    "role": "router", "mode": {"fullThreadDevice": True, "rxOnWhenIdle": True, "fullNetworkData": True}, **a}}


def _nb(ext, rloc, margin, rssi):
    return {"supportsErrorRate": True, "rloc16": rloc, "extAddress": ext, "threadVersion": 5, "linkAge": 400, "linkMargin": margin,
            "averageRssi": rssi, "lastRssi": rssi - 1, "frameErrorRate": 0, "messageErrorRate": 0}


def test_nodes_from_the_live_shapes_with_links_and_srp_names(net, monkeypatch):
    """The main router's device collection (asked alone), then the diagnostics of every other router; names from the SRP
    hosts the OTHER router serves; the main router's links from its neighbours' tables."""
    net.otbrs[1].dataset, net.otbrs[1].state = NET_A, "leader"
    net.otbrs[2].dataset, net.otbrs[2].state = NET_A, "router"
    net.status["192.0.2.33"]["srp"] = ["thread-node-b fd00:db8:1:1::4", "thread-node-a fd00:db8:1:1::3"]
    monkeypatch.setitem(core.DEVICES, "thread_node_a", {"id": "thread_node_a", "name": "Bench", "transport": "mqtt", "controls": [],
                                                       "availability_topic": "home/thread-node-a/status"})
    net.otbrs[1].network = [
        _dev(EXT_KITCHEN, omr="fd00:db8:1:1::4"), _dev(EXT_BED, omr="fd00:db8:1:1::2"), _dev(EXT_BENCH, omr="fd00:db8:1:1:0:0:0:3"),
        _dev(EXT_DELL, "threadBorderRouter", "fd00:db8:1:1::1", state="leader", rloc16="0xe000", baState="active")]
    net.otbrs[1].diag_of = {
        EXT_BENCH: {"extAddress": EXT_BENCH, "rloc16": "0xec00", "routerId": 59, "childTable": [],
                    "routerNeighbors": [_nb(EXT_BED, "0xdc00", 74, -46), _nb(EXT_DELL, "0xe000", 37, -83)]},
        EXT_BED: {"extAddress": EXT_BED, "rloc16": "0xdc00", "routerId": 55, "childTable": [],
                  "routerNeighbors": [_nb(EXT_DELL, "0xe000", 60, -36), _nb(EXT_BENCH, "0xec00", 70, -30)]}}
    me.tick()
    assert [(n["ext"], n["role"]) for n in me._nodes["list"]] == [(EXT_DELL, "disabled")]      # what the OTBR has at its start
    me.tick()
    me.tick()
    batches = [[t["type"] for t in json.loads(b)["data"]] for _, _, _, b in net.otbrs[1].puts("/api/actions")]
    assert ["updateDeviceCollectionTask"] in batches and all(len(b) == 1 for b in batches if "updateDeviceCollectionTask" in b)
    diags = [t["attributes"]["destination"] for b in net.otbrs[1].puts("/api/actions") for t in json.loads(b[3])["data"]
             if t["type"] == "getNetworkDiagnosticTask"]
    assert sorted(diags) == sorted([EXT_KITCHEN, EXT_BED, EXT_BENCH])                       # never the main router itself
    nodes = {n["name"]: n for n in net.get("/api/thread", headers=HOUSE).json()["nodes"]}
    assert list(nodes) == ["Bedroom", "Dell", "thread-node-a", "thread-node-b"]
    d = nodes["Dell"]
    assert (d["role"], d["border_router"], d["router"], d["device"]) == ("leader", True, True, None)
    assert d["links"] == [{"node": "Bedroom", "rssi": -36, "lq": 3}, {"node": "thread-node-a", "rssi": -83, "lq": 3}]
    b = nodes["thread-node-a"]
    assert (b["role"], b["border_router"], b["rssi"], b["lq"], b["device"], b["parent"]) == ("router", False, -46, 3, "thread_node_a", None)
    assert [k["node"] for k in b["links"]] == ["Bedroom", "Dell"]
    assert nodes["Bedroom"]["border_router"] and nodes["Bedroom"]["role"] == "router"
    k = nodes["thread-node-b"]
    assert (k["role"], k["links"], k["rssi"], k["device"]) == ("router", [], None, None)    # no diagnostics answered
    assert net.get("/api/thread/marks", headers=HOUSE).json() == {"thread_node_a": "router"}
    assert net.post("/api/thread/node", headers=HOUSE, json={"node": EXT_KITCHEN, "device": "thread_node_a"}).status_code == 200
    assert next(n for n in me._nodes["list"] if n["ext"] == EXT_KITCHEN)["device"] == "thread_node_a"



def test_an_address_with_an_old_and_a_new_srp_name_takes_the_house_device_s(monkeypatch):
    """A re-flashed node registers under its new name while its old lease stays: the name of a house device wins."""
    monkeypatch.setattr(me, "_routers", {"a": {"status": {"srp": ["node-b fd00:db8:1:1::4", "node-a-0a0b0c fd00:db8:1:1::3"]}},
                                         "b": {"status": {"srp": ["node-a fd00:db8:1:1::3"]}}})
    monkeypatch.setitem(core.DEVICES, "node-a-0a0b0c", {"id": "node-a-0a0b0c", "transport": "mqtt", "controls": []})
    monkeypatch.setattr(me, "_cfg", {**me._cfg, "names": {}})
    assert me._srp_names() == {"fd00:db8:1:1::4": "node-b", "fd00:db8:1:1::3": "node-a-0a0b0c"}
    monkeypatch.setattr(me, "_routers", {"b": {"status": {"srp": ["node-a fd00:db8:1:1::3"]}},
                                         "a": {"status": {"srp": ["node-a-0a0b0c fd00:db8:1:1::3"]}}})
    assert me._srp_names()["fd00:db8:1:1::3"] == "node-a-0a0b0c"                  # in either order

def test_a_child_gets_its_parent_and_link_from_the_parent_child_table():
    devs = {"data": [_dev(EXT_BED, rloc16="0xdc00"), {"id": EXT_KITCHEN, "type": "threadDevice", "attributes": {
        "extAddress": EXT_KITCHEN, "role": "child", "rloc16": "0xdc01", "omrIpv6Address": "fd00:db8:1:1::4"}}]}
    diags = {"data": [{"type": "networkDiagnostics", "attributes": {"extAddress": EXT_BED, "rloc16": "0xdc00",
                                                                    "childTable": [{"childId": 1, "linkQuality": 2, "timeout": 240}], "routerNeighbors": []}}]}
    n = {x["ext"]: x for x in me.nodes_from(devs, diags, {"fd00:db8:1:1::4": "thread-node-b"}, {EXT_BED: "Bedroom"})}
    assert (n[EXT_KITCHEN]["name"], n[EXT_KITCHEN]["parent"], n[EXT_KITCHEN]["lq"], n[EXT_KITCHEN]["router"]) == ("thread-node-b", "Bedroom", 2, False)


def test_a_router_status_from_before_it_got_the_network_is_read_again(net):
    """ctl.sh status said "disabled" at the install; the REST says router now: status is read again at once, not in 5 min."""
    net.otbrs[1].dataset, net.otbrs[1].state = NET_A, "leader"
    net.status["192.0.2.33"].update(state="disabled", leaderweight="65")
    me.tick()
    assert me._routers["bedroom"]["status"]["state"] == "disabled"
    net.status["192.0.2.33"]["state"] = "router"
    net.otbrs[2].state = "router"
    me.tick()
    assert me._routers["bedroom"]["status"]["state"] == "router"
    assert {b["host"]: b["weight"] for p, b in net.calls if p == "/v1/hosts/thread" and b["cmd"] == "leaderweight"}.get("192.0.2.33") == 64
    n = len([c for c in net.calls if c[0] == "/v1/hosts/thread" and c[1]["cmd"] == "status"])
    me.tick()
    assert len([c for c in net.calls if c[0] == "/v1/hosts/thread" and c[1]["cmd"] == "status"]) == n        # same state: cached

# ---- the role's install script, rendered with stub commands ----
ENTRY_SHA = "40329c4ae07428ed20b1a70c9758868120104c8d9d27989379f8a6cfc72cf033"     # the pinned image's docker_entrypoint.sh
STUBS = {"ip": "echo 'default via 192.0.2.1 dev eno1 proto static'",
         "docker": ('case "$1" in ps) [ -n "${FAKE_OTHER:-}" ] && echo "$FAKE_OTHER openthread/otbr@sha256:00";; compose) echo "compose $*" >> "$LOG"; [ "$2" != up ] || [ -z "${FAKE_UP_FAIL:-}" ] || exit 1;;'
                    ' run) echo "${FAKE_SHA:-' + ENTRY_SHA + '}  /app/etc/docker/test/docker_entrypoint.sh";; esac; exit 0'),
         "modprobe": 'echo "modprobe $*" >> "$LOG"', "sysctl": 'echo "sysctl $*" >> "$LOG"', "curl": "exit 0", "sleep": "exit 0"}


def _render(tmp_path, radio="usb-Itead_Sonoff_Zigbee_3.0_USB_Dongle_Plus_V2_0011-if00-port0", baud="460800", more=(), edit=None, **env):
    bin_ = tmp_path / "bin"
    bin_.mkdir(exist_ok=True)
    for name, body in STUBS.items():
        (bin_ / name).write_text("#!/bin/sh\n" + body + "\n")
        (bin_ / name).chmod(0o755)
    byid = tmp_path / "by-id"
    byid.mkdir(exist_ok=True)
    (byid / radio).touch()
    text = (REPO / "helper" / "roles" / "thread-install.sh").read_text()
    text = text.replace("/opt/yashome-thread", str(tmp_path / "opt")).replace("/etc/modules-load.d", str(tmp_path))
    text = text.replace("/etc/sysctl.d", str(tmp_path))
    text = text.replace('"/dev/serial/by-id/$RADIO" ]', f'"{byid}/$RADIO" ]')
    text = text.replace("[ -S /run/systemd/journal/dev-log ]", "true")
    if edit:
        assert edit in text
        text = text.replace(edit, edit + " again")
    script = tmp_path / "install.sh"
    script.write_text("set -- " + " ".join(f"'{a}'" for a in (radio, baud, *more)) + "\n" + text)
    r = subprocess.run(["sh", str(script)], capture_output=True, text=True,
                       env={"PATH": f"{bin_}:/usr/bin:/bin", "LOG": str(tmp_path / "log"), **env})
    return r


def test_the_role_script_parses_and_passes_shellcheck():
    for name in ("thread-install.sh", "thread-remove.sh"):
        assert subprocess.run(["sh", "-n", str(REPO / "helper" / "roles" / name)]).returncode == 0
        if shutil.which("shellcheck"):
            r = subprocess.run(["shellcheck", "-s", "sh", str(REPO / "helper" / "roles" / name)], capture_output=True, text=True)
            assert r.returncode == 0, r.stdout


def test_the_role_writes_the_pinned_otbr_on_the_chosen_radio_with_trel_on_the_lan(tmp_path):
    r = _render(tmp_path)
    assert r.returncode == 0, r.stderr
    c = yaml.safe_load((tmp_path / "opt" / "compose.yml").read_text())["services"]["otbr"]
    assert re.fullmatch(r"openthread/otbr@sha256:[0-9a-f]{64}", c["image"])
    assert (c["network_mode"], c["privileged"], c["tmpfs"], c["restart"]) == ("host", True, ["/run"], "unless-stopped")
    assert c["environment"] == {"DEBUG_LEVEL": "5", "FIREWALL": "0", "HTTP_HOST": "127.0.0.1", "HTTP_PORT": "8089", "REST_HOST": "127.0.0.1"}
    assert c["entrypoint"] == ["/bin/bash", "/entry.sh"] and "command" not in c          # the image's entrypoint drops options
    entry = (tmp_path / "opt" / "entry.sh").read_text()
    assert "spinel+hdlc+uart:///dev/serial/by-id/usb-Itead_Sonoff_Zigbee_3.0_USB_Dongle_Plus_V2_0011-if00-port0?uart-baudrate=460800$TXQ_USE trel://eno1" in entry
    assert 'TXQ_USE=""' in entry                                     # no tx-power asked: the URL as before (opts tests read it whole)
    assert "flow-control" not in json.dumps(c) + entry and f"{tmp_path / 'opt' / 'data'}:/var/lib/thread" in c["volumes"]
    assert "./entry.sh:/entry.sh:ro" in c["volumes"]
    assert c["volumes"][:4] == ["/dev:/dev", "./rsyslog.conf:/etc/rsyslog.conf:ro",
                                "/run/systemd/journal/dev-log:/run/systemd/journal/dev-log", "./syslog:/var/log/syslog"]
    assert "imuxsock" not in (tmp_path / "opt" / "rsyslog.conf").read_text()           # the host keeps its /dev/log
    assert (tmp_path / "opt" / "syslog").read_text() == ""
    assert (tmp_path / "yashome-thread.conf").read_text() == "iptable_nat\niptable_filter\n"
    arp = tmp_path / "60-yashome-thread-arp.conf"
    assert arp.read_text() == "net.ipv4.conf.all.arp_ignore = 1\nnet.ipv4.conf.all.arp_announce = 2\n"
    log = (tmp_path / "log").read_text()
    assert "modprobe iptable_nat" in log and "compose compose up -d" in log and f"sysctl -q -p {arp}" in log
    assert os.access(tmp_path / "opt" / "ctl.sh", os.X_OK) and subprocess.run(["sh", "-n", str(tmp_path / "opt" / "ctl.sh")]).returncode == 0


def test_the_role_refuses_a_second_otbr_and_a_path_for_a_radio(tmp_path):
    r = _render(tmp_path, FAKE_OTHER="otbr")
    assert r.returncode != 0 and "another border router runs here (container otbr)" in r.stderr
    assert not (tmp_path / "opt" / "compose.yml").exists()
    other = tmp_path / "other"
    other.mkdir()
    r = _render(other, radio="..")
    assert r.returncode != 0 and "not a name in /dev/serial/by-id" in r.stderr
    again = tmp_path / "again"
    again.mkdir()
    assert _render(again, FAKE_OTHER="yashome-otbr-routes").returncode == 0           # its own routes service is no other router


# what the live routers had: the other router's RA route (NetworkManager, metric 105) to the shared OMR prefix
RA_ROUTES = """default via fe80::1 metric 1024 pref medium
fd00:db8:1:1::/64 via fe80::2 metric 105 pref medium
fd00:db8:1:1::/64 via fe80::2 metric 1024 expires 1797sec pref medium
fd00:db8:9:1::/64 via fe80::2 metric 105 pref low
fd00:db8:5:5::/64 metric 100 pref medium
"""
WPAN = """fd00:db8:1:1::/64 proto kernel metric 256 pref medium
fd00:db8:2:2::/64 proto kernel metric 256 pref medium
fe80::/64 proto kernel metric 256 pref medium
"""
FAKE_IP = """#!/bin/sh
case "$*" in
"-6 route show dev wpan0") cat "$W" ;;
"-6 route show dev eno1 proto ra") cat "$RA" ;;
"-6 route add "*) echo "$*" >> "$LOG"; echo "$4 proto static metric ${10} pref medium" >> "$W" ;;
*) echo "unexpected: $*" >> "$LOG"; exit 1 ;;
esac
"""


def test_routes_pins_the_own_thread_prefixes_over_the_other_router_ra_route(tmp_path):
    """The loop between two border routers: the sysctl goes back to 0 and the prefix both wpan0 and an RA route have is
    pinned to wpan0 (metric 10) once; the default route, on-link prefixes and prefixes not on this mesh stay as they are."""
    assert _render(tmp_path).returncode == 0
    routes = tmp_path / "opt" / "routes.sh"
    assert os.access(routes, os.X_OK) and routes.read_text().startswith("#!/bin/sh\nBB=eno1\n")
    services = yaml.safe_load((tmp_path / "opt" / "compose.yml").read_text())["services"]
    svc = services["otbr"]                                   # one container: the guard runs beside the router
    assert list(services) == ["otbr"] and "./routes.sh:/routes.sh:ro" in svc["volumes"]
    assert svc["entrypoint"] == ["/bin/bash", "/entry.sh"] and "sh /routes.sh loop &" in (tmp_path / "opt" / "entry.sh").read_text()
    b = tmp_path / "rbin"
    b.mkdir()
    (b / "ip").write_text(FAKE_IP)
    (b / "ip").chmod(0o755)
    conf = tmp_path / "conf" / "eno1"
    conf.mkdir(parents=True)
    (conf / "accept_ra_rt_info_max_plen").write_text("64\n")
    (tmp_path / "ra").write_text(RA_ROUTES)
    (tmp_path / "wpan").write_text(WPAN)
    env = {"PATH": f"{b}:/usr/bin:/bin", "ROUTES_CONF": str(tmp_path / "conf"), "W": str(tmp_path / "wpan"), "RA": str(tmp_path / "ra"),
           "LOG": str(tmp_path / "iplog")}
    r = subprocess.run(["sh", str(routes)], capture_output=True, text=True, env=env)
    assert r.returncode == 0 and r.stdout.splitlines() == ["routes: eno1 accept_ra_rt_info_max_plen -> 0",
                                                           "routes: fd00:db8:1:1::/64 pinned to wpan0 (an RA route to it via eno1)"]
    assert (conf / "accept_ra_rt_info_max_plen").read_text().strip() == "0"
    assert (tmp_path / "iplog").read_text() == "-6 route add fd00:db8:1:1::/64 dev wpan0 proto static metric 10\n"
    r = subprocess.run(["sh", str(routes)], capture_output=True, text=True, env=env)
    assert (r.returncode, r.stdout) == (0, "")                                                # nothing to change: silent
    assert (tmp_path / "iplog").read_text().count("\n") == 1


# `ot-ctl srp server host` as the live router prints it (a deleted host is left out)
SRP_HOSTS = """thread-node-b.default.service.arpa.\r
    deleted: false\r
    addresses: [fd00:db8:1:1::4]\r
    lease: 7200\r
thread-node-a.default.service.arpa.\r
    deleted: false\r
    addresses: [fd00:db8:1:1::3, fd00:db8:1:1::33]\r
old-node.default.service.arpa.\r
    deleted: true\r
    addresses: [fd00:db8:1:1::9]\r
Done\r
"""


def test_ctl_status_lists_the_srp_hosts_of_the_router(tmp_path):
    assert _render(tmp_path).returncode == 0
    b = tmp_path / "cbin"
    b.mkdir()
    (tmp_path / "srp").write_text(SRP_HOSTS)
    (b / "docker").write_text('#!/bin/sh\ncase "$*" in\ninspect*) echo true ;;\n*"srp server host") cat "$SRP" ;;\n*"trel peers") echo "| 0 | x |" ;;\n*txpower) echo "20 dBm" ;;\n*"nat64 state") printf "PrefixManager: Active\\r\\nTranslator: Active\\r\\nDone\\r\\n" ;;\n'
                              '*"cat /etc/default/otbr-agent") echo "OTBR_AGENT_OPTS=\\"-I wpan0\\"" ;;\n*"vendor name") printf "OpenThread\\r\\nDone\\r\\n" ;;\n*"vendor model") printf "BorderRouter\\r\\nDone\\r\\n" ;;\n'
                              '*) printf "router\\r\\nDone\\r\\n" ;;\nesac\n')
    (b / "docker").chmod(0o755)
    (b / "ip").write_text("#!/bin/sh\nexit 0\n")
    (b / "ip").chmod(0o755)
    r = subprocess.run(["sh", str(tmp_path / "opt" / "ctl.sh"), "status"], capture_output=True, text=True,
                       env={"PATH": f"{b}:/usr/bin:/bin", "SRP": str(tmp_path / "srp")})
    assert r.returncode == 0 and r.stdout.splitlines() == [
        "routes_fixed=0", "running=true", "radio=no", "agent=up", "state=router", "leaderweight=router", "txpower=20", "nat64=on", "trel_peers=1",
        "installed_backbone=eno1", "installed_trel=eno1", f"installed_data={tmp_path / 'opt' / 'data'}",
        "installed_restport=8081", "installed_debug=5",
        "installed_radio=usb-Itead_Sonoff_Zigbee_3.0_USB_Dongle_Plus_V2_0011-if00-port0", "installed_baud=460800",
        "installed_vendor=OpenThread", "installed_model=BorderRouter", "installed_names=image",
        "srp=thread-node-b fd00:db8:1:1::4", "srp=thread-node-a fd00:db8:1:1::3", "srp=thread-node-a fd00:db8:1:1::33"]


# iptables on a docker host: the chain DOCKER-USER is there, no rule of ours yet (-C fails until -I added it)
FAKE_IPT = """#!/bin/sh
echo "$*" >> "$IPT"
case "$1" in
-S) exit 0 ;;
-C) shift; grep -qxF -- "-I $*" "$IPT" ;;
esac
"""


def test_ctl_status_lets_the_nodes_mqtt_through_docker_forward_drop_once(tmp_path):
    """Docker's FORWARD DROP ate the NAT64 packets of the nodes to the broker: status adds the two rules (MQTT from
    wpan0 into the backbone's LAN, the answers back) once, says so, and does not count them as fixed routes."""
    assert _render(tmp_path).returncode == 0
    b = tmp_path / "fbin"
    b.mkdir()
    (b / "docker").write_text("#!/bin/sh\necho false\n")
    (b / "ip").write_text('#!/bin/sh\ncase "$*" in\n"-4 route show dev eno1 scope link") echo "192.0.2.0/24 proto kernel src 192.0.2.5" ;;\nesac\nexit 0\n')
    (b / "iptables").write_text(FAKE_IPT)
    for f in b.iterdir():
        f.chmod(0o755)
    env = {"PATH": f"{b}:/usr/bin:/bin", "IPT": str(tmp_path / "ipt")}
    r = subprocess.run(["sh", str(tmp_path / "opt" / "ctl.sh"), "status"], capture_output=True, text=True, env=env)
    assert r.returncode == 0 and r.stdout.splitlines() == ["routes_fixed=0", "running=false", "radio=no"]
    added = [x for x in (tmp_path / "ipt").read_text().splitlines() if x.startswith("-I")]
    assert added == ["-I DOCKER-USER -i wpan0 -o eno1 -d 192.0.2.0/24 -p tcp --dport 1883 -j ACCEPT",
                     "-I DOCKER-USER -i eno1 -o wpan0 -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT"]
    subprocess.run(["sh", str(tmp_path / "opt" / "ctl.sh"), "status"], capture_output=True, text=True, env=env)
    assert sum(x.startswith("-I") for x in (tmp_path / "ipt").read_text().splitlines()) == 2      # there already: not again
    r = subprocess.run(["sh", str(tmp_path / "opt" / "ctl.sh"), "unforward"], capture_output=True, text=True, env=env)
    assert r.returncode == 0 and sum(x.startswith("-D") for x in (tmp_path / "ipt").read_text().splitlines()) == 2


def test_ctl_status_tells_a_backbone_without_a_lan_route_and_adds_nothing(tmp_path):
    """15.12: the n150's Wi-Fi answered ARP for its cable's address, NetworkManager dropped the cable's routes and forward
    silently let nothing through. Now status says forward=no_lan; no DOCKER-USER chain (no docker): nothing to tell."""
    assert _render(tmp_path).returncode == 0
    b = tmp_path / "fbin"
    b.mkdir()
    (b / "docker").write_text("#!/bin/sh\necho false\n")
    (b / "ip").write_text("#!/bin/sh\nexit 0\n")
    (b / "iptables").write_text(FAKE_IPT)
    for f in b.iterdir():
        f.chmod(0o755)
    env = {"PATH": f"{b}:/usr/bin:/bin", "IPT": str(tmp_path / "ipt")}
    r = subprocess.run(["sh", str(tmp_path / "opt" / "ctl.sh"), "status"], capture_output=True, text=True, env=env)
    assert r.returncode == 0 and r.stdout.splitlines() == ["forward=no_lan", "routes_fixed=0", "running=false", "radio=no"]
    assert not [x for x in (tmp_path / "ipt").read_text().splitlines() if x.startswith("-I")]
    (b / "iptables").write_text('#!/bin/sh\n[ "$1" != -S ] || exit 1\n')
    r = subprocess.run(["sh", str(tmp_path / "opt" / "ctl.sh"), "status"], capture_output=True, text=True, env=env)
    assert r.returncode == 0 and r.stdout.splitlines() == ["routes_fixed=0", "running=false", "radio=no"]


def test_a_backbone_without_a_lan_route_reaches_the_owners_once_and_its_return_too(net, monkeypatch):
    """forward=no_lan from ctl.sh status: one notice, not again at the next check; the route back: one more."""
    told = _told(monkeypatch)
    _two_up(net)

    def check():
        me._routers["bedroom"]["status_ts"] = 0          # a new status each time
        me.tick()
    net.status["192.0.2.33"]["forward"] = "no_lan"
    check()
    check()
    assert told == [("thread.bedroom.lan", "Thread", me.NO_LAN, ("Bedroom",))]
    assert me._routers["dell"].get("lan_told") is None
    net.status["192.0.2.33"].pop("forward")
    check()
    check()
    assert told[1:] == [("thread.bedroom.lan", "Thread", me.LAN_BACK, ("Bedroom",))]
    assert me._routers["bedroom"]["lan_told"] is None


NANO ="usb-Nordic_Semiconductor_ASA_Yashome_Thread_RCP_B96B1655B5A14C86-if00"


def _usb_world(tmp_path, place="3-2.3.1"):
    """ctl.sh against a made-up /dev/serial/by-id and /sys: the nano at USB place `place`; stub logger, docker, sleep.
    sleep logs itself with the hub port's disable value, takes the radio away while that port is off (OFF=1) and brings
    it back once that port is on again (BACK=1)."""
    assert _render(tmp_path, radio=NANO, baud="1000000").returncode == 0
    byid, sys_ = tmp_path / "by-id", tmp_path / "sys"
    ctl = tmp_path / "opt" / "ctl.sh"
    text = ctl.read_text().replace('"/dev/serial/by-id/$', f'"{byid}/$')
    ctl.write_text(text.replace("/sys/class/", f"{sys_}/class/").replace("/sys/bus/", f"{sys_}/bus/"))
    dev = sys_ / "devices" / "usb3" / place / f"{place}:1.0"
    dev.mkdir(parents=True)
    (sys_ / "class" / "tty" / "ttyACM0").mkdir(parents=True)
    (sys_ / "class" / "tty" / "ttyACM0" / "device").symlink_to(dev)
    (tmp_path / "ttyACM0").touch()
    (byid / NANO).unlink()
    (byid / NANO).symlink_to(tmp_path / "ttyACM0")
    port = sys_ / "bus" / "usb" / "devices" / "3-2:1.0" / "3-2-port3"
    port.mkdir(parents=True)
    (port / "disable").write_text("0\n")
    b = tmp_path / "ubin"
    b.mkdir()
    (b / "logger").write_text(f'#!/bin/sh\ncat >> {tmp_path / "journal"}\n')
    (b / "docker").write_text("#!/bin/sh\necho false\n")
    (b / "ip").write_text("#!/bin/sh\nexit 0\n")
    (b / "sleep").write_text(f'#!/bin/sh\nd=$(cat {port / "disable"})\necho "sleep $1 disable=$d" >> {tmp_path / "sleeps"}\n'
                             f'[ "$OFF" = 1 ] && [ "$d" = 1 ] && rm -f {byid / NANO}\n'
                             f'[ "$BACK" = 1 ] && [ "$d" = 0 ] && ln -sf {tmp_path / "ttyACM0"} {byid / NANO}\nexit 0\n')
    for f in b.iterdir():
        f.chmod(0o755)
    run = lambda cmd, **env: subprocess.run(["sh", str(ctl), *cmd.split()], capture_output=True, text=True,    # noqa: E731
                                            env={"PATH": f"{b}:/usr/bin:/bin", **env})
    return run, byid, port


DIED = "Init() at radio.cpp:157: Failure"


@pytest.mark.parametrize("tx,agent,journal,cat,said", [
    ("20", "down", DIED, "", ["txpower_refused=20"]),
    ("20", "up", DIED, "", []),                                    # the agent runs
    ("20", "down", "RCP is not responding", "", []),               # died of something else (a hung radio)
    ("", "down", DIED, "", []),                                    # no tx-power asked
    ("20", "down", DIED, "20", ["txpower_fallback=20"]),           # already without it: not asked again
    ("20", "down", DIED, "router", ["txpower_refused=20"]),        # an error text is no fallback: still refused
])
def test_ctl_status_reads_a_refused_tx_power_from_the_host_journal(tmp_path, tx, agent, journal, cat, said):
    """The agent logs to this host's journal (compose: no syslog in the container): ctl.sh status reads it since the
    container started, for OpenThread's SuccessOrDie line of radio.cpp."""
    run, byid, port = _usb_world(tmp_path)
    if tx:
        e = tmp_path / "opt" / "entry.sh"
        e.write_text(e.read_text().replace('TXQ_USE=""', f'TXQ_USE="&tx-power={tx}"'))
    seen = tmp_path / "since"
    (tmp_path / "ubin" / "docker").write_text("#!/bin/sh\ncase \"$*\" in *yashome-tx-fallback*) printf '%s' '" + cat + "' ;;"
                                              " *StartedAt*) echo 2026-11-07T19:04:01.5Z ;; *pgrep*) " + ("exit 0" if agent == "up" else "exit 1") +
                                              " ;; *) echo true ;; esac\n")
    (tmp_path / "ubin" / "journalctl").write_text(f'#!/bin/sh\necho "$*" > {seen}\necho "{journal}"\n')
    (tmp_path / "ubin" / "journalctl").chmod(0o755)
    out = run("status").stdout.splitlines()
    assert [x for x in out if x.startswith("txpower_")] == said and f"agent={agent}" in out
    if said == ["txpower_refused=20"]:
        assert seen.read_text().startswith("-t otbr-agent --since 2026-11-07 ")                         # this start only


def test_ctl_txfall_runs_entry_txfall_in_the_container(tmp_path):
    run, byid, port = _usb_world(tmp_path)
    (tmp_path / "ubin" / "docker").write_text(f'#!/bin/sh\necho "docker $*" >> {tmp_path / "dlog"}\n')
    r = run("txfall")
    assert r.returncode == 0 and r.stdout == "txfall=done\n"
    assert (tmp_path / "dlog").read_text() == "docker exec yashome-otbr bash /entry.sh txfall\n"


@pytest.mark.parametrize("age,said", [(None, False), (0, True), (590, True), (610, False), (-30, True), (-120, False)])
def test_ctl_status_says_flashing_while_a_fresh_marker_is_there(tmp_path, age, said):
    """tools/rcp-uf2-flash.sh writes `flashing` next to ctl.sh and its trap removes it; one older than 10 min (a killed
    script) says nothing, so the house takes the router back."""
    run, byid, port = _usb_world(tmp_path)
    if age is not None:
        f = tmp_path / "opt" / "flashing"
        f.write_text("123 0\n")
        os.utime(f, (time.time() - age, time.time() - age))
    out = run("status").stdout.splitlines()
    assert ("flashing=1" in out) is said and out[:3] == ["routes_fixed=0", "running=false", "radio=yes"]


def test_ctl_status_lives_through_a_marker_that_goes_while_it_reads(tmp_path):
    """The script's trap may take the marker away between ctl.sh seeing it and reading its age: status goes on."""
    run, byid, port = _usb_world(tmp_path)
    (tmp_path / "opt" / "flashing").write_text("1 0\n")
    (tmp_path / "ubin" / "stat").write_text("#!/bin/sh\nexit 1\n")
    (tmp_path / "ubin" / "stat").chmod(0o755)
    r = run("status")
    assert r.returncode == 0 and r.stdout.splitlines()[:3] == ["routes_fixed=0", "running=false", "radio=yes"] and "flashing=1" not in r.stdout


def test_ctl_status_keeps_the_radio_usb_place_and_kick_power_cycles_its_hub(tmp_path):
    """07.11 on the Dell: the nano behind the dock hub 3-2.3 came back only when 3-2-port3 (the hub's own port) was off a
    few seconds; kick does that when the radio is gone, waits for it, and says what came of it."""
    run, byid, port = _usb_world(tmp_path)
    assert run("status").stdout.splitlines() == ["routes_fixed=0", "running=false", "radio=yes"]
    assert (tmp_path / "opt" / "radio-usb").read_text() == "3-2.3.1\n"
    assert run("kick").stdout == "kick=present\n" and not (tmp_path / "sleeps").exists()       # there: nothing is touched
    (byid / NANO).unlink()                                                                   # hung after a warm reboot
    r = run("kick", BACK="1")
    assert r.returncode == 0 and r.stdout == "kick=back\n"
    assert (tmp_path / "sleeps").read_text().splitlines() == ["sleep 5 disable=1", "sleep 1 disable=0"]
    assert (port / "disable").read_text() == "0\n" and "hub 3-2.3 off for 5 s" in (tmp_path / "journal").read_text()
    (byid / NANO).unlink()
    r = run("kick")                                                                          # it does not come back
    assert r.stdout == "kick=gone\n" and (port / "disable").read_text() == "0\n"


def test_ctl_kick_leaves_a_radio_on_a_root_port_alone(tmp_path):
    """The n150's nano sits on root port 1-9: the kernel's power cycle of that port did not help and there is no hub."""
    run, byid, port = _usb_world(tmp_path, "1-9")
    run("status")
    (byid / NANO).unlink()
    assert run("kick").stdout == "kick=none\n" and not (tmp_path / "sleeps").exists()


@pytest.mark.parametrize("place", ["3-2.1", "1-4.2"])
def test_ctl_kick_never_cycles_a_root_port(tmp_path, place):
    """A hub straight on a root port: that root port is the whole dock, its SuperSpeed twin the house's network adapter
    (the Dell's ethusb0 on 2-2.4). The radio on it is left alone."""
    run, byid, _ = _usb_world(tmp_path, place)
    b = place.split("-")[0]
    root = tmp_path / "sys" / "bus" / "usb" / "devices" / f"{b}-0:1.0" / f"usb{b}-port{place.split('-')[1].split('.')[0]}"
    root.mkdir(parents=True)
    (root / "disable").write_text("0\n")
    run("status")
    assert (tmp_path / "opt" / "radio-usb").read_text() == place + "\n"
    (byid / NANO).unlink()
    assert run("kick").stdout == "kick=none\n" and not (tmp_path / "sleeps").exists()
    assert (root / "disable").read_text() == "0\n" and not (tmp_path / "journal").exists()


def test_ctl_kick_waits_a_minute_for_the_radio(tmp_path):
    run, byid, port = _usb_world(tmp_path)
    run("status")
    (byid / NANO).unlink()
    assert run("kick").stdout == "kick=gone\n"
    s = (tmp_path / "sleeps").read_text().splitlines()
    assert s[0] == "sleep 5 disable=1" and s[1:] == ["sleep 1 disable=0"] * 60


def test_ctl_pair_posts_the_form_from_stdin_to_the_node_over_ipv6(tmp_path):
    """ctl.sh pair <IPv6>: the house's form (stdin, never argv) to the node's /yash/pair; its status and answer come back;
    a node that does not answer is status 0; anything but an IPv6 address is refused."""
    import socket
    assert _render(tmp_path).returncode == 0
    got = {}

    class Node(BaseHTTPRequestHandler):
        def do_POST(self):
            got["path"], got["ctype"] = self.path, self.headers.get("Content-Type")
            got["body"] = self.rfile.read(int(self.headers["Content-Length"])).decode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"ok":true,"node":"node-a-0a0b0c","hash":"0123456789ab"}')

        def log_message(self, *a):
            pass

    class V6(ThreadingHTTPServer):
        address_family = socket.AF_INET6
    srv = V6(("::1", 0), Node)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    ctl = tmp_path / "opt" / "ctl.sh"
    ctl.write_text(ctl.read_text().replace("]/yash/pair", f"]:{srv.server_address[1]}/yash/pair"))
    r = subprocess.run(["sh", str(ctl), "pair", "::1"], input="house_id=yashome&mqtt_user=dev-node-a", capture_output=True, text=True)
    srv.shutdown()
    srv.server_close()
    assert r.returncode == 0 and r.stdout.splitlines() == ["pair_status=200", 'pair_reply={"ok":true,"node":"node-a-0a0b0c","hash":"0123456789ab"}']
    assert got == {"path": "/yash/pair", "ctype": "application/x-www-form-urlencoded", "body": "house_id=yashome&mqtt_user=dev-node-a"}
    r = subprocess.run(["sh", str(ctl), "pair", "::1"], input="x=1", capture_output=True, text=True)       # nobody listens now
    assert r.stdout.splitlines()[0] == "pair_status=0"
    r = subprocess.run(["sh", str(ctl), "pair", "1.2.3.4;id"], input="", capture_output=True, text=True)
    assert r.returncode != 0 and "pair_status" not in r.stdout


# ---- the helper's side: role arguments, the fixed ctl.sh commands, a tunnel slot to the router's REST ----
def _helper():
    import importlib.util
    spec = importlib.util.spec_from_file_location("yashome_helper_thread", REPO / "helper" / "helper.py")
    h = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(h)
    return h


def test_the_helper_takes_only_a_by_id_name_and_a_known_baud():
    h = _helper()
    assert h.ROLE_SCRIPTS[("thread", "install")] == ("helper/roles/thread-install.sh", ("radio", "baud", "backbone", "trel", "data", "vendor_name",
                                                                                         "model_name", "restport", "debug", "native", "txpower"))
    ok = h.ROLE_ARG_RE["radio"]
    assert ok.match("usb-Nordic_Semiconductor_ASA_Yashome_Thread_RCP_0011-if00")
    for bad in ("../ttyUSB0", "/dev/ttyUSB0", "a b", "x;y", "-x", ".hidden"):
        assert not ok.match(bad), bad
    assert h.ROLE_ARG_RE["baud"].match("460800") and not h.ROLE_ARG_RE["baud"].match("9600")
    good = {"backbone": ["", "ethusb0", "enp2s0", "br-lan.10"], "trel": ["", "eth0"], "data": ["", "/opt/yashome-thread/data", "/storage/otbr/data", "/var/lib/yashome-thread", "/var/lib/yashome-thread-2/x"],
            "vendor_name": ["OpenThread", "x" * 24], "model_name": ["BorderRouter", "a.b_c:d+e-f"], "restport": ["1024", "8081", "65535"], "debug": ["0", "5", "7"], "native": ["", "1"]}
    bad = {"backbone": ["a b", "x;y", "x" * 16, "$(id)"], "trel": ["e'th"], "data": ["rel", "/", "/etc", "/dev", "/var/lib", "/var/lib/", "/opt/yashome-thread", "/opt/yashome-thread/",
                                                        "/opt/yashome-thread/../x", "/opt/yashome-thread/.", "/storage/a/../../etc", "/var/lib/a b", "/var/lib/x;y",
                                                        "/var/lib/docker", "/var/lib/dpkg", "/var/lib/systemd", "/storage/.kodi", "/storage/.config",
                                                        "/storage/otbr", "/storage/otbr/", "/var/lib/yashome-threadx", "/storage/otbr/a/../../x"],
           "vendor_name": ["", "a b", "x" * 25, "a'b", 'a"b', "a$b", "a`b", "a\\b"], "model_name": ["", " x"], "restport": ["80", "1023", "65536", "8081x", "8089"],
           "debug": ["8", "", "-1"], "native": ["0", "yes", "11"]}
    for k, vs in good.items():
        assert all(h.ROLE_ARG_RE[k].match(v) for v in vs), k
    for k, vs in bad.items():
        assert not any(h.ROLE_ARG_RE[k].match(v) for v in vs), k


def test_the_helper_runs_only_the_fixed_ctl_commands(monkeypatch, tmp_path):
    import types
    h = _helper()
    cfg = types.SimpleNamespace(dir=str(tmp_path), house=None, ssh_dir=None, git_ssh="")
    (tmp_path / ".helper").mkdir()
    (tmp_path / ".helper" / "hosts_known_hosts").write_text("")
    seen = []
    monkeypatch.setattr(h, "run", lambda cmd, cfg, timeout=10, input=None: seen.append((cmd, input)) or
                        subprocess.CompletedProcess(cmd, 0, "routes_fixed=0\nrunning=true\nagent=up\nradio=yes\nflashing=1\ntxpower_fallback=20\ntxpower_refused=20\nstate=leader\nleaderweight=255\ntxpower=20\ntrel_peers=1\nbad line\n"
                                                    "srp=thread-node-a fd00:db8:1:1::3\nsrp=thread-node-b fd00:db8:1:1::4\nsrp=a;b fd00::1\nsrp=x 1.2.3.4\n", ""))
    st, out = h.post_hosts_thread(cfg, {"host": "192.0.2.10", "user": "tester", "cmd": "status"})
    assert out == {"rc": 0, "out": {"routes_fixed": "0", "running": "true", "agent": "up", "radio": "yes", "flashing": "1", "txpower_fallback": "20", "txpower_refused": "20", "state": "leader", "leaderweight": "255", "txpower": "20", "trel_peers": "1",
                                    "srp": ["thread-node-a fd00:db8:1:1::3", "thread-node-b fd00:db8:1:1::4"]}}
    assert seen[-1][0][-1] == h.THREAD_CTL + h.priv('"$C" status', 30)
    h.post_hosts_thread(cfg, {"host": "192.0.2.10", "user": "tester", "cmd": "leaderweight", "weight": 255})
    assert seen[-1][0][-1] == h.THREAD_CTL + h.priv('"$C" leaderweight 255', 30)
    h.post_hosts_thread(cfg, {"host": "192.0.2.10", "user": "tester", "cmd": "joiner", "pskd": "PSKD0AAA11", "eui": "*"})
    assert seen[-1][0][-1] == h.THREAD_CTL + h.priv('"$C" joiner', 40) and seen[-1][1] == "* PSKD0AAA11\n"   # never on a command line
    monkeypatch.setattr(h, "run", lambda cmd, cfg, timeout=10, input=None: seen.append((cmd, input)) or subprocess.CompletedProcess(cmd, 0, "kick=back\n", ""))
    assert h.post_hosts_thread(cfg, {"host": "192.0.2.10", "user": "tester", "cmd": "kick"})[1] == {"rc": 0, "out": {"kick": "back"}}
    assert seen[-1][0][-1] == h.THREAD_CTL + h.priv('"$C" kick', 90)
    monkeypatch.setattr(h, "run", lambda cmd, cfg, timeout=10, input=None: seen.append((cmd, input)) or
                        subprocess.CompletedProcess(cmd, 0, 'pair_status=200\npair_reply={"ok":true,"node":"node-a-0a0b0c","hash":"0123456789ab","x":{"y":1}}\n', ""))
    form = {"house_id": "yashome", "mqtt_host": "192.0.2.10", "mqtt_port": "1883", "mqtt_user": "dev-node-a", "mqtt_password": "pw not real",
            "ota_password": "ota not real"}
    st, out = h.post_hosts_thread(cfg, {"host": "192.0.2.10", "user": "tester", "cmd": "pair", "addr": "fd00:db8:1:1::3", "form": form})
    assert out["out"] == {"pair_status": 200, "pair_reply": {"ok": True, "node": "node-a-0a0b0c", "hash": "0123456789ab"}}   # plain fields only
    assert seen[-1][0][-1] == h.THREAD_CTL + h.priv('"$C" pair fd00:db8:1:1::3', 45) and "pw+not+real" in seen[-1][1]    # the form on stdin
    for bad in ({"cmd": "pair", "addr": "fd00::1;id", "form": form}, {"cmd": "pair", "addr": "fd00::1", "form": {**form, "ssid": "x"}},
                {"cmd": "pair", "addr": "fd00::1", "form": {**form, "mqtt_port": 1883}}, {"cmd": "pair", "addr": "fd00::1", "form": "a=b"}):
        with pytest.raises(h.HttpError):
            h.post_hosts_thread(cfg, {"host": "192.0.2.10", "user": "tester", **bad})
    for bad in ({"cmd": "shell"}, {"cmd": "leaderweight", "weight": 256}, {"cmd": "leaderweight", "weight": "1;x"},
                {"cmd": "joiner", "pskd": "a b", "eui": "*"}, {"cmd": "joiner", "pskd": "PSKD0AAA11", "eui": "-x"}):
        with pytest.raises(h.HttpError):
            h.post_hosts_thread(cfg, {"host": "192.0.2.10", "user": "tester", **bad})


def test_a_thread_tunnel_slot_brings_the_router_rest_to_its_own_port():
    import types
    h = _helper()
    cfg = types.SimpleNamespace(dir="/tmp")
    assert h.TUNNEL_PORTS["thread1"] == 8181 and h.TUNNEL_PORTS["thread8"] == 8188
    cmd = h._tunnel_cmd(cfg, {"host": "192.0.2.10", "user": "u", "wsl": ""}, 8182, h.TUNNEL_REMOTE["thread2"])
    assert "0.0.0.0:8182:127.0.0.1:8081" in cmd


def test_the_probe_lists_the_serial_radios(monkeypatch):
    import types
    h = _helper()
    cfg = types.SimpleNamespace(dir="/tmp")
    out = "host=x\nserial=usb-Itead_Sonoff_0011-if00-port0\nserial=bad name\nserial=../x\nrole=thread\nsudo=yes\n"
    monkeypatch.setattr(h, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, out, ""))
    monkeypatch.setattr(h.os.path, "isfile", lambda p: True)
    r = h.check_host(cfg, "192.0.2.33", "fraddy")
    assert r["serials"] == ["usb-Itead_Sonoff_0011-if00-port0"] and r["roles"] == ["thread"]


def test_the_computer_card_installs_the_role_on_a_radio_the_probe_found(monkeypatch, tmp_path):
    pcs = sys.modules["yashome_plugins.computers"]
    sent = []
    serials = ["usb-Logitech_Receiver-if00", "usb-Itead_Sonoff_Zigbee_3.0_USB_Dongle_Plus_V2_0011-if00-port0",
               "usb-Nordic_Semiconductor_ASA_Yashome_Thread_RCP_0011-if00"]

    def helper(method, path, body=None, timeout=15):
        sent.append((path, body))
        return {"run": {"state": "running"}} if path == "/v1/hosts/run" else {"runs": {}} if path == "/v1/hosts/runs" else {}
    monkeypatch.setattr(core, "_helper", helper)
    monkeypatch.setattr(pcs, "DATA", tmp_path / "computers.json")
    monkeypatch.setattr(pcs, "_computers", {"bedroom": {"name": "Bedroom", "host": "192.0.2.33", "user": "tester"}})
    monkeypatch.setattr(pcs, "_status", {"bedroom": {"ok": True, "roles": [], "serials": serials}})
    c = TestClient(core.app)
    v = c.get("/api/computers", headers=HOUSE).json()["computers"][0]
    assert [r["name"] for r in v["radios"]][-1] == "usb-Logitech_Receiver-if00" and v["roles"]["thread"]["many"]
    r = c.post("/api/computers/bedroom/roles/thread", headers=HOUSE, json={"action": "install"})
    assert r.status_code == 409                                               # two likely radios: the owner picks one
    r = c.post("/api/computers/bedroom/roles/thread", headers=HOUSE, json={"action": "install", "radio": serials[2]})
    defaults = {"backbone": "", "trel": "", "data": "", "vendor_name": "OpenThread", "model_name": "BorderRouter", "restport": "8081", "debug": "5",
                "txpower": "20", "native": ""}
    assert r.status_code == 200 and sent[-1][1]["args"] == {"radio": serials[2], "baud": "1000000", **defaults}
    c.post("/api/computers/bedroom/roles/thread", headers=HOUSE, json={"action": "install", "radio": serials[1], "baud": 115200})
    assert sent[-1][1]["args"] == {"radio": serials[1], "baud": "115200", **defaults}
    monkeypatch.setitem(me._cfg["routers"], "bedroom", {"backbone": "enp2s0", "vendor": "Yashome", "rest_port": 8082})
    c.post("/api/computers/bedroom/roles/thread", headers=HOUSE, json={"action": "install", "radio": serials[2]})
    assert sent[-1][1]["args"] == {"radio": serials[2], "baud": "1000000", **defaults, "backbone": "enp2s0", "vendor_name": "Yashome", "restport": "8082"}
    assert c.post("/api/computers/bedroom/roles/thread", headers=HOUSE, json={"action": "install", "radio": "../x"}).status_code == 409
    assert c.post("/api/computers/bedroom/roles/thread", headers=HOUSE, json={"action": "install", "radio": serials[1], "baud": 9600}).status_code == 400


def test_the_role_runs_here_while_its_router_answers_on_the_network(monkeypatch):
    """The computers card lights the role green from role_active: the router answers and is on the network."""
    monkeypatch.setattr(me, "_routers", {"dell": {"rest": True, "node": {"state": "leader"}}, "bed": {"rest": False, "node": {"state": "router"}},
                                         "pc": {"rest": True, "node": {"state": "detached"}}})
    assert [me.role_active({"id": i}) for i in ("dell", "bed", "pc", "none")] == [True, False, False, False]
    monkeypatch.setitem(me._routers, "dell", {"host": "192.0.2.10", "rest": True, "node": {"state": "router"}})
    assert me.role_active({"host": "192.0.2.10"}) is True                        # the computers card passes no id: by host


def test_a_node_that_left_is_not_listed_and_a_rejoined_one_has_the_name_it_told(monkeypatch):
    """A node that forgot its network rejoins with a new extended address: the router keeps the old entry until it
    expires (its "updated" stamp stops); that one is dropped, the new one gets the name the node told at pairing."""
    devices = {"data": [
        {"id": "a", "type": "threadDevice", "attributes": {"extAddress": "0011223344550003", "role": "router", "updated": "2026-11-04T07:50:04+00:00",
                                                          "omrIpv6Address": "fd00:db8:1:1::30"}},
        {"id": "b", "type": "threadDevice", "attributes": {"extAddress": "0011223344550009", "role": "router", "updated": "2026-11-04T08:46:00+00:00",
                                                          "omrIpv6Address": "fd00:db8:1:1::3"}},
        {"id": "c", "type": "threadDevice", "attributes": {"extAddress": "0011223344550004", "role": "router", "updated": "2026-11-04T08:45:10+00:00",
                                                          "omrIpv6Address": "fd00:db8:1:1::4", "hostname": "node-b.local"}}]}
    monkeypatch.setattr(me, "_routers", {})
    monkeypatch.setattr(me, "_cfg", {**me._cfg, "names": {}, "told": {}})
    monkeypatch.setattr(core, "save_settings", lambda: None)
    me._remember("fd00:db8:1:1::3", "node-a-0a0b0c")
    nodes = {n["ext"]: n for n in me.nodes_from(devices, {"data": []}, me._srp_names(), {})}
    assert sorted(nodes) == ["0011223344550004", "0011223344550009"]                    # the old entry is gone
    assert nodes["0011223344550009"]["name"] == "node-a-0a0b0c" and nodes["0011223344550004"]["name"] == "node-b"



def test_the_told_names_survive_a_restart(monkeypatch):
    monkeypatch.setattr(core, "cfg_section", lambda name, default=None: {"told": {"fd00:db8:1:1::3": "node-a-0a0b0c"}} if name == "thread" else default)
    keep = dict(me._cfg)
    try:
        me._load_cfg()
        assert me._cfg["told"] == {"fd00:db8:1:1::3": "node-a-0a0b0c"}
    finally:
        me._cfg.clear()
        me._cfg.update(keep)


def test_after_a_restart_the_kept_node_list_names_the_routers_at_once_as_stale(monkeypatch, tmp_path):
    """The map and the Thread page name a bare router before the first fresh read (it may take minutes): from the list
    kept on disk, with no online state; the first fresh read replaces it and is kept in turn."""
    monkeypatch.setattr(me, "NODES_FILE", tmp_path / "nodes.json")
    relay = {"ext": "ce9379fca707ff43", "name": None, "router": True, "border_router": False, "device": None, "role": "router"}
    me._keep_nodes([relay])
    monkeypatch.setattr(me, "_nodes", {"list": [], "ts": None, "asked": 0.0, "kept": me._kept_nodes()})
    monkeypatch.setitem(me._cfg, "labels", {"ce9379fca707ff43": "Relay kitchen"})
    rows = me._map_things()
    assert rows == [{"id": "thread:ce9379fca707ff43", "name": "Relay kitchen", "kind": "router", "online": None, "stale": True, "detail": "Thread router"}]
    assert me._view()["nodes"][0]["stale"] is True
    fresh = dict(relay, ext="aaaabbbbccccdddd")
    with me._lock:
        me._nodes.update(list=[fresh], ts=1.0)
    me._keep_nodes([fresh])
    assert [r["id"] for r in me._map_things()] == ["thread:aaaabbbbccccdddd"] and me._map_things()[0]["online"] is True
    assert me._map_things()[0]["stale"] is False
    assert "stale" not in me._view()["nodes"][0] and me._kept_nodes()[0]["ext"] == "aaaabbbbccccdddd"


def _restarted(net, monkeypatch, tmp_path):
    """A house just started on the two up routers, its last list on disk: the main router, a bare relay and the kitchen."""
    monkeypatch.setattr(me, "NODES_FILE", tmp_path / "nodes.json")
    net.otbrs[1].dataset, net.otbrs[1].state = NET_A, "leader"
    net.otbrs[2].dataset, net.otbrs[2].state = NET_A, "router"
    row = {"name": None, "router": True, "border_router": False, "device": None, "role": "router"}
    me._keep_nodes([dict(row, ext=EXT_DELL, border_router=True), dict(row, ext=EXT_BENCH), dict(row, ext=EXT_KITCHEN)])
    monkeypatch.setattr(me, "_nodes", {"list": [], "ts": None, "asked": 0.0, "kept": me._kept_nodes()})
    return [f"thread:{EXT_DELL}", f"thread:{EXT_BENCH}", f"thread:{EXT_KITCHEN}"]


def test_the_startup_task_reads_the_node_list_at_its_first_check_not_a_collection_later(net, monkeypatch, tmp_path):
    """A house restart alone: the router still has its collection, so the first check (20 s after the start) ends the stale list."""
    _restarted(net, monkeypatch, tmp_path)
    net.otbrs[1].devices = [_dev(EXT_DELL, "threadBorderRouter", state="leader"), _dev(EXT_BENCH)]
    slept = []

    class Stop(BaseException):
        pass

    def sleep(s):
        slept.append(s)
        if len(slept) == 2:
            raise Stop

    monkeypatch.setattr(me.time, "sleep", sleep)
    assert me._loop in core.STARTUP_TASKS
    with pytest.raises(Stop):
        me._loop()
    assert slept == [20, me.CHECK_S]
    assert sorted(r["id"] for r in me._map_things()) == [f"thread:{EXT_DELL}", f"thread:{EXT_BENCH}"] and me._map_things()[0]["online"] is True
    assert sorted(n["ext"] for n in me._kept_nodes()) == [EXT_DELL, EXT_BENCH]


def test_a_main_router_that_holds_only_itself_after_its_start_leaves_the_kept_list_standing(net, monkeypatch, tmp_path):
    """The computer restarted with its router: until the first collection it answers only itself, which is no read of the
    network. The map keeps the routers (stale), the file keeps them for a next restart, the collection is asked at once."""
    ids = _restarted(net, monkeypatch, tmp_path)
    me.tick()
    assert me._nodes["ts"] is None and me._nodes["asked"] > 0
    assert any(c[:2] == ("POST", "/api/actions") and "updateDeviceCollectionTask" in c[3] for c in net.otbrs[1].calls)
    assert sorted(r["id"] for r in me._map_things()) == ids and all(r["online"] is None for r in me._map_things())
    assert len(me._kept_nodes()) == 3 and all(n["stale"] for n in me._view()["nodes"])
    net.otbrs[1].devices = [_dev(EXT_DELL, "threadBorderRouter", state="leader"), _dev(EXT_BENCH), _dev(EXT_KITCHEN)]     # the collection came
    me.tick()
    assert me._nodes["ts"] and sorted(r["id"] for r in me._map_things()) == ids and me._map_things()[0]["online"] is True
    assert not any(n.get("stale") for n in me._view()["nodes"])


def test_a_pairing_opened_while_the_kept_list_stands_takes_no_old_node_for_the_new_one(net, monkeypatch, tmp_path):
    """The real route, no EUI: the first fresh read brings the routers the house knew; only a node outside the kept list joined."""
    _restarted(net, monkeypatch, tmp_path)
    net.otbrs[1].devices = [_dev(EXT_DELL, "threadBorderRouter", state="leader")]
    me.tick()
    assert me._nodes["ts"] is None and not me._nodes["list"]
    assert net.post("/api/thread/pair", headers=HOUSE, json={"pskd": "PSKD0BBB22"}).status_code == 200
    old = [_dev(EXT_DELL, "threadBorderRouter", state="leader"), _dev(EXT_BENCH), _dev(EXT_KITCHEN)]
    net.otbrs[1].devices = old
    me.tick()
    assert me._nodes["ts"] and net.get("/api/thread/pair", headers=HOUSE).json()["state"] == "open"
    net.otbrs[1].devices = old + [{"id": "0011223344556688", "type": "threadDevice", "attributes": {"extAddress": "0011223344556688", "hostname": "kitchen-c6.local", "role": "router"}}]
    me.tick()
    p = net.get("/api/thread/pair", headers=HOUSE).json()
    assert p["state"] == "joined" and p["node"] == "kitchen-c6"


def test_a_network_that_really_is_one_router_ends_the_stale_list_when_the_next_collection_is_due(net, monkeypatch, tmp_path):
    """The kept routers are gone for good: the list of one is taken after one whole collection time, never held for ever."""
    _restarted(net, monkeypatch, tmp_path)
    me.tick()
    assert me._nodes["ts"] is None
    me._nodes["asked"] -= me.NODES_S - 30                        # still inside that time
    me.tick()
    assert me._nodes["ts"] is None
    me._nodes["asked"] -= 30
    me.tick()
    assert me._nodes["ts"] and [n["ext"] for n in me._kept_nodes()] == [EXT_DELL]


def test_a_house_with_a_kept_list_of_one_takes_the_first_read_at_once(net, monkeypatch, tmp_path):
    """Nothing to lose: one router kept, one router read."""
    _restarted(net, monkeypatch, tmp_path)
    me._nodes["kept"] = me._nodes["kept"][:1]
    me.tick()
    assert me._nodes["ts"]


def _read_three(net, monkeypatch, tmp_path):
    """A house up with a fresh list of three, its last collection asked a while ago."""
    ids = _restarted(net, monkeypatch, tmp_path)
    net.otbrs[1].devices = [_dev(EXT_DELL, "threadBorderRouter", state="leader"), _dev(EXT_BENCH), _dev(EXT_KITCHEN)]
    me.tick()
    assert len(me._nodes["list"]) == 3
    me._nodes["asked"] -= me.NODES_S - 60
    for o in net.otbrs.values():
        o.calls.clear()
    return ids


def _collections(net):
    return [c for c in net.otbrs[1].calls if c[:2] == ("POST", "/api/actions") and "updateDeviceCollectionTask" in c[3]]


def test_a_main_router_restarted_alone_keeps_the_list_and_the_collection_is_asked_at_once(net, monkeypatch, tmp_path):
    """The house stays up, its main router restarts and holds only itself: the map, the file and the list stand, also when
    the next collection was due a minute later, which would come too soon to count."""
    ids = _read_three(net, monkeypatch, tmp_path)
    ts = me._nodes["ts"]
    net.otbrs[1].devices = [_dev(EXT_DELL, "threadBorderRouter", state="leader")]
    me.tick()
    assert len(_collections(net)) == 1
    assert me._nodes["ts"] == ts and len(me._nodes["list"]) == 3 and len(me._kept_nodes()) == 3
    assert sorted(r["id"] for r in me._map_things()) == ids
    me._nodes["asked"] -= me.NODES_S - 30
    me.tick()
    assert len(_collections(net)) == 1 and len(me._nodes["list"]) == 3
    net.otbrs[1].devices = [_dev(EXT_DELL, "threadBorderRouter", state="leader"), _dev(EXT_BENCH), _dev(EXT_KITCHEN)]     # the collection came
    me.tick()
    assert me._nodes["ts"] > ts and len(me._nodes["list"]) == 3 and "held" not in me._nodes


def test_a_router_restarted_again_after_it_came_back_asks_its_collection_again(net, monkeypatch, tmp_path):
    _read_three(net, monkeypatch, tmp_path)
    alone = [_dev(EXT_DELL, "threadBorderRouter", state="leader")]
    net.otbrs[1].devices = alone
    me.tick()
    net.otbrs[1].devices = alone + [_dev(EXT_BENCH), _dev(EXT_KITCHEN)]
    me.tick()
    net.otbrs[1].devices = alone
    me.tick()
    assert len(_collections(net)) == 2 and len(me._nodes["list"]) == 3


def test_a_network_that_shrank_to_one_router_is_read_a_whole_collection_time_later(net, monkeypatch, tmp_path):
    """The hold ends: the others are gone for good, and the list of one is taken and kept."""
    _read_three(net, monkeypatch, tmp_path)
    net.otbrs[1].devices = [_dev(EXT_DELL, "threadBorderRouter", state="leader")]
    me.tick()
    assert len(me._nodes["list"]) == 3
    me._nodes["asked"] -= me.NODES_S
    me.tick()
    assert [n["ext"] for n in me._nodes["list"]] == [EXT_DELL] and [n["ext"] for n in me._kept_nodes()] == [EXT_DELL]
    me.tick()
    assert "held" not in me._nodes


def test_a_list_that_shrinks_but_not_to_one_follows_the_router_at_once(net, monkeypatch, tmp_path):
    _read_three(net, monkeypatch, tmp_path)
    net.otbrs[1].devices = [_dev(EXT_DELL, "threadBorderRouter", state="leader"), _dev(EXT_BENCH)]
    me.tick()
    assert len(me._nodes["list"]) == 2 and len(me._kept_nodes()) == 2 and not _collections(net)


def test_the_nodes_page_says_a_kept_list_is_not_a_fresh_read_in_both_languages():
    """_view marks each kept node stale; the page tells it once, above the list."""
    text = "The list from before the restart: the house has not read the nodes yet."
    ui = (Path(me.__file__).parent / "ui.js").read_text(encoding="utf-8")
    assert re.search(r"v\.nodes\.some\(n => n\.stale\) \? `<div class=\"bindcaption\">\$\{esc\(i18n\('" + re.escape(text), ui) and "stale + bar + table()" in ui
    assert json.loads((Path(me.__file__).parent / "i18n.json").read_text(encoding="utf-8"))["ru"][text]



# ---- each router's settings: what its installer is given, nothing left to the image ----
DELL_RADIO = "usb-Nordic_Semiconductor_ASA_Yashome_Thread_RCP_B96B1655B5A14C86-if00"
N150_RADIO = "usb-Nordic_Semiconductor_ASA_Yashome_Thread_RCP_DF8D4DA734744E81-if00"


def _agent_opts(tmp_path, radio, more, names=True):
    """entry.sh of a rendered install, run as "entry.sh opts" on a fake /etc: the two option files it writes.
    names: the fake agent's --help lists --vendor-name (a build without the names built in) or not (the image's)."""
    r = _render(tmp_path, radio=radio, baud="1000000", more=more)
    assert r.returncode == 0, r.stderr
    etc = tmp_path / "etc"
    (etc / "sysctl.d").mkdir(parents=True)
    (etc / "default").mkdir()
    (etc / "sysctl.d" / "60-otbr-accept-ra.conf").write_text("net/ipv6/conf/eth0/accept_ra = 2\n")
    agent = tmp_path / "otbr-agent"
    agent.write_text("#!/bin/sh\necho 'Usage: otbr-agent [-I interfaceName]'\n" + ("echo '     --vendor-name          Vendor Name.'\n" if names else "") + "exit 1\n")
    agent.chmod(0o755)
    run = subprocess.run(["bash", str(tmp_path / "opt" / "entry.sh"), "opts"], capture_output=True, text=True,
                         env={"PATH": "/usr/bin:/bin", "OTBR_ETC": str(etc), "INFRA_IF_NAME": "eth0", "OTBR_AGENT": str(agent)})
    assert run.returncode == 0, run.stderr
    return ((etc / "default" / "otbr-agent").read_text(), (etc / "default" / "otbr-web").read_text(),
            (etc / "sysctl.d" / "60-otbr-accept-ra.conf").read_text())


def test_entry_writes_the_dell_and_the_n150_agent_options_in_full(tmp_path):
    dell = tmp_path / "dell"
    dell.mkdir()
    agent, web, sysctl = _agent_opts(dell, DELL_RADIO, ("ethusb0", "", "", "OpenThread", "BorderRouter", "8081", "5"))
    assert agent == ('OTBR_AGENT_OPTS="-I wpan0 -B ethusb0 -d5 --rest-listen-address 127.0.0.1 --rest-listen-port 8081 --data-path /var/lib/thread'
                     ' --vendor-name OpenThread --model-name BorderRouter spinel+hdlc+uart:///dev/serial/by-id/' + DELL_RADIO +
                     '?uart-baudrate=1000000 trel://ethusb0"\n')
    assert web == 'OTBR_WEB_OPTS="-I wpan0 -d5 -a 127.0.0.1 -p 8089"\n' and sysctl == "net/ipv6/conf/ethusb0/accept_ra = 2\n"
    n150 = tmp_path / "n150"
    n150.mkdir()
    data = str(n150 / "opt" / "thread-2")                          # its own data dir below the base (the test's /opt/yashome-thread)
    agent, _, sysctl = _agent_opts(n150, N150_RADIO, ("enp2s0", "", data, "Yashome", "Bedroom-BR", "8082", "4"))
    assert agent == ('OTBR_AGENT_OPTS="-I wpan0 -B enp2s0 -d4 --rest-listen-address 127.0.0.1 --rest-listen-port 8082 --data-path /var/lib/thread'
                     ' --vendor-name Yashome --model-name Bedroom-BR spinel+hdlc+uart:///dev/serial/by-id/' + N150_RADIO +
                     '?uart-baudrate=1000000 trel://enp2s0"\n')
    assert sysctl == "net/ipv6/conf/enp2s0/accept_ra = 2\n"
    c = yaml.safe_load((n150 / "opt" / "compose.yml").read_text())["services"]["otbr"]
    assert f"{data}:/var/lib/thread" in c["volumes"] and c["environment"]["DEBUG_LEVEL"] == "4" and os.path.isdir(data)


def test_entry_keeps_every_step_of_the_image_entrypoint(tmp_path):
    assert _render(tmp_path).returncode == 0
    entry = (tmp_path / "opt" / "entry.sh").read_text()
    for step in ("export LD_LIBRARY_PATH=/usr/local/lib:$LD_LIBRARY_PATH", "trap shutdown TERM INT", "/app/script/server shutdown",
                 "sh /routes.sh loop &", "/app/script/server  ", "while [[ ! -f /var/log/syslog ]]", "tail -f /var/log/syslog &", "wait $!"):
        assert step in entry, step
    assert subprocess.run(["bash", "-n", str(tmp_path / "opt" / "entry.sh")]).returncode == 0


def test_the_role_refuses_a_bad_setting_and_a_changed_image_entrypoint(tmp_path):
    cases = [(("e th0",), "backbone: not an interface name"), (("", "x;y"), "TREL: not an interface name"),
             (("", "", "/"), "data dir: a folder below"), (("", "", "/etc"), "data dir: a folder below"),
             (("", "", "/opt/yashome-thread/../x"), "data dir: a folder below"), (("", "", "/var/lib/docker"), "data dir: a folder below"),
             (("", "", "/storage/.kodi"), "data dir: a folder below"), (("", "", "/storage/otbr"), "data dir: a folder below"),
             (("", "", "", "a b"), "vendor: 1-24"),
             (("", "", "", "x" * 25), "vendor: 1-24"), (("", "", "", "OpenThread", "a$b"), "model: 1-24"),
             (("", "", "", "OpenThread", "BorderRouter", "80"), "REST port: 1024-65535"),
             (("", "", "", "OpenThread", "BorderRouter", "8089"), "not 8089 (its web page)"),
             (("", "", "", "OpenThread", "BorderRouter", "8081", "9"), "log level: 0-7")]
    for i, (more, why) in enumerate(cases):
        d = tmp_path / str(i)
        d.mkdir()
        r = _render(d, more=more)
        assert r.returncode != 0 and why in r.stderr, (more, r.stderr)
        assert not (d / "opt" / "compose.yml").exists()
    d = tmp_path / "sha"
    d.mkdir()
    r = _render(d, FAKE_SHA="0" * 64)
    assert r.returncode != 0 and "the image entrypoint changed; re-check entry.sh" in r.stderr
    d = tmp_path / "pull"
    d.mkdir()
    r = _render(d, FAKE_SHA="Error response from daemon: pull access denied")       # no network: no sha at all
    assert r.returncode != 0 and "could not read the image (pull failed?)" in r.stderr and "pull access denied" in r.stderr
    assert "entrypoint changed" not in r.stderr


def test_the_role_refuses_a_data_dir_whose_link_leads_out_of_its_base(tmp_path):
    (tmp_path / "opt").mkdir()
    (tmp_path / "outside").mkdir()
    (tmp_path / "opt" / "esc").symlink_to(tmp_path / "outside")
    for data in (tmp_path / "opt" / "esc", tmp_path / "opt" / "esc" / "x"):
        r = _render(tmp_path, more=("", "", str(data)))
        assert r.returncode != 0 and "data dir: a folder below" in r.stderr, r.stderr
    assert list((tmp_path / "outside").iterdir()) == [] and not (tmp_path / "opt" / "compose.yml").exists()


def _settings(monkeypatch, raw):
    monkeypatch.setattr(core, "cfg_section", lambda name, default=None: raw if name == "thread" else default)
    keep = json.loads(json.dumps(me._cfg))
    me._load_cfg()
    got = json.loads(json.dumps(me._cfg))
    me._cfg.clear()
    me._cfg.update(keep)
    return got


def test_router_settings_are_checked_and_a_bad_one_falls_back_to_its_default(monkeypatch):
    got = _settings(monkeypatch, {"routers": {"dell": {"backbone": "ethusb0", "vendor": "a b", "rest_port": 80, "debug": 5, "nat64": "yes",
                                                       "data_path": "/a/../b", "leader_weight": 200, "txpower": 8, "x": 1},
                                              "n150": "not a dict"}})
    assert got["routers"] == {"dell": {"backbone": "ethusb0", "leader_weight": 200, "txpower": 8}}    # defaults are not stored


def test_install_args_and_leader_weight_by_role(net):
    net.patch("/api/thread", headers=HOUSE, json={"main": "dell"})
    assert me.install_args("dell") == {"backbone": "", "trel": "", "data": "", "vendor_name": "OpenThread", "model_name": "BorderRouter",
                                       "restport": "8081", "debug": "5", "txpower": "20"}
    assert me.router_settings("dell")["leader_weight"] == 255 and me.router_settings("bedroom")["leader_weight"] == 64
    r = net.patch("/api/thread", headers=HOUSE, json={"routers": {"bedroom": {"leader_weight": 10, "data_path": "/var/lib/yashome-thread-2", "debug": 4}}})
    assert r.status_code == 200 and me.router_settings("bedroom")["leader_weight"] == 10
    me.tick()
    assert [b["weight"] for p, b in net.calls if p == "/v1/hosts/thread" and b["cmd"] == "leaderweight" and b["host"] == "192.0.2.33"][-1] == 10
    assert me.install_args("bedroom")["data"] == "/var/lib/yashome-thread-2" and me.install_args("bedroom")["debug"] == "4"
    net.patch("/api/thread", headers=HOUSE, json={"routers": {"bedroom": {"leader_weight": None, "data_path": None}}})
    assert me.router_settings("bedroom")["leader_weight"] == 64 and me._cfg["routers"]["bedroom"] == {"debug": 4}
    for bad in ({"bedroom": {"vendor": "a;b"}}, {"bedroom": {"rest_port": 22}}, {"bedroom": {"nope": 1}}, {"nobody": {"debug": 3}},
                {"bedroom": {"backbone": "x" * 16}}, {"bedroom": {"data_path": "rel"}}, {"bedroom": {"data_path": "/"}},
                {"bedroom": {"data_path": "/etc"}}, {"bedroom": {"data_path": "/opt/yashome-thread/../x"}},
                {"bedroom": {"data_path": "/opt/yashome-thread"}}, {"bedroom": {"rest_port": 8089}},
                *({"bedroom": {"data_path": p}} for p in ("/var/lib/docker", "/var/lib/dpkg", "/storage/.kodi", "/storage/.config", "/storage/otbr"))):
        assert net.patch("/api/thread", headers=HOUSE, json={"routers": bad}).status_code == 400, bad
    assert net.patch("/api/thread", json={"routers": {"bedroom": {"debug": 3}}}).status_code in (401, 403)


def test_the_tunnel_follows_the_installed_rest_port_not_the_wanted_one(net):
    net.patch("/api/thread", headers=HOUSE, json={"routers": {"bedroom": {"rest_port": 8082}}})
    me.tick()
    posts = lambda: {b["role"]: b.get("rport") for p, b in net.calls if p == "/v1/tunnels" and b}
    assert posts() == {"thread1": 8081, "thread2": 8081}                  # wanted 8082, not installed yet: the old port
    assert me.router_settings("bedroom")["rest_port"] == 8082 and me.router_settings("bedroom")["installed"] == {}
    net.status["192.0.2.33"].update(installed_restport="8082", installed_backbone="enp2s0", installed_data="/opt/yashome-thread/data")
    me._routers["bedroom"]["status_ts"] = 0                                 # the next check asks its status again
    me.tick()
    assert posts() == {"thread1": 8081, "thread2": 8082}                  # its status told the new port: the tunnel follows
    assert me.router_settings("bedroom")["installed"] == {"rest_port": 8082, "backbone": "enp2s0", "data_path": "/opt/yashome-thread/data"}
    net.status["192.0.2.33"].update(installed_radio="usb-Nordic_RCP_0011-if00", installed_baud="1000000")
    me._routers["bedroom"]["status_ts"] = 0
    me.tick()
    bed = next(r for r in net.get("/api/thread", headers=HOUSE).json()["routers"] if r["id"] == "bedroom")
    assert bed["settings"]["rest_port"] == 8082 and bed["settings"]["leader_weight"] == 64
    assert bed["settings"]["installed"]["radio"] == "usb-Nordic_RCP_0011-if00" and bed["settings"]["installed"]["baud"] == 1000000


def test_a_computer_taken_off_the_list_takes_its_router_settings(monkeypatch, tmp_path):
    pcs = sys.modules["yashome_plugins.computers"]
    monkeypatch.setattr(core, "_helper", lambda method, path, body=None, timeout=15: {})
    monkeypatch.setattr(core, "save_settings", lambda: None)
    monkeypatch.setattr(pcs, "DATA", tmp_path / "computers.json")
    monkeypatch.setattr(pcs, "_computers", {"bedroom": {"name": "Bedroom", "host": "192.0.2.33", "user": "tester"},
                                            "dell": {"name": "Dell", "host": "192.0.2.10", "user": "tester"}})
    monkeypatch.setattr(me, "_cfg", {**json.loads(json.dumps(me.DEFAULTS)), "routers": {"bedroom": {"debug": 4}, "dell": {"debug": 3}}})
    assert TestClient(core.app).delete("/api/computers/bedroom", headers=HOUSE).status_code == 200
    assert me._cfg["routers"] == {"dell": {"debug": 3}}


def test_the_helper_passes_the_installed_settings_of_a_status_checked(monkeypatch, tmp_path):
    import types
    h = _helper()
    cfg = types.SimpleNamespace(dir=str(tmp_path), house=None, ssh_dir=None, git_ssh="")
    (tmp_path / ".helper").mkdir()
    (tmp_path / ".helper" / "hosts_known_hosts").write_text("")
    text = ("running=true\ninstalled_restport=8082\ninstalled_data=/opt/yashome-thread/data\ninstalled_vendor=OpenThread\n"
            "installed_radio=usb-Nordic_RCP_0011-if00\ninstalled_baud=1000000\ninstalled_radio=../x\ninstalled_baud=9600\n"
            "installed_backbone=ethusb0\ninstalled_restport_x=1\ninstalled_data=/etc\ninstalled_vendor=a b\ninstalled_debug=9\n")
    monkeypatch.setattr(h, "run", lambda cmd, cfg, timeout=10, input=None: subprocess.CompletedProcess(cmd, 0, text, ""))
    _, out = h.post_hosts_thread(cfg, {"host": "192.0.2.10", "user": "tester", "cmd": "status"})
    assert out["out"] == {"running": "true", "installed_restport": "8082", "installed_data": "/opt/yashome-thread/data",
                          "installed_vendor": "OpenThread", "installed_backbone": "ethusb0", "installed_radio": "usb-Nordic_RCP_0011-if00",
                          "installed_baud": "1000000"}


def test_the_status_tells_the_settings_its_entry_carries(tmp_path):
    assert _render(tmp_path, more=("eno1", "", "", "Yashome", "BR-1", "8082", "4")).returncode == 0
    ctl = (tmp_path / "opt" / "ctl.sh").read_text()
    awk = ctl[ctl.index("awk -F= '/^INSTALLED_"):].splitlines()[0]
    r = subprocess.run(["sh", "-c", awk.replace("entry.sh", str(tmp_path / "opt" / "entry.sh"))], capture_output=True, text=True)
    assert r.stdout.splitlines() == ["installed_backbone=eno1", "installed_trel=eno1", f"installed_data={tmp_path / 'opt' / 'data'}",
                                     "installed_restport=8082", "installed_debug=4",
                                     "installed_radio=usb-Itead_Sonoff_Zigbee_3.0_USB_Dongle_Plus_V2_0011-if00-port0", "installed_baud=460800"]


def test_the_helper_tunnel_takes_a_far_port_only_for_a_thread_router(tmp_path):
    h = _helper()
    assert h.rport_arg("thread3", 8082) == 8082 and h.rport_arg("thread3", None) is None
    for role, v in (("build", 8082), ("thread1", 80), ("thread1", 70000), ("thread1", "8082"), ("thread1", True), ("thread1", 8089)):
        with pytest.raises(h.HttpError):
            h.rport_arg(role, v)
    cmd = h._tunnel_cmd(type("C", (), {"dir": str(tmp_path)})(), {"host": "192.0.2.10", "user": "tester"}, 8181, 8082)
    assert "0.0.0.0:8181:127.0.0.1:8082" in cmd


# ---- a native router (no docker: LibreELEC), rendered with stub commands ----
NATIVE_STUBS = {"ip": "echo 'default via 192.0.2.1 dev eth0'", "systemctl": 'echo "systemctl $*" >> "$LOG"', "uname": "echo 7.3.0-rc5",
                "curl": "exit 0", "sleep": "exit 0"}
NATIVE_RADIO = "usb-Nordic_Semiconductor_ASA_Yashome_Thread_RCP_FB02C372B7277259-if00"


def _render_native(tmp_path, data="", agent=b"agent", restport="8081", txpower=""):
    """thread-install.sh with native=1 in a fake /storage: the pinned shas are those of the fake binaries."""
    import hashlib
    bin_ = tmp_path / "bin"
    bin_.mkdir(parents=True, exist_ok=True)
    for name, body in NATIVE_STUBS.items():
        (bin_ / name).write_text("#!/bin/sh\n" + body + "\n")
        (bin_ / name).chmod(0o755)
    st = tmp_path / "storage"
    (st / "otbr" / "bin").mkdir(parents=True, exist_ok=True)
    (st / "otbr" / "bin" / "otbr-agent").write_bytes(agent)
    (st / "otbr" / "bin" / "ot-ctl").write_bytes(b"ot-ctl")
    byid = tmp_path / "by-id"
    byid.mkdir(exist_ok=True)
    (byid / NATIVE_RADIO).touch()
    text = (REPO / "helper" / "roles" / "thread-install.sh").read_text()
    sha = lambda b: hashlib.sha256(b).hexdigest()
    text = re.sub(r"AGENT_SHA=[0-9a-f]{64}", "AGENT_SHA=" + sha(b"agent"), text)
    text = re.sub(r"OTCTL_SHA=[0-9a-f]{64}", "OTCTL_SHA=" + sha(b"ot-ctl"), text)
    text = text.replace("/storage", str(st)).replace('"/dev/serial/by-id/$RADIO" ]', f'"{byid}/$RADIO" ]')
    script = tmp_path / "install.sh"
    args = (NATIVE_RADIO, "1000000", "", "", data, "OpenThread", "BorderRouter", restport, "5", "1", txpower)
    script.write_text("set -- " + " ".join(f"'{a}'" for a in args) + "\n" + text)
    return subprocess.run(["sh", str(script)], capture_output=True, text=True,
                          env={"PATH": f"{bin_}:/usr/bin:/bin", "LOG": str(tmp_path / "log")})


def test_a_native_router_gets_its_systemd_unit_with_every_flag_and_no_docker(tmp_path):
    r = _render_native(tmp_path)
    assert r.returncode == 0, r.stderr
    n = tmp_path / "storage" / "otbr"
    unit = (n / "otbr.service").read_text()
    assert ("ExecStartPre=/bin/sh -c 'echo 2 > /proc/sys/net/ipv6/conf/eth0/accept_ra && echo 1 > /proc/sys/net/ipv6/conf/all/forwarding'"
            in unit.splitlines())
    assert (f"ExecStart={n}/bin/otbr-agent -I wpan0 -B eth0 -d 5 --data-path {n}/data --rest-listen-address 127.0.0.1 --rest-listen-port 8081"
            f" --vendor-name OpenThread --model-name BorderRouter spinel+hdlc+uart:///dev/serial/by-id/{NATIVE_RADIO}?uart-baudrate=1000000"
            " trel://eth0") in unit.splitlines()
    assert "ExecStartPost" not in unit and "Restart=always" in unit and "WantedBy=multi-user.target" in unit
    assert (tmp_path / "storage" / ".config" / "system.d" / "otbr.service").read_text() == unit
    assert (n / "installed.env").read_text().splitlines() == [
        "INSTALLED_BACKBONE=eth0", "INSTALLED_TREL=eth0", f"INSTALLED_DATA={n}/data", "INSTALLED_VENDOR=OpenThread",
        "INSTALLED_MODEL=BorderRouter", "INSTALLED_RESTPORT=8081", "INSTALLED_DEBUG=5", "INSTALLED_KERNEL=7.3.0-rc5", f"INSTALLED_RADIO={NATIVE_RADIO}",
        "INSTALLED_BAUD=1000000"]
    assert (tmp_path / "log").read_text().splitlines() == ["systemctl daemon-reload", "systemctl enable otbr.service", "systemctl restart otbr.service",
                                                         "systemctl is-active otbr"]
    assert os.access(n / "ctl.sh", os.X_OK) and subprocess.run(["sh", "-n", str(n / "ctl.sh")]).returncode == 0
    assert not (tmp_path / "opt").exists() and "docker" not in r.stdout + r.stderr


def test_a_native_router_refuses_changed_binaries_and_data_outside_its_base(tmp_path):
    r = _render_native(tmp_path / "a", agent=b"another build")
    assert r.returncode != 0 and "binaries missing/changed" in r.stderr and not (tmp_path / "a" / "storage" / "otbr" / "otbr.service").exists()
    (tmp_path / "b").mkdir()
    r = _render_native(tmp_path / "b", data="/opt/yashome-thread/data")
    assert r.returncode != 0 and "a native router keeps it below" in r.stderr


SRP_ONE = "thread-node-a.default.service.arpa.\n    deleted: false\n    addresses: [fd00:db8:1:1::3]\nDone\n"


def _native_ctl(tmp_path, ot_body):
    assert _render_native(tmp_path).returncode == 0
    b = tmp_path / "cbin"
    b.mkdir()
    for name, body in {"systemctl": "echo active", "pidof": "exit 0", "uname": "echo 7.3.0-rc5", "logger": "exit 0"}.items():
        (b / name).write_text("#!/bin/sh\n" + body + "\n")
        (b / name).chmod(0o755)
    otctl = tmp_path / "storage" / "otbr" / "bin" / "ot-ctl"
    otctl.write_text("#!/bin/sh\n" + ot_body + "\n")
    otctl.chmod(0o755)
    return tmp_path / "storage" / "otbr" / "ctl.sh", {"PATH": f"{b}:/usr/bin:/bin", "SRP": str(tmp_path / "srp")}


def test_the_native_ctl_answers_status_like_the_docker_one(tmp_path):
    (tmp_path / "srp").write_text(SRP_ONE)
    ctl, env = _native_ctl(tmp_path, 'case "$*" in\n"srp server host") cat "$SRP" ;;\n"trel peers") echo "| 0 | x |" ;;\n'
                                     'txpower) echo "20 dBm" ;;\nleaderweight) printf "64\\r\\nDone\\r\\n" ;;\n'
                                     '"vendor name") printf "OpenThread\\r\\nDone\\r\\n" ;;\n"vendor model") printf "BorderRouter\\r\\nDone\\r\\n" ;;\n'
                                     '*) printf "router\\r\\nDone\\r\\n" ;;\nesac')
    r = subprocess.run(["sh", str(ctl), "status"], capture_output=True, text=True, env=env, timeout=30)
    n = tmp_path / "storage" / "otbr"
    assert r.returncode == 0 and r.stdout.splitlines() == [
        "routes_fixed=0", "native=1", "running=true", "radio=no", "agent=up", "state=router", "leaderweight=64", "txpower=20", "nat64=off", "trel_peers=1",
        "kernel=7.3.0-rc5", "installed_backbone=eth0", "installed_trel=eth0", f"installed_data={n}/data",
        "installed_restport=8081", "installed_debug=5", "installed_kernel=7.3.0-rc5",
        f"installed_radio={NATIVE_RADIO}", "installed_baud=1000000", "installed_vendor=OpenThread", "installed_model=BorderRouter",
        "installed_names=own", "srp=thread-node-a fd00:db8:1:1::3"]
    assert subprocess.run(["sh", str(ctl), "unforward"], env=env).returncode == 0


def _still_running(mark: bytes) -> list:
    """The processes with this mark in their environment: only this run's, whatever else runs on the machine."""
    left = []
    for p in Path("/proc").glob("[0-9]*"):
        try:
            if mark in (p / "environ").read_bytes():
                left.append((p.name, (p / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")))
        except OSError:                                               # it ended meanwhile
            pass
    return left


def test_the_native_ctl_watchdog_ends_a_hung_ot_ctl_and_leaves_no_sleeper(tmp_path):
    import time
    mark = uuid.uuid4().hex
    ctl, env = _native_ctl(tmp_path, 'case "$*" in\nstate) exec sleep 31.7 ;;\n*) printf "x\\r\\nDone\\r\\n" ;;\nesac')
    t0 = time.monotonic()
    r = subprocess.run(["sh", str(ctl), "status"], capture_output=True, text=True, env={**env, "OT_LIMIT": "1", "TEST_RUN": mark}, timeout=60)
    assert r.returncode == 0 and "state=" in r.stdout.splitlines() and time.monotonic() - t0 < 20
    time.sleep(0.3)
    left = _still_running(f"TEST_RUN={mark}".encode())
    assert left == [], left                                           # neither the hung ot-ctl nor a poll sleeper outlives the status


def test_a_native_router_s_nat64_is_off_and_fixed_and_a_new_kernel_is_a_note(net):
    net.otbrs[1].dataset, net.otbrs[1].state = NET_A, "leader"
    net.otbrs[2].dataset, net.otbrs[2].state = NET_A, "router"
    me.tick()
    with me._lock:
        for r in me._routers.values():
            r["status"] = {**(r.get("status") or {}), "native": "1", "kernel": "7.4.0"}
            r["installed"] = {**(r.get("installed") or {}), "kernel": "7.3.0-rc5"}
        cid = next(iter(me._routers))
    s = me.router_settings(cid)
    assert s["native"] is True and s["nat64"] is False and s["fixed"] == {"nat64": me.NATIVE_NO_NAT64}
    rows = [x for x in me._health() if x["id"].startswith("thread:") and x["id"] != "thread:leader"]
    assert any("its system was updated" in json.dumps(x) for x in rows), rows


def test_a_native_reinstall_keeps_its_radio_and_baud_among_several_serials(monkeypatch, tmp_path):
    import types
    ctl, env = _native_ctl(tmp_path, 'printf "router\\r\\nDone\\r\\n"')
    st = subprocess.run(["sh", str(ctl), "status"], capture_output=True, text=True, env=env, timeout=30).stdout
    h = _helper()
    cfg = types.SimpleNamespace(dir=str(tmp_path), house=None, ssh_dir=None, git_ssh="")
    (tmp_path / ".helper").mkdir()
    (tmp_path / ".helper" / "hosts_known_hosts").write_text("")
    monkeypatch.setattr(h, "run", lambda cmd, cfg, timeout=10, input=None: subprocess.CompletedProcess(cmd, 0, st, ""))
    out = h.post_hosts_thread(cfg, {"host": "192.0.2.207", "user": "root", "cmd": "status"})[1]["out"]
    inst = me._installed(out)
    assert (inst["radio"], inst["baud"], out["native"]) == (NATIVE_RADIO, 1000000, "1")
    pcs = sys.modules["yashome_plugins.computers"]
    sent = []
    serials = ["usb-1a86_USB2.0-Ser_-if00-port0", "usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge-if00-port0", NATIVE_RADIO]

    def helper(method, path, body=None, timeout=15):
        sent.append((path, body))
        return {"run": {"state": "running"}} if path == "/v1/hosts/run" else {"runs": {}} if path == "/v1/hosts/runs" else {}
    monkeypatch.setattr(core, "_helper", helper)
    monkeypatch.setattr(pcs, "DATA", tmp_path / "computers.json")
    monkeypatch.setattr(pcs, "_computers", {"mbox": {"name": "MBOX", "host": "192.0.2.207", "user": "root"}})
    monkeypatch.setattr(pcs, "_status", {"mbox": {"ok": True, "roles": ["thread"], "serials": serials, "thread_native": True}})
    c = TestClient(core.app)
    assert c.post("/api/computers/mbox/roles/thread", headers=HOUSE, json={"action": "install"}).status_code == 409   # two radios
    r = c.post("/api/computers/mbox/roles/thread", headers=HOUSE, json={"action": "install", "radio": inst["radio"], "baud": inst["baud"]})
    a = sent[-1][1]["args"]
    assert r.status_code == 200 and (a["radio"], a["baud"], a["native"]) == (NATIVE_RADIO, "1000000", "1")


def test_entry_gives_vendor_and_model_only_to_an_agent_that_takes_them(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    more = ("ethusb0", "", "", "OpenThread", "BorderRouter", "8081", "5")
    head = 'OTBR_AGENT_OPTS="-I wpan0 -B ethusb0 -d5 --rest-listen-address 127.0.0.1 --rest-listen-port 8081 --data-path /var/lib/thread'
    tail = " spinel+hdlc+uart:///dev/serial/by-id/" + DELL_RADIO + '?uart-baudrate=1000000 trel://ethusb0"\n'
    assert _agent_opts(tmp_path / "a", DELL_RADIO, more, names=True)[0] == head + " --vendor-name OpenThread --model-name BorderRouter" + tail
    assert _agent_opts(tmp_path / "b", DELL_RADIO, more, names=False)[0] == head + tail          # the image's agent: built in


def _tx_opts(tmp_path, tx):
    return _agent_opts(tmp_path, DELL_RADIO, ("ethusb0", "", "", "OpenThread", "BorderRouter", "8081", "5", "", tx), names=False)[0]


@pytest.mark.parametrize("tx", ["20", "0", "-5"])
def test_the_radio_url_starts_the_radio_at_its_tx_power(tmp_path, tx):
    assert f"?uart-baudrate=1000000&tx-power={tx} trel://ethusb0\"\n" in _tx_opts(tmp_path, tx)
    assert subprocess.run(["sed", "-n", r"s|.*/dev/serial/by-id/\([^?]*\)?.*|\1|p", str(tmp_path / "opt" / "entry.sh")],
                          capture_output=True, text=True).stdout.splitlines()[0] == DELL_RADIO      # ctl.sh's radio= still finds it


@pytest.mark.parametrize("tx", ["20", ""])
def test_entry_txfall_starts_the_agent_without_the_tx_power(tmp_path, tx):
    """ctl.sh txfall runs "entry.sh txfall" in the container: the options without the tx-power, the file that says so,
    the agent started again. With no tx-power asked it refuses."""
    before = _tx_opts(tmp_path, tx)
    ub, log, mark = tmp_path / "ub", tmp_path / "txlog", tmp_path / "tx-fallback"
    ub.mkdir()
    (ub / "service").write_text(f'#!/bin/sh\necho "service $*" >> {log}\n')
    (ub / "service").chmod(0o755)
    r = subprocess.run(["bash", str(tmp_path / "opt" / "entry.sh"), "txfall"], capture_output=True, text=True,
                       env={"PATH": f"{ub}:/usr/bin:/bin", "OTBR_ETC": str(tmp_path / "etc"), "TXFALL_FILE": str(mark),
                            "OTBR_AGENT": str(tmp_path / "otbr-agent")})
    after = (tmp_path / "etc" / "default" / "otbr-agent").read_text()
    if tx:
        assert r.returncode == 0 and mark.read_text() == "20\n" and after == before.replace("&tx-power=20", "")
        assert log.read_text() == "service otbr-agent restart\n"
    else:
        assert r.returncode == 1 and not mark.exists() and after == before and not log.exists()


def test_the_start_of_the_container_takes_a_stale_fallback_away_before_the_agent_starts(tmp_path):
    """entry.sh's own start path, run: a fallback file from the last start (left over) is gone before /app/script/server
    starts the agent, and the options carry the tx-power again."""
    _tx_opts(tmp_path, "20")
    mark, seen, syslog = tmp_path / "tx-fallback", tmp_path / "seen", tmp_path / "syslog"
    mark.write_text("20\n")
    syslog.write_text("")
    for n, body in {"routes.sh": "exit 0", "server": f'[ -e {mark} ] && echo stale > {seen} || echo clear > {seen}'}.items():
        (tmp_path / n).write_text("#!/bin/sh\n" + body + "\n")
        (tmp_path / n).chmod(0o755)
    e = (tmp_path / "opt" / "entry.sh").read_text()
    for a, b in (("sh /routes.sh loop &", f"sh {tmp_path / 'routes.sh'} &"), ("/app/script/server", str(tmp_path / "server")),
                 ("/var/log/syslog", str(syslog)), ("tail -f", "tail -n 0")):
        assert a in e
        e = e.replace(a, b)
    (tmp_path / "start.sh").write_text(e)
    r = subprocess.run(["bash", str(tmp_path / "start.sh")], capture_output=True, text=True, timeout=30,
                       env={"PATH": "/usr/bin:/bin", "OTBR_ETC": str(tmp_path / "etc"), "TXFALL_FILE": str(mark),
                            "OTBR_AGENT": str(tmp_path / "otbr-agent")})
    assert r.returncode == 0, r.stderr
    assert seen.read_text() == "clear\n" and not mark.exists()
    assert "&tx-power=20 " in (tmp_path / "etc" / "default" / "otbr-agent").read_text()


def test_each_start_of_the_container_tries_the_tx_power_again(tmp_path):
    _tx_opts(tmp_path, "20")
    entry = (tmp_path / "opt" / "entry.sh").read_text()
    main = entry[entry.index("sh /routes.sh loop &"):]
    assert main.index("fresh") < main.index("/app/script/server") and "txfall &" not in main          # cleared before the agent
    assert 'fresh() { rm -f "$TXFALL_FILE"; opts; }' in entry
    assert "tmpfs: [/run]" in (tmp_path / "opt" / "compose.yml").read_text()                         # and /run is new anyway


def test_a_refused_tx_power_gets_the_agent_started_without_it_not_a_restart(net, monkeypatch):
    """A restart would try the tx-power again and die again: the house asks for ctl.sh txfall, once per gap."""
    _two_up(net)
    net.otbrs[2].up = False
    net.status["192.0.2.33"].update(agent="down", radio="yes", txpower_refused="20")
    _tick()
    assert len(_asked(net, "txfall")) == 1 and _restarts(net) == [] and me._routers["bedroom"]["restart_why"] == me.TX_REFUSED
    me._routers["bedroom"]["status_ts"] = 0
    _tick()
    assert len(_asked(net, "txfall")) == 1                                            # not again within the gap


def test_a_failed_txfall_is_no_restart_in_the_same_check(net, monkeypatch):
    helper = core._helper

    def failing(method, path, body=None, timeout=15):
        if path == "/v1/hosts/thread" and body["cmd"] == "txfall":
            net.calls.append((path, body))
            return {"rc": 1, "out": {}}
        return helper(method, path, body, timeout)
    monkeypatch.setattr(core, "_helper", failing)
    _two_up(net)
    net.otbrs[2].up = False
    net.status["192.0.2.33"].update(agent="down", radio="yes", txpower_refused="20")
    _tick()
    assert len(_asked(net, "txfall")) == 1 and _restarts(net) == [] and me._routers["bedroom"]["error"] == "txfall: ?"


def test_the_house_shows_a_refused_tx_power_and_stops_asking_for_it(net):
    net.status["192.0.2.33"].update(txpower="0", txpower_fallback="20")
    _two_up(net)
    for x in me._routers.values():
        x["status_ts"] = 0
    me.tick()
    assert _asked(net, "txpower") == []                                             # it would refuse it each check
    row = [x for x in me._health() if x["id"] == "thread:bedroom"]
    assert row[0]["state"] == "warn" and row[0]["detail"] == me.TX_REFUSED and row[0]["args"] == ["Bedroom", "20"]
    net.status["192.0.2.33"].pop("txpower_fallback")                                # a new start took it: asked again as usual
    for x in me._routers.values():
        x["status_ts"] = 0
    me.tick()
    assert [b["dbm"] for b in _asked(net, "txpower")] == [20]


def test_a_radio_url_without_a_tx_power_is_as_before(tmp_path):
    opts = _tx_opts(tmp_path, "")
    assert "?uart-baudrate=1000000 trel://ethusb0" in opts and "tx-power" not in opts


@pytest.mark.parametrize("tx", ["31", "-41", "100", "2;id", "x", "-"])
def test_the_role_refuses_a_bad_tx_power(tmp_path, tx):
    r = _render(tmp_path, more=("", "", "", "OpenThread", "BorderRouter", "8081", "5", "", tx))
    assert r.returncode != 0 and "TX power" in r.stderr


def test_the_native_unit_starts_the_radio_at_its_tx_power(tmp_path):
    assert _render_native(tmp_path, txpower="20").returncode == 0
    start = next(x for x in (tmp_path / "storage" / "otbr" / "otbr.service").read_text().splitlines() if x.startswith("ExecStart="))
    assert f"{NATIVE_RADIO}?uart-baudrate=1000000&tx-power=20 trel://eth0" in start


def test_both_agent_builds_list_tx_power_in_the_radio_url():
    assert "tx-power[=dbm]" in (REPO / "tests" / "plugins" / "data" / "otbr-agent-help-native.txt").read_text()
    text = (REPO / "helper" / "roles" / "thread-install.sh").read_text()
    image = re.search(r'^IMAGE="([^"]+)"', text, re.M).group(1)
    if not shutil.which("docker") or subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode != 0:
        pytest.skip("the pinned image is not here")
    r = subprocess.run(["docker", "run", "--rm", "--entrypoint", "/usr/sbin/otbr-agent", image, "--help"], capture_output=True, text=True, timeout=120)
    assert "tx-power[=dbm]" in r.stdout + r.stderr


def test_the_helper_takes_a_tx_power_install_argument_within_its_range():
    h = _helper()
    for good in ("", "0", "8", "20", "30", "-1", "-9", "-10", "-39", "-40"):
        assert h.ROLE_ARG_RE["txpower"].match(good), good
    for bad in ("31", "99", "-41", "-50", "100", "2;id", "+5", "- 5", "20\n "):
        assert not h.ROLE_ARG_RE["txpower"].match(bad), bad


def test_the_helper_runs_txpower_and_nat64_checked_and_passes_their_answers(monkeypatch, tmp_path):
    import types
    h = _helper()
    cfg = types.SimpleNamespace(dir=str(tmp_path), house=None, ssh_dir=None, git_ssh="")
    (tmp_path / ".helper").mkdir()
    (tmp_path / ".helper" / "hosts_known_hosts").write_text("")
    seen = []
    monkeypatch.setattr(h, "run", lambda cmd, cfg, timeout=10, input=None: seen.append(cmd) or
                        subprocess.CompletedProcess(cmd, 0, "txpower=-5\nnat64=off\ninstalled_names=image\ninstalled_names=x;y\n", ""))
    base = {"host": "192.0.2.10", "user": "tester"}
    _, out = h.post_hosts_thread(cfg, {**base, "cmd": "txpower", "dbm": -5})
    assert seen[-1][-1] == h.THREAD_CTL + h.priv('"$C" txpower -5', 30)
    assert out["out"] == {"txpower": "-5", "nat64": "off", "installed_names": "image"}
    h.post_hosts_thread(cfg, {**base, "cmd": "nat64", "on": True})
    assert seen[-1][-1] == h.THREAD_CTL + h.priv('"$C" nat64 on', 30)
    h.post_hosts_thread(cfg, {**base, "cmd": "nat64", "on": False})
    assert seen[-1][-1] == h.THREAD_CTL + h.priv('"$C" nat64 off', 30)
    n = len(seen)
    for bad in ({"cmd": "txpower"}, {"cmd": "txpower", "dbm": 31}, {"cmd": "txpower", "dbm": -41}, {"cmd": "txpower", "dbm": "8;id"},
                {"cmd": "txpower", "dbm": True}, {"cmd": "nat64"}, {"cmd": "nat64", "on": "on"}, {"cmd": "nat64", "on": 1}):
        with pytest.raises(h.HttpError):
            h.post_hosts_thread(cfg, {**base, **bad})
    assert len(seen) == n


# docker of a running router for ctl.sh: its ot-ctl keeps TX power and NAT64 in files, every call in $OT
FAKE_OT = """#!/bin/sh
echo "$*" >> "$OT"
case "$*" in
inspect*) echo "${FAKE_RUNNING:-true}" ;;
*"ot-ctl txpower") printf '%s dBm\\r\\nDone\\r\\n' "$(cat "$TXF")" ;;
*"ot-ctl txpower "*) [ -n "${FAKE_CAP:-}" ] && echo "$FAKE_CAP" > "$TXF" || echo "${*##* }" > "$TXF"; printf 'Done\\r\\n' ;;
*"ot-ctl nat64 state") [ -n "${FAKE_NO_NAT:-}" ] && exit 0; printf 'PrefixManager: %s\\r\\nTranslator: %s\\r\\nDone\\r\\n' "$(cat "$NATF")" "$(cat "$NATF")" ;;
*"ot-ctl nat64 enable") echo Active > "$NATF"; printf 'Done\\r\\n' ;;
*"ot-ctl nat64 disable") echo Disabled > "$NATF"; printf 'Done\\r\\n' ;;
*"cat /etc/default/otbr-agent") [ -n "${FAKE_OPTS:-}" ] && echo "$FAKE_OPTS" ;;
*) printf 'x\\r\\nDone\\r\\n' ;;
esac
exit 0
"""


def _docker_ctl(tmp_path, tx="0", nat="Active", **more):
    assert _render(tmp_path).returncode == 0
    b = tmp_path / "cbin"
    b.mkdir()
    (b / "docker").write_text(FAKE_OT)
    (b / "ip").write_text("#!/bin/sh\nexit 0\n")
    (b / "logger").write_text('#!/bin/sh\ncat >> "$OT.log"\n')
    for f in b.iterdir():
        f.chmod(0o755)
    (tmp_path / "tx").write_text(tx + "\n")
    (tmp_path / "nat").write_text(nat + "\n")
    env = {"PATH": f"{b}:/usr/bin:/bin", "OT": str(tmp_path / "ot"), "TXF": str(tmp_path / "tx"), "NATF": str(tmp_path / "nat"), **more}
    return lambda *a: subprocess.run(["sh", str(tmp_path / "opt" / "ctl.sh"), *a], capture_output=True, text=True, env=env, timeout=30)


def test_ctl_status_only_tells_tx_power_and_nat64_it_changes_nothing(tmp_path):
    ctl = _docker_ctl(tmp_path, tx="0", nat="Idle")
    out = ctl("status").stdout.splitlines()
    assert "txpower=0" in out and "nat64=on" in out                  # Idle: on, another router's prefix wins
    sent = (tmp_path / "ot").read_text()
    assert "ot-ctl txpower 20" not in sent and "nat64 enable" not in sent and "nat64 disable" not in sent


@pytest.mark.parametrize("tell, line", [({"nat": "Disabled"}, "nat64=off"), ({"nat": "NotRunning"}, "nat64=on"), ({"nat": "Active"}, "nat64=on"),
                                        ({"FAKE_NO_NAT": "1"}, "nat64=")])
def test_ctl_status_reads_the_translator_state(tmp_path, tell, line):
    assert line in _docker_ctl(tmp_path, **tell)("status").stdout.splitlines()


def test_ctl_txpower_sets_the_number_given_answers_what_the_radio_has_and_logs_a_change(tmp_path):
    ctl = _docker_ctl(tmp_path, tx="0")
    r = ctl("txpower", "8")
    assert r.returncode == 0 and r.stdout == "txpower=8\n" and "ot-ctl txpower 8" in (tmp_path / "ot").read_text()
    assert (tmp_path / "ot.log").read_text() == "tx power 0 -> 8 dBm\n"
    assert ctl("txpower", "-5").stdout == "txpower=-5\n"
    for bad in ("31", "-41", "x", "", "8;id", "123"):
        r = ctl("txpower", bad)
        assert r.returncode == 1 and r.stdout == "", bad
    assert (tmp_path / "tx").read_text() == "-5\n"


def test_ctl_txpower_answers_a_cap_and_an_unchanged_radio_logs_nothing(tmp_path):
    ctl = _docker_ctl(tmp_path, tx="19", FAKE_CAP="19")
    assert ctl("txpower", "20").stdout == "txpower=19\n" and not (tmp_path / "ot.log").exists()


def test_ctl_nat64_switches_it_and_answers_the_state(tmp_path):
    ctl = _docker_ctl(tmp_path)
    assert ctl("nat64", "off").stdout == "nat64=off\n" and "ot-ctl nat64 disable" in (tmp_path / "ot").read_text()
    assert ctl("nat64", "on").stdout == "nat64=on\n" and "ot-ctl nat64 enable" in (tmp_path / "ot").read_text()
    r = ctl("nat64", "maybe")
    assert r.returncode == 1 and r.stdout == ""


@pytest.mark.parametrize("opts, line", [('OTBR_AGENT_OPTS="-I wpan0 --data-path /var/lib/thread spinel+hdlc+uart:///dev/x"', ["installed_names=image"]),
                                        ('OTBR_AGENT_OPTS="-I wpan0 --vendor-name A --model-name B spinel+hdlc+uart:///dev/x"', ["installed_names=own"]),
                                        ("", [])])
def test_ctl_status_tells_whose_the_names_are_from_the_options_the_agent_got(tmp_path, opts, line):
    out = _docker_ctl(tmp_path, FAKE_OPTS=opts)("status").stdout.splitlines()
    assert [x for x in out if x.startswith("installed_names")] == line


def test_ctl_status_tells_the_radio_even_when_the_router_does_not_run(tmp_path):
    out = _docker_ctl(tmp_path, FAKE_RUNNING="false")("status").stdout.splitlines()
    assert out == ["routes_fixed=0", "running=false", "radio=no"]


def _native_full(tmp_path, tx="0"):
    (tmp_path / "tx").write_text(tx + "\n")
    ctl, env = _native_ctl(tmp_path, 'case "$*" in\ntxpower) printf "%s dBm\\r\\nDone\\r\\n" "$(cat "$TXF")" ;;\n'
                                     'txpower*) echo "$2" > "$TXF"; printf "Done\\r\\n" ;;\n*) printf "x\\r\\nDone\\r\\n" ;;\nesac')
    env["TXF"] = str(tmp_path / "tx")
    return ctl, env


def test_the_native_ctl_sets_the_tx_power_given_and_has_no_nat64(tmp_path):
    ctl, env = _native_full(tmp_path)
    run = lambda *a: subprocess.run(["sh", str(ctl), *a], capture_output=True, text=True, env=env, timeout=30)
    out = run("status").stdout.splitlines()
    assert "txpower=0" in out and "nat64=off" in out and "installed_names=own" in out
    assert (tmp_path / "tx").read_text() == "0\n"                    # status changes nothing
    assert run("txpower", "8").stdout == "txpower=8\n"
    assert run("txpower", "31").returncode == 1 and (tmp_path / "tx").read_text() == "8\n"
    assert run("nat64", "off").stdout == "nat64=off\n"
    r = run("nat64", "on")
    assert r.returncode == 1 and r.stdout == "" and "no NAT64" in r.stderr


def test_the_native_ctl_tells_the_radio_while_its_unit_keeps_failing(tmp_path):
    ctl, env = _native_full(tmp_path)
    b = Path(env["PATH"].split(":")[0])
    (b / "systemctl").write_text("#!/bin/sh\necho activating\nexit 3\n")
    r = subprocess.run(["sh", str(ctl), "status"], capture_output=True, text=True, env=env, timeout=30)
    assert r.stdout.splitlines() == ["routes_fixed=0", "native=1", "running=false", "radio=no"]


def _options(line):
    return [w for w in line.split() if w.startswith("-")]


def test_every_option_entry_sh_passes_is_one_the_pinned_image_s_agent_lists(tmp_path):
    if not shutil.which("docker"):
        pytest.skip("no docker here")
    text = (REPO / "helper" / "roles" / "thread-install.sh").read_text()
    image = re.search(r'^IMAGE="([^"]+)"', text, re.M).group(1)
    if subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode != 0:
        pytest.skip("the pinned image is not here")
    r = subprocess.run(["docker", "run", "--rm", "--entrypoint", "/usr/sbin/otbr-agent", image, "--help"], capture_output=True, text=True, timeout=120)
    help_ = r.stdout + r.stderr
    agent = tmp_path / "help"
    agent.mkdir()
    opts = _agent_opts(agent, DELL_RADIO, ("ethusb0", "", "", "OpenThread", "BorderRouter", "8081", "5"), names="--vendor-name" in help_)[0]
    for o in _options(opts.split('"')[1]):
        assert re.search(r"(^|[ ,])" + re.escape(o.rstrip("0123456789") if o.startswith("-d") else o) + r"\b", help_, re.M), o
    assert ("--vendor-name" in opts) == ("--vendor-name" in help_)


def test_every_option_of_the_native_unit_is_one_the_native_build_lists(tmp_path):
    """The help text of the pinned native build, captured on the box (tests/plugins/data/otbr-agent-help-native.txt)."""
    assert _render_native(tmp_path).returncode == 0
    help_ = (REPO / "tests" / "plugins" / "data" / "otbr-agent-help-native.txt").read_text()
    unit = (tmp_path / "storage" / "otbr" / "otbr.service").read_text()
    start = next(x for x in unit.splitlines() if x.startswith("ExecStart="))
    for o in _options(start):
        assert re.search(r"(^|[ ,])" + re.escape(o) + r"\b", help_, re.M), o


def test_a_reinstall_recreates_the_container_only_when_what_it_reads_changed(tmp_path):
    """A running container keeps its old entry.sh and agent options: a reinstall that changed one is --force-recreate."""
    ups = lambda: [x for x in (tmp_path / "log").read_text().splitlines() if x.startswith("compose compose up")]
    assert _render(tmp_path).returncode == 0                         # the first install: every file is new
    assert ups() == ["compose compose up -d --force-recreate --remove-orphans"]
    assert _render(tmp_path).returncode == 0                         # the same settings again: the container stays
    assert ups()[-1] == "compose compose up -d --remove-orphans"
    assert _render(tmp_path, more=("", "", "", "OpenThread", "BorderRouter", "8082")).returncode == 0     # its REST port
    assert ups()[-1] == "compose compose up -d --force-recreate --remove-orphans" and len(ups()) == 3


def test_a_recreate_that_failed_is_tried_again_by_the_next_install(tmp_path):
    """The files are rewritten before the up: the next install finds nothing new in them, yet the container is still the old one."""
    ups = lambda: [x for x in (tmp_path / "log").read_text().splitlines() if x.startswith("compose compose up")]
    port = ("", "", "", "OpenThread", "BorderRouter", "8082")
    assert _render(tmp_path).returncode == 0
    r = _render(tmp_path, more=port, FAKE_UP_FAIL="1")
    assert r.returncode != 0 and "not running" in r.stderr and ups()[-1] == "compose compose up -d --force-recreate --remove-orphans"
    assert _render(tmp_path, more=port).returncode == 0
    assert ups()[-1] == "compose compose up -d --force-recreate --remove-orphans" and len(ups()) == 3
    assert _render(tmp_path, more=port).returncode == 0              # that one worked: the container stays now
    assert ups()[-1] == "compose compose up -d --remove-orphans"


@pytest.mark.parametrize("edit, made_anew", [("# Thread border router of the house (plug-in thread, role", True),
                                             ("# The container's entrypoint", True), ("# routes.sh [loop]", True),
                                             ("# yashome: no inputs", True), ("# ctl.sh status | restart | leaderweight <0-255> | txpower <dBm> | nat64 on|off | joiner | pair <IPv6>: what", False)])
def test_each_file_the_container_reads_makes_it_anew_and_ctl_sh_on_the_host_does_not(tmp_path, edit, made_anew):
    assert _render(tmp_path).returncode == 0
    assert _render(tmp_path, edit=edit).returncode == 0
    assert (tmp_path / "log").read_text().splitlines()[-1] == f"compose compose up -d {'--force-recreate ' if made_anew else ''}--remove-orphans"


def test_a_main_router_that_is_a_child_is_in_the_network(net):
    row = _leader_row(net, "child", "leader")
    assert row["state"] == "ok" and row["args"] == ["Bedroom", "Dell"]


def test_a_child_in_another_partition_is_a_split(net):
    net.otbrs[2].partition = 2
    assert _leader_row(net, "leader", "child")["state"] == "ok"                       # one check apart: a merge or a start passes
    me.tick()                                                                         # SPLIT_CHECKS in a row: a split
    row = {r["id"]: r for r in me._health()}["thread:leader"]
    assert row["state"] == "warn" and "split" in row["detail"] and row["args"] == ["Dell", "Bedroom"]


def test_a_main_router_that_tells_no_partition_shows_no_split(net):
    net.otbrs[1].dataset, net.otbrs[1].state = NET_A, "leader"
    net.otbrs[2].dataset, net.otbrs[2].state, net.otbrs[2].partition = NET_A, "leader", 2
    me.tick()
    k = next(k for k, r in me._routers.items() if r["main"])
    me._routers[k]["node"] = {"state": "leader"}
    assert {r["id"]: r for r in me._health()}["thread:leader"]["state"] == "ok"


def test_every_router_apart_is_named():
    node = lambda p: {"state": "router", "leaderData": {"partitionId": p}}      # noqa: E731
    main = {"name": "Main", "node": node(1)}
    apart = lambda n, p, k: {"name": n, "node": node(p), "apart": k}      # noqa: E731  k: checks in a row apart (_count_apart)
    row = me._leader_row(main, [main, apart("A", 2, me.SPLIT_CHECKS), apart("B", 3, me.SPLIT_CHECKS + 1), apart("C", 4, 1)])
    assert row["state"] == "warn" and row["args"] == ["Main", "A, B"]


def test_a_main_router_that_leads_is_named_as_such(net):
    row = _leader_row(net, "leader", "router")
    assert row["detail"] == "the main border router {0}" and row["args"] == ["Dell"]


@pytest.mark.parametrize("key", ["debug", "rest_port", "leader_weight"])
def test_empty_is_only_for_the_tx_power(net, key):
    me.tick()
    assert net.patch("/api/thread", headers=HOUSE, json={"routers": {"bedroom": {key: ""}}}).status_code == 400


def test_a_yash_node_is_marked_and_its_card_made_after_the_read_is_matched_at_once(net, monkeypatch):
    """A paired yashGen node is hidden from HA discovery: the Nodes tab must not offer "Add to the house" for it. The view
    says it is one (fwdesc or pair knows it) and matches a card made after the node list was read."""
    node = {"ext": "0011223344550007", "eui": None, "name": "room-radar-0a0b0c", "role": "child", "border_router": False,
            "parent": None, "lq": None, "rssi": None, "links": [], "router": False, "device": None, "label": None}
    plain = dict(node, ext="0011223344550008", name="esp-plain")
    monkeypatch.setattr(me, "_nodes", {"list": [node, plain], "ts": time.time(), "asked": 0.0})
    monkeypatch.setattr(sys.modules["yashome_plugins.pair"], "paired", lambda n: n == "room-radar-0a0b0c")
    monkeypatch.setattr(sys.modules["yashome_plugins.fwdesc"], "known", lambda n: False)
    got = {n["name"]: n for n in net.get("/api/thread", headers=HOUSE).json()["nodes"]}
    assert got["room-radar-0a0b0c"]["yash"] is True and got["room-radar-0a0b0c"]["device"] is None
    assert got["esp-plain"]["yash"] is False
    monkeypatch.setitem(core.DEVICES, "room-radar-0a0b0c", {"id": "room-radar-0a0b0c", "transport": "mqtt", "controls": []})
    got = {n["name"]: n for n in net.get("/api/thread", headers=HOUSE).json()["nodes"]}
    assert got["room-radar-0a0b0c"]["device"] == "room-radar-0a0b0c" and got["esp-plain"]["device"] is None
    monkeypatch.setattr(sys.modules["yashome_plugins.pair"], "paired", lambda n: False)
    monkeypatch.setattr(sys.modules["yashome_plugins.fwdesc"], "known", lambda n: n == "esp-plain")      # a description alone counts too
    assert {n["name"]: n["yash"] for n in net.get("/api/thread", headers=HOUSE).json()["nodes"]} == {"room-radar-0a0b0c": False, "esp-plain": True}


_ENTRY_SHA = "40329c4ae07428ed20b1a70c9758868120104c8d9d27989379f8a6cfc72cf033"


def _entry_check(tmp_path, pull_rc, run_out, have=False):
    """Run the image entrypoint check of thread-install.sh with a fake docker (fixture output only)."""
    lines = (REPO / "helper" / "roles" / "thread-install.sh").read_text().splitlines()
    a = next((i for i, ln in enumerate(lines) if ln.startswith("docker image inspect")), None)
    assert a is not None, "thread-install.sh no longer has its docker image inspect line"
    b = next(i for i, ln in enumerate(lines) if ln.startswith('[ "$sha" = "$IMAGE_ENTRY_SHA"'))
    (tmp_path / "bin").mkdir()
    (tmp_path / "run.out").write_text(run_out)
    docker = tmp_path / "bin" / "docker"
    docker.write_text('#!/bin/sh\nif [ "$1" = image ]; then exit %d; fi\nif [ "$1" = pull ]; then echo "pull: $*" >> "%s"; exit %d; fi\ncat "%s"\n'
                      % (0 if have else 1, tmp_path / "pulls", pull_rc, tmp_path / "run.out"))
    docker.chmod(0o755)
    script = ('fail() { echo "thread: $*" >&2; exit 1; }\nIMAGE=img\nIMAGE_ENTRY_SHA=%s\n' % _ENTRY_SHA
              + "\n".join(lines[a:b + 1]) + "\necho accepted\n")
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                          env={"PATH": "%s:/usr/bin:/bin" % (tmp_path / "bin")})


def test_install_reads_the_entrypoint_sha_after_pull_lines(tmp_path):
    out = ("WARNING: daemon access\nDigest: sha256:4a64\nStatus: Downloaded newer image for img\n"
           "%s  /app/etc/docker/test/docker_entrypoint.sh\n" % _ENTRY_SHA)
    r = _entry_check(tmp_path, 0, out)
    assert r.returncode == 0 and "accepted" in r.stdout


def test_install_without_a_sha_says_it_could_not_read(tmp_path):
    r = _entry_check(tmp_path, 0, "Status: Downloaded newer image\nno such file\n")
    assert r.returncode == 1 and "could not read the image" in r.stderr


def test_install_with_another_sha_says_the_entrypoint_changed(tmp_path):
    r = _entry_check(tmp_path, 0, "Status: Downloaded\n%s  x\n" % ("a" * 64))
    assert r.returncode == 1 and "entrypoint changed" in r.stderr


def test_install_with_a_failed_pull_says_so(tmp_path):
    r = _entry_check(tmp_path, 1, "")
    assert r.returncode == 1 and "could not be pulled" in r.stderr


def test_install_does_not_pull_an_image_that_is_already_here(tmp_path):
    out = "%s  /app/etc/docker/test/docker_entrypoint.sh\n" % _ENTRY_SHA
    r = _entry_check(tmp_path, 1, out, have=True)       # a pull would fail: it must not be tried
    assert r.returncode == 0 and "accepted" in r.stdout and not (tmp_path / "pulls").exists()


def test_a_reflashed_node_refused_by_srp_is_found_on_the_routers_fresh_list_and_dead_addresses_do_not_hold_it(net, monkeypatch):
    """A node flashed again has a new SRP key: the SRP server refuses its old name (held by the old key), so only its OMR
    address finds it - read fresh from the main router, not from the house's copy of a minute ago. The probes go out at
    once: an old lease's dead address no longer holds the new node back by its whole timeout."""
    import types
    net.otbrs[1].dataset, net.otbrs[1].state = NET_A, "leader"
    me.tick()
    with me._lock:
        me._nodes["list"] = []                                               # the house's copy: not there yet
    net.otbrs[1].devices = [_dev("0011223344550007", omr="fd00:db8:1:1::7", role="child")]
    srp = ["air-old fd00:db8:1:1::5"]                                          # its old name, the old key's address
    made, probes, live, peak = [], [], [0], [0]
    lock = me.threading.Lock()
    real = core._helper

    def helper(method, path, body=None, timeout=15):
        if path == "/v1/hosts/thread" and body["cmd"] == "status":
            out = real(method, path, body, timeout)
            return {**out, "out": {**out["out"], "srp": srp if body["host"] == "192.0.2.10" else []}}
        if path == "/v1/hosts/thread" and body["cmd"] == "pair" and not body["form"]:
            with lock:
                probes.append(body["addr"])
                live[0] += 1
                peak[0] = max(peak[0], live[0])
            real_sleep(0.2)                                                     # a dead address takes its time
            with lock:
                live[0] -= 1
            if body["addr"].endswith("::7"):
                return {"rc": 0, "out": {"pair_status": 400, "pair_reply": {"node": "air-acba98"}}}
            return {"rc": 0, "out": {"pair_status": 0}}
        if path == "/v1/hosts/thread" and body["cmd"] == "pair":
            return {"rc": 0, "out": {"pair_status": 200, "pair_reply": {"ok": True, "node": "air-acba98", "hash": "0123456789ab"}}}
        return real(method, path, body, timeout)

    def pair_with(node, deliver, house_id="yashome", reads=(), kind="device", via="wifi"):
        made.append(node)
        deliver({"house_id": house_id, "mqtt_user": f"dev-{node}", "mqtt_password": "pw not real", "ota_password": "ota not real"})
        return {"ok": True, "node": node}
    pm = types.SimpleNamespace(NODE_RE=re.compile(r"[a-z][a-z0-9_-]{0,27}"), _taken=lambda n: "",
                               thread_form=lambda rec, host, port: {"mqtt_host": host}, pair_with=pair_with)
    real_sleep = me.time.sleep
    monkeypatch.setattr(core, "_helper", helper)
    monkeypatch.setitem(core.PROVIDED, "pair", pm)
    monkeypatch.setenv("BIND_ADDRESS", "192.0.2.10")
    monkeypatch.setattr(core, "_retained_values", lambda topics, timeout=3.0: {})
    assert net.post("/api/thread/pair", headers=HOUSE, json={}).status_code == 200
    with me._lock:
        me._pair["until"] = me.time.time() - me.AUTO_PAIR_AFTER_S + 0.3
    monkeypatch.setattr(me.time, "sleep", lambda s: None)
    net.auto_pair(me._pair["started"])
    assert made == ["air-acba98"] and "fd00:db8:1:1::7" in probes and peak[0] >= 2      # found, and asked beside the dead one


def test_a_node_paired_again_shows_once_under_its_name(net):
    """Its button held, a node rejoins with a new extended address under the same name; the router keeps the old entry
    until it expires: the list shows the one renewed last."""
    old = _dev("0011223344550008", omr="fd00:db8:1:1::8", hostname="air-acba98", updated="2026-11-23T16:38:00+00:00")
    new = _dev("0011223344550009", omr="fd00:db8:1:1::9", hostname="air-acba98", updated="2026-11-23T16:48:06+00:00")
    out = me.nodes_from({"data": [old, new]}, {"data": []})
    assert [(n["ext"], n["name"]) for n in out] == [("0011223344550009", "air-acba98")]


# ---- T-102: a radio there but silent (11.12: the nano on the WD19S hung, a restart found it still silent) ----
SILENT = "HandleRcpTimeout() at radio_spinel.cpp:2102: RadioSpinelNoResponse"
NO_INIT = "Init() at spinel_driver.cpp:87: Failure"


@pytest.mark.parametrize("agent,there,journal,said", [
    ("down", True, SILENT, True),
    ("down", True, NO_INIT, True),                                 # the restart after it: the radio still silent
    ("up", True, SILENT, False),                                   # the agent runs
    ("down", False, SILENT, False),                                # gone from USB: radio=no, the gone path
    ("down", True, DIED, False),                                   # a refused tx-power is no silent radio
    ("down", True, "something else", False),
])
def test_ctl_status_says_rcp_hung_when_the_agent_died_of_its_silent_radio(tmp_path, agent, there, journal, said):
    run, byid, port = _usb_world(tmp_path)
    (tmp_path / "ubin" / "docker").write_text("#!/bin/sh\ncase \"$*\" in *StartedAt*) echo 2026-12-11T10:26:20.1Z ;; *pgrep*) "
                                              + ("exit 0" if agent == "up" else "exit 1") + " ;; *) echo true ;; esac\n")
    seen = tmp_path / "since"
    (tmp_path / "ubin" / "journalctl").write_text(f'#!/bin/sh\necho "$*" > {seen}\necho "{journal}"\n')
    (tmp_path / "ubin" / "journalctl").chmod(0o755)
    if not there:
        (byid / NANO).unlink()
    out = run("status").stdout.splitlines()
    assert ("rcp_hung=1" in out) is said and f"radio={'yes' if there else 'no'}" in out
    if said:
        assert seen.read_text().startswith("-t otbr-agent --since 2026-12-11 ")                         # this start only


def test_ctl_kick_hung_cycles_the_hub_of_a_radio_that_is_there(tmp_path):
    run, byid, port = _usb_world(tmp_path)
    run("status")
    assert run("kick").stdout == "kick=present\n" and not (tmp_path / "sleeps").exists()      # no hung: as before
    r = run("kick hung", OFF="1", BACK="1")
    assert r.stdout == "kick=back\n" and (port / "disable").read_text() == "0\n"
    assert (tmp_path / "sleeps").read_text().splitlines()[0] == "sleep 5 disable=1"
    assert "silent: hub 3-2.3 off for 5 s" in (tmp_path / "journal").read_text()


def test_ctl_kick_hung_says_none_when_the_power_cycle_does_not_reach_the_radio(tmp_path):
    """Still there after 5 s off: the cycle does not cut it (no false back); the port is on again."""
    run, byid, port = _usb_world(tmp_path)
    run("status")
    assert run("kick hung").stdout == "kick=none\n" and (port / "disable").read_text() == "0\n"
    assert (tmp_path / "sleeps").read_text().splitlines() == ["sleep 5 disable=1"]


def test_ctl_kick_hung_leaves_a_radio_on_a_root_port_alone(tmp_path):
    run, byid, port = _usb_world(tmp_path, "3-3")
    run("status")
    assert run("kick hung").stdout == "kick=none\n" and not (tmp_path / "sleeps").exists()


def _silent(net):
    _two_up(net)
    net.otbrs[2].up = False
    net.status["192.0.2.33"].update(agent="down", radio="yes", rcp_hung="1")


def test_a_silent_radio_gets_a_restart_then_its_hub_cycled_then_a_restart_at_once(net):
    _silent(net)
    _tick()
    assert len(_asked(net, "restart")) == 1 and _asked(net, "kick") == []                  # a restart first
    net.kicks["192.0.2.33"] = "back"
    _tick()                                                                                # still silent after it
    k = _asked(net, "kick")
    assert len(k) == 1 and k[0]["hung"] is True and len(_asked(net, "restart")) == 1
    _tick()                                                                                # back: restarted at once
    assert len(_asked(net, "restart")) == 2 and len(_asked(net, "kick")) == 1
    assert me._routers["bedroom"]["restart_why"]
    net.otbrs[2].up = True
    net.status["192.0.2.33"].update(agent="up")
    net.status["192.0.2.33"].pop("rcp_hung")
    _tick()
    assert (me._routers["bedroom"]["kicks"], me._routers["bedroom"]["kicked"]) == (0, None)
    assert _asked(net, "kick", "192.0.2.10") == []


def test_a_silent_radio_once_gets_only_the_restart(net):
    _silent(net)
    _tick()
    net.otbrs[2].up = True
    net.status["192.0.2.33"].update(agent="up")
    net.status["192.0.2.33"].pop("rcp_hung")
    _tick()
    assert _asked(net, "kick") == [] and len(_asked(net, "restart")) == 1


def test_no_restart_while_the_hub_of_a_silent_radio_is_cycled(net):
    _silent(net)
    _tick()
    me._routers["bedroom"]["restarted"] -= me.RESTART_GAP_S                               # a restart would be due
    me.tick()                                                                              # the kick starts: no restart
    assert len(_asked(net, "kick")) == 1 and len(_asked(net, "restart")) == 1


def test_a_silent_radio_kicked_three_times_at_most_and_none_stops_it(net):
    _silent(net)
    _tick()
    for _ in range(5):
        _tick()
        me._routers["bedroom"]["kicked"] = (me._routers["bedroom"]["kicked"] or 0) - me.KICK_GAP_S
    assert len(_asked(net, "kick")) == me.KICK_MAX
    me._routers["bedroom"].update(kicks=0, kicked=None)
    net.kicks["192.0.2.33"] = "none"
    n = len(_asked(net, "kick"))
    for _ in range(3):
        _tick()
        me._routers["bedroom"]["kicked"] = (me._routers["bedroom"]["kicked"] or 0) - me.KICK_GAP_S
    assert len(_asked(net, "kick")) == n + 1                                               # none: not asked again
