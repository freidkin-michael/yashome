"""The canvas and the panel view draw with the content fit plan: their constants agree with the server and the engine,
and the new browser code stays readable by the Android 9 WebView. Pure: the files only."""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PANELS = HERE.parents[1] / "plugins" / "devices" / "panels"
sys.path.insert(0, str(PANELS / "firmware"))
import fit_engine as fit  # noqa: E402

STATIC = PANELS / "static"
BUILDER = (STATIC / "builder.html").read_text(encoding="utf-8")
VIEW = (STATIC / "view.html").read_text(encoding="utf-8")
WIDGETS = (STATIC / "widgets.js").read_text(encoding="utf-8")


def _server_batch() -> int:
    src = (PANELS / "parts" / "02_layouts.py").read_text(encoding="utf-8")
    return int(re.search(r"^FIT_BATCH = (\d+)", src, re.M).group(1))


def test_batch_equals_the_server():
    assert int(re.search(r"const FIT_BATCH = (\d+);", BUILDER).group(1)) == _server_batch()


def test_icons_equal_the_engine():
    block = WIDGETS[WIDGETS.index("const TILE_ICONS = {"):]
    block = block[:block.index("};")]
    assert sorted(re.findall(r'^\s*"(\w+)":', block, re.M)) == sorted(fit.TILE_ICONS)
    esp = re.search(r"const ESP_ICON_TYPES = \[([^\]]*)\]", BUILDER).group(1)
    assert sorted(re.findall(r"'(\w+)'", esp)) == sorted(fit.ICON_TYPES)


def test_border_equals_the_css():
    css = re.search(r"^\s*\.w \{ position:absolute;[^}]*\}", BUILDER, re.M).group(0)
    px = int(re.search(r"border:(\d+)px solid", css).group(1))
    assert int(re.search(r"const W_BORDER = (\d+);", BUILDER).group(1)) == px


def _between(src, start, end):
    i = src.index(start)
    return src[i:src.index(end, i)]


def test_new_code_has_no_optional_chaining():
    parts = [_between(WIDGETS, "function fitPre(p)", "window.PW = "),
             _between(VIEW, "const p = FITS[w.id] || null;", "if (w.type === 'voice') { el.classList.add('tap')"),
             _between(VIEW, "function fitValue(w, p)", "function fitLabels("),
             _between(BUILDER, "const FIT_BATCH = 200;", "function fontPx(w)")]
    for s in parts:
        assert "?." not in s and "??" not in s, s[:80]
        assert s.isascii()


def test_pw_exports_the_fit_helpers():
    exp = _between(WIDGETS, "window.PW = {", "};")
    for k in ("fitApply", "fitPre", "fitJoin", "fitText", "fitRebreak"):
        assert re.search(r"\b%s\b" % k, exp), k


def test_toggle_texts_have_russian():
    ru = json.loads((PANELS / "i18n.json").read_text(encoding="utf-8"))["ru"]
    for key in ("Fit content to widgets", "Text, value and icon fill each widget of this panel; off: it looks as before"):
        assert ru.get(key) and key in BUILDER, key
    assert 'id="fitBox"' in _between(BUILDER, '<div id="canvasBar">', '<div id="pageTabs"')
