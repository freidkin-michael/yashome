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
    if start.startswith(("const ", "let ")):                        # a one-line definition
        return PAGE[i:PAGE.index("\n", i)] + "\n"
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


class Quiet(unittest.TestCase):
    PRE = DryRun.PRE + "\nconst rbEndOn = () => false;\n"

    def _ok(self, setup: str, rules: str = "[]"):
        pre = self.PRE.replace("const RULES = [];", "const RULES = %s;" % rules)
        r = _run(pre + "els['rb-msg'].textContent = 'before';" + setup + "\n(async () => { const ok = await rbSave(null, 'quiet');"
                 " console.log(JSON.stringify({ok, calls, msg: els['rb-msg'].textContent})); })();",
                 ("function rbCheckFree(", "async function rbSave("))
        self.assertEqual(r["calls"], [])                      # nothing is sent
        self.assertEqual(r["msg"], "before")                  # nothing is shown
        return r["ok"]

    def test_quiet_check_answers_true_for_every_valid_trigger_type(self):
        self.assertTrue(self._ok("mk('rb-ttype', 'button'); mk('rb-bdev', 'r1'); mk('rb-bgest', 'action|1_single');"))
        self.assertTrue(self._ok("mk('rb-ttype', 'time'); mk('rb-time', '07:00'); document.querySelectorAll = () => [{dataset: {d: '0'}}];"))
        self.assertTrue(self._ok("mk('rb-ttype', 'deviceon'); mk('rb-odev', 'l1'); mk('rb-ocode', '1'); mk('rb-after', '5');"))
        self.assertTrue(self._ok("mk('rb-ttype', 'sensor'); mk('rb-sdev', 'm1'); mk('rb-scode', 'presence'); mk('rb-sedge', 'true');"))

    def test_quiet_check_answers_false_for_every_refusal(self):
        self.assertFalse(self._ok("mk('rb-ttype', 'button'); mk('rb-bdev', 'r1'); mk('rb-bgest', '');"))
        self.assertFalse(self._ok("mk('rb-ttype', 'button'); mk('rb-bdev', 'r1'); mk('rb-bgest', 'action|1_single'); els['rb-atgt'].value = '';"))
        self.assertFalse(self._ok("mk('rb-ttype', 'time'); mk('rb-time', '7pm');"))
        self.assertFalse(self._ok("mk('rb-ttype', 'time'); mk('rb-time', '');"))
        self.assertFalse(self._ok("mk('rb-ttype', 'deviceon'); mk('rb-odev', 'l1'); mk('rb-ocode', '1'); mk('rb-after', '0');"))
        self.assertFalse(self._ok("mk('rb-ttype', 'sensor'); mk('rb-sdev', 'm1'); mk('rb-scode', 'p'); mk('rb-sedge', 'below'); mk('rb-sthr', '');"))
        self.assertFalse(self._ok("mk('rb-ttype', 'button'); mk('rb-bdev', 'r1'); mk('rb-bgest', 'action|1_single');",
                                  "[{id: 'b|r1|action|1_single'}]"))     # a rule of that trigger exists: the clash
        self.assertFalse(self._ok("mk('rb-ttype', 'nothing');"))


class FormKey(unittest.TestCase):
    def test_the_key_follows_values_checkboxes_and_days_and_reverts(self):
        r = _run(r"""
        const asked = [];
        let vals = [{value: 'a'}, {type: 'checkbox', checked: false, value: 'on'}], days = [{classList: {contains: () => false}}];
        const document = {querySelectorAll: s => { asked.push(s); return s.includes('input') ? vals : days; }};
        const k0 = rbFormKey();
        vals[0].value = 'b'; const k1 = rbFormKey(); vals[0].value = 'a';
        vals[1].checked = true; const k2 = rbFormKey(); vals[1].checked = false;
        days[0] = {classList: {contains: () => true}}; const k3 = rbFormKey(); days[0] = {classList: {contains: () => false}};
        vals.push({value: 'row'}); const k4 = rbFormKey(); vals.pop();
        console.log(JSON.stringify({k: [k1, k2, k3, k4].map(k => k !== k0), back: rbFormKey() === k0, asked: asked.slice(0, 2)}));
        """, ("function rbFormKey(",))
        self.assertEqual(r["k"], [True] * 4)
        self.assertTrue(r["back"])
        self.assertIn(":not(.rb-find)", r["asked"][0])
        self.assertIn(".rb-days .rb-day", r["asked"][1])


class ApplySync(unittest.TestCase):
    """The window's Apply (modalSync) as the rule editor uses it: read is the form key, ready the quiet check of a new rule."""
    PRE = r"""
    let openModalId = '__rule_builder__', RB_LOCK = false, RB_EDIT = null;
    const btn = {disabled: true}; let key = 'k0', verdict = Promise.resolve(true);
    const document = {querySelector: s => s === '#md .applybtn' ? btn : null};
    const frameDialog = () => {}, tick = () => new Promise(r => setTimeout(r, 5));
    const form = fresh => modalForm({read: () => key, fresh, ready: () => !RB_LOCK && (!!RB_EDIT || verdict), save: async () => {}});
    """
    FUNCS = ("let _mForm", "function modalForm(", "const modalFormOf", "function modalSync(")

    def _go(self, js):
        return _run(self.PRE + "(async () => {" + js + "})();", self.FUNCS)

    def test_an_edit_is_on_only_while_the_form_differs(self):
        r = self._go("""
        RB_EDIT = {id: 'x'}; const f = form(false); await tick();
        const out = [btn.disabled];
        key = 'k1'; modalSync(); await tick(); out.push(btn.disabled);
        key = 'k0'; modalSync(); await tick(); out.push(btn.disabled);
        key = 'k1'; RB_LOCK = true; modalSync(); await tick(); out.push(btn.disabled);
        RB_LOCK = false; btn.disabled = false; f.busy = true; modalSync(); await tick(); out.push(btn.disabled);
        console.log(JSON.stringify(out));
        """)
        self.assertEqual(r, [True, False, True, True, True])

    def test_a_new_rule_follows_the_quiet_check_and_drops_a_stale_answer(self):
        r = self._go("""
        const out = [];
        form(true); await tick(); out.push(btn.disabled);
        verdict = Promise.resolve(false); modalSync(); await tick(); out.push(btn.disabled);
        let late; verdict = new Promise(f => { late = f; }); modalSync();
        verdict = Promise.resolve(false); modalSync(); await tick();
        late(true); await tick(); out.push(btn.disabled);                       // the older answer arrives last
        btn.disabled = true; verdict = Promise.resolve(true); openModalId = null; modalSync(); await tick(); out.push(btn.disabled);
        console.log(JSON.stringify(out));
        """)
        self.assertEqual(r, [False, True, True, True])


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
        self.assertIn("modalForm({read: rbFormKey", rules)            # Apply and Exit of the window frame, none of its own
        self.assertNotIn("rb-save", rules)
        self.assertNotIn("rb-accept", rules)
        self.assertFalse(re.search(r"[^\x00-\x7f]", rules))
        self.assertIn("'window.apply'", help_js)
        i18n_js0 = (ROOT / "i18n.js").read_text(encoding="utf-8")
        for k in ("Automation editor", "Every window that edits something has Apply at the top: it saves the changes and the window stays open. Active only when "
                  "something differs from what is saved; a new item: once it is complete. A refused save says why and keeps the changes."):
            self.assertIn(f'"{k}":', i18n_js0)
            self.assertIn(k, help_js)
        css = (ROOT / "web/app.css").read_text(encoding="utf-8")
        heads = re.findall(r"([^{}]*\.mbtns[^{}]*)\{([^}]*)\}", css)
        self.assertGreaterEqual(len(heads), 4)
        for _sel, body in heads:                       # no colour of its own: the theme decides
            self.assertFalse(re.search(r"#[0-9a-fA-F]{3,8}\b|rgb\(|hsl\(", body), body)
        i18n_js = (ROOT / "i18n.js").read_text(encoding="utf-8")
        for k in ("Check without running", "Rule sentence and check", "When {0} ({1}) -> {2}"):
            self.assertIn(f'"{k}":', i18n_js)


if __name__ == "__main__":
    unittest.main()
