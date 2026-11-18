"""The ESP generator with the content fit: a panel whose fit_content is true draws each widget at its fit plan (boxes,
font px, alignment), every id, image and glyph it uses declared; with the switch off the output is as before, byte for
byte. Pure: fixtures only, no build, no device."""
import copy
import functools
import re
import sys
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "plugins" / "devices" / "panels" / "firmware"))
import fit_engine as fit  # noqa: E402
import gen  # noqa: E402
import test_panels_gen as tg  # noqa: E402
import test_panels_golden as tgold  # noqa: E402

NAME = tg.NAME
DATE = gen.sample_text({"type": "date"})
CFG = fit.clean_cfg(None)
DEG_C = gen.DEG + "C"
LATIN_EXTRA = "".join(chr(c) for c in (0x2013, 0x2014, 0x2018, 0x2019, 0x201c, 0x201d, 0x2022, 0x2026, 0x20ac))


def cyr(s):
    """Latin letters moved into the Cyrillic block, so this file stays ASCII."""
    return "".join(chr(0x410 + ord(c) - 65) if "A" <= c <= "Z" else chr(0x430 + ord(c) - 97) if "a" <= c <= "z" else c
                   for c in s)


def W(wid, typ, w, h, **kw):
    """A widget at 0,0 with the topics of its type (one device each)."""
    out = {"id": wid, "type": typ, "x": 0, "y": 0, "w": w, "h": h}
    cmd = f"panel/{NAME}/cmd/{wid}"
    if typ == "toggle":
        out.update(state_topic=f"home/state/{wid}/state", cmd_topic=f"{cmd}/state", cmd_payload="toggle")
    elif typ == "dimmer":
        out.update(state_topic=f"home/state/{wid}/brightness_pct", onoff_topic=f"home/state/{wid}/state",
                   cmd_topic=f"{cmd}/state", dim_topic=f"{cmd}/brightness")
    elif typ == "button":
        out.update(cmd_topic=f"{cmd}/run", cmd_payload="true")
    elif typ == "sensor":
        out.update(state_topic=f"home/state/{wid}/value")
    elif typ == "temp":
        out.update(state_topic=f"home/state/{wid}/temperature")
    elif typ == "date":
        out.update(state_topic="home/state/clock/date")
    out.update(kw)
    return out


CASES = [
    W("tg_lamp", "toggle", 100, 40, text="Lamp"),
    W("tg_row", "toggle", 220, 54, text="Kitchen", icon="bulb", fit=True),
    W("tg_col", "toggle", 120, 120, text="Hall", icon="bulb", fit=True),
    W("tg_long", "toggle", 175, 90, text="Living room ceiling light over the table", size=26),
    W("bt_go", "button", 100, 50, text="Go"),
    W("bt_tv", "button", 120, 120, text="TV", icon="tv", fit=True),
    W("lb_room", "label", 150, 40, text="Room", size=20),
    W("lb_cyr", "label", 240, 120, text=cyr("Gostinaya komnata u okna"), fit=True),
    W("lb_bold", "label", 240, 120, text="Morning", font="clock", fit=True),
    W("ck", "clock", 300, 100, fit=True),
    W("ck_bold", "clock", 240, 100, font="clock"),
    W("dt", "date", 300, 40, size=24),
    W("dt_big", "date", 800, 200, fit=True),
    W("dm_a", "dimmer", 220, 54, text="Kitchen", fit=True),
    W("dm_b", "dimmer", 116, 90, text="Living room ceiling", fit=True),
    W("dm_c", "dimmer", 60, 30, text="Living room ceiling light", fit=True),
    W("dm_ic", "dimmer", 240, 120, text="Lamp", icon="bulb", fit=True),
    W("dm_big", "dimmer", 480, 240, text="Hall", fit=True),
    W("se_k", "sensor", 220, 54, text="Kitchen", suffix=DEG_C, fit=True),
    W("se_p", "sensor", 220, 80, text="Pressure", suffix=" hPa", fit=True),
    W("se_big", "sensor", 480, 320, text="Kitchen", suffix=DEG_C, fit=True),
    W("se_on", "sensor", 150, 40, text="Door", text_on="open", text_off="closed"),
    W("se_cap", "sensor", 240, 160, text="Hall", icon="thermo", suffix=DEG_C, fit=True),
    W("se_nocap", "sensor", 80, 40, text="Hall", icon="thermo", fit=True),
    W("tp", "temp", 80, 30, text="Room", suffix="C"),
    W("tp_ic", "temp", 120, 120, icon="thermo", suffix="C", fit=True),
    W("tp_door", "temp", 480, 240, text="Door", text_on="Open", text_off="Closed", fit=True),
    W("lb_empty", "label", 100, 40, text=""),
    W("tg_blank", "toggle", 100, 40, text="   "),
    W("tg_tiny", "toggle", 100, 40, text="Fan", size=9, fit=False),
]
NO_PLAN = ("lb_empty", "tg_blank", "tg_tiny")
BIG = ("se_big", "dm_big", "tp_door")


def screen(hw):
    p = gen.profiles()[hw]
    return p["w"], p["h"]


def pack(cases, hw):
    """The cases row by row on layouts of that screen (a case bigger than the screen is left out), fit on."""
    sw, sh = screen(hw)
    out, cur, x, y, rowh = [], [], 0, 0, 0
    for c in cases:
        if c["w"] > sw or c["h"] > sh:
            continue
        if x + c["w"] > sw:
            x, y, rowh = 0, y + rowh, 0
        if y + c["h"] > sh:
            out.append(cur)
            cur, x, y, rowh = [], 0, 0, 0
        cur.append(dict(copy.deepcopy(c), x=x, y=y))
        x, rowh = x + c["w"], max(rowh, c["h"])
    if cur:
        out.append(cur)
    return [{"hw": hw, "w": sw, "h": sh, "fit_content": True, "widgets": ws} for ws in out]


def parse(files):
    text = files["main.yaml"].decode("utf-8")
    return text, yaml.load(text, Loader=tg.EspLoader)


@functools.lru_cache(maxsize=None)
def built(hw):
    """[(layout, files, text, doc)] of every packed layout of the screen."""
    out = []
    for lay in pack(CASES, hw):
        files = gen.generate(NAME, copy.deepcopy(lay))
        out.append((lay, files) + parse(files))
    return out


def plan_of(w, cfg=CFG):
    return fit.plan(w, "esp", cfg, DATE)


def objects(doc):
    """{id: (kind, body, parent body or None)} of every LVGL object on the pages."""
    out = {}

    def walk(items, parent):
        for it in items or []:
            (kind, body), = it.items()
            if isinstance(body, dict):
                if "id" in body:
                    out[body["id"]] = (kind, body, parent)
                walk(body.get("widgets"), body)
    for page in doc["lvgl"]["pages"]:
        walk(page.get("widgets"), None)
    return out


def ids(doc, text):
    """(declared, referenced): an id key declares unless it sits in an action (a key with a dot); id(x) refers."""
    decl, refs = set(), set(re.findall(r"\bid\((\w+)\)", text))

    def walk(o, action):
        if isinstance(o, dict):
            for k, v in o.items():
                if k == "id" and isinstance(v, str):
                    (refs if action else decl).add(v)
                else:
                    walk(v, action or "." in str(k))
        elif isinstance(o, list):
            for v in o:
                walk(v, action)
    walk(doc, False)
    return decl, refs


def values(o, key):
    if isinstance(o, dict):
        for k, v in o.items():
            if k == key:
                yield v
            yield from values(v, key)
    elif isinstance(o, list):
        for v in o:
            yield from values(v, key)


def accepts(font, c):
    g = font.get("glyphs") or ""
    if c in ("".join(g) if isinstance(g, list) else g):
        return True
    sets = font.get("glyphsets") or []
    if "GF_Latin_Core" in sets and (" " <= c <= chr(0x17f) or c in LATIN_EXTRA):
        return True
    return "GF_Cyrillic_Core" in sets and 0x400 <= ord(c) <= 0x4ff


def missing(doc, fid, chars):
    font = {f["id"]: f for f in doc["font"]}[fid]
    return sorted({c for c in chars if c != "\n" and not accepts(font, c)})


def runtime(w, p):
    """Every char a widget's main label can show at run time, besides its first text."""
    t = w["type"]
    words = str(w.get("suffix") or "") + str(w.get("text_on") or "") + str(w.get("text_off") or "")
    pre = fit.pre(p) if p else ""
    return {"clock": "0123456789:", "date": "".join(gen.tr(lang, "date_sample") for lang in gen.LANGS),
            "dimmer": pre + "".join(f"{n}%" for n in range(101)),
            "sensor": pre + "0123456789-." + gen.DASH + words, "temp": "0123456789-" + words}.get(t, "")


def pad_of(w, cfg):
    return int(max(0, min(cfg["pad_px"], int(min(w["w"], w["h"]) / 4))))


def check_plan(objs, w, p, cfg=CFG):
    """The YAML of one planned widget equals its plan: boxes, label height, CLIP, alignment, font, icon, caption."""
    wid, t, i, c, H = "w_" + w["id"], p["text"], p["icon"], p["cap"], w["h"]
    lv = fit.LV_ALIGN[p["align"]]
    fid = gen.font_id("big" if p["px"] > gen.MAXPX["text"] else "text", p["px"])
    hb = p["area"]["y"] + p["area"]["h"] - t["y"]
    recolor = {int(gen.TILE_VALUE, 16), int(gen.TILE_OFF, 16)}

    def label_ok(b):
        assert (b["width"], b["long_mode"], b["text_align"], b["text_font"]) == (t["w"], "CLIP", lv, fid), w["id"]
        assert b["height"] == hb and b["height"] >= t["h"] and t["y"] + b["height"] <= H - pad_of(w, cfg), w["id"]

    def icon_ok(b, x, y):
        assert (x, y) == (i["x"], i["y"]) and b["src"] == f"ic_tile_{w['icon']}_{i['s']}", w["id"]
        assert b["id"] == wid + "_i" and b["clickable"] is False and b["image_recolor_opa"] == "COVER"
        assert b["image_recolor"] in recolor

    typ = w["type"]
    if typ in ("toggle", "button"):
        kind, b, _ = objs[wid]
        assert kind == "button" and b["pad_all"] == 0 and b["radius"] == 14 and b["border_width"] == 0
        assert b.get("checkable") is (True if typ == "toggle" else None)
        kids = [(k, v) for it in b["widgets"] for k, v in it.items()]
        lbl = next(v for k, v in kids if k == "label")
        assert lbl["align"] == "CENTER"
        x, y = lbl["x"] + w["w"] // 2 - lbl["width"] // 2, lbl["y"] + H // 2 - lbl["height"] // 2
        assert (x, y) == (t["x"], t["y"]), w["id"]
        label_ok(lbl)
        assert lbl["text"] == "\n".join(t["lines"]) and ("text_color" in lbl) == (typ == "button")
        imgs = [v for k, v in kids if k == "image"]
        if i:
            img, s = imgs[0], i["s"]
            assert img["align"] == "CENTER"
            icon_ok(img, img["x"] + w["w"] // 2 - s // 2, img["y"] + H // 2 - s // 2)
        else:
            assert not imgs
    elif typ == "dimmer":
        for clip, lbl in (("clipa", "lbl2"), ("clipb", "lbl")):
            kind, b, parent = objs[f"{wid}_{lbl}"]
            assert kind == "label" and parent["id"] == f"{wid}_{clip}" and parent["height"] == H
            assert b["align"] == "TOP_LEFT" and (b["x"], b["y"]) == (t["x"], t["y"]) and b["clickable"] is False
            label_ok(b)
            assert b["text"] == fit.pre(p) + "0%"
        if i:
            img = objs[wid + "_i"][1]
            icon_ok(img, img["x"] - w["x"], img["y"] - w["y"])
        else:
            assert wid + "_i" not in objs
    else:
        kind, b, parent = objs[wid]
        assert kind == "label" and parent is None
        assert (b["x"] - w["x"], b["y"] - w["y"]) == (t["x"], t["y"]), w["id"]
        label_ok(b)
        init = {"clock": "00:00", "date": "", "temp": "--" + str(w.get("suffix") or ""),
                "label": "\n".join(t["lines"]), "sensor": fit.pre(p) + gen.DASH}[typ]
        assert b["text"] == init
        if i:
            img = objs[wid + "_i"][1]
            icon_ok(img, img["x"] - w["x"], img["y"] - w["y"])
        else:
            assert wid + "_i" not in objs
        if c:
            cb = objs[wid + "_cap"][1]
            assert (cb["x"] - w["x"], cb["y"] - w["y"], cb["width"], cb["height"]) == (c["x"], c["y"], c["w"], c["h"])
            assert cb["text"] == c["lines"][0] and cb["text_font"] == gen.font_id("text", c["px"])
            assert cb["long_mode"] == "CLIP" and cb["text_align"] == lv
        else:
            assert wid + "_cap" not in objs


def check_layout(doc, widgets, plans, cfg=CFG):
    """Every widget with a plan (by id) is drawn at it; the others are not checked here."""
    objs = objects(doc)
    for w in widgets:
        p = plans.get(w["id"])
        if p:
            check_plan(objs, w, p, cfg)


# --- T1: the switch off is today's output, byte for byte ---------------------------------------------------------

def test_the_switch_off_gives_every_golden_case_as_before():
    for case, (name, lay, kw) in sorted(tgold.cases().items()):
        base = gen.generate(name, copy.deepcopy(lay), **kw)
        offs = (True,) if case.startswith("knob") else (False, "true", 1)
        for v in offs:
            assert gen.generate(name, dict(copy.deepcopy(lay), fit_content=v), **kw) == base, (case, v)


# --- T2: fit on, every case on every screen ----------------------------------------------------------------------

@pytest.mark.parametrize("hw", tg.SCREENS)
def test_fit_on_declares_every_id_image_and_font(hw):
    for lay, files, text, doc in built(hw):
        decl, refs = ids(doc, text)
        assert refs <= decl, sorted(refs - decl)
        images = {im["id"]: im for im in doc["image"]}
        for src in values(doc, "src"):
            assert src in images, src
        for im in images.values():
            assert im["file"] in files
        fonts = {f["id"]: f for f in doc["font"]}
        for fid in values(doc, "text_font"):
            assert fid in fonts or re.fullmatch(r"montserrat_\d+", fid), fid       # LVGL's own fonts
        for fid, f in fonts.items():
            m = re.fullmatch(r"f_(text|big)_(\d+)", fid)
            if m:
                assert int(m.group(2)) == f["size"] <= gen.MAXPX[m.group(1)], fid


@pytest.mark.parametrize("hw", tg.SCREENS)
def test_fit_on_every_glyph_is_in_its_font(hw):
    for lay, files, text, doc in built(hw):
        objs = objects(doc)
        for w in lay["widgets"]:
            wid, p = "w_" + w["id"], plan_of(w)
            if w["type"] in ("toggle", "button"):
                body = objs[wid][1]
                for it in body["widgets"]:
                    for k, v in it.items():
                        if k == "label":
                            assert not missing(doc, v["text_font"], v["text"]), w["id"]
                continue
            main = [wid + "_lbl", wid + "_lbl2"] if w["type"] == "dimmer" else [wid]
            for oid in main:
                b = objs[oid][1]
                assert not missing(doc, b["text_font"], b["text"] + runtime(w, p)), (w["id"], b["text_font"])
            if wid + "_cap" in objs:
                b = objs[wid + "_cap"][1]
                assert not missing(doc, b["text_font"], b["text"]), w["id"]


@pytest.mark.parametrize("hw", tg.SCREENS)
def test_fit_on_boxes_equal_the_engines_plans(hw):
    seen = 0
    for lay, files, text, doc in built(hw):
        plans = {w["id"]: plan_of(w) for w in lay["widgets"]}
        check_layout(doc, lay["widgets"], plans)
        seen += sum(1 for p in plans.values() if p)
        for w in lay["widgets"]:
            p = plans[w["id"]]
            if w["type"] == "dimmer" and p:
                assert f"lv_obj_set_x(id(w_{w['id']}_lbl), {p['text']['x']} - fw_)" in text
                assert f"std::string t_ = std::string({gen.js(fit.pre(p))}) + to_string(lv_)" in text
            if w["type"] == "sensor" and p:
                assert f"return std::string({gen.js(fit.pre(p))}) + " in text
            if w["id"] == "tp_door":
                assert 'std::string("Open")' in text and 'std::string("Closed")' in text
    assert seen >= 20


@pytest.mark.parametrize("hw", tg.SCREENS)
def test_fit_on_covers_every_variant(hw):
    placed = {w["id"]: w for lay in pack(CASES, hw) for w in lay["widgets"]}
    plans = {k: plan_of(w) for k, w in placed.items()}
    assert {plans[k]["variant"] for k in ("dm_a", "dm_b", "dm_c")} == {"A", "B", "C"}
    assert plans["tg_row"]["icon"] and plans["tg_row"]["text"]["x"] > plans["tg_row"]["icon"]["x"]       # a row
    assert plans["tg_col"]["icon"] and plans["tg_col"]["text"]["y"] > plans["tg_col"]["icon"]["y"]       # a column
    assert plans["se_cap"]["icon"] and plans["se_cap"]["cap"]
    assert plans["se_nocap"]["icon"] and plans["se_nocap"]["cap"] is None
    assert not plans["se_k"]["icon"] and plans["se_k"]["head"]
    assert plans["tp"] and plans["tp_ic"]["icon"]
    assert plans["ck_bold"]["bold"] is True
    for k in NO_PLAN:
        assert plans[k] is None, k
    for k in BIG:
        assert plans[k]["px"] > gen.MAXPX["text"], k
    pr = plans["se_p"]
    if pr["text"]["h"] < pr["area"]["h"]:
        assert pr["area"]["y"] + pr["area"]["h"] - pr["text"]["y"] > pr["text"]["h"]
    if hw == "waveshare7":
        assert plans["dt_big"]
    assert set(placed) == {c["id"] for c in CASES if c["w"] <= screen(hw)[0] and c["h"] <= screen(hw)[1]}


# --- T3: the caption id only when the plan keeps the caption -----------------------------------------------------

@pytest.mark.parametrize("hw", tg.SCREENS)
def test_the_caption_exists_only_when_the_plan_keeps_it(hw):
    texts = {w["id"]: (text, doc) for lay, files, text, doc in built(hw) for w in lay["widgets"]}
    text, doc = texts["se_nocap"]
    away = tg._on(doc, "panel/${name}/away")
    assert "w_se_nocap_cap" not in text and "lv_obj_set_style_opa(id(w_se_nocap_i), o_, 0);" in away
    text, doc = texts["se_cap"]
    away = tg._on(doc, "panel/${name}/away")
    assert "id: w_se_cap_cap" in text and "lv_obj_set_style_opa(id(w_se_cap_cap), o_, 0);" in away


# --- T4: a big font holds what its widget draws ------------------------------------------------------------------

@pytest.mark.parametrize("hw", tg.SCREENS)
def test_a_big_font_holds_every_glyph_its_widget_draws(hw):
    want = {"se_big": gen.DASH + DEG_C + "Kitchen0123456789-.", "dm_big": "Hall%0123456789",
            "tp_door": "OpenClosed0123456789-", "dt_big": gen.LETTERS + "0123456789"}
    for lay, files, text, doc in built(hw):
        objs = objects(doc)
        for w in lay["widgets"]:
            if w["id"] in want:
                b = objs["w_" + w["id"] + ("_lbl" if w["type"] == "dimmer" else "")][1]
                if w["id"] in BIG:
                    assert b["text_font"].startswith("f_big_"), w["id"]
                assert not missing(doc, b["text_font"], want[w["id"]]), w["id"]


# --- T5: a widget without a plan is drawn as before --------------------------------------------------------------

@pytest.mark.parametrize("hw", tg.SCREENS)
def test_widgets_without_a_plan_are_byte_equal_with_the_switch_on(hw):
    lay = tg.layout(hw)
    lay["widgets"] = [w for w in lay["widgets"] if w["type"] in ("weather", "ac", "remote")]
    lay["widgets"] += [dict(copy.deepcopy(c), y=40 * n) for n, c in enumerate(c for c in CASES if c["id"] in NO_PLAN)]
    for w in lay["widgets"]:
        assert plan_of(w) is None, w["id"]
    assert gen.generate(NAME, dict(copy.deepcopy(lay), fit_content=True)) == gen.generate(NAME, copy.deepcopy(lay))


# --- T8: the tunables reach the build ----------------------------------------------------------------------------

def test_the_build_takes_the_tunables():
    hw = tg.SCREENS[0]
    lays = pack(CASES, hw)
    small = fit.clean_cfg({"max_px": 40})
    for lay in lays:
        _text, doc = parse(gen.generate(NAME, copy.deepcopy(lay), fit_cfg={"max_px": 40}))
        plans = {w["id"]: plan_of(w, small) for w in lay["widgets"]}
        assert all(p["px"] <= 40 for p in plans.values() if p)
        check_layout(doc, lay["widgets"], plans, small)
    lay = lays[0]
    base = gen.generate(NAME, copy.deepcopy(lay))
    assert gen.generate(NAME, copy.deepcopy(lay), fit_cfg=None) == base
    assert gen.generate(NAME, copy.deepcopy(lay), fit_cfg={"min_px": "x"}) == base
    four = fit.clean_cfg({"pad_px": 4})
    _text, doc = parse(gen.generate(NAME, copy.deepcopy(lay), fit_cfg={"pad_px": 4}))
    plans = {w["id"]: plan_of(w, four) for w in lay["widgets"]}
    check_layout(doc, lay["widgets"], plans, four)
    assert any(p and d and p["text"]["x"] != d["text"]["x"]
               for w in lay["widgets"] for p, d in [(plans[w["id"]], plan_of(w))])
