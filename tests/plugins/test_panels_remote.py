"""panels, the remote widget: a TV gives its one remote (network keys, player, inputs, apps; power and mute as toggles,
On and Off unpicked),
the same for every make; an IR appliance its IR keys; a key may carry its own device, control and value, which the ESP
firmware publishes, the panel's command check lets through and nothing else; a pick of keys is laid out as it is."""
import os
import sys

import pytest
from fastapi.testclient import TestClient

import app as core

me = sys.modules["yashome_plugins.panels"]
esp = sys.modules["yashome_plugins.panels._esp"]
gen = esp.gen
tv = sys.modules["yashome_plugins.tv"]
HOUSE = {"Authorization": "Bearer " + os.environ["DASHBOARD_TOKEN"]}
MEDIA = ["play", "pause", "stop", "rewind", "fast_forward"]
NET = ["up", "down", "left", "right", "ok", "back", "home", "menu", "exit", "info", "vol_up", "vol_down", "ch_up", "ch_down"]
IN, APP = (lambda v: me._rm_vid("input", v)), (lambda v: me._rm_vid("app", v))       # noqa: E731


def _ir(bid, label, icon=None):
    return {"kind": "ir_press", "code": "ir_" + bid, "button": bid, "label": label, **({"icon": icon} if icon else {})}


def _tv(did, inputs, extra=()):
    ctl = [{"kind": "switch", "code": "power", "label": "Power"}, {"kind": "bright", "code": "volume", "label": "Volume"},
           {"kind": "switch", "code": "mute", "label": "Mute"},
           {"kind": "setting_enum", "code": "input", "label": "Input", "range": list(inputs)},
           {"kind": "setting_enum", "code": "app", "label": "App", "range": ["Movies"]},
           {"kind": "setting_enum", "code": "media", "label": "Media", "range": MEDIA}] + tv.key_controls(tv.KEYS) + list(extra)
    return {"id": did, "name": did.upper(), "category": "tv", "controls": ctl, "_ctl": {c["code"]: c for c in ctl}}


@pytest.fixture
def house(monkeypatch):
    devs = {"tv_one": _tv("tv_one", ["HDMI 1", "HDMI 2"], [_ir("power", "On", "power")]),       # a network TV with one IR key
            "tv_two": _tv("tv_two", ["PC", "HDMI 2", "AV"], [_ir("power_on", "On"), _ir("power_off", "Off"), _ir("source", "Source"),
                                                              _ir("hdmi1", "HDMI 1"), _ir("tools", "Tools"), _ir("vol_up", "Louder")]),
            "ir_box": {"id": "ir_box", "name": "Box", "category": "media", "ir_hide": ["volume"],
                       "controls": [_ir("power", "Power"), _ir("vol_up", "Louder"), _ir("vol_down", "Softer"), _ir("x9", "Nine")]}}
    for k, v in devs.items():
        v.setdefault("_ctl", {c["code"]: c for c in v["controls"]})
        monkeypatch.setitem(core.DEVICES, k, v)
    monkeypatch.setattr(me, "_layouts", {})
    monkeypatch.setattr(me, "_save_layouts", lambda: None)
    monkeypatch.setattr(me, "_publish", lambda name: None)
    return devs


def _keys(dev):
    r = TestClient(core.app).get(f"/api/panels/remote-keys/{dev}", headers=HOUSE)
    assert r.status_code == 200, r.text
    return r.json()["keys"]


def test_every_tv_gives_the_same_one_remote(house):
    one, two = _keys("tv_one"), _keys("tv_two")
    ids = lambda ks: [k["id"] for k in ks]                                         # noqa: E731
    head = ["power", "on", "off", "mute"] + NET + ["play", "pause", "stop", "rew", "ff"]
    assert ids(one) == head + [IN("HDMI 1"), IN("HDMI 2"), APP("Movies")]
    assert ids(two) == head + [IN("PC"), IN("HDMI 2"), IN("AV"), APP("Movies")]
    assert not {"source", "hdmi1", "tools"} & set(ids(two))                        # the network has them, or the card's rows do
    by = {k["id"]: k for k in two}
    assert [(by[k]["code"], by[k]["value"], by[k]["off"], "dev" in by[k]) for k in ("on", "off")] == [
        ("power", "on", True, False), ("power", "off", True, False)]               # the power switch itself, not the IR keys
    assert (by["power"]["code"], by["power"]["value"], by["power"]["group"]) == ("power", "toggle", "power")
    assert (by["up"]["code"], by["up"].get("value"), by["up"]["group"]) == ("key_up", None, "nav")
    assert (by["rew"]["code"], by["rew"]["value"], by["rew"]["group"]) == ("media", "rewind", "player")
    av = by[IN("AV")]
    assert (av["code"], av["value"], av["label"], av["group"]) == ("input", "AV", "AV", "inputs")
    assert [k["id"] for k in two if k.get("off")] == ["on", "off", APP("Movies")]   # On, Off and apps: not picked unless chosen
    assert not any("dev" in k for k in two)                                         # every key is the TV's own


def test_with_the_tv_plug_in_off_a_tv_gives_its_ir_keys(house, monkeypatch):
    monkeypatch.delitem(core.PROVIDED, "tv")                                        # core.use("tv") is None
    assert [(k["id"], k.get("code")) for k in _keys("tv_one")] == [("power", None)]   # its one IR key, pressed as ir_power


def test_an_ir_appliance_gives_its_ir_keys_and_its_hidden_groups_start_unpicked(house):
    ks = _keys("ir_box")
    assert [(k["id"], k["group"], k.get("off", False)) for k in ks] == [
        ("power", "power", False), ("vol_up", "volume", True), ("vol_down", "volume", True), ("x9", "other", False)]
    assert not any("code" in k or "value" in k for k in ks)                        # pressed as ir_<id>, as before
    c = TestClient(core.app)
    assert c.get("/api/panels/remote-keys/nope", headers=HOUSE).status_code == 404
    assert c.get("/api/panels/remote-keys/ir_box").status_code == 401


def _widget(dev, ks, **kw):
    return {"id": "rc", "type": "remote", "x": 0, "y": 40, "w": 270, "h": 440, "device": dev, "cmd_topic": f"home/cmd/{dev}/power",
            "buttons": [{k: v for k, v in x.items() if k not in ("group", "off")} for x in ks], **kw}


def test_a_panel_sends_only_the_keys_it_has(house, monkeypatch):
    keys = [k for k in _keys("tv_two") if k["id"] in ("power", "up", IN("HDMI 2"), "play")]
    c = TestClient(core.app)
    r = c.put("/api/panels/p1/layout", headers=HOUSE, json={"hw": "waveshare7", "widgets": [_widget("tv_two", keys, keys=[k["id"] for k in keys])]})
    assert r.status_code == 200, r.text
    assert esp.allowed_commands("p1") >= {("tv_two", "power"), ("tv_two", "key_up"), ("tv_two", "input"), ("tv_two", "media")}
    assert ("tv_two", "key_down") not in esp.allowed_commands("p1")
    seen = []
    monkeypatch.setattr(core, "mqtt_command", lambda d, cd, p, t="": seen.append((d, cd, p)))
    for code, pay in (("key_up", b"true"), ("key_down", b"true"), ("input", b"HDMI 2"), ("power", b"toggle")):
        esp._on_mqtt(["panel", "p1", "cmd", "tv_two", code], pay, False)
    assert seen == [("tv_two", "key_up", b"true"), ("tv_two", "input", b"HDMI 2"), ("tv_two", "power", b"toggle")]
    ir = [{"id": "power", "label": "Power"}]                                        # an IR widget of before: ir_<id> of its device
    me._layouts["p2"] = {"hw": "waveshare7", "widgets": [_widget("ir_box", ir)]}
    assert ("ir_box", "ir_power") in esp.allowed_commands("p2")


def test_a_key_s_device_code_and_value_are_checked(house):
    c = TestClient(core.app)
    put = lambda b, **kw: c.put("/api/panels/p1/layout", headers=HOUSE, json={   # noqa: E731
        "hw": "waveshare7", "widgets": [_widget("tv_two", [{"id": "k", "label": "K", **b}], **kw)]})
    assert put({"code": "input", "value": "HDMI 1/ARC"}).status_code == 200
    for bad in ({"code": "a/b"}, {"dev": "x+"}, {"code": ""}, {"value": "a$b"}, {"value": 'say "hi"'}, {"value": 3}, {"dev": None}):
        assert put(bad).status_code == 400, bad
    assert put({}, keys=["k"]).status_code == 200 and put({}, keys="k").status_code == 400
    with pytest.raises(ValueError):
        gen.check_topics("p1", [_widget("tv_two", [{"id": "k", "code": "x/y"}])])
    with pytest.raises(ValueError):
        gen.check_topics("p1", [_widget("tv_two", [{"id": "k", "value": "${x}"}])])


def test_the_firmware_publishes_each_key_s_own_command(house):
    keys = [{k: v for k, v in x.items() if k not in ("group", "off")} for x in _keys("tv_two")]
    w = _widget("tv_two", keys)
    out = []
    gen.rm_emit(out.append, w, "0xFFFFFF")
    text = "\n".join(out)
    assert 'publish("panel/${name}/cmd/tv_two/key_up", std::string("true"))' in text
    assert 'publish("panel/${name}/cmd/tv_two/input", std::string("HDMI 2"))' in text
    assert 'publish("panel/${name}/cmd/tv_two/power", std::string("toggle"))' in text
    assert 'publish("panel/${name}/cmd/tv_two/media", std::string("rewind"))' in text
    ir = []
    gen.rm_emit(ir.append, _widget("ir_box", [{"id": k, "label": k} for k in ("power", "up", "down", "ok")]), "0xFFFFFF")
    assert 'publish("panel/${name}/cmd/ir_box/ir_up", std::string("true"))' in "\n".join(ir)   # an IR widget as before


def test_picked_keys_are_laid_out_however_few(house):
    few = [{"id": k, "label": k} for k in ("power", "vol_down", "vol_up")]
    kinds = lambda w: {c["kind"] for s in gen.rm_plan(w)["secs"] for r in s["rows"] for c in r}   # noqa: E731
    assert kinds(_widget("ir_box", few)) == {"chip"}                               # 3 known keys: a row of chips, as before
    assert "chip" not in kinds(_widget("ir_box", few, keys=["power", "vol_down", "vol_up"]))   # picked: the remote's own places
    digits = [{"id": "d1", "label": "1"}, {"id": "ok", "label": "OK"}]
    assert "d1" not in str(gen.rm_plan(_widget("ir_box", digits))["secs"])         # a digit is left off by default...
    assert "d1" in str(gen.rm_plan(_widget("ir_box", digits, keys=["d1", "ok"]))["secs"])   # ...and drawn when picked


def test_a_remote_key_follows_its_device_s_rename(house):
    me._layouts["p"] = {"hw": "waveshare7", "widgets": [_widget("tv_two", [{"id": "k", "dev": "ir_box", "label": "K"}])]}
    me._on_rename("ir_box", "box_2")
    assert me._layouts["p"]["widgets"][0]["buttons"][0]["dev"] == "box_2"


def test_a_tablet_s_key_may_press_the_device_of_a_remote_key(house):
    me._layouts["tab"] = {"hw": "android", "widgets": [_widget("tv_two", [{"id": "k", "dev": "ir_box", "label": "K"}])]}
    assert {"tv_two", "ir_box"} <= me._refs("tab")[2]


def test_on_and_off_are_the_power_switch_with_its_word_on_the_esp(house):
    keys = [{k: v for k, v in x.items() if k not in ("group", "off")} for x in _keys("tv_two") if x["id"] in ("power", "on", "off")]
    out = []
    gen.rm_emit(out.append, _widget("tv_two", keys, keys=["power", "on", "off"]), "0xFFFFFF")
    text = "\n".join(out)
    for word in ("toggle", "on", "off"):
        assert f'publish("panel/${{name}}/cmd/tv_two/power", std::string("{word}"))' in text
    assert "ic_ir_on" in text and "ic_ac_off" in text and "ic_ac_on" in text      # On a bar, Off a circle, Power the power sign
    # the bus: home/cmd <dev>/power "on" / "off" is True / False (core mqtt_command), as a switch's own words


def test_the_power_row_is_plain_keys_centred_for_a_tv_and_an_ir_remote(house):
    def row(w):
        p = gen.rm_plan(w)
        r = p["secs"][0]["rows"]
        return [[(c["key"], c["kind"], round(gen.rm_cell_w(c, p["kx"]), 2)) for c in line] for line in r], round(gen.rm_cell_w(gen.rm_cell("k"), p["kx"]), 2)
    lone, k = row(_widget("ir_box", [{"id": i, "label": i} for i in ("power", "vol_down", "vol_up")], keys=["power", "vol_down", "vol_up"]))
    assert lone == [[("power", "k", k)]]                                            # a lone power key: one key wide, not the tile's width
    both, k = row(_widget("ir_box", [{"id": i, "label": i} for i in ("power", "on", "off", "source", "up", "down", "ok")]))
    assert [c[:2] for line in both for c in line] == [("power", "k"), ("on", "k"), ("off", "k"), ("source", "k")]   # power stays beside On / Off
    assert all(c[2] == k for line in both for c in line) and max(len(line) for line in both) <= 3, both          # wraps like the keypad


def test_an_input_key_keeps_its_input_when_the_list_changes(house, monkeypatch):
    """An input's key id comes from its name: a reordered or shorter list keeps a saved pick on the same input. A layout
    saved by list index (in_N, app_N) maps to the input it sends once, on load and on save; the press stays the same."""
    two = house["tv_two"]
    before = {k["label"]: k["id"] for k in _keys("tv_two") if k.get("code") == "input"}
    for c in two["controls"]:
        if c["code"] == "input":
            c["range"] = ["AV", "HDMI 2"]                                          # PC gone, the rest reordered
    after = {k["label"]: k["id"] for k in _keys("tv_two") if k.get("code") == "input"}
    assert after == {"AV": before["AV"], "HDMI 2": before["HDMI 2"]}, (before, after)
    old = [{"id": "power", "label": "Power", "code": "power", "value": "toggle"},
           {"id": "in_2", "label": "HDMI 2", "code": "input", "value": "HDMI 2"},
           {"id": "app_1", "label": "Movies", "code": "app", "value": "Movies"}, {"id": "in_9", "label": "In 9"}]
    w = _widget("tv_two", old, keys=["power", "in_2", "app_1", "in_9"])
    c = TestClient(core.app)
    assert c.put("/api/panels/p3/layout", headers=HOUSE, json={"hw": "waveshare7", "widgets": [w]}).status_code == 200
    got = c.get("/api/panels/p3/layout", headers=HOUSE).json()["widgets"][0]
    assert got["keys"] == ["power", IN("HDMI 2"), APP("Movies"), "in_9"], got     # an IR key named in_9 stays as it is
    assert [b["id"] for b in got["buttons"]] == got["keys"]
    assert [gen.rm_target("tv_two", b) for b in got["buttons"][1:3]] == [("tv_two", "input"), ("tv_two", "app")]
    assert got["buttons"][1]["value"] == "HDMI 2"
    loaded = [_widget("tv_two", old[1:2], keys=["in_2"])]                           # a layouts.json of before, read
    me._rm_stable_ids(loaded)
    assert loaded[0]["keys"] == [IN("HDMI 2")] and loaded[0]["buttons"][0]["id"] == IN("HDMI 2")
