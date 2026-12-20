"""A channel's auto-off on the server: it goes only by its own delete or by a write that sets 0, and such a
write is logged at WARNING with the route and who sent it. Fixtures only: no broker, no device."""
import os
import shutil
import sys
import tempfile
import atexit
import unittest

_FIX = tempfile.mkdtemp(prefix="yashome-test-")
atexit.register(shutil.rmtree, _FIX, ignore_errors=True)
shutil.copytree(os.path.join(os.path.dirname(__file__), "fixtures"), _FIX, dirs_exist_ok=True)
os.environ["HOME_STACK_ROOT"] = _FIX
os.environ.pop("HOUSE_ROOT", None)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import app  # noqa: E402

REQ = type("Req", (), {"headers": {"authorization": "Bearer " + app.DASHBOARD_TOKEN, "referer": "http://house/#auto",
                                   "user-agent": "TestBrowser"},
                       "client": type("C", (), {"host": "192.0.2.7"})()})()
EVERY_DAY = [1, 2, 3, 4, 5, 6, 7]


class AutoOffKept(unittest.TestCase):
    def setUp(self):
        dev = {"id": "bw", "name": "Boiler", "transport": "mqtt", "controls": [{"kind": "switch", "code": "state"}]}
        dev["_ctl"] = {"state": dev["controls"][0]}
        app.DEVICES["bw"] = dev
        self._save = app._save_settings
        app._save_settings = lambda *a, **k: None

    def tearDown(self):
        app._cancel_deferred("inch|bw/state")
        app._autos.pop("bw/state", None)
        app.DEVICES.pop("bw", None)
        app._save_settings = self._save

    def _set(self, inching, sched):
        app._autos["bw/state"] = {"inching_sec": inching, "schedule": [{"time": t, "days": EVERY_DAY, "action": a} for t, a in sched]}

    def _post(self, **kw):
        return app.set_automation("bw", "state", app.AutoBody(**kw), REQ)

    def _delete(self, rid):
        return app.rule_delete(app.RuleIdBody(id=rid), REQ)

    def _got(self):
        return app.get_automation("bw", "state")

    def test_deleting_a_schedule_row_keeps_the_auto_off_with_and_without_rows_left(self):
        self._set(1800, [("15:00", "on"), ("15:30", "off")])
        with self.assertNoLogs(app.log, "WARNING"):
            self._delete("a|bw/state|sched|15:00|on")
            self.assertEqual(self._got()["inching_sec"], 1800)
            self._delete("a|bw/state|sched|15:30|off")               # the last row: the channel keeps its auto-off
        self.assertEqual(self._got(), {"inching_sec": 1800, "schedule": []})
        self.assertIn("a|bw/state|inch", {r["id"] for r in app._project_rules()})

    def test_deleting_the_auto_off_itself_removes_it_and_says_so(self):
        self._set(1800, [("15:00", "on")])
        with self.assertLogs(app.log, "WARNING") as cm:
            self._delete("a|bw/state|inch")
        self.assertEqual(self._got()["inching_sec"], 0)
        self.assertEqual(len(self._got()["schedule"]), 1)            # the schedule stays
        line = "\n".join(cm.output)
        self.assertIn("auto-off 1800s removed by POST /api/rules/delete a|bw/state|inch", line)
        self.assertIn("from 192.0.2.7, page http://house/#auto, agent TestBrowser", line)

    def test_a_schedule_only_write_keeps_the_auto_off(self):
        self._set(1800, [("15:00", "on")])
        with self.assertNoLogs(app.log, "WARNING"):
            self._post(schedule=[{"time": "06:00", "action": "on"}])
        self.assertEqual(self._got()["inching_sec"], 1800)
        self.assertEqual(self._got()["schedule"], [{"time": "06:00", "days": EVERY_DAY, "action": "on"}])

    def test_an_auto_off_only_write_keeps_the_schedule_on_a_channel_with_and_without_one(self):
        self._set(1800, [("15:00", "on")])
        self._post(inching_sec=600)
        self.assertEqual(self._got(), {"inching_sec": 600, "schedule": [{"time": "15:00", "days": EVERY_DAY, "action": "on"}]})
        app._autos.pop("bw/state", None)
        self._post(inching_sec=600)
        self.assertEqual(self._got(), {"inching_sec": 600, "schedule": []})

    def test_a_write_that_takes_the_auto_off_to_zero_is_a_warning_with_the_route(self):
        for sched in ([("15:00", "on")], []):
            self._set(1800, sched)
            with self.assertLogs(app.log, "WARNING") as cm:
                self._post(inching_sec=0)
            self.assertEqual(self._got()["inching_sec"], 0)
            self.assertIn("bw/state: auto-off 1800s removed by POST /api/automation/bw/state (from 192.0.2.7", "\n".join(cm.output))

    def test_no_warning_when_there_was_no_auto_off_and_a_core_call_has_no_request(self):
        self._set(0, [("07:00", "on")])
        with self.assertNoLogs(app.log, "WARNING"):
            self._post(inching_sec=0, schedule=[{"time": "07:00", "action": "on"}])
        self._set(60, [])
        with self.assertLogs(app.log, "WARNING") as cm:
            app.set_automation("bw", "state", app.AutoBody(inching_sec=0))
        self.assertIn("no request", "\n".join(cm.output))


if __name__ == "__main__":
    unittest.main()
