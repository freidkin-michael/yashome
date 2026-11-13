"""Per-screen views, run by node on the page's own code: the start tab pick, the own-favourites fallback to
the house set, and the edits that touch only this screen's own list."""
import re
import unittest

from tests.test_ux_polish_js import PAGE, ROOT, _node, _take


class ScreenViews(unittest.TestCase):
    def test_start_tab_selection(self):
        code = re.search(r"const startTabPick = [^\n]*\n", PAGE).group(0)
        r = _node(code + r"""
        console.log(JSON.stringify({
          fresh: startTabPick(null, 'room:3'),
          none: startTabPick(null, null),
          empty: startTabPick(null, ''),
          session: startTabPick('sensor', 'room:3')}));
        """)
        self.assertEqual(r, {"fresh": "room:3", "none": "fav", "empty": "fav", "session": "sensor"})

    def test_late_start_tab_keeps_user_pick(self):
        code = re.search(r"const lateTabWins = [^\n]*\n", PAGE).group(0)
        r = _node(code + r"""
        console.log(JSON.stringify({
          untouched: lateTabWins('p:x', null, null, 'p:x'),
          picked: lateTabWins('p:x', 'sensor', 'sensor', 'p:x'),
          stored: lateTabWins('p:x', 'p:x', 'p:x', ''),
          other: lateTabWins('p:x', null, null, 'room:3')}));
        """)
        self.assertEqual(r, {"untouched": True, "picked": False, "stored": True, "other": False})

    def test_favorites_fallback_and_own_edits(self):
        code = (re.search(r"function favEffective\([^\n]*\n", PAGE).group(0) + _take("function favOwnEdit("))
        r = _node(code + r"""
        const house = [{device: 'a', code: 'sw', alias: 'A'}, {device: 'b', code: 'sw', alias: 'B'}];
        const own = [{device: 'c', code: 'sw', alias: 'C'}];
        const add = favOwnEdit(house, 'PUT', '/api/favorites/c/sw', {alias: 'Cc'});
        const del = favOwnEdit(house, 'DELETE', '/api/favorites/a/sw', null);
        const ord = favOwnEdit(house, 'POST', '/api/favorites/reorder', {order: ['b/sw', 'a/sw']});
        const cp = favEffective(house, null, true);
        const isCopy = cp !== house && cp[0] !== house[0];
        cp.push({device: 'z', code: 'sw'}); cp[0].alias = 'changed';
        console.log(JSON.stringify({
          isCopy, houseAfter: house.length, houseAlias: house[0].alias,
          off: favEffective(house, own, false), noOwn: favEffective(house, null, true),
          on: favEffective(house, own, true),
          add: add.list.map(f => f.device), fav: add.resp.favorite.alias,
          del: del.list.map(f => f.device), ord: ord.list.map(f => f.device), houseKept: house.length}));
        """)
        self.assertEqual(len(r["off"]), 2)
        self.assertEqual(len(r["noOwn"]), 2)
        self.assertEqual([f["device"] for f in r["on"]], ["c"])
        self.assertEqual(r["add"], ["a", "b", "c"])
        self.assertEqual(r["fav"], "Cc")
        self.assertEqual(r["del"], ["b"])
        self.assertEqual(r["ord"], ["b", "a"])
        self.assertEqual(r["houseKept"], 2)
        self.assertTrue(r["isCopy"])
        self.assertEqual(r["houseAfter"], 2)
        self.assertEqual(r["houseAlias"], "A")

    def test_settings_controls_have_help(self):
        sett = (ROOT / "web/js/35-settings.js").read_text(encoding="utf-8")
        helps = (ROOT / "web/js/20-help.js").read_text(encoding="utf-8")
        for i in ("st-start", "st-fav-own", "st-fav-reset"):
            self.assertIn('id="%s"' % i, sett)
            self.assertIn("sel: '#%s'" % i, helps)


if __name__ == "__main__":
    unittest.main()
