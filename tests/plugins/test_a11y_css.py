"""Readable helper text, big enough edit targets: the style sheet and the plug-in screens are scanned for the sizes and the contrast."""
import re
from pathlib import Path

ROOT = Path(__file__).parent.parent.parent
CSS = (ROOT / "web" / "app.css").read_text(encoding="utf-8")
ROOT_BLOCK = CSS.split(":root{", 1)[1].split("}", 1)[0]


def _tok(name):
    return re.search(r"--" + name + r":\s*([^;]+);", ROOT_BLOCK).group(1).strip()


def _px(value):
    m = re.fullmatch(r"([0-9.]+)px", value.strip())
    return float(m.group(1)) if m else None


def _lum(hexcol):
    ch = [int(hexcol[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in ch]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _ratio(a, b):
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _resolve(value):
    m = re.fullmatch(r"var\(--([a-z-]+)(?:,\s*([^)]+))?\)", value.strip())
    if not m:
        return _px(value)
    try:
        return _px(_tok(m.group(1)))
    except AttributeError:
        return _px(m.group(2)) if m.group(2) else None


def test_the_size_tokens_are_big_enough():
    assert _px(_tok("fs-small")) >= 12 and _px(_tok("tap")) >= 36


def test_no_text_in_the_style_sheet_is_below_12px():
    small = [(m.group(0)) for m in re.finditer(r"font-size:\s*([0-9.]+)px", CSS) if float(m.group(1)) < 12]
    assert small == []


def test_dim_text_has_contrast_on_every_card_background():
    dim = _tok("dim")
    for bg in ("bg", "card", "card2"):
        assert _ratio(dim, _tok(bg)) >= 4.5, bg


def test_an_edit_button_is_a_touch_target_and_advanced_rows_are_not_faded():
    rule = re.search(r"\.renbtn\{([^}]*)\}", CSS).group(1)
    for prop in ("min-width", "min-height"):
        assert _resolve(re.search(prop + r":\s*([^;]+)", rule).group(1)) >= 36, prop
    assert not re.search(r"\.row\.adv\s*\{[^}]*opacity", CSS)


def test_a_plugin_never_shrinks_an_edit_button_below_36px():
    files = list((ROOT / "plugins").rglob("ui.js")) + list((ROOT / "plugins").rglob("ui/*.js"))
    assert files
    for f in files:
        for sel, body in re.findall(r"([^{}]*renbtn[^{}]*)\{([^{}]*)\}", f.read_text(encoding="utf-8")):
            for m in re.finditer(r"min-(?:width|height):\s*([^;}]+)", body):
                assert (_resolve(m.group(1)) or 0) >= 36, (f.name, sel.strip(), m.group(0))


def test_the_map_draws_no_text_below_12px():
    for f in sorted((ROOT / "plugins" / "tools" / "map" / "ui").glob("*.js")):
        for m in re.finditer(r"font-size:\s*(?:max\()?([0-9.]+)px", f.read_text(encoding="utf-8")):
            assert float(m.group(1)) >= 12, (f.name, m.group(0))
    render = (ROOT / "plugins" / "tools" / "map" / "ui" / "01_render.js").read_text(encoding="utf-8")
    assert "max(12px,calc(12px" in render
