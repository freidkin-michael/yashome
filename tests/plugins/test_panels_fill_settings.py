"""The builder's fill from a room and templates: the gap and tile width are a setting of the panels plug-in (section
panels_fill), the templates are plain data (static/templates.json), and the server rule the builder mirrors is checked."""
import json
import os
import pathlib
import re
import sys

import pytest
from fastapi.testclient import TestClient

import app as core

me = sys.modules["yashome_plugins.panels"]
HOUSE = {"Authorization": "Bearer " + os.environ["DASHBOARD_TOKEN"]}
HERE = pathlib.Path(me.__file__).parent
URL = "/api/panels/fill-settings"


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(core, "_save_settings", lambda: None)
    monkeypatch.setitem(me._fill_cfg, "gap_px", 10)
    monkeypatch.setitem(me._fill_cfg, "tile_px", 180)
    monkeypatch.setattr(me, "_layouts", {})
    monkeypatch.setattr(me, "_publish", lambda name: None)
    monkeypatch.setattr(me, "_clear_retained", lambda name: 0)


def test_the_default_and_a_change_with_the_house_key():
    c = TestClient(core.app)
    assert c.get(URL, headers=HOUSE).json() == {"gap_px": 10, "tile_px": 180}
    r = c.patch(URL, headers=HOUSE, json={"gap_px": 20})
    assert r.status_code == 200 and r.json() == {"gap_px": 20, "tile_px": 180}
    assert core.SETTINGS_SECTIONS["panels_fill"]() == {"gap_px": 20, "tile_px": 180}
    assert c.patch(URL, headers=HOUSE, json={"tile_px": 260}).json() == {"gap_px": 20, "tile_px": 260}
    assert c.get(URL, headers=HOUSE).json() == {"gap_px": 20, "tile_px": 260}


def test_a_bad_value_is_refused_and_the_old_one_stays():
    c = TestClient(core.app)
    assert c.patch(URL, headers=HOUSE, json={"gap_px": 12}).status_code == 200
    for bad in ({"gap_px": -1}, {"gap_px": 41}, {"tile_px": 100}, {"tile_px": 401}, {}, {"gap_px": 8, "tile_px": 401}):
        assert c.patch(URL, headers=HOUSE, json=bad).status_code == 400, bad
    for bad in ({"gap_px": True}, {"gap_px": "6"}, {"tile_px": 180.5}):
        assert c.patch(URL, headers=HOUSE, json=bad).status_code == 422, bad
    assert c.get(URL, headers=HOUSE).json() == {"gap_px": 12, "tile_px": 180}


def test_only_the_house_key_changes_it():
    c = TestClient(core.app)
    assert c.patch(URL, json={"gap_px": 8}).status_code in (401, 403)
    assert c.patch(URL, headers={"Authorization": "Bearer ypk_nope"}, json={"gap_px": 8}).status_code in (401, 403)
    assert me._fill_cfg["gap_px"] == 10


@pytest.mark.parametrize("stored", ["x", 99, True, -1, None, [4]])
def test_a_stored_bad_value_loads_as_the_default(monkeypatch, stored):
    monkeypatch.setattr(core, "cfg_section", lambda key, default: {"gap_px": stored, "tile_px": stored}, raising=False)
    me._fill_cfg.update(gap_px=12, tile_px=200)
    me._load_fill_cfg()
    assert me._fill_cfg == {"gap_px": 10, "tile_px": 180}


def test_a_stored_good_value_loads(monkeypatch):
    monkeypatch.setattr(core, "cfg_section", lambda key, default: {"gap_px": 0, "tile_px": 400}, raising=False)
    me._load_fill_cfg()
    assert me._fill_cfg == {"gap_px": 0, "tile_px": 400}


def _templates():
    return json.loads((HERE / "static" / "templates.json").read_text(encoding="utf-8"))["templates"]


def test_the_templates_are_data_the_builder_can_lay_out():
    ru = json.loads((HERE / "i18n.json").read_text(encoding="utf-8"))["ru"]
    tpls = _templates()
    assert [t["id"] for t in tpls] == ["clock_weather_4", "tv_remote", "room"]
    for t in tpls:
        assert ru.get(t["name"]), t["name"]
        for cells in (t.get("cells") or [], t.get("portrait") or []):
            for c in cells:
                assert c["type"] in me._WIDGET_TYPES, c
                assert all(0 <= c[k] <= 1 for k in "xywh"), c
                assert c["x"] + c["w"] <= 1 + 1e-9 and c["y"] + c["h"] <= 1 + 1e-9, c
                if c.get("text"):
                    assert ru.get(c["text"]), c
            for i, a in enumerate(cells):
                for b in cells[i + 1:]:
                    apart = a["x"] + a["w"] <= b["x"] + 1e-9 or b["x"] + b["w"] <= a["x"] + 1e-9 \
                        or a["y"] + a["h"] <= b["y"] + 1e-9 or b["y"] + b["h"] <= a["y"] + 1e-9
                    assert apart, (t["id"], a, b)
        assert t.get("fill") or t["cells"]


def test_the_builder_s_fill_settings_have_their_help_and_russian_text():
    ui = (HERE / "ui.js").read_text(encoding="utf-8")
    builder = (HERE / "static" / "builder.html").read_text(encoding="utf-8")
    words = json.loads((HERE / "i18n.json").read_text(encoding="utf-8"))
    for hid, sel in (("builder.fillgap", "#bsFillGap"), ("builder.filltile", "#bsFillTile")):
        assert f"id: '{hid}'" in ui and f"sel: '{sel}'" in ui and f'id="{sel[1:]}"' in builder and f'id="{sel[1:]}"' not in ui
        line = next(x for x in ui.splitlines() if f"id: '{hid}'" in x)
        title = line.split("title: '")[1].split("'")[0]
        text = line.split("text: '")[1].rsplit("'", 1)[0]
        assert all(words[lang].get(title) and words[lang].get(text) for lang in ("ru", "he")), hid
    assert all(words[lang].get(k) for lang in ("ru", "he") for k in ("Fill from a room", "gap", "tile width"))


def test_the_server_refuses_what_the_builder_never_places_on_an_esp_panel():
    c = TestClient(core.app)
    rm = {"id": "r1", "type": "remote", "x": 0, "y": 40, "w": 270, "h": 440}           # an unbound remote, as a template places it
    put = lambda w: c.put("/api/panels/esp7/layout", headers=HOUSE, json={"hw": "waveshare7", "widgets": [w]})  # noqa: E731
    assert put(rm).status_code == 200
    assert put({"id": "t1", "type": "touchmouse", "x": 0, "y": 40, "w": 270, "h": 440, "receiver": "rx1"}).status_code == 400


def test_the_builder_mirrors_the_servers_android_only_list():
    src = (HERE / "static" / "builder.html").read_text(encoding="utf-8")
    m = re.search(r"const SERVER_ANDROID_ONLY = \[([^\]]*)\]", src)
    assert m and set(re.findall(r"'([a-z]+)'", m.group(1))) == set(me._ANDROID_ONLY)


@pytest.mark.parametrize("orient", ["cells", "portrait"])
def test_every_template_cell_passes_the_server_check_as_placed_on_an_android_panel(orient):
    n = 0
    for t in _templates():
        for i, c in enumerate(t.get(orient) or t.get("cells") or []):
            w = {"id": "w%d" % i, "type": c["type"], "x": round(c["x"] * 1280), "y": round(c["y"] * 800),
                 "w": round(c["w"] * 1280), "h": round(c["h"] * 800)}
            if c["type"] == "touchmouse":
                w["receiver"] = "rx1"                     # the builder picks the first receiver
            me._check_widget(w, "android", set())         # raises HTTPException when refused
            n += 1
    assert n >= 8
    with pytest.raises(Exception):                        # a touchmouse without a receiver is still refused
        me._check_widget({"id": "t", "type": "touchmouse", "x": 0, "y": 0, "w": 10, "h": 10}, "android", set())
