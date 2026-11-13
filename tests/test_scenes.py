"""Scenes and a room's "all lights off": a run sends exactly the listed commands through control(), an empty scene sends
nothing, a device that is gone is skipped and named, a refusing channel does not stop the others. control() is replaced
here: no device is ever actuated."""
import atexit
import os
import shutil
import sys
import tempfile
import unittest

if "app" not in sys.modules:
    _FIX = tempfile.mkdtemp(prefix="yashome-test-")
    atexit.register(shutil.rmtree, _FIX, ignore_errors=True)
    shutil.copytree(os.path.join(os.path.dirname(__file__), "fixtures"), _FIX, dirs_exist_ok=True)
    os.environ["HOME_STACK_ROOT"] = _FIX
    os.environ.pop("HOUSE_ROOT", None)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import app  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

TOKEN = "scenes-test-token-0123456789"
SW = lambda code="state", **k: {"kind": "switch", "code": code, **k}     # noqa: E731
DEVS = {
    "lamp": {"id": "lamp", "name": "Lamp", "category": "light", "controls": [SW()]},
    "dimmer": {"id": "dimmer", "name": "Dimmer", "category": "other",
               "controls": [SW("state"), {"kind": "bright", "code": "bright", "min": 0, "max": 100}]},
    "wall": {"id": "wall", "name": "Wall", "category": "light", "controls": [SW("l1"), SW("l2"), SW("mute")]},
    "plug": {"id": "plug", "name": "Plug", "category": "switch", "controls": [SW()]},
    "tv": {"id": "tv", "name": "TV", "category": "tv", "controls": [SW()]},
}


class Scenes(unittest.TestCase):
    def setUp(self):
        self.old, app.DASHBOARD_TOKEN = app.DASHBOARD_TOKEN, TOKEN
        self.c = TestClient(app.app)
        self.h = {"Authorization": "Bearer " + TOKEN}
        self.save, app._save_settings = app._save_settings, lambda: None
        self.keep = (list(app._scenes), list(app._rooms), dict(app._kinds), app.control, dict(app._serves))
        app._serves.clear()
        app._scenes[:] = []
        app._rooms[:] = [{"id": "r1", "name": "Living", "devices": ["lamp", "dimmer", "wall", "plug", "tv", "ghost"]},
                         {"id": "r2", "name": "Empty", "devices": ["plug"]}]
        self.added = [k for k in DEVS if k not in app.DEVICES]
        for d in DEVS.values():
            app.DEVICES[d["id"]] = d
        self.sent, self.refuse = [], set()

        async def fake(dev_id, body):
            if (dev_id, body.code) in self.refuse:
                raise HTTPException(409, "offline")
            self.sent.append((dev_id, body.code, body.value, body.source))
            return {"ok": True}
        app.control = fake

    def tearDown(self):
        app._save_settings = self.save
        app._scenes[:], app._rooms[:] = self.keep[0], self.keep[1]
        app._kinds.clear()
        app._kinds.update(self.keep[2])
        app.control = self.keep[3]
        app._serves.clear()
        app._serves.update(self.keep[4])
        app.DASHBOARD_TOKEN = self.old
        for k in self.added:
            app.DEVICES.pop(k, None)

    def make(self, name, actions):
        r = self.c.post("/api/scenes", json={"name": name, "actions": actions}, headers=self.h)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["scene"]

    def test_a_scene_sends_exactly_its_commands_in_order(self):
        s = self.make("Night", [{"device": "lamp", "code": "state", "value": False},
                                {"device": "plug", "code": "state", "value": True}])
        r = self.c.post(f"/api/scenes/{s['id']}/run", headers=self.h).json()
        self.assertEqual(self.sent, [("lamp", "state", False, "scene"), ("plug", "state", True, "scene")])
        self.assertEqual((r["ok"], r["sent"], r["errors"]), (True, 2, []))

    def test_an_empty_scene_does_nothing(self):
        s = self.make("Nothing", [])
        r = self.c.post(f"/api/scenes/{s['id']}/run", headers=self.h).json()
        self.assertEqual((self.sent, r["sent"], r["errors"]), ([], 0, []))

    def test_an_unknown_device_is_skipped_and_named(self):
        s = self.make("Mixed", [{"device": "gone", "code": "state", "value": True}, {"device": "lamp", "code": "state", "value": True}])
        r = self.c.post(f"/api/scenes/{s['id']}/run", headers=self.h).json()
        self.assertEqual(self.sent, [("lamp", "state", True, "scene")])
        self.assertEqual(r["errors"], [{"device": "gone", "code": "state", "error": "unknown device"}])
        self.assertFalse(r["ok"])

    def test_a_refusing_channel_does_not_stop_the_rest(self):
        s = self.make("Two", [{"device": "lamp", "code": "state", "value": False}, {"device": "plug", "code": "state", "value": False}])
        self.refuse.add(("lamp", "state"))
        r = self.c.post(f"/api/scenes/{s['id']}/run", headers=self.h).json()
        self.assertEqual(self.sent, [("plug", "state", False, "scene")])
        self.assertEqual([e["device"] for e in r["errors"]], ["lamp"])

    def test_crud_names_and_limits(self):
        s = self.make("A", [{"device": "lamp", "code": "state", "value": True}, {"device": "lamp", "code": "state", "value": False}])
        self.assertEqual(len(s["actions"]), 1)                       # one command per channel
        self.assertEqual(self.c.post("/api/scenes", json={"name": "a", "actions": []}, headers=self.h).status_code, 409)
        self.assertEqual(self.c.post("/api/scenes", json={"name": " ", "actions": []}, headers=self.h).status_code, 400)
        r = self.c.put(f"/api/scenes/{s['id']}", json={"name": "B", "actions": []}, headers=self.h)
        self.assertEqual(r.json()["scene"]["name"], "B")
        self.assertEqual(self.c.get("/api/scenes", headers=self.h).json(), [{"id": s["id"], "name": "B", "actions": []}])
        self.assertEqual(self.c.delete(f"/api/scenes/{s['id']}", headers=self.h).status_code, 200)
        self.assertEqual(self.c.post("/api/scenes/nope/run", headers=self.h).status_code, 404)
        big = [{"device": "d", "code": str(i), "value": True} for i in range(app.SCENE_ACTIONS_MAX + 1)]
        self.assertEqual(self.c.post("/api/scenes", json={"name": "Big", "actions": big}, headers=self.h).status_code, 400)

    def test_a_known_device_takes_only_its_switch_channels(self):
        bad = lambda acts: self.c.post("/api/scenes", json={"name": "X", "actions": acts}, headers=self.h)    # noqa: E731
        r = bad([{"device": "dimmer", "code": "bright", "value": True}])
        self.assertEqual((r.status_code, r.json()["detail"]), (400, "scenes support only switch channels"))
        r = bad([{"device": "lamp", "code": "nope", "value": True}])
        self.assertEqual((r.status_code, r.json()["detail"]), (400, "target has no code 'nope'"))
        s = self.make("Ok", [{"device": "gone", "code": "whatever", "value": True}])         # a missing device stays as is
        self.assertEqual(s["actions"], [{"device": "gone", "code": "whatever", "value": True}])
        r = self.c.put(f"/api/scenes/{s['id']}", json={"name": "Ok", "actions": [{"device": "dimmer", "code": "bright", "value": False}]},
                       headers=self.h)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.c.get("/api/scenes", headers=self.h).json()[0]["actions"][0]["device"], "gone")

    def test_the_cleaner_drops_junk(self):
        got = app._clean_scenes([{"id": "x", "name": "N", "actions": [{"device": "a", "code": "b", "value": True}, {"device": 1}, "z"]},
                                 {"name": "no id"}, 5])
        self.assertEqual(got, [{"id": "x", "name": "N", "actions": [{"device": "a", "code": "b", "value": True}]}])

    def test_lights_off_hits_only_the_lights_of_the_room(self):
        r = self.c.post("/api/rooms/r1/lights_off", headers=self.h).json()
        self.assertEqual(sorted(self.sent), sorted([("lamp", "state", False, "room"), ("dimmer", "state", False, "room"),
                                                    ("wall", "l1", False, "room"), ("wall", "l2", False, "room")]))
        self.assertEqual([e["device"] for e in r["errors"]], [])
        self.assertEqual(self.c.post("/api/rooms/none/lights_off", headers=self.h).status_code, 404)

    def test_a_room_without_lights_sends_nothing_and_a_kind_makes_a_light(self):
        self.c.post("/api/rooms/r2/lights_off", headers=self.h)
        self.assertEqual(self.sent, [])
        app._kinds["plug"] = "Light"
        self.c.post("/api/rooms/r2/lights_off", headers=self.h)
        self.assertEqual(self.sent, [("plug", "state", False, "room")])

    def test_the_owners_kind_wins_over_the_light_guess(self):
        app._kinds["lamp"] = "Smart plug"             # category light, but the owner says it is a plug
        app._kinds["wall"] = "Switch or relay"
        app._kinds["plug"] = "Light"                  # category switch, but the owner says it is a light
        app._rooms.append({"id": "r3", "name": "Plugs", "devices": ["lamp", "wall"]})
        self.c.post("/api/rooms/r1/lights_off", headers=self.h)
        self.assertEqual(sorted(self.sent), [("dimmer", "state", False, "room"), ("plug", "state", False, "room")])
        self.assertEqual(app.room_light_actions("r3"), [])

    def test_lights_off_goes_by_the_room_a_light_serves(self):
        app._serves["lamp"] = "r2"                    # stands in r1 (Living), serves r2: the r2 tab shows it, the r1 tab does not
        self.c.post("/api/rooms/r1/lights_off", headers=self.h)
        self.assertNotIn("lamp", [s[0] for s in self.sent])
        self.sent.clear()
        self.c.post("/api/rooms/r2/lights_off", headers=self.h)
        self.assertEqual(self.sent, [("lamp", "state", False, "room")])


if __name__ == "__main__":
    unittest.main()
