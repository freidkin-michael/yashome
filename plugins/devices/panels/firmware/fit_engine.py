"""Content fit: one engine decides how a widget's content fills its box, for every panel kind.

plan(w, kind, cfg, date_sample) gives the font px between a lower and an upper bound, the wrapped lines, the icon and
the caption boxes and the alignment, all in panel px from the widget's top-left. The ESP generator (gen.py) and the
Android view and builder only consume it; the server hands it out (GET layout, POST /api/panels/fit). Pure Python, no
house import, deterministic: text width comes from a per-character em table, so every caller gets the same plan.
"""
import math

STEPS_ESP = (10, 12, 14, 16, 18, 20, 22, 24, 26, 28, 32, 36, 40, 44, 48, 56, 64, 72, 80, 96, 112, 128, 160, 200, 240)
STEPS_ANDROID = STEPS_ESP + (280, 320, 360, 400, 480, 560, 640, 720, 800)
STEPS = {"esp": STEPS_ESP, "android": STEPS_ANDROID}
CAP = {"esp": 240, "android": 800}            # ESP: gen MAXPX['big']; Android has no font family limit
CAP_CAPTION = {"esp": 80, "android": 800}     # an ESP caption stays in the 'text' family (gen MAXPX['text'])
LINE_H = 1.17
ELL = "..."
ICON_MIN = 12
ROW_RATIO = 2.2
CAP_SHARE = 0.3

DEFAULT_CFG = {"pad_px": 8, "min_px": 12, "max_px": 800, "max_lines": 2, "icon_pct": 40}
BOUNDS = {"pad_px": (0, 24), "min_px": (10, 40), "max_px": (40, 800), "max_lines": (1, 3), "icon_pct": (25, 60)}

TILE_ICONS = ("bulb", "plug", "thermo", "drop", "fan", "tv", "ac")     # gen.py TILE_ICONS
ICON_TYPES = ("toggle", "dimmer", "button", "sensor", "temp")         # gen.py ICON_TYPES: the ESP widgets with an icon
ALIGNS = ("left", "center", "right")
LV_ALIGN = {"left": "LEFT", "center": "CENTER", "right": "RIGHT"}     # LVGL text_align; CSS takes the string as is
# the words a value may show besides a number: English and the Russian of i18n.json ('off', 'yes', 'no')
def _u(*codes) -> str:
    """A non-ASCII string by its code points: this file stays ASCII."""
    return "".join(map(chr, codes))


WORDS = {"off": ("off", _u(0x432, 0x44b, 0x43a, 0x43b)), "yes": ("yes", _u(0x435, 0x441, 0x442, 0x44c)),
         "no": ("no", _u(0x43d, 0x435, 0x442))}
DASH = _u(0x2014)
DEG = _u(0xb0)
NONE_TYPES = ("weather", "ac", "remote", "touchmouse", "camera", "voice", "climate")
ONE_TYPES = ("toggle", "button", "label")
TYPES = ONE_TYPES + ("dimmer", "sensor", "temp", "clock", "date")

_WIDE = set("mwMW" + _u(0x416, 0x428, 0x429, 0x42e, 0x424, 0x436, 0x448, 0x449, 0x44e, 0x444))   # Cyrillic zh sh shch yu ef
_CYR_UP = (_u(0x410), _u(0x42f), _u(0x401))       # A..YA and YO
_CYR_LO = (_u(0x430), _u(0x44f), _u(0x451))
_NARROW = set("iljtfrI!|'")


def lh(px) -> int:
    """The line height of a font px (gen tile_plan: 1.17), rounded up."""
    return int(math.ceil(round(px * LINE_H, 6)))


def gap(h) -> int:
    return max(2, int(0.03 * h))


def _em(ch: str) -> float:
    if ch.isdigit() and ch.isascii():
        return 0.57
    if ch.isspace():
        return 0.25
    if ch in ".,:;":
        return 0.26
    if ch == "-":
        return 0.32
    if ch == "%":
        return 0.74
    if ch == DEG:
        return 0.38
    if ch in _NARROW:
        return 0.28
    if ch in _WIDE:
        return 0.88
    if "A" <= ch <= "Z":
        return 0.66
    if "a" <= ch <= "z":
        return 0.56
    if _CYR_UP[0] <= ch <= _CYR_UP[1] or ch == _CYR_UP[2]:
        return 0.68
    if _CYR_LO[0] <= ch <= _CYR_LO[1] or ch == _CYR_LO[2]:
        return 0.58
    return 0.66


def text_w(s: str, px, bold: bool = False) -> float:
    """The estimated width of s in a font of px (Roboto 500), 4 % wider when bold."""
    return sum(_em(c) for c in s) * px * (1.04 if bold else 1.0)


def snap_down(v, steps=STEPS_ANDROID):
    """The largest step not above v (the first step when v is below all)."""
    return max((s for s in steps if s <= v), default=steps[0])


def snap_up(v, steps=STEPS_ANDROID):
    """The smallest step not below v (the last step when v is above all)."""
    return min((s for s in steps if s >= v), default=steps[-1])


def _steps(lo, hi):
    """The steps in [lo, hi], largest first (STEPS_ESP is the start of STEPS_ANDROID)."""
    return [s for s in reversed(STEPS_ANDROID) if lo <= s <= hi]


def _split_word(word, px, width, bold):
    """A word wider than the width, cut by characters; None when one character is wider."""
    out, cur = [], ""
    for ch in word:
        if text_w(cur + ch, px, bold) <= width:
            cur += ch
        elif not cur:
            return None
        else:
            out.append(cur)
            cur = ch
    return out + [cur]


def wrap(text, px, width, bold, n_max):
    """Greedy lines on whitespace, each at most width; None when it takes more than n_max lines."""
    lines, cur = [], ""
    for word in str(text).split():
        cand = cur + " " + word if cur else word
        if text_w(cand, px, bold) <= width:
            cur = cand
            continue
        if cur:
            lines.append(cur)
            cur = ""
        if text_w(word, px, bold) <= width:
            cur = word
        else:
            parts = _split_word(word, px, width, bold)
            if parts is None:
                return None
            lines.extend(parts[:-1])
            cur = parts[-1]
        if len(lines) > n_max:
            return None
    if cur:
        lines.append(cur)
    return lines if len(lines) <= n_max else None


def _ellipsized(text, px, width, bold, n, last_width):
    """(lines, cut): n lines, the last within last_width; cut when it ends in ELL. None if not even one char fits."""
    if n < 1 or last_width <= 0:
        return None
    lines = wrap(text, px, width, bold, 10 ** 6)
    if lines is None:
        return None
    if len(lines) <= n and text_w(lines[-1], px, bold) <= last_width:
        return lines, False
    head, rest = lines[:n - 1], " ".join(lines[n - 1:])
    keep, cuts = 0, []          # each cut: the length of rest[:j].rstrip() for j = 1 .. len - 1, longest last
    for j in range(1, len(rest)):
        if not rest[j - 1].isspace():
            keep = j
        if keep and (not cuts or cuts[-1] != keep):
            cuts.append(keep)
    lo, hi = 0, len(cuts)       # a shorter cut is never wider: find the longest that fits by halves
    while lo < hi:
        mid = (lo + hi) // 2
        if text_w(rest[:cuts[mid]] + ELL, px, bold) <= last_width:
            lo = mid + 1
        else:
            hi = mid
    return (head + [rest[:cuts[lo - 1]] + ELL], True) if lo else None


def ellipsize(text, px, width, bold, n, last_width):
    """n lines of text in width, the last measured against last_width and ending in ELL; None if nothing fits."""
    r = _ellipsized(text, px, width, bold, n, last_width)
    return r[0] if r else None


def value_sample(w, kind) -> str:
    """The widest value the widget may show, to fit its font to."""
    t = w.get("type")
    if t == "dimmer":
        cands = ["100%", *WORDS["off"], DASH]
    elif t in ("sensor", "temp") and (w.get("text_on") or w.get("text_off")):
        on = [str(w["text_on"])] if w.get("text_on") else list(WORDS["yes"])
        off = [str(w["text_off"])] if w.get("text_off") else list(WORDS["no"])
        cands = on + off + [DASH]
    else:
        return "-99.9" + str(w.get("suffix") or "")
    return max(cands, key=lambda s: text_w(s, 100))


def _head_value(head, value, aw, ah, lo, hi, cfg, bold, ellipsis_ok):
    """(variant, px, head_lines) of a name or prefix with a value: 'A' the value on the last head line, 'B' on a line
    of its own; the largest px in [lo, hi] first, A before B at the same px. With ellipsis_ok, at lo, the head may end
    in ELL (B first, then A). None when neither fits."""
    n_max = cfg["max_lines"]
    for px in _steps(lo, hi):
        hl = wrap(head, px, aw, bold, n_max)
        if not hl:
            continue
        if text_w(hl[-1] + " " + value, px, bold) <= aw and len(hl) * lh(px) <= ah:
            return "A", px, hl
        if text_w(value, px, bold) <= aw and (len(hl) + 1) * lh(px) <= ah:
            return "B", px, hl
    if not ellipsis_ok:
        return None
    n = min(n_max, ah // lh(lo) - 1)
    if n >= 1 and text_w(value, lo, bold) <= aw:
        hl = ellipsize(head, lo, aw, bold, n, aw)
        if hl:
            return "B", lo, hl
    n = min(n_max, ah // lh(lo))
    last = aw - text_w(" " + value, lo, bold)
    if n >= 1 and last > 0:
        hl = ellipsize(head, lo, aw, bold, n, last)
        if hl:
            return "A", lo, hl
    return None


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _strict_one(s, aw, ah, lo, hi, bold):
    """The largest px in [lo, hi] at which s fits on one line, never cut."""
    return next((px for px in _steps(lo, hi) if text_w(s, px, bold) <= aw and lh(px) <= ah), None)


def _lines_fit(txt, aw, ah, lo, hi, bold, n_max):
    return next(((px, ls) for px in _steps(lo, hi) for ls in [wrap(txt, px, aw, bold, n_max)]
                 if ls and len(ls) * lh(px) <= ah), None)


def plan(w, kind, cfg, date_sample):
    """How the widget's content fills its box (see the plug-in README), or None: draw it as before."""
    if kind not in STEPS or not isinstance(w, dict):
        return None
    t = w.get("type")
    if t not in TYPES:
        return None
    W, H = w.get("w"), w.get("h")
    if not (_num(W) and _num(H)) or W <= 0 or H <= 0:
        return None
    text = str(w.get("text") or "").strip()
    if t in ONE_TYPES and not text:
        return None
    if t == "date" and not (isinstance(date_sample, str) and date_sample.strip()):
        return None
    c = clean_cfg(cfg)
    pad = w.get("pad") if _num(w.get("pad")) else c["pad_px"]
    pad = int(max(0, min(pad, int(min(W, H) / 4))))
    iw, ih = int(W - 2 * pad), int(H - 2 * pad)

    if w.get("fit", t == "clock"):
        hi = snap_down(min(CAP[kind], c["max_px"]), STEPS[kind])
    else:
        size = w.get("size", 40)
        if not _num(size) or int(size) < 10:
            return None
        hi = snap_down(min(CAP[kind], c["max_px"], int(size)), STEPS[kind])
    lo = min(snap_up(c["min_px"], STEPS[kind]), hi)
    if iw < lo or ih < lh(lo):
        return None
    bold = w.get("font") == "clock"
    align = w.get("align") if w.get("align") in ALIGNS else "center"

    icon, g = None, gap(H)
    row = False
    if w.get("icon") in TILE_ICONS and (kind == "android" or t in ICON_TYPES):
        m = min(iw, ih)
        if m < ICON_MIN:
            return None
        row = iw >= ROW_RATIO * ih
        if row:
            s = max(ICON_MIN, min(ih, int(2 * c["icon_pct"] / 100 * ih)))
            ax, ay, aw, ah = pad + s + g, pad, iw - s - g, ih
        else:
            s = max(ICON_MIN, min(m, int(c["icon_pct"] / 100 * m)))
            ax, ay, aw, ah = pad, pad + s + g, iw, ih - s - g
        icon = {"s": s}
    else:
        ax, ay, aw, ah = pad, pad, iw, ih
    if aw < 1 or ah < 1:
        return None

    head, caption = "", ""
    if t in ONE_TYPES:
        kindof = "one"
    elif t in ("clock", "date"):
        kindof = t
    else:
        if t == "dimmer" or (t == "sensor" and not icon) or (t == "temp" and kind == "android"):
            head = text
        elif t == "sensor":
            caption = text
        kindof = "hv" if head else "value"
    value = value_sample(w, kind) if kindof in ("hv", "value") else ""

    variant, cut, head_lines, cap = kindof, False, [], None
    if kindof in ("one", "clock", "date"):
        txt = {"one": text, "clock": "00:00", "date": date_sample}[kindof]
        r = _lines_fit(txt, aw, ah, lo, hi, bold, 1 if kindof == "clock" else c["max_lines"])
        if r is None and kindof == "one":
            e = _ellipsized(txt, lo, aw, bold, min(c["max_lines"], ah // lh(lo)), aw)
            r = (lo, e[0]) if e else None
            cut = bool(e and e[1])
        if r is None:
            return None
        px, lines = r
    elif kindof == "hv":
        r = _head_value(head, value, aw, ah, lo, hi, c, bold, True)
        if r is not None:
            variant, px, head_lines = r
            cut = head_lines != wrap(head, px, aw, bold, c["max_lines"])     # pass 2 of _head_value cut it
            lines = head_lines + [value] if variant == "B" else head_lines[:-1] + [head_lines[-1] + " " + value]
        else:
            variant, px = "C", _strict_one(value, aw, ah, lo, hi, bold)
            if px is None:
                return None
            lines = [value]
    else:
        px = None
        if caption:      # the caption over the value: a share of the area, one line, never above the caption cap
            ch = int(CAP_SHARE * ah)
            vh = ah - ch - g
            cpx = _strict_one(caption, aw, ch, lo, min(CAP_CAPTION[kind], hi), bold)
            cline, ccut = caption, False
            if cpx is None and lh(lo) <= ch:
                e = _ellipsized(caption, lo, aw, bold, 1, aw)
                if e:
                    cpx, cline, ccut = lo, e[0][0], e[1]
            vpx = _strict_one(value, aw, vh, lo, hi, bold) if vh > 0 else None
            if cpx is not None and vpx is not None:
                cap = {"x": ax, "y": 0, "w": aw, "h": lh(cpx), "px": cpx, "lines": [cline]}
                cut, px = ccut, vpx
        if px is None:
            px = _strict_one(value, aw, ah, lo, hi, bold)
            if px is None:
                return None
        lines = [value]

    # placement: the stack (icon, caption, text) centred in its box; every block g apart
    th = len(lines) * lh(px)
    capb = cap["h"] + g if cap else 0
    if icon and not row:
        top = pad + (ih - (icon["s"] + g + capb + th)) // 2
        icon.update(x=pad + (iw - icon["s"]) // 2, y=top)
        top += icon["s"] + g
    else:
        if icon:
            icon.update(x=pad, y=pad + (ih - icon["s"]) // 2)
        top = ay + (ah - capb - th) // 2
    if cap:
        cap["y"] = top
        top += capb
        ay, ah = ay + ch + g, vh          # the area of the value: below the caption's share
    icon = {"x": icon["x"], "y": icon["y"], "s": icon["s"]} if icon else None
    return {"variant": variant, "px": px, "lo": lo, "hi": hi, "bold": bold, "align": align, "ellipsis": cut,
            "head": head_lines, "value_line": variant == "B",
            "area": {"x": ax, "y": ay, "w": aw, "h": ah},
            "text": {"x": ax, "y": top, "w": aw, "h": th, "lines": lines, "px": px, "align": align},
            "icon": icon, "cap": cap}


def pre(p) -> str:
    """What goes before the live value: the head lines, then a newline (B) or a space (A); '' without a head."""
    head = p.get("head") or []
    if not head:
        return ""
    return "\n".join(head) + ("\n" if p.get("value_line") else " ")


def join(p, v) -> str:
    """The text a consumer draws: the head with the value v; without a value only the head lines."""
    if v == "":
        return "\n".join(p.get("head") or [])
    return pre(p) + v


def fit_on(layout, is_knob) -> bool:
    """A panel's content is fitted only when its layout says so (true, nothing else) and it is no knob."""
    return isinstance(layout, dict) and layout.get("fit_content") is True and not is_knob


def clean_cfg(raw) -> dict:
    """The tunables: each a whole number within BOUNDS, else its default; unknown keys go."""
    if not isinstance(raw, dict):
        return dict(DEFAULT_CFG)
    out = {}
    for k, d in DEFAULT_CFG.items():
        v = raw.get(k)
        lo, hi = BOUNDS[k]
        out[k] = v if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi else d
    return out
