"""Settings -> All devices -> Forgotten, run by node on the page's own stForgotten with a stub DOM and a fake API: a map
thing of a plug-in that is off (plugin_off) says so and its Forget is greyed; a gone device keeps its live Forget."""
import json
import re
import shutil
import subprocess
import unittest

from tools.webpage import page as _dashboard_page   # index.html with web/app.css and web/js/*.js inline

PAGE = _dashboard_page()


def _take(start: str) -> str:
    """The source from `start` to its closing brace (a function or a const object of the page)."""
    i = PAGE.index(start)
    depth, j = 0, PAGE.index("{", i)
    for k in range(j, len(PAGE)):
        depth += {"{": 1, "}": -1}.get(PAGE[k], 0)
        if depth == 0:
            return PAGE[i:k + 1] + ";\n"
    raise AssertionError(start)


CODE = (re.search(r"const ST_PLUGIN_OFF = [^\n]*\n", PAGE).group(0) + _take("const ST_LEFTOVER = {") + _take("function stForgotten("))
STUBS = r"""
const i18n = s => s, showName = s => s, escapeHtml = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;');
const ROOMS = [], catLabel = w => w, stHere = () => true, openSettings = () => {}, refreshTabs = async () => {}, stToast = () => {};
const el = () => ({innerHTML: '', dataset: {}, querySelectorAll: () => []});
const ITEMS = [{id: 'panel:hall', name: 'panel:hall', data: ['favorite:panel:hall'], kept: [], plugin_off: true},
               {id: 'lamp_9', name: 'Lamp 9', data: ['name-override:lamp_9'], kept: [], plugin_off: false}];
async function api(path){ return {items: ITEMS}; }
"""
RUN = r"""
(async () => {
  const box = {append(x){ this.sc = x; }};
  stForgotten(box);
  await new Promise(r => setTimeout(r, 10));
  const h = box.sc.innerHTML;
  const rows = h.split('<div class="row"').slice(1);
  console.log(JSON.stringify({
    off_says: rows[0].includes(ST_PLUGIN_OFF), off_greyed: /<button class="dlg-btn" disabled title="[^"]*it may come back[^"]*">Forget<\/button>/.test(rows[0]),
    off_no_forget: !rows[0].includes('data-fg='), gone_forget: rows[1].includes('data-fg="lamp_9"') && !rows[1].includes(ST_PLUGIN_OFF)}));
})();
"""


class Forgotten(unittest.TestCase):
    def test_a_map_thing_of_a_plugin_that_is_off_says_so_and_cannot_be_forgotten(self):
        node = shutil.which("node")
        if not node:
            print("SKIPPED: no node - the Forgotten list was not run")
            self.skipTest("no node")
        r = subprocess.run([node, "-"], input=CODE + STUBS + RUN, capture_output=True, text=True, timeout=40)
        self.assertEqual(r.returncode, 0, r.stderr)
        o = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(o, {"off_says": True, "off_greyed": True, "off_no_forget": True, "gone_forget": True})
