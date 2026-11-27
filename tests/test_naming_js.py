"""The naming check (Settings -> All devices -> Names) and the table of fixed entity labels, run by node on the page's own
code with fixtures: two devices with one name, a name with another room's word, a code as a name; every known entity label
has a Russian text that is not the English one."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from tools.webpage import page as _dashboard_page

PAGE = _dashboard_page()
ROOT = Path(__file__).resolve().parent.parent


def _take(start: str) -> str:
    i = PAGE.index(start)
    depth, j = 0, PAGE.index("{", i)
    for k in range(j, len(PAGE)):
        depth += {"{": 1, "}": -1}.get(PAGE[k], 0)
        if depth == 0:
            return PAGE[i:k + 1] + ";\n"
    raise AssertionError(start)


CODE = re.search(r"const ST_CODE_NAME = [^\n]*\n", PAGE).group(0) + _take("function stNamingIssues(")
RUN = r"""
const devs = [
  {id: 'bath_dev', name: 'Датчик салон'}, // i18n
  {id: 'lamp_a', name: 'Лампа'}, {id: 'lamp_b', name: 'лампа '}, // i18n
  {id: 'ce9379fca707ff43', name: 'ce9379fca707ff43'},
  {id: 'esp_node', name: 'esp_node_1'},
  {id: 'tv', name: 'Samsung TV'},
  {id: 'ok', name: 'Свет салон'}, // i18n
  {id: 'yard_sw', name: 'Выключатель двор'}, {id: 'yard_x', name: 'Лампа двор'}, // i18n
  {id: 'who', name: 'Лампа', virtual: 'person'}, {id: 'yard_light', name: 'Фонарь'}]; // i18n
const rooms = {bath_dev: 'Ванная', lamp_a: 'Салон', lamp_b: 'Салон', // i18n
  ce9379fca707ff43: '', esp_node: '', tv: '', ok: 'Салон', yard_sw: 'Салон', yard_x: 'Салон', yard_light: 'Двор'}; // i18n
const roomOf = id => rooms[id] || '';
const before = JSON.stringify(devs);
const r = stNamingIssues(devs, roomOf, 'ru', id => id === 'yard_sw' ? 'Двор' : ''); // i18n
console.log(JSON.stringify({r, same: before === JSON.stringify(devs), en: stNamingIssues(devs, roomOf, 'en').filter(x => x.id === 'tv').length,
  he: stNamingIssues(devs, roomOf, 'he').filter(x => x.id === 'tv').length}));
"""


def _node(src: str) -> dict:
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("no node")
    r = subprocess.run([node, "-"], input=src, capture_output=True, text=True, timeout=40)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


class NamingCheck(unittest.TestCase):
    def test_finds_duplicates_cross_labels_and_codes_and_changes_nothing(self):
        o = _node(CODE + RUN)
        got = {(x["id"], x["why"]) for x in o["r"]}
        self.assertIn(("bath_dev", "room"), got)               # "salon" in a bathroom device
        self.assertIn(("lamp_a", "dup"), got)
        self.assertIn(("lamp_b", "dup"), got)
        self.assertIn(("ce9379fca707ff43", "code"), got)
        self.assertIn(("esp_node", "code"), got)
        self.assertNotIn(("tv", "code"), got)                    # English is a name, not a code (human 21.11)
        self.assertNotIn(("ok", "room"), got)                    # its own room's word
        self.assertNotIn(("yard_sw", "room"), got)               # a yard switch in the hall: it serves the yard
        self.assertIn(("yard_x", "room"), got)                   # the same word, nothing served: still listed
        self.assertFalse([x for x in o["r"] if x["id"] == "who"])  # virtual: left out
        self.assertTrue(o["same"])
        self.assertEqual((o["en"], o["he"]), (0, 0))             # English is not a fault on any screen

    def test_the_page_has_the_names_tab_and_a_rename_button(self):
        self.assertIn("{id: 'names', title: 'Names'}", PAGE)
        self.assertIn("renameDevice(found[", PAGE)


class Folding(unittest.TestCase):
    def test_only_radar_and_esphome_technical_entities_are_folded(self):
        m = re.search(r"const TECH_ENTITY = [^\n]*\nconst TECH_CODE = [^\n]*\nconst techEntity = [^\n]*\n", PAGE).group(0)
        o = _node(m + """
const t = s => techEntity(s);
console.log(JSON.stringify({
  eng: t({code: 'radar_engineering', label: 'Engineering Mode'}), bt: t({code: 'bluetooth', label: 'Bluetooth'}),
  thr: t({code: 'radar_move_threshold', label: 'g3 move threshold'}), en: t({code: 'radar_move_energy', label: 'x'}),
  plug: t({code: 'energy', label: 'Energy'}), power: t({code: 'power', label: 'Power'}),
  gate: t({code: 'garage_gate', label: 'Garage gate'}), thermo: t({code: 'threshold', label: 'Threshold'})}));""")
        o2 = _node(m + """
console.log(JSON.stringify({src: techEntity({code: 'x1', label: 'Bluetooth ru', label_src: 'Bluetooth'}),
  plain: techEntity({code: 'x1', label: 'Bluetooth ru', label_src: 'Lamp'})}));""")
        self.assertTrue(o2["src"])                               # the label before translation is the one checked
        self.assertFalse(o2["plain"])
        for k in ("eng", "bt", "thr", "en"):
            self.assertTrue(o[k], k)
        for k in ("plug", "power", "gate", "thermo"):
            self.assertFalse(o[k], k)                            # an everyday reading stays in the main section


class EntityLabels(unittest.TestCase):
    def test_every_known_label_has_its_own_russian_and_hebrew_text(self):
        src = (ROOT / "i18n.js").read_text()
        body = _take_from(src, "const ENTITY_LABELS = {")
        o = _node("const ENTITY_LABELS = " + body + "console.log(JSON.stringify(ENTITY_LABELS));")
        self.assertGreater(len(o), 20)
        for key, (en, ru, he) in o.items():
            self.assertTrue(re.search("[а-яё]", ru, re.I), key)    # i18n: Russian letters, not the English text
            self.assertTrue(re.search("[\u05d0-\u05ea]", he), key)  # Hebrew letters
            self.assertNotEqual(en, ru, key)
        for must in ("engineering mode", "bluetooth", "state", "response time"):
            self.assertIn(must, o)

    def test_label_lookup_uses_the_table_and_leaves_unknown_names(self):
        src = (ROOT / "i18n.js").read_text()
        fn = re.search(r"function i18nLabel\(.*?\n}\n", src, re.S).group(0)
        tbl = _take_from(src, "const ENTITY_LABELS = {")
        code = "const I18N = {ru: {}}; let LANG = 'ru'; const ENTITY_LABELS = " + tbl + fn
        out = _node(code + "const a = i18nLabel('Engineering Mode'), b = i18nLabel('Zzz Unknown');"
                    "LANG = 'en'; console.log(JSON.stringify({a, b, c: i18nLabel('state')}));")
        self.assertEqual(out["a"], "Инженерный режим")  # i18n
        self.assertEqual(out["b"], "Zzz Unknown")
        self.assertEqual(out["c"], "State")


def _take_from(src: str, start: str) -> str:
    """From `start` on: the braces' content to the closing brace, with the text after `start`'s own opening brace kept."""
    i = src.index(start)
    j = src.index("{", i + (len(start) - 1 if start.endswith("{") else 0))
    depth = 0
    for k in range(j, len(src)):
        depth += {"{": 1, "}": -1}.get(src[k], 0)
        if depth == 0:
            return src[j:k + 1] + (";\n" if start.startswith("const") else "")
    raise AssertionError(start)


class NamesRowsOpenTheCard(unittest.TestCase):
    def test_a_name_in_the_names_tab_opens_the_device_card(self):
        src = (ROOT / "web/js/35-settings.js").read_text(encoding="utf-8")
        body = src[src.index("function stNames("):src.index("function stForgotten(")]
        self.assertIn('data-open="${escapeHtml(f.id)}"', body)
        self.assertIn("openModal(n.dataset.open)", body)
