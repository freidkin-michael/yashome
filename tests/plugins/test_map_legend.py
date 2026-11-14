"""The map's numbered-badge legend and hint and the zoom detail rule: the helpers of ui/00_base.js run by node on stubs."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

MAP = Path(__file__).parent.parent.parent / "plugins" / "tools" / "map"
SRC = (MAP / "ui" / "00_base.js").read_text(encoding="utf-8")
NODE = shutil.which("node")


def _grab(name: str) -> str:
    m = re.search(r"^  const " + name + r" = .*?;\n(?=  (?://|const|let))", SRC, re.M | re.S)
    assert m, name
    return m.group(0)


def _run(body: str):
    code = ("const esc = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;'); const i18n = s => s;"
            "let NAMES = {}; const showName = s => NAMES[s] || s;\n"
            + "".join(_grab(n) for n in ("detailLevel", "clusterLegend", "clusterHint")) + body)
    r = subprocess.run([NODE, "-"], input=code, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.skipif(NODE is None, reason="no node")
def test_zoom_detail_rule_follows_icon_size_and_the_setting():
    r = _run("console.log(JSON.stringify([detailLevel(20, true), detailLevel(28, true), detailLevel(44, undefined), detailLevel(14, false), detailLevel(14, true)]));")
    assert r == ["icons", "full", "full", "full", "icons"]       # small icons keep names off; the setting off draws them always


@pytest.mark.skipif(NODE is None, reason="no node")
def test_cluster_legend_row_and_hint_markup():
    r = _run("console.log(JSON.stringify([clusterLegend(), clusterHint(2), clusterHint(0)]));")
    assert 'data-legend="cluster"' in r[0] and ">3</b>" in r[0] and "tap to zoom in" in r[0]
    assert r[1] == "Blue numbers are groups of devices: tap one to zoom in." and r[2] == ""        # no badge on the map: no caption


def test_switching_a_map_setting_runs_the_layout_pass():
    reg = (MAP / "ui" / "13_register.js").read_text(encoding="utf-8")
    bar = (MAP / "ui" / "12_toolbar.js").read_text(encoding="utf-8")
    assert "relayout = () => { if(box.isConnected) place(); }" in bar        # place() sets the big class and the caption
    assert "if(relayout) relayout();" in reg


def test_the_badge_texts_have_russian_and_the_settings_a_help_entry():
    ru = json.loads((MAP / "i18n.json").read_text(encoding="utf-8"))["ru"]
    reg = (MAP / "ui" / "13_register.js").read_text(encoding="utf-8")
    for en in ("Explain the numbered badges", "Names and values only when zoomed in",
               "a group of devices close together: tap to zoom in and open it", "Blue numbers are groups of devices: tap one to zoom in."):
        assert ru.get(en), en
    for sel in ("#map-cluster-hint", "#map-zoom-detail"):
        assert f"sel: '{sel}'" in reg and sel[1:] in reg
