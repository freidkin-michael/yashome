"""The dashboard's keyboard and pill code run by node: the page's own functions (sendControl included)
with a stub DOM and a fake API (CI has no browser). Skipped, and said so, when node is missing.
openModal / closeModal need the whole page: their wiring is asserted in test_review_cb DashboardText."""
import json
import pathlib
import re
import shutil
import subprocess
import unittest
from tools.webpage import page as _dashboard_page   # index.html with web/app.css and web/js/*.js inline

PAGE = _dashboard_page()
ROOT = pathlib.Path(__file__).resolve().parents[1]
FUNCS = ("dimFloor", "dimCeil", "dimStep", "switchOn", "flushKeySteps", "dotKeys", "markLife", "render",
         "attachDimZones", "attachDimmerDot", "sendControl")
CONSTS = ("_keyStep", "_swIntent", "_ctlSeq", "_ctlSeqN")

STUBS = r"""
const sent = [], pending = {}, STATE = {}, optimistic = {}, _sentWait = {}, fails = [];
let LEVEL = 50, ON = {}, FAIL = false, openModalId = null, renderPage = () => {};
const BY_ID = {dim1: {controls: [{code: 'power', kind: 'switch', confirm: true},
                                  {code: 'brightness', kind: 'bright', min: 0, max: 255, confirm: true}]},
               lamp1: {controls: [{code: 'level', kind: 'setting_num'}]}};
const HomePlugins = {holdMs: () => 0};
const i18n = s => s, showName = s => s;
let onCards = () => {};
function expireWaitLater(){} function updateCards(){ onCards(); } function packGrids(){} function reloadHeld(){} function notifyFail(m){ fails.push(m); }
async function api(path, opts){
  const b = JSON.parse(opts.body); sent.push([b.code, b.value]);
  if (FAIL) throw new Error('409 the device is offline');
  return {ok: true};
}
function isOn(id, code){ return !!ON[id + '/' + code]; }
function favLevel(d, b){ const p = pending[d.id + '/' + b.code]; return p ? p.v : LEVEL; }
function setDimFill(){}
function mk(id, cls){
  const ls = {}, el = {id: id || '', tabIndex: -2, attrs: {}, kids: [], disabled: false, _face: null, style: {},
    classList: {s: new Set(cls || []), contains(c){ return this.s.has(c); }, add(c){ this.s.add(c); }},
    setAttribute(k, v){ this.attrs[k] = String(v); }, getAttribute(k){ return this.attrs[k]; },
    addEventListener(t, f){ ls[t] = f; }, fire(t, ev){ ls[t](ev); },
    getBoundingClientRect(){ return {left: 0, width: 100}; }, setPointerCapture(){}, releasePointerCapture(){},
    focus(){ document.activeElement = el; }, contains(x){ return x === el || el.kids.includes(x); },
    querySelectorAll(sel){ return el.kids.filter(k => sel.split(',').some(p => (p.trim().startsWith('.')
      ? k.classList.contains(p.trim().slice(1)) : k.tag === p.trim()))); }};
  return el;
}
const byId = {};
const document = {activeElement: null, body: {}, getElementById: id => byId[id] || null};
const key = (k, repeat) => ({key: k, repeat: !!repeat, preventDefault(){}, stopPropagation(){}});
const ptr = x => ({pointerId: 1, clientX: x, stopPropagation(){}});
const py = y => ({pointerId: 1, clientY: y, stopPropagation(){}});
const tap = (p, x) => { p.fire('pointerdown', ptr(x)); p.fire('pointerup', ptr(x)); };
const wait = ms => new Promise(r => setTimeout(r, ms));
const d = {id: 'dim1', name: 'Dimmer'}, s = {code: 'power', label: ''}, b = {code: 'brightness', floor: 15, ceil: 60};
function setup(on, offline){
  sent.length = 0; FAIL = false;
  for (const o of [pending, _swIntent, STATE]) for (const k of Object.keys(o)) delete o[k];
  ON = {'dim1/power': on}; LEVEL = 50;
  byId['c_dim1'] = mk('c_dim1', offline ? ['card', 'offline'] : ['card']);
  const w = mk(); dotKeys(w, d, s, b);
  const pill = mk(); attachDimZones(pill, d, s, b);
  return [w, pill];
}
"""

SCENARIOS = r"""
(async () => {
  const out = {};
  let [w, pill] = setup(true);
  w.fire('keydown', key('ArrowUp')); await wait(300); out.up = sent.slice();
  [w, pill] = setup(true); w.fire('keydown', key('ArrowDown')); await wait(300); out.down = sent.slice();
  [w, pill] = setup(false); w.fire('keydown', key('ArrowUp')); await wait(300); out.up_off = sent.slice();
  [w, pill] = setup(true); w.fire('keydown', key('Enter')); w.fire('keydown', key('Enter', true)); w.fire('keydown', key(' ', true));
  out.enter_held = sent.slice();
  [w, pill] = setup(true, true); w.fire('keydown', key('ArrowUp')); w.fire('keydown', key('Enter')); await wait(300);
  out.offline = sent.slice();
  [w, pill] = setup(true); w.fire('keydown', key('ArrowUp')); byId['c_dim1'].classList.add('offline'); await wait(300);
  out.gone_meanwhile = [sent.slice(), 'dim1/brightness' in pending];
  [w, pill] = setup(true); w.fire('keydown', key('ArrowUp')); w.fire('keydown', key('Enter')); await wait(300);
  out.up_then_enter = sent.slice();
  [w, pill] = setup(true); w.fire('keydown', key('Enter')); w.fire('keydown', key('ArrowUp')); await wait(300);
  out.enter_then_up = sent.slice();
  [w, pill] = setup(true); for (let i = 0; i < 5; i++) w.fire('keydown', key('ArrowUp', i > 0)); await wait(300);
  out.held_up = sent.slice();
  [w, pill] = setup(true); LEVEL = 60; w.fire('keydown', key('ArrowUp')); await wait(300); out.at_top = sent.slice();
  // a report after the command (no cmd_wait, past 1.5 s) wins over what was asked
  [w, pill] = setup(true); w.fire('keydown', key('Enter')); await wait(1600); sent.length = 0;
  w.fire('keydown', key('Enter')); out.report_wins = sent.slice();
  [w, pill] = setup(true); w.fire('keydown', key('Enter')); STATE.dim1 = {cmd_wait: {power: false}}; await wait(1600);
  sent.length = 0; w.fire('keydown', key('Enter')); out.in_flight = sent.slice();
  // a failed command is not what was asked: the next Enter tries the same again
  [w, pill] = setup(true); FAIL = true; w.fire('keydown', key('Enter')); await wait(20); FAIL = false;
  w.fire('keydown', key('Enter')); await wait(20); out.failed = [sent.slice(), fails.length > 0];
  // success, failure, success: the failed one gives back the record it replaced
  [w, pill] = setup(true); w.fire('keydown', key('Enter')); FAIL = true; w.fire('keydown', key('Enter')); await wait(20);
  FAIL = false; sent.length = 0; w.fire('keydown', key('Enter')); out.fail_restores = sent.slice();
  // a late failure does not take away a newer record
  [w, pill] = setup(false); FAIL = true; const late = sendControl('dim1', 'power', false); FAIL = false;
  _swIntent['dim1/power'] = {on: true, t: Date.now()}; await late; out.late_keeps = switchOn('dim1', 'power');
  // only a true / false command is a record
  [w, pill] = setup(true); sendControl('dim1', 'brightness', 0); sendControl('dim1', 'power', 'true'); sendControl('dim1', 'power', 0);
  await wait(20); out.records = Object.keys(_swIntent);
  // after Enter (off), a pill step switches the light on again
  [w, pill] = setup(true); w.fire('keydown', key('Enter')); tap(pill, 90); await wait(20); out.enter_then_step = sent.slice();
  // the pill: a waiting arrow goes first; its centre builds on what was asked by any path
  [w, pill] = setup(true); w.fire('keydown', key('ArrowUp')); tap(pill, 50); await wait(300); out.pill_flush = sent.slice();
  [w, pill] = setup(true); tap(pill, 50); w.fire('keydown', key('Enter')); out.pill_then_enter = sent.slice();
  [w, pill] = setup(true); w.fire('keydown', key('Enter')); tap(pill, 50); out.enter_then_pill = sent.slice();
  [w, pill] = setup(true); LEVEL = 15; tap(pill, 10); await wait(20); out.pill_at_floor = sent.slice();
  [w, pill] = setup(true); tap(pill, 90); await wait(20); out.pill_right = sent.slice();
  // markLife: an offline card takes the focus of its control, the controls leave the tab order
  const card = mk('c_x', ['card']), dot = mk('', ['dotwrap']), inp = mk(); inp.tag = 'input';
  card.kids = [dot, inp]; dot.focus();
  markLife(card, {name: 'X'}, 'offline');
  out.life = [document.activeElement === card, dot.tabIndex, dot.attrs['aria-disabled'], inp.disabled, card.attrs['aria-label']];
  markLife(card, {name: 'X'}, 'live');
  out.live = [dot.tabIndex, dot.attrs['aria-disabled'], inp.disabled, card.attrs['aria-label']];
  const face = mk('c_f', ['card']), fdot = mk('', ['dotwrap']); face._face = {}; face.kids = [fdot];
  markLife(face, {name: 'F'}, 'offline'); out.face = [fdot.tabIndex, fdot.attrs['aria-disabled']];
  // render(): the focused element, drawn anew, gets the focus back; not while a window is open
  const old = mk('sw_a'); old.tabIndex = 0; old.focus(); byId['sw_a'] = old;
  renderPage = () => { const n = mk('sw_a'); n.tabIndex = 0; byId['sw_a'] = n; document.activeElement = document.body; };
  render(); out.render = document.activeElement === byId['sw_a'];
  // a card redrawn for an offline device is marked at once: the focus does not go back to a dot that is off
  const gone = mk('sw_b'); gone.tabIndex = 0; gone.focus(); byId['sw_b'] = gone; openModalId = null;
  renderPage = () => { const n = mk('sw_b'); n.tabIndex = 0; byId['sw_b'] = n; document.activeElement = document.body; };
  onCards = () => { byId['sw_b'].tabIndex = -1; };
  render(); out.render_offline = document.activeElement === byId['sw_b']; onCards = () => {};
  // the dot's drag or tap sends the waiting arrow step first; the touch is the last word
  [w] = setup(true); const dotA = mk(); attachDimmerDot(dotA, d, b, () => sent.push(['toggle']), null);
  w.fire('keydown', key('ArrowUp')); dotA.fire('pointerdown', py(100)); dotA.fire('pointermove', py(60)); dotA.fire('pointerup', py(60));
  await wait(300); out.dot_drag = sent.slice();
  [w] = setup(true); const dotB = mk(); attachDimmerDot(dotB, d, b, () => sent.push(['toggle']), null);
  w.fire('keydown', key('ArrowUp')); dotB.fire('pointerdown', py(100)); dotB.fire('pointerup', py(100));
  await wait(300); out.dot_tap = sent.slice();
  byId['sw_a'].focus(); openModalId = 'x'; render(); out.render_modal = document.activeElement === document.body;
  // the waiting steps are kept per device: flushing 'dim' leaves 'dim1' alone
  [w, pill] = setup(true); w.fire('keydown', key('ArrowUp')); flushKeySteps('dim'); out.prefix = sent.slice();
  await wait(300);
  // an older command fails after a newer one on the same key was sent: the tile keeps the newer value
  STATE.lamp1 = {values: {level: 10}};
  FAIL = true; const a1 = sendControl('lamp1', 'level', 20); FAIL = false; const a2 = sendControl('lamp1', 'level', 30);
  out.late_fail = [await a1, await a2, STATE.lamp1.values.level, 'lamp1/level' in optimistic];
  // both fail: back to the value before the first, not to the first one's lie
  STATE.lamp1 = {values: {level: 10}};
  FAIL = true; const b1 = sendControl('lamp1', 'level', 20), b2 = sendControl('lamp1', 'level', 30); FAIL = false;
  out.both_fail = [await b1, await b2, STATE.lamp1.values.level, 'lamp1/level' in optimistic];
  console.log(JSON.stringify(out));
})();
"""


def _extract():
    parts = []
    for c in CONSTS:
        parts.append(re.search(r"^(?:const|let) %s\b.*$" % c, PAGE, re.M).group(0))
    for f in FUNCS:
        m = re.search(r"^(async )?function %s\(.*?^}" % f, PAGE, re.S | re.M)
        assert m, f
        parts.append(m.group(0))
    return "\n".join(parts)


def _node():
    node = shutil.which("node")
    if not node:
        print("SKIPPED: no node - the dashboard's key code was not run")
    return node


class DashboardKeys(unittest.TestCase):
    def test_the_keys_the_pill_and_the_life_marks_behave(self):
        node = _node()
        if not node:
            self.skipTest("no node")
        r = subprocess.run([node, "-"], input=_extract() + STUBS + SCENARIOS, capture_output=True, text=True, timeout=40)
        self.assertEqual(r.returncode, 0, r.stderr)
        o = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(o["up"], [["brightness", 56]])                      # a tenth of the 15-60 window, up
        self.assertEqual(o["down"], [["brightness", 47]])
        self.assertEqual(o["up_off"], [["brightness", 56], ["power", True]])  # a step switches an OFF channel on
        self.assertEqual(o["enter_held"], [["power", False]])                # a held key acts once
        self.assertEqual(o["offline"], [])
        self.assertEqual(o["gone_meanwhile"], [[], False])                   # offline before it went out: dropped
        self.assertEqual(o["up_then_enter"], [["brightness", 56], ["power", False]])   # the step first, then off
        self.assertEqual(o["enter_then_up"], [["power", False], ["brightness", 56], ["power", True]])
        self.assertEqual(o["held_up"], [["brightness", 60]])                 # five presses, one send, the window's top
        self.assertEqual(o["at_top"], [])                                    # at the window's top: nothing to send
        self.assertEqual(o["report_wins"], [["power", False]])               # the device still says on: off again
        self.assertEqual(o["in_flight"], [["power", True]])                  # still waiting: builds on what was asked
        self.assertEqual(o["failed"], [[["power", False], ["power", False]], True])   # a refused one is tried again
        self.assertEqual(o["fail_restores"], [["power", True]])               # the first (off) counts again
        self.assertTrue(o["late_keeps"])
        self.assertEqual(o["records"], [])
        self.assertEqual(o["enter_then_step"], [["power", False], ["brightness", 56], ["power", True]])
        self.assertEqual(o["pill_flush"], [["brightness", 56], ["power", False]])     # the arrow's level goes first
        self.assertEqual(o["pill_then_enter"], [["power", False], ["power", True]])   # Enter builds on the tap
        self.assertEqual(o["enter_then_pill"], [["power", False], ["power", True]])   # the tap builds on Enter
        self.assertEqual(o["pill_at_floor"], [])                             # the left zone at the floor: nothing
        self.assertEqual(o["pill_right"], [["brightness", 56]])
        self.assertEqual(o["life"], [True, -1, "true", True, "X, offline"])
        self.assertEqual(o["live"], [0, "false", False, "X"])
        self.assertEqual(o["face"], [-2, None])                               # a plug-in face is left alone
        self.assertTrue(o["render"])
        self.assertTrue(o["render_modal"])
        self.assertFalse(o["render_offline"])                                # marked offline before the focus returns
        self.assertEqual(o["dot_drag"], [["brightness", 56], ["brightness", 81]])   # the arrow's level, then the drag's
        self.assertEqual(o["dot_tap"], [["brightness", 56], ["toggle"]])      # the tap acts on what the arrow asked
        self.assertEqual(o["prefix"], [])                                    # another device's flush: not this one
        self.assertEqual(o["late_fail"], [False, True, 30, True])            # the newer value stays on the tile
        self.assertEqual(o["both_fail"], [False, False, 10, False])          # all failed: the value from before


class DashboardStep(unittest.TestCase):
    def test_a_step_moves_inside_the_window_and_only_into_it(self):
        node = _node()
        if not node:
            self.skipTest("no node")
        js = _extract() + r"""
const w = {floor: 15, ceil: 60}, full = {}, narrow = {floor: 0, ceil: 3}, five = {floor: 0, ceil: 5}, low = {floor: 0, ceil: 40};
const out = [];
let v = 50; for (let i = 0; i < 8; i++) { v = dimStep(w, v, 1); out.push(v); }
let u = 50; for (let i = 0; i < 8; i++) { u = dimStep(w, u, -1); out.push(u); }
out.push(dimStep(full, 50, 1), dimStep(full, 1, -1), dimStep(full, 100, 1), dimStep(full, 47, 1));
out.push(dimStep(narrow, 1, 1), dimStep(narrow, 2, 1), dimStep(narrow, 3, 1), dimStep(five, 5, -1), dimStep(five, 2, -1));
out.push(dimStep(w, 5, -1), dimStep(w, 5, 1), dimStep(w, 70, 1), dimStep(w, 70, -1), dimStep(w, 0, -1));
out.push(dimStep(full, 0, 1), dimStep(full, 0, -1), dimStep(full, 1, 1), dimStep(low, 0, 1), dimStep(low, 0, -1), dimStep(low, 1, -1));
console.log(JSON.stringify(out));"""
        r = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        self.assertEqual(got[:8], [56, 60, 60, 60, 60, 60, 60, 60])          # up to the ceiling, not past it
        self.assertEqual(got[8:16], [47, 42, 38, 33, 29, 24, 20, 15])        # down to the floor
        self.assertEqual(got[16:20], [60, 1, 100, 60])                        # a tenth of 0-100, never below 1
        self.assertEqual(got[20:25], [2, 3, 3, 4, 1])                         # a narrow window moves and ends at its edges
        self.assertEqual(got[25:30], [5, 15, 70, 60, 0])                      # outside: only into the window
        self.assertEqual(got[30:36], [10, 0, 10, 4, 0, 1])                    # from 0: a tenth up, nothing down


def _braced(marker, tail):
    """The page's source from marker (it ends with the opening brace) to its matching brace, plus tail."""
    i = PAGE.index(marker)
    depth, j = 0, i + len(marker) - 1
    while True:
        depth += {"{": 1, "}": -1}.get(PAGE[j], 0)
        if depth == 0:
            return PAGE[i:j + 1] + tail
        j += 1


MODAL_TOGGLE = r"""
const handlers = {};
document.addEventListener = (t, f) => { handlers[t] = f; };
function closeModal(){}
function paintStateWord(){}
const off = new Set(['devoff']);
const tg = mk('sw_dim1_power', ['toggle']);
tg.dataset = {code: 'power'}; tg.closest = () => null; tg.click = () => tg.onclick();
tg.classList.toggle = function(c, f){ f === false ? this.s.delete(c) : this.s.add(c); };
const md = {classList: {contains: c => off.has(c)}, querySelectorAll: () => [tg]};
%s
%s
const out = {};
const press = async (k, repeat) => {
  sent.length = 0; ON = {'dim1/power': false};
  for (const o of [pending, _swIntent, STATE]) for (const x of Object.keys(o)) delete o[x];
  tg.focus(); handlers.keydown({key: k, repeat: !!repeat, target: tg, preventDefault(){}});
  await wait(20); return sent.slice();
};
(async () => {
  out.devoff_enter = await press('Enter'); out.devoff_space = await press(' ');
  off.delete('devoff'); out.live_enter = await press('Enter'); out.live_space = await press(' ');
  out.live_held = await press('Enter', true);
  tg.closest = () => ({}); out.offline_card = await press('Enter');
  console.log(JSON.stringify(out));
})();
"""


class ModalToggleKeys(unittest.TestCase):
    def test_a_focused_modal_toggle_acts_by_key_only_while_the_device_is_live(self):
        node = _node()
        if not node:
            self.skipTest("no node")
        wiring = _braced("""md.querySelectorAll('[data-act="toggle"],[data-act="set_bool"]').forEach(elx=>{""", ");")
        keys = _braced("document.addEventListener('keydown', e => {", ");")
        r = subprocess.run([node, "-"], input=_extract() + STUBS + MODAL_TOGGLE % (wiring, keys),
                           capture_output=True, text=True, timeout=40)
        self.assertEqual(r.returncode, 0, r.stderr)
        o = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(o["devoff_enter"], [])                              # offline window: Enter sends nothing
        self.assertEqual(o["devoff_space"], [])
        self.assertEqual(o["live_enter"], [["power", True]])                 # the same key on a live one switches on
        self.assertEqual(o["live_space"], [["power", True]])
        self.assertEqual(o["live_held"], [])                                 # a held key acts once
        self.assertEqual(o["offline_card"], [])                              # a toggle inside an offline card: nothing


class RuleAndSettingsWords(unittest.TestCase):
    """A yes/no trigger reads in its channel's words; a settings page lists its own plug-in's tab first (TVs, then Players)."""
    def _run(self, js):
        node = _node()
        if not node:
            self.skipTest("no node")
        r = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=40)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_a_contact_trigger_says_open_or_closed_not_yes_or_no(self):
        funcs = "\n".join(re.search(r, PAGE, re.S | re.M).group(0) for r in (
            r"^const GESTURE_WORDS = .*?;$", r"^const BOOL_WORDS = .*?;$", r"^function boolGesture\(.*?^}",
            r"^function whenGesture\(.*?^}", r"^const triggerOf = .*?;$", r"^const GESTURE_LABELS = \{.*?^};", r"^function gestureLabel\(.*?^}"))
        stub = ("const i18n = (k, ...a) => k.replace(/\\{(\\d)\\}/g, (_, i) => a[i]);\n"
                "const HomePlugins = {triggerOf: id => id === 'tags' ? {rawGesture: true} : undefined};\n"
                "const BY_ID = {door: {controls: [{code: 'contact'}]}, pir: {controls: [{code: 'flag', labels: {true: 'busy', false: 'free'}}]}};\n")
        out = self._run(stub + funcs + "\nconsole.log(JSON.stringify([whenGesture('false', 'door', 'contact'), whenGesture('true', 'door', 'contact'),"
                        "whenGesture('true', 'pir', 'flag'), whenGesture('false', 'x', 'relay'), whenGesture('false', 'door'), whenGesture('lock', 'tags', 'card')]));")
        self.assertEqual(out, ["became open", "became closed", "became busy", "became off", 'became "no"', "lock"])

    def _pages(self, stub, tail):
        fns = "\n".join(re.search(r, PAGE, re.S | re.M).group(0) for r in (
            r"^const ST_GROUPS = .*?;$", r"^const stInGroup = .*?;$", r"^const stOwnPages = .*?\}\)\);$", r"^function ST_PAGES\(.*?^}"))
        return self._run("const ICON = new Proxy({}, {get: (o, k) => !['nope', 'undefined'].includes(k)}); const stSlug = t => String(t).toLowerCase();\n"
                         + stub + fns + "\n" + tail)

    def test_the_tv_page_lists_tvs_before_players(self):
        stub = ("const ST_SUBJECTS = [{id: 'backups', group: 'service', order: 10, title: 'Backups', core: true}];\n"
                "const tv = {id: 'tv', menu_title: 'TVs', menu_group: 'devices', icon: 'tv'}, player = {id: 'player'};\n"
                "const HomePlugins = {list: [player, tv], settings: [{subject: 'tv', title: 'Players', _plugin: player}, {subject: 'tv', title: 'TVs', _plugin: tv},"
                " {subject: 'backups', title: 'More', _plugin: {id: 'backups'}}]};\n")
        out = self._pages(stub, "console.log(JSON.stringify(ST_PAGES().map(p => [p.id, p.tabs.map(t => t.title)])));")
        self.assertEqual(out, [["tv", ["TVs", "Players"]], ["backups", ["Backups", "More"]]])

    def test_the_menu_of_the_shipped_plug_ins_is_as_pinned(self):
        # the core's pages (ST_SUBJECTS) and each plug-in's own (its PLUGIN, as GET /api/plugins passes it), every one with a tab
        from tools import pluginlib
        keys = ("menu", "icon", "menu_group") + app_meta_keys()
        metas = [{"id": q.name, **{k: v for k, v in pluginlib.read_meta(q).items() if k in keys}}
                 for q in sorted(ROOT.glob("plugins/*/*")) if (q / "__init__.py").is_file()]
        stub = (re.search(r"^const ST_SUBJECTS = \[.*?^\];$", PAGE, re.S | re.M).group(0) + "\n"
                f"const list = {json.dumps(metas)};\n"
                "const HomePlugins = {list, settings: list.filter(m => m.menu_title).map(m => ({title: 'x', _plugin: m}))};\n")
        out = self._pages(stub, "console.log(JSON.stringify(ST_PAGES().map(p => [p.id, p.group, p.icon, p.title, p.expl])));")
        self.assertEqual([tuple(x) for x in out], SETTINGS_MENU)

    def test_a_new_plug_in_gets_its_page_with_no_core_edit(self):
        # PLUGIN {menu_title, menu_expl, menu_group, menu_order}: its page, in its group at its place; an entry naming no page goes there.
        # One with no menu_title: a page of its own under Other, as before; an unknown group or icon: Other and the puzzle
        stub = (re.search(r"^const ST_SUBJECTS = \[.*?^\];$", PAGE, re.S | re.M).group(0) + "\n"
                "const fish = {id: 'fish', menu_title: 'Aquarium', menu_expl: 'Water and light', menu_group: 'house', menu_order: 35, icon: 'heart'};\n"
                "const odd = {id: 'odd', menu_title: 'Odd', menu_group: 'nowhere', icon: 'nope'}, bare = {id: 'bare', name: 'Bare'};\n"
                "const HomePlugins = {list: [fish, odd, bare], settings: [{title: 'Tank', _plugin: fish}, {subject: 'fish', title: 'Lamp', _plugin: fish},"
                " {title: 'Odd', _plugin: odd}, {title: 'Bare page', _plugin: bare}]};\n")
        out = self._pages(stub, "console.log(JSON.stringify(ST_PAGES().filter(p => ['house', 'other'].includes(p.group))"
                                ".map(p => [p.id, p.group, p.icon, p.title, p.expl, p.tabs.map(t => t.title)])));")
        self.assertEqual(out, [["houselang", "house", "globe", "House language", "The language the voice, the clocks and the panels speak",
                                ["House language"]],
                               ["fish", "house", "heart", "Aquarium", "Water and light", ["Tank", "Lamp"]],
                               ["odd", "other", "puzzle", "Odd", "", ["Odd"]],
                               ["p-bare", "other", "puzzle", "Bare page", "", ["Bare page"]]])



def app_meta_keys() -> tuple:
    """The Settings keys GET /api/plugins passes on from a PLUGIN dict (core/loader.py _META_TEXT, menu_order)."""
    src = (ROOT / "core" / "loader.py").read_text(encoding="utf-8")
    return tuple(re.findall(r'"(\w+)"', re.search(r"^_META_TEXT = \((.*?)\)", src, re.M).group(1))) + ("menu_order",)


SETTINGS_MENU = [                     # the menu of the shipped plug-ins: id, group, icon, title, explanation, in order
    ("overview", "overview", "heart", "Overview", "The house checks itself: what is fine and what needs you"),
    ("rooms", "house", "map", "Home map", "The plan of the house; tap a room to rename it, pick its thermometer or delete it"),
    ("family", "house", "people", "Family", "The people of the house: phones, rights, the app"),
    ("houselang", "house", "globe", "House language", "The language the voice, the clocks and the panels speak"),
    ("weather", "house", "cloud", "Weather", "The forecast and the weather now: sources and station"),
    ("devices", "devices", "other", "All devices", "Every device: where it is, whether it answers; add one"),
    ("zigbee", "devices", "network", "Zigbee", "The gateway, its devices, pairing"),
    ("thread", "devices", "network", "Thread", "The Thread network: border routers, nodes, pairing"),
    ("matter", "devices", "network", "Matter", "Matter devices: the controller, the nodes, pairing by code"),
    ("ir", "devices", "ir", "IR", "Blasters, remotes, learning, IR appliances"),
    ("tv", "devices", "tv", "TVs", "Every TV: address, pairing, inputs, apps"),
    ("panels", "devices", "screen", "Panels", "Wall panels: layouts and the builder, binding, firmware"),
    ("nfc", "devices", "nfc", "NFC tags", "Tags and cards: what each one starts; add a new one, remove one"),
    ("computers", "devices", "screen", "Computers and servers", "The computers of the house and its servers on them: build, speech, big model, yashGen; which TV each one is"),
    ("rules", "auto", "switch", "Rules", "What happens when: buttons, sensors, schedules"),
    ("scenes", "auto", "play", "Scenes", "Named lists of channels to switch on or off, one button each on Favourites"),
    ("history", "auto", "clock", "History", "Everything that happened in the house, and who did it"),
    ("watchdog", "auto", "shield", "Watchdog", "The house checks itself: what it puts right, when it forgets a gone device"),
    ("voice", "voice", "mic", "Voice", "Wake word, answers, satellites"),
    ("lang", "screen", "globe", "Language", "The language of this screen"),
    ("device", "screen", "key", "Sign-in", "Sign-in of this screen and the app shortcut"),
    ("backups", "service", "archive", "Backups", "Nightly archives of the house's settings and data; one now, downloads"),
    ("plugins", "service", "puzzle", "Plug-ins and update", "What is switched on and what each is; new versions"),
    ("restart", "service", "switch", "Restart", "When something stays stuck: every service of the house started anew"),
    ("fwgen", "service", "chip", "Firmware builder", "Open the yashGen firmware builder"),
]


SCENE_STUBS = r"""
const store = {}, localStorage = {getItem: k => k in store ? store[k] : null, setItem: (k, v) => { store[k] = String(v); }};
const calls = [], fails = [];
let ANSWER = {ok: true, errors: []};
const i18n = (k, ...a) => k.replace(/\{(\d)\}/g, (_, i) => a[i]), showName = s => s, escapeHtml = s => s;
const i18nTemplate = s => s.replace(/ is offline: the command would not arrive$/, ' OFFLINE');
function notifyFail(m){ fails.push(m); }
async function api(path, opts){ calls.push([path, opts.method]); return ANSWER; }
function el(tag, cls, html){
  return {tag, cls, html: html || '', dataset: {}, kids: [], title: '', disabled: false, append(...x){ this.kids.push(...x); }};
}
const SW = {kind: 'switch', code: 'state'};
const BY_ID = {lamp: {name: 'Lamp', category: 'light', controls: [SW]}, dim: {name: 'Dim', controls: [SW, {kind: 'bright'}]},
               bonly: {name: 'Bright only', category: 'light', controls: [{kind: 'bright', code: 'bright'}]},
               muted: {name: 'Muted', category: 'light', controls: [{kind: 'switch', code: 'mute'}]},
               tv: {name: 'TV', category: 'tv', controls: [SW, {kind: 'bright'}]}, plug: {name: 'Plug', controls: [SW]},
               kplug: {name: 'K plug', category: 'light', kind: 'Smart plug', controls: [SW, {kind: 'bright'}]},
               krelay: {name: 'K relay', category: 'light', kind: 'Switch or relay', controls: [SW]},
               klight: {name: 'K light', category: 'switch', kind: 'Light', controls: [SW]}};
let SCENES = [];
"""

SCENE_SCENARIOS = r"""
(async () => {
  const out = {};
  const lit = {id: 'h', name: 'Hall', devices: ['plug', 'lamp']}, dark = {id: 'k', name: 'Kitchen', devices: ['tv', 'plug', 'gone']};
  const b = roomAllOffButton(lit);
  out.lit = b && [b.dataset.tb, b.html, b.title];
  out.dark = roomAllOffButton(dark);
  out.dim = roomHasLights({devices: ['dim']});
  out.kinds = [roomHasLights({devices: ['kplug']}), roomHasLights({devices: ['krelay']}), roomHasLights({devices: ['klight']}),
               roomAllOffButton({id: 'p', name: 'Plugs', devices: ['kplug', 'krelay']})];
  out.no_power = roomHasLights({devices: ['bonly', 'muted']});
  out.serves = [roomHasLights({devices: ['plug'], serves: ['lamp']}), roomHasLights({devices: ['lamp'], serves: ['plug']})];
  b.onclick(); await new Promise(r => setTimeout(r, 0));
  out.alloff_call = calls.slice();
  ANSWER = {ok: false, errors: [{device: 'lamp', code: 'state', error: 'Lamp is offline: the command would not arrive'}]};
  b.onclick(); await new Promise(r => setTimeout(r, 0));
  out.room_fail = fails.slice(); fails.length = 0; calls.length = 0;
  store['room.alloff'] = '0'; out.alloff_hidden = roomAllOffButton(lit);
  out.no_scenes = sceneBar();
  SCENES = [{id: 's1', name: 'Evening', actions: []}, {id: 's2', name: 'Night', actions: []}];
  const bar = sceneBar();
  out.bar = bar.kids.map(k => [k.dataset.scene, k.html]);
  calls.length = 0; ANSWER = {ok: false, errors: [{device: 'gone', code: 'power', error: 'unknown device'}]};
  bar.kids[1].onclick(); await new Promise(r => setTimeout(r, 0));
  out.run_call = calls.slice(); out.fails = fails.slice();
  store['fav.scenes'] = '0'; out.bar_hidden = sceneBar();
  console.log(JSON.stringify(out));
})();
"""


class SceneButtons(unittest.TestCase):
    """All lights off shows in a room with a light only; one Favourites button per scene; both hide by their switch on this screen."""
    def test_the_all_off_button_and_the_scene_bar(self):
        node = _node()
        if not node:
            self.skipTest("no node")
        funcs = "\n".join(re.search(r, PAGE, re.S | re.M).group(0) for r in (
            r"^const sceneBarOn = .*?;$", r"^const allOffOn = .*?;$", r"^function sceneFailText\(.*?^}", r"^async function runScene\(.*?^}",
            r"^function sceneBar\(.*?^}", r"^const roomServes = .*?;$", r"^const SCENE_FAIL = .*?;$", r"^const NOT_POWER = .*?;$",
            r"^const lightPower = .*?;$", r"^const isLightDev = .*?;$", r"^function roomHasLights\(.*?^}",
            r"^async function roomLightsOff\(.*?^}", r"^function roomAllOffButton\(.*?^}"))
        r = subprocess.run([node, "-e", SCENE_STUBS + funcs + "\n" + SCENE_SCENARIOS], capture_output=True, text=True, timeout=40)
        self.assertEqual(r.returncode, 0, r.stderr)
        o = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(o["lit"], ["lights-off", "All lights off", "Turn off every light in this room"])
        self.assertIsNone(o["dark"])                                         # a TV with a brightness, a plug, a gone id: no light
        self.assertTrue(o["dim"])
        self.assertEqual(o["kinds"], [False, False, True, None])             # the owner's kind wins over category and brightness
        self.assertFalse(o["no_power"])                                      # no power switch the server would send OFF to
        self.assertEqual(o["serves"], [True, False])                         # the devices the tab shows, not where they stand
        self.assertEqual(o["alloff_call"], [["/api/rooms/h/lights_off", "POST"]])
        self.assertEqual(o["room_fail"], ['All lights off in "Hall": Lamp: Lamp OFFLINE'])
        self.assertIsNone(o["alloff_hidden"])
        self.assertIsNone(o["no_scenes"])
        self.assertEqual(o["bar"], [["s1", "Evening"], ["s2", "Night"]])
        self.assertEqual(o["run_call"], [["/api/scenes/s2/run", "POST"]])
        self.assertEqual(o["fails"], ['Scene "Night": gone: unknown device'])
        self.assertIsNone(o["bar_hidden"])


class RoomTabsServe(unittest.TestCase):
    def test_a_room_tab_shows_the_devices_that_serve_it(self):
        node = _node()
        if not node:
            self.skipTest("no node")
        funcs = "\n".join(re.search(r, PAGE, re.S | re.M).group(0) for r in (r"^const roomServes = .*?;$", r"^function servedRoomOf\(.*?^}"))
        js = ("const ROOMS = [{id: 'h', name: 'Hall', devices: ['spk', 'lamp'], serves: ['lamp']}, {id: 'l', name: 'Living', devices: [], serves: ['spk']},"
              " {id: 'o', name: 'Old', devices: ['x']}];\n" + funcs +
              "\nconsole.log(JSON.stringify([roomServes(ROOMS[0]), servedRoomOf('spk'), servedRoomOf('x'), servedRoomOf('none')]));")
        r = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=40)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout.strip().splitlines()[-1]), [["lamp"], "Living", "Old", ""])


WALL_SCENARIOS = r"""
(async () => {
  const out = {};
  const classes = {}; const document = {body: {classList: {toggle: (c, on) => { classes[c] = on; }}}};
  globalThis.document = document;
  let ROOMS = [{id: 'h', name: 'Hall', devices: ['lamp']}, {id: 'k', name: 'Kitchen', devices: ['tv']}];
  out.off = wallOn();
  store['screen.wall'] = '1'; applyWallMode(); out.cls = classes.wallpanel;
  SCENES = [{id: 's1', name: 'Evening', actions: []}];
  const app = el('div'); renderWall(app);
  const box = app.kids[0];
  const grid = box.kids[0];
  out.btns = grid.kids.map(k => [k.cls, k.dataset.scene || k.dataset.wallroom]);
  out.exit = box.kids[1].dataset.wall;
  out.settings = box.kids.concat(grid.kids).some(k => /Settings|st-/.test(k.html + (k.cls || '')));
  store['room.alloff'] = '0';
  const a2 = el('div'); renderWall(a2); out.nolights = a2.kids[0].kids[0].kids.map(k => k.dataset.scene);
  SCENES = []; const a3 = el('div'); renderWall(a3); out.empty = a3.kids[0].kids[0].cls;
  grid.kids[0].onclick(); await new Promise(r => setTimeout(r, 0)); out.run = calls.slice();
  const rl = store; box.kids[1].onclick();
  out.after = store['screen.wall']; out.cls2 = classes.wallpanel;
  console.log(JSON.stringify(out));
})();
"""


class WallPanel(unittest.TestCase):
    """Wall panel mode: big scene and All lights off buttons, an exit button, no settings controls; switch kept per screen."""
    def test_wall_markup(self):
        node = _node()
        if not node:
            self.skipTest("no node")
        funcs = "\n".join(re.search(r, PAGE, re.S | re.M).group(0) for r in (
            r"^const sceneBarOn = .*?;$", r"^const allOffOn = .*?;$", r"^function sceneFailText\(.*?^}", r"^async function runScene\(.*?^}",
            r"^const roomServes = .*?;$", r"^const SCENE_FAIL = .*?;$", r"^const NOT_POWER = .*?;$",
            r"^const lightPower = .*?;$", r"^const isLightDev = .*?;$", r"^function roomHasLights\(.*?^}",
            r"^async function roomLightsOff\(.*?^}", r"^const wallOn = .*?;$", r"^function applyWallMode\(.*?^}",
            r"^function setWallMode\(.*?^}", r"^function wallButtons\(.*?^}", r"^function renderWall\(.*?^}"))
        js = SCENE_STUBS + "const APP_PAGE = '';\nvar ROOMS = [];\n" + funcs.replace("let ROOMS", "ROOMS") + "\n" + WALL_SCENARIOS.replace("let ROOMS = ", "ROOMS = ")
        r = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=40)
        self.assertEqual(r.returncode, 0, r.stderr)
        o = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertFalse(o["off"])
        self.assertTrue(o["cls"])
        self.assertEqual(o["btns"], [["dlg-btn wall-btn", "s1"], ["dlg-btn wall-btn wall-off", "h"]])
        self.assertEqual(o["exit"], "exit")
        self.assertFalse(o["settings"])                       # no settings control among the wall's buttons
        self.assertEqual(o["nolights"], ["s1"])
        self.assertEqual(o["empty"], "fav-empty")
        self.assertEqual(o["run"], [["/api/scenes/s1/run", "POST"]])
        self.assertEqual(o["after"], "0")
        self.assertFalse(o["cls2"])

    def test_wall_wiring(self):
        tabs = (ROOT / "web/js/45-tabs.js").read_text(encoding="utf-8")
        sett = (ROOT / "web/js/35-settings.js").read_text(encoding="utf-8")
        css = (ROOT / "web/app.css").read_text(encoding="utf-8")
        self.assertIn("if(wallOn()){ renderWall(app); return; }", tabs)
        self.assertIn('id="st-wall"', sett)
        for sel in ("#gearbtn", ".navblock", "#helpbtn"):
            self.assertIn("body.wallpanel " + sel, css)
