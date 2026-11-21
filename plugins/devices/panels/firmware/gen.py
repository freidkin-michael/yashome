"""ESPHome firmware generator for LVGL wall panels.

generate(name, layout, starter=...) turns one panel layout into the files
of an ESPHome project: "main.yaml" plus the "icons/<file>.png" it references. A firmware has no language:
its labels are the layout's, the rest the house sends in its own (WORDS_TOPIC, the date on home/clock/date).
Widgets are static LVGL objects updated from MQTT, so a layout change means a
rebuild and an OTA flash. Everything board-specific lives in ../profiles/<hw>.yaml.

Profile format (YAML): label, kind (canvas; list = a knob, gen_knob.py), native {w, h}, rotation (default),
console (logger hardware_uart), lvgl_buffer, can (widget types; [] = all),
yaml (ESPHome text inserted verbatim; must define display `lcd` and light
`backlight`, must not use a key in GEN_KEYS), lists (section -> list items merged
into the generator's i2c/sensor/binary_sensor/interval), touch (body of the one
touchscreen item, id `touch`), options (layout flag -> more lists), ble (the board sends the house's
beacon: "on" by default, "opt" only when a panel asks; absent = never). Profile text
may use ${name} and ${t_<key>} (a translated word from EN/STRINGS).
"""
import base64
import gzip
import hashlib
import json
import re
import sys
import warnings
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import page_engine as pages  # noqa: E402  the one page engine of every panel (page_engine.py, next to this file)
import fit_engine as fit  # noqa: E402,F401  the shared fit engine; the server reads it as gen.fit
PROFILES_DIR = HERE.parent / "profiles"
ICONS_DIR = HERE / "icons"

DEG = "\u00b0"
DASH = "\u2014"
MIDDOT = "\u00b7"
WIFI_GLYPH = "\uf1eb"

EN = {
    "net_boot": "Connecting to Wi-Fi",
    "net_wifi": "No Wi-Fi",
    "net_home": "No link to home",
    "starter_title": "New panel",
    "starter_hint": "Dashboard: Add -> Panel",
    "ac_title": "Air conditioner",
    "ac_room": "in the room",
    "wx_feels": "feels like",
    "wx_ms": "m/s",
    "date_sample": "Sun 30 September",
    "restart": "restart",
    "safe_mode": "safe mode",
    "factory_reset": "factory reset",
    "reset_reason": "reset reason",
    "temperature": "temperature",
    "humidity": "humidity",
    "illuminance": "illuminance",
    "motion": "motion",
}
EN_WX = {
    0: "Clear", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast", 45: "Fog", 48: "Rime fog",
    51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle", 56: "Freezing drizzle", 57: "Freezing drizzle",
    61: "Light rain", 63: "Rain", 65: "Heavy rain", 66: "Freezing rain", 67: "Freezing rain",
    71: "Light snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains", 80: "Showers", 81: "Showers",
    82: "Heavy showers", 85: "Snowfall", 86: "Heavy snowfall", 95: "Thunderstorm", 96: "Thunderstorm with hail",
    99: "Thunderstorm with hail",
}
EN_REMOTE = {
    "power": "power", "on": "on", "off": "off", "volume up": "vol_up", "volume down": "vol_down",
    "mute": "mute", "channel +": "ch_up", "channel -": "ch_down", "up": "up", "down": "down",
    "left": "left", "right": "right", "ok": "ok", "back": "back", "home": "home", "menu": "menu",
    "info": "info", "exit": "exit", "source": "source", "delete": "del", "previous": "prev",
    "next": "next", "rewind": "rew", "fast forward": "ff", "red": "red", "green": "green",
    "yellow": "yellow", "blue": "blue", "stop": "stop", "pause": "pause", "play": "play",
    "guide": "guide", "tools": "tools",
}
def _strings() -> dict:
    """The firmware's words in other languages: keys fw:<key>, fw:wx:<code>, fw:remote:<icon> (names
    joined by |) in the plug-in's i18n.json, next to the dashboard's words."""
    try:
        data = json.loads((HERE.parent / "i18n.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for lang, words in data.items():
        t = out.setdefault(lang, {"wx": {}, "remote": {}})
        for k, v in words.items():
            parts = k.split(":", 2)
            if parts[0] != "fw" or not isinstance(v, str):
                continue
            if len(parts) == 3 and parts[1] == "wx":
                t["wx"][int(parts[2])] = v
            elif len(parts) == 3 and parts[1] == "remote":
                t["remote"].update({name: parts[2] for name in v.split("|")})
            else:
                t[parts[1]] = v
    return {lang: t for lang, t in out.items() if len(t) > 2}


STRINGS = _strings()
LANGS = ("en",) + tuple(STRINGS)
ESP_WIDGETS = ("clock", "date", "label", "sensor", "temp", "toggle", "dimmer", "button", "weather", "ac", "remote")


def tr(lang, key):
    return STRINGS.get(lang, {}).get(key, EN[key])


# The words a screen shows that are not the layout's own (its labels are typed by hand): the house sends them in its
# language, retained on WORDS_TOPIC ({key: text, "wx": {code: text}}); the firmware keeps the last ones (flash) and has
# only the English ones of its own, until the first come. So a firmware never depends on a language.
WORDS_TOPIC = "home/clock/words"
WORD_LEN = 64
SCREEN_WORDS = ("net_boot", "net_wifi", "net_home", "starter_title", "starter_hint", "ac_title", "ac_room", "wx_feels", "wx_ms")


def words(lang):
    """WORDS_TOPIC's payload in that language: every word of a screen and a knob, and the weather's."""
    out = {k: tr(lang, k) for k in SCREEN_WORDS}
    out["wx"] = {str(c): t for c, t in wx_words(lang).items()}
    return out


def word_globals(keys):
    # std::array (an initial value of its own type: ESPHome's array constructor would match a bare {} too)
    return ["  - { id: g_w_%s, type: 'std::array<char, %d>', restore_value: yes, initial_value: 'std::array<char, %d>{}' }"
            % (k, WORD_LEN, WORD_LEN) for k in keys]


def wexpr(key, en):
    """C++: the house's word for key, else its English one."""
    return f"(id(g_w_{key})[0] ? (const char *) id(g_w_{key}).data() : {js(en)})"


def words_msg(keys, apply_lines=(), wx=False):
    """on_message body for WORDS_TOPIC: keep each word (and the weather's), then apply_lines (labels that show one)."""
    lines = ["        - lambda: |-",
             "            json::parse_json(x, [&](JsonObject r) -> bool {"]
    for k in keys:
        lines.append(f'              {{ const char *v = r[{js(k)}] | ""; if (*v) {{ strncpy(id(g_w_{k}).data(), v, {WORD_LEN - 1});'
                     f' id(g_w_{k})[{WORD_LEN - 1}] = 0; }} }}')
    if wx:
        lines += ['              JsonObject w = r["wx"];',
                  "              if (!w.isNull()) { id(g_wx).clear(); for (JsonPair kv : w) id(g_wx)[atoi(kv.key().c_str())] = kv.value().as<std::string>(); }"]
    lines += ["              return true;", "            });"]
    return lines + ["            " + a for a in apply_lines]


def wx_words(lang):
    return STRINGS.get(lang, {}).get("wx", EN_WX)


def has_cyrillic(s):   # i18n: a text that needs the Cyrillic glyphs
    return any("\u0400" <= c <= "\u04ff" for c in s)


# the house may speak any language it has words for: the fonts of what it sends carry all their glyphs
HOUSE_CYRILLIC = any(has_cyrillic(json.dumps(t, ensure_ascii=False)) for t in STRINGS.values())
LETTERS = "".join(chr(c) for c in range(0x41, 0x5B)) + "".join(chr(c) for c in range(0x61, 0x7B)) \
    + ("".join(chr(c) for c in range(0x410, 0x450)) + "\u0401\u0451" if HOUSE_CYRILLIC else "")   # i18n: the Cyrillic letters


RM_BY_NAME = dict(EN_REMOTE)    # labels are input data: match every language
for _t in STRINGS.values():
    RM_BY_NAME.update(_t.get("remote", {}))

RESET_BTN = (0, 0, 36, 36)      # hold the brand icon RESET_HOLD_S s -> factory reset
RESET_HOLD_S = 10
PAGE_NAMES_X = RESET_BTN[2] + 4     # the names start right of the brand icon's hold zone...
STATUS_W = 140                  # ...and end left of Wi-Fi at 100 %, the link dot and the motion dot
SWIPE_TOP = 40                  # 2+ pages: a swipe from below the status row turns the page...
PAGE_CHAR_PX = 11               # Roboto 500 at 20 px: Latin and Cyrillic words measured 9.7-11.1 px a letter
PAGE_NAME_LETTERS = re.compile("[ -~\u00a0-\u017f\u0391-\u03a1\u03a3-\u03ce\u0400-\u0486\u0488-\u0513"     # i18n
                               "\u2013\u2014\u2018-\u201e\u2022\u2026\u20ac\u2116]*")     # i18n: all in Roboto, read from its cmap
BRAND_PX = 30
RESET_ZONE = (RESET_BTN[0], RESET_BTN[0] + RESET_BTN[2],
              RESET_BTN[1], RESET_BTN[1] + RESET_BTN[3])

MAXPX = {"big": 240, "text": 80}
WFACTOR = 0.56


def desired_px(w):
    """Font size the widget wants, before the family cap."""
    if tile_icon(w):            # under an icon: half the height; a value under its caption 0.38 (view.html)
        cap = bool(tile_caption(w))
        w = dict(w, h=int(w["h"] * (0.38 if cap else 0.5)), **({"text": ""} if cap else {}))
    pad = int(w.get("pad", 8))
    ih = max(6, w["h"] - 2 * pad)
    iw = max(6, w["w"] - 2 * pad)
    if not w.get("fit", w["type"] == "clock"):
        return max(8, int(w.get("size", 40)))
    txt = sample_text(w)
    return max(8, int(min(ih, iw / max(1, len(txt) * WFACTOR))))


def fam(w):
    """Family = glyph set, not typeface: a big size gets only the glyphs it uses."""
    return "big" if desired_px(w) > MAXPX["text"] else "text"


def sample_text(w):
    """Worst-case text of a widget, used to fit the font to the box."""
    t = w["type"]
    if t == "clock":
        return "00:00"
    if t == "date":
        return max((tr(lang, "date_sample") for lang in LANGS), key=len)     # the house may speak any of them
    if t in ("temp", "sensor"):
        on_t, off_t = w.get("text_on"), w.get("text_off")
        if on_t or off_t:
            word = max([str(on_t or ""), str(off_t or "")], key=len)
            return (w.get("text", "") + word).strip()
        return (w.get("text", "") + "-99.9" + w.get("suffix", "")).strip()
    if t == "dimmer":
        return (w.get("text", "") + " 100%").strip()
    return w.get("text", "Ag") or "Ag"


def climate_kind(w) -> str:
    """'temp' or 'hum' when the widget shows a measured temperature or a humidity (by its type or its topic), else ''."""
    t = str(w.get("state_topic") or "").lower()
    if "humid" in t:
        return "hum"
    return "temp" if w.get("type") == "temp" or "temperature" in t or "room_temp" in t else ""


def value_expr(w):
    """C++ value of a label: a temperature or a humidity as every screen shows it, a whole number held until the value is
    0.6 away; anything else the string the device sent ("decimals" of older layouts: ignored)."""
    k = climate_kind(w)
    if k:
        return ('[&]{ static int shown = -10000; float v = atof(x.c_str());'
                ' if (shown == -10000 || fabsf(v - shown) >= 0.6f) shown = (int) lroundf(v);'
                ' char b[16]; snprintf(b, sizeof(b), "%d", shown); return std::string(b); }()')
    return "std::string(x)"


def fit_px(w):
    return max(8, min(MAXPX[fam(w)], desired_px(w)))


def font_id(f, px):
    return f"f_{f}_{px}"


def js(s):
    """A string as a JSON literal: valid as a YAML double-quoted scalar and in C++."""
    return json.dumps(s, ensure_ascii=False)


DIM_DARK_TEXT = "0xFFFFFF"


def dim_apply(w, idx, level_expr, plan=None):
    """C++ line redrawing a dimmer caption: a copy clipped to the fill and one
    clipped to the rest, so the colour edge follows the fill pixel for pixel.
    With a fit plan the label sits at the plan's x and the value follows pre(plan)."""
    wid = "w_" + w["id"]
    x0, bw = w["x"], max(1, w["w"])
    if plan:
        lbl_x = f"{plan['text']['x']} - fw_"
        text = f"std::string({js(fit.pre(plan))}) + to_string(lv_) + \"%\""
    else:
        lbl_x = "-fw_"
        text = f"std::string({js(w.get('text', ''))}) + \" \" + to_string(lv_) + \"%\""
    return (f"int lv_ = {level_expr}; int fw_ = (id(g_dim_on{idx}) ? lv_ : 0) * {bw} / 100; "
            f"if (fw_ < 0) fw_ = 0; if (fw_ > {bw}) fw_ = {bw}; "
            f"lv_obj_set_width(id({wid}_clipa), fw_); "
            f"lv_obj_set_x(id({wid}_clipb), {x0} + fw_); lv_obj_set_width(id({wid}_clipb), {bw} - fw_); "
            f"lv_obj_set_x(id({wid}_lbl), {lbl_x}); "
            f"std::string t_ = {text}; "
            f"lv_label_set_text(id({wid}_lbl), t_.c_str()); lv_label_set_text(id({wid}_lbl2), t_.c_str());")


TILE_ICONS = ("bulb", "plug", "thermo", "drop", "fan", "tv", "ac")     # parts/02_layouts.py _TILE_ICONS: icons/tile_<k>.png
ICON_TYPES = ("toggle", "dimmer", "button", "sensor", "temp")         # the ESP widgets that draw one
TILE_LIT, TILE_VALUE, TILE_OFF, TILE_CAP = "0xFFD54A", "0x7FC4FF", "0x8A94A6", "0xAAB4C3"   # view.html's colours


def tile_icon(w):
    """The icon an ESP widget draws over its text, or None."""
    return w.get("icon") if w.get("type") in ICON_TYPES and w.get("icon") in TILE_ICONS else None


def tile_caption(w):
    """A sensor's own text goes under its icon as a caption, the value below it (view.html)."""
    return str(w.get("text") or "") if tile_icon(w) and w["type"] == "sensor" else ""


def cap_glyphs(chars):
    """A caption font's glyphs: the captions' letters that Roboto has (a glyphset draws no other either)."""
    return sorted(c for c in chars if c.isprintable() and PAGE_NAME_LETTERS.fullmatch(c))


def tile_plan(w, px):
    """The view's column: the icon (0.36 of the smaller side), the caption, the text in font px, 3 % of the height
    apart, centred. (icon side, icon top, caption px, caption top, text top), from the widget's top."""
    s, gap = int(round(min(w["w"], w["h"]) * 0.36)), w["h"] * 0.03
    cap_px = min(MAXPX["text"], max(10, int(round(w["h"] * 0.12)))) if tile_caption(w) else 0
    cap_h = cap_px * 1.2 + gap if cap_px else 0
    top = (w["h"] - s - gap - cap_h - px * 1.17) / 2
    return s, int(round(top)), cap_px, int(round(top + s + gap)), int(round(top + s + gap + cap_h))


def tile_image(A, w, wid, px, pos, ind, s=None):
    """The icon's image line; pos: its place, as LVGL keys; s: its side (default the view's column).
    Its first colour: a value's blue, else off."""
    if s is None:
        s = tile_plan(w, px)[0]
    col = TILE_VALUE if w["type"] in ("sensor", "temp") else TILE_OFF
    A(f"{ind}- image: {{ id: {wid}_i, {pos}, src: ic_tile_{tile_icon(w)}_{s}, image_recolor: {col},"
      f" image_recolor_opa: COVER, clickable: false }}")


def tile_mid(w, px):
    """(icon centre, text centre) as offsets from the widget's centre: for the children of a button (align CENTER)."""
    s, top, _, _, ty = tile_plan(w, px)
    return int(round(top + s / 2 - w["h"] / 2)), int(round(ty + px * 1.17 / 2 - w["h"] / 2))


def tile_recolor(wid, lit):
    """The handler line that lights the icon while C++ lit is true."""
    return f"        - lambda: 'lv_obj_set_style_image_recolor(id({wid}_i), lv_color_hex(({lit}) ? {TILE_LIT} : {TILE_OFF}), 0);'"


# The content fit (fit_engine.py): a widget with a plan (g.plans, only when the panel's fit_content is on) is drawn
# at the plan's boxes, font px and alignment; one without a plan is drawn as before, byte for byte.
def hb(p):
    """A plan label's height: from its text top to the bottom of the content area. An LVGL CLIP label wraps
    first and clips second, so a wrapped tail shows while there is room and never leaves the widget."""
    return p["area"]["y"] + p["area"]["h"] - p["text"]["y"]


def ofs(outer, pos, size):
    """The align CENTER offset that puts a child of that size at pos in its parent (LVGL: outer/2 - size/2)."""
    return pos - (outer // 2 - size // 2)


def font_key(g, w):
    """(family, px) of a widget's main font: the plan's px when it has one, else as before."""
    p = g.plans.get(id(w))
    if p:
        return ("big" if p["px"] > MAXPX["text"] else "text", p["px"])
    return (fam(w), fit_px(w))


def drawn_chars(w, p):
    """Every glyph a planned widget's label may draw: its fixed lines, or what its live value can show."""
    t = w["type"]
    words = str(w.get("suffix") or "") + str(w.get("text_on") or "") + str(w.get("text_off") or "")
    if t == "clock":
        return "0123456789:"
    if t == "date":         # the letters and every language's date punctuation
        return LETTERS + "0123456789 " + "".join(tr(lang, "date_sample") for lang in LANGS)
    if t == "dimmer":
        return fit.pre(p) + "0123456789%"
    if t == "sensor":
        return fit.pre(p) + DASH + "0123456789-." + words
    if t == "temp":
        return "0123456789-" + words
    return "".join(p["text"]["lines"])


def has_cap(g, w):
    """Whether the widget draws a caption ({wid}_cap): the plan's, else the view's column."""
    p = g.plans.get(id(w))
    return (p["cap"] is not None) if p else bool(tile_caption(w))


def tile_s(g, w):
    """The side of a widget's icon image: the plan's, else the view's column."""
    p = g.plans.get(id(w))
    return p["icon"]["s"] if p and p["icon"] else tile_plan(w, fit_px(w))[0]


WX_KINDS = ("sun", "moon", "psun", "pmoon", "cloud", "fog", "drizzle", "rain", "snow", "storm")
WX_ICON_PX = 96
WX_DIV = {"now": 7.0, "hours": 11.0, "days": 11.0, "both": 15.5}


def wx_mode(w):
    m = w.get("mode") or "auto"
    if m in WX_DIV:
        return m
    if w["h"] >= 260 and w["w"] >= 340:
        return "both"
    return "hours" if w["h"] >= 170 else "now"


def wx_plan(w):
    """All weather tile sizes in pixels, so fonts, objects and the lambda agree."""
    mode = wx_mode(w)
    fs = min(w["h"] / WX_DIV[mode], w["w"] / 16.0)

    def px(k):
        return max(8, int(round(fs * k)))
    p = {"mode": mode, "fs": fs, "padx": int(w["w"] * 0.04), "pady": int(w["h"] * 0.03),
         "ico": px(3.3), "big": min(MAXPX["big"], px(2.6)), "cond": min(MAXPX["text"], px(1.0)),
         "sub": min(MAXPX["text"], px(0.72)), "cell": min(MAXPX["text"], px(0.7)), "cico": px(1.4)}
    inner = w["w"] - 2 * p["padx"]
    p["nh"] = max(3, min(8, int(inner / (fs * 3.6)))) if mode in ("hours", "both") else 0
    p["nd"] = max(3, min(7, int(inner / (fs * 4.0)))) if mode in ("days", "both") else 0
    return p


def wx_fonts(w):
    p = wx_plan(w)
    out = {("big" if p["big"] > MAXPX["text"] else "text", p["big"])}
    for k in ("cond", "sub", "cell"):
        out.add(("text", p[k]))
    return out


def wx_emit(A, w, fg):
    p = wx_plan(w)
    wid = "w_" + w["id"]
    bg = hexcol(w.get("bg"), "0x232A36")
    fs, padx, pady = p["fs"], p["padx"], p["pady"]
    inner = w["w"] - 2 * padx
    f_big = font_id("big" if p["big"] > MAXPX["text"] else "text", p["big"])
    f_cond, f_sub, f_cell = font_id("text", p["cond"]), font_id("text", p["sub"]), font_id("text", p["cell"])
    A("        - obj:")
    A(f"            id: {wid}")
    A(f"            x: {w['x']}")
    A(f"            y: {w['y']}")
    A(f"            width: {w['w']}")
    A(f"            height: {w['h']}")
    A(f"            bg_color: {bg}")
    A("            bg_opa: COVER")
    A("            radius: 14")
    A("            border_width: 0")
    A("            pad_all: 0")
    A("            scrollable: false")
    A("            clickable: false")
    A("            widgets:")
    now_h = p["ico"]
    _strips = (1 if p["nh"] else 0) + (1 if p["nd"] else 0)
    _need = 2 * pady + now_h + _strips * (int(fs * 0.5) + int(fs * 0.45) + 3 * int(p["cell"] * 1.17) + p["cico"])
    spare0 = max(0, (w["h"] - _need) // (_strips + 2))
    A(f"              - image: {{ id: {wid}_ico, x: {padx}, y: {pady + spare0}, src: wx_cloud, scale: {p['ico'] / WX_ICON_PX:.3f} }}")
    tx = padx + p["ico"] + int(fs * 0.4)
    tw = int(p["big"] * 0.56 * 3.6)
    ty = pady + spare0 + max(0, (now_h - int(p["big"] * 1.17)) // 2)
    A(f"              - label: {{ id: {wid}_t, x: {tx}, y: {ty}, width: {tw}, text: \"--{DEG}\", text_font: {f_big}, text_color: {fg} }}")
    dx = tx + tw + int(fs * 0.4)
    dw = max(20, w["w"] - padx - dx)
    cy = pady + spare0 + now_h // 2
    if dw >= 8 * fs:
        A(f"              - label: {{ id: {wid}_cond, x: {dx}, y: {cy - int(p['cond'] * 1.17) - int(fs * 0.05)}, width: {dw},"
          f" long_mode: DOT, text: \"{DASH}\", text_font: {f_cond}, text_color: {fg} }}")
        A(f"              - label: {{ id: {wid}_sub, x: {dx}, y: {cy + int(fs * 0.1)}, width: {dw},"
          f" long_mode: DOT, text: \"\", text_font: {f_sub}, text_color: 0x8A93A3 }}")
    else:
        dy0 = pady + spare0 + now_h + int(fs * 0.2)
        A(f"              - label: {{ id: {wid}_cond, x: {padx}, y: {dy0}, width: {inner}, long_mode: DOT, text: \"{DASH}\", text_font: {f_cond}, text_color: {fg} }}")
        A(f"              - label: {{ id: {wid}_sub, x: {padx}, y: {dy0 + int(p['cond'] * 1.17)}, width: {inner}, long_mode: DOT, text: \"\", text_font: {f_sub}, text_color: 0x8A93A3 }}")
        now_h += int(fs * 0.2) + int(p['cond'] * 1.17) + int(p['sub'] * 1.17)
    inner = w["w"] - 2 * padx
    line_h = int(p["cell"] * 1.17)
    strips = (1 if p["nh"] else 0) + (1 if p["nd"] else 0)
    need = pady + now_h + strips * (int(fs * 0.5) + int(fs * 0.45) + 3 * line_h + p["cico"]) + pady
    spare = max(0, (w["h"] - need) // (strips + 2))
    y = pady + spare + now_h + int(fs * 0.5)
    for strip, n in (("h", p["nh"]), ("d", p["nd"])):
        if not n:
            continue
        A(f"              - obj: {{ x: {padx}, y: {y}, width: {inner}, height: 1, bg_color: 0x2A3240, bg_opa: COVER,"
          f" border_width: 0, radius: 0, pad_all: 0, scrollable: false, clickable: false }}")
        y += int(fs * 0.45)
        cw = inner / n
        for k in range(n):
            cx = padx + int(k * cw)
            cwi = int(cw)
            A(f"              - label: {{ id: {wid}_{strip}{k}_k, x: {cx}, y: {y}, width: {cwi}, text_align: CENTER,"
              f" text: \"\", text_font: {f_cell}, text_color: 0x8A93A3 }}")
            ix = cx + (cwi - p["cico"]) // 2
            A(f"              - image: {{ id: {wid}_{strip}{k}_i, x: {ix}, y: {y + line_h}, src: wx_cloud,"
              f" scale: {p['cico'] / WX_ICON_PX:.3f} }}")
            A(f"              - label: {{ id: {wid}_{strip}{k}_t, x: {cx}, y: {y + line_h + p['cico'] + int(fs * 0.1)}, width: {cwi},"
              f" text_align: CENTER, text: \"\", text_font: {f_cell}, text_color: {fg} }}")
            A(f"              - label: {{ id: {wid}_{strip}{k}_p, x: {cx}, y: {y + 2 * line_h + p['cico'] + int(fs * 0.1)}, width: {cwi},"
              f" text_align: CENTER, text: \"\", text_font: {f_cell}, text_color: 0x6FB5FF }}")
        y += 3 * line_h + p["cico"] + int(fs * 0.5) + spare


WX_KIND_CPP = r"""
            auto kind = [](int c, bool day) -> int {
              if (c == 0 || c == 1) return day ? 0 : 1;
              if (c == 2) return day ? 2 : 3;
              if (c == 3) return 4;
              if (c == 45 || c == 48) return 5;
              if (c >= 51 && c <= 57) return 6;
              if ((c >= 61 && c <= 67) || (c >= 80 && c <= 82)) return 7;
              if ((c >= 71 && c <= 77) || c == 85 || c == 86) return 8;
              if (c >= 95) return 9;
              return 4;
            };"""
WX_IMG_CPP = r"""
            esphome::image::Image* ic[] = {id(wx_sun), id(wx_moon), id(wx_psun), id(wx_pmoon), id(wx_cloud),
                                           id(wx_fog), id(wx_drizzle), id(wx_rain), id(wx_snow), id(wx_storm)};
            char b[160];
            json::parse_json(x, [&](JsonObject r) -> bool {"""


def wx_txt_cpp():
    """C++: a WMO weather code to the house's words for it (WORDS_TOPIC), else the English ones."""
    groups = {}
    for code, word in EN_WX.items():
        groups.setdefault(word, []).append(code)
    lines = ["            auto txt = [](int c) -> const char* {",
             "              auto it = id(g_wx).find(c); if (it != id(g_wx).end()) return it->second.c_str();",
             "              switch (c) {"]
    for word, codes in groups.items():
        cases = " ".join(f"case {c}:" for c in codes)
        lines.append(f"                {cases} return {js(word)};")
    lines += ["                default: return \"\";", "              }", "            };"]
    return "\n".join(lines)


def wx_msg(widgets):
    """on_message body for the weather JSON: one lambda updates every weather tile."""
    lines = ["        - lambda: |-", WX_KIND_CPP + "\n" + wx_txt_cpp() + WX_IMG_CPP]
    sub = js("%s %d" + DEG + " " + MIDDOT + " %d%% " + MIDDOT + " %d %s")
    feels, ms = wexpr("wx_feels", EN["wx_feels"]), wexpr("wx_ms", EN["wx_ms"])
    for w in widgets:
        p = wx_plan(w)
        wid = "w_" + w["id"]
        L = lines.append
        L(f'              snprintf(b, sizeof(b), "%d{DEG}", (int) r["t"]); lv_label_set_text(id({wid}_t), b);')
        L(f'              lv_label_set_text(id({wid}_cond), txt((int) r["c"]));')
        L(f'              snprintf(b, sizeof(b), {sub}, {feels}, (int) r["f"], (int) r["h"], (int) r["w"], {ms});')
        L(f'              lv_label_set_text(id({wid}_sub), b);')
        L(f'              lv_image_set_src(id({wid}_ico), ic[kind((int) r["c"], (int) r["d"] != 0)]->get_lv_image_dsc());')
        for strip, n, key in (("h", p["nh"], "hr"), ("d", p["nd"], "dy")):
            if not n:
                continue
            L(f'              {{ JsonArray a = r["{key}"];')
            for k in range(n):
                L(f'                if (a.size() > {k}) {{ JsonObject o = a[{k}];')
                L(f'                  lv_label_set_text(id({wid}_{strip}{k}_k), o["k"] | "");')
                if strip == "h":
                    L(f'                  snprintf(b, sizeof(b), "%d{DEG}", (int) o["t"]); lv_label_set_text(id({wid}_{strip}{k}_t), b);')
                    L(f'                  lv_image_set_src(id({wid}_{strip}{k}_i), ic[kind((int) o["c"], (int) o["d"] != 0)]->get_lv_image_dsc());')
                else:
                    L(f'                  snprintf(b, sizeof(b), "%d{DEG} / %d{DEG}", (int) o["hi"], (int) o["lo"]); lv_label_set_text(id({wid}_{strip}{k}_t), b);')
                    L(f'                  lv_image_set_src(id({wid}_{strip}{k}_i), ic[kind((int) o["c"], true)]->get_lv_image_dsc());')
                L('                  int pp = (int) o["p"]; if (pp >= 20) snprintf(b, sizeof(b), "%d%%", pp); else b[0] = 0;')
                L(f'                  lv_label_set_text(id({wid}_{strip}{k}_p), b); }}')
            L('              }')
    lines.append("              return true;")
    lines.append("            });")
    return lines


AC_DIV = 10.5    # AC buttons are not checkable: highlight comes only from state topics
AC_ICONS = ("cool", "heat", "dry", "fan", "auto", "low", "med", "max", "on", "off")
AC_ICON_PX = 64
AC_COLOURED = ("cool", "heat", "dry")   # drawn in their colour (make_icons.py AC_COLOURS): never recoloured


def ac_plan(w):
    fs = min(w["h"] / AC_DIV, w["w"] / 14.0)

    def px(k):
        return max(8, int(round(fs * k)))
    p = {"fs": fs, "padx": int(w["w"] * 0.04), "pady": int(w["h"] * 0.04),
         "title": min(MAXPX["text"], px(0.9)), "big": min(MAXPX["big"], px(2.2)),
         "btn": min(MAXPX["text"], px(0.8)), "row_h": px(1.5), "pw_h": px(1.7), "gap": px(0.3)}
    p["modes"] = [m for m in (w.get("modes") or []) if isinstance(m, list) and len(m) == 2][:8]
    p["fans"] = [f for f in (w.get("fans") or []) if isinstance(f, list) and len(f) == 2][:8]
    return p


def ac_fonts(w):
    p = ac_plan(w)
    return {("big" if p["big"] > MAXPX["text"] else "text", p["big"]), ("text", p["title"]), ("text", p["btn"])}


def ac_button(A, wid, x, y, bw, bh, text, fid, fg, on_click, label_id=None, icon=None, outline=False):
    A("              - button:")
    A(f"                  id: {wid}")
    A(f"                  x: {x}")
    A(f"                  y: {y}")
    A(f"                  width: {bw}")
    A(f"                  height: {bh}")
    A("                  bg_color: 0x2E3746")
    if outline:                                         # off until the device says on: a grey outline
        A("                  bg_opa: TRANSP")
    A(f"                  text_color: {fg}")
    A("                  radius: 10")
    A("                  border_width: 2" if outline else "                  border_width: 0")
    if outline:
        A("                  border_color: 0x5A6578")
    A("                  shadow_width: 0")
    A("                  widgets:")
    lid = f"id: {label_id}, " if label_id else ""
    if icon:
        tint = "" if icon in AC_COLOURED else f", image_recolor: {fg}, image_recolor_opa: COVER"
        A(f"                    - image: {{ id: {wid}_i, align: CENTER, src: ic_ac_{icon}, scale: {bh * 0.6 / AC_ICON_PX:.3f}{tint} }}")
    else:
        A(f"                    - label: {{ {lid}align: CENTER, text: {js(text)}, text_font: {fid} }}")
    A("                  on_click:")
    A("                    - lambda: |-")
    for line in on_click:
        A("                        " + line)


def ac_emit(A, w, fg, idx):
    p = ac_plan(w)
    wid = "w_" + w["id"]
    bg = hexcol(w.get("bg"), "0x232A36")
    fs, padx, pady = p["fs"], p["padx"], p["pady"]
    f_big = font_id("big" if p["big"] > MAXPX["text"] else "text", p["big"])
    f_title, f_btn = font_id("text", p["title"]), font_id("text", p["btn"])
    inner = w["w"] - 2 * padx
    A("        - obj:")
    A(f"            id: {wid}")
    A(f"            x: {w['x']}")
    A(f"            y: {w['y']}")
    A(f"            width: {w['w']}")
    A(f"            height: {w['h']}")
    A(f"            bg_color: {bg}")
    A("            bg_opa: COVER")
    A("            radius: 14")
    A("            border_width: 0")
    A("            pad_all: 0")
    A("            scrollable: false")
    A("            widgets:")
    A(f"              - label: {{ id: {wid}_title, x: {padx}, y: {pady}, width: {inner * 3 // 5}, long_mode: DOT,"
      f" text: {js(w.get('text') or EN['ac_title'])}, text_font: {f_title}, text_color: {fg} }}")
    A(f"              - label: {{ id: {wid}_room, x: {padx + inner * 3 // 5}, y: {pady}, width: {inner - inner * 3 // 5},"
      f" text_align: RIGHT, text: \"\", text_font: {f_title}, text_color: 0x8A93A3 }}")
    rows = 3 + (1 if p["modes"] else 0) + (1 if p["fans"] else 0)
    need = 2 * pady + int(p["title"] * 1.17) + p["pw_h"] + max(p["row_h"], int(p["big"] * 1.17)) + (rows - 3) * p["row_h"] + rows * p["gap"]
    spare = max(0, (w["h"] - need) // rows)
    y = pady + int(p["title"] * 1.17) + p["gap"] + spare
    pon = js(w.get("power_on") or "ON")
    poff = js(w.get("power_off") or "OFF")
    pcmd = js(w["power_cmd"])
    pw = f"{wid}_pw"                                     # one power button: its state, a command on its way
    ac_button(A, pw, padx, y, p["pw_h"], p["pw_h"], "", f_btn, fg, [
        f"if (id(g_ac{idx}_w) && millis() < id(g_ac{idx}_w)) return;",
        f"bool on = id(g_ac{idx}_p) == 1;",
        f"id(mqtt_client).publish({pcmd}, std::string(on ? {poff} : {pon}));",
        f"id(g_ac{idx}_w) = millis() + 10000; lv_obj_set_style_opa(id({pw}), LV_OPA_50, 0);",
        f"lv_timer_t *t = lv_timer_create([](lv_timer_t *) {{ if (id(g_ac{idx}_w) && millis() >= id(g_ac{idx}_w)) {{"
        f" id(g_ac{idx}_w) = 0; lv_obj_set_style_opa(id({pw}), LV_OPA_COVER, 0); }} }}, 10050, nullptr);",
        "lv_timer_set_repeat_count(t, 1);"], icon="on", outline=True)
    y += p["pw_h"] + p["gap"] + spare
    row_big = max(p["row_h"], int(p["big"] * 1.17))
    pm_w = int(fs * 1.8)
    tmin, tmax = int(w.get("temp_min", 16)), int(w.get("temp_max", 30))
    step = max(1, int(w.get("temp_step", 1)))
    cmd = js(w.get("temp_cmd", ""))
    tx = padx
    tw = inner
    ac_button(A, f"{wid}_dn", tx, y + (row_big - p["row_h"]) // 2, pm_w, p["row_h"], "-", f_btn, fg, [
        f"int t = id(g_ac{idx}_t) - {step}; if (t < {tmin}) t = {tmin}; id(g_ac{idx}_t) = t;",
        f"char b[16]; snprintf(b, sizeof(b), \"%d{DEG}\", t); lv_label_set_text(id({wid}_t), b);",
        f"id(mqtt_client).publish({cmd}, to_string(t));"])
    ac_button(A, f"{wid}_up", tx + tw - pm_w, y + (row_big - p["row_h"]) // 2, pm_w, p["row_h"], "+", f_btn, fg, [
        f"int t = id(g_ac{idx}_t) + {step}; if (t > {tmax}) t = {tmax}; id(g_ac{idx}_t) = t;",
        f"char b[16]; snprintf(b, sizeof(b), \"%d{DEG}\", t); lv_label_set_text(id({wid}_t), b);",
        f"id(mqtt_client).publish({cmd}, to_string(t));"])
    A(f"              - label: {{ id: {wid}_t, x: {tx + pm_w}, y: {y + max(0, (row_big - int(p['big'] * 1.17)) // 2)},"
      f" width: {tw - 2 * pm_w}, text_align: CENTER, text: \"--{DEG}\", text_font: {f_big}, text_color: {fg} }}")
    y += row_big + p["gap"] + spare
    for key, items, topic in (("m", p["modes"], w.get("mode_cmd", "")), ("f", p["fans"], w.get("fan_cmd", ""))):
        if not items:
            continue
        n = len(items)
        cw = (inner - p["gap"] * (n - 1)) // n
        for k, (val, label) in enumerate(items):
            ac_button(A, f"{wid}_{key}{k}", padx + k * (cw + p["gap"]), y, cw, p["row_h"], label, f_btn, fg, [
                f"id(mqtt_client).publish({js(topic)}, std::string({js(val)}));"],
                icon=val if val in AC_ICONS else None)
        y += p["row_h"] + p["gap"] + spare


def ac_msgs(w, idx, fg_hex="0xFFFFFF"):
    """(topic, yaml lines) for on_message: power, setpoint, mode, fan, room."""
    wid = "w_" + w["id"]
    p = ac_plan(w)
    out = []
    pon = js(w.get("power_on") or "ON")
    if w.get("power_state"):
        out.append((w["power_state"], [
            "        - lambda: |-",
            f"            bool on = (x == {pon} || x == \"true\" || x == \"1\" || x == \"on\");",
            f"            id(g_ac{idx}_p) = on ? 1 : 0; id(g_ac{idx}_w) = 0; lv_obj_set_style_opa(id({wid}_pw), LV_OPA_COVER, 0);",
            f"            lv_obj_set_style_bg_color(id({wid}_pw), lv_color_hex(on ? 0x177A75 : 0x2E3746), LV_PART_MAIN);",
            f"            lv_obj_set_style_bg_opa(id({wid}_pw), on ? LV_OPA_COVER : LV_OPA_TRANSP, LV_PART_MAIN);",
            f"            lv_obj_set_style_border_color(id({wid}_pw), lv_color_hex(on ? 0x3CC2B8 : 0x5A6578), LV_PART_MAIN);",
            f"            lv_obj_set_style_image_recolor(id({wid}_pw_i), lv_color_hex(on ? 0xFFFFFF : 0x9AA3B2), 0);"]))
    if w.get("temp_state"):
        out.append((w["temp_state"], [
            "        - lambda: |-",
            f"            id(g_ac{idx}_t) = atoi(x.c_str()); char b[16]; snprintf(b, sizeof(b), \"%d{DEG}\", id(g_ac{idx}_t));",
            f"            lv_label_set_text(id({wid}_t), b);"]))
    for key, items, topic in (("m", p["modes"], w.get("mode_state")), ("f", p["fans"], w.get("fan_state"))):
        if not items or not topic:
            continue
        lines = ["        - lambda: |-"]
        for k, (val, _label) in enumerate(items):
            lines.append(f"            if (x == {js(val)}) lv_obj_add_state(id({wid}_{key}{k}), LV_STATE_CHECKED);"
                         f" else lv_obj_clear_state(id({wid}_{key}{k}), LV_STATE_CHECKED);")
            if val in AC_ICONS and val not in AC_COLOURED:
                lines.append(f"            lv_obj_set_style_image_recolor(id({wid}_{key}{k}_i), lv_color_hex(x == {js(val)} ? 0xFFFFFF : {fg_hex}), 0);")
        out.append((topic, lines))
    if w.get("room_state"):
        room = js("%s" + DEG + " %s")
        out.append((w["room_state"], [
            "        - lambda: |-",
            f"            char b[96]; snprintf(b, sizeof(b), {room}, {value_expr({'type': 'temp'})}.c_str(), {wexpr('ac_room', EN['ac_room'])});"
            f" lv_label_set_text(id({wid}_room), b);"]))
    return out


RM_ICONS = ("on", "vol_up", "vol_down", "mute", "ch_up", "ch_down", "up", "down", "left", "right", "ok", "back", "home",
            "menu", "info", "exit", "source", "hdmi", "hdmi1", "hdmi2", "hdmi3", "hdmi4", "play", "pause", "stop",
            "prev", "next", "rew", "ff", "del", "tools", "guide", "dot")
RM_DOTS = {"red": "0xE5484D", "green": "0x46A758", "yellow": "0xFFC53D", "blue": "0x3E8DE3"}
RM_ACCENT = {"pon": "0x3CC2B8", "poff": "0xFF6B6B", "play": "0x3CC2B8", "stop": "0xFF6B6B"}
RM_KEYS = set(RM_ICONS) | set(RM_DOTS) | {"power", "on", "off"}
RM_MEDIA = ("prev", "rew", "play", "pause", "stop", "ff", "next")
RM_POWER_ROW = ("power", "on", "off", "source", "hdmi")
RM_W = {"k": 2.6, "ok": 2.6, "cap": 1.6, "blank": 2.6}
RM_H = {"k": 2.1, "ok": 2.6, "cap": 2.1, "chip": 1.75}
RM_GAP, RM_SEC_GAP = 0.4, 0.5


def rm_key(bid, label):
    i = re.sub(r"^ir_", "", str(bid or ""))
    if i in RM_KEYS or re.fullmatch(r"d\d", i):
        return i
    lab = str(label or "").strip().lower()
    if lab in RM_BY_NAME:
        return RM_BY_NAME[lab]
    return "d" + lab if re.fullmatch(r"\d", lab) else ""


def rm_dropped(k):
    """Digit keys and delete are left off the tile on purpose."""
    return bool(re.fullmatch(r"d\d", k or "")) or k == "del"


def rm_icon(k):
    if k == "power":
        return "ic_ac_on"
    if k == "off":
        return "ic_ac_off"
    if k in RM_DOTS:
        return "ic_ir_dot"
    return f"ic_ir_{k}" if k in RM_ICONS else ""


def rm_cell(kind, key="", btn=None, face="", cls=""):
    return {"kind": kind, "key": key, "btn": btn, "face": face, "cls": cls}


def rm_chip_w(cell):
    lab = cell["btn"].get("label") or cell["btn"]["id"]
    return 1.2 + 0.62 * WFACTOR * len(lab) + (1.7 if rm_icon(cell["key"]) else 0)


def rm_cell_w(c, kx=1.0):
    """Cell width in em; kx stretches keys on a tall tile."""
    if c["kind"] == "chip":
        return rm_chip_w(c)
    return RM_W[c["kind"]] * (kx if c["kind"] != "cap" else 1.0)


def rm_sections(buttons, exact=False):
    """[{rows, sep, wrap}] by slot; None when too few keys are recognised. exact (keys picked in the
    builder): every key is laid out, however few, and none is dropped."""
    by, rest = {}, []
    for b in buttons:
        k = rm_key(b.get("id"), b.get("label"))
        if rm_dropped(k) and not exact:
            continue
        if k and k not in by:
            by[k] = b
        else:
            rest.append(b)
    if len([k for k in by if not re.fullmatch(r"d\d", k)]) < 4 and not exact:
        return None

    def btn(k, kind="k", face="", cls=""):
        b = by.pop(k, None)
        return rm_cell(kind, k, b, face, cls) if b else rm_cell("blank")

    def has(*ks):
        return any(k in by for k in ks)
    secs = []
    if has(*RM_POWER_ROW):          # plain keys, centred; more than fit the width wrap
        cls = {"power": "pon", "on": "pon", "off": "poff"}
        secs.append({"rows": [[btn(k, cls=cls.get(k, "")) for k in RM_POWER_ROW if k in by]], "wrap": True, "power": True})
    if has("up", "down", "left", "right", "ok"):
        secs.append({"rows": [[btn("menu"), btn("up"), btn("home")], [btn("left"), btn("ok", "ok"), btn("right")],
                              [btn("back"), btn("down"), btn("exit" if "exit" in by else "info")]]})
    if has("vol_up", "vol_down", "mute"):
        secs.append({"rows": [[btn("vol_down"), btn("vol_up")] + ([btn("mute")] if "mute" in by else [])]})
    if has("ch_up", "ch_down"):
        secs.append({"rows": [[rm_cell("cap", face="CH"), btn("ch_down"), btn("ch_up")]]})
    if has(*RM_MEDIA):
        secs.append({"rows": [[btn(k) for k in RM_MEDIA if k in by]], "wrap": True})
    if has(*RM_DOTS):
        secs.append({"rows": [[btn(k) for k in RM_DOTS]]})
    chips = list(by.values()) + rest
    if chips:
        secs.append({"rows": [[rm_cell("chip", rm_key(b.get("id"), b.get("label")), b) for b in chips]], "sep": True, "wrap": True})
    return secs


def rm_wrap(secs, wem, kx=1.0):
    """Media and chip rows wrap at wem (em), like flex-wrap."""
    out = []
    for s in secs:
        if not s.get("wrap"):
            out.append(s)
            continue
        rows, cur, cw = [], [], 0.0
        for c in s["rows"][0]:
            w = rm_cell_w(c, kx)
            if cur and cw + RM_GAP + w > wem:
                rows.append(cur)
                cur, cw = [], 0.0
            cur.append(c)
            cw += (RM_GAP if cw else 0) + w
        if cur:
            rows.append(cur)
        out.append(dict(s, rows=rows))
    return out


def rm_row_h(row):
    return max((RM_H[c["kind"]] for c in row if c["kind"] != "blank"), default=RM_H["k"])


def rm_em(secs):
    """Layout height in em: sections, gaps between them, chip separator, margins."""
    em = 0.0
    for s in secs:
        em += sum(rm_row_h(r) for r in s["rows"]) + RM_GAP * (len(s["rows"]) - 1) + (RM_SEC_GAP if s.get("sep") else 0)
    return em + RM_SEC_GAP * max(0, len(secs) - 1) + 0.6


def rm_kx(secs, wem):
    """Key stretch (1..1.8): the longest non-wrapping row still fits one line."""
    kx = 1.8
    for s in secs:
        for row in s["rows"]:
            if any(c["kind"] == "chip" for c in row):
                continue
            units = sum(1 for c in row if c["kind"] != "cap")
            if s.get("power"):                  # it wraps: three keys a line set the stretch, like the keypad
                units = min(units, 3)
            fixed = sum(RM_W["cap"] for c in row if c["kind"] == "cap") + RM_GAP * (min(len(row), units) - 1)
            if units:
                kx = min(kx, (wem * 0.97 - fixed - RM_GAP) / (units * 2.6))
    return min(1.8, max(1.0, kx))


def rm_buttons(w):
    return [{**{k: str(b[k]) for k in ("dev", "code", "value") if b.get(k)}, "id": str(b.get("id")),
             "label": b.get("label") or str(b.get("id"))}
            for b in (w.get("buttons") or []) if isinstance(b, dict) and b.get("id")]


def rm_plan(w):
    """px per em, wrapped sections and margins: width <= 9.5 em, height fits all."""
    exact = isinstance(w.get("keys"), list)
    bs = [b for b in rm_buttons(w) if exact or not rm_dropped(rm_key(b["id"], b["label"]))]
    secs = rm_sections(bs, exact) or [{"rows": [[rm_cell("chip", rm_key(b["id"], b["label"]), b) for b in bs]], "wrap": True}]
    fs = w["w"] / 9.5

    def kx(f):
        return rm_kx(secs, w["w"] * 0.94 / f)
    for _ in range(3):
        wrapped = rm_wrap(secs, w["w"] * 0.94 / fs, kx(fs))
        em = rm_em(wrapped) + (1.1 if w.get("text") else 0)
        fs = min(w["w"] / 9.5, w["h"] * 0.96 / em)
    fs = max(8.0, fs)

    def px(k):
        return max(8, min(MAXPX["text"], int(round(fs * k))))
    return {"fs": fs, "kx": kx(fs), "secs": rm_wrap(secs, w["w"] * 0.94 / fs, kx(fs)), "padx": int(w["w"] * 0.03), "pady": int(w["h"] * 0.02),
            "title": px(0.8), "face": px(0.72), "chip": px(0.62), "cap": px(0.55)}


def rm_fonts(w):
    p = rm_plan(w)
    cells = [c for s in p["secs"] for r in s["rows"] for c in r]
    out = set()
    if w.get("text"):
        out.add(("text", p["title"]))
    if any(c["kind"] not in ("blank", "chip", "cap") and not rm_icon(c["key"]) for c in cells):
        out.add(("text", p["face"]))
    if any(c["kind"] == "chip" for c in cells):
        out.add(("text", p["chip"]))
    if any(c["kind"] == "cap" for c in cells):
        out.add(("text", p["cap"]))
    return out


def rm_emit(A, w, fg):
    p = rm_plan(w)
    fs, wid = p["fs"], "w_" + w["id"]
    bg = hexcol(w.get("bg"), "0x232A36")
    inner = w["w"] - 2 * p["padx"]
    A("        - obj:")
    A(f"            id: {wid}")
    A(f"            x: {w['x']}")
    A(f"            y: {w['y']}")
    A(f"            width: {w['w']}")
    A(f"            height: {w['h']}")
    A(f"            bg_color: {bg}")
    A("            bg_opa: COVER")
    A("            radius: 14")
    A("            border_width: 0")
    A("            pad_all: 0")
    A("            scrollable: false")
    A("            widgets:")
    secs = p["secs"]
    title_h = int(p["title"] * 1.17) + int(round(0.2 * fs)) if w.get("text") else 0
    body = rm_em(secs) * fs
    spare = max(0.0, w["h"] - 2 * p["pady"] - title_h - body) / (len(secs) + 1)
    y = p["pady"] + spare
    if w.get("text"):
        A(f"              - label: {{ x: {p['padx']}, y: {int(y)}, width: {inner}, text_align: CENTER, long_mode: DOT,"
          f" text: {js(w['text'])}, text_font: {font_id('text', p['title'])}, text_color: {fg} }}")
        y += title_h
    y += 0.3 * fs
    n = 0
    for si, s in enumerate(secs):
        if si:
            y += RM_SEC_GAP * fs + spare
        if s.get("sep"):
            A(f"              - obj: {{ x: {p['padx'] + inner // 5}, y: {int(y)}, width: {inner * 3 // 5}, height: 1, bg_color: 0x333A47,"
              f" bg_opa: COVER, border_width: 0, radius: 0 }}")
            y += RM_SEC_GAP * fs
        for ri, row in enumerate(s["rows"]):
            if ri:
                y += RM_GAP * fs
            rh = rm_row_h(row)
            roww = sum(rm_cell_w(c, p["kx"]) for c in row) + RM_GAP * (len(row) - 1)
            x = p["padx"] + (inner - roww * fs) / 2
            for c in row:
                cw, ch = rm_cell_w(c, p["kx"]) * fs, RM_H.get(c["kind"], RM_H["k"])
                cy = y + (rh - ch) * fs / 2
                if c["kind"] == "cap":
                    A(f"              - label: {{ x: {int(x)}, y: {int(cy + (ch * fs - p['cap'] * 1.17) / 2)}, width: {int(cw)}, text_align: RIGHT,"
                      f" text: {json.dumps(c['face'])}, text_font: {font_id('text', p['cap'])}, text_color: 0x8A93A3 }}")
                elif c["kind"] != "blank":
                    n += 1
                    rm_button(A, f"{wid}_b{n}", int(x), int(cy), int(cw), int(ch * fs), c, p, fg, w["device"])
                x += cw + RM_GAP * fs
            y += rh * fs
    if n == 0:
        warnings.warn(f"remote widget '{w['id']}' has no buttons")


def rm_target(device, b):
    """(device, code) a remote key presses: its own dev/code (a TV's network key), else the widget's device, ir_<id>."""
    return str(b.get("dev") or device), str(b.get("code") or f"ir_{b['id']}")


def rm_topic(device, b):
    return "panel/${name}/cmd/%s/%s" % rm_target(device, b)


def rm_button(A, bid, x, y, bw, bh, c, p, fg, device):
    k, b = c["key"], c["btn"]
    col = RM_DOTS.get(k) or RM_ACCENT.get(c["cls"]) or RM_ACCENT.get(k) or fg
    ico = rm_icon(k)
    fs = p["fs"]
    A("              - button:")
    A(f"                  id: {bid}")
    A(f"                  x: {x}")
    A(f"                  y: {y}")
    A(f"                  width: {bw}")
    A(f"                  height: {bh}")
    A("                  bg_color: 0x2E3746")
    A(f"                  text_color: {col}")
    A(f"                  radius: {bh // 2 if c['kind'] == 'ok' else int(round(0.5 * fs))}")
    A("                  border_width: 0")
    A("                  shadow_width: 0")
    A("                  pad_all: 0")
    A("                  widgets:")
    lab = b.get("label") or b["id"]
    if c["kind"] == "chip":
        if ico:
            A(f"                    - image: {{ align: LEFT_MID, x: {int(round(0.6 * fs))}, src: {ico}, scale: {1.4 * p['chip'] / AC_ICON_PX:.3f},"
              f" image_recolor: {col}, image_recolor_opa: COVER }}")
            A(f"                    - label: {{ align: LEFT_MID, x: {int(round(2.3 * fs))}, text: {js(lab)},"
              f" text_font: {font_id('text', p['chip'])} }}")
        else:
            A(f"                    - label: {{ align: CENTER, text: {js(lab)}, text_font: {font_id('text', p['chip'])} }}")
    elif ico:
        A(f"                    - image: {{ align: CENTER, src: {ico}, scale: {1.45 * fs / AC_ICON_PX:.3f}, image_recolor: {col}, image_recolor_opa: COVER }}")
    else:
        A(f"                    - label: {{ align: CENTER, text: {js(c['face'] or lab)}, text_font: {font_id('text', p['face'])} }}")
    A("                  on_click:")
    A("                    - lambda: |-")
    A(f"                        id(mqtt_client).publish({js(rm_topic(device, b))}, std::string({js(str(b.get('value') or 'true'))}));")


def hexcol(s, default):
    if isinstance(s, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", s):
        return "0x" + s[1:]
    return default


def announce_lambda(hw, label_id, indent):
    """Starter: on mqtt connect draw a random six-digit code and announce it retained
    with hw, mac, node name and IPv4 on panel/_new/<mac without colons>."""
    i = indent
    return [
        f"{i}- lambda: |-",
        f"{i}    static char code[8] = \"\";",
        f"{i}    if (!code[0]) snprintf(code, sizeof(code), \"%06u\", (unsigned) (esp_random() % 1000000));",
        f"{i}    lv_label_set_text(id({label_id}), code);",
        f"{i}    std::string mac = get_mac_address_pretty(), flat;",
        f"{i}    for (char c : mac) if (c != ':') flat += c;",
        f"{i}    std::string ip = wifi::global_wifi_component->get_ip_addresses()[0].str();",
        f"{i}    id(mqtt_client).publish(\"panel/_new/\" + flat,",
        f"{i}        std::string(\"{{\\\"hw\\\":\\\"{hw}\\\",\\\"code\\\":\\\"\") + code +",
        f"{i}        \"\\\",\\\"mac\\\":\\\"\" + mac + \"\\\",\\\"ip\\\":\\\"\" + ip +",
        f"{i}        \"\\\",\\\"node\\\":\\\"\" + App.get_name() + \"\\\"}}\", 0, true);",
        f"{i}    static bool listening = false;",          # starters share a node name: this topic is per MAC
        f"{i}    if (!listening) {{",
        f"{i}      listening = true;",
        f"{i}      id(mqtt_client).subscribe(\"panel/_newcmd/\" + flat + \"/safe_mode\",",
        f"{i}          [](const std::string &, const std::string &p) {{ if (p == code) id(btn_safe_mode).press(); }});",
        f"{i}    }}",
    ]


GEN_KEYS = {"substitutions", "esphome", "logger", "button", "script", "ota", "wifi", "captive_portal",
            "safe_mode", "globals", "debug", "sensor", "mqtt", "text_sensor", "time", "font", "image",
            "i2c", "binary_sensor", "lvgl", "interval", "touchscreen", "api", "esp32_ble", "esp32_ble_beacon"}
LIST_KEYS = ("i2c", "sensor", "binary_sensor", "interval")
PROFILE_KEYS = {"label", "kind", "chip", "native", "rotation", "console", "lvgl_buffer", "can",
                "yaml", "lists", "touch", "options", "ble"}
BLE_MODES = ("on", "opt")


def list_profiles():
    return sorted(p.stem for p in PROFILES_DIR.glob("*.yaml"))


def load_profile(hw):
    known = list_profiles()
    if not isinstance(hw, str) or hw not in known:
        raise ValueError(f"unknown hw profile {hw!r}; profiles present: {', '.join(known) or 'none'}")
    try:
        prof = yaml.safe_load((PROFILES_DIR / f"{hw}.yaml").read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise ValueError(f"profile {hw}: not valid YAML: {e}") from None
    if not isinstance(prof, dict):
        raise ValueError(f"profile {hw}: expected a mapping")
    if prof.get("kind") == "list":
        return _knob().check_profile(hw, prof)
    missing = {"label", "kind", "native", "console", "yaml", "touch"} - set(prof)
    if missing:
        raise ValueError(f"profile {hw}: missing keys {sorted(missing)}")
    unknown = set(prof) - PROFILE_KEYS
    if unknown:
        raise ValueError(f"profile {hw}: unknown keys {sorted(unknown)}")
    if prof["kind"] != "canvas":
        raise ValueError(f"profile {hw}: kind {prof['kind']!r} is not supported by this generator (needs canvas)")
    nat = prof["native"]
    if not (isinstance(nat, dict) and isinstance(nat.get("w"), int) and isinstance(nat.get("h"), int)):
        raise ValueError(f"profile {hw}: native must be {{w: <int>, h: <int>}}")
    if int(prof.get("rotation") or 0) % 360 not in (0, 90, 180, 270):
        raise ValueError(f"profile {hw}: rotation must be 0/90/180/270")
    if prof.get("ble") is not None and prof["ble"] not in BLE_MODES:
        raise ValueError(f"profile {hw}: ble must be one of {BLE_MODES}")
    can = prof.get("can") or []
    if not isinstance(can, list) or set(can) - set(ESP_WIDGETS):
        raise ValueError(f"profile {hw}: can must list widget types out of {ESP_WIDGETS}")
    clash = set(re.findall(r"^([A-Za-z_]\w*):", prof["yaml"], re.M)) & GEN_KEYS
    if clash:
        raise ValueError(f"profile {hw}: yaml block uses keys the generator writes: {sorted(clash)}")
    for g in [prof.get("lists") or {}] + list((prof.get("options") or {}).values()):
        if not isinstance(g, dict) or set(g) - set(LIST_KEYS):
            raise ValueError(f"profile {hw}: lists/options may only hold {LIST_KEYS}")
    return prof


def _knob():
    """The generator of kind: list profiles (rotary knobs), next to this file."""
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    import gen_knob
    return gen_knob


def profiles():
    """{hw: {label, kind, chip, w, h, can, pages_max}} for every profile; w/h at the default rotation; pages_max from the
    page engine (page_engine.py) by the profile's kind: no board has a number of its own."""
    out = {}
    for hw in list_profiles():
        prof = load_profile(hw)
        nw, nh = prof["native"]["w"], prof["native"]["h"]
        if int(prof.get("rotation") or 0) % 180 == 90:
            nw, nh = nh, nw
        out[hw] = {"label": prof["label"], "kind": prof["kind"], "chip": prof.get("chip"), "w": nw, "h": nh,
                   "can": list(prof.get("can") or []), "pages_max": pages.pages_max(prof["kind"]), "ble": prof.get("ble")}
    return out


def profile_lists(prof, layout):
    """Section -> list-item text from the profile plus every enabled option."""
    out = {}
    groups = [prof.get("lists") or {}]
    groups += [g for k, g in (prof.get("options") or {}).items() if layout.get(k)]
    for g in groups:
        for key, text in g.items():
            out.setdefault(key, []).append(text.rstrip("\n"))
    return {k: "\n".join(v) for k, v in out.items()}


def indent(text, n):
    pad = " " * n
    return "\n".join(pad + ln if ln.strip() else ln for ln in text.rstrip("\n").split("\n"))


READ_KEYS = ("state_topic", "onoff_topic", "power_state", "temp_state", "mode_state", "fan_state", "room_state")
PUB_KEYS = ("cmd_topic", "dim_topic", "power_cmd", "temp_cmd", "mode_cmd", "fan_cmd")


# widgets greyed while their device is not live (docs/device-state.md); the panels plug-in lists the
# panel's devices that are not on panel/<name>/away (one topic: the MQTT inbound queue holds 31 events)
LIFE_TYPES = ("toggle", "dimmer", "sensor", "temp")
CONFIRM_WAIT_MS = 5000      # a dimmer waits this long for its report (the core's CONFIRM_WAIT_S)


def device_of(w):
    """The house device a widget shows: the <device> of its first home/state/<device>/<code>,
    home/cmd/<device>/<code> or panel/<name>/cmd/<device>/<code> topic (the build's own commands)."""
    for k in READ_KEYS + PUB_KEYS:
        lv = w.get(k).split("/") if isinstance(w.get(k), str) else []
        if len(lv) == 4 and lv[0] == "home" and lv[1] in ("state", "cmd") and lv[2] and lv[3]:
            return lv[2]
        if len(lv) == 5 and lv[0] == "panel" and lv[2] == "cmd" and lv[3] and lv[4]:
            return lv[3]
    return None


# read-only topics every panel shares: the house state, the weather plug-in's copy, the core's clock
SHARED_READ = ("home/state/", "home/weather", "home/clock/")


def check_topics(name, widgets):
    """The node may read home/state/ and its own panel/<name>/ and publish only under
    panel/<name>/; failing here beats a silent ACL denial on the broker."""
    own = (f"panel/{name}/", "panel/${name}/")
    for w in widgets:
        for keys, allowed in ((READ_KEYS, SHARED_READ + own), (PUB_KEYS, own)):
            for k in keys:
                t = w.get(k)
                if t in (None, ""):
                    continue
                if not isinstance(t, str) or not t.startswith(allowed) or any(c in t for c in "+\x23\0"):
                    raise ValueError(f"widget '{w['id']}': {k} {t!r} must start with "
                                     f"{' or '.join(allowed[:-1])} and hold no wildcard")
        if w["type"] == "remote":
            dev = w.get("device")
            if not dev or not isinstance(dev, str) or any(c in dev for c in "/+\x23\0"):
                raise ValueError(f"remote widget '{w['id']}' has no valid device (bind it in the builder)")
            for b in w.get("buttons") or []:
                for k in ("dev", "code", "value"):
                    v = b.get(k) if isinstance(b, dict) else None
                    bad = "\0\"\\$" + ("" if k == "value" else "/+\x23")      # a topic level; C++ and ${} safe
                    if v is not None and (not isinstance(v, str) or not v or any(c in v for c in bad)):
                        raise ValueError(f"remote widget '{w['id']}': key {b.get('id')!r} has a bad {k} {v!r}")


def check_layout(name, layout):
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9]([a-z0-9-]{0,22}[a-z0-9])?", name):
        raise ValueError(f"panel name {name!r}: use 1-24 chars of a-z, 0-9 or '-' inside (it is the node name); an older panel so named: delete it and make it again")
    if not isinstance(layout, dict):
        raise ValueError("layout must be a JSON object")
    widgets = layout.get("widgets", [])
    if not isinstance(widgets, list):
        raise ValueError("layout.widgets must be a list")
    seen = set()
    for w in widgets:
        if not isinstance(w, dict) or not isinstance(w.get("type"), str):
            raise ValueError(f"widget without a type: {w!r}")
        wid = w.get("id")
        if not isinstance(wid, str) or not re.fullmatch(r"[A-Za-z0-9_]+", wid):
            raise ValueError(f"widget id {wid!r}: use letters, digits and '_'")
        if wid in seen:
            raise ValueError(f"widget id '{wid}' is used twice")
        seen.add(wid)
        for k in ("x", "y", "w", "h"):
            if not isinstance(w.get(k), (int, float)) or isinstance(w.get(k), bool):
                raise ValueError(f"widget '{wid}': {k} must be a number")
            w[k] = int(w[k])
        if w["type"] == "ac" and not w.get("power_cmd"):
            raise ValueError(f"ac widget '{wid}' has no power_cmd")
        if w["type"] == "ac" and not w.get("power_state"):        # without it the one power button could only send ON
            raise ValueError(f"ac widget '{wid}' has no power_state: bind it to a device in the builder")


UUID_RE = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
BEACON_H = "beacon_mac.h"                 # beacon_mac::text(), next to this file


def check_beacon(beacon, prof, hw):
    """{"uuid", "major", "minor"} of the house's iBeacon for this panel, or ValueError."""
    if not prof.get("ble"):
        raise ValueError(f"hw {hw} has no Bluetooth for the house's beacon")
    ok = isinstance(beacon, dict) and isinstance(beacon.get("uuid"), str) and UUID_RE.fullmatch(beacon["uuid"])
    for k in ("major", "minor"):
        v = beacon.get(k) if isinstance(beacon, dict) else None
        ok = ok and isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 65535
    if not ok:
        raise ValueError("beacon: {uuid: lowercase UUID, major and minor: 0-65535}")
    return {"uuid": beacon["uuid"], "major": beacon["major"], "minor": beacon["minor"]}


def generate(name, layout, *, starter=False, service_key=None, fit_cfg=None, beacon=None):
    """Files of one ESPHome project: {"main.yaml": bytes, "icons/<f>.png": bytes}. service_key: restart
    and safe mode take only a message carrying it (no broker client can loop a screen with a retained one).
    fit_cfg: the content fit tunables (settings panels_fit), used when the layout's fit_content is true.
    beacon: {"uuid", "major", "minor"}: the screen also sends the house's iBeacon (a board with ble only)."""
    if service_key is not None and not re.fullmatch(r"[A-Za-z0-9_-]{16,64}", str(service_key)):
        raise ValueError("service_key: 16-64 chars of A-Z a-z 0-9 _ -")
    if not isinstance(layout, dict):
        raise ValueError("layout must be a JSON object")
    first = load_profile(layout.get("hw", "waveshare7"))
    if beacon is not None and not starter:
        beacon = check_beacon(beacon, first, layout.get("hw", "waveshare7"))
    if first["kind"] == "list":
        return _knob().generate(name, layout, starter=starter, service_key=service_key)
    layout = json.loads(json.dumps(layout))
    check_layout(name, layout)
    hw = layout.get("hw", "waveshare7")
    prof = load_profile(hw)
    can = prof.get("can") or []
    if can and not starter:
        bad = sorted({w["type"] for w in layout.get("widgets", []) if w["type"] in ESP_WIDGETS} - set(can))
        if bad:
            raise ValueError(f"hw {hw} does not support widget types {bad}")
    text, icons, headers = _gen(name, layout, prof, hw, bool(starter), service_key, fit_cfg, None if starter else beacon)
    files = {"main.yaml": text.encode("utf-8"), **{h: (Path(__file__).parent / h).read_bytes() for h in headers}}
    files.update(fwdesc_files(name, layout, prof, hw, bool(starter)))
    for f in icons:
        p = ICONS_DIR / f
        if not p.is_file():
            raise ValueError(f"icon {f} is missing from {ICONS_DIR}")
        files[f"icons/{f}"] = p.read_bytes()
    return files


class _Ctx:
    """One main.yaml being written: the inputs, what the widgets need, the output lines."""

    def __init__(self, name, layout, prof, hw, starter, service_key, fit_cfg=None, beacon=None):
        self.name, self.layout, self.prof, self.hw = name, layout, prof, hw
        self.starter, self.service_key, self.beacon = starter, service_key, beacon
        self.fit_cfg = fit.clean_cfg(fit_cfg)       # None or a bad value: the defaults
        self.plans = {}                             # id(widget) -> its fit plan (_prepare)
        self.out = []
        self.A = self.out.append
        self.icons = []

    def T(self, key):
        """An English word of the firmware's own (an entity name, a fallback until the house sends its words)."""
        return EN[key]

    def of(self, wtype):
        return [w for w in self.widgets if w["type"] == wtype]

    def page_no(self, w):
        """Which page a widget is on, from 1; a widget without one is on the first."""
        return 1 + [p["id"] for p in self.pages].index(w.get("page", self.pages[0]["id"]))

    def screens(self):
        """[(LVGL page id, its widgets)]: the first page is main_page on any panel."""
        if not self.pages:
            return [("main_page", self.widgets)]
        return [("main_page" if n == 1 else f"page_{n}", [w for w in self.widgets if self.page_no(w) == n])
                for n in range(1, len(self.pages) + 1)]


def _gen(name, layout, prof, hw, starter, service_key=None, fit_cfg=None, beacon=None):
    g = _Ctx(name, layout, prof, hw, starter, service_key, fit_cfg, beacon)
    _prepare(g)
    for part in (_head, _scripts, _ota_wifi, _globals, _sensors, _mqtt, _text_sensors, _time, _fonts,
                 _images, _hw_lists, _lvgl, _touch, _beacon):
        part(g)
    return "\n".join(g.out) + "\n", g.icons, g.headers


def _prepare(g):
    """Check the layout and work out what the sections share: geometry, fonts, widget indexes."""
    layout, prof = g.layout, g.prof
    # camera/voice are Android-panel widgets: LVGL has no camera or microphone
    g.widgets = [] if g.starter else [w for w in layout.get("widgets", []) if w.get("type") not in ("camera", "voice")]
    check_topics(g.name, g.widgets)
    g.pages = [] if g.starter or len(layout.get("pages") or []) < 2 else layout["pages"]
    g.headers = [RESYNC_H, CACHE_H] if g.pages else [RESYNC_H]      # one page: nothing is shown again, no cache
    if g.beacon:
        g.headers.append(BEACON_H)
    g.fwdesc_csv = fwdesc_csv(prof)
    g.cached = {}                   # topic -> (cache index, pages it fills): _mqtt writes it, _lvgl's on_load reads it
    g.clock_sid = {}                # id(clock/date widget) -> its mqtt_subscribe text sensor
    ids = [p["id"] for p in g.pages]
    for w in g.widgets if g.pages else ():
        if w.get("page", ids[0]) not in ids:
            raise ValueError(f"widget {w.get('id')}: page {w.get('page')!r} is not on this panel")
    nat_w, nat_h = prof["native"]["w"], prof["native"]["h"]
    rot = layout.get("rotation", prof.get("rotation", 0))
    try:
        rot = int(rot or 0) % 360
    except (TypeError, ValueError):
        raise ValueError(f"rotation must be 0/90/180/270, got {rot!r}") from None
    if rot not in (0, 90, 180, 270):
        raise ValueError(f"rotation must be 0/90/180/270, got {rot}")
    g.rot = rot
    dw = nat_h if rot in (90, 270) else nat_w
    g.W = int(layout.get("w", dw))
    # LvglComponent::rotate_coordinates: touch zones get raw points, so rotate alike
    g.rot_xy = {
        90:  ("touch.y", f"{nat_w} - 1 - touch.x"),
        180: (f"{nat_w} - 1 - touch.x", f"{nat_h} - 1 - touch.y"),
        270: (f"{nat_h} - 1 - touch.y", "touch.x"),
    }.get(rot)
    g.plists = profile_lists(prof, layout)
    g.subst_keys = sorted(set(re.findall(r"\$\{t_(\w+)\}", prof["yaml"] + "\n".join(g.plists.values()) + prof["touch"])))
    for k in g.subst_keys:
        if k not in EN:
            raise ValueError(f"profile {g.hw}: unknown string ${{t_{k}}}")
    g.dimmers, g.wx, g.ac, g.rm = g.of("dimmer"), g.of("weather"), g.of("ac"), g.of("remote")
    g.dim_idx = {id(w): i + 1 for i, w in enumerate(g.dimmers)}
    g.life = [(w, device_of(w)) for w in g.widgets if w["type"] in LIFE_TYPES and device_of(w)]
    g.ac_idx = {id(w): i + 1 for i, w in enumerate(g.ac)}
    g.plans = {}
    if fit.fit_on(g.layout, False):             # the knob never comes here (gen_knob.py)
        ds = sample_text({"type": "date"})      # the date the server's plans measure too
        for w in g.widgets:
            p = fit.plan(w, "esp", g.fit_cfg, ds)
            if p is not None:
                g.plans[id(w)] = p
    g.fonts, g.extra = {}, {}
    for w in g.wx:
        for key in wx_fonts(w):
            g.fonts[key] = font_id(*key)
    for w in g.ac:
        for key in ac_fonts(w):
            g.fonts[key] = font_id(*key)
    for w in g.rm:
        for key in rm_fonts(w):
            g.fonts[key] = font_id(*key)
    caps = set()
    for w in g.widgets:
        if w["type"] in ("weather", "ac", "remote"):
            continue
        p = g.plans.get(id(w))
        key = font_key(g, w)
        g.fonts[key] = font_id(*key)
        g.extra.setdefault(key, set()).update(str(w.get("text") or "") + str(w.get("suffix") or ""))
        if w["type"] == "date":                                  # the house's date, in whatever language it speaks
            g.extra[key].update(LETTERS)
        if p:
            g.extra[key].update(drawn_chars(w, p))
            if p["cap"]:
                key = ("text", p["cap"]["px"])
                caps.add(key)
                g.extra.setdefault(key, set()).update(p["cap"]["lines"][0])
        elif tile_caption(w):
            key = ("text", tile_plan(w, fit_px(w))[2])
            caps.add(key)
            g.extra.setdefault(key, set()).update(tile_caption(w))
    g.cap_only = caps - set(g.fonts)          # a size only captions use: fixed texts, so their letters alone
    g.fonts.update((key, font_id(*key)) for key in caps)
    g.net_txt = {k: wexpr("net_" + k, EN["net_" + k]) for k in ("boot", "wifi", "home")}     # C++: the house's words


def _head(g):
    A, T, prof = g.A, g.T, g.prof
    A(f"# AUTO-GENERATED from panel layout '{g.name}' ({prof['label']}) by gen.py - do not hand-edit.")
    A("substitutions:")
    A(f"  name: {g.name}")
    for k in g.subst_keys:
        A(f"  t_{k}: {js(T(k))}")
    A("")
    A("esphome:")
    A("  name: ${name}")
    A("  friendly_name: ${name}")
    A(f"  includes: [{', '.join(g.headers + [FWDESC_H])}]")
    A("  on_boot: { priority: -100, then: [lambda: 'fwgen_fwdesc_sync();'] }")     # the description into flash
    if g.starter:
        A("  name_add_mac_suffix: true")
    A(fwdesc_esp32(prof["yaml"], g.fwdesc_csv).rstrip("\n"))
    # INFO, not DEBUG: at DEBUG this LVGL build trips the task watchdog
    A("logger: { level: INFO, hardware_uart: %s }" % prof["console"])


def _scripts(g):
    A, T, net_txt = g.A, g.T, g.net_txt
    local = g.starter or g.service_key
    A("button:")
    A("  - platform: restart")
    A("    id: btn_restart")
    A(f'    name: "${{name}} {T("restart")}"')
    A("    internal: true" if local else "    command_topic: panel/${name}/restart/command")
    A("  - platform: safe_mode")
    A("    id: btn_safe_mode")
    A(f'    name: "${{name}} {T("safe_mode")}"')
    A("    internal: true" if local else "    command_topic: panel/${name}/safe_mode/command")
    A("  - platform: factory_reset")
    A("    id: btn_factory_reset")
    A(f'    name: "${{name}} {T("factory_reset")}"')
    A("    internal: true")              # only the local long press: no broker client may wipe a screen
    A("script:")
    A("  - id: net_status")
    A("    mode: restart")
    A("    then:")
    A("      - delay: 1s")
    A("      - lambda: |-")
    A("          const char *t = nullptr;")
    A(f'          if (!wifi::global_wifi_component->is_connected()) t = millis() < 60000 ? {net_txt["boot"]} : {net_txt["wifi"]};')
    A(f'          else if (!id(mqtt_client).is_connected()) t = {net_txt["home"]};')
    A("          if (t) {")
    A("            lv_label_set_text(id(net_txt), t);")
    A("            lv_obj_clear_flag(id(net_ban), LV_OBJ_FLAG_HIDDEN);")
    A("          } else {")
    A("            lv_obj_add_flag(id(net_ban), LV_OBJ_FLAG_HIDDEN);")
    A("          }")
    A("  - id: reset_hold")
    A("    mode: restart")
    A("    then:")
    A("      - delay: 2s")
    A("      - light.turn_off: backlight")
    A("      - delay: 300ms")
    A("      - light.turn_on: backlight")
    A("      - delay: %dms" % (RESET_HOLD_S * 1000 - 2300))
    A("      - button.press: btn_factory_reset")
    if g.pages:
        A("  - id: page_mark")
        A("    then:")
        A("      - lambda: |-")
        for n in range(1, len(g.pages) + 1):
            A(f"          lv_obj_set_style_bg_opa(id(pg_b{n}), id(g_page) == {n} ? LV_OPA_COVER : LV_OPA_TRANSP, 0);")
            A(f"          lv_obj_set_style_text_color(id(pg_l{n}), lv_color_hex(id(g_page) == {n} ? 0xE6EAF0 : 0x8A93A3), 0);")
    g.script_at = len(g.out)        # _mqtt puts the cached topics' handlers here


def _ota_wifi(g):
    A = g.A
    A("ota:")
    A("  - platform: esphome")
    A("    password: !secret ota_password")
    if g.fwdesc_csv:                # the partition table can change over the air (esphome upload --partition-table)
        A("    allow_partition_access: true")
    A("    on_begin:")
    A("      then:")
    # Flash writes block the main loop, so LVGL never redraws on its own: show the
    # OTA page and force each redraw. MQTT is dropped, it only competes for buffers.
    A("        - lvgl.page.show: ota_page")
    for n in range(1, len(g.pages) + 1):                # the names are over every page: a tap must not leave this one
        A(f"        - lvgl.widget.hide: pg_b{n}")
    if g.pages:
        A("        - lambda: 'id(g_page) = 1;'")       # 1: nothing to come back from
    A("        - light.turn_on: backlight")
    A("        - lambda: 'lv_refr_now(NULL);'")
    A("        - mqtt.disable:")
    A("    on_progress:")
    A("      then:")
    A("        - lambda: |-")
    A("            static int last = -5;")
    A("            int p = (int) x;")
    A("            if (p >= last + 5) {")
    A("              last = p;")
    A("              char buf[16];")
    A("              snprintf(buf, sizeof(buf), \"OTA %d%%\", p);")
    A("              lv_label_set_text(id(ota_txt), buf);")
    A("              lv_bar_set_value(id(ota_bar), p, LV_ANIM_OFF);")
    A("              lv_refr_now(NULL);")
    A("            }")
    A("    on_end:")
    A("      then:")
    A("        - lambda: |-")
    A("            lv_label_set_text(id(ota_txt), \"OTA 100%\");")
    A("            lv_bar_set_value(id(ota_bar), 100, LV_ANIM_OFF);")
    A("            lv_refr_now(NULL);")
    A("    on_error:")
    A("      then:")
    A("        - lambda: |-")
    A("            char buf[16];")
    A("            snprintf(buf, sizeof(buf), \"OTA E%d\", (int) x);")
    A("            lv_label_set_text(id(ota_txt), buf);")
    A("            lv_refr_now(NULL);")
    A("wifi:")
    A("  ssid: !secret wifi_ssid")
    A("  password: !secret wifi_password")
    A("  ap:")
    A('    ssid: "${name}-setup"')
    A("    password: !secret ap_password")
    A("  power_save_mode: none")      # modem sleep made the node unreachable for OTA
    A("  on_connect:")
    A("    - script.execute: net_status")
    A("  on_disconnect:")
    A("    - script.execute: net_status")
    A("captive_portal:")
    A("safe_mode:")
    A("  reboot_timeout: 2min")
    A("")


def _globals(g):
    lines = ["  - { id: g_ac%d_t, type: int, restore_value: no, initial_value: '%d' }"
             % (g.ac_idx[id(w)], int(w.get("temp_min", 16))) for w in g.ac]
    for w in g.ac:                                       # p: the power it reported (-1 unknown); w: until when a tap waits for it
        lines += ["  - { id: g_ac%d_p, type: int, restore_value: no, initial_value: '-1' }" % g.ac_idx[id(w)],
                  "  - { id: g_ac%d_w, type: uint32_t, restore_value: no, initial_value: '0' }" % g.ac_idx[id(w)]]
    for w in g.dimmers:
        i = g.dim_idx[id(w)]
        # on/lvl: what the device reported; t: when a tap's command went (0: none waits),
        # wl/wo: what it asked for (the next tap builds on it); off: the device is offline
        lines += ["  - { id: g_dim_on%d, type: bool, restore_value: no, initial_value: 'true' }" % i,
                  "  - { id: g_dim_lvl%d, type: int, restore_value: no, initial_value: '0' }" % i,
                  "  - { id: g_dim_t%d, type: uint32_t, restore_value: no, initial_value: '0' }" % i,
                  "  - { id: g_dim_wl%d, type: int, restore_value: no, initial_value: '0' }" % i,
                  "  - { id: g_dim_wo%d, type: bool, restore_value: no, initial_value: 'true' }" % i,
                  "  - { id: g_dim_off%d, type: bool, restore_value: no, initial_value: 'false' }" % i]
    if g.pages:
        lines += ["  - { id: g_page, type: int, restore_value: no, initial_value: '1' }",
                  "  - { id: g_touch_t, type: uint32_t, restore_value: no, initial_value: '0' }",
                  # where the finger came down, and whether a swipe from there may turn the page
                  "  - { id: g_sw_x, type: int, restore_value: no, initial_value: '0' }",
                  "  - { id: g_sw_y, type: int, restore_value: no, initial_value: '0' }",
                  "  - { id: g_sw_ok, type: bool, restore_value: no, initial_value: 'false' }"]
    lines += word_globals(SCREEN_WORDS)
    if g.wx:
        lines.append("  - { id: g_wx, type: 'std::map<int, std::string>', restore_value: no }")
    g.out.extend(["globals:", *lines, ""])


def _words_apply(g):
    """C++ lines: the labels that show one of the house's words, set again (after they came, and at each connect)."""
    out = []
    if g.starter:
        out += [f"lv_label_set_text(id(new_title), {wexpr('starter_title', EN['starter_title'])});",
                f"lv_label_set_text(id(new_hint), {wexpr('starter_hint', EN['starter_hint'])});"]
    for w in g.ac:
        if not w.get("text"):                                   # a title typed in the layout is the layout's
            out.append(f"lv_label_set_text(id(w_{w['id']}_title), {wexpr('ac_title', EN['ac_title'])});")
    return out


def _sensors(g):
    g.A("""debug:
  update_interval: 10s
sensor:
  - platform: wifi_signal
    id: s_rssi
    name: "${name} wifi rssi"
    update_interval: 20s
    state_topic: panel/${name}/rssi
    accuracy_decimals: 0
    on_value:
      then:
        - lambda: |-
            int q = (int) ((x + 100.0f) * 2.0f);
            if (q > 100) q = 100;
            if (q < 0) q = 0;
            char buf[16];
            snprintf(buf, sizeof(buf), "\uf1eb %d%%", q);
            lv_label_set_text(id(st_wifi), buf);
            uint32_t c = q >= 60 ? 0x3CC2B8 : (q >= 35 ? 0xFFC34D : 0xFF6B6B);
            lv_obj_set_style_text_color(id(st_wifi), lv_color_hex(c), 0);
            lv_obj_align_to(id(st_link), id(st_wifi), LV_ALIGN_OUT_LEFT_MID, -6, 0);
            lv_obj_align_to(id(w_motion_dot), id(st_link), LV_ALIGN_OUT_LEFT_MID, -6, 0);
  - platform: uptime
    name: "${name} uptime"
    update_interval: 30s
    state_topic: panel/${name}/uptime
    accuracy_decimals: 0
  - platform: debug
    free:
      name: "${name} heap free"
      state_topic: panel/${name}/heap_free
      accuracy_decimals: 0
    block:
      name: "${name} heap block"
      state_topic: panel/${name}/heap_block
      accuracy_decimals: 0
    loop_time:
      name: "${name} loop time"
      state_topic: panel/${name}/loop_time
      accuracy_decimals: 0
    psram:
      name: "${name} psram free"
      state_topic: panel/${name}/psram_free
      accuracy_decimals: 0""")
    if g.plists.get("sensor"):
        g.A(indent(g.plists["sensor"], 2))


def _msg_toggle(g, w, st, wid):
    if w.get("state_on"):
        cond = f'return x == {js(str(w["state_on"]))};'
    else:
        cond = 'return x == "true" || x == "1" || x == "on" || x == "ON";'
    return [(st, [
        '        - lvgl.widget.update:',
        f'            id: {wid}',
        '            state:',
        f'              checked: !lambda \'{cond}\'',
        *([tile_recolor(wid, f"lv_obj_has_state(id({wid}), LV_STATE_CHECKED)")] if tile_icon(w) else []),
    ])]


def _msg_dimmer(g, w, st, wid):
    idx = g.dim_idx[id(w)]
    lit = [tile_recolor(wid, f"id(g_dim_on{idx}) && id(g_dim_lvl{idx}) > 0")] if tile_icon(w) else []
    done = (f'        - lambda: \'id(g_dim_t{idx}) = 0;'
            f' lv_obj_set_style_bg_opa(id({wid}), LV_OPA_COVER, LV_PART_INDICATOR);\'')
    msgs = [(st, [
        done,
        f'        - lambda: \'id(g_dim_lvl{idx}) = atoi(x.c_str());\'',
        '        - lvgl.bar.update:',
        f'            id: {wid}',
        f'            value: !lambda'
        f' \'return id(g_dim_on{idx}) ? id(g_dim_lvl{idx}) : 0;\'',
        '        - lambda: |-',
        '            ' + dim_apply(w, idx, f'id(g_dim_lvl{idx})', g.plans.get(id(w))),
        *lit,
    ])]
    if w.get("onoff_topic"):
        msgs.append((w["onoff_topic"], [
            done,
            '        - lambda: |-',
            f'            id(g_dim_on{idx}) ='
            f' (x == "true" || x == "1" || x == "on" || x == "ON");',
            '        - lvgl.bar.update:',
            f'            id: {wid}',
            f'            value: !lambda'
            f' \'return id(g_dim_on{idx}) ? id(g_dim_lvl{idx}) : 0;\'',
            '        - lambda: |-',
            '            ' + dim_apply(w, idx, f'id(g_dim_lvl{idx})', g.plans.get(id(w))),
            *lit,
        ]))
    return msgs


def _msg_value(g, w, st, wid):
    p = g.plans.get(id(w))
    if p:                                       # the plan's head lines (none for a temp or under an icon)
        pre_json = js(fit.pre(p))
    else:
        pre = w.get("text", "") if w["type"] == "sensor" and not tile_icon(w) else ""     # with an icon: the caption
        pre_json = js((pre + " ") if pre else "")
    on_t, off_t = w.get("text_on"), w.get("text_off")
    if on_t or off_t:
        on_json = js(str(on_t or ""))
        off_json = js(str(off_t or ""))
        if w.get("state_on"):
            cond = f'x == {js(str(w["state_on"]))}'
        else:
            cond = 'x == "ON" || x == "on" || x == "1" || x == "true"'
        val = (f'(({cond}) ? std::string({on_json})'
               f' : std::string({off_json}))')
    else:
        suf_json = js(w.get("suffix", ""))
        val = f'{value_expr(w)} + {suf_json}'
    return [(st, [
        '        - lvgl.label.update:',
        f'            id: {wid}',
        '            text: !lambda |-',
        f'              return std::string({pre_json}) + {val};',
    ])]


def _msg_away(g):
    """panel/<name>/away is "/<device>#o/<device>#w/": offline, waiting for its report; such a widget is
    greyed or dimmed, an offline one takes no tap. A device id is an MQTT topic level: it holds no "/"
    and no "#", so "/<id>#" never matches inside another id (docs/device-state.md)."""
    body = ['        - lambda: |-',
            '            auto life_ = [&](const char *d) -> char {',
            '              std::string k_ = std::string("/") + d + "#";',
            '              size_t p_ = x.find(k_);',
            '              return p_ == std::string::npos || p_ + k_.size() >= x.size() ? \'l\' : x[p_ + k_.size()];',
            '            };']
    for w, dev in g.life:
        wid = "w_" + w["id"]
        body.append(f'            {{ char c_ = life_({js(dev)});')
        body.append("              lv_opa_t o_ = c_ == 'o' ? LV_OPA_40 : (c_ == 'w' ? LV_OPA_70 : LV_OPA_COVER);")
        objs = (wid, wid + "_clipa", wid + "_clipb") if w["type"] == "dimmer" else (wid,)
        objs += (wid + "_i",) * bool(tile_icon(w) and w["type"] != "toggle") + (wid + "_cap",) * bool(has_cap(g, w))
        for obj in objs:
            body.append(f"              lv_obj_set_style_opa(id({obj}), o_, 0);")
        if w["type"] == "dimmer":
            body.append(f"              id(g_dim_off{g.dim_idx[id(w)]}) = c_ == 'o';")
        if w["type"] == "toggle":
            body.append(f"              if (c_ == 'o') lv_obj_clear_flag(id({wid}), LV_OBJ_FLAG_CLICKABLE);"
                        f" else lv_obj_add_flag(id({wid}), LV_OBJ_FLAG_CLICKABLE);")
        body.append('            }')
    return body


# what a widget's own state_topic does to it on the screen (one signature for all: not every one uses g)
_MSGS = {"toggle": _msg_toggle, "dimmer": _msg_dimmer, "sensor": _msg_value, "temp": _msg_value}


RESYNC_AFTER, RESYNC_STEP = "5s", "250ms"
RESYNC_H = "mqtt_resync.h"                # mqtt_resync::again(), next to this file
CACHE_H = "page_cache.h"                  # page_cache::put()/get(), next to this file
_NO_RESYNC = re.compile(r"panel/[^/]+/(restart|safe_mode)/command")     # a service command never comes back by itself


def _resync(g, topics):
    """on_connect: subscribe again, one topic a step, to each topic a widget shows, so the broker sends its retained
    value again. At connect ESPHome subscribes all at once; the SUBACKs and retained values overflow its 31-event
    inbound queue (one event handled per loop) and the last ones are dropped: a weather tile kept its placeholders."""
    want = [t for t in dict.fromkeys(topics) if not _NO_RESYNC.fullmatch(t)]
    for wtype, default in (("clock", "home/clock/time"), ("date", "home/clock/date")):
        want += [t for t in dict.fromkeys(w.get("state_topic") or default for w in g.of(wtype)) if t not in want]
    if not want:
        return []
    return ["      - delay: " + RESYNC_AFTER,
            "      - repeat:",
            f"          count: {len(want)}",
            "          then:",
            "            - lambda: |-",
            f"                static const char *const t[] = {{{', '.join(js(t) for t in want)}}};",
            "                mqtt_resync::again(id(mqtt_client), t[iteration]);",
            "            - delay: " + RESYNC_STEP]


def _mqtt(g):
    A = g.A
    A("mqtt:")
    A("  broker: !secret mqtt_host")
    A("  port: !secret mqtt_port")
    A("  username: !secret mqtt_user")
    A("  password: !secret mqtt_password")
    A("  discovery: false")
    A("  on_connect:")
    A("    then:")
    A("      - lambda: 'lv_led_set_color(id(st_link), lv_color_hex(0x3CC2B8));'")
    A("      - delay: 1s")       # publish() inside on_connect is dropped: not CONNECTED yet
    A("      - lambda: |-")
    A("          id(mqtt_client).publish(std::string(\"panel/${name}/fw\"),")
    A("                                  std::string(__DATE__ \" \" __TIME__), 0, true);")
    A("      - lambda: 'lv_obj_add_flag(id(net_ban), LV_OBJ_FLAG_HIDDEN);'")
    if g.beacon:                    # the address the beacon sends from, retained: the house maps it to the panel's room
        A("      - lambda: |-")
        A("          id(mqtt_client).publish(std::string(\"panel/${name}/beacon/mac\"), beacon_mac::text(), 0, true);")
    if _words_apply(g):
        A("      - lambda: |-")
        g.out.extend("          " + x for x in _words_apply(g))
    if g.starter:
        g.out.extend(announce_lambda(g.hw, "new_code", "      "))
    resync_at = len(g.out)          # filled once the topics are known, below
    A("  on_disconnect:")
    A("    then:")
    A("      - lambda: 'lv_led_set_color(id(st_link), lv_color_hex(0xFF6B6B));'")
    A("      - script.execute: net_status")
    A("  id: mqtt_client")
    A("  topic_prefix: panel/${name}")
    A("  keepalive: 60s")            # 15 s dropped the session on one lost packet at weak RSSI
    msgs, fills = [], {}            # fills: topic -> the pages whose widgets it updates
    for w in g.widgets:
        if w.get("state_topic") and w["type"] in _MSGS:
            got = _MSGS[w["type"]](g, w, w["state_topic"], "w_" + w["id"])
            msgs += got
            for t, _ in got if g.pages else ():
                fills.setdefault(t, set()).add(g.page_no(w))
    msgs.append(("panel/${name}/motion/state", [
        '        - if:',
        '            condition:',
        '              lambda: \'return x == "ON" || x == "on" || x == "1"'
        ' || x == "true";\'',
        '            then:',
        '              - lvgl.widget.show: w_motion_dot',
        '            else:',
        '              - lvgl.widget.hide: w_motion_dot',
    ]))
    msgs.append((WORDS_TOPIC, words_msg(SCREEN_WORDS, _words_apply(g), wx=bool(g.wx))))
    if g.wx:
        wx_topic = next((w["state_topic"] for w in g.wx if w.get("state_topic")), "home/weather")
        msgs.append((wx_topic, wx_msg(g.wx)))
        for w in g.wx if g.pages else ():
            fills.setdefault(wx_topic, set()).add(g.page_no(w))
    for w in g.ac:
        got = ac_msgs(w, g.ac_idx[id(w)], hexcol(w.get("fg"), "0xFFFFFF"))
        msgs.extend(got)
        for t, _ in got if g.pages else ():
            fills.setdefault(t, set()).add(g.page_no(w))
    if g.life:
        msgs.append(("panel/${name}/away", _msg_away(g)))
    for what in ("restart", "safe_mode") if g.service_key and not g.starter else ():
        msgs.append((f"panel/{g.name}/{what}/command", [f"        - lambda: 'if (x == \"{g.service_key}\") id(btn_{what}).press();'"]))
    g.out[resync_at:resync_at] = _resync(g, [t for t, _ in msgs])
    A("  on_message:")
    by_topic = {}                   # one subscription a topic: each costs a SUBACK and a retained value
    for st, body in msgs:
        by_topic.setdefault(st, []).extend(body)
    scripts = []
    for st, body in by_topic.items():
        A(f"    - topic: {js(st)}")
        A("      then:")
        if st not in fills:
            g.out.extend(body)
            continue
        k = len(g.cached)
        g.cached[st] = (k, fills[st])
        A(f"        - lambda: 'page_cache::put({k}, x); id(pc_{k}).execute(x);'")
        scripts += _cached_script(k, body)
    A("")
    g.out[g.script_at:g.script_at] = scripts


def _cached_script(k, body):
    """A cached topic's on_message body as script pc_<k>(x): run by each message and again from the cache when a page it
    fills is shown (the same lines, two spaces less deep)."""
    lines = "\n".join(body).split("\n")
    assert all(ln.startswith("  ") or not ln for ln in lines), "an on_message body is indented under then:"
    return [f"  - id: pc_{k}", "    parameters:", "      x: string", "    then:", *(ln[2:] for ln in lines)]


def _page_fill(g, n, widgets):
    """Page n's on_load (LVGL's SCREEN_LOAD_START, before it is drawn): every cached topic of its widgets runs its handler
    again with the last payload, and its clocks and dates take their topic's last text, without waiting for MQTT."""
    cache = [f"            if (page_cache::get({k}, v_)) id(pc_{k}).execute(v_);"
             for k, on in sorted(g.cached.values(), key=lambda c: c[0]) if n in on]
    clocks = [f"            if (id({g.clock_sid[id(w)]}).has_state())"
              f" lv_label_set_text(id(w_{w['id']}), id({g.clock_sid[id(w)]}).state.c_str());"
              for w in widgets if id(w) in g.clock_sid]
    if not cache and not clocks:
        return []
    return ["      on_load:", "        - lambda: |-", *(["            std::string v_;"] if cache else []), *cache, *clocks]


def _text_sensors(g):
    A = g.A
    A("text_sensor:")
    A("  - platform: wifi_info")
    A("    ip_address:")
    A("      id: ip_addr")
    A("      state_topic: panel/${name}/ip")
    A("      retain: true")
    A("    mac_address:")
    A("      id: mac_addr")
    A("      state_topic: panel/${name}/mac")
    A("      retain: true")
    A("  - platform: debug")
    A("    reset_reason:")
    A(f'      name: "${{name}} {g.T("reset_reason")}"')
    A("      state_topic: panel/${name}/reset_reason")
    A("      retain: true")
    # every clock and date on every page: one subscription per topic, each of its labels updated (07.11: a Clock page's
    # second clock stayed 00:00 when only the first one was)
    for wtype, sid, default in (("clock", "mqtt_time", "home/clock/time"),
                                ("date", "mqtt_date", "home/clock/date")):
        by_topic: dict = {}
        for w in g.of(wtype):
            by_topic.setdefault(w.get("state_topic") or default, []).append(w)
        for i, (topic, ws) in enumerate(by_topic.items()):
            A("  - platform: mqtt_subscribe")
            A(f"    id: {sid}" + (f"_{i + 1}" if i else ""))
            for w in ws:
                g.clock_sid[id(w)] = sid + (f"_{i + 1}" if i else "")
            A(f"    topic: {js(topic)}")
            A("    on_value:")
            A("      then:")
            for w in ws:
                A("        - lvgl.label.update:")
                A(f"            id: w_{w['id']}")
                A("            text: !lambda 'return x;'")
    A("")


def _time(g):
    A, layout = g.A, g.layout
    # clock and date labels print what their topic says; sntp only keeps device time
    A("time:")
    A("  - platform: sntp")
    A("    id: sntp_time")
    if layout.get("ntp_servers"):
        A(f"    servers: {json.dumps([str(s) for s in layout['ntp_servers']][:3])}")
    A("    update_interval: 15min")
    if layout.get("timezone"):
        A(f"    timezone: {js(str(layout['timezone']))}")
    A("")


def _fonts(g):
    A, extra = g.A, g.extra
    cyr = HOUSE_CYRILLIC or any(has_cyrillic("".join(s)) for s in extra.values()) \
        or any(has_cyrillic(json.dumps(w, ensure_ascii=False)) for w in g.rm + g.ac)
    glyphsets = "[GF_Latin_Core, GF_Cyrillic_Core]" if cyr else "[GF_Latin_Core]"
    A("font:")
    for (f, px), fid in sorted(g.fonts.items()):
        if f == "big":
            base = "0123456789:" + DEG + "-. "
            add = "".join(sorted(c for c in extra.get((f, px), set())
                                 if c not in base and c.isprintable()))
            A(f'  - {{ file: "gfonts://Roboto@500", id: {fid}, size: {px}, bpp: 4,'
              f' glyphs: {js(base + add)} }}')
        elif (f, px) in g.cap_only and cap_glyphs(extra[(f, px)]):
            A(f'  - {{ file: "gfonts://Roboto@500", id: {fid}, size: {px}, bpp: 4, glyphs: {js(cap_glyphs(extra[(f, px)]))} }}')
        else:
            A(f'  - {{ file: "gfonts://Roboto@500", id: {fid}, size: {px}, bpp: 4, glyphsets: {glyphsets}, glyphs: ["{DEG}"] }}')
    A('  - { file: "gfonts://Roboto@500", id: f_ota, size: 64, bpp: 4, glyphs: %s }' % js(sorted(set(" .%0123456789AEOT"))))
    A(f'  - {{ file: "gfonts://Roboto@500", id: f_net, size: 28, bpp: 4, glyphsets: {glyphsets} }}')     # the house's words
    if g.pages:                                          # only the names' letters: a new name needs a flash
        A('  - { file: "gfonts://Roboto@500", id: f_pg, size: 20, bpp: 4, glyphs: %s }'
          % js(sorted(set("".join(p["name"] for p in g.pages) + ". "))))
    A("")


def _images(g):
    A, icons = g.A, g.icons
    icons.append("brand.png")
    A("image:")
    A(f"  - {{ file: icons/brand.png, id: ic_brand, resize: {BRAND_PX}x{BRAND_PX}, type: RGB565, transparency: alpha_channel }}")
    for k in (WX_KINDS if g.wx else ()):
        icons.append(f"wx_{k}.png")
        A(f"  - {{ file: icons/wx_{k}.png, id: wx_{k}, type: RGB565, transparency: alpha_channel }}")
    for k in (AC_ICONS if g.ac else (("on", "off") if g.rm else ())):
        icons.append(f"ac_{k}.png")
        A(f"  - {{ file: icons/ac_{k}.png, id: ic_ac_{k}, type: RGB565, transparency: alpha_channel }}")
    for k in (RM_ICONS if g.rm else ()):
        icons.append(f"ir_{k}.png")
        A(f"  - {{ file: icons/ir_{k}.png, id: ic_ir_{k}, type: RGB565, transparency: alpha_channel }}")
    tiles = sorted({(tile_icon(w), tile_s(g, w)) for w in g.widgets if tile_icon(w)})
    for k, s in tiles:              # drawn at its size here: no scaling on the panel
        A(f"  - {{ file: icons/tile_{k}.png, id: ic_tile_{k}_{s}, resize: {s}x{s}, type: RGB565, transparency: alpha_channel }}")
    icons.extend(dict.fromkeys(f"tile_{k}.png" for k, _ in tiles))
    A("")


def _hw_lists(g):
    if g.plists.get("i2c"):
        g.A("i2c:")
        g.A(indent(g.plists["i2c"], 2))
    if g.plists.get("binary_sensor"):
        g.A("binary_sensor:")
        g.A(indent(g.plists["binary_sensor"], 2))
    g.A("")


def _lv_text(g, w, wid, fid, fg, align, px):
    """clock, date, temp, label, sensor: one label whose text a topic sets (or a fixed one)."""
    A, t = g.A, w["type"]
    p = g.plans.get(id(w))
    if p:
        _lv_text_plan(g, w, wid, fid, fg, p)
        return
    _pre = "" if tile_icon(w) else w.get("text", "")
    init = {"clock": "00:00", "date": "", "temp": "--" + w.get("suffix", ""),
            "label": w.get("text", ""),
            "sensor": ((_pre + " ") if _pre else "") + DASH}[t]
    y_lbl = w["y"] + max(0, (w["h"] - int(px * 1.17)) // 2)
    if tile_icon(w):
        s, top, cap_px, cap_y, y_lbl = tile_plan(w, px)
        tile_image(A, w, wid, px, f"x: {w['x'] + (w['w'] - s) // 2}, y: {w['y'] + top}", "        ")
        if cap_px:
            A(f"        - label: {{ id: {wid}_cap, x: {w['x']}, y: {w['y'] + cap_y}, width: {w['w']}, text_align: CENTER,"
              f" text: {js(tile_caption(w))}, text_font: {font_id('text', cap_px)}, text_color: {TILE_CAP} }}")
        y_lbl += w["y"]
    A("        - label:")
    A(f"            id: {wid}")
    A(f"            x: {w['x']}")
    A(f"            y: {y_lbl}")
    A(f"            width: {w['w']}")
    A(f"            text_align: {('CENTER' if align == 'CENTER' else ('LEFT' if align == 'LEFT_MID' else 'RIGHT'))}")
    A(f"            text: {js(init)}")
    A(f"            text_font: {fid}")
    A(f"            text_color: {fg}")


def _plan_label_keys(p, text, fid):
    """The keys every plan label shares: the plan's width, height hb, CLIP, its alignment, text and font."""
    t = p["text"]
    return (f"width: {t['w']}, height: {hb(p)}, long_mode: CLIP, text_align: {fit.LV_ALIGN[p['align']]},"
            f" text: {js(text)}, text_font: {fid}")


def _lv_text_plan(g, w, wid, fid, fg, p):
    """A clock, date, temp, label or sensor drawn at its fit plan's boxes (absolute on the page)."""
    A, t, i, c = g.A, p["text"], p["icon"], p["cap"]
    x0, y0 = w["x"], w["y"]
    if i:
        tile_image(A, w, wid, p["px"], f"x: {x0 + i['x']}, y: {y0 + i['y']}", "        ", s=i["s"])
    if c:
        A(f"        - label: {{ id: {wid}_cap, x: {x0 + c['x']}, y: {y0 + c['y']}, width: {c['w']}, height: {c['h']},"
          f" long_mode: CLIP, text_align: {fit.LV_ALIGN[p['align']]}, text: {js(c['lines'][0])},"
          f" text_font: {font_id('text', c['px'])}, text_color: {TILE_CAP} }}")
    init = {"clock": "00:00", "date": "", "temp": "--" + str(w.get("suffix") or ""),
            "label": "\n".join(t["lines"]), "sensor": fit.pre(p) + DASH}[w["type"]]
    A(f"        - label: {{ id: {wid}, x: {x0 + t['x']}, y: {y0 + t['y']}, {_plan_label_keys(p, init, fid)},"
      f" text_color: {fg} }}")


def _lv_button_plan(g, w, wid, fid, fg, p, color):
    """The children of a planned toggle or button: icon and label at CENTER offsets (a checked style's border
    does not move them); color: the label's text_color key, '' to take the button's."""
    A, W, H, t, i = g.A, w["w"], w["h"], p["text"], p["icon"]
    if i:
        tile_image(A, w, wid, p["px"], f"align: CENTER, x: {ofs(W, i['x'], i['s'])}, y: {ofs(H, i['y'], i['s'])}",
                   "              ", s=i["s"])
    A(f"              - label: {{ align: CENTER, x: {ofs(W, t['x'], t['w'])}, y: {ofs(H, t['y'], hb(p))},"
      f" {_plan_label_keys(p, chr(10).join(t['lines']), fid)}{color} }}")


def _lv_toggle(g, w, wid, fid, fg, align, px):
    A = g.A
    p = g.plans.get(id(w))
    bg = hexcol(w.get("bg"), "0x232A36")
    A("        - button:")
    A(f"            id: {wid}")
    A(f"            x: {w['x']}")
    A(f"            y: {w['y']}")
    A(f"            width: {w['w']}")
    A(f"            height: {w['h']}")
    A("            checkable: true")
    A(f"            bg_color: {bg}")
    A(f"            text_color: {fg}")    # on the button so the theme's checked colour wins
    A("            radius: 14")
    A("            border_width: 0")
    A("            shadow_width: 0")
    if p:
        A("            pad_all: 0")
    A("            widgets:")
    if p:
        _lv_button_plan(g, w, wid, fid, fg, p, "")
    elif tile_icon(w):
        iy, ty = tile_mid(w, px)
        tile_image(A, w, wid, px, f"align: CENTER, y: {iy}", "              ")
        A(f"              - label: {{ align: CENTER, y: {ty}, text: {js(w.get('text', ''))}, text_font: {fid} }}")
    else:
        A(f"              - label: {{ align: CENTER, text: {js(w.get('text', ''))}, text_font: {fid} }}")
    if w.get("cmd_topic"):
        A("            on_click:")
        if w.get("cmd_on") or w.get("cmd_off"):
            _on = js(w.get("cmd_on", "ON"))
            _off = js(w.get("cmd_off", "OFF"))
            A("              - lambda: |-")
            A(f"                  bool on = lv_obj_has_state(id({wid}), LV_STATE_CHECKED);")
            A(f"                  id(mqtt_client).publish({js(w['cmd_topic'])}, on ? {_on} : {_off});")
        else:
            A(f"              - mqtt.publish: {{ topic: {js(w['cmd_topic'])}, payload: {json.dumps(w.get('cmd_payload', 'toggle'))} }}")


def _lv_button(g, w, wid, fid, fg, align, px):
    A = g.A
    bg = hexcol(w.get("bg"), "0x232A36")
    A("        - button:")
    A(f"            id: {wid}")
    A(f"            x: {w['x']}")
    A(f"            y: {w['y']}")
    A(f"            width: {w['w']}")
    A(f"            height: {w['h']}")
    A(f"            bg_color: {bg}")
    A("            radius: 14")
    A("            border_width: 0")
    A("            shadow_width: 0")
    p = g.plans.get(id(w))
    if p:
        A("            pad_all: 0")
    A("            widgets:")
    lbl_y = ""
    if p:
        _lv_button_plan(g, w, wid, fid, fg, p, f", text_color: {fg}")
    else:
        if tile_icon(w):
            iy, ty = tile_mid(w, px)
            tile_image(A, w, wid, px, f"align: CENTER, y: {iy}", "              ")
            lbl_y = f"y: {ty}, "
        A(f"              - label: {{ align: CENTER, {lbl_y}text: {js(w.get('text', ''))}, text_font: {fid}, text_color: {fg} }}")
    if w.get("cmd_topic"):
        A("            on_click:")
        A(f"              - mqtt.publish: {{ topic: {js(w['cmd_topic'])}, payload: {js(w.get('cmd_payload', ''))} }}")


def _lv_dimmer(g, w, wid, fid, fg, align, px):
    A = g.A
    bg = hexcol(w.get("bg"), "0x232A36")
    acc = hexcol(w.get("accent"), "0x177A75")
    A("        - bar:")
    A(f"            id: {wid}")
    A(f"            x: {w['x']}")
    A(f"            y: {w['y']}")
    A(f"            width: {w['w']}")
    A(f"            height: {w['h']}")
    A("            min_value: 0")
    A("            max_value: 100")
    A("            value: 0")
    A("            radius: 14")
    A(f"            bg_color: {bg}")
    A("            bg_opa: COVER")
    A(f"            indicator: {{ bg_color: {acc}, bg_opa: COVER, radius: 14 }}")
    p = g.plans.get(id(w))
    init_txt = js((w.get('text', '') + ' 0%').strip())
    for suffix, lbl, col, cw in (("clipa", "lbl2", DIM_DARK_TEXT, 0), ("clipb", "lbl", fg, w['w'])):
        A("        - obj:")
        A(f"            id: {wid}_{suffix}")
        A(f"            x: {w['x']}")
        A(f"            y: {w['y']}")
        A(f"            width: {cw}")
        A(f"            height: {w['h']}")
        A("            bg_opa: TRANSP")
        A("            border_width: 0")
        A("            pad_all: 0")
        A("            radius: 0")
        A("            scrollable: false")
        A("            clickable: false")
        A("            widgets:")
        if p:               # TOP_LEFT at the plan's box: hb keeps it inside its clip obj
            A(f"              - label: {{ id: {wid}_{lbl}, align: TOP_LEFT, x: {p['text']['x']}, y: {p['text']['y']},"
              f" {_plan_label_keys(p, fit.pre(p) + '0%', fid)}, text_color: {col}, clickable: false }}")
            continue
        A("              - label:")
        A(f"                  id: {wid}_{lbl}")
        A("                  align: LEFT_MID")
        A("                  x: 0")
        if tile_icon(w):
            A(f"                  y: {tile_mid(w, px)[1]}")
        A(f"                  width: {w['w']}")
        A("                  text_align: CENTER")
        A(f"                  text: {init_txt}")
        A(f"                  text_font: {fid}")
        A(f"                  text_color: {col}")
        A("                  clickable: false")
    if p:
        if p["icon"]:
            i = p["icon"]
            tile_image(A, w, wid, px, f"x: {w['x'] + i['x']}, y: {w['y'] + i['y']}", "        ", s=i["s"])
    elif tile_icon(w):
        s, top = tile_plan(w, px)[:2]
        tile_image(A, w, wid, px, f"x: {w['x'] + (w['w'] - s) // 2}, y: {w['y'] + top}", "        ")


# each widget type's LVGL objects on the main page; weather, ac and remote draw with fonts of their own.
# One signature for all: an emitter ignores what it does not need (align, px)
_LVGL = {**dict.fromkeys(("clock", "date", "temp", "label", "sensor"), _lv_text),
         "toggle": _lv_toggle, "button": _lv_button, "dimmer": _lv_dimmer,
         "weather": lambda g, w, wid, fid, fg, align, px: wx_emit(g.A, w, fg),
         "ac": lambda g, w, wid, fid, fg, align, px: ac_emit(g.A, w, fg, g.ac_idx[id(w)]),
         "remote": lambda g, w, wid, fid, fg, align, px: rm_emit(g.A, w, fg)}


def _status_row(g, pad):
    """Wi-Fi, the link dot, the motion dot and the brand icon: on the only page, or over all of them. The label is as wide as its
    text, so it grows from "--" to "100%": the dots follow it where the rssi is written (align_to runs once)."""
    for ln in ("- label:",
               "    id: st_wifi",
               "    align: TOP_RIGHT",
               "    x: -12",
               "    y: 6",
               f'    text: "{WIFI_GLYPH} --"',
               "    width: SIZE_CONTENT",
               "    text_font: montserrat_20",
               "    text_color: 0x8A93A3",
               "    clickable: false",
               "- led:",
               "    id: st_link",
               "    align_to: { id: st_wifi, align: OUT_LEFT_MID, x: -6 }",
               "    width: 10",
               "    height: 10",
               "    color: 0xFF6B6B",
               "    brightness: 100%",
               "- obj:",
               "    id: w_motion_dot",
               "    align_to: { id: st_link, align: OUT_LEFT_MID, x: -6 }",
               "    width: 16",
               "    height: 16",
               "    radius: 8",
               "    bg_color: 0xE5484D",
               "    bg_opa: COVER",
               "    border_width: 0",
               "    shadow_width: 0",
               "    hidden: true",
               "- image:",
               "    id: brand_ic",
               "    src: ic_brand",
               "    x: 3",
               "    y: 3"):
        g.A(pad + ln)


def page_step(w, n):
    """The width one of n page names has on a screen w wide; its label is 12 narrower."""
    return (w - STATUS_W - PAGE_NAMES_X) // n


def page_names_cut(w, names):
    """The names that would end in dots on a screen w wide (by the average letter: a guess, the screen decides)."""
    room = page_step(w, len(names)) - 12
    return [n for n in names if len(n) * PAGE_CHAR_PX > room]


def _page_names(g, pad):
    """The names between the brand icon and the status; a tap opens that page. Equal widths, a long name ends in dots."""
    n = len(g.pages)
    step = page_step(g.W, n)
    for i, (p, (pid, _)) in enumerate(zip(g.pages, g.screens()), 1):
        for ln in ("- button:",
                   f"    id: pg_b{i}",
                   f"    x: {PAGE_NAMES_X + (i - 1) * step}",
                   "    y: 3",
                   f"    width: {step - 4}",
                   "    height: 30",
                   "    radius: 8",
                   "    pad_all: 0",
                   "    bg_color: 0x232A36",
                   f"    bg_opa: {'COVER' if i == 1 else 'TRANSP'}",
                   "    border_width: 0",
                   "    shadow_width: 0",
                   "    on_click:",
                   f"      - lvgl.page.show: {pid}",
                   f"      - lambda: 'id(g_page) = {i};'",
                   "      - script.execute: page_mark",
                   "    widgets:",
                   "      - label:",
                   f"          id: pg_l{i}",
                   "          align: CENTER",
                   f"          width: {step - 12}",
                   "          long_mode: DOT",
                   "          text_align: CENTER",
                   f"          text: {js(p['name'])}",
                   "          text_font: f_pg",
                   f"          text_color: {'0xE6EAF0' if i == 1 else '0x8A93A3'}"):
            g.A(pad + ln)


swipe_px = pages.swipe_px


def _page_swipes(g, n):
    """Page n's swipes: to the left the next page, to the right the one before, past the last the first and back (the page
    engine's swipe_wrap; LVGL's gesture, one per touch). The finger must have gone swipe_px across and twice as far across as up or down from where it came down,
    and come down where a swipe may start (_touch); then the touch is spent, so the widget under it takes no click."""
    pids = [pid for pid, _ in g.screens()]
    for ev, step, far in (("on_swipe_left", 1, "dx > -%d"), ("on_swipe_right", -1, "dx < %d")):
        to = pages.swipe_to(n, step, len(pids))
        if to is None:
            continue
        for ln in (f"{ev}:",
                   "  - if:",
                   "      condition:",
                   "        lambda: |-",
                   "          lv_indev_t *in = lv_indev_active();",
                   "          lv_point_t p;",
                   "          lv_indev_get_point(in, &p);",
                   "          int dx = p.x - id(g_sw_x), dy = p.y - id(g_sw_y);",
                   f"          if (!id(g_sw_ok) || {far % swipe_px(g.W)} || abs(dx) < %d * abs(dy)) return false;" % pages.RULES["swipe_ratio"],
                   "          lv_indev_wait_release(in);",
                   "          id(g_touch_t) = millis();",
                   "          return true;",
                   "      then:",
                   f"        - lvgl.page.show: {pids[to - 1]}",
                   f"        - lambda: 'id(g_page) = {to};'",
                   "        - script.execute: page_mark"):
            g.A("      " + ln)


def _lvgl(g):
    A, T = g.A, g.T
    A("lvgl:")
    A("  displays: [lcd]")
    A("  touchscreens: [touch]")
    if g.rot:
        A(f"  rotation: {g.rot}")
    A(f"  buffer_size: {g.prof.get('lvgl_buffer', '10%')}")
    A("  bg_color: 0x0E1116")
    A("  theme:")
    A("    button:")
    A("      radius: 14")
    A("      checked: { bg_color: 0x177A75, text_color: 0xFFFFFF, border_color: 0x3CC2B8, border_width: 2 }")
    A("  top_layer:")
    A("    widgets:")
    if g.pages:                                          # first: the no-link banner stays above them
        _status_row(g, "      ")
        _page_names(g, "      ")
    A("      - obj:")
    A("          id: net_ban")
    A("          align: TOP_MID")
    A("          y: 44")
    A("          width: SIZE_CONTENT")
    A("          height: SIZE_CONTENT")
    A("          pad_all: 12")
    A("          radius: 12")
    A("          bg_color: 0x5A1E22")
    A("          bg_opa: COVER")
    A("          border_width: 2")
    A("          border_color: 0xFF6B6B")
    A("          clickable: false")
    A("          scrollbar_mode: \"OFF\"")
    A("          widgets:")
    A("            - label:")
    A("                id: net_txt")
    A("                align: CENTER")
    A(f'                text: {js(EN["net_boot"])}')
    A("                text_font: f_net")
    A("                text_color: 0xFFFFFF")
    if g.starter:
        A("      - obj:")
        A("          id: new_ov")
        A("          align: CENTER")
        A("          width: 100%")
        A("          height: 100%")
        A("          bg_color: 0x0E1116")
        A("          bg_opa: COVER")
        A("          border_width: 0")
        A("          radius: 0")
        A("          clickable: false")
        A("          scrollbar_mode: \"OFF\"")
        A("          widgets:")
        A(f"            - label: {{ id: new_title, align: CENTER, y: -70, text: {js(T('starter_title'))}, text_font: f_net, text_color: 0xE6EAF0 }}")
        A("            - label: { id: new_code, align: CENTER, y: 0, text: \"\", text_font: f_ota, text_color: 0x3CC2B8 }")
        A(f"            - label: {{ id: new_hint, align: CENTER, y: 70, text: {js(T('starter_hint'))}, text_font: f_net, text_color: 0x8A93A3 }}")
    A("  pages:")
    for n, (pid, widgets) in enumerate(g.screens(), 1):
        A(f"    - id: {pid}")
        A("      bg_color: 0x0E1116")
        if g.pages:
            g.out.extend(_page_fill(g, n, widgets))
            _page_swipes(g, n)
        if widgets or not g.pages:
            A("      widgets:")
        for w in widgets:
            p = g.plans.get(id(w))
            px = p["px"] if p else (fit_px(w) if w["type"] not in ("weather", "ac", "remote") else 0)
            fid = font_id(*font_key(g, w)) if px else ""
            align = {"left": "LEFT_MID", "right": "RIGHT_MID"}.get(w.get("align"), "CENTER")
            emit = _LVGL.get(w["type"])
            if emit:
                emit(g, w, "w_" + w["id"], fid, hexcol(w.get("fg"), "0xFFFFFF"), align, px)
    if not g.pages:
        _status_row(g, "        ")
    A("")
    A("    - id: ota_page")
    A("      bg_color: 0x0E1116")
    A("      widgets:")
    A("        - label:")
    A("            id: ota_txt")
    A("            align: CENTER")
    A("            y: -40")
    A('            text: "OTA 0%"')
    A("            text_font: f_ota")
    A("            text_color: 0xE6EAF0")
    A("        - bar:")
    A("            id: ota_bar")
    A("            align: CENTER")
    A("            y: 60")
    A("            width: %d" % min(560, int(g.W * 0.7)))
    A("            height: 24")
    A("            min_value: 0")
    A("            max_value: 100")
    A("            value: 0")
    A("            bg_color: 0x232A36")
    A("            indicator: { bg_color: 0x3CC2B8 }")
    A("")
    if g.dimmers or g.plists.get("interval") or g.pages:
        A("interval:")
    if g.pages:
        A("  - interval: 1s")
        A("    then:")
        A("      - if:")
        A("          condition:")
        A(f"            lambda: 'return id(g_page) != 1 && millis() - id(g_touch_t) > {pages.RULES["idle_ms"]};'")
        A("          then:")
        A("            - lvgl.page.show: main_page")
        A("            - lambda: 'id(g_page) = 1;'")
        A("            - script.execute: page_mark")
    if g.dimmers:
        A("  - interval: 250ms")
        A("    then:")
        A("      - lambda: |-")
        A("          uint32_t now_ = millis();")
        for w in g.dimmers:
            i = g.dim_idx[id(w)]
            A(f"          if (id(g_dim_t{i}) && now_ - id(g_dim_t{i}) > {CONFIRM_WAIT_MS}) {{ id(g_dim_t{i}) = 0;"
              f" lv_obj_set_style_bg_opa(id(w_{w['id']}), LV_OPA_COVER, LV_PART_INDICATOR); }}")
    if g.plists.get("interval"):
        A(indent(g.plists["interval"], 2))
    if g.dimmers or g.plists.get("interval") or g.pages:
        A("")


def _touch_dimmer(g, w):
    """A tap on a dimmer: the middle third switches it, the sides step the level by a tenth. The bar
    stays: its fill dims until the device reports (5 s at most); a tap meanwhile builds on the last
    one's value. An offline device's dimmer takes no tap (docs/device-state.md)."""
    A = g.A
    idx = g.dim_idx[id(w)]
    wid = "w_" + w["id"]
    x0, y0 = w["x"], w["y"]
    x1, y1 = w["x"] + w["w"], w["y"] + w["h"]
    ww = max(1, w["w"])
    cmd = js(w["cmd_topic"]) if w.get("cmd_topic") else ""
    dim = js(w["dim_topic"]) if w.get("dim_topic") else ""
    here = "id(g_page) == %d && " % g.page_no(w) if g.pages else ""          # the zones are raw touches: only on its own page
    A("          if (%stx >= %d && tx <= %d && ty >= %d && ty <= %d) {" % (here, x0, x1, y0, y1))
    A("            if (id(g_dim_off%d)) return;" % idx)
    A("            bool wt = id(g_dim_t%d) != 0;" % idx)
    A("            int cur = wt ? id(g_dim_wl%d) : id(g_dim_lvl%d);" % (idx, idx))   # the level, not the bar
    A("            bool on = wt ? id(g_dim_wo%d) : id(g_dim_on%d);" % (idx, idx))
    A("            auto sent = [&](int l, bool o) {")
    A("              id(g_dim_wl%d) = l; id(g_dim_wo%d) = o; id(g_dim_t%d) = millis() | 1;" % (idx, idx, idx))
    A("              lv_obj_set_style_bg_opa(id(%s), LV_OPA_40, LV_PART_INDICATOR);" % wid)
    A("            };")
    A("            double rel = (double)(tx - %d) / %d.0;" % (x0, ww))
    if cmd:
        A('            if (rel >= 0.34 && rel <= 0.66) {')
        A('              id(mqtt_client).publish(%s, std::string(!on ? "on" : "off"));' % cmd)
        A('              sent(cur, !on);')
        A('              return;')
        A('            }')
    A("            int k = (cur + 5) / 10;")   # nearest tenth: a lamp echoing 29 for 30 must not stall
    if cmd:
        A("            if (rel < 0.34 && (k <= 0 || !on)) {")
        A('              if (on) { id(mqtt_client).publish(%s, std::string("off")); sent(cur, false); }' % cmd)
        A("              return;")
        A("            }")
    A("            int p = (rel < 0.34) ? (k - 1) * 10 : (k + 1) * 10;")
    A("            if (p < 1) p = 1;")
    A("            if (p > 100) p = 100;")
    if dim:
        A('            id(mqtt_client).publish(%s, to_string(p));' % dim)
    if cmd:
        A('            id(mqtt_client).publish(%s, std::string("on"));' % cmd)
    A("            sent(p, %s);" % ("true" if cmd else "on"))
    A("            return;")
    A("          }")


def _touch(g):
    A = g.A
    A("touchscreen:")
    tl = g.prof["touch"].rstrip("\n").split("\n")
    A("  - " + tl[0])
    for ln in tl[1:]:
        A("    " + ln if ln.strip() else ln)
    A("    on_release:")
    A("      - script.stop: reset_hold")
    A("    on_touch:")
    A("      - lambda: |-")
    if g.pages:
        A("          id(g_touch_t) = millis();")
        A("          int sx = %s, sy = %s;" % (g.rot_xy if g.rot else ("touch.x", "touch.y")))
        A("          id(g_sw_x) = sx; id(g_sw_y) = sy;")
        # no swipe from the status row (the names, the brand icon's hold) nor from a dimmer, which acted as the finger came down
        zones = "".join(" && !(id(g_page) == %d && sx >= %d && sx <= %d && sy >= %d && sy <= %d)"
                        % (g.page_no(w), w["x"], w["x"] + w["w"], w["y"], w["y"] + w["h"]) for w in g.dimmers)
        A("          id(g_sw_ok) = sy >= %d%s;" % (SWIPE_TOP, zones))
        A("          for (lv_indev_t *i = lv_indev_get_next(NULL); i; i = lv_indev_get_next(i))")
        A("            lv_indev_set_gesture_min_distance(i, %d);" % swipe_px(g.W))
    if g.rot:
        A("          int rx = %s, ry = %s;" % g.rot_xy)
        A("          if (rx >= %d && rx <= %d && ry >= %d && ry <= %d) {" % RESET_ZONE)
    else:
        A("          if (touch.x >= %d && touch.x <= %d && touch.y >= %d && touch.y <= %d) {"
          % RESET_ZONE)
    A("            id(reset_hold).execute();")
    A("          } else {")
    A("            id(reset_hold).stop();")
    A("          }")
    if not g.dimmers:
        return
    A("      - lambda: |-")
    if g.rot:
        A("          int tx = %s, ty = %s;" % g.rot_xy)
    else:
        A("          int tx = touch.x, ty = touch.y;")
    for w in g.dimmers:
        _touch_dimmer(g, w)


def _beacon(g):
    """The house's iBeacon (family plug-in): a phone that hears it louder than the others is in this panel's room."""
    b = g.beacon
    if not b:
        return
    g.A("esp32_ble_beacon:")
    g.A("  type: iBeacon")
    g.A(f"  uuid: {js(b['uuid'])}")
    g.A(f"  major: {b['major']}")
    g.A(f"  minor: {b['minor']}")


# ---------------------------------------------------------------- fwdesc: the description in flash
# fwgen's format (its docs/device-description.md, the copy in flash). fwgen_fwdesc.h and fwgen-<size>.csv next to
# this file are copies of fwgen's tools/fwgen_fwdesc.h and partitions/ (test_panels_fwdesc.py catches drift).
FWDESC_H = "fwgen_description.h"            # generated: FWGEN_HASH, FWGEN_DESC and the writer
FWDESC_SIZES = ("2MB", "4MB", "8MB", "16MB")
_PIN_KEY = re.compile(r"pins?$|^pin_|^(sda|scl)$")


def fwdesc_flash(prof):
    m = re.search(r"^\s+flash_size:\s*(\S+)", prof["yaml"], re.M)
    return m.group(1).upper() if m else None


def fwdesc_csv(prof):
    """fwgen's partition table for the profile's flash size (next to this file), None for a size without one."""
    size = fwdesc_flash(prof)
    return f"fwgen-{size}.csv" if size in FWDESC_SIZES else None


def fwdesc_esp32(text, csv):
    """The profile's YAML with esp32: partitions: <csv> under its flash_size line."""
    if not csv:
        return text
    return re.sub(r"^(\s+)(flash_size:.*)$", lambda m: f"{m.group(1)}{m.group(2)}\n{m.group(1)}partitions: {csv}",
                  text, count=1, flags=re.M)


def _fwdesc_pin(v):
    if isinstance(v, dict):         # an expander pin: {ch422g: io_ex, number: 1} -> io_ex.1
        hub = next((str(x) for k, x in v.items() if k not in ("number", "mode", "inverted")), None)
        return f"{hub}.{v.get('number')}" if hub and "number" in v else _fwdesc_pin(v.get("number"))
    m = re.fullmatch(r"(?:GPIO)?(\d+)", str(v).strip())
    return f"GPIO{m.group(1)}" if m else None


def _fwdesc_pins(item, pre=""):
    out = {}
    for k, v in item.items():
        if isinstance(v, dict) and _PIN_KEY.search(str(k)) and "number" not in v:
            out.update(_fwdesc_pins(v, f"{pre}{k}."))      # data_pins: {red: [...], ...}
        elif _PIN_KEY.search(str(k)) or pre:
            pin = ",".join(filter(None, map(_fwdesc_pin, v))) if isinstance(v, list) else _fwdesc_pin(v)
            if pin:
                out[f"{pre}{k}"] = pin
    return out


def fwdesc_modules(prof):
    """Parts of the board with their pins, from the profile: display, touch, backlight, expander, buses."""
    try:
        doc = yaml.safe_load(prof["yaml"]) or {}
        doc["touchscreen"] = [yaml.safe_load(prof["touch"])]
        i2c = yaml.safe_load((prof.get("lists") or {}).get("i2c") or "[]") or []
    except yaml.YAMLError:
        return [], {}
    mods = []
    for sec, items in doc.items():
        for it in items if isinstance(items, list) else [items]:
            if not isinstance(it, dict):
                continue
            pins = _fwdesc_pins(it)
            if pins or "address" in it:
                mod = {"type": str(it.get("platform") or it.get("model") or sec), "pins": pins}
                if it.get("id"):
                    mod["title"] = str(it["id"])
                if "address" in it:
                    mod["params"] = {"address": hex(it["address"]) if isinstance(it["address"], int) else str(it["address"])}
                mods.append(mod)
    buses = {"i2c": [{"id": b.get("id", "i2c0"), "sda": _fwdesc_pin(b.get("sda")), "scl": _fwdesc_pin(b.get("scl")),
                      "frequency": str(b.get("frequency", "50kHz"))} for b in i2c]} if i2c else {}
    return mods, buses


def fwdesc_description(name, layout, prof, hw, starter):
    """The panel's description in fwgen's schema v1 (device, modules, buses) plus "panel": what the layout holds.
    No build date: the same layout gives the same bytes and hash; a starter build carries the MAC suffix."""
    widgets = [] if starter else [w for w in layout.get("widgets", []) if w.get("type") not in ("camera", "voice")]
    kinds = {}
    for w in widgets:
        kinds[w["type"]] = kinds.get(w["type"], 0) + 1
    dev = {"name": name, "friendly": str(layout.get("title") or name), "chip": str(prof.get("chip") or "").lower(),
           "flash_size": fwdesc_flash(prof),
           "board": {"id": f"house-{hw}", "kind": "house", "physical": True, "label": prof["label"]}}
    dev.update({"mac_suffix": True} if starter else {"topic_prefix": name})
    mods, buses = fwdesc_modules(prof)
    pages = 0 if starter else max(1, len(layout.get("pages") or []))
    desc = {"schema": 1, "device": dev, "modules": mods, "buses": buses, "entities": [],
            "panel": {"hw": hw, "w": layout.get("w"), "h": layout.get("h"), "rotation": layout.get("rotation", prof.get("rotation", 0)),
                      "pages": pages, "widgets": dict(sorted(kinds.items())), "widget_count": len(widgets),
                      "partitions": fwdesc_csv(prof)},
            "build": {}}
    raw = json.dumps(desc, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    desc["build"] = {"hash": hashlib.sha256(raw).hexdigest()[:12]}     # fwgen's canonical_hash, no date
    return desc


def fwdesc_files(name, layout, prof, hw, starter):
    """{FWDESC_H: header, fwgen-<size>.csv: table}: as fwgen's describe.header(desc, fwdesc=True)."""
    desc = fwdesc_description(name, layout, prof, hw, starter)
    raw = json.dumps(desc, ensure_ascii=False, separators=(",", ":"))
    if len(raw.encode("utf-8")) > 2048:     # fwgen's payload(): the gzip+base64 wrapper above 2 KB
        z = base64.b64encode(gzip.compress(raw.encode("utf-8"), mtime=0)).decode()
        raw = json.dumps({"enc": "gzip+base64", "data": z}, separators=(",", ":"))
    if ")FWGEN\"" in raw:
        raise ValueError("panel title must not contain )FWGEN\"")
    head = ("// Generated by the panels gen.py. Device description (fwgen schema v1), kept in flash by the writer below\n"
            "#pragma once\n"
            f'static const char FWGEN_HASH[] = "{desc["build"]["hash"]}";\n'
            f'static const char FWGEN_DESC[] = R"FWGEN({raw})FWGEN";\n')
    out = {FWDESC_H: (head + (HERE / "fwgen_fwdesc.h").read_text(encoding="utf-8")).encode("utf-8")}
    csv = fwdesc_csv(prof)
    if csv:
        out[csv] = (HERE / csv).read_bytes()
    return out


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Print the ESPHome main.yaml of one panel layout.")
    ap.add_argument("layout", help="JSON file: one layout, or a {name: layout} map")
    ap.add_argument("name", help="panel name, e.g. panel_1")
    ap.add_argument("--starter", action="store_true", help="starter firmware (empty layout, announce)")
    a = ap.parse_args(argv)
    with open(a.layout, encoding="utf-8") as f:
        data = json.load(f)
    layout = data if "widgets" in data or "hw" in data else data.get(a.name)
    if layout is None:
        sys.exit(f"panel '{a.name}' not in {a.layout}")
    try:
        files = generate(a.name, layout, starter=a.starter)
    except ValueError as e:
        sys.exit(f"error: {e}")
    sys.stdout.write(files["main.yaml"].decode("utf-8"))


if __name__ == "__main__":
    main()
