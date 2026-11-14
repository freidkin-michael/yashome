"""Rules list filter and grouping, run by node on the page's own functions over a fixture list of 24 rules."""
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


def _rules():
    out = []
    # a 4-button remote in the salon: four rules of one device
    for i, g in enumerate(["1_single", "2_single", "3_single", "4_single"]):
        out.append({"id": f"b|remote|action|{g}", "kind": "binding", "enabled": True,
                    "when": [{"type": "button", "device": "remote", "gesture": g}],
                    "then": [{"type": "device", "device": f"lamp{i}", "action": "toggle"}]})
    # presence sensor: on and off pair in the hall
    for g, a in (("true", "on"), ("false", "off")):
        out.append({"id": f"b|pir|occupancy|{g}", "kind": "binding", "enabled": g == "true",
                    "when": [{"type": "sensor", "device": "pir", "code": "occupancy", "gesture": g}],
                    "then": [{"type": "device", "device": "hall", "action": a}]})
    # schedules on boiler (2) and on lamp0 (1)
    for t in ("07:00", "22:00"):
        out.append({"id": f"a|boiler/1|sched|{t}|on", "kind": "schedule", "enabled": True,
                    "when": [{"type": "time", "times": [{"time": t}]}],
                    "then": [{"type": "device", "device": "boiler", "action": "on"}]})
    out.append({"id": "a|lamp0/1|sched|08:00|on", "kind": "schedule", "enabled": True,
                "when": [{"type": "time"}], "then": [{"type": "device", "device": "lamp0", "action": "on"}]})
    # auto-off on 3 devices
    for d in ("lamp1", "lamp2", "fan"):
        out.append({"id": f"a|{d}/1|inch", "kind": "inching", "enabled": True,
                    "when": [{"type": "state", "device": d}], "then": [{"type": "device", "device": d, "after": 5}]})
    # single triggers with a condition on a sensor in the kitchen
    for i in range(12):
        out.append({"id": f"b|btn{i}|action|single", "kind": "binding", "enabled": True,
                    "when": [{"type": "button", "device": f"btn{i}", "gesture": "single"}],
                    "conditions": [{"device": "kitchen_t", "code": "temperature", "op": ">", "value": 20}] if i == 0 else [],
                    "then": [{"type": "device", "device": "fan" if i % 2 else "lamp1", "action": "toggle"}]})
    return out


class RulesFilter(unittest.TestCase):
    def _run(self, body: str):
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("no node")
        code = "".join(_take(f) for f in ("function ruleDeviceIds(", "function ruleMatches(", "function ruleOwner(",
                                           "function ruleGroups("))
        code += "const RULES = %s;\n" % json.dumps(_rules())
        code += ("const ROOM = {remote: 'Salon', lamp0: 'Salon', lamp1: 'Salon', lamp2: 'Salon', pir: 'Hall', hall: 'Hall',"
                 " boiler: 'Bath', kitchen_t: 'Kitchen', fan: 'Kitchen'};\n"
                 "const roomOf = id => ROOM[id] || '';\n")
        r = subprocess.run([node, "-"], input=code + body, capture_output=True, text=True, timeout=40)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_fixture_size(self):
        self.assertGreaterEqual(len(_rules()), 20)

    def test_filters(self):
        r = self._run(r"""
        const n = f => RULES.filter(x => ruleMatches(x, Object.assign({room: '', device: '', kind: ''}, f), roomOf)).length;
        console.log(JSON.stringify({all: n({}), hall: n({room: 'Hall'}), salon: n({room: 'Salon'}),
          kitchen: n({room: 'Kitchen'}), nobody: n({room: 'Nowhere'}), remote: n({device: 'remote'}),
          sched: n({kind: 'schedule'}), inch: n({kind: 'inching'}), cond: n({device: 'kitchen_t'}),
          both: n({room: 'Salon', kind: 'schedule'}), fan: n({device: 'fan'})}));
        """)
        self.assertEqual(r["all"], 24)
        self.assertEqual(r["hall"], 2)
        self.assertEqual(r["nobody"], 0)
        self.assertEqual(r["remote"], 4)
        self.assertEqual(r["sched"], 3)
        self.assertEqual(r["inch"], 3)
        self.assertEqual(r["cond"], 1)
        self.assertEqual(r["both"], 1)
        self.assertEqual(r["fan"], 7)   # its auto-off and the 6 odd-numbered buttons that drive it
        self.assertGreater(r["salon"], 4)
        self.assertGreater(r["kitchen"], 0)

    def test_groups(self):
        r = self._run(r"""
        const g = ruleGroups(RULES, true), flat = ruleGroups(RULES, false);
        console.log(JSON.stringify({groups: g.filter(x => x.device).map(x => [x.device, x.rules.length]),
          alone: g.filter(x => !x.device).length, total: g.reduce((a, x) => a + x.rules.length, 0),
          flat: flat.length, flatDev: flat.filter(x => x.device).length,
          first: g[0].device}));
        """)
        groups = dict((d, n) for d, n in r["groups"])
        self.assertEqual(groups["remote"], 4)
        self.assertEqual(groups["boiler"], 2)
        self.assertEqual(groups["pir"], 2)
        self.assertEqual(r["total"], 24)       # nothing lost or doubled
        self.assertEqual(r["flat"], 24)
        self.assertEqual(r["flatDev"], 0)
        self.assertEqual(r["first"], "remote")

    def test_single_rule_not_a_group(self):
        r = self._run(r"""
        const g = ruleGroups(RULES.filter(x => x.id === 'a|lamp0/1|sched|08:00|on'), true);
        console.log(JSON.stringify({n: g.length, dev: g[0].device}));
        """)
        self.assertEqual((r["n"], r["dev"]), (1, ""))

    def test_filter_then_group(self):
        r = self._run(r"""
        const f = {room: 'Hall', device: '', kind: ''};
        const g = ruleGroups(RULES.filter(x => ruleMatches(x, f, roomOf)), true);
        console.log(JSON.stringify(g.map(x => [x.device, x.rules.length])));
        """)
        self.assertEqual(r, [["pir", 2]])

    def test_markup_and_setting(self):
        sett = (ROOT / "web/js/35-settings.js").read_text(encoding="utf-8")
        self.assertIn('id="st-rule-group"', sett)
        rules = (ROOT / "web/js/60-rules.js").read_text(encoding="utf-8")
        self.assertIn("rulesGroupOn()", rules)
        self.assertIn("ruleFilterBar()", rules)
        self.assertIn("RULE_FILTER.device = ''", rules)
        self.assertIn("RULE_FILTER.room = ''", rules)
        help_js = (ROOT / "web/js/20-help.js").read_text(encoding="utf-8")
        self.assertIn("settings.rulegroup", help_js)
        self.assertIn("auto.filter", help_js)
        self.assertFalse(re.search(r"[^\x00-\x7f]", rules))


if __name__ == "__main__":
    unittest.main()
