"""The "sensor triggered" picker of an automation lists sensors only (the page's own function, run by node, on fixtures),
and the Thread plug-in says Thread for a Thread node, shows its presence and no longer lists links."""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.webpage import page as _dashboard_page  # noqa: E402

NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="no node")
def test_the_sensor_picker_lists_sensors_only():
    funcs = re.search(r"^const NOT_SENSORS = .*?^function isSensorSource\(.*?^}", _dashboard_page(), re.S | re.M).group(0)
    cases = [   # category, virtual, codes -> listed
        ("sensor", False, ["temperature"], True),
        ("sensor", False, ["presence", "distance"], True),
        ("switch", False, ["presence", "state_l1"], True),      # a presence node that also has switches
        ("switch", False, ["power", "energy"], False),          # a plain plug or light
        ("light", False, ["temperature"], False),
        ("lock", False, ["battery"], False),
        ("climate", False, ["temperature"], False),
        ("tv", False, ["power"], False),
        ("sensor", True, ["home"], False),                      # a person of the family
    ]
    js = funcs + "\nconst cs = %s;\nconsole.log(JSON.stringify(cs.map(([cat, v, codes]) => isSensorSource({category: cat, virtual: v}, codes.map(code => ({code}))))));" % json.dumps(cases)
    out = json.loads(subprocess.run([NODE, "-"], input=js, capture_output=True, text=True, check=True).stdout)
    assert out == [c[3] for c in cases]


@pytest.mark.skipif(NODE is None, reason="no node")
def test_a_presence_node_with_switches_is_a_presence_sensor_and_the_card_says_how_it_talks():
    page = _dashboard_page()
    funcs = "\n".join(re.search(r, page, re.S | re.M).group(0)
                      for r in (r"^const GUESS_KINDS = .*?^function deviceKind\(.*?^}", r"^function deviceVia\(.*?^}"))
    stub = ("const i18n = (k, ...a) => k.replace(/\\{(\\d)\\}/g, (_, i) => a[i]); const catLabel = c => c || 'device';"
            "const HomePlugins = {viaOf: d => d.thread ? 'Thread' : '', kindOf: () => ''};\n")
    ctl = lambda *c: [{"code": x, "kind": "switch" if x.startswith("state") else "sensor"} for x in c]   # noqa: E731
    devs = [{"controls": ctl("presence", "state_l1", "state_l2"), "transport": "mqtt", "thread": True},
            {"controls": ctl("state_l1", "state_l2"), "transport": "z2m"}]
    js = stub + funcs + f"\nconsole.log(JSON.stringify({json.dumps(devs)}.map(d => [deviceKind(d), deviceVia(d)])));"
    out = json.loads(subprocess.run([NODE, "-"], input=js, capture_output=True, text=True, check=True).stdout)
    assert out == [["Presence sensor", "Thread"], ["Wall switch with 2 channels", "Zigbee"]]
    assert "[deviceKind(d), deviceVia(d)]" in page            # the card's header shows both


@pytest.mark.skipif(NODE is None, reason="no node")
def test_thread_shows_for_an_unlisted_node_from_its_own_card():
    ui = (ROOT / "plugins/transports/thread/ui.js").read_text()
    fn = re.search(r"deviceVia: \[(d => .*?)\],\s*//", ui).group(1)
    js = "const byDev = {listed: {}};\nconst f = %s;\nconsole.log(JSON.stringify(%s.map(d => f(d))));" % (
        fn, json.dumps([{"id": "listed"}, {"id": "x", "via": "thread"}, {"id": "y", "model": "esp32h2"},
                        {"id": "z", "model": "esp32c3", "transport": "mqtt"}]))
    out = json.loads(subprocess.run([NODE, "-"], input=js, capture_output=True, text=True, check=True).stdout)
    assert out == ["Thread", "Thread", "Thread", ""]
    assert "d.transport === 'thread'" not in ui


def test_the_thread_card_has_presence_and_no_links_and_says_thread():
    ui = (ROOT / "plugins/transports/thread/ui.js").read_text()
    assert "nodeLinks" not in ui and "links: {0}" not in ui
    assert "presenceText" in ui and "deviceVia: [d => byDev[d.id]" in ui
    tr = json.loads((ROOT / "plugins/transports/thread/i18n.json").read_text())
    ru = next(v for v in tr.values() if isinstance(v, dict) and "presence: {0}" in v)
    assert ru["presence: {0}"] and "links: {0}" not in ru


def test_the_map_card_opens_the_device_and_show_on_the_map_finds_a_merged_icon():
    sheets = (ROOT / "plugins/tools/map/ui/11_sheets.js").read_text()
    assert 'data-s="card"' in sheets and "Home.openDevice(cardId)" in sheets
    plan = (ROOT / "plugins/tools/map/ui/02_plan.js").read_text()
    assert "c.members || []).includes(id)" in plan
