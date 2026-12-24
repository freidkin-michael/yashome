"""Order on a room tab in a real page (the sweep's house), at 1280 and 390 px: tiles of mixed sizes (two tall ones pinned to the first
column, a wide one, small ones), the small last tile dragged by the mouse between the two tall ones. After Done the tiles stand
exactly where they stood in Order mode, and so after a reload. The moved tile stands in the room, or stands in another room and
serves this one (it is not in the room's own list): the same both ways."""
import asyncio
import json
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
import ui_page  # noqa: E402

CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
DEVS = ["relay_1", "lamp_1", "sweep_ac", "relay_2"]                   # A (tall), B (tall), wide, small; sensor_1 (small) is the one moved
SIZES = {"relay_1": {"h": 220, "hn": 220, "col": 0, "cn": 0}, "lamp_1": {"h": 220, "hn": 220, "col": 0, "cn": 0}, "sweep_ac": {"w": 2}}
CASES = [(w, served) for w in (1280, 390) for served in (False, True)]
POS = """JSON.stringify((() => { const g = document.querySelector('#app .grid.packed'); if(!g) return {};
  const gr = g.getBoundingClientRect(), out = {};
  for(const c of g.children) if(c.dataset.dev){ const r = c.getBoundingClientRect();
    out[c.dataset.dev] = [Math.round(r.left - gr.left), Math.round(r.top - gr.top), Math.round(r.width), Math.round(r.height)]; }
  return out; })())"""
BOX = """JSON.stringify((() => { const b = id => document.querySelector('#app .card[data-dev="' + id + '"]').getBoundingClientRect();
  scrollTo(0, Math.max(0, b('sensor_1').bottom - innerHeight + 20));       // a phone: the moved tile and the target both in view
  const t = id => { const x = b(id); return [x.left, x.top, x.width, x.height]; }; return {s: t('sensor_1'), b: t('lamp_1')}; })())"""


def _send(path, body, method="POST"):
    return ("Home.api(%s, {method: '%s', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(%s)}).then(r => JSON.stringify(r))"
            % (json.dumps(path), method, json.dumps(body)))


async def _run(ws_url: str, url: str, safe: bool = False) -> dict:
    import websockets
    out = {}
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

        async def load(rid):
            await ui_page.goto(call, url, "DASH")
            await mouse("mousePressed", 2, 2)                   # the first press focuses the window: its reload of the lists comes now, not mid-drag
            await mouse("mouseReleased", 2, 2)
            await ui_page.wait(call, "document.hasFocus()", "the focus of the window")
            await ui_page.settled(call, quiet=300)
            await ev(f"Home.refreshTabs().then(() => {{ document.querySelector('.tab[data-tab=\"room:{rid}\"]').click(); return '{{}}'; }})")
            tiles = " && ".join(f"document.querySelector('#app .grid.packed .card[data-dev=\"{d}\"]')" for d in DEVS + ["sensor_1"])
            await ui_page.wait(call, tiles, "the tiles of the room: " + ", ".join(DEVS + ["sensor_1"]))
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

        await ui_page.install(call)
        await call("Page.addScriptToEvaluateOnNewDocument", source="localStorage.setItem('help.tip', '1')")
        for w, served in CASES:
            r = out[f"{w}{' served' if served else ''}"] = {}
            await call("Emulation.setDeviceMetricsOverride", width=w, height=900, deviceScaleFactor=1, mobile=w < 700)
            await ui_page.goto(call, url, "DASH")
            rid = (await ev(_send("/api/rooms", {"name": f"Order {w}{' s' if served else ''}", "devices": DEVS + ([] if served else ["sensor_1"])})))["room"]["id"]
            if served:                                          # it stands in another room and serves this one
                await ev(_send("/api/rooms", {"name": f"Stands {w}", "devices": ["sensor_1"]}))
            await ev(_send("/api/devices/sensor_1/serves", {"room": rid if served else ""}, "PUT"))
            for dev, s in SIZES.items():
                await ev(_send("/api/tile_sizes/room%3A" + rid, {"device": dev, **s}, "PUT"))
            await load(rid)
            await order()
            r["before"] = await ev(POS)
            box = await ev(BOX)
            sx, sy = box["s"][0] + box["s"][2] * 0.4, box["s"][1] + box["s"][3] * 0.5
            tx, ty = box["b"][0] + box["b"][2] * 0.3, box["b"][1] + 12   # the top of the lower tall tile, left of its centre: before it
            await mouse("mousePressed", sx, sy)
            for i in range(1, 11):
                await mouse("mouseMoved", sx + (tx - sx) * i / 10, sy + (ty - sy) * i / 10)
                await asyncio.sleep(0.03)
            n_sent = await ui_page.sent(call)
            await mouse("mouseReleased", tx, ty)
            await ui_page.wait(call, f"__ui.sent() > {n_sent}", "the save of the new order", timeout=10, soft=True)
            await ui_page.settled(call, quiet=300)
            r["drop"] = await still()
            await order()                                        # Done
            r["done"] = await ev(POS)
            r["editing"] = await ev("JSON.stringify({n: document.querySelectorAll('#app .card.editing').length})")
            await load(rid)
            r["reload"] = await ev(POS)
            r["house"] = await ev(f"Home.api('/api/rooms').then(R => JSON.stringify(R.find(x => x.id === '{rid}')))")
    return out


def _near(a: dict, b: dict) -> bool:
    return a.keys() == b.keys() and all(all(abs(p - q) <= 1 for p, q in zip(a[k], b[k])) for k in a)


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_a_tile_moved_in_order_mode_stays_after_done_and_a_reload(monkeypatch):
    sys.path.insert(0, str(ROOT / "tests"))
    import ui_sweep
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    out = ui_sweep.sweep()
    assert len(out) == len(CASES), out
    for case, r in out.items():
        assert sorted(r["before"]) == sorted(DEVS + ["sensor_1"]), (case, r)
        a, b, s = r["drop"]["relay_1"], r["drop"]["lamp_1"], r["drop"]["sensor_1"]
        assert r["before"]["sensor_1"] != s, (case, r)                               # it did move
        assert s[0] == a[0] == b[0] and a[1] < s[1] < b[1], (case, r)                # between the two tall ones, in their column
        assert r["editing"] == {"n": 0}, (case, r)
        assert _near(r["done"], r["drop"]), (case, r)                                # Done: no tile jumps
        assert _near(r["reload"], r["drop"]), (case, r)                              # a reload: the same
        if "served" in case:
            assert "sensor_1" not in r["house"]["devices"] and "sensor_1" in r["house"]["serves"], (case, r)
        else:                                                                         # the room's own list keeps the order too
            assert r["house"]["devices"].index("sensor_1") < r["house"]["devices"].index("lamp_1"), (case, r)
