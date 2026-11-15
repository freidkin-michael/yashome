"""Automations edited from a device: the rows, the shared editor, the refresh, the setting (node over the page functions, fixtures only)."""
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


def _run(body: str, funcs):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("no node")
    code = "".join(_take(f) for f in funcs)
    r = subprocess.run([node, "-"], input=PRE + code + body, capture_output=True, text=True, timeout=40)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


# stubs of the page: a fake box that keeps its html and hands out rows and buttons by class
PRE = r"""
const store = {};
const localStorage = {getItem: k => (k in store ? store[k] : null)};
const i18n = (k, ...a) => k.replace(/\{(\d)\}/g, (m, i) => a[+i]);
const escapeHtml = s => String(s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
const icon = n => '[' + n + ']';
const iconBtn = (n, t, a) => '<button class="' + ((a && a.class) || '') + '" title="' + escapeHtml(t) + '">' + n + '</button>';
const showName = s => s, ROLE_LABELS = {trigger: 'trigger', action: 'action', condition: 'condition'};
const gestureLabel = g => 'Button ' + parseInt(g, 10);
const ruleTitle = r => r.title;
let locked = false; const viewLocked = () => locked;
const DEV = {
  r1: {id: 'r1', name: 'Pult', category: 'button', ctl: {trig_txt: [{code: 'action', values: ['1_single', '2_single', '3_single', '1_double']}]}},
  m1: {id: 'm1', name: 'Motion', category: 'sensor', ctl: {trig_txt: []}},
  l1: {id: 'l1', name: 'Lamp', category: 'switch', ctl: {trig_txt: []}},
  x1: {id: 'x1', name: 'Odd', category: 'misc', ctl: {trig_txt: []}},
};
const BY_ID = DEV;
const controlsOf = d => d.ctl;
let plugTrig = {};
const triggerOf = id => plugTrig[id] || null;
const buttonSources = () => Object.values(DEV).filter(d => d.ctl.trig_txt.length);
const sensorSources = () => [DEV.m1];
const switchTargetsList = () => [DEV.l1];
const rule = (id, title, roles, when, extra) => Object.assign({id, title, roles, enabled: true, when: [when]}, extra || {});
const RULES_R1 = [
  rule('b|r1|action|3_single', 'Pult: Lamp on', ['trigger'], {device: 'r1', device_name: 'Pult', code: 'action', gesture: '3_single'}),
  rule('b|r1|action|1_single', 'Pult: lamp off', ['trigger'], {device: 'r1', device_name: 'Pult', code: 'action', gesture: '1_single'}),
  rule('c|x|y', 'When Z, if Pult is home -> Lamp', ['condition'], {device: 'z', code: 'c', gesture: 'on'}),
];
const RULES_M1 = [
  rule('s|m1|presence|true', 'Motion: Lamp on; when it ended -> off', ['trigger'], {device: 'm1', device_name: 'Motion', code: 'presence', gesture: 'true'}, {end: {gesture: 'false'}}),
];
const RULES_L1 = [
  rule('a|l1', 'Pult: Button 1 -> Lamp', ['action'], {device: 'r1', device_name: 'Pult', code: 'action', gesture: '1_single'}),
];
"""

FUNCS = ("const devGestureNo", "const devSingle", "function devRuleRows(", "function devRulePreset(")


class Rows(unittest.TestCase):
    def test_a_remote_gets_one_row_per_single_press_in_order(self):
        r = _run("""
        const rows = devRuleRows(RULES_R1, 'r1', DEV.r1);
        console.log(JSON.stringify(rows.map(x => [x.text, x.roles, !!x.slot, x.slot ? x.slot.gesture : null])));
        """, FUNCS)
        self.assertEqual([x[0] for x in r], [
            "Lamp off",                       # Button 1, the device's own name stripped
            "Button 2: nothing yet",          # a press no rule uses
            "Lamp on",                        # Button 3
            "When Z, if Pult is home -> Lamp",
        ])
        self.assertEqual(r[1][2:], [True, "2_single"])                 # the empty row carries its slot
        self.assertFalse(any(x[3] == "1_double" for x in r))           # a double press gets no row
        self.assertEqual(r[3][1], ["condition"])                        # a condition-only rule comes last

    def test_a_sensor_rule_with_an_end_keeps_both_edges_in_its_sentence(self):
        r = _run("console.log(JSON.stringify(devRuleRows(RULES_M1, 'm1', DEV.m1).map(x => x.text)));", FUNCS)
        self.assertEqual(r, ["Lamp on; when it ended -> off"])         # the device's own name stripped, the end kept

    def test_a_lamp_lists_its_target_rules_and_no_slots(self):
        r = _run("console.log(JSON.stringify(devRuleRows(RULES_L1, 'l1', DEV.l1).map(x => [x.text, x.roles, !!x.slot])));", FUNCS)
        self.assertEqual(r, [["Pult: Button 1 -> Lamp", ["action"], False]])

    def test_no_device_given_no_slot_rows(self):
        r = _run("console.log(JSON.stringify(devRuleRows([], 'r1', null).length));", FUNCS)
        self.assertEqual(r, 0)


class Presets(unittest.TestCase):
    def test_what_the_editor_starts_with(self):
        r = _run("""
        plugTrig = {x1: {type: 'nfc'}};
        console.log(JSON.stringify([
          devRulePreset('r1', null, RULES_R1),
          devRulePreset('r1', {code: 'action', gesture: '2_single'}, RULES_R1),
          devRulePreset('r1', null, []),
          devRulePreset('l1', null, []),
          devRulePreset('m1', null, []),
          devRulePreset('x1', null, []),
          (plugTrig = {}, devRulePreset('x1', null, [])),
          devRulePreset('nobody', null, [])]));
        """, FUNCS)
        self.assertEqual(r[0]["gesture"], "2_single")                  # the first single press no rule uses
        self.assertEqual(r[1], {"type": "button", "as": "trigger", "device": "r1", "code": "action", "gesture": "2_single"})
        self.assertEqual(r[2]["gesture"], "1_single")                  # all free: the first
        self.assertEqual(r[3], {"type": "button", "as": "target", "device": "l1"})
        self.assertEqual(r[4], {"type": "sensor", "as": "trigger", "device": "m1"})
        self.assertEqual(r[5], {"trigger": "nfc", "device": "x1"})     # a plug-in trigger device
        self.assertIsNone(r[6])                                        # neither: no "+"
        self.assertIsNone(r[7])


# a fake box: html in, rows and buttons out by class
BOX = r"""
function mkBox(){
  const b = {isConnected: true, _h: '', textContent: ''};
  Object.defineProperty(b, 'innerHTML', {get(){ return b._h; }, set(v){ b._h = v; }});
  const node = (seg, sel) => seg.includes(sel.replace('.', '')) ? (node.cache[seg + sel] = node.cache[seg + sel] || {}) : null;
  node.cache = {};
  b.nodes = {};
  b.querySelectorAll = sel => {
    if(sel !== '.devrule') return [];
    return b._h.split('<div class="devrule" ').slice(1).map(seg => {
      const i = seg.match(/data-i="(\d+)"/)[1];
      return b.nodes['row' + i + b._h.length] = b.nodes['row' + i + b._h.length] || {dataset: {i},
        querySelector: s => { const k = 'row' + i + s; return seg.includes(s.slice(1)) ? (b.nodes[k] = b.nodes[k] || {}) : null; }};
    });
  };
  b.querySelector = s => b._h.includes(s.slice(1)) ? (b.nodes[s] = b.nodes[s] || {}) : null;
  return b;
}
const lastRow = (b, i, s) => b.querySelectorAll('.devrule').find(r => r.dataset.i == i).querySelector(s);
"""

BLOCK = FUNCS + ("const devRulesEditOn", "function devRulesHtml(", "async function rulesChanged(",
                 "const runRuleNow", "async function deviceRulesBlock(")

BPRE = BOX + r"""
const calls = [], built = [];
let RULES = [], activeTab = 'auto', openModalId = null;
const RULE_WATCH = new Set(), RULE_FILTER = {device: ''};
const rulesRedraw = () => { calls.push('redraw'); RULE_WATCH.forEach(f => f()); };
const renderTabs = () => calls.push('tabs');
const render = () => {}, rememberTab = () => {}, closeModal = () => {};
let SERVER = {};
const api = async (u, o) => { calls.push((o && o.method || 'GET') + ' ' + u); if(u === '/api/rules') return [{id: 'fresh'}]; return SERVER[u] || []; };
const openRuleBuilder = (rule, preset, opts) => built.push({rule, preset, opts});
const alert = m => calls.push('alert: ' + m);
const sleep = ms => new Promise(r => setTimeout(r, ms));
"""


class Block(unittest.TestCase):
    def _go(self, js, pre=""):
        return _run(BPRE + pre + "(async () => {" + js + "})();", BLOCK)

    def test_edit_opens_the_shared_editor_with_that_rule(self):
        r = self._go("""
        SERVER['/api/devices/r1/rules'] = RULES_R1;
        const b = mkBox(), back = () => {};
        await deviceRulesBlock(b, 'r1', {back});
        lastRow(b, 2, '.devrule-edit').onclick();      // row 2 = Button 3 (rows: B1, slot B2, B3, ...)
        await sleep(5);
        const m = mkBox();
        await deviceRulesBlock(m, 'r1', {compact: true});
        lastRow(m, 0, '.devrule-edit').onclick(); await sleep(5);
        console.log(JSON.stringify({built, hasBack: [typeof built[0].opts.back, typeof built[1].opts.back]}));
        """)
        self.assertEqual(r["built"][0]["rule"]["id"], "b|r1|action|3_single")      # the exact rule of the row
        self.assertTrue(r["built"][0]["opts"]["fromDevice"])
        self.assertIsNone(r["built"][0]["preset"])
        self.assertEqual(r["hasBack"], ["function", "undefined"])                   # the card returns, the map does not
        self.assertEqual(r["built"][1]["rule"]["id"], "b|r1|action|1_single")

    def test_plus_prefills_the_device(self):
        r = self._go("""
        SERVER['/api/devices/r1/rules'] = RULES_R1; SERVER['/api/devices/l1/rules'] = []; SERVER['/api/devices/x1/rules'] = [];
        const b = mkBox(); await deviceRulesBlock(b, 'r1', {});
        lastRow(b, 1, '.devrule-add').onclick(); await sleep(5);       // the slot row of Button 2
        b.querySelector('.devrule-new').onclick(); await sleep(5);
        const l = mkBox(); await deviceRulesBlock(l, 'l1', {});
        l.querySelector('.devrule-new').onclick(); await sleep(5);
        const x = mkBox(); await deviceRulesBlock(x, 'x1', {});
        console.log(JSON.stringify({built, noPlus: !x.querySelector('.devrule-new')}));
        """)
        b = r["built"]
        self.assertEqual((b[0]["preset"]["code"], b[0]["preset"]["gesture"]), ("action", "2_single"))
        self.assertEqual(b[1]["preset"]["gesture"], "2_single")
        self.assertIsNone(b[0]["rule"])
        self.assertEqual(b[2]["preset"], {"type": "button", "as": "target", "device": "l1"})
        self.assertTrue(r["noPlus"])

    def test_empty_state_has_the_plus(self):
        r = self._go("""
        SERVER['/api/devices/l1/rules'] = [];
        const b = mkBox(); await deviceRulesBlock(b, 'l1', {});
        console.log(JSON.stringify({h: b.innerHTML, plus: !!b.querySelector('.devrule-new')}));
        """)
        self.assertIn("No automations with this device yet.", r["h"])
        self.assertTrue(r["plus"])

    def test_the_setting_off_or_view_only_leaves_rows_run_and_toggle(self):
        r = self._go("""
        SERVER['/api/devices/r1/rules'] = RULES_R1;
        const out = [];
        for(const mode of ['off', 'locked']){
          store['dev.rules.edit'] = mode === 'off' ? '0' : '1'; locked = mode === 'locked';
          const b = mkBox(); await deviceRulesBlock(b, 'r1', {});
          out.push([b.innerHTML.includes('devrule-edit'), b.innerHTML.includes('devrule-add'), !!b.querySelector('.devrule-new'),
                    b.innerHTML.includes('devrule-run'), b.innerHTML.includes('devrule-on'), b.innerHTML.includes('nothing yet')]);
        }
        console.log(JSON.stringify(out));
        """)
        self.assertEqual(r, [[False, False, False, True, True, False]] * 2)

    def test_a_toggle_refreshes_every_list(self):
        r = self._go("""
        SERVER['/api/devices/r1/rules'] = RULES_R1;
        const b = mkBox(); await deviceRulesBlock(b, 'r1', {});
        calls.length = 0;
        lastRow(b, 0, '.devrule-on').onclick(); await sleep(10);
        console.log(JSON.stringify({calls, RULES}));
        """)
        self.assertEqual(r["calls"][:3], ["POST /api/rules/enable", "GET /api/rules", "tabs"])
        self.assertIn("redraw", r["calls"])
        self.assertEqual(r["RULES"], [{"id": "fresh"}])

    def test_a_pending_card_edit_is_saved_first_and_a_failure_stops_the_open(self):
        r = self._go("""
        SERVER['/api/devices/r1/rules'] = RULES_R1;
        const order = [];
        let ok = true;
        const b = mkBox(); await deviceRulesBlock(b, 'r1', {beforeEdit: async () => { order.push('save'); if(!ok) throw new Error('boom'); }});
        lastRow(b, 0, '.devrule-edit').onclick(); await sleep(5);
        ok = false;
        lastRow(b, 0, '.devrule-edit').onclick(); await sleep(5);
        console.log(JSON.stringify({order, opened: built.length, calls: calls.filter(c => c.startsWith('alert'))}));
        """)
        self.assertEqual(r["order"], ["save", "save"])
        self.assertEqual(r["opened"], 1)
        self.assertEqual(r["calls"], ["alert: Not saved: boom"])

    def test_a_watcher_of_a_dead_box_drops_itself_and_a_late_answer_is_ignored(self):
        r = self._go("""
        SERVER['/api/devices/r1/rules'] = RULES_R1;
        const b = mkBox(); await deviceRulesBlock(b, 'r1', {});
        const had = RULE_WATCH.size;
        b.isConnected = false; const h = b.innerHTML;
        rulesRedraw(); await sleep(5);
        const g = mkBox(); let gone = true;
        await deviceRulesBlock(g, 'r1', {gone: () => gone});
        console.log(JSON.stringify({had, left: RULE_WATCH.size - 1, same: b.innerHTML === h, lateEmpty: g.innerHTML === ''}));
        """)
        self.assertEqual(r["had"], 1)
        self.assertEqual(r["left"], 0 + 0)          # only the still-live watcher of the second box is left
        self.assertTrue(r["same"])
        self.assertTrue(r["lateEmpty"])


# the editor itself, stubbed around: reset of the origin flags and the save tail
EDITOR = ("let RB_FROM", "async function rulesChanged(", "function openRuleBuilder(", "async function rbSave(")

EPRE = r"""
const calls = [];
let RULES = [], activeTab = 'p:map', openModalId = null, _modalOnClose = null;
const RULE_WATCH = new Set();
const rulesRedraw = () => { calls.push('redraw'); RULE_WATCH.forEach(f => f()); };
const renderTabs = () => calls.push('tabs'), render = () => calls.push('render'), rememberTab = t => calls.push('remember ' + t);
const releaseModal = () => { const oc = _modalOnClose; _modalOnClose = null; if(oc) oc(); };
const closeModal = () => { openModalId = null; releaseModal(); };
const api = async (u, o) => { calls.push((o && o.method || 'GET') + ' ' + u); return u === '/api/rules' ? [{id: 'fresh'}] : {schedule: []}; };
const HomePlugins = {ruleAction: () => null, ruleTrigger: t => t === 'nfc' ? {type: 'nfc', code: 'card', label: 'Tag'} : null,
                     triggerOf: () => null, ruleTriggers: [], safe: f => f()};
const SRCS = [{id: 'tagA'}, {id: 'tagB'}];
const triggerSources = t => (t ? SRCS : []);
const isButtonLike = t => t === 'button';
const alert = () => {};
const seeds = {};
const rbTriggerFields = (t, r) => { seeds.t = [t, r]; }, rbActionFields = (t, r) => { seeds.a = [t, r]; };
const rbToggleCond = () => {}, rbRenderConds = () => {}, rbRenderTimeWindow = () => {}, rbEndInit = () => {}, rbAddCondRow = () => {};
const rbEnhance = () => {}, rbEndSync = () => {}, rbPreview = () => {}, rbPreviewOn = () => true, rbUnshowable = () => false;
const rbReadConds = () => [], rbReadTimeWindow = () => null;
const els = {};
const mk = (id, v) => { els[id] = {id, value: v, textContent: '', style: {}, classList: {add(){}}, dataset: {}}; };
const md = {innerHTML: '', addEventListener(){}};
const document = {getElementById: id => id === 'md' ? md : (els[id] || (els[id] = {id, value: '', style: {}, classList: {add(){}}, dataset: {}}))
                  , body: {style: {}}, querySelectorAll: () => []};
mk('rb-msg', ''); mk('rb-akind', 'device'); mk('rb-atgt', 'l1'); mk('rb-acode', '1'); mk('rb-aact', 'on');
mk('rb-for', ''); mk('rb-retrig', 'restart'); mk('rb-end-on', false); mk('rb-end-act', ''); mk('rb-end-delay', '0');
mk('rb-ttype', 'button'); mk('rb-bdev', 'r1'); mk('rb-bgest', 'action|1_single');
const sleep = ms => new Promise(r => setTimeout(r, ms));
"""


class Editor(unittest.TestCase):
    def _go(self, js):
        return _run(EPRE + "(async () => {" + js + "})();", EDITOR + ("function rbCheckFree(",))

    def test_every_open_resets_the_origin_and_a_device_preset_seeds_the_editor(self):
        r = self._go("""
        const back = () => {};
        openRuleBuilder(null, null, {fromDevice: true, back});
        const a = [RB_FROM, RB_BACK === back];
        openRuleBuilder(null);
        const b = [RB_FROM, RB_BACK];
        openRuleBuilder(null, {type: 'button', as: 'trigger', device: 'r1', code: 'action', gesture: '2_single'}, {fromDevice: true});
        const t1 = seeds.t, a1 = seeds.a;
        openRuleBuilder(null, {type: 'button', as: 'target', device: 'l1'});
        const t2 = seeds.t, a2 = seeds.a;
        openRuleBuilder(null, {type: 'sensor', as: 'trigger', device: 'm1'});
        const t3 = seeds.t;
        openRuleBuilder(null, {trigger: 'nfc', device: 'tagB'});
        const t4 = seeds.t;
        console.log(JSON.stringify({a, b, t1, a1, t2, a2, t3, t4}));
        """)
        self.assertEqual(r["a"], [True, True])
        self.assertEqual(r["b"], [False, None])                    # a plain open never keeps a stale origin
        self.assertEqual(r["t1"], ["button", {"when": [{"device": "r1", "code": "action", "gesture": "2_single"}]}])
        self.assertEqual(r["a1"], ["button", None])
        self.assertEqual(r["t2"], ["button", None])
        self.assertEqual(r["a2"], ["button", {"then": [{"device": "l1"}]}])
        self.assertEqual(r["t3"][0], "sensor")
        self.assertEqual(r["t3"][1]["when"][0]["device"], "m1")
        self.assertEqual(r["t4"][1]["when"][0]["device"], "tagB")   # the 2nd of two sources, not the first

    def test_a_save_from_a_device_stays_there_and_goes_back_once(self):
        r = self._go("""
        let back = 0;
        RULE_WATCH.add(() => calls.push('watch'));
        openRuleBuilder(null, null, {fromDevice: true, back: () => back++});
        await rbSave(null, false); await sleep(10);
        console.log(JSON.stringify({activeTab, back, calls, RULES}));
        """)
        self.assertEqual(r["activeTab"], "p:map")                   # no switch to the Automations tab
        self.assertEqual(r["back"], 1)
        self.assertIn("GET /api/rules", r["calls"])
        self.assertIn("tabs", r["calls"])
        self.assertIn("watch", r["calls"])
        self.assertNotIn("render", r["calls"])
        self.assertEqual(r["RULES"], [{"id": "fresh"}])

    def test_a_save_without_an_origin_switches_to_the_automations_tab_as_before(self):
        r = self._go("""
        openRuleBuilder(null);
        await rbSave(null, false); await sleep(5);
        console.log(JSON.stringify({activeTab, calls}));
        """)
        self.assertEqual(r["activeTab"], "auto")
        self.assertIn("render", r["calls"])
        self.assertNotIn("GET /api/rules", r["calls"])

    def test_another_window_in_between_wins_over_the_return(self):
        r = self._go("""
        let back = 0;
        openRuleBuilder(null, null, {fromDevice: true, back: () => back++});
        closeModal(); openModalId = 'other';
        await sleep(10);
        console.log(JSON.stringify({back}));
        """)
        self.assertEqual(r["back"], 0)


# the card: deferred edits and the reopen
CARD = ("let _flushing", "function flushModalPending(", "function reopenCardAtRules(")


class Card(unittest.TestCase):
    def test_pending_edits_run_once_in_order_and_a_failure_stays_queued(self):
        r = _run(r"""
        const log = [];
        let _modalPending = [async () => { log.push('a'); }, async () => { log.push('b'); }];
        (async () => {
          await Promise.all([flushModalPending(), flushModalPending()]);     // a double tap
          let _x = 0;
          _modalPending = [async () => { throw new Error('no'); }, async () => { log.push('c'); }];
          let err = ''; try { await flushModalPending(); } catch(e){ err = e.message; }
          console.log(JSON.stringify({log, err, left: _modalPending.length}));
        })();
        """, CARD[:2])
        self.assertEqual(r, {"log": ["a", "b"], "err": "no", "left": 2})

    def test_the_card_reopens_with_its_rules_section_open(self):
        r = _run(r"""
        const opened = [], det = {open: false};
        const openModal = id => opened.push(id);
        const document = {querySelector: s => s === '#m_rules' ? {closest: t => t === 'details' ? det : null} : null};
        reopenCardAtRules('r1');
        console.log(JSON.stringify({opened, open: det.open}));
        """, CARD[2:])
        self.assertEqual(r, {"opened": ["r1"], "open": True})


class Wiring(unittest.TestCase):
    def test_strings_help_settings_docs_and_ascii(self):
        read = lambda p: (ROOT / p).read_text(encoding="utf-8")
        i18n_js = read("i18n.js")
        ru = i18n_js
        for k in ("No automations with this device yet.", "Edit the rule", "{0}: nothing yet", "Add a rule for {0}",
                  "All its rules on Automations", "Edit automations from a device"):
            self.assertIn(f'"{k}":', ru)
        self.assertNotIn('"The rules this device takes part in. They are edited on the Automations tab."', i18n_js)
        self.assertIn('id="st-dev-rules-edit"', read("web/js/35-settings.js"))
        self.assertIn("'dev.rules.edit'", read("web/js/35-settings.js"))
        self.assertIn("settings.devrulesedit", read("web/js/20-help.js"))
        self.assertIn("Home.deviceRules(", read("docs/plugins.md"))
        self.assertIn("Editing from a device", read("docs/rules.md"))
        self.assertFalse(re.search(r"[^\x00-\x7f]", read("web/js/60-rules.js")))
        sheets = read("plugins/tools/map/ui/11_sheets.js")
        self.assertNotIn("What it does", sheets)
        self.assertIn("Home.deviceRules", sheets)
        self.assertNotIn("What it does", read("plugins/tools/map/i18n.json"))


if __name__ == "__main__":
    unittest.main()
