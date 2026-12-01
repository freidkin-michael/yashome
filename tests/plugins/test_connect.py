"""connect: one Add / bind window opens every pairing window at once and closes them all; a code finds the waiting
tablet or ESP screen that shows it; a source that fails or is off does not stop the others; house token only."""
import os
import sys

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import app as core

me = sys.modules["yashome_plugins.connect"]
pn = sys.modules["yashome_plugins.panels"]
zb = sys.modules["yashome_plugins.zigbee"]
HOUSE = {"Authorization": "Bearer " + os.environ["DASHBOARD_TOKEN"]}


@pytest.fixture
def c(monkeypatch):
    for f in (pn.PAIR_DB, pn.PAIR_FLAG):
        f.unlink(missing_ok=True)
    monkeypatch.setattr(pn._esp, "_new", {})
    yield TestClient(core.app)
    for f in (pn.PAIR_DB, pn.PAIR_FLAG):
        f.unlink(missing_ok=True)


def test_start_opens_every_window_and_a_failing_source_is_named(c, monkeypatch):
    calls = []
    monkeypatch.setattr(me, "_owners", {})
    monkeypatch.setattr(me, "_ours", set())
    monkeypatch.setattr(zb, "pair_start", lambda: (_ for _ in ()).throw(HTTPException(503, "zigbee2mqtt is offline")))
    monkeypatch.setattr(zb, "pair_stop", lambda: calls.append("zb-stop"))
    monkeypatch.setitem(sys.modules["yashome_plugins.thread"]._checked, "ts", 1.0)   # the routers were read: no router is an error
    assert c.post("/api/connect/start").status_code in (401, 403)                 # the house token only
    assert c.post("/api/connect/start", headers=HOUSE, json={}).status_code == 400     # no window id: an older page
    r = c.post("/api/connect/start", headers=HOUSE, json={"window": "A"}).json()
    assert r["opened"] == ["tablet"] and r["started"] == ["tablet"]
    assert r["errors"] == {"zigbee": "zigbee2mqtt is offline", "thread": "the main Thread border router does not answer"}   # no router here
    assert pn._pair_load(pn.PAIR_FLAG, {})["until"] > 0                            # tablets are invited
    assert c.post("/api/connect/start", headers=HOUSE, json={"window": "A"}).json()["started"] == []     # renewed: not started again
    r = c.post("/api/connect/stop", headers=HOUSE, json={"window": "A"}).json()
    assert r["closed"] == ["tablet"] and calls == [] and pn._pair_load(pn.PAIR_FLAG, {})["until"] == 0


def test_a_way_stays_open_while_another_window_or_another_page_keeps_it(c, monkeypatch):
    calls = []
    monkeypatch.setattr(me, "_owners", {})
    monkeypatch.setattr(me, "_ours", set())
    monkeypatch.setitem(zb._pairing, "active", True)
    monkeypatch.setitem(zb._pairing, "until", 9e12)                                 # the Zigbee page opened pairing before
    monkeypatch.setattr(zb, "pair_start", lambda: calls.append("zb-start"))
    monkeypatch.setattr(zb, "pair_stop", lambda: calls.append("zb-stop"))
    assert c.post("/api/connect/start", headers=HOUSE, json={"window": "A"}).json()["started"] == ["tablet"]
    c.post("/api/connect/start", headers=HOUSE, json={"window": "B"})              # a second window
    assert c.post("/api/connect/stop", headers=HOUSE, json={"window": "A"}).json()["closed"] == []      # B still keeps the invite
    assert pn._pair_load(pn.PAIR_FLAG, {})["until"] > 0
    assert c.post("/api/connect/stop", headers=HOUSE, json={"window": "B"}).json()["closed"] == ["tablet"]
    assert "zb-stop" not in calls                                                  # Zigbee was the Zigbee page's: it stays open


def test_a_renewed_zigbee_window_keeps_the_devices_that_joined(monkeypatch):
    monkeypatch.setattr(zb, "ENABLED", True)
    monkeypatch.setattr(zb, "_bridge_online", True)
    sent = []

    class Cli:
        def publish(self, t, p):
            sent.append(t)
            return type("R", (), {"rc": 0})()

        def is_connected(self):
            return True
    monkeypatch.setattr(zb, "_cli", lambda: Cli())
    monkeypatch.setitem(zb._pairing, "active", False)
    zb.pair_start()
    zb._pairing_found["0x1"] = {"id": "0x1"}
    zb.pair_start()                                                                # renewed while open
    assert "0x1" in zb._pairing_found
    zb.pair_stop()
    zb.pair_start()                                                                # a new window
    assert "0x1" not in zb._pairing_found


def test_a_code_finds_the_tablet_or_the_screen_that_shows_it(c, monkeypatch):
    c.post("/api/panels/pairing", headers=HOUSE, json={"minutes": 5})
    assert c.post("/api/panels/register", json={"id": "tab9", "code": "482913", "name": "Kitchen", "model": "SM-T500"}).status_code == 200
    monkeypatch.setitem(pn._esp._new, "aa:bb:cc:dd:ee:ff", {"mac": "aa:bb:cc:dd:ee:ff", "hw": "panel7", "code": "771204", "ip": "192.0.2.9",
                                                            "seen": __import__("time").time()})
    m = c.post("/api/connect/code", headers=HOUSE, json={"code": "482913"}).json()["matches"]
    assert m == [{"kind": "tablet", "id": "tab9", "model": "SM-T500", "name": "Kitchen", "again": False, "panel": ""}]
    m = c.post("/api/connect/code", headers=HOUSE, json={"code": " 771204 "}).json()["matches"]
    assert [(x["kind"], x["id"], x["model"]) for x in m] == [("esp_screen", "aa:bb:cc:dd:ee:ff", "panel7")]
    assert c.post("/api/connect/code", headers=HOUSE, json={"code": "000000"}).json()["matches"] == []
    assert c.post("/api/connect/code", headers=HOUSE, json={"code": " "}).status_code == 400
    assert c.post("/api/connect/code", json={"code": "482913"}).status_code in (401, 403)


def test_a_bound_tablet_showing_its_code_is_bound_again_without_a_new_invitation(c, monkeypatch):
    monkeypatch.setattr(pn, "_layouts", {})
    monkeypatch.setattr(pn, "_save_layouts", lambda: None)
    c.post("/api/panels/pairing", headers=HOUSE, json={"minutes": 5})
    c.post("/api/panels/register", json={"id": "tab7", "code": "936039", "name": "P7", "model": "PRITOM P7"})
    assert c.post("/api/panels/bind", headers=HOUSE, json={"id": "tab7", "code": "936039", "panel": "hall"}).status_code == 200
    key = c.get("/api/panels/register/tab7").json()["token"]
    m = c.post("/api/connect/code", headers=HOUSE, json={"code": "936039"}).json()["matches"]
    assert m == [{"kind": "tablet", "id": "tab7", "model": "PRITOM P7", "name": "P7", "bound": True, "panel": "hall"}]
    before = pn._pair_load(pn.PAIR_DB, {})["tab7"]["key_sha256"]
    r = c.post("/api/panels/bind", headers=HOUSE, json={"id": "tab7", "code": "936039", "panel": "kitchen", "keep_key": True})
    assert r.status_code == 200 and pn._pair_load(pn.PAIR_DB, {})["tab7"]["key_sha256"] == before        # its key works on
    beat = c.post("/api/panels/heartbeat", headers={"Authorization": "Bearer " + key}, json={"id": "tab7"})
    assert beat.status_code == 200 and beat.json()["panel"] == "kitchen"                                # it learns the panel
    again = c.get("/api/panels/register/tab7").json()                                                   # its pairing screen polls
    assert again["token"].startswith("ypk_") and again["token"] != key
    assert c.get("/api/panels/register/tab7").json().get("token") is None                               # once


def test_a_window_not_heard_of_for_its_lease_lets_go(c, monkeypatch):
    calls = []
    monkeypatch.setattr(me, "_owners", {})
    monkeypatch.setattr(me, "_ours", set())
    monkeypatch.setattr(zb, "pair_start", lambda: calls.append("zb-start"))
    monkeypatch.setattr(zb, "pair_stop", lambda: calls.append("zb-stop"))
    monkeypatch.setitem(zb._pairing, "active", False)
    c.post("/api/connect/start", headers=HOUSE, json={"window": "DEAD"})            # a tab that dies: no stop ever comes
    c.post("/api/connect/start", headers=HOUSE, json={"window": "LIVE"})
    for k in list(me._owners):
        me._owners[k]["DEAD"] -= me.LEASE_S + 1                                    # its lease ran out
    assert c.post("/api/connect/stop", headers=HOUSE, json={"window": "LIVE"}).json()["closed"] == ["zigbee", "tablet"]
    assert me._owners == {} and "zb-stop" in calls


def test_a_window_back_after_its_lease_or_a_failed_renewal_keeps_its_hold(c, monkeypatch):
    calls, fail = [], []
    monkeypatch.setattr(me, "_owners", {})
    monkeypatch.setattr(me, "_ours", set())
    monkeypatch.setattr(zb, "pair_stop", lambda: calls.append("zb-stop"))
    def start():
        if fail:
            raise HTTPException(503, "z2m away")
    monkeypatch.setattr(zb, "pair_start", start)
    monkeypatch.setitem(zb._pairing, "active", False)
    c.post("/api/connect/start", headers=HOUSE, json={"window": "PHONE"})
    me._owners["zigbee"]["PHONE"] -= me.LEASE_S + 1                                # the phone slept longer than its lease
    c.post("/api/connect/start", headers=HOUSE, json={"window": "PHONE"})
    assert "zb-stop" not in calls and "PHONE" in me._owners["zigbee"]              # not closed under it: the joins it found stay
    me._owners["zigbee"]["PHONE"] -= me.LEASE_S - 1
    fail.append(1)
    c.post("/api/connect/start", headers=HOUSE, json={"window": "PHONE"})           # a renewal whose start failed
    me._owners["zigbee"]["PHONE"] -= 2
    c.post("/api/connect/start", headers=HOUSE, json={"window": "PHONE"})
    assert "zb-stop" not in calls


th = sys.modules["yashome_plugins.thread"]
mt = sys.modules["yashome_plugins.matter"]


@pytest.fixture
def thread_way(monkeypatch):
    """The thread plug-in's pairing as connect sees it: open or not, who opened it; every call recorded."""
    st = {"open": False, "calls": []}
    monkeypatch.setattr(th, "pairing_open", lambda: st["open"])
    monkeypatch.setattr(th, "pair_keep", lambda: st["calls"].append("keep") or st.update(open=True))
    monkeypatch.setattr(th, "pair_stop", lambda: st["calls"].append("stop") or st.update(open=False))
    monkeypatch.setattr(zb, "pair_start", lambda: None)
    monkeypatch.setattr(zb, "pair_stop", lambda: None)
    monkeypatch.setitem(zb._pairing, "active", False)
    monkeypatch.setattr(me, "_owners", {})
    monkeypatch.setattr(me, "_ours", set())
    return st


def test_the_window_opens_the_thread_joiner_renews_it_and_closes_it(c, thread_way):
    r = c.post("/api/connect/start", headers=HOUSE, json={"window": "A"}).json()
    assert "thread" in r["opened"] and "thread" in r["started"] and thread_way["calls"] == ["keep"]
    r = c.post("/api/connect/start", headers=HOUSE, json={"window": "A"}).json()          # the minute's renewal
    assert "thread" in r["opened"] and "thread" not in r["started"] and thread_way["calls"] == ["keep", "keep"]
    c.post("/api/connect/start", headers=HOUSE, json={"window": "B"})
    assert "thread" not in c.post("/api/connect/stop", headers=HOUSE, json={"window": "A"}).json()["closed"]   # B keeps it
    assert "thread" in c.post("/api/connect/stop", headers=HOUSE, json={"window": "B"}).json()["closed"]
    assert thread_way["calls"][-1] == "stop" and thread_way["open"] is False


def test_a_thread_pairing_the_thread_page_opened_is_never_closed_by_the_window(c, thread_way):
    thread_way["open"] = True                                                              # opened on the Thread page
    assert "thread" not in c.post("/api/connect/start", headers=HOUSE, json={"window": "A"}).json()["started"]
    assert "thread" not in c.post("/api/connect/stop", headers=HOUSE, json={"window": "A"}).json()["closed"]
    assert "stop" not in thread_way["calls"] and thread_way["open"] is True


def test_the_thread_joiner_closes_when_the_windows_lease_runs_out(c, thread_way):
    c.post("/api/connect/start", headers=HOUSE, json={"window": "DEAD"})                   # a tab that dies: no stop comes
    me._owners["thread"]["DEAD"] -= me.LEASE_S + 1
    out = me._release()
    assert "thread" in out["opened"] and thread_way["calls"] == ["keep", "stop"] and "thread" not in me._owners


def test_a_thread_that_fails_is_named_and_the_others_stay_open(c, thread_way, monkeypatch):
    monkeypatch.setattr(th, "pair_keep", lambda: (_ for _ in ()).throw(HTTPException(409, "the house has no Thread network yet")))
    r = c.post("/api/connect/start", headers=HOUSE, json={"window": "A"}).json()
    assert r["errors"]["thread"] == "the house has no Thread network yet" and "tablet" in r["opened"]
    c.post("/api/connect/stop", headers=HOUSE, json={"window": "A"})


@pytest.mark.parametrize("code,want", [
    ("MT:Y.K9042C00KA0648G00", True), ("mt:y.k9042c00ka0648g00", True), (" MT: Y.K9042C00KA0648G00 ", True),
    ("34970112332", True), ("3497-011-2332", True), ("3497 011 2332", True), ("749701123365521327694", True),
    ("7497-0112-3365-5213-27694", True),
    ("482913", False), ("3497011233", False), ("349701123321", False), ("MT:SHORT", False), ("ABCD2345", False),
    ("34970112332x", False)])
def test_a_matter_code_is_recognised_by_the_matter_rule(code, want):
    assert me.is_matter(mt, code) is want


def test_a_matter_code_in_the_box_starts_the_commissioning_and_other_codes_do_not(c, monkeypatch):
    started = []
    monkeypatch.setattr(mt, "start_commission", lambda code: started.append(code) or {"state": "running", "kind": "manual", "seconds": 0})
    r = c.post("/api/connect/code", headers=HOUSE, json={"code": "3497-011-2332"}).json()
    assert r == {"matches": [], "matter": {"state": "running", "kind": "manual", "seconds": 0}} and started == ["3497-011-2332"]
    r = c.post("/api/connect/code", headers=HOUSE, json={"code": "MT:Y.K9042C00KA0648G00"}).json()
    assert r["matter"]["state"] == "running" and len(started) == 2
    assert c.post("/api/connect/code", headers=HOUSE, json={"code": "000000"}).json() == {"matches": []}   # not Matter: as before
    assert c.post("/api/connect/code", headers=HOUSE, json={"code": "3497011233"}).json() == {"matches": []}
    assert len(started) == 2
    monkeypatch.setattr(mt, "start_commission", lambda code: (_ for _ in ()).throw(HTTPException(409, "a commissioning runs already")))
    r = c.post("/api/connect/code", headers=HOUSE, json={"code": "34970112332"}).json()
    assert r["matter"] == {"state": "failed", "error": "a commissioning runs already"}
    assert c.post("/api/connect/code", headers=HOUSE, json={"code": "x" * 65}).status_code == 422


def test_without_the_matter_plug_in_a_matter_code_is_just_a_code(c, monkeypatch):
    monkeypatch.delitem(core.PROVIDED, "matter", raising=False)
    assert c.post("/api/connect/code", headers=HOUSE, json={"code": "34970112332"}).json() == {"matches": []}


def test_right_after_a_restart_thread_waits_for_its_routers_without_an_error(c, monkeypatch):
    monkeypatch.setattr(me, "_owners", {})
    monkeypatch.setattr(me, "_ours", set())
    monkeypatch.setattr(zb, "pair_start", lambda: None)
    monkeypatch.setattr(zb, "pair_stop", lambda: None)
    monkeypatch.setitem(th._checked, "ts", 0.0)                                            # no check since the start
    monkeypatch.setattr(th, "_routers", {})
    monkeypatch.setattr(th, "_pair", {})
    r = c.post("/api/connect/start", headers=HOUSE, json={"window": "A"}).json()
    assert "thread" not in r["errors"] and "thread" not in r["opened"] and r["waiting"] == ["thread"]
    assert c.get("/api/thread/pair", headers=HOUSE).json()["state"] == "waiting"
    monkeypatch.setitem(th._checked, "ts", 1.0)                                            # checked: the router really is not there
    r = c.post("/api/connect/start", headers=HOUSE, json={"window": "A"}).json()
    assert r["errors"]["thread"] == "the main Thread border router does not answer"
    c.post("/api/connect/stop", headers=HOUSE, json={"window": "A"})


def test_the_tab_picked_for_a_device_wins_over_its_category_and_goes_with_it(c, monkeypatch):
    monkeypatch.setitem(core.DEVICES, "dev_tab", {"id": "dev_tab", "name": "Tab test", "category": "sensor", "transport": "mqtt", "controls": []})
    monkeypatch.setattr(core, "_save_settings", lambda: None)
    cat = lambda: next(d["category"] for d in c.get("/api/devices", headers=HOUSE).json() if d["id"] == "dev_tab")
    assert c.put("/api/devices/dev_tab/tab", headers=HOUSE, json={"tab": "switch"}).json() == {"ok": True, "tab": "switch"}
    assert cat() == "switch"
    assert c.put("/api/devices/dev_tab/tab", headers=HOUSE, json={"tab": "Bad Tab"}).status_code == 400
    assert c.put("/api/devices/nobody/tab", headers=HOUSE, json={"tab": "switch"}).status_code == 404
    assert c.put("/api/devices/dev_tab/tab", headers=HOUSE, json={"tab": ""}).status_code == 200
    assert cat() == "sensor" and "dev_tab" not in core._tabs
    core._tabs["dev_tab"] = "button"
    monkeypatch.delitem(core.DEVICES, "dev_tab")                                          # forgotten: no device stands for it
    assert ("tab", "dev_tab", "button") in core.prune_data_refs(["dev_tab"]) and "dev_tab" not in core._tabs   # a forgotten device takes it along
