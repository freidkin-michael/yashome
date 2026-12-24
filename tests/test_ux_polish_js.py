"""UX polish, run by node on the page's own code with stubs: the first-visit pop-up stays clear of the navigation tabs,
a favourite card carries a room caption that Settings can switch off, a card_toggle row has no power glyph, and the
History filter row keeps From and To together."""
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


def _node(src: str) -> dict:
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("no node")
    r = subprocess.run([node, "-"], input=src, capture_output=True, text=True, timeout=40)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


class UxPolish(unittest.TestCase):
    def test_help_pop_clear_of_nav(self):
        code = _take("function helpPopTop(")
        run = r"""
        const btn = {bottom: 40, top: 8};
        const out = {
          navBelow: helpPopTop(btn, 120, 800, 110),     // nav ends at 110: the pop-up starts under it
          noNav: helpPopTop(btn, 120, 800, 0),
          narrow: helpPopTop(btn, 120, 844, 150),
          tight: helpPopTop({bottom: 700, top: 660}, 120, 800, 100)};   // no room below: above the button
        console.log(JSON.stringify(out));
        """
        r = _node(code + run)
        self.assertGreaterEqual(r["navBelow"], 110)
        self.assertEqual(r["noNav"], 46)
        self.assertGreaterEqual(r["narrow"], 150)
        self.assertEqual(r["tight"], 660 - 120 - 6)

    def test_room_caption_and_switch(self):
        code = (re.search(r"const favRoomOn = [^\n]*\n", PAGE).group(0) + _take("function favRoomText("))
        run = r"""
        const store = {};
        const localStorage = {getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = v; }};
        const showName = s => s, ROOMS = [{name: 'Salon', devices: ['lamp']}];
        const a = favRoomText('lamp'), none = favRoomText('other');
        localStorage.setItem('fav.room', '0');
        console.log(JSON.stringify({a, none, off: favRoomText('lamp')}));
        """
        r = _node(code + run)
        self.assertEqual((r["a"], r["none"], r["off"]), ("Salon", "", ""))

    def test_view_only_mode(self):
        code = ("const APP_PAGE = '';\n" + re.search(r"const VIEW_HIDE_TABS = [^\n]*\n", PAGE).group(0)
                + re.search(r"const viewOnlyOn = [^\n]*\n", PAGE).group(0)
                + "let viewUnlocked = false;\n"
                + re.search(r"const viewLocked = [^\n]*\n", PAGE).group(0)
                + re.search(r"const viewTabShown = [^\n]*\n", PAGE).group(0))
        run = r"""
        const store = {};
        const localStorage = {getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = v; }};
        const ids = ['fav', 'p:panels', 'p:ir', 'auto', 'button', 'sensor', 'room:1'];
        const shown = () => ids.filter(viewTabShown);
        const off = shown();
        localStorage.setItem('view.only', '1');
        const on = shown();
        viewUnlocked = true;
        const unlocked = shown();
        console.log(JSON.stringify({off, on, unlocked, kept: store['view.only']}));
        """
        r = _node(code + run)
        self.assertEqual(len(r["off"]), 7)
        self.assertEqual(r["on"], ["fav", "sensor", "room:1"])
        self.assertEqual(len(r["unlocked"]), 7)
        self.assertEqual(r["kept"], "1")

    def test_view_only_markup(self):
        sett = (ROOT / "web/js/35-settings.js").read_text(encoding="utf-8")
        self.assertIn('id="st-view-only"', sett)
        self.assertIn("localStorage.setItem('view.only'", sett)
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="viewlock"', html)
        css = (ROOT / "web/app.css").read_text(encoding="utf-8")
        for sel in ("#add-device-btn", '[data-tb="order"]', "#fav-edit", "#fav-del"):
            self.assertIn("body.viewonly " + sel, css)
        helps = (ROOT / "web/js/20-help.js").read_text(encoding="utf-8")
        self.assertIn("sel: '#st-view-only'", helps)
        self.assertIn("sel: '#viewlock'", helps)

    def test_voice_log_scrolls_the_box_that_scrolls(self):
        src = (ROOT / "plugins/tools/voice/ui.js").read_text(encoding="utf-8")
        i = src.index("function toNewest(")
        code = src[i:src.index("\n  }\n", i) + 4]
        run = r"""
        const md = {scrollHeight: 300, clientHeight: 300, scrollTop: 0, parentElement: {scrollHeight: 9999, clientHeight: 10, scrollTop: 0}};
        const wrap = {scrollHeight: 900, clientHeight: 400, scrollTop: 0, parentElement: md};
        const log = {scrollHeight: 850, clientHeight: 850, scrollTop: 0, parentElement: wrap};
        toNewest(log, md);
        const dialog = {wrap: wrap.scrollTop, log: log.scrollTop, outside: md.parentElement.scrollTop};
        const own = {scrollHeight: 500, clientHeight: 200, scrollTop: 0, parentElement: null};
        toNewest(own, null);
        const page = {scrollHeight: 9999, clientHeight: 10, scrollTop: 0};
        const inner = {scrollHeight: 500, clientHeight: 200, scrollTop: 0, parentElement: page};
        toNewest(inner, null);
        console.log(JSON.stringify({dialog, own: own.scrollTop, page: page.scrollTop}));
        """
        r = _node(code + run)
        self.assertEqual(r["dialog"], {"wrap": 900, "log": 0, "outside": 0})
        self.assertEqual(r["own"], 500)
        self.assertEqual(r["page"], 0)      # no stop: the box itself only, never its ancestors
        self.assertNotIn("q('log').scrollTop", src)

    def test_a_lock_is_closed_and_opened_in_rules_and_history(self):
        rules = (ROOT / "web/js/60-rules.js").read_text(encoding="utf-8")
        i = rules.index("function isLockDev(")
        code = rules[i:rules.index("// human title of a rule", i)]
        hist = (ROOT / "plugins/tools/history/ui.js").read_text(encoding="utf-8")
        j = hist.index("const isLock = ")
        hcode = hist[j:hist.index("a transport answers an object", j)] + "\n"
        hcode = hcode[:hcode.rindex("//")] + ";\n"
        run = r"""
        const i18n = s => s, ACT_LABELS = {on: 'On', off: 'Off'};
        const ACTIONS = [['on', 'On'], ['off', 'Off'], ['toggle', 'Toggle']];
        const COND_OPS = [['<', '<'], ['on', 'on'], ['off', 'off']];
        const BY_ID = {door: {category: 'lock', controls: []}, lamp: {category: 'light', controls: []},
                       odd: {category: 'switch', controls: [{kind: 'switch', code: 'child_lock'}]},
                       bolt: {category: 'switch', controls: [{kind: 'switch', code: 'lock'}]}};
        const dev = id => BY_ID[id], ctl = (id, k) => k;
        """ + hcode + r"""
        console.log(JSON.stringify({
          door: [actWord('on', 'door'), actWord('off', 'door'), onOffWord(true, 'door'), onOffWord(false, 'door')],
          lamp: [actWord('on', 'lamp'), actWord('off', 'lamp'), onOffWord(true, 'lamp'), onOffWord(false, 'lamp')],
          odd: [actWord('on', 'odd', 'state'), actWord('on', 'odd', 'child_lock'), onOffWord(true, 'odd', 'child_lock')],
          bolt: actWord('on', 'bolt', 'lock'), toggle: actWord('toggle', 'door'),
          acts: [actionPairs('rule', 'door', 'state').map(p => p.join('=')), actionPairs('time', 'lamp', 'state').map(p => p.join('=')),
                 actionPairs('time', 'odd', 'child_lock').map(p => p.join('='))],
          ops: [condOpPairs('door', 'state').map(p => p.join('=')), condOpPairs('lamp', 'state').map(p => p.join('='))],
          h: [fmt(true, 'door'), fmt(false, 'door'), fmt(true, 'lamp'), fmt(false, 'lamp'),
              fmt(true, 'odd', 'child_lock'), fmt(true, 'bolt', 'lock')]}));
        """
        r = _node(code + run)
        self.assertEqual(r["acts"], [["on=Close", "off=Open", "toggle=Toggle"], ["on=On", "off=Off"], ["on=On", "off=Off"]])
        self.assertEqual(r["ops"], [["<=<", "on=Locked", "off=Unlocked"], ["<=<", "on=on", "off=off"]])
        self.assertEqual(r["bolt"], "Close")
        self.assertEqual(r["door"], ["Close", "Open", "Locked", "Unlocked"])
        self.assertEqual(r["lamp"], ["On", "Off", "on", "off"])
        self.assertEqual(r["odd"], ["On", "On", "on"])
        self.assertEqual(r["h"], ["Locked", "Unlocked", "on", "off", "on", "Locked"])

    def test_markup(self):
        favs = (ROOT / "web/js/65-favorites.js").read_text(encoding="utf-8")
        self.assertIn("el('div', 'favroom'", favs)
        sett = (ROOT / "web/js/35-settings.js").read_text(encoding="utf-8")
        self.assertIn('id="st-fav-room"', sett)
        cards = (ROOT / "web/js/75-cards.js").read_text(encoding="utf-8")
        row = [x for x in cards.splitlines() if "id=`sw_${d.id}_${s.code}`" in x]
        self.assertTrue(row)
        self.assertNotIn("toggleGlyph", row[0])
        hist = (ROOT / "plugins/tools/history/ui.js").read_text(encoding="utf-8")
        i = hist.index('data-h="range"')
        seg = hist[i:i + 900]
        self.assertLess(seg.index('data-h="since"'), seg.index('data-h="until"'))

    def test_kinds_dropdown_markup(self):
        tabs = (ROOT / "web/js/45-tabs.js").read_text(encoding="utf-8")
        code = (re.search(r"const kindsDropOn = [^\n]*\n", tabs).group(0)
                + tabs[tabs.index("function kindsSelectHtml"):tabs.index("function renderTabs")])
        run = r"""
        const store = {};
        const localStorage = {getItem: k => (k in store ? store[k] : null)};
        const i18n = s => s, escapeHtml = s => String(s);
        const t = [{id: 'light', label: 'Lights'}, {id: 'auto', label: 'Automations'}];
        const on = kindsDropOn();
        const html = kindsSelectHtml(t, x => (x.id === 'light' ? 3 : ''), 'light');
        const none = kindsSelectHtml(t, () => '', 'fav');
        store['nav.kinds.drop'] = '0';
        console.log(JSON.stringify({on, off: kindsDropOn(), html, none}));
        """
        r = _node(code + run)
        self.assertTrue(r["on"])
        self.assertFalse(r["off"])
        self.assertIn('<option value="light" selected>Lights (3)</option>', r["html"])
        self.assertIn('<option value="" selected>All kinds</option>', r["none"])
        sett = (ROOT / "web/js/35-settings.js").read_text(encoding="utf-8")
        self.assertIn("localStorage.setItem('nav.kinds.drop'", sett)

    def test_modal_chrome_markup(self):
        modal = (ROOT / "web/js/80-modal.js").read_text(encoding="utf-8")
        self.assertIn("xb.className = 'closebtn'", modal)              # every window gets Exit at its top (frameDialog)
        self.assertIn("i18n('Exit')", modal)
        self.assertIn("ab.className = 'dlg-btn primary applybtn'", modal)   # and Apply when it declares a form
        self.assertNotIn("i18n('Accept')", modal)                      # no footer Accept / OK that only closes
        self.assertNotIn("okbtn", modal)
        init = (ROOT / "web/js/30-init.js").read_text(encoding="utf-8")
        self.assertIn("e.key === 'Escape' && openModalId", init)
        self.assertIn("if(e.target.id === 'bd') modalExit();", init)   # Esc and the backdrop ask about unsaved changes too
        css = (ROOT / "web/app.css").read_text(encoding="utf-8")
        self.assertNotIn("okbtn", css)
        self.assertNotIn("nocross", css)                               # Exit is the one way out: no setting hides it
        self.assertIn("#md .mfoot .mfdup{display:none!important}", css)   # an own footer's Close / Cancel: Exit does it
        self.assertIn(".modal .head.framed{padding-right:22px}", css)
        self.assertRegex(css, r"\.modal \.head\{padding:20px 120px 14px 22px;flex:none;")
        self.assertEqual(modal.count('<details class="rare"${modalFoldOn() ? \'\' : \' open\'}>'), 2)
        sett = (ROOT / "web/js/35-settings.js").read_text(encoding="utf-8")
        self.assertIn("localStorage.setItem('modal.fold'", sett)
        self.assertNotIn("st-modal-cross", sett)
        helps = (ROOT / "web/js/20-help.js").read_text(encoding="utf-8")
        for sel in ("#st-kinds-drop", "#st-modal-fold", "#md .applybtn", "#md .closebtn"):
            self.assertIn("sel: '%s'" % sel, helps)

if __name__ == "__main__":
    unittest.main()
