"""The builder's own settings (the sweep's house, a real page): its gear in the header opens a pane with the snap distance,
the fill gap and tile width and the content fit's tunables, each as stored (a value set elsewhere is added to its list);
a change is stored at once and used at once (the snap, the fill, new fit plans asked by the canvas); Esc and a click
outside close it; in Russian and Hebrew its words are translated. Fixtures only; skipped without Chrome."""
import asyncio
import json
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
HERE = ROOT / "plugins" / "devices" / "panels"
IDS = ["bsSnap", "bsFillGap", "bsFillTile", "bsFitPad", "bsFitMin", "bsFitMax", "bsFitLines", "bsFitIcon"]
SETUP = """(async () => {
  const J = (m, u, b) => Home.api(u, {method: m, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)});
  await J('PUT', '/api/panels/esp7/layout', {hw: 'waveshare7', w: 800, h: 480, fit_content: true, widgets: [
    {id: 'l1', type: 'label', x: 10, y: 40, w: 200, h: 54, text: 'TV', fit: true, font: 'text', align: 'center'}]});
  await J('PATCH', '/api/panels/builder-settings', {snap_px: 7});
  return '{}'; })()"""
SPY = """window.__fitPosts = 0; (function(){ const of = window.fetch; window.fetch = function(u, o){
  if(o && o.method === 'POST' && /\\/api\\/panels\\/fit$/.test(String(u))) window.__fitPosts++; return of.apply(this, arguments); }; })();
localStorage.setItem('help.tip', '1'); sessionStorage.setItem('builder.narrow', 'ok');"""
READY = """(async () => { const sleep = ms => new Promise(r => setTimeout(r, ms));
  for(let i = 0; i < 80 && !(typeof layout !== 'undefined' && curPanel && document.querySelector('#typePal .ptype')); i++) await sleep(100);
  await sleep(800); return '{}'; })()"""
STATE = """JSON.stringify((() => { const b = document.getElementById('bsBox'), g = document.getElementById('bsBtn'), r = b.getBoundingClientRect();
  return {shown: !b.hidden && r.width > 0, expanded: g.getAttribute('aria-expanded'), pressed: g.getAttribute('aria-pressed'), words: g.textContent.trim(),
          title: g.title, inHeader: !!g.closest('header'), vals: %s.map(i => document.getElementById(i).value), text: b.textContent.replace(/\\s+/g, ' ').trim(),
          inside: r.right <= innerWidth + 1 && r.left >= -1, bcfg: BCFG, fcfg: FCFG, cfg: fitCfg, posts: window.__fitPosts}; })())""" % json.dumps(IDS)
SET = """(async () => { const s = document.getElementById('%s'); s.value = '%s'; s.dispatchEvent(new Event('change')); await new Promise(r => setTimeout(r, 1500)); return '{}'; })()"""
OPEN = "(async () => { document.getElementById('bsBtn').click(); await new Promise(r => setTimeout(r, 800)); return '{}'; })()"
STORED = """(async () => JSON.stringify({b: await api('GET', '/api/panels/builder-settings'), f: await api('GET', '/api/panels/fill-settings'),
  t: await api('GET', '/api/panels/fit-settings')}))()"""


async def _run(ws_url: str, url: str, safe: bool = False) -> dict:
    import websockets
    out = {}
    base = url.split("?")[0].rstrip("/")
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
            if r.get("exceptionDetails"):
                raise AssertionError(json.dumps(r["exceptionDetails"])[:800] + " IN " + expr[:200])
            return json.loads((r.get("result") or {}).get("value") or "{}")

        async def builder(lang="en"):
            await call("Page.navigate", url=base + "/panel-builder?lang=" + lang + "&panel=esp7")
            await asyncio.sleep(2.5)
            await ev(READY)

        await call("Page.enable")
        await call("Page.addScriptToEvaluateOnNewDocument", source=SPY)
        await call("Emulation.setDeviceMetricsOverride", width=1280, height=900, deviceScaleFactor=1, mobile=False)
        await call("Page.navigate", url=url)
        await asyncio.sleep(5)
        await ev(SETUP)
        await builder()
        out["shut"] = await ev(STATE)
        await ev(OPEN)
        out["open"] = await ev(STATE)
        await ev(SET % ("bsSnap", "10"))
        await ev(SET % ("bsFillGap", "20"))
        out["set"] = await ev(STATE)
        await ev(SET % ("bsFitMin", "16"))
        await ev("(async () => { await new Promise(r => setTimeout(r, 1500)); return '{}'; })()")
        out["fit"] = await ev(STATE)
        out["stored"] = await ev(STORED)
        await ev("(() => { document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})); return '{}'; })()")
        out["esc"] = await ev(STATE)
        await ev("(() => { document.getElementById('bsBtn').click(); document.getElementById('stage').dispatchEvent(new MouseEvent('pointerdown', {bubbles: true})); return '{}'; })()")
        out["outside"] = await ev(STATE)
        await builder()
        await ev(OPEN)
        out["again"] = await ev(STATE)
        out["lang"] = {}
        for lang in ("ru", "he"):
            await builder(lang)
            await ev(OPEN)
            out["lang"][lang] = await ev(STATE)
    return out


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_the_builder_keeps_its_own_settings(monkeypatch):
    import ui_sweep
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    r = ui_sweep.sweep()
    s, o = r["shut"], r["open"]
    assert not s["shown"] and s["expanded"] == "false" and s["inHeader"] and s["words"] == "" and s["title"] == "Builder settings", s   # an icon
    assert o["shown"] and o["inside"] and o["expanded"] == "true" and o["pressed"] == "true", o
    assert o["vals"] == ["7", "10", "180", "8", "12", "800", "2", "40"], o["vals"]       # 7 is not in the list: it is added
    for w in ("Snap distance", "Fill from a room", "gap", "tile width", "Content fit", "padding", "smallest font", "largest font",
              "lines for a name", "icon"):
        assert w in o["text"], (w, o["text"])
    t = r["set"]
    assert t["bcfg"]["snap_px"] == 10 and t["fcfg"]["gap_px"] == 20 and t["vals"][:2] == ["10", "20"], t
    f = r["fit"]
    assert f["cfg"]["min_px"] == 16 and f["posts"] > t["posts"], f                      # the canvas asked its plans again
    st = r["stored"]
    assert st["b"]["snap_px"] == 10 and st["f"]["gap_px"] == 20 and st["t"]["min_px"] == 16, st
    assert not r["esc"]["shown"] and r["esc"]["expanded"] == "false", r["esc"]
    assert not r["outside"]["shown"], r["outside"]
    assert r["again"]["vals"][:5] == ["10", "20", "180", "8", "16"], r["again"]
    words = json.loads((HERE / "i18n.json").read_text(encoding="utf-8"))
    for lang, got in r["lang"].items():
        assert got["title"] == words[lang]["Builder settings"], (lang, got["title"])
        for w in ("Snap distance", "Fill from a room", "Content fit", "smallest font"):
            assert words[lang][w] in got["text"], (lang, w, got["text"])
