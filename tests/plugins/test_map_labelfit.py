"""The map's name placement (ui/02_plan.js) on fixture rooms: a name never crosses its room's wall, close icons get names that do not overlap."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

SRC = Path(__file__).parent.parent.parent / "plugins" / "tools" / "map" / "ui" / "02_plan.js"
NODE = shutil.which("node")


def _helpers():                                       # the pure block at the top of the plan part
    t = SRC.read_text(encoding="utf-8")
    return t.split("// ---- where a name may lie", 1)[1].split("// ---- the plan ----", 1)[0]

JS = """
const fn = new Function(__HELPERS__ +'; return {labelFit, labelBusy, shortenName, rectInPoly};')();
const room = [{x: 0, y: 0}, {x: 100, y: 0}, {x: 100, y: 60}, {x: 0, y: 60}];     // a room 100 x 60
const sides = (r, w, h) => [
  {n: 'below', rect: {l: (r.l + r.r - w) / 2, t: r.b + 2, r: (r.l + r.r + w) / 2, b: r.b + 2 + h}},
  {n: 'right', rect: {l: r.r + 2, t: (r.t + r.b - h) / 2, r: r.r + 2 + w, b: (r.t + r.b + h) / 2}},
  {n: 'left', rect: {l: r.l - 2 - w, t: (r.t + r.b - h) / 2, r: r.l - 2, b: (r.t + r.b + h) / 2}},
  {n: 'above', rect: {l: (r.l + r.r - w) / 2, t: r.t - 2 - h, r: (r.l + r.r + w) / 2, b: r.t - 2}}];
const out = {};
// an icon at the bottom wall: below would cross it, so the name goes above, inside
const low = {l: 40, t: 44, r: 54, b: 58};
const a = fn.labelFit(sides(low, 30, 10), room, [], []);
out.low = a && a.n;
// two close icons: the second name takes another side than the first
const i1 = {l: 20, t: 20, r: 34, b: 34}, i2 = {l: 40, t: 20, r: 54, b: 34}, taken = [];
const n1 = fn.labelFit(sides(i1, 30, 10), room, [i2], taken); taken.push(n1.rect);
const n2 = fn.labelFit(sides(i2, 30, 10), room, [i1], taken); taken.push(n2.rect);
out.pair = [n1.n, n2.n];
out.apart = !(n1.rect.l < n2.rect.r && n2.rect.l < n1.rect.r && n1.rect.t < n2.rect.b && n2.rect.t < n1.rect.b);
out.inside = [n1, n2].every(n => fn.rectInPoly(n.rect, room));
// no room at all: none
out.none = fn.labelFit(sides({l: 40, t: 24, r: 54, b: 38}, 200, 10), room, [], []);
// a room that is not a rectangle (an L): a name does not lie across the notch
const L = [{x: 0, y: 0}, {x: 100, y: 0}, {x: 100, y: 30}, {x: 50, y: 30}, {x: 50, y: 60}, {x: 0, y: 60}];
out.notch = fn.rectInPoly({l: 40, t: 25, r: 70, b: 35}, L);
// the pane edge and a refusal after a closer look are honoured by the same function the plan uses
out.bounded = fn.labelFit(sides(low, 30, 10), room, [], [], {l: 0, t: 0, r: 100, b: 40});
out.refused = fn.labelFit(sides(low, 30, 10), room, [], [], null, c => c.n === 'above').n;
out.busyWall = fn.labelBusy({l: 90, t: 10, r: 110, b: 20}, room, [], [], null);
out.short = fn.shortenName('Corridor lamp north', t => t.length <= 12);
out.shortNone = fn.shortenName('Corridor lamp', t => false);
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(NODE is None, reason="no node here")
def test_a_name_stays_in_its_room_and_close_icons_get_apart_names():
    r = subprocess.run([NODE, "-"], input=JS.replace("__HELPERS__", json.dumps("//" + _helpers())), capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["low"] in ("right", "above")           # below the icon would cross the bottom wall
    assert out["apart"] and out["inside"]
    assert out["none"] is None                        # too wide for any side of this room
    assert out["notch"] is False
    assert out["bounded"] is None and out["refused"] == "above" and out["busyWall"] is True
    assert out["short"] == "Corridor..." and out["shortNone"] is None
