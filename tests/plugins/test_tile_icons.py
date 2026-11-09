"""A widget may carry an icon from the known set: on Android any widget, on an ESP screen a toggle, dimmer, button or
sensor; an unknown icon, an icon on an ESP label or on the knob is refused."""
import os
import sys

import pytest
from fastapi.testclient import TestClient

import app as core

me = sys.modules["yashome_plugins.panels"]
HOUSE = {"Authorization": "Bearer " + os.environ["DASHBOARD_TOKEN"]}


@pytest.fixture
def c(monkeypatch):
    monkeypatch.setattr(me, "_layouts", {"tab": {"hw": "android", "w": 1024, "h": 600, "widgets": []},
                                         "esp": {"hw": "waveshare7", "w": 800, "h": 480, "widgets": []},
                                         "knob": {"hw": "knob128", "w": 240, "h": 240, "widgets": []}})
    monkeypatch.setattr(me, "_save_layouts", lambda: None)
    monkeypatch.setattr(me, "_publish", lambda name: None)
    yield TestClient(core.app)


def tile(icon, wtype="label"):
    return {"widgets": [{"id": "t", "type": wtype, "x": 0, "y": 40, "w": 100, "h": 60, "text": "Lamp", "icon": icon}]}


def test_a_known_icon_on_an_android_tile(c):
    assert c.put("/api/panels/tab/layout", headers=HOUSE, json=tile("bulb")).status_code == 200
    assert c.get("/api/panels/tab/layout", headers=HOUSE).json()["widgets"][0]["icon"] == "bulb"


def test_an_icon_on_an_esp_toggle_dimmer_button_or_sensor(c):
    for wtype in ("toggle", "dimmer", "button", "sensor"):
        assert c.put("/api/panels/esp/layout", headers=HOUSE, json=tile("fan", wtype)).status_code == 200, wtype
        assert c.get("/api/panels/esp/layout", headers=HOUSE).json()["widgets"][0]["icon"] == "fan"


def test_an_unknown_icon_or_one_on_an_esp_label_or_the_knob_is_refused(c):
    assert c.put("/api/panels/tab/layout", headers=HOUSE, json=tile("rocket")).status_code == 400
    assert c.put("/api/panels/esp/layout", headers=HOUSE, json=tile("bulb")).status_code == 400
    assert c.put("/api/panels/esp/layout", headers=HOUSE, json=tile("rocket", "toggle")).status_code == 400
    r = c.put("/api/panels/knob/layout", headers=HOUSE, json=tile("bulb", "toggle"))
    assert r.status_code == 400 and "icon" in r.json()["detail"]


def test_the_server_the_view_and_the_esp_generator_know_the_same_icons():
    import json
    import re
    here = os.path.dirname(me.__file__)
    src = open(os.path.join(here, "static", "widgets.js"), encoding="utf-8").read()
    block = re.search(r"const TILE_ICONS = (\{.*?\n *\});", src, re.S).group(1)
    assert set(json.loads(block)) == me._TILE_ICONS
    sys.path.insert(0, os.path.join(here, "firmware"))
    import gen
    assert set(gen.TILE_ICONS) == me._TILE_ICONS and set(gen.ICON_TYPES) == me._ESP_ICON_TYPES
    assert all(os.path.isfile(os.path.join(here, "firmware", "icons", f"tile_{k}.png")) for k in gen.TILE_ICONS)
