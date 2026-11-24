"""One rule with "when it ended": both edges in one record, the end delay, its cancels, merge and split
of an old on/off pair. A synthetic house: no device is actuated (the transport calls are recorded)."""
import asyncio
import copy
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import test_pure  # noqa: E402,F401  (sets HOME_STACK_ROOT to a private copy of the fixtures)
import app  # noqa: E402

HOUSE_REQ = type("HouseRequest", (), {"headers": {"authorization": "Bearer " + app.DASHBOARD_TOKEN}})()
SRC, LAMP, BTN = "rade", "lampe", "btne"
TOK = f"end|b|{SRC}|presence|true"


def _dev(did, controls):
    d = {"id": did, "name": did, "transport": "t_none", "controls": controls}
    d["_ctl"] = {c["code"]: c for c in controls}
    return d


class Base(unittest.TestCase):
    def setUp(self):
        app.DEVICES[SRC] = _dev(SRC, [{"kind": "sensor", "code": "presence", "vtype": "bool"},
                                      {"kind": "sensor", "code": "lux", "vtype": "num"}])
        app.DEVICES[LAMP] = _dev(LAMP, [{"kind": "switch", "code": "state"}])
        app.DEVICES[BTN] = _dev(BTN, [{"kind": "trigger_text", "code": "action", "values": ["single"]}])
        self.sent, self.timer_sent, self.events = [], [], []
        self.keep = {n: getattr(app, n) for n in ("_apply_value", "_set_switch", "_is_offline", "_save_settings", "_emit", "_need_broker")}
        app._apply_value = lambda dev, code, val, kind="switch", timer=False: self.sent.append((dev, code, val))
        app._set_switch = lambda dev, code, on, timer=True: self.timer_sent.append((dev, code, on))
        app._is_offline = lambda dev: False
        app._save_settings = lambda: None
        app._emit = lambda ev: self.events.append(ev)
        app._need_broker = lambda: None

    def tearDown(self):
        for n, v in self.keep.items():
            setattr(app, n, v)
        for d in (SRC, LAMP, BTN):
            app._bindings.pop(d, None)
            app.DEVICES.pop(d, None)
            app._status_cache.pop(d, None)
        for g in ("true", "false", "below", "above"):
            app._cancel_deferred(f"end|b|{SRC}|presence|{g}")
            app._cancel_deferred(f"end|b|{SRC}|lux|{g}")
            app._rules_disabled.discard(f"b|{SRC}|presence|{g}")
        for k in [k for k in app._sensor_arm if k.startswith(SRC + "/")]:
            app._sensor_arm.pop(k, None)
        app._sensor_last.pop(f"{SRC}/lux", None)
        app._bind_origin.pop((LAMP, "state"), None)

    def put(self, gesture="true", code="presence", src=SRC, **kw):
        body = {"target": LAMP, "code": "state", "action": "on"}
        body.update(kw)
        return app.put_binding(src, code, gesture, app.BindingBody(**body), HOUSE_REQ)

    def status_of(self, fn, *a, **kw):
        with self.assertRaises(app.HTTPException) as e:
            fn(*a, **kw)
        return e.exception.status_code

    def item(self, rid):
        return next((r for r in app.get_rules() if r["id"] == rid), None)


class BothEdges(Base):
    def test_a_rule_with_an_end_fires_both_edges(self):
        self.put(end={"action": "off", "delay_s": 0})
        app._safe_rule_edge(SRC, "presence", "true")
        app._safe_rule_edge(SRC, "presence", "false")
        self.assertEqual(self.sent, [(LAMP, "state", True), (LAMP, "state", False)])
        rule_evs = [e for e in self.events if e.get("kind") == "rule"]
        self.assertEqual([e["gesture"] for e in rule_evs], ["true", "false"])
        self.assertEqual(rule_evs[1]["source"], f"rule:{SRC}/presence=false")
        self.assertEqual(app._bind_origin[(LAMP, "state")]["g"], "false")
        it = self.item(f"b|{SRC}|presence|true")
        self.assertEqual(it["end"], {"type": "device", "device": LAMP, "device_name": LAMP, "code": "state",
                                     "action": "off", "delay": 0, "gesture": "false"})
        self.assertIn("when it ended", it["title"])

    def test_a_rule_without_an_end_behaves_as_before(self):
        self.put()
        app._safe_rule_edge(SRC, "presence", "false")
        self.assertEqual(self.sent, [])
        it = self.item(f"b|{SRC}|presence|true")
        self.assertNotIn("end", it)
        self.assertNotIn("pair", it)
        app._safe_rule_edge(SRC, "presence", "true")
        self.assertEqual(self.sent, [(LAMP, "state", True)])

    def test_run_sends_the_start_only_while_someone_is_there(self):
        self.put(end={"action": "off", "delay_s": 0})
        app._status_cache[SRC] = {"values": {"presence": True}}
        self.addCleanup(app._status_cache.pop, SRC, None)
        res = asyncio.run(app.rule_run(app.RuleIdBody(id=f"b|{SRC}|presence|true"), HOUSE_REQ))
        self.assertEqual(self.sent, [(LAMP, "state", True)])
        self.assertNotIn("end_in", res)
        self.assertNotIn(TOK, app._pending)

    def test_run_with_nobody_there_ends_in_5_s(self):
        self.put(end={"action": "off", "delay_s": 0})
        app._status_cache[SRC] = {"values": {"presence": False}}
        self.addCleanup(app._status_cache.pop, SRC, None)
        res = asyncio.run(app.rule_run(app.RuleIdBody(id=f"b|{SRC}|presence|true"), HOUSE_REQ))
        self.assertEqual(self.sent, [(LAMP, "state", True)])
        self.assertEqual(res["end_in"], 5)
        self.assertIs(app._pending[TOK]["value"], False)
        self.assertAlmostEqual(app._pending[TOK]["run_at"], time.time() + 5, delta=2)
        app._fire_deferred(TOK)
        self.assertEqual(self.timer_sent, [(LAMP, "state", False)])


class Delay(Base):
    def test_the_delay_is_honoured(self):
        self.put(end={"action": "off", "delay_s": 60})
        app._safe_rule_edge(SRC, "presence", "false")
        self.assertEqual(self.sent, [])
        spec = app._pending[TOK]
        self.assertIs(spec["value"], False)
        self.assertAlmostEqual(spec["run_at"], time.time() + 60, delta=5)
        app._fire_deferred(TOK)
        self.assertEqual(self.timer_sent, [(LAMP, "state", False)])
        self.assertNotIn(TOK, app._pending)

    def test_a_new_start_cancels_a_waiting_end(self):
        self.put(end={"action": "off", "delay_s": 60})
        app._safe_rule_edge(SRC, "presence", "false")
        app._safe_rule_edge(SRC, "presence", "true")
        self.assertNotIn(TOK, app._pending)
        self.assertEqual(self.sent, [(LAMP, "state", True)])
        self.assertEqual(self.timer_sent, [])

    def test_a_start_skipped_by_its_window_still_cancels_the_end(self):
        self.put(end={"action": "off", "delay_s": 60}, conditions=[{"device": LAMP, "code": "state", "op": "on"}])
        app._safe_rule_edge(SRC, "presence", "false")
        app._status_cache[LAMP] = {"online": True, "values": {"state": False}}
        app._safe_rule_edge(SRC, "presence", "true")
        self.assertNotIn(TOK, app._pending)

    def test_disable_and_delete_cancel_it(self):
        for how in ("enable", "delete"):
            self.put(end={"action": "off", "delay_s": 60})
            app._safe_rule_edge(SRC, "presence", "false")
            self.assertIn(TOK, app._pending)
            if how == "enable":
                app.rule_enable(app.RuleIdBody(id=f"b|{SRC}|presence|true", enabled=False), HOUSE_REQ)
                app._rules_disabled.discard(f"b|{SRC}|presence|true")
            else:
                app.rule_delete(app.RuleIdBody(id=f"b|{SRC}|presence|true"), HOUSE_REQ)
            self.assertNotIn(TOK, app._pending, how)

    def test_a_disabled_rule_runs_no_end(self):
        self.put(end={"action": "off", "delay_s": 0})
        app._rules_disabled.add(f"b|{SRC}|presence|true")
        app._safe_rule_edge(SRC, "presence", "false")
        self.assertEqual(self.sent, [])

    def test_a_resave_cancels_a_changed_or_removed_end_and_keeps_an_identical_one(self):
        for again, kept in (({"end": {"action": "off", "delay_s": 60}}, True), ({"end": {"action": "off", "delay_s": 30}}, False), ({}, False)):
            self.put(end={"action": "off", "delay_s": 60})
            app._safe_rule_edge(SRC, "presence", "false")
            self.assertIn(TOK, app._pending)
            self.put(**again)
            self.assertEqual(TOK in app._pending, kept, again)
            app._cancel_deferred(TOK)


class Checks(Base):
    def test_the_400s(self):
        end = {"action": "off", "delay_s": 0}
        self.assertEqual(self.status_of(self.put, "single", "action", BTN, end=end), 400)        # a button has no end
        self.assertEqual(self.status_of(self.put, "true", "state", LAMP, end=end), 400)          # not a sensor
        self.assertEqual(self.status_of(self.put, "true", "lux", end=end), 400)                  # numeric with true
        self.assertEqual(self.status_of(self.put, "below", "presence", threshold=1, end=end), 400)   # yes/no with below
        self.assertEqual(self.status_of(self.put, "true", "presence", for_sec=60, end=end), 400)
        self.assertEqual(self.status_of(self.put, "true", "presence", action="toggle", end=end), 400)
        self.assertEqual(self.status_of(self.put, "true", "presence", end={"action": "toggle", "delay_s": 0}), 400)
        self.assertEqual(self.status_of(self.put, "true", "presence", end={"action": "off", "delay_s": -1}), 400)
        app.BINDING_ACTIONS["t_endp"] = {"validate": lambda b: {"action": "t_endp", "target": "x"}}
        try:
            self.assertEqual(self.status_of(self.put, "true", "presence", action="t_endp", end=end), 400)
        finally:
            app.BINDING_ACTIONS.pop("t_endp", None)
        self.assertNotIn(SRC, app._bindings)

    def test_the_slot_of_an_end_is_exclusive(self):
        self.put("false", action="off")
        before = copy.deepcopy(app._bindings[SRC])
        self.assertEqual(self.status_of(self.put, "true", end={"action": "off", "delay_s": 0}), 409)
        self.assertEqual(app._bindings[SRC], before)
        app._bindings.pop(SRC)
        self.put(end={"action": "off", "delay_s": 0})
        before = copy.deepcopy(app._bindings[SRC])
        self.assertEqual(self.status_of(self.put, "false", action="off"), 409)
        self.assertEqual(app._bindings[SRC], before)

    def test_lost_rule_knows_the_end_token(self):
        self.assertTrue(app._lost_rule("end|b|x|c|true", {"b|x|c|true"}))
        self.assertFalse(app._lost_rule("end|b|x|c|true", {"b|y|c|true"}))

    def test_old_stored_rules_load_unchanged_and_an_end_survives_cleaning(self):
        old = {"r": {"presence": {"true": {"target": "l", "code": "state", "action": "on"},
                                  "false": {"target": "l", "code": "state", "action": "off", "time_window": {"from": "09:00", "to": "18:00", "days": [1]}}},
                     "action": {"single": {"target": "l", "code": "state", "action": "toggle", "for": 60, "retrigger": "restart"}}}}
        self.assertEqual(app._clean_bindings(copy.deepcopy(old)), old)
        new = {"r": {"presence": {"true": {"target": "l", "code": "state", "action": "on", "end": {"action": "off", "delay": 30}}}}}
        self.assertEqual(app._clean_bindings(copy.deepcopy(new)), new)

    def test_the_house_default_end_delay(self):
        keep, keep_tok = dict(app._house), app.is_house_token
        app.is_house_token = lambda headers: True
        try:
            app.put_house(app.HouseBody(rule_end_delay_s=120), HOUSE_REQ)
            self.assertEqual(app._house["rule_end_delay_s"], 120)
            self.assertEqual(app.get_house()["rule_end_delay_s"], 120)
            for bad in (-1, 99999):
                self.assertEqual(self.status_of(app.put_house, app.HouseBody(rule_end_delay_s=bad), HOUSE_REQ), 400)
            self.assertEqual(app._house["rule_end_delay_s"], 120)
            self.assertNotIn("rule_end_delay_s", app._clean_house({"rule_end_delay_s": "x"}))
            self.assertEqual(app._clean_house({"rule_end_delay_s": 0})["rule_end_delay_s"], 0)
        finally:
            app.is_house_token = keep_tok
            app._house.clear()
            app._house.update(keep)


class MergeSplit(Base):
    def pair(self, **off):
        self.put()
        self.put("false", action="off", **off)

    def edges(self):
        self.sent.clear()
        app._safe_rule_edge(SRC, "presence", "true")
        app._safe_rule_edge(SRC, "presence", "false")
        return list(self.sent)

    def test_a_pair_is_offered_merged_and_split_back_exactly(self):
        self.pair()
        t, f = f"b|{SRC}|presence|true", f"b|{SRC}|presence|false"
        self.assertEqual((self.item(t)["pair"], self.item(f)["pair"]), (f, t))
        orig, sent = copy.deepcopy(app._bindings[SRC]), self.edges()
        self.assertEqual(sent, [(LAMP, "state", True), (LAMP, "state", False)])
        self.assertEqual(app.rule_merge(app.RuleIdBody(id=f), HOUSE_REQ), {"ok": True, "id": t})
        self.assertEqual(app._bindings[SRC]["presence"], {"true": {"target": LAMP, "code": "state", "action": "on",
                                                                    "end": {"action": "off", "delay": 0}}})
        self.assertNotIn("pair", self.item(t))
        self.assertEqual(self.edges(), sent)
        self.assertEqual(app.rule_split(app.RuleIdBody(id=t), HOUSE_REQ), {"ok": True, "ids": [t, f]})
        self.assertEqual(app._bindings[SRC], orig)
        self.assertEqual(self.edges(), sent)

    def test_the_disabled_state_is_kept_both_ways(self):
        self.pair()
        t, f = f"b|{SRC}|presence|true", f"b|{SRC}|presence|false"
        app._rules_disabled.update({t, f})
        app.rule_merge(app.RuleIdBody(id=t), HOUSE_REQ)
        self.assertIn(t, app._rules_disabled)
        self.assertNotIn(f, app._rules_disabled)
        app.rule_split(app.RuleIdBody(id=t), HOUSE_REQ)
        self.assertTrue({t, f} <= app._rules_disabled)

    def test_an_off_rule_with_conditions_is_no_pair(self):
        self.pair(conditions=[{"device": LAMP, "code": "state", "op": "on"}])
        self.assertNotIn("pair", self.item(f"b|{SRC}|presence|true"))
        self.assertEqual(self.status_of(app.rule_merge, app.RuleIdBody(id=f"b|{SRC}|presence|true"), HOUSE_REQ), 409)
        self.assertEqual(len(app._bindings[SRC]["presence"]), 2)

    def test_one_on_and_one_off_enabled_are_no_pair(self):
        self.pair()
        app._rules_disabled.add(f"b|{SRC}|presence|false")
        self.assertNotIn("pair", self.item(f"b|{SRC}|presence|true"))

    def test_split_of_a_numeric_end_is_refused(self):
        self.put("below", "lux", threshold=10, end={"action": "off", "delay_s": 0})
        self.assertEqual(self.status_of(app.rule_split, app.RuleIdBody(id=f"b|{SRC}|lux|below"), HOUSE_REQ), 400)
        self.assertIn("end", app._bindings[SRC]["lux"]["below"])


class Numeric(Base):
    CFG = {"controls": [{"kind": "sensor", "code": "lux", "vtype": "num"}]}

    def feed(self, *vals):
        keep = app._bg.submit
        app._bg.submit = lambda fn, *a: fn(*a)
        try:
            for v in vals:
                app._fire_sensor_triggers(SRC, self.CFG, {"lux": v})
        finally:
            app._bg.submit = keep

    def test_the_end_fires_only_past_the_margin(self):
        self.put("below", "lux", threshold=10, hyst=2, end={"action": "off", "delay_s": 0})
        self.feed(20, 5, 11)
        self.assertEqual(self.sent, [(LAMP, "state", True)])
        self.feed(13)
        self.assertEqual(self.sent, [(LAMP, "state", True), (LAMP, "state", False)])
        ends = [e for e in self.events if e.get("kind") == "rule" and e["gesture"] == "below_end"]
        self.assertEqual(len(ends), 1)

    def test_a_reentry_cancels_a_delayed_end(self):
        tok = f"end|b|{SRC}|lux|below"
        self.put("below", "lux", threshold=10, hyst=2, end={"action": "off", "delay_s": 60})
        self.feed(20, 5, 13)
        self.assertIn(tok, app._pending)
        self.feed(5)
        self.assertNotIn(tok, app._pending)
        self.assertEqual(self.sent, [(LAMP, "state", True), (LAMP, "state", True)])

    def test_a_numeric_rule_without_an_end_sends_nothing_on_leaving(self):
        self.put("below", "lux", threshold=10, hyst=2)
        self.feed(20, 5, 13)
        self.assertEqual(self.sent, [(LAMP, "state", True)])


if __name__ == "__main__":
    unittest.main()
