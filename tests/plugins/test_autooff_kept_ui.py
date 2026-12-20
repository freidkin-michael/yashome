"""A channel's auto-off in the dashboard: the time rule's Turn off after field, an auto-off never dropped as a side
effect, and every removal asks first (node over the page functions, fixtures only, nothing is sent anywhere)."""
import json
import shutil
import subprocess
import unittest

from tools.webpage import page as _dashboard_page

PAGE = _dashboard_page()


def _take(start: str) -> str:
    i = PAGE.index(start)
    depth, j = 0, PAGE.index("{", i)
    for k in range(j, len(PAGE)):
        depth += {"{": 1, "}": -1}.get(PAGE[k], 0)
        if depth == 0:
            return PAGE[i:k + 1] + ";\n"
    raise AssertionError(start)


FUNCS = ("function durWords(", "function chAutoOff(", "function autoOffDropAsk(", "function ruleTitle(",
         "function rbCheckFree(", "async function rbSave(", "function rbSentence(", "function ruleCard(", "async function autoOffWrite(")

# the boiler: on at 15:00 every day and a 30 min auto-off; the lamp: a schedule and no auto-off
PRE = r"""
const calls = [], ASKED = [];
let ANSWER = true;
const confirm = q => { ASKED.push(q); return ANSWER; };
const AUTO = {'boiler/state': {inching_sec: 1800, schedule: [{time: '15:00', days: [1,2,3,4,5,6,7], action: 'on'}]},
              'lamp/state': {inching_sec: 0, schedule: [{time: '07:00', days: [1], action: 'on'}]}};
const api = async (u, o) => {
  const m = (o && o.method) || 'GET';
  calls.push([m, u, o && o.body ? JSON.parse(o.body) : null]);
  const a = u.match(/^\/api\/automation\/([^/]+)\/([^/]+)$/);
  return a ? JSON.parse(JSON.stringify(AUTO[a[1] + '/' + a[2]] || {inching_sec: 0, schedule: []})) : {};
};
const writes = () => calls.filter(c => c[0] !== 'GET');
const i18n = (k, ...a) => k.replace(/\{(\d)\}/g, (m, i) => a[+i]);
const showName = s => s, escapeHtml = s => String(s), icon = () => '', iconBtn = () => '', ruleFlowHtml = () => '';
const onOffWord = on => on ? 'on' : 'off', DOW = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const HomePlugins = {ruleAction: () => null, ruleTrigger: () => null, triggerOf: () => null};
const isButtonLike = t => t === 'button';
const rbReadConds = () => [], rbReadTimeWindow = () => null, rbOptText = id => id === 'rb-atgt' ? 'Boiler' : '';
let RB_FROM = false, activeTab = '';
const renderTabs = () => {}, render = () => {}, rememberTab = () => {}, rulesRedraw = () => {};
const notifyFail = m => calls.push(['fail', m]);
const el = () => { const q = {}; return {innerHTML: '', querySelector: s => q[s] || (q[s] = {})}; };
const inch = (dev, secs, enabled) => ({id: `a|${dev}/state|inch`, kind: 'inching', enabled: enabled !== false,
  when: [{type: 'state', device: dev}], then: [{type: 'device', device: dev, device_name: dev === 'boiler' ? 'Boiler' : 'Lamp', code: 'state', action: 'off', after: secs}]});
const sched = (dev, time, action) => ({id: `a|${dev}/state|sched|${time}|${action}`, kind: 'schedule', enabled: true,
  when: [{type: 'time', times: [{time, days: [1,2,3,4,5,6,7]}]}], then: [{type: 'device', device: dev, device_name: dev === 'boiler' ? 'Boiler' : 'Lamp', code: 'state', action}]});
let RULES = [inch('boiler', 1800), sched('boiler', '15:00', 'on'), sched('lamp', '07:00', 'on')];
const els = {};
const mk = (id, v) => { els[id] = {id, value: v, textContent: '', style: {}, dataset: {}}; };
const document = {getElementById: id => els[id] || null,
                  querySelectorAll: s => s.includes('rb-day') ? [1,2,3,4,5,6,7].map(d => ({dataset: {d: String(d)}})) : []};
// a time rule form: device, action, time and the Turn off after field (null: no such field)
const timeForm = (dev, action, time, off) => {
  mk('rb-msg', ''); mk('rb-ttype', 'time'); mk('rb-atgt', dev); mk('rb-acode', 'state'); mk('rb-aact', action); mk('rb-time', time);
  if(off === null) delete els['rb-toff']; else mk('rb-toff', off);
};
const inchForm = (dev, after) => { mk('rb-msg', ''); mk('rb-ttype', 'deviceon'); mk('rb-odev', dev); mk('rb-ocode', 'state'); mk('rb-after', after); };
"""


def _run(body: str):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("no node")
    code = "".join(_take(f) for f in FUNCS)
    r = subprocess.run([node, "-"], input=PRE + code + "(async () => {" + body + "})();",
                       capture_output=True, text=True, timeout=40)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


OUT = "console.log(JSON.stringify({id, w: writes(), asked: ASKED, msg: els['rb-msg'].textContent}));"


class TimeRuleWithAutoOff(unittest.TestCase):
    def test_a_new_on_row_with_turn_off_after_writes_both_in_one_post(self):
        r = _run("timeForm('lamp', 'on', '05:30', '30'); const id = await rbSave(null, false);" + OUT)
        self.assertEqual(r["id"], "a|lamp/state|sched|05:30|on")
        self.assertEqual(len(r["w"]), 1)
        self.assertEqual(r["w"][0][:2], ["POST", "/api/automation/lamp/state"])
        self.assertEqual(r["w"][0][2]["inching_sec"], 1800)
        self.assertEqual([x["time"] for x in r["w"][0][2]["schedule"]], ["07:00", "05:30"])   # the old row stays
        self.assertEqual(r["asked"], [])

    def test_a_channel_without_auto_off_and_an_empty_field_asks_nothing(self):
        r = _run("timeForm('lamp', 'on', '05:30', ''); const id = await rbSave(null, false);" + OUT)
        self.assertEqual(r["w"][0][2]["inching_sec"], 0)
        self.assertEqual(r["asked"], [])

    def test_editing_a_row_keeps_the_auto_off(self):
        r = _run("timeForm('boiler', 'on', '15:30', '30'); const id = await rbSave(RULES[1], false);" + OUT)
        self.assertEqual(r["w"][0][2]["inching_sec"], 1800)
        self.assertEqual(r["w"][0][2]["schedule"], [{"time": "15:30", "days": [1, 2, 3, 4, 5, 6, 7], "action": "on"}])
        self.assertEqual([w[1] for w in r["w"]], ["/api/automation/boiler/state", "/api/rules/delete"])
        self.assertEqual(r["w"][1][2], {"id": "a|boiler/state|sched|15:00|on"})          # the old row, not the auto-off
        self.assertEqual(r["asked"], [])

    def test_editing_a_row_that_clears_the_field_asks_and_cancel_saves_nothing(self):
        r = _run("ANSWER = false; timeForm('boiler', 'on', '15:00', ''); const id = await rbSave(RULES[1], false);" + OUT)
        self.assertEqual(r["w"], [])
        self.assertFalse(r["id"])
        self.assertEqual(r["asked"], ["Remove the auto-off of Boiler (30 min)? Without it the channel stays on until something turns it off."])
        self.assertIn("Nothing saved: the auto-off stays.", r["msg"])

    def test_editing_a_row_that_clears_the_field_and_ok_removes_it(self):
        r = _run("timeForm('boiler', 'on', '15:00', '0'); const id = await rbSave(RULES[1], false);" + OUT)
        self.assertEqual(len(r["asked"]), 1)
        self.assertEqual(r["w"][0][2]["inching_sec"], 0)

    def test_an_off_row_leaves_the_auto_off_out_of_the_write(self):
        r = _run("timeForm('boiler', 'off', '20:30', null); const id = await rbSave(null, false);" + OUT)
        self.assertNotIn("inching_sec", r["w"][0][2])                                   # the server keeps it as it is
        self.assertEqual(len(r["w"][0][2]["schedule"]), 2)

    def test_a_bad_minutes_value_is_refused_before_anything_is_sent(self):
        r = _run("timeForm('boiler', 'on', '15:00', '-5'); const id = await rbSave(null, false);" + OUT)
        self.assertEqual(r["w"], [])
        self.assertIn("the auto-off as minutes", r["msg"])


class EditBetweenKinds(unittest.TestCase):
    def test_an_auto_off_edited_into_a_time_rule_stays(self):
        r = _run("timeForm('boiler', 'on', '06:00', '30'); const id = await rbSave(RULES[0], false);" + OUT)
        self.assertEqual([w[1] for w in r["w"]], ["/api/automation/boiler/state"])     # no /api/rules/delete of the inch rule
        self.assertEqual(r["w"][0][2]["inching_sec"], 1800)

    def test_an_auto_off_edited_into_an_off_row_stays_too(self):
        r = _run("timeForm('boiler', 'off', '06:00', null); const id = await rbSave(RULES[0], false);" + OUT)
        self.assertEqual([w[1] for w in r["w"]], ["/api/automation/boiler/state"])
        self.assertNotIn("inching_sec", r["w"][0][2])

    def test_a_time_rule_edited_into_an_auto_off_sends_no_schedule_and_drops_only_its_row(self):
        r = _run("inchForm('lamp', '600'); const id = await rbSave(RULES[2], false);" + OUT)
        self.assertEqual(r["w"][0], ["POST", "/api/automation/lamp/state", {"inching_sec": 600}])
        self.assertEqual(r["w"][1], ["POST", "/api/rules/delete", {"id": "a|lamp/state|sched|07:00|on"}])
        r = _run("inchForm('boiler', '600'); const id = await rbSave(RULES[1], false);" + OUT)
        self.assertEqual(r["w"], [])                                 # that channel has one already: edit that one
        self.assertIn("already exists", r["msg"])

    def test_an_auto_off_moved_to_another_channel_is_one_auto_off_still(self):
        r = _run("inchForm('lamp', '600'); const id = await rbSave(RULES[0], false);" + OUT)
        self.assertEqual(r["w"][0], ["POST", "/api/automation/lamp/state", {"inching_sec": 600}])
        self.assertEqual(r["w"][1], ["POST", "/api/rules/delete", {"id": "a|boiler/state|inch"}])


class ListAndDelete(unittest.TestCase):
    def test_an_on_row_shows_its_channels_auto_off_and_the_sentence_too(self):
        r = _run(r"""
        const T = i18n;
        const off = sched('boiler', '20:30', 'off');
        const t = [ruleTitle(RULES[1]), ruleTitle(RULES[2]), ruleTitle(off)];
        RULES[0].enabled = false; t.push(ruleTitle(RULES[1]));
        t.push(rbSentence({type: 'time', time: '05:30', tgt: 'Boiler', act: 'On', off: 30}, T));
        t.push(rbSentence({type: 'time', time: '05:30', tgt: 'Boiler', act: 'On', off: 0}, T));
        console.log(JSON.stringify(t));
        """)
        self.assertEqual(r[0], "Boiler: on at 15:00, off after 30 min")
        self.assertEqual(r[1], "Lamp: on at 07:00")                  # no auto-off on that channel
        self.assertEqual(r[2], "Boiler: off at 20:30")               # an off row says nothing of it
        self.assertEqual(r[3], "Boiler: on at 15:00")                # its auto-off switched off
        self.assertEqual(r[4], "At 05:30 -> Boiler: On, off after 30 min")
        self.assertEqual(r[5], "At 05:30 -> Boiler: On")

    def _delete(self, rule: str, answer: str):
        return _run(r"""
        ANSWER = %s; const c = ruleCard(%s);
        await c.querySelector('.rule-del').onclick({stopPropagation(){}});
        console.log(JSON.stringify({w: writes(), asked: ASKED}));
        """ % (answer, rule))

    def test_deleting_the_auto_off_names_the_device_and_minutes(self):
        r = self._delete("RULES[0]", "false")
        self.assertEqual(r["asked"], ["Remove the auto-off of Boiler (30 min)? Without it the channel stays on until something turns it off."])
        self.assertEqual(r["w"], [])                                 # Cancel: kept
        r = self._delete("RULES[0]", "true")
        self.assertEqual(r["w"], [["POST", "/api/rules/delete", {"id": "a|boiler/state|inch"}]])

    def test_deleting_a_schedule_row_asks_the_plain_question_and_deletes_the_row_only(self):
        r = self._delete("RULES[1]", "true")
        self.assertTrue(r["asked"][0].startswith("Delete the rule?"))
        self.assertEqual(r["w"], [["POST", "/api/rules/delete", {"id": "a|boiler/state|sched|15:00|on"}]])


class DeviceWindowField(unittest.TestCase):
    def _go(self, dev: str, value: str, answer: str):
        return _run(r"""
        ANSWER = %s; const inp = {value: '%s'};
        await autoOffWrite('/api/automation/%s/state', inp, 'Boiler');
        console.log(JSON.stringify({w: writes(), asked: ASKED, value: inp.value}));
        """ % (answer, value, dev))

    def test_zero_over_a_set_auto_off_asks_and_cancel_puts_it_back(self):
        r = self._go("boiler", "0", "false")
        self.assertEqual(len(r["asked"]), 1)
        self.assertIn("(30 min)", r["asked"][0])
        self.assertEqual(r["w"], [])
        self.assertEqual(r["value"], 1800)

    def test_zero_confirmed_sends_the_auto_off_alone(self):
        r = self._go("boiler", "0", "true")
        self.assertEqual(r["w"], [["POST", "/api/automation/boiler/state", {"inching_sec": 0}]])

    def test_a_new_value_or_a_channel_without_auto_off_asks_nothing(self):
        r = self._go("boiler", "600", "false")
        self.assertEqual(r["asked"], [])
        self.assertEqual(r["w"], [["POST", "/api/automation/boiler/state", {"inching_sec": 600}]])   # no schedule echoed back
        r = self._go("lamp", "0", "false")
        self.assertEqual(r["asked"], [])
        self.assertEqual(r["w"], [["POST", "/api/automation/lamp/state", {"inching_sec": 0}]])


if __name__ == "__main__":
    unittest.main()
