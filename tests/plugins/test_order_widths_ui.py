"""Order on a room tab in a real page (the sweep's house) holds in three more cases. Right to left (he): the tile lands in the
column it was dropped in, the first column on the right. A phone and a desktop keep their own arrangement: tiles moved on a
phone at 390 px leave the desktop at 1280 px as it stood, and back (after a reload and after a resize across the width). A
focus of the window mid-drag (it reloads the lists) redraws nothing: the drag and the drop stay, the reload comes after Done."""
import asyncio
import json
import pathlib
import shutil
import sys
import time

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
import ui_page  # noqa: E402

CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
DEVS = ["relay_1", "lamp_1", "sweep_ac", "relay_2", "sensor_1"]
TALL = {"relay_1": {"h": 220, "hn": 220, "col": 0, "cn": 0}, "lamp_1": {"h": 220, "hn": 220, "col": 0, "cn": 0}}
SIZES = {**TALL, "sweep_ac": {"w": 2}}
PINNED = {**TALL, "sweep_ac": {"w": 2, "col": 1}, "relay_2": {"col": 3}, "sensor_1": {"col": 4}}   # every desktop tile in its column
POS = """JSON.stringify((() => { const g = document.querySelector('#app .grid.packed'); if(!g) return {};
  const gr = g.getBoundingClientRect(), out = {};
  for(const c of g.children) if(c.dataset.dev){ const r = c.getBoundingClientRect();
    out[c.dataset.dev] = [Math.round(r.left - gr.left), Math.round(r.top - gr.top), Math.round(r.width), Math.round(r.height)]; }
  return out; })())"""


def BOX(target):
    return """JSON.stringify((() => { const b = id => document.querySelector('#app .card[data-dev="' + id + '"]').getBoundingClientRect();
  scrollTo(0, Math.max(0, b('sensor_1').bottom - innerHeight + 20));
  const t = id => { const x = b(id); return [x.left, x.top, x.width, x.height]; }; return {s: t('sensor_1'), b: t('%s')}; })())""" % target


def _send(path, body, method="POST"):
    return ("Home.api(%s, {method: '%s', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(%s)}).then(r => JSON.stringify(r))"
            % (json.dumps(path), method, json.dumps(body)))


async def _run(ws_url: str, url: str, safe: bool = False) -> dict:
    import websockets
    out = {}
    pressed = [0.0]                                             # when the last load's first press was made
    async with websockets.connect(ws_url, max_size=None) as ws:
        n = 0

        async def call(method, **params):
            nonlocal n
            n += 1
            await ws.send(json.dumps({"id": n, "method": method, "params": params}))
            while True:
                m = json.loads(await asyncio.wait_for(ws.recv(), 30))
                if m.get("id") == n:
                    return m.get("result", {})

        async def ev(expr):
            r = await call("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
            return json.loads((r.get("result") or {}).get("value") or "{}")

        async def mouse(kind, x, y):
            await call("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", buttons=0 if kind == "mouseReleased" else 1, clickCount=1)

        async def width(w):
            await call("Emulation.setDeviceMetricsOverride", width=w, height=900, deviceScaleFactor=1, mobile=w < 700)

        async def load(rid, w):
            await width(w)
            await ui_page.goto(call, url, "DASH")
            await mouse("mousePressed", 2, 2)                   # the first press focuses the window
            pressed[0] = time.monotonic()
            await mouse("mouseReleased", 2, 2)
            await ui_page.wait(call, "document.hasFocus()", "the focus of the window")
            await ui_page.settled(call, quiet=300)
            await ev(f"Home.refreshTabs().then(() => {{ document.querySelector('.tab[data-tab=\"room:{rid}\"]').click(); return '{{}}'; }})")
            tiles = " && ".join(f"document.querySelector('#app .grid.packed .card[data-dev=\"{d}\"]')" for d in DEVS)
            await ui_page.wait(call, tiles, "the tiles of the room: " + ", ".join(DEVS))
            await ui_page.settled(call)

        async def order():
            """Order, or Done: every tile is being edited, or none"""
            was = await ev("JSON.stringify({n: document.querySelectorAll('#app .card.editing').length})")
            await ev("(() => { document.querySelector('[data-tb=\"order\"]').click(); return '{}'; })()")
            cards = "document.querySelectorAll('#app .grid.packed .card[data-dev]')"
            await ui_page.wait(call, f"[...{cards}].every(c => c.classList.contains('editing'))" if not was["n"]
                               else "!document.querySelector('#app .card.editing')", "the Order mode switched", soft=True)
            await ui_page.settled(call)

        async def still():
            """two equal reads of the tiles' places, 100 ms apart"""
            a = await ev(POS)
            for _ in range(50):
                await asyncio.sleep(0.1)
                b = await ev(POS)
                if a == b:
                    break
                a = b
            return b

        async def room(name, sizes):
            rid = (await ev(_send("/api/rooms", {"name": name, "devices": DEVS})))["room"]["id"]
            for dev, s in sizes.items():
                await ev(_send("/api/tile_sizes/room%3A" + rid, {"device": dev, **s}, "PUT"))
            return rid

        async def drag(target, mid=None, quiet=False):
            """sensor_1 dragged by the mouse to the top of the target tile; mid() runs halfway; quiet: nothing may follow the drop"""
            box = await ev(BOX(target))
            sx, sy = box["s"][0] + box["s"][2] * 0.4, box["s"][1] + box["s"][3] * 0.5
            tx, ty = box["b"][0] + box["b"][2] * 0.5, box["b"][1] + 12
            await mouse("mousePressed", sx, sy)
            for i in range(1, 11):
                await mouse("mouseMoved", sx + (tx - sx) * i / 10, sy + (ty - sy) * i / 10)
                await asyncio.sleep(0.03)
                if i == 5 and mid:
                    await mid()
            n_sent = await ui_page.sent(call)
            await mouse("mouseReleased", tx, ty)
            if quiet:
                await asyncio.sleep(1.5)  # fixed wait: no list read and no redraw may follow the drop
            await ui_page.wait(call, f"__ui.sent() > {n_sent}", "the save of the new order", timeout=10, soft=True)
            await ui_page.settled(call, quiet=300)
            await still()

        async def sizes(rid):
            return await ev("Home.api('/api/tile_sizes').then(S => JSON.stringify(S['room:%s'] || {}))" % rid)

        await ui_page.install(call)
        await call("Page.addScriptToEvaluateOnNewDocument", source="localStorage.setItem('help.tip', '1')")
        await width(1280)
        await ui_page.goto(call, url, "DASH")

        r = out["widths"] = {}                                  # a phone and a desktop: each its own arrangement
        rid = await room("Widths", PINNED)
        await load(rid, 1280)
        r["d0"] = await ev(POS)
        await load(rid, 390)
        r["p0"] = await ev(POS)
        await order()
        await drag("lamp_1")
        await order()
        r["p1"] = await ev(POS)
        await load(rid, 1280)
        r["d1"] = await ev(POS)
        await order()
        await drag("relay_2")
        await order()
        r["d2"] = await ev(POS)
        await width(390)                                         # a resize across the width, no reload
        await ui_page.settled(call, quiet=300)                   # the repack comes 120 ms after the resize
        r["p2_resize"] = await still()
        await load(rid, 390)
        r["p2"] = await ev(POS)
        await load(rid, 1280)
        r["d2_reload"] = await ev(POS)
        r["sizes"] = await sizes(rid)

        r = out["focus"] = {}                                   # the window gets the focus mid-drag
        rid = await room("Focus", SIZES)
        await load(rid, 1280)
        await asyncio.sleep(max(0, pressed[0] + 3.1 - time.monotonic()))  # fixed wait: the reload ignores a focus within 3 s of the last
        await order()
        await ev("""(() => { window.__lists = 0; const f = window.fetch;
          window.fetch = (u, o) => { if(String(u).includes('/api/devices') && !(o && o.method)) __lists++; return f(u, o); };
          document.querySelector('#app .grid.packed').__mark = 1; return '{}'; })()""")
        r["before"] = await ev(POS)

        async def focus():
            await ev("(() => { window.dispatchEvent(new Event('focus')); return '{}'; })()")
            await asyncio.sleep(1.5)  # fixed wait: no list read and no redraw may follow the focus
            r["mid"] = await ev("""JSON.stringify((() => { const g = document.querySelector('#app .grid.packed');
              const cd = document.querySelector('#app .card[data-dev="sensor_1"]');
              return {same: !!(g && g.__mark), dragging: !!(cd && cd.classList.contains('dragging')), lists: __lists}; })())""")
        await drag("lamp_1", focus, quiet=True)
        r["drop"] = await ev(POS)
        r["drop_lists"] = await ev("JSON.stringify({n: __lists, same: !!document.querySelector('#app .grid.packed').__mark})")
        await order()                                            # Done
        await ui_page.wait(call, "__lists >= 1", "the held reload of the lists", timeout=10, soft=True)
        await ui_page.settled(call, quiet=300)
        r["done"] = await still()
        r["done_lists"] = await ev("JSON.stringify({n: __lists})")
        await load(rid, 1280)
        r["reload"] = await ev(POS)

        r = out["rtl"] = {}                                     # Hebrew: right to left
        rid = await room("Rtl", SIZES)
        await ev("(() => { localStorage.setItem('lang', 'he'); return '{}'; })()")
        await load(rid, 1280)
        r["dir"] = await ev("JSON.stringify({dir: document.documentElement.dir})")
        await order()
        r["before"] = await ev(POS)
        await drag("lamp_1")
        r["drop"] = await ev(POS)
        await order()
        r["done"] = await ev(POS)
        await load(rid, 1280)
        r["reload"] = await ev(POS)
        r["sizes"] = await sizes(rid)
    return out


def _near(a: dict, b: dict) -> bool:
    return a.keys() == b.keys() and all(all(abs(p - q) <= 1 for p, q in zip(a[k], b[k])) for k in a)


def _placed(a: dict, b: dict) -> bool:
    """the same column for every tile and the same order down each column (a card drawn for the other width keeps its height)"""
    down = lambda p: sorted(p, key=lambda k: (p[k][0], p[k][1]))
    return a.keys() == b.keys() and all(a[k][0] == b[k][0] for k in a) and down(a) == down(b)


def _between(pos: dict) -> bool:
    a, b, s = pos["relay_1"], pos["lamp_1"], pos["sensor_1"]
    return s[0] == a[0] == b[0] and a[1] < s[1] < b[1]


@pytest.fixture(scope="module")
def run():
    if CHROME is None:
        pytest.skip("no Chrome here")
    sys.path.insert(0, str(ROOT / "tests"))
    import ui_sweep
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(ui_sweep, "_cdp", _run)
        return ui_sweep.sweep()


def test_right_to_left_a_tile_lands_in_the_column_it_was_dropped_in(run):
    r = run["rtl"]
    assert r["dir"] == {"dir": "rtl"}, r
    assert r["before"]["relay_1"][0] == max(p[0] for p in r["before"].values()), r      # the first column is on the right
    assert r["before"]["sensor_1"] != r["drop"]["sensor_1"], r
    assert _between(r["drop"]), r
    assert r["sizes"]["sensor_1"]["col"] == 0, r
    assert _near(r["done"], r["drop"]) and _near(r["reload"], r["drop"]), r


def test_a_phone_arrangement_leaves_the_desktop_and_back(run):
    r = run["widths"]
    assert r["p0"]["sensor_1"] != r["p1"]["sensor_1"] and _between(r["p1"]), r        # moved on the phone
    assert _near(r["d1"], r["d0"]), r                                                   # the desktop as it stood
    s, t = r["d2"]["sensor_1"], r["d2"]["relay_2"]
    assert s != r["d1"]["sensor_1"] and s[0] == t[0] and s[1] < t[1], r               # moved on the desktop: above relay_2
    assert _near(r["p2"], r["p1"]) and _placed(r["p2_resize"], r["p1"]), r              # the phone as it stood
    assert _near(r["d2_reload"], r["d2"]), r
    assert r["sizes"]["sensor_1"]["col"] == 3 and r["sizes"]["sensor_1"]["cn"] == 0, r


def test_a_focus_mid_drag_keeps_the_drag_and_the_drop(run):
    r = run["focus"]
    assert r["mid"] == {"same": True, "dragging": True, "lists": 0}, r                  # nothing redrawn, the tile still in the hand
    assert r["before"]["sensor_1"] != r["drop"]["sensor_1"] and _between(r["drop"]), r
    assert r["drop_lists"] == {"n": 0, "same": True}, r
    assert r["done_lists"]["n"] >= 1, r                                                 # the held reload ran after Done
    assert _near(r["done"], r["drop"]) and _near(r["reload"], r["drop"]), r
