"""Thread nodes table, run by node on the plug-in's own ui.js with stubs and fixture nodes: the table markup (name, role,
link bar, status, details on expand), the problem-first sort order, the status words, and the switch that turns the order off."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
UI = ROOT / "plugins/transports/thread/ui.js"
NODES = [
    {"ext": "e1", "name": "kitchen", "role": "router", "border_router": False, "parent": None, "lq": 3, "rssi": -50,
     "links": [{"node": "hall", "rssi": -50, "lq": 3}], "device": None, "label": None},
    {"ext": "e2", "name": "bench", "role": "child", "border_router": False, "parent": "kitchen", "lq": 1, "rssi": -88, "links": [],
     "device": None, "label": None},
    {"ext": "e3", "name": "attic", "role": "child", "border_router": False, "parent": "kitchen", "lq": 3, "rssi": -60, "links": [],
     "device": "attic_dev", "label": None},
    {"ext": "e4", "name": "hall", "role": "router", "border_router": False, "parent": None, "lq": None, "rssi": None, "links": [],
     "device": None, "label": None},
    {"ext": "e5", "name": "cellar", "role": "router", "border_router": False, "parent": None, "lq": 2, "rssi": -75, "links": [],
     "device": None, "label": None},
]
SRC = r"""
const fs = require('fs');
const store = {};
global.window = global; global.localStorage = {getItem: k => k in store ? store[k] : null, setItem: (k, v) => { store[k] = v; }};
global.i18n = (s, ...a) => s.replace(/\{(\d)\}/g, (m, i) => a[+i]);
let reg = null;
global.HomePlugins = {register: o => { reg = o; }};
const NODES = %s;
const DEV = [{id: 'attic_dev', name: 'Attic sensor'}];
global.Home = {escapeHtml: s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'),
  api: async () => ({network: {}, routers: [], nodes: NODES}), devices: () => DEV, reloadDevices: async () => {},
  state: id => ({online: global.ATTIC_ONLINE}), icon: () => '', btnEdit: () => '', can: () => true, toast: () => {}};
(0, eval)(fs.readFileSync(__UI__, 'utf8'));
global.ATTIC_ONLINE = false;
const T = window.ThreadTable, out = {};
const none = () => null;
out.rank = NODES.map(n => T.problemRank(n, n.device ? global.ATTIC_ONLINE : null));
out.order = T.sortNodes(NODES, n => n.device ? false : null, true).map(x => x.n.name);
out.byname = T.sortNodes(NODES, none, false).map(x => x.n.name);
out.first = T.sortNodes(NODES, none, true).map(x => x.n.name);
out.status = [T.nodeStatus(NODES[0], null).text, T.nodeStatus(NODES[0], false).text, T.nodeStatus(dict(NODES[0], {stale: true}), null).text];
function dict(a, b){ return Object.assign({}, a, b); }
out.bar3 = (T.linkBar(NODES[0]).match(/tn-seg on/g) || []).length;
out.bar1 = (T.linkBar(NODES[1]).match(/tn-seg on/g) || []).length;
out.barNone = T.linkBar(NODES[3]).includes('tn-bar');
out.details = T.linkDetails(NODES[0]);
const node = reg.settings.find(s => s.title === 'Nodes');
const box = {isConnected: true, innerHTML: '', querySelector: () => null, querySelectorAll: () => []};
global.ATTIC_ONLINE = false;
node.render(box);
setTimeout(() => {
  out.html = box.innerHTML;
  store['thread.nodes.problems_first'] = '0';
  node.render(box);
  setTimeout(() => { out.htmlOff = box.innerHTML; console.log(JSON.stringify(out)); process.exit(0); }, 50);
}, 50);
"""


@pytest.fixture(scope="module")
def run():
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    r = subprocess.run([node, "-"], input=(SRC % json.dumps(NODES)).replace("__UI__", json.dumps(str(UI))), capture_output=True, text=True, timeout=40)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_rank_and_problem_first_order(run):
    assert run["rank"] == [5, 2, 0, 4, 3]                 # full link last, an unseen card first, weak links by quality
    assert run["order"] == ["attic", "bench", "cellar", "hall", "kitchen"]
    assert run["first"] == ["bench", "cellar", "hall", "attic", "kitchen"]
    assert run["byname"] == ["attic", "bench", "cellar", "hall", "kitchen"]


def test_status_words(run):
    assert run["status"] == ["in network", "not seen for long", "not known yet"]


def test_link_bar(run):
    assert run["bar3"] == 3 and run["bar1"] == 1 and run["barNone"] is False


def test_table_markup_sorted_with_details(run):
    html = run["html"]
    assert "<table" in html and html.count("<tr data-node=") == 5
    for h in ("Name", "Role", "Link", "Status"):
        assert f">{h}</th>" in html
    # attic card is offline: first row, its status in red words; then bench (link 1/3)
    order = [html.index(f'<tr data-node="{i}"') for i in (2, 1, 4, 3, 0)]
    assert order == sorted(order)
    assert "Attic sensor" in html and "not seen for long" in html and "in network" in html
    assert "Link details" in html and "hall: -50 dBm" in html and 'data-tn-sort checked' in html


def test_switch_off_sorts_by_name(run):
    html = run["htmlOff"]
    assert "data-tn-sort checked" not in html and "data-tn-sort" in html
    names = [html.index(f'<tr data-node="{i}"') for i in (2, 1, 4, 3, 0)]
    assert names == sorted(names)
