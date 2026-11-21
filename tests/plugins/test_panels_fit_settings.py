"""The content fit on the server: GET layout carries the plans only when the panel's switch is on, POST /api/panels/fit
plans a batch, the switch (fit_content) is stored per panel and the tunables are the settings section panels_fit."""
import copy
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
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(HERE / "firmware"))
import fit_engine as fit  # noqa: E402
import gen  # noqa: E402
import test_panels as tp  # noqa: E402

URL = "/api/panels/fit-settings"
DATE = gen.sample_text({"type": "date"})


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(core, "_save_settings", lambda: None)
    for k, v in me.FIT_DEFAULTS.items():
        monkeypatch.setitem(me._fit_cfg, k, v)
    monkeypatch.setattr(me, "_layouts", {})
    monkeypatch.setattr(me, "_BEATS", {})
    published = []
    monkeypatch.setattr(me, "_publish", lambda name: published.append(name))
    monkeypatch.setattr(me, "_clear_retained", lambda name: 0)
    for f in (me.PAIR_DB, me.PAIR_FLAG, me.LAYOUTS):
        f.unlink(missing_ok=True)
    yield published
    for f in (me.PAIR_DB, me.PAIR_FLAG, me.LAYOUTS):
        f.unlink(missing_ok=True)


def widgets():
    return [{"id": "t1", "type": "toggle", "x": 0, "y": 0, "w": 220, "h": 54, "text": "Kitchen", "icon": "bulb"},
            {"id": "d1", "type": "dimmer", "x": 0, "y": 60, "w": 220, "h": 54, "text": "Ceiling", "fit": True},
            {"id": "s1", "type": "sensor", "x": 0, "y": 120, "w": 240, "h": 160, "text": "Hall", "icon": "thermo",
             "suffix": "C"},
            {"id": "c1", "type": "clock", "x": 240, "y": 0, "w": 240, "h": 120},
            {"id": "dt", "type": "date", "x": 240, "y": 120, "w": 240, "h": 60},
            {"id": "z0", "type": "label", "x": 240, "y": 200, "w": 0, "h": 40, "text": "zero"},
            {"id": "wx", "type": "weather", "x": 300, "y": 300, "w": 200, "h": 100}]


def plans(ws, kind, cfg=None):
    return {w["id"]: fit.plan(w, kind, dict(cfg or me._fit_cfg), DATE) for w in ws}


def test_the_server_uses_the_engine_and_the_generators_date():
    assert me.FIT_DEFAULTS == fit.DEFAULT_CFG and me._fit() is fit is gen.fit
    assert me._date_sample() == DATE and isinstance(DATE, str) and DATE.strip()


@pytest.mark.parametrize("stored", [[1], "x", None, {"pad_px": 99}, {"pad_px": True}])
def test_a_stored_bad_section_loads_as_the_defaults(monkeypatch, stored):
    monkeypatch.setattr(core, "cfg_section", lambda key, default: stored, raising=False)
    me._fit_cfg.update(pad_px=3)
    me._load_fit_cfg()
    assert me._fit_cfg == me.FIT_DEFAULTS


def test_a_stored_good_section_loads(monkeypatch):
    monkeypatch.setattr(core, "cfg_section", lambda key, default: {"pad_px": 4, "icon_pct": 55}, raising=False)
    me._load_fit_cfg()
    assert me._fit_cfg == dict(me.FIT_DEFAULTS, pad_px=4, icon_pct=55)


@pytest.mark.parametrize("rec", [
    {"hw": "android", "w": 1024, "h": 600, "title": "Tab"},
    {"hw": "android", "w": 1024, "h": 600, "title": "Tab", "fit_content": False},
    {"hw": "waveshare7", "w": 800, "h": 480, "title": "Esp"},
    {"hw": "onx35", "w": 480, "h": 320, "title": "Esp"},
    {"hw": "waveshare7", "w": 800, "h": 480, "title": "Esp", "fit_content": False},
    {"hw": "knob128", "w": 240, "h": 240, "title": "Knob", "fit_content": True}])
def test_get_layout_is_as_before_unless_the_switch_is_on(rec):
    c = TestClient(core.app)
    me._layouts["p"] = dict(rec, widgets=[w for w in widgets() if rec["hw"] != "knob128" or w["type"] == "toggle"])
    stored = copy.deepcopy(me._layouts["p"])
    got = c.get("/api/panels/p/layout", headers=HOUSE).json()
    assert set(got) == set(stored) | {"page_rules"}
    assert got == json.loads(json.dumps({**stored, "page_rules": me._pages().RULES}))
    assert me._layouts["p"] == stored


@pytest.mark.parametrize("hw,kind", [("android", "android"), ("waveshare7", "esp")])
def test_get_layout_with_the_switch_on_adds_the_plans_and_the_tunables(hw, kind):
    c = TestClient(core.app)
    me._layouts["p"] = {"hw": hw, "w": 800, "h": 480, "widgets": widgets(), "fit_content": True}
    stored = copy.deepcopy(me._layouts["p"])
    got = c.get("/api/panels/p/layout", headers=HOUSE).json()
    want = {i: p for i, p in plans(widgets(), kind).items() if p is not None}
    assert set(want) == {"t1", "d1", "s1", "c1", "dt"}               # the zero-wide label and the weather have none
    assert got["fit"] == json.loads(json.dumps(want)) and got["fit_cfg"] == me._fit_cfg
    assert got["fit"]["dt"]["text"]["lines"] and got["fit"]["s1"]["cap"]
    assert set(got) == set(stored) | {"page_rules", "fit", "fit_cfg"} and me._layouts["p"] == stored   # never stored


def test_post_fit_gives_the_engines_plans():
    c = TestClient(core.app)
    for hw, kind in (("android", "android"), ("waveshare7", "esp"), ("onx35", "esp")):
        r = c.post("/api/panels/fit", headers=HOUSE, json={"hw": hw, "widgets": widgets()})
        assert r.status_code == 200, r.text
        assert r.json() == json.loads(json.dumps({"plans": plans(widgets(), kind), "cfg": me._fit_cfg}))
        assert r.json()["plans"]["dt"] and r.json()["plans"]["wx"] is None and r.json()["plans"]["z0"] is None
    r = c.post("/api/panels/fit", headers=HOUSE, json={"hw": "knob128", "widgets": widgets()[:1]})
    assert r.json()["plans"] == {"t1": None}
    assert c.post("/api/panels/fit", headers=HOUSE, json={"hw": "android", "widgets": []}).json()["plans"] == {}
    long_id = "w" * 65
    r = c.post("/api/panels/fit", headers=HOUSE, json={"hw": "android", "widgets": [dict(widgets()[0], id=long_id)]})
    assert r.status_code == 200 and r.json()["plans"][long_id]
    ok = [dict(widgets()[0], id=f"w{i}") for i in range(me.FIT_BATCH)]
    assert c.post("/api/panels/fit", headers=HOUSE, json={"hw": "android", "widgets": ok}).status_code == 200


def test_post_fit_refuses_a_bad_batch():
    c = TestClient(core.app)
    w = widgets()[0]
    many = [dict(w, id=f"w{i}") for i in range(me.FIT_BATCH + 1)]
    for body in ({"hw": "android", "widgets": many}, {"hw": "android", "widgets": [5]},
                 {"hw": "android", "widgets": [{k: v for k, v in w.items() if k != "id"}]},
                 {"hw": "android", "widgets": [dict(w, id=5)]}, {"hw": "android", "widgets": [dict(w, id="")]},
                 {"hw": "android", "widgets": [w, dict(w)]}, {"hw": "nope", "widgets": [w]}):
        assert c.post("/api/panels/fit", headers=HOUSE, json=body).status_code == 400, body
    assert c.post("/api/panels/fit", headers=HOUSE, json={"widgets": [w]}).status_code == 422
    assert c.post("/api/panels/fit", json={"hw": "android", "widgets": [w]}).status_code == 401


@pytest.mark.parametrize("hw,w,h", [("android", 1024, 600), ("waveshare7", 800, 480), ("onx35", 480, 320)])
def test_put_layout_stores_the_switch_only_when_sent(hw, w, h):
    c = TestClient(core.app)
    me._layouts["old"] = {"hw": hw, "w": w, "h": h, "widgets": [], "title": "Old"}
    put = lambda name, **kw: c.put(f"/api/panels/{name}/layout", headers=HOUSE,  # noqa: E731
                                   json={"w": w, "h": h, "widgets": [], **kw})
    assert put("old").status_code == 200 and "fit_content" not in me._layouts["old"]       # an existing panel keeps its look
    assert c.get("/api/panels/old/layout", headers=HOUSE).json().keys().isdisjoint({"fit", "fit_cfg", "fit_content"})
    assert put("old", fit_content=True).status_code == 200 and me._layouts["old"]["fit_content"] is True
    assert {"fit", "fit_cfg"} <= set(c.get("/api/panels/old/layout", headers=HOUSE).json())
    assert put("old", fit_content=False).status_code == 200 and me._layouts["old"]["fit_content"] is False
    assert put("old").status_code == 200 and me._layouts["old"]["fit_content"] is False     # absent keeps it
    for bad in ("yes", 1):
        assert put("old", fit_content=bad).status_code == 422, bad
    assert me._layouts["old"]["fit_content"] is False and me._layouts["old"]["hw"] == hw
    if hw == "android":         # a new tablet panel comes only from its bind (test_a_new_tablet_starts_on_...)
        assert put("new1", hw=hw).status_code == 400 and "new1" not in me._layouts
        return
    assert put("new1", hw=hw).status_code == 200 and me._layouts["new1"]["fit_content"] is True
    assert put("new2", hw=hw, fit_content=False).status_code == 200 and me._layouts["new2"]["fit_content"] is False
    assert me._layouts["new1"]["hw"] == me._layouts["new2"]["hw"] == hw


def test_put_layout_never_gives_the_knob_the_switch():
    c = TestClient(core.app)
    assert c.put("/api/panels/knob1/layout", headers=HOUSE, json={"hw": "knob128", "w": 240, "h": 240,
                                                                  "widgets": []}).status_code == 200
    assert "fit_content" not in me._layouts["knob1"]
    assert c.put("/api/panels/knob1/layout", headers=HOUSE, json={"w": 240, "h": 240, "widgets": [],
                                                                  "fit_content": True}).status_code == 200
    assert "fit_content" not in me._layouts["knob1"]


def test_a_new_tablet_starts_on_and_an_existing_panel_keeps_its_look():
    c = TestClient(core.app)
    tp._paired(c, dev="tab1", panel="hall")
    assert me._layouts["hall"]["fit_content"] is True
    me._layouts["old"] = {"hw": "android", "w": 1024, "h": 600, "widgets": [], "title": "Old"}
    tp._paired(c, dev="tab2", panel="old", code="654321")
    assert "fit_content" not in me._layouts["old"] and me._layouts["old"]["device"] == "tab2"


def test_the_card_switch(fresh):
    c = TestClient(core.app)
    me._layouts["tab"] = {"hw": "android", "w": 1024, "h": 600, "widgets": [], "title": "Tab"}
    me._layouts["esp"] = {"hw": "waveshare7", "w": 800, "h": 480, "widgets": [], "title": "Esp", "mac": "aabbccddeeff"}
    me._layouts["knob"] = {"hw": "knob128", "w": 240, "h": 240, "widgets": [], "title": "Knob", "mac": "001122334455"}
    sw = lambda name, on: c.put(f"/api/panels/{name}/fit", headers=HOUSE, json={"on": on})  # noqa: E731
    r = sw("tab", True)
    assert r.status_code == 200 and r.json() == {"ok": True, "panel": "tab", "fit_content": True}
    assert me._layouts["tab"]["fit_content"] is True
    assert sw("tab", False).status_code == 200 and me._layouts["tab"]["fit_content"] is False
    fresh.clear()
    assert sw("esp", True).status_code == 200 and me._layouts["esp"]["fit_content"] is True
    assert fresh == ["esp"]                                    # the ESP panel's retained layout follows
    assert sw("knob", True).status_code == 400 and "fit_content" not in me._layouts["knob"]
    assert sw("nope", True).status_code == 404
    for bad in ("yes", 1, None):
        assert sw("tab", bad).status_code == 422, bad
    assert c.put("/api/panels/tab/fit", json={"on": True}).status_code == 401
    rows = {p["name"]: p["fit_content"] for p in c.get("/api/panels", headers=HOUSE).json()}
    assert rows == {"tab": False, "esp": True, "knob": False}


def test_the_switch_for_all_panels(fresh):
    """The Panels page's one switch: each panel but the knob stores it as its own switch would, and publishes."""
    c = TestClient(core.app)
    me._layouts["tab"] = {"hw": "android", "w": 1024, "h": 600, "widgets": [], "title": "Tab", "fit_content": False}
    me._layouts["esp"] = {"hw": "waveshare7", "w": 800, "h": 480, "widgets": [], "title": "Esp", "mac": "aabbccddeeff"}
    me._layouts["knob"] = {"hw": "knob128", "w": 240, "h": 240, "widgets": [], "title": "Knob", "mac": "001122334455"}
    sw = lambda on, **kw: c.put("/api/panels/fit-all", json={"on": on}, **kw)  # noqa: E731
    r = sw(True, headers=HOUSE)
    assert r.status_code == 200 and r.json() == {"ok": True, "panels": ["esp", "tab"], "fit_content": True}, r.text
    assert me._layouts["tab"]["fit_content"] is True and me._layouts["esp"]["fit_content"] is True
    assert "fit_content" not in me._layouts["knob"] and fresh == ["esp", "tab"]   # _publish itself skips a tablet
    stored = json.loads(me.LAYOUTS.read_text(encoding="utf-8"))
    assert stored["tab"]["fit_content"] is True and stored["esp"]["fit_content"] is True and "fit_content" not in stored["knob"]
    assert sw(False, headers=HOUSE).json()["panels"] == ["esp", "tab"]
    rows = {p["name"]: p["fit_content"] for p in c.get("/api/panels", headers=HOUSE).json()}
    assert rows == {"tab": False, "esp": False, "knob": False}
    for bad in ("yes", 1, None):
        assert sw(bad, headers=HOUSE).status_code == 422, bad
    assert sw(True).status_code == 401 and me._layouts["tab"]["fit_content"] is False
    me._layouts.clear()
    assert sw(True, headers=HOUSE).json() == {"ok": True, "panels": [], "fit_content": True}


def test_the_tunables_with_the_house_key():
    c = TestClient(core.app)
    assert c.get(URL, headers=HOUSE).json() == me.FIT_DEFAULTS
    for k, v in (("pad_px", 4), ("min_px", 16), ("max_px", 240), ("max_lines", 3), ("icon_pct", 55)):
        r = c.patch(URL, headers=HOUSE, json={k: v})
        assert r.status_code == 200 and r.json()[k] == v
    assert c.get(URL, headers=HOUSE).json() == {"pad_px": 4, "min_px": 16, "max_px": 240, "max_lines": 3, "icon_pct": 55}
    assert core.SETTINGS_SECTIONS["panels_fit"]() == me._fit_cfg
    assert c.patch(URL, headers=HOUSE, json={"min_px": 40, "max_px": 40}).status_code == 200


def test_a_bad_tunable_is_refused_and_the_old_one_stays():
    c = TestClient(core.app)
    for bad in ({"pad_px": -1}, {"pad_px": 25}, {"min_px": 9}, {"min_px": 41}, {"max_px": 39}, {"max_px": 801},
                {"max_lines": 0}, {"max_lines": 4}, {"icon_pct": 24}, {"icon_pct": 61}, {},
                {"pad_px": 4, "icon_pct": 61}):
        assert c.patch(URL, headers=HOUSE, json=bad).status_code == 400, bad
    for bad in ({"pad_px": True}, {"pad_px": "6"}, {"max_px": 1.5}):
        assert c.patch(URL, headers=HOUSE, json=bad).status_code == 422, bad
    assert c.patch(URL, json={"pad_px": 4}).status_code in (401, 403)
    assert c.patch(URL, headers={"Authorization": "Bearer ypk_nope"}, json={"pad_px": 4}).status_code in (401, 403)
    assert me._fit_cfg == me.FIT_DEFAULTS


def test_a_tunable_changes_the_next_plans():
    c = TestClient(core.app)
    me._layouts["p"] = {"hw": "android", "w": 800, "h": 480, "widgets": widgets(), "fit_content": True}
    before = c.get("/api/panels/p/layout", headers=HOUSE).json()
    assert c.patch(URL, headers=HOUSE, json={"max_px": 40, "pad_px": 2}).status_code == 200
    after = c.get("/api/panels/p/layout", headers=HOUSE).json()
    assert after["fit_cfg"]["max_px"] == 40 and after["fit"] != before["fit"]
    assert after["fit"] == json.loads(json.dumps({i: p for i, p in plans(widgets(), "android").items() if p}))
    assert all(p["px"] <= 40 for p in after["fit"].values())


@pytest.mark.parametrize("hw,w,h", [("waveshare7", 800, 480), ("onx35", 480, 320)])
def test_an_esp_build_draws_the_plans_the_server_shows(monkeypatch, hw, w, h):
    import test_panels_fit_gen as tfg
    esp = sys.modules["yashome_plugins.panels._esp"]
    monkeypatch.setitem(me._fit_cfg, "pad_px", 4)
    monkeypatch.setitem(me._fit_cfg, "min_px", 14)
    me._layouts["p"] = {"hw": hw, "w": w, "h": h, "widgets": widgets(), "fit_content": True}
    got = TestClient(core.app).get("/api/panels/p/layout", headers=HOUSE).json()["fit"]
    assert set(got) == {"t1", "d1", "s1", "c1", "dt"}
    files = esp.gen.generate("p", copy.deepcopy(me._layouts["p"]), fit_cfg=me._fit_cfg)
    _text, doc = tfg.parse(files)
    tfg.check_layout(doc, widgets(), got, fit.clean_cfg(me._fit_cfg))       # the date included
    assert me._date_sample() == esp.gen.sample_text({"type": "date"}) == DATE


def test_the_build_gets_the_servers_tunables(monkeypatch):
    esp = sys.modules["yashome_plugins.panels._esp"]
    monkeypatch.setitem(me._fit_cfg, "pad_px", 4)
    seen = []

    def recorder(name, layout, **kw):
        seen.append(kw)
        return {}
    monkeypatch.setattr(esp, "_secrets", lambda *a, **k: "")
    monkeypatch.setattr(esp.gen, "generate", recorder)
    lay = {"hw": "waveshare7", "w": 800, "h": 480, "widgets": widgets(), "fit_content": True}
    assert esp._files("p1", lay, None) == {"secrets.yaml": ""}
    assert seen[0]["fit_cfg"] == me._fit_cfg and seen[0]["fit_cfg"]["pad_px"] == 4


def test_the_section_is_in_the_example_settings():
    ex = json.loads((HERE / "setup" / "settings.example.json").read_text(encoding="utf-8"))
    assert ex["panels_fit"] == me.FIT_DEFAULTS


def test_the_builder_s_fit_settings_and_the_page_switch_have_their_help_and_russian_text():
    ui = (HERE / "ui.js").read_text(encoding="utf-8")
    builder = (HERE / "static" / "builder.html").read_text(encoding="utf-8")
    words = json.loads((HERE / "i18n.json").read_text(encoding="utf-8"))
    ru, he = words["ru"], words["he"]
    for hid, sel in (("builder.fitpad", "#bsFitPad"), ("builder.fitmin", "#bsFitMin"), ("builder.fitmax", "#bsFitMax"),
                     ("builder.fitlines", "#bsFitLines"), ("builder.fiticon", "#bsFitIcon"), ("panels.fitall", ".pn-fitall")):
        assert f"id: '{hid}'" in ui and f"sel: '{sel}'" in ui, hid
        if sel[0] == "#":                                          # in the builder's own settings, not on the Panels page
            assert f'id="{sel[1:]}"' in builder and f'id="{sel[1:]}"' not in ui, sel
        else:
            assert f'toggle setting {sel[1:]}' in ui, sel
        line = next(x for x in ui.splitlines() if f"id: '{hid}'" in x)
        title = line.split("title: '")[1].split("'")[0]
        text = line.split("text: '")[1].rsplit("'", 1)[0].replace("\\'", "'")
        assert ru.get(title) and ru.get(text) and he.get(title) and he.get(text), hid
    for s in ("Content fit", "Fit content to widgets", "padding", "smallest font", "largest font",
              "lines for a name", "icon", "Text, value and icon fill each widget of this panel; off: it looks as before"):
        assert ru.get(s) and he.get(s), s
    assert ru["icon"] == ru["Icon"].lower()
