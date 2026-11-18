"""The content fit engine (firmware/fit_engine.py): every plan's boxes lie inside the widget and apart, its font within
its bounds and the ESP font families; a name with its value before the value alone; None where a widget is drawn as
before. Pure: fixtures only."""
import copy
import itertools
import json
import math
import re
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
PANELS = HERE.parents[1] / "plugins" / "devices" / "panels"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(PANELS / "firmware"))
import fit_engine as fit  # noqa: E402
import gen  # noqa: E402
import test_panels_gen as tg  # noqa: E402

CFG = dict(fit.DEFAULT_CFG)
DATE = gen.sample_text({"type": "date"})
KINDS = ("esp", "android")
SIZES = [(80, 40), (100, 54), (220, 54), (240, 120), (480, 320), (1920, 1080), (390, 120)]


def cyr(s):
    """Latin letters moved into the Cyrillic block (upper and lower), so a test file stays ASCII."""
    return "".join(chr(0x410 + ord(c) - 65) if "A" <= c <= "Z" else chr(0x430 + ord(c) - 97) if "a" <= c <= "z" else c
                   for c in s)


LONG60 = "Kitchen ceiling light over the island and the long dining ta"
TEXTS = ["TV", "Living room ceiling light", LONG60, cyr("Gostinaya komnata u okna"),
         cyr("Lyustra nad bolshim obedennym stolom v gostinoy"), "", "   "]
assert len(LONG60) == 60
DEG_C = fit.DEG + "C"
SIZING = [{"fit": True}, {"fit": False}, {"size": 26}, {"fit": True, "font": "clock"}]
TYPES = ("toggle", "button", "label", "dimmer", "sensor", "temp", "clock", "date")


def W(t, w, h, **kw):
    return {"id": "x", "type": t, "x": 0, "y": 0, "w": w, "h": h, **kw}


def _boxes(p):
    out = [("text", p["text"]["x"], p["text"]["y"], p["text"]["w"], p["text"]["h"])]
    if p["icon"]:
        out.append(("icon", p["icon"]["x"], p["icon"]["y"], p["icon"]["s"], p["icon"]["s"]))
    if p["cap"]:
        out.append(("cap", p["cap"]["x"], p["cap"]["y"], p["cap"]["w"], p["cap"]["h"]))
    return out


def check(p, w, kind):
    """Everything a plan promises, for any widget."""
    steps = fit.STEPS_ESP if kind == "esp" else fit.STEPS_ANDROID
    assert p["variant"] in ("one", "clock", "date", "value", "A", "B", "C")
    assert p["px"] in steps and p["lo"] in steps and p["hi"] in steps
    assert p["lo"] <= p["px"] <= p["hi"]
    assert p["text"]["px"] == p["px"] and p["text"]["align"] == p["align"] in fit.ALIGNS
    assert p["bold"] is (w.get("font") == "clock")
    bs = _boxes(p)
    for name, x, y, bw, bh in bs:
        assert all(isinstance(v, int) for v in (x, y, bw, bh)), name
        assert x >= 0 and y >= 0 and bw > 0 and bh > 0 and x + bw <= w["w"] and y + bh <= w["h"], (name, p)
    for a, b in itertools.combinations(bs, 2):
        apart = a[1] + a[3] <= b[1] or b[1] + b[3] <= a[1] or a[2] + a[4] <= b[2] or b[2] + b[4] <= a[2]
        assert apart, (a, b)
    lines = p["text"]["lines"]
    assert lines and len(lines) * fit.lh(p["px"]) <= p["text"]["h"]
    for ln in lines:
        assert fit.text_w(ln, p["px"], p["bold"]) <= p["text"]["w"] + 1e-9, (ln, p)
    if any(fit.ELL in ln for ln in lines):
        assert p["px"] == p["lo"] and p["ellipsis"]
    if p["variant"] in ("A", "B", "C", "value"):          # the value is never cut
        v = fit.value_sample(w, kind)
        assert {"A": lines[-1].endswith(" " + v), "B": lines[-1] == v, "C": lines == [v],
                "value": lines == [v]}[p["variant"]]
    if p["variant"] in ("A", "B"):
        assert p["head"] and lines[:len(p["head"]) - 1] == p["head"][:-1]
    else:
        assert p["head"] == []
    assert p["value_line"] is (p["variant"] == "B")
    if p["variant"] == "clock":
        assert lines == ["00:00"]
    if p["cap"]:
        c = p["cap"]
        assert len(c["lines"]) == 1 and p["lo"] <= c["px"] <= p["hi"]
        assert fit.text_w(c["lines"][0], c["px"], p["bold"]) <= c["w"] + 1e-9 and fit.lh(c["px"]) <= c["h"]
        assert c["px"] <= fit.CAP_CAPTION[kind]
        if fit.ELL in c["lines"][0]:
            assert c["px"] == p["lo"]
    if kind == "esp":
        assert p["px"] <= gen.MAXPX["big"]
        assert not p["cap"] or p["cap"]["px"] <= gen.MAXPX["text"]
    else:
        assert p["px"] <= 800
    assert json.loads(json.dumps(p)) == p


def matrix():
    for kind, (ww, hh), t, sz, icon in itertools.product(KINDS, SIZES, TYPES, SIZING, (None, "thermo")):
        texts = TEXTS if t not in ("clock", "date") else ["", "TV"]
        for i, txt in enumerate(texts):
            w = W(t, ww, hh, text=txt, align=fit.ALIGNS[i % 3], **sz)
            if icon:
                w["icon"] = icon
            if t in ("sensor", "temp"):
                w["suffix"] = DEG_C
                yield kind, w
                yield kind, dict(w, text_on="open", text_off="closed", suffix="")
            else:
                yield kind, w


def test_every_plan_of_the_matrix_keeps_its_promises():
    n, seen, c_plans = 0, set(), 0
    for kind, w in matrix():
        p = fit.plan(w, kind, CFG, DATE)
        if p is None:
            continue
        check(p, w, kind)
        n += 1
        seen.add((kind, w["type"], p["variant"]))
        if p["variant"] == "C":                           # C only when neither A nor B fits at the smallest font
            c_plans += 1
            assert fit._head_value(w["text"].strip(), fit.value_sample(w, kind), p["area"]["w"], p["area"]["h"],
                                   p["lo"], p["lo"], CFG, p["bold"], True) is None, w
    assert n > 3000 and c_plans > 0
    for kind in KINDS:
        assert {(kind, "dimmer", "A"), (kind, "dimmer", "B"), (kind, "toggle", "one"), (kind, "clock", "clock"),
                (kind, "date", "date"), (kind, "sensor", "value")} <= seen, kind
    assert ("android", "temp", "A") in seen and not any(k == "esp" and t == "temp" and v in "AB" for k, t, v in seen)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("t", ["dimmer", "sensor"])
@pytest.mark.parametrize("size", [(220, 54), (175, 90)])
def test_a_short_name_keeps_its_value_beside_or_under_it(kind, t, size):
    p = fit.plan(W(t, *size, text="Kitchen", fit=True), kind, CFG, DATE)
    assert p["variant"] in ("A", "B") and p["head"] == ["Kitchen"]


@pytest.mark.parametrize("kind", KINDS)
def test_a_long_name_in_a_small_dimmer_leaves_the_value_alone(kind):
    w = W("dimmer", 60, 30, text="Living room ceiling light", fit=True)
    p = fit.plan(w, kind, CFG, DATE)
    assert p["variant"] == "C" and p["text"]["lines"] == ["100%"] and p["head"] == [] and p["px"] == 12
    check(p, w, kind)


def test_head_value_directly():
    assert fit._head_value("Kitchen", "40%", 200, 40, 12, 240, CFG, False, False) == ("A", 32, ["Kitchen"])
    assert fit._head_value("Kitchen", "40%", 100, 60, 12, 240, CFG, False, False) == ("B", 24, ["Kitchen"])
    assert fit.text_w("Kitchen 40%", 24, False) > 100                                       # A did not fit there
    long = "Living room ceiling light over the table"
    assert fit._head_value(long, "40%", 60, 45, 12, 12, CFG, False, False) is None
    v, px, head = fit._head_value(long, "40%", 60, 45, 12, 12, CFG, False, True)
    assert px == 12 and head[-1].endswith(fit.ELL)


@pytest.mark.parametrize("t", fit.NONE_TYPES + ("bogus",))
def test_the_types_drawn_as_before_have_no_plan(t):
    for kind in KINDS:
        assert fit.plan(W(t, 240, 120, text="X"), kind, CFG, DATE) is None


def test_no_plan_for_blank_text_a_date_without_its_sample_or_a_bad_box():
    for kind, t, txt in itertools.product(KINDS, ("label", "toggle", "button"), ("", "   ", None)):
        assert fit.plan(W(t, 240, 120, text=txt), kind, CFG, DATE) is None
    for kind, ds in itertools.product(KINDS, ("", "  ", None, 5)):
        assert fit.plan(W("date", 240, 120), kind, CFG, ds) is None
    assert fit.plan(W("date", 240, 120), "esp", CFG, DATE) is not None
    for bad in ({"w": 0}, {"h": -5}, {"w": float("nan")}, {"w": True}, {"h": "80"}, {"w": float("inf")}):
        assert fit.plan(dict(W("toggle", 240, 120, text="TV"), **bad), "esp", CFG, DATE) is None, bad
    for size in (9, "x", True, float("nan")):
        assert fit.plan(W("toggle", 240, 120, text="TV", size=size), "esp", CFG, DATE) is None, size
    assert fit.plan(W("toggle", 20, 20, text="TV"), "esp", CFG, DATE) is None
    assert fit.plan(W("toggle", 240, 120, text="TV"), "tv", CFG, DATE) is None
    assert fit.plan("x", "esp", CFG, DATE) is None


def test_the_bounds_keep_fixed_size_and_auto():
    assert fit.plan(W("clock", 480, 320), "esp", CFG, DATE)["px"] > 40            # a clock is Auto by default
    p = fit.plan(W("toggle", 480, 320, text="TV"), "esp", CFG, DATE)              # fixed, no size: 40
    assert p["hi"] == 40 and p["px"] <= 40
    assert fit.plan(W("toggle", 480, 320, text="TV", size=26), "esp", CFG, DATE)["px"] <= 26
    assert fit.plan(W("toggle", 480, 320, text="TV", size=300), "esp", CFG, DATE)["px"] <= 240
    p = fit.plan(W("toggle", 480, 320, text="TV", size=300), "android", CFG, DATE)
    assert p["hi"] == 280 and p["px"] <= 280                         # Android: no family limit, the box limits it
    big = fit.plan(W("clock", 1920, 1080, fit=True), "android", CFG, DATE)
    assert 240 < big["px"] <= 800
    assert fit.plan(W("clock", 1920, 1080, fit=True), "esp", CFG, DATE)["px"] == 240
    p = fit.plan(W("toggle", 480, 320, text="TV", fit=True), "esp", dict(CFG, min_px=40, max_px=40), DATE)
    assert p["lo"] == p["hi"] == p["px"] == 40
    p = fit.plan(W("toggle", 480, 320, text="TV", fit=True), "android", dict(CFG, max_px=64), DATE)
    assert p["hi"] == 64


def test_temp_keeps_its_prefix_only_on_android():
    a = fit.plan(W("temp", 240, 120, text="Room", suffix=DEG_C), "android", CFG, DATE)
    e = fit.plan(W("temp", 240, 120, text="Room", suffix=DEG_C), "esp", CFG, DATE)
    assert a["head"] == ["Room"] and a["variant"] in ("A", "B")
    assert e["head"] == [] and e["variant"] == "value" and e["text"]["lines"] == ["-99.9" + DEG_C]


def test_bold_only_for_the_clock_font_and_align_in_both_forms():
    assert fit.plan(W("label", 240, 120, text="TV", font="clock"), "esp", CFG, DATE)["bold"] is True
    assert fit.plan(W("label", 240, 120, text="TV", font="x"), "esp", CFG, DATE)["bold"] is False
    for a, want in (("left", "left"), ("right", "right"), ("center", "center"), ("bogus", "center"), (None, "center")):
        p = fit.plan(W("label", 240, 120, text="TV", align=a), "android", CFG, DATE)
        assert p["align"] == p["text"]["align"] == want
    assert fit.LV_ALIGN == {"left": "LEFT", "center": "CENTER", "right": "RIGHT"}


@pytest.mark.parametrize("kind", KINDS)
def test_a_caption_goes_when_there_is_no_room_and_the_icon_stays(kind):
    small = fit.plan(W("sensor", 80, 40, text="Kitchen", icon="thermo"), kind, CFG, DATE)
    assert small["cap"] is None and small["icon"] and small["variant"] == "value"
    big = fit.plan(W("sensor", 240, 160, text="Kitchen", icon="thermo", fit=True), kind, CFG, DATE)
    assert big["cap"] and big["cap"]["lines"] == ["Kitchen"] and big["icon"]
    assert big["icon"]["y"] < big["cap"]["y"] < big["text"]["y"]
    check(big, W("sensor", 240, 160, text="Kitchen", icon="thermo", fit=True), kind)


def test_the_icon_beside_a_wide_box_and_over_a_tall_one():
    row = fit.plan(W("toggle", 220, 54, text="TV", icon="bulb"), "esp", CFG, DATE)
    assert row["icon"]["x"] < row["text"]["x"]
    col = fit.plan(W("toggle", 120, 120, text="TV", icon="bulb"), "esp", CFG, DATE)
    assert col["icon"]["y"] < col["text"]["y"]
    assert fit.plan(W("label", 120, 120, text="TV", icon="bulb"), "esp", CFG, DATE)["icon"] is None   # no icon on an ESP label
    assert fit.plan(W("label", 120, 120, text="TV", icon="bulb"), "android", CFG, DATE)["icon"]


def test_pre_and_join_give_the_text_a_consumer_draws():
    a = fit.plan(W("dimmer", 220, 54, text="Kitchen", fit=True), "esp", CFG, DATE)
    assert a["variant"] == "A" and a["head"] == ["Kitchen"]
    assert fit.pre(a) == "Kitchen " and fit.join(a, "40%") == "Kitchen 40%" and fit.join(a, "") == "Kitchen"
    w = W("dimmer", 116, 90, text="Living room ceiling", fit=True)
    for kind in KINDS:
        b = fit.plan(w, kind, CFG, DATE)
        assert b["variant"] == "B" and b["head"] == ["Living room", "ceiling"] and b["px"] == 18, b
        assert fit.pre(b) == "Living room\nceiling\n" and fit.join(b, "40%") == "Living room\nceiling\n40%"
        assert fit.join(b, "") == "Living room\nceiling"
    others = [fit.plan(W("label", 240, 120, text="TV"), "esp", CFG, DATE),
              fit.plan(W("clock", 240, 120), "esp", CFG, DATE),
              fit.plan(W("date", 240, 120), "esp", CFG, DATE),
              fit.plan(W("temp", 240, 120, text="Room"), "esp", CFG, DATE),
              fit.plan(W("dimmer", 60, 30, text="Living room ceiling light", fit=True), "esp", CFG, DATE)]
    assert [p["variant"] for p in others] == ["one", "clock", "date", "value", "C"]
    for p in others:
        assert fit.pre(p) == "" and fit.join(p, "40%") == "40%" and fit.join(p, "") == ""
    for p in others + [a, b]:
        assert not fit.join(p, "").endswith((" ", "\n")) and fit.join(p, "40%").endswith("40%")


def test_the_constants_match_the_generator_the_pages_and_the_words():
    assert fit.TILE_ICONS == gen.TILE_ICONS and fit.ICON_TYPES == gen.ICON_TYPES
    assert fit.STEPS_ESP[-1] == gen.MAXPX["big"] == fit.CAP["esp"] and gen.MAXPX["text"] in fit.STEPS_ESP
    assert fit.CAP_CAPTION["esp"] == gen.MAXPX["text"] and fit.STEPS_ANDROID[-1] == fit.CAP["android"] == 800
    assert fit.STEPS_ANDROID[:len(fit.STEPS_ESP)] == fit.STEPS_ESP
    for page in ("view.html", "builder.html"):
        src = (PANELS / "static" / page).read_text(encoding="utf-8")
        assert re.search(r"const FONT_CAP_ESP = (\d+)", src).group(1) == "240", page
    ru = json.loads((PANELS / "i18n.json").read_text(encoding="utf-8"))["ru"]
    assert {k: v for k, v in fit.WORDS.items()} == {k: (k, ru[k]) for k in ("off", "yes", "no")}
    assert fit.BOUNDS["min_px"][1] <= fit.BOUNDS["max_px"][0]
    assert all(lo <= fit.DEFAULT_CFG[k] <= hi for k, (lo, hi) in fit.BOUNDS.items())
    assert set(fit.BOUNDS) == set(fit.DEFAULT_CFG)
    assert gen.fit is fit


def test_clean_cfg():
    for raw in ([1], "x", None, 5):
        assert fit.clean_cfg(raw) == fit.DEFAULT_CFG
    got = fit.clean_cfg({"pad_px": 99, "min_px": True, "max_px": "80", "icon_pct": 30, "zz": 1})
    assert got == dict(fit.DEFAULT_CFG, icon_pct=30) and "zz" not in got


def test_fit_on_only_for_true_and_never_on_a_knob():
    assert fit.fit_on({"fit_content": True}, False) is True
    assert fit.fit_on({"fit_content": True}, True) is False
    for v in ("true", 1, False, None):
        assert fit.fit_on({"fit_content": v}, False) is False
    assert fit.fit_on({}, False) is False


def test_a_plan_is_the_same_on_every_call():
    w = W("dimmer", 220, 54, text=cyr("Lyustra"), fit=True, icon="bulb")
    assert fit.plan(copy.deepcopy(w), "esp", CFG, DATE) == fit.plan(w, "esp", dict(CFG), DATE)
    assert w == W("dimmer", 220, 54, text=cyr("Lyustra"), fit=True, icon="bulb")      # the widget is not touched


@pytest.mark.parametrize("hw", tg.SCREENS)
def test_the_generator_draws_with_the_plans_only_when_the_switch_is_true(hw):
    lay = tg.layout(hw)
    base = gen.generate(tg.NAME, copy.deepcopy(lay))
    for v in (False, "true", 1):
        assert gen.generate(tg.NAME, dict(copy.deepcopy(lay), fit_content=v)) == base, v
    assert gen.generate(tg.NAME, dict(copy.deepcopy(lay), fit_content=True)) != base


def test_lh_and_gap():
    assert fit.lh(12) == math.ceil(12 * 1.17) == 15 and fit.lh(100) == 117
    assert fit.gap(40) == 2 and fit.gap(200) == 6


def _ellipsized_ref(text, px, width, bold, n, last_width):
    """The cut as a plain loop (one char at a time, measured each time): the engine must give the same."""
    if n < 1 or last_width <= 0:
        return None
    lines = fit.wrap(text, px, width, bold, 10 ** 6)
    if lines is None:
        return None
    if len(lines) <= n and fit.text_w(lines[-1], px, bold) <= last_width:
        return lines, False
    head, rest = lines[:n - 1], " ".join(lines[n - 1:])
    while rest:
        rest = rest[:-1].rstrip()
        if rest and fit.text_w(rest + fit.ELL, px, bold) <= last_width:
            return head + [rest + fit.ELL], True
    return None


@pytest.mark.parametrize("bold", [False, True])
def test_the_cut_matches_the_plain_loop(bold):
    texts = [t for t in TEXTS if t.strip()] + [LONG60 * 3, "a  b   c " * 9, "W" * 70, cyr("Ochen dlinnoe slovo") * 5,
                                               "1 " * 40, "x"]
    for text, px, width, n, last in itertools.product(texts, (10, 14, 26, 40), (30, 61.5, 120, 400), (1, 2, 3),
                                                      (1, 25, 60, 119.9)):
        assert fit._ellipsized(text, px, width, bold, n, last) == _ellipsized_ref(text, px, width, bold, n, last)


def test_a_4096_char_text_plans_quickly():
    import time
    words = ("Kitchen ceiling light " * 200)[:4096]
    one = "W" * 4096
    t0 = time.perf_counter()
    for kind in KINDS:
        for text in (words, one):
            for t in ("label", "toggle", "dimmer", "sensor"):
                w = W(t, 80, 40, text=text, fit=True)
                p = fit.plan(w, kind, CFG, DATE)
                if p is not None:
                    check(p, w, kind)
    assert time.perf_counter() - t0 < 5
