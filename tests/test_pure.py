"""Unit tests for the pure logic in app.py. Run via `make test` (inside the home
container, HOME_STACK_ROOT pointed at tests/fixtures so import touches no live
file). No broker, no network. Dates: 2026-09-07 is a Monday."""
import datetime as dt
import os
import sys
import unittest

# a private copy of the fixtures: code under test saves settings, and must not rewrite the repo
import shutil  # noqa: E402
import tempfile  # noqa: E402
import atexit  # noqa: E402
_FIX = tempfile.mkdtemp(prefix="yashome-test-")
atexit.register(shutil.rmtree, _FIX, ignore_errors=True)
shutil.copytree(os.path.join(os.path.dirname(__file__), "fixtures"), _FIX, dirs_exist_ok=True)
os.environ["HOME_STACK_ROOT"] = _FIX
os.environ.pop("HOUSE_ROOT", None)                      # the house stays beside the fixtures
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import app  # noqa: E402


class FixedNow:
    """Stand-in for app.datetime so _in_time_window sees a chosen wall clock."""
    def __init__(self, when):
        self.when = when

    def now(self, tz=None):
        return self.when


class TimeWindow(unittest.TestCase):
    def at(self, y, m, d, hh, mm):
        app.datetime = FixedNow(dt.datetime(y, m, d, hh, mm))

    def tearDown(self):
        app.datetime = dt.datetime

    def test_same_day_inside_and_edges(self):
        tw = {"from": "08:00", "to": "20:00"}
        self.at(2026, 9, 7, 12, 0)
        self.assertTrue(app._in_time_window(tw))
        self.at(2026, 9, 7, 8, 0)
        self.assertTrue(app._in_time_window(tw), "from is inclusive")
        self.at(2026, 9, 7, 20, 0)
        self.assertFalse(app._in_time_window(tw), "to is exclusive")

    def test_overnight_morning_belongs_to_previous_day(self):
        tw = {"from": "22:00", "to": "07:00", "days": [7]}
        self.at(2026, 9, 7, 0, 30)
        self.assertTrue(app._in_time_window(tw), "Monday 00:30 is still Sunday's window")
        self.at(2026, 9, 7, 23, 0)
        self.assertFalse(app._in_time_window(tw), "Monday evening is not Sunday's window")

    def test_malformed_fails_open(self):
        self.at(2026, 9, 7, 3, 0)
        self.assertTrue(app._in_time_window({"from": "25:99", "to": "07:00"}))
        self.assertTrue(app._in_time_window(None))


class Brightness(unittest.TestCase):
    def test_roundtrip_254_and_1000(self):
        for hi in (254, 1000):
            ctl = {"min": 0, "max": hi}
            for pct in range(0, 101):
                back = app._raw_to_pct(ctl, app._pct_to_raw(ctl, pct))
                self.assertLessEqual(abs(back - pct), 1, f"max={hi} pct={pct} -> {back}")

    def test_non_number_and_clamp(self):
        ctl = {"min": 0, "max": 254}
        self.assertIsNone(app._raw_to_pct(ctl, None))
        self.assertEqual(app._pct_to_raw(ctl, 250), 254)
        self.assertEqual(app._pct_to_raw(ctl, -5), 0)




class Conditions(unittest.TestCase):
    def setUp(self):
        app._status_cache.clear()
        app._status_cache["lamp"] = {"online": True, "values": {"state": True, "brightness": 120, "mode": "eco"}}

    def test_ops(self):
        ok = app._conditions_pass
        self.assertTrue(ok([{"device": "lamp", "code": "state", "op": "on"}]))
        self.assertFalse(ok([{"device": "lamp", "code": "state", "op": "off"}]))
        self.assertTrue(ok([{"device": "lamp", "code": "brightness", "op": ">", "value": "100"}]))
        self.assertFalse(ok([{"device": "lamp", "code": "brightness", "op": "<", "value": 100}]))
        self.assertFalse(ok([{"device": "lamp", "code": "mode", "op": "<", "value": 5}]), "incomparable -> False, no raise")
        self.assertFalse(ok([{"device": "ghost", "code": "x", "op": "==", "value": 1}]), "missing device -> False")
        self.assertTrue(ok([]))


class TopicNames(unittest.TestCase):
    def test_check_topic_name(self):
        for bad in ("", "a/b", "a+b", "a#b", "a|b", "x" * 65):
            with self.assertRaises(app.HTTPException):
                app._check_topic_name(bad)
        app._check_topic_name("Sensor \u00e9 1")


class DimStep(unittest.TestCase):
    """up/down on the window scale: floor is the dimmest level, one more down = off."""

    def test_down_reaches_floor_then_off(self):
        self.assertEqual(app._dim_step(20, "down"), 10)
        self.assertEqual(app._dim_step(10, "down"), 0)      # the floor itself
        self.assertIsNone(app._dim_step(0, "down"))         # below the floor -> off
        self.assertIsNone(app._dim_step(4, "down"))         # nearest tenth is 0
        self.assertIsNone(app._dim_step(None, "down"))

    def test_up_from_floor_and_ceiling(self):
        self.assertEqual(app._dim_step(0, "up"), 10)
        self.assertEqual(app._dim_step(29, "up"), 40)       # nearest tenth is 30
        self.assertEqual(app._dim_step(100, "up"), 100)

    def test_switch_for_same_gang(self):
        cfg = {"controls": [
            {"kind": "switch", "code": "state_l1"}, {"kind": "bright", "code": "brightness_l1"},
            {"kind": "switch", "code": "state_l2"}, {"kind": "bright", "code": "brightness_l2"},
        ]}
        self.assertEqual(app._switch_for(cfg, "brightness_l2")["code"], "state_l2")
        self.assertEqual(app._switch_for(cfg, "brightness_l1")["code"], "state_l1")
        single = {"controls": [{"kind": "switch", "code": "state"}, {"kind": "bright", "code": "brightness"}]}
        self.assertEqual(app._switch_for(single, "brightness")["code"], "state")
        self.assertIsNone(app._switch_for({"controls": [{"kind": "bright", "code": "brightness"}]}, "brightness"))


class ReviewFixes(unittest.TestCase):
    def test_off_condition_fails_on_missing_or_offline(self):
        app._status_cache.clear()
        self.assertFalse(app._conditions_pass([{"device": "ghost", "code": "state", "op": "off"}]))
        app._status_cache["lamp"] = {"online": False, "values": {"state": False}}
        self.assertFalse(app._conditions_pass([{"device": "lamp", "code": "state", "op": "off"}]))
        app._status_cache["lamp"]["online"] = True
        self.assertTrue(app._conditions_pass([{"device": "lamp", "code": "state", "op": "off"}]))

    def test_channel_codes_are_plain_names(self):
        ok = app._safe_controls("x", [{"code": "state_l1"}, {"code": "a.b-c"},
                                      {"code": '"><img src=x onerror=alert(1)>'}, {"code": ""}, "junk"])
        self.assertEqual([c["code"] for c in ok], ["state_l1", "a.b-c"])

    def test_same_origin(self):
        self.assertTrue(app._same_origin({"host": "h:8765"}))
        self.assertTrue(app._same_origin({"host": "h:8765", "origin": "http://h:8765"}))
        self.assertFalse(app._same_origin({"host": "h:8765", "origin": "https://evil.example"}))
        self.assertTrue(app._same_origin({"host": "app:8765", "x-forwarded-host": "home.example.org",
                                          "origin": "https://home.example.org"}))

    def test_proxy_origin_and_odd_tokens(self):
        app._EXTRA_ORIGINS.add("home.example.org")
        try:
            self.assertTrue(app._same_origin({"host": "127.0.0.1:8765", "origin": "https://home.example.org"}))
        finally:
            app._EXTRA_ORIGINS.discard("home.example.org")
        tok = app.DASHBOARD_TOKEN
        app.DASHBOARD_TOKEN = "right-token"      # with no token configured the call would fail early
        try:
            self.assertFalse(app._token_ok({"authorization": "Bearer t\u00f6k\u00e9n"}))
            self.assertTrue(app._token_ok({"authorization": "Bearer right-token"}))
        finally:
            app.DASHBOARD_TOKEN = tok

    def test_token_redacted_in_access_log(self):
        import logging
        rec = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                                ("1.2.3.4:5", "GET", "/?token=s3cret&tab=fav", "1.1", 200), None)
        app._RedactToken().filter(rec)
        self.assertNotIn("s3cret", rec.getMessage())
        self.assertIn("token=***", rec.getMessage())

    def test_own_bus_topics(self):
        self.assertTrue(app._own_topic("home/state/x/y"))
        self.assertFalse(app._own_topic("home/sensor_1/state"))
        self.assertEqual(app._safe_controls("x", [{"code": "a", "state_topic": "home/state/x/a"}]), [])


class Scheduler(unittest.TestCase):
    """DST: a skipped local minute still fires once, a repeated hour does not fire twice."""

    def setUp(self):
        self.fired = []
        self._set, self._arm = app._set_switch, app._arm_inching
        app._set_switch = lambda d, c, on: self.fired.append((d, c, on))
        app._arm_inching = lambda d, c: None
        app._sched_fired.clear()
        app._autos.clear()
        app._autos["lamp/state"] = {"schedule": [{"time": "02:30", "days": [1, 2, 3, 4, 5, 6, 7], "action": "on"}]}

    def tearDown(self):
        app._set_switch, app._arm_inching = self._set, self._arm
        app._autos.clear()

    def test_spring_gap_fires_once(self):
        d = dt.datetime
        app._scheduler_tick(d(2026, 3, 29, 1, 59), d(2026, 3, 29, 1, 58))
        app._scheduler_tick(d(2026, 3, 29, 3, 0), d(2026, 3, 29, 1, 59))   # the clock jumped
        self.assertEqual(len(self.fired), 1)

    def test_repeated_hour_fires_once(self):
        d = dt.datetime
        app._scheduler_tick(d(2026, 10, 25, 2, 30), d(2026, 10, 25, 2, 29))
        app._scheduler_tick(d(2026, 10, 25, 2, 30), d(2026, 10, 25, 2, 29))  # the same minute again
        self.assertEqual(len(self.fired), 1)

    def test_times_normalised(self):
        self.assertEqual(app._norm_hm("7:00"), "07:00")
        self.assertEqual(app._norm_hm("06:00:00"), "06:00")
        self.assertIsNone(app._norm_hm("24:00"))


class Import(unittest.TestCase):
    def test_fixture_schedule_loaded_and_normalised(self):
        # the fixture holds "7:00": importing app survived it; loading stores "07:00"
        import json
        with open(os.path.join(_FIX, "settings.json")) as f:
            app._cfg["automations"] = json.load(f)["automations"]   # other tests clear _autos
        app._load_store("automations")
        self.assertEqual(app._autos["lamp/state"]["schedule"][0]["time"], "07:00")


class Concurrency(unittest.TestCase):
    def test_status_copy_does_not_touch_the_cache(self):
        app._status_cache["c1"] = {"online": True, "values": {"a": 1}, "raw": {}}
        cp = app._status_copy("c1", {})
        cp["values"]["a"] = 2
        cp["values"]["b"] = 3
        self.assertEqual(app._status_cache["c1"]["values"], {"a": 1})
        self.assertEqual(app._status_copy("missing", {"values": {}})["values"], {})



class Round7(unittest.TestCase):

    def test_catch_up_runs_in_clock_order(self):
        seen = []
        s, a = app._set_switch, app._arm_inching
        app._set_switch = lambda d, c, on: seen.append(on)
        app._arm_inching = lambda d, c: None
        app._sched_fired.clear(); app._autos.clear()
        app._autos["h/p"] = {"schedule": [{"time": "07:30", "days": [1, 2, 3, 4, 5, 6, 7], "action": "off"},
                                          {"time": "07:00", "days": [1, 2, 3, 4, 5, 6, 7], "action": "on"}]}
        try:
            d = dt.datetime
            app._scheduler_tick(d(2026, 9, 7, 7, 45), d(2026, 9, 7, 6, 59))
            self.assertEqual(seen, [True, False])        # on at 07:00, then off at 07:30
        finally:
            app._set_switch, app._arm_inching = s, a
            app._autos.clear()

    def test_replay_does_not_consume_a_newer_arm(self):
        calls = []
        s = app._set_switch
        app._set_switch = lambda d, c, on: calls.append(d)
        try:
            app._schedule_deferred("tokR", 60, "devR", "state", False, "x")   # armed now, 60 s
            app._fire_deferred("tokR", app._REPLAY)                            # stale boot replay
            self.assertEqual(calls, [])
            self.assertTrue(app._deferred_active("tokR"))
        finally:
            app._cancel_deferred("tokR")
            app._set_switch = s

    def test_disabled_ids_follow_time_normalisation(self):
        keep, cfg = set(app._rules_disabled), app._cfg.get("rules_disabled")
        app._cfg["rules_disabled"] = ["a|x/y|sched|7:00|on"]
        try:
            app._load_store("rules_disabled")
            self.assertIn("a|x/y|sched|07:00|on", app._rules_disabled)
        finally:
            app._rules_disabled = keep
            app._cfg.pop("rules_disabled", None) if cfg is None else app._cfg.update(rules_disabled=cfg)


class Round8(unittest.TestCase):

    def test_settings_writers(self):
        for p in ("/api/favorites/a/b", "/api/rooms", "/api/devices/x/rename",
                  "/api/devices/x/channel/state/rename", "/api/devices/x/channel/b/dimrange", "/api/rules/delete",
                  "/api/devices/merge"):
            self.assertTrue(app._writes_settings(p), p)
        for p in ("/api/devices/x/control", "/api/resync", "/api/zigbee/pair/start"):
            self.assertFalse(app._writes_settings(p), p)


class Round9(unittest.TestCase):
    def test_rules_run_is_not_a_settings_writer(self):
        self.assertFalse(app._writes_settings("/api/rules/run"))
        self.assertTrue(app._writes_settings("/api/rules/enable"))

    def test_scene_run_is_allowed_where_rules_run_is(self):
        self.assertFalse(app._writes_settings("/api/scenes/abc/run"))
        self.assertEqual(app._writes_settings("/api/scenes/abc/run"), app._writes_settings("/api/rules/run"))
        for p in ("/api/scenes", "/api/scenes/abc"):
            self.assertTrue(app._writes_settings(p), p)



    def test_rest_control_takes_up_and_down_for_a_dimmer(self):
        import asyncio
        app.DEVICES["d1"] = {"id": "d1", "name": "d", "transport": "mqtt", "category": "light", "controls": [
            {"kind": "bright", "code": "brightness", "command_topic": "x/b", "min": 0, "max": 100},
            {"kind": "switch", "code": "state", "command_topic": "x/s"}]}
        app.DEVICES["d1"]["_ctl"] = {c["code"]: c for c in app.DEVICES["d1"]["controls"]}
        cli, cache = app._mqtt_client, app._status_cache.get("d1")
        app._mqtt_client = None
        try:
            app._status_cache["d1"] = {"online": True, "values": {"brightness": 50, "state": True}}
            self.assertEqual(app._bright_step("d1", "brightness", "up"), ("brightness", 60))
            for way in ("up", "down"):                      # past the step it needs the broker: 503, never 400
                with self.assertRaises(app.HTTPException) as cm:
                    asyncio.run(app.control("d1", app.ControlBody(code="brightness", value=way)))
                self.assertEqual(cm.exception.status_code, 503)
            app._status_cache["d1"] = {"online": True, "values": {"brightness": 0, "state": True}}
            self.assertEqual(app._bright_step("d1", "brightness", "down"), ("state", False))   # the floor: off
            app._status_cache["d1"] = {"online": True, "values": {"brightness": 0, "state": False}}
            r = asyncio.run(app.control("d1", app.ControlBody(code="brightness", value="down")))
            self.assertTrue(r["unchanged"])                 # already off: nothing to do
            app._status_cache["d1"] = {"online": True, "values": {"brightness": 70, "state": False}}
            self.assertIsNone(app._bright_step("d1", "brightness", "down"))                # off: "-" leaves it off
            self.assertEqual(app._bright_step("d1", "brightness", "up"), ("state", True))  # off: "+" switches on
            app.DEVICES["d1"]["controls"] = app.DEVICES["d1"]["controls"][:1]              # no switch at all
            app.DEVICES["d1"]["_ctl"] = {"brightness": app.DEVICES["d1"]["controls"][0]}
            app._status_cache["d1"] = {"online": True, "values": {"brightness": 0}}
            self.assertEqual(app._bright_step("d1", "brightness", "down"), ("brightness", 0))   # off, not 1%
            app._channel_dimrange["d1"] = {"brightness": [20, 80]}                       # a dim window, no switch
            app._status_cache["d1"] = {"online": True, "values": {"brightness": 20}}     # at its floor
            self.assertEqual(app._bright_step("d1", "brightness", "down"), ("brightness", 0))   # off, not the floor
        finally:
            app._mqtt_client = cli
            app.DEVICES.pop("d1", None)
            app._channel_dimrange.pop("d1", None)
            app._status_cache.pop("d1", None) if cache is None else app._status_cache.update(d1=cache)

    def test_a_state_stored_for_a_removed_device_is_not_mirrored_back(self):
        sent = []

        class Cli:
            def publish(self, topic, payload=None, **kw):
                sent.append(topic)
        cli = app._mqtt_client
        app._mqtt_client = Cli()
        try:
            app._mqtt_publish_state("ghost_sensor")                  # no device of that id: nothing may reach the retained mirror
            self.assertEqual(sent, [])
        finally:
            app._mqtt_client = cli

    def test_control_without_broker_is_503(self):
        import asyncio
        app.DEVICES["m1"] = {"id": "m1", "name": "m", "transport": "mqtt", "category": "switch",
                             "controls": [{"kind": "switch", "code": "power", "command_topic": "x/set"}]}
        app.DEVICES["m1"]["_ctl"] = {"power": app.DEVICES["m1"]["controls"][0]}
        cli = app._mqtt_client
        app._mqtt_client = None
        try:
            with self.assertRaises(app.HTTPException) as cm:
                asyncio.run(app.control("m1", app.ControlBody(code="power", value=True)))
            self.assertEqual(cm.exception.status_code, 503)
        finally:
            app._mqtt_client = cli
            app.DEVICES.pop("m1", None)





class Round15(unittest.TestCase):
    def test_rename_moves_timer_token(self):
        app.DEVICES["olddev"] = {"id": "olddev", "name": "o", "transport": "mqtt", "controls": [], "_ctl": {}}
        s = app._set_switch
        app._set_switch = lambda d, c, on: None
        try:
            app._schedule_deferred("inch|olddev/state", 60, "olddev", "state", False, "inching")
            app._migrate_device_key("olddev", "newdev")
            self.assertFalse(app._deferred_active("inch|olddev/state"))
            self.assertTrue(app._deferred_active("inch|newdev/state"))
            self.assertEqual(app._pending["inch|newdev/state"]["device"], "newdev")
        finally:
            app._cancel_deferred("inch|newdev/state"); app._cancel_deferred("inch|olddev/state")
            app._set_switch = s
            app.DEVICES.pop("olddev", None)

    def test_rename_moves_rooms_and_the_status(self):
        app.DEVICES["rn_old"] = {"id": "rn_old", "name": "o", "transport": "mqtt", "controls": [], "_ctl": {}}
        app._rooms.append({"id": "rn_room", "name": "R", "devices": ["rn_old", "other"]})
        app._status_cache["rn_old"] = {"online": True, "values": {"t": 1}}
        save, app._save_settings = app._save_settings, lambda: None
        try:
            app._migrate_device_key("rn_old", "rn_new")
            self.assertEqual(next(r for r in app._rooms if r["id"] == "rn_room")["devices"], ["rn_new", "other"])
            self.assertEqual(app._status_cache.get("rn_new", {}).get("values"), {"t": 1})
            self.assertNotIn("rn_old", app._status_cache)
        finally:
            app._save_settings = save
            app._rooms[:] = [r for r in app._rooms if r["id"] != "rn_room"]
            for k in ("rn_old", "rn_new"):
                app.DEVICES.pop(k, None)
                app._status_cache.pop(k, None)

    def test_inching_is_armed_after_a_turn_on(self):
        app._autos["ai/p"] = {"inching_sec": 30}
        try:
            app._arm_inching("ai", "p")
            self.assertTrue(app._deferred_active("inch|ai/p"))
            self.assertIs(app._pending["inch|ai/p"]["value"], False)       # the auto-OFF
        finally:
            app._cancel_deferred("inch|ai/p")
            app._autos.pop("ai/p", None)

    def test_set_automation_is_strict(self):
        app.DEVICES["sa"] = {"id": "sa", "name": "s", "transport": "mqtt",
                             "controls": [{"kind": "switch", "code": "power"}]}
        app.DEVICES["sa"]["_ctl"] = {"power": app.DEVICES["sa"]["controls"][0]}
        try:
            for body, code in ((app.AutoBody(schedule=[{"time": "07:00", "days": [0], "action": "on"}]), "power"),
                               (app.AutoBody(schedule=[{"time": "07:00", "action": "of"}]), "power"),
                               (app.AutoBody(inching_sec=60), "nope")):
                with self.assertRaises(app.HTTPException):
                    app.set_automation("sa", code, body)
        finally:
            app.DEVICES.pop("sa", None)


class AutoOffFromTheDeviceWindow(unittest.TestCase):
    """The device window reads the channel (GET) and writes only the auto-off seconds back (POST) with the schedule it read."""
    def test_get_then_post_keeps_the_schedule_and_the_bounds_are_the_tabs(self):
        app.DEVICES["ao"] = {"id": "ao", "name": "s", "transport": "mqtt",
                             "controls": [{"kind": "switch", "code": "power"}]}
        app.DEVICES["ao"]["_ctl"] = {"power": app.DEVICES["ao"]["controls"][0]}
        rows = [{"time": "07:00", "days": [1, 2, 3], "action": "on"}]
        save = app._save_settings
        app._save_settings = lambda *a, **k: None
        app._autos["ao/power"] = {"inching_sec": 0, "schedule": rows}
        try:
            cur = app.get_automation("ao", "power")
            app.set_automation("ao", "power", app.AutoBody(inching_sec=90, schedule=cur["schedule"]))
            got = app.get_automation("ao", "power")
            self.assertEqual(got["inching_sec"], 90)
            self.assertEqual(got["schedule"], rows)                        # the schedule survived
            app.set_automation("ao", "power", app.AutoBody(inching_sec=7 * 86400, schedule=got["schedule"]))
            self.assertEqual(app.get_automation("ao", "power")["inching_sec"], 7 * 86400)
            with self.assertRaises(app.HTTPException):
                app.set_automation("ao", "power", app.AutoBody(inching_sec=7 * 86400 + 1, schedule=got["schedule"]))
            self.assertEqual(app.get_automation("ao", "power")["schedule"], rows)
        finally:
            app._cancel_deferred("inch|ao/power")
            app._autos.pop("ao/power", None)
            app.DEVICES.pop("ao", None)
            app._save_settings = save


class Round17(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self._s, self._a = app._set_switch, app._arm_inching
        app._set_switch = lambda d, c, on: self.calls.append(("set", on))
        app._arm_inching = lambda d, c: self.calls.append(("arm", c))
        app.DEVICES["hh"] = {"id": "hh", "name": "h", "transport": "mqtt",
                             "controls": [{"kind": "switch", "code": "state"}]}
        app.DEVICES["hh"]["_ctl"] = {"state": app.DEVICES["hh"]["controls"][0]}

    def tearDown(self):
        app._set_switch, app._arm_inching = self._s, self._a
        app._cancel_deferred("sched|hh/state")
        app.DEVICES.pop("hh", None)

    def test_retried_schedule_on_arms_auto_off(self):
        app._schedule_deferred("sched|hh/state", 60, "hh", "state", True, "schedule retry")
        app._fire_deferred("sched|hh/state", app._pending_handles["sched|hh/state"])
        self.assertEqual(self.calls, [("set", True), ("arm", "state")])

    def test_one_retry_slot_per_channel(self):
        app._schedule_deferred("sched|hh/state", 60, "hh", "state", True, "schedule retry")
        app._schedule_deferred("sched|hh/state", 60, "hh", "state", False, "schedule retry")
        self.assertFalse(app._pending["sched|hh/state"]["value"])       # the later row won

    def test_vanished_channel_retry_dropped(self):
        app._schedule_deferred("sched|hh/gone", 60, "hh", "gone", True, "schedule retry")
        app._fire_deferred("sched|hh/gone", app._pending_handles["sched|hh/gone"])
        self.assertEqual(self.calls, [])
        self.assertFalse(app._deferred_active("sched|hh/gone"))

    def test_any_actuation_cancels_a_schedule_retry(self):
        app._schedule_deferred("sched|hh/state", 60, "hh", "state", True, "schedule retry")
        g = app._mqtt_generic_publish_set
        app._mqtt_generic_publish_set = lambda *a, **k: None
        try:
            app._apply_value("hh", "state", False, "switch")    # e.g. an OFF from a wall button binding
            self.assertFalse(app._deferred_active("sched|hh/state"))
        finally:
            app._mqtt_generic_publish_set = g

    def test_failed_actuation_keeps_the_retry(self):
        app._schedule_deferred("sched|hh/state", 60, "hh", "state", True, "schedule retry")
        g = app._mqtt_generic_publish_set

        def down(*a, **k):
            raise RuntimeError("mqtt publish failed (rc=4)")
        app._mqtt_generic_publish_set = down
        try:
            with self.assertRaises(RuntimeError):
                app._apply_value("hh", "state", False, "switch")
            self.assertTrue(app._deferred_active("sched|hh/state"))   # nothing was delivered
        finally:
            app._mqtt_generic_publish_set = g


class Clock(unittest.TestCase):
    def test_clock_texts(self):
        t = dt.datetime(2026, 7, 27, 9, 5).timetuple()
        self.assertEqual(app.clock_text(t, "en"), ("09:05", "Mon 27 July"))
        self.assertEqual(app.clock_text(t, "ru")[1], f"{app._server_words('ru')['Mon']} 27 {app._server_words('ru')['July']}")
        self.assertEqual(app.clock_text(t, "xx")[1], "Mon 27 July")


class StoreRegistry(unittest.TestCase):
    def test_every_store_moves_its_device_keys_and_names_them_for_the_audit(self):
        import copy
        import json
        old, new = "rg_old", "rg_new"
        sample = {"names": {old: "Old"}, "channel_names": {old: {"a": "A"}}, "channel_dimrange": {old: {"b": [1, 9]}},
                  "bindings": {old: {"btn": {"single": {"target": old, "action": "toggle", "code": "state",
                                                        "conditions": [{"device": old}]}}}},
                  "favorites": [{"device": old, "code": "state"}],
                  "scenes": [{"id": "s", "name": "S", "actions": [{"device": old, "code": "state", "value": False}]}], "rooms": [{"id": "r", "name": "R", "devices": [old]}],
                  "tab_order": {"t": [old]}, "tile_sizes": {"t": {old: {"w": 1}}}, "room_sensors": {"r": {"temperature": old + "/temperature"}},
                  "automations": {old + "/state": {"schedule": []}}, "rules_disabled": {f"b|{old}|btn|single"}, "house": {"lang": "en"},
                  "aliases": {old: ["rg_older"]}, "serves": {old: "r"}, "kinds": {old: "Light"},
                  "tabs": {old: "switch"}}
        no_devices = {"house", "aliases"}                     # no device key (aliases keeps former ids on purpose)
        self.assertEqual(set(sample), set(app._STORES), "a new store needs a row here")
        self.assertEqual(set(app._STORES) | {"_version"}, app._CORE_SECTIONS)
        keep = {k: getattr(app, s["var"]) for k, s in app._STORES.items()}
        save, app._save_settings = app._save_settings, lambda: None
        try:
            for k, s in app._STORES.items():
                setattr(app, s["var"], copy.deepcopy(sample[k]))
            places = app._audit_orphan_refs().get(old, [])
            for k, s in ((k, s) for k, s in app._STORES.items() if k not in no_devices):
                self.assertTrue(s["migrate"] and s["refs"], k)
                self.assertTrue(any(p.split(":")[0] in {r[0] for r in s["refs"](sample[k])} for p in places), k)
            app.migrate_device_key(old, new)
            for k, s in ((k, s) for k, s in app._STORES.items() if k not in no_devices):
                text = json.dumps(s["save"](getattr(app, s["var"])))
                self.assertNotIn(old, text, k)
                self.assertIn(new, text, k)
        finally:
            app._save_settings = save
            for k, s in app._STORES.items():
                setattr(app, s["var"], keep[k])

    def test_a_binding_without_a_target_is_dropped_at_start_not_a_crash(self):
        import json
        import subprocess
        root = tempfile.mkdtemp()
        shutil.copytree(_FIX, root, dirs_exist_ok=True)
        with open(os.path.join(root, "settings.json"), "w") as f:
            json.dump({"bindings": {"x": {"c": {"g": {"action": "on"}, "h": {"action": "on", "target": 5},
                                                "ok": {"action": "on", "target": "y"}}}}}, f)
        code = "import app, json; print(json.dumps(app._bindings))"
        r = subprocess.run([sys.executable, "-c", code], cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           env={**os.environ, "HOME_STACK_ROOT": root}, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        self.assertEqual(json.loads(r.stdout.strip().splitlines()[-1]), {"x": {"c": {"ok": {"action": "on", "target": "y"}}}})


class TileSizes(unittest.TestCase):
    """A wide height (h) and a narrow one (hn) are kept apart: a save or a reset of one keeps the other."""
    def setUp(self):
        self.keep, app._tile_sizes = app._tile_sizes, {}
        self.save, app._save_settings = app._save_settings, lambda: None
        app.DEVICES.setdefault("ts_dev", {"id": "ts_dev", "name": "T", "controls": []})

    def tearDown(self):
        app._tile_sizes, app._save_settings = self.keep, self.save
        app.DEVICES.pop("ts_dev", None)

    def put(self, **kw):
        return app.put_tile_size("t", app.TileSizeBody(device="ts_dev", **kw))

    def stored(self):
        return app._tile_sizes.get("t", {}).get("ts_dev")

    def test_wide_and_narrow_heights_are_independent(self):
        self.put(w=2, h=300, col=-1)
        self.put(w=2, h=300, col=-1, hn=180)
        self.assertEqual(self.stored(), {"w": 2, "h": 300, "col": -1, "hn": 180})
        self.put(w=2, h=0, col=-1)                                    # the wide reset: hn stays
        self.assertEqual(self.stored(), {"w": 2, "h": 0, "col": -1, "hn": 180})
        self.put(w=2, h=250, col=-1, hn=0)                            # the narrow reset: h stays
        self.assertEqual(self.stored(), {"w": 2, "h": 250, "col": -1})

    def test_an_old_client_without_hn_keeps_it(self):
        self.put(w=1, h=0, col=-1, hn=120)
        r = self.put(w=1, h=200, col=0)                               # w/h/col only, as a client before hn sends
        self.assertEqual((self.stored()["hn"], r["hn"]), (120, 120))

    def test_all_zero_drops_the_entry_and_hn_is_clamped(self):
        self.put(w=0, h=0, col=-1, hn=9999)
        self.assertEqual(self.stored()["hn"], 2000)
        self.put(w=0, h=0, col=-1, hn=0)
        self.assertNotIn("t", app._tile_sizes)

    def test_wide_and_narrow_pinned_columns_are_independent(self):
        self.put(w=1, col=4)
        self.put(w=1, col=4, cn=0)
        self.assertEqual(self.stored(), {"w": 1, "h": 0, "col": 4, "cn": 0})
        r = self.put(w=1, col=2)                                      # a wide drop: the narrow pin stays
        self.assertEqual((self.stored(), r["cn"]), ({"w": 1, "h": 0, "col": 2, "cn": 0}, 0))
        self.put(w=0, col=-1)                                         # the wide reset: only cn is left, the entry stays
        self.assertEqual(self.stored(), {"w": 0, "h": 0, "col": -1, "cn": 0})
        self.put(w=0, col=-1, cn=-1)                                  # the narrow reset: nothing left
        self.assertNotIn("t", app._tile_sizes)
