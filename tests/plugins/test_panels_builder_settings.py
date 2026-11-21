"""The panel builder's snap distance: a setting of the panels plug-in (section panels_builder), read by the builder and
changed on the dashboard's Panels page by the house key."""
import json
import os
import pathlib
import sys

import pytest
from fastapi.testclient import TestClient

import app as core

me = sys.modules["yashome_plugins.panels"]
HOUSE = {"Authorization": "Bearer " + os.environ["DASHBOARD_TOKEN"]}
HERE = pathlib.Path(me.__file__).parent
URL = "/api/panels/builder-settings"


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(core, "_save_settings", lambda: None)
    monkeypatch.setitem(me._builder_cfg, "snap_px", 6)


def test_the_default_and_a_change_with_the_house_key():
    c = TestClient(core.app)
    assert c.get(URL, headers=HOUSE).json() == {"snap_px": 6}
    r = c.patch(URL, headers=HOUSE, json={"snap_px": 10})
    assert r.status_code == 200 and r.json() == {"snap_px": 10}
    assert core.SETTINGS_SECTIONS["panels_builder"]() == {"snap_px": 10}
    assert c.get(URL, headers=HOUSE).json() == {"snap_px": 10}


def test_a_bad_value_is_refused_and_the_old_one_stays():
    c = TestClient(core.app)
    assert c.patch(URL, headers=HOUSE, json={"snap_px": 10}).status_code == 200
    for bad in (1, 21):
        assert c.patch(URL, headers=HOUSE, json={"snap_px": bad}).status_code == 400
    for bad in (True, "6", 6.5):
        assert c.patch(URL, headers=HOUSE, json={"snap_px": bad}).status_code == 422
    assert c.get(URL, headers=HOUSE).json() == {"snap_px": 10}


def test_only_the_house_key_changes_it():
    c = TestClient(core.app)
    assert c.patch(URL, json={"snap_px": 8}).status_code in (401, 403)
    assert c.patch(URL, headers={"Authorization": "Bearer ypk_nope"}, json={"snap_px": 8}).status_code in (401, 403)
    assert me._builder_cfg["snap_px"] == 6


@pytest.mark.parametrize("stored", ["x", 99, True, 1, None, [4]])
def test_a_stored_bad_value_loads_as_the_default(monkeypatch, stored):
    monkeypatch.setattr(core, "cfg_section", lambda key, default: {"snap_px": stored}, raising=False)
    me._builder_cfg["snap_px"] = 12
    me._load_builder_cfg()
    assert me._builder_cfg["snap_px"] == 6


def test_a_stored_good_value_loads(monkeypatch):
    monkeypatch.setattr(core, "cfg_section", lambda key, default: {"snap_px": 14}, raising=False)
    me._load_builder_cfg()
    assert me._builder_cfg["snap_px"] == 14


def test_the_builder_s_snap_setting_has_its_help_and_its_russian_text():
    ui = (HERE / "ui.js").read_text(encoding="utf-8")
    builder = (HERE / "static" / "builder.html").read_text(encoding="utf-8")
    assert "id: 'builder.snap'" in ui and "sel: '#bsSnap'" in ui and 'id="bsSnap"' in builder and 'id="pn-snap"' not in ui
    words = json.loads((HERE / "i18n.json").read_text(encoding="utf-8"))
    line = next(x for x in ui.splitlines() if "id: 'builder.snap'" in x)
    title = line.split("title: '")[1].split("'")[0]
    text = line.split("text: '")[1].rsplit("'", 1)[0]
    assert all(words[lang].get(title) and words[lang].get(text) and words[lang].get("Snap distance") for lang in ("ru", "he"))
