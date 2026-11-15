"""Rule builder: device grouping, search, the one-sentence preview and the dry run (no write, no command)."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from tools.webpage import page as _dashboard_page

PAGE = _dashboard_page()
ROOT = Path(__file__).resolve().parent.parent.parent


def _take(start: str) -> str:
    i = PAGE.index(start)
    depth, j = 0, PAGE.index("{", i)
    for k in range(j, len(PAGE)):
        depth += {"{": 1, "}": -1}.get(PAGE[k], 0)
        if depth == 0:
            return PAGE[i:k + 1] + ";\n"
    raise AssertionError(start)


DEVICES = [
    {"id": "m1", "name": "Motion", "room": "Bath", "cat": "sensor"},
    {"id": "l1", "name": "Light", "room": "Bath", "cat": "switch"},
    {"id": "l2", "name": "Ceiling", "room": "Salon", "cat": "switch"},
    {"id": "l3", "name": "Lamp", "room": "Salon", "cat": "switch"},
    {"id": "r1", "name": "Remote", "room": "Salon", "cat": "button"},
    {"id": "x1", "name": "Spare plug", "room": "", "cat": "switch"},
]


def _node():
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("no node")
    return node


def _run(body: str, funcs):
    code = "".join(_take(f) for f in funcs)
    r = subprocess.run([_node(), "-"], input=code + body, capture_output=True, text=True, timeout=40)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


class Grouping(unittest.TestCase):
    def test_group_and_search(self):
        r = _run("""
        const D = %s;
        const gs = rbGroupDevices(D, id => (D.find(d => d.id === id) || {}).room, d => d.cat);
        const q = s => D.filter(d => rbMatch(d.name, d.room, d.cat, s)).map(d => d.id);
        console.log(JSON.stringify({groups: gs.map(g => [g.room, g.type, g.items.map(d => d.id)]),
          total: gs.reduce((a, g) => a + g.items.length, 0),
          none: q(''), light: q('light'), room: q('salon'), two: q('salon switch'), miss: q('zzz'), caps: q('BATH')}));
        """ % json.dumps(DEVICES), ("function rbGroupDevices(", "function rbMatch("))
        self.assertEqual(r["groups"][0][:2], ["Bath", "sensor"])
        self.assertEqual(r["groups"][-1][0], "")          # devices without a room come last
        self.assertEqual(r["total"], len(DEVICES))        # nothing lost or doubled
        self.assertEqual([g for g in r["groups"] if g[0] == "Salon" and g[1] == "switch"][0][2], ["l2", "l3"])
        self.assertEqual(len(r["none"]), 6)
        self.assertEqual(r["light"], ["l1"])
        self.assertEqual(r["room"], ["l2", "l3", "r1"])
        self.assertEqual(r["two"], ["l2", "l3"])
        self.assertEqual(r["miss"], [])
        self.assertEqual(r["caps"], ["m1", "l1"])


class Sentence(unittest.TestCase):
    def test_text(self):
        r = _run(r"""
        const T = (k, ...a) => k.replace(/\{(\d)\}/g, (m, i) => a[+i]);
        console.log(JSON.stringify([
          rbSentence({type: 'sensor', src: 'Motion, Bath', event: 'motion on', tgt: 'Light', act: 'On'}, T),
          rbSentence({type: 'time', time: '07:00', tgt: 'Boiler', act: 'On'}, T),
          rbSentence({type: 'deviceon', src: 'Lamp', after: '5', tgt: 'Lamp'}, T),
          rbSentence({type: 'button', src: 'Remote', event: 'Button 1', tgt: '', act: ''}, T),
          rbSentence({type: 'time', time: '', tgt: 'Boiler', act: 'On'}, T),
          rbSentence({type: 'sensor', src: 'Motion, Bath', event: 'motion on', tgt: 'Light', act: 'On', endAct: 'Off', endDelay: ''}, T),
          rbSentence({type: 'sensor', src: 'Motion, Bath', event: 'motion on', tgt: 'Light', act: 'On', endAct: 'Off', endDelay: '5 min'}, T)]));
        """, ("function rbSentence(",))
        self.assertEqual(r[0], "When Motion, Bath (motion on) -> Light: On")
        self.assertEqual(r[1], "At 07:00 -> Boiler: On")
        self.assertEqual(r[2], "When Lamp is turned on -> turn it off after 5 s")
        self.assertEqual(r[3], "")      # no target yet: no sentence
        self.assertEqual(r[4], "")
        self.assertEqual(r[5], "When Motion, Bath (motion on) -> Light: On; when it ended -> Light: Off")
        self.assertEqual(r[6], "When Motion, Bath (motion on) -> Light: On; when it ended, after 5 min -> Light: Off")


class CheckFree(unittest.TestCase):
    def test_the_two_end_refusals(self):
        r = _run(r"""
        const i18n = k => k;
        let RULES = [{id: 'b|m1|presence|true', end: {gesture: 'false'}}, {id: 'b|m2|presence|false'}];
        const go = (...a) => { try { rbCheckFree(...a); return 'ok'; } catch(e){ return e.message; } };
        console.log(JSON.stringify([
          go('b|m1|presence|false', null),
          go('b|m1|presence|false', RULES[0]),
          go('b|m2|presence|true', null, 'false'),
          go('b|m2|presence|true', RULES[1], 'false'),
          go('b|m3|presence|true', null, 'false')]));
        """, ("function rbCheckFree(",))
        self.assertEqual(r[0], "this trigger is the end of another rule; edit or split that one")
        self.assertEqual(r[1], "ok")            # the edited rule itself
        self.assertEqual(r[2], "a rule for the end of this trigger already exists; merge or delete it first")
        self.assertEqual(r[3], "ok")
        self.assertEqual(r[4], "ok")


class DryRun(unittest.TestCase):
    PRE = r"""
    const calls = [];
    const api = async (u, o) => { calls.push([u, (o || {}).method || 'GET']); return {schedule: []}; };
    const RULES = []; const HomePlugins = {ruleAction: () => null, ruleTrigger: () => null, triggerOf: () => null};
    const i18n = (k) => k;
    const els = {};
    const mk = (id, v) => { els[id] = {id, value: v, textContent: '', style: {}}; };
    const document = {getElementById: id => els[id] || null, querySelectorAll: () => []};
    const rbReadConds = () => [], rbReadTimeWindow = () => null;
    const closeModal = () => calls.push(['closeModal']), renderTabs = () => {}, render = () => {}, rememberTab = () => {};
    let activeTab = ''; const isButtonLike = t => t === 'button';
    mk('rb-msg', ''); mk('rb-akind', 'device'); mk('rb-atgt', 'l1'); mk('rb-acode', '1'); mk('rb-aact', 'on');
    mk('rb-for', ''); mk('rb-retrig', 'restart');
    mk('rb-end-on', false); mk('rb-end-act', ''); mk('rb-end-delay', '0');
    """

    def _go(self, setup: str, dry: str):
        return _run(self.PRE + setup + "\n(async () => { await rbSave(null, %s);"
                    " console.log(JSON.stringify({calls, msg: els['rb-msg'].textContent})); })();" % dry,
                    ("function rbCheckFree(", "async function rbSave("))

    def test_button_dry_run_sends_nothing(self):
        setup = "mk('rb-ttype', 'button'); mk('rb-bdev', 'r1'); mk('rb-bgest', 'action|1_single');"
        r = self._go(setup, "true")
        self.assertEqual(r["calls"], [])
        self.assertIn("Nothing was saved or sent", r["msg"])

    def test_schedule_and_autooff_dry_run(self):
        r = self._go("mk('rb-ttype', 'time'); mk('rb-time', '07:00');", "true")
        self.assertEqual(r["calls"], [])
        r = self._go("mk('rb-ttype', 'deviceon'); mk('rb-odev', 'l1'); mk('rb-ocode', '1'); mk('rb-after', '5');", "true")
        self.assertEqual(r["calls"], [])

    def test_dry_run_still_reports_errors(self):
        r = self._go("mk('rb-ttype', 'time'); mk('rb-time', '7pm');", "true")
        self.assertEqual(r["calls"], [])
        self.assertIn("Error", r["msg"])

    def test_real_save_still_writes(self):
        setup = "mk('rb-ttype', 'button'); mk('rb-bdev', 'r1'); mk('rb-bgest', 'action|1_single');"
        r = self._go(setup, "false")
        puts = [c for c in r["calls"] if len(c) > 1 and c[1] == "PUT"]
        self.assertEqual([c[0] for c in puts], ["/api/bindings/r1/action/1_single"], r)


class Markup(unittest.TestCase):
    def test_settings_help_i18n(self):
        sett = (ROOT / "web/js/35-settings.js").read_text(encoding="utf-8")
        for i in ("st-rb-group", "st-rb-preview"):
            self.assertIn(f'id="{i}"', sett)
        help_js = (ROOT / "web/js/20-help.js").read_text(encoding="utf-8")
        for i in ("settings.rbgroup", "settings.rbpreview"):
            self.assertIn(i, help_js)
        rules = (ROOT / "web/js/60-rules.js").read_text(encoding="utf-8")
        self.assertIn("id=\"rb-check\"", rules)
        self.assertFalse(re.search(r"[^\x00-\x7f]", rules))
        i18n_js = (ROOT / "i18n.js").read_text(encoding="utf-8")
        for k in ("Check without running", "Rule sentence and check", "When {0} ({1}) -> {2}"):
            self.assertIn(f'"{k}":', i18n_js)


if __name__ == "__main__":
    unittest.main()
