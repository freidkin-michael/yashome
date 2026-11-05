"""The Settings menu of the sweep's house (every shipped plug-in on but webos and cameras, which are off): the menu buttons (page,
text, title, icon), each page (group, title, explanation, tabs) and the Plug-ins list (title, description) as the page draws them
are as pinned in data/settings_menu.json; in Russian the same, every text translated. SETTINGS_MENU_DUMP=<file>: written there."""
import asyncio
import json
import os
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
GOLDEN = ROOT / "tests" / "plugins" / "data" / "settings_menu.json"
CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
RU_SAME = {"Zigbee", "Matter", "Thread", "yashGen", "Android TV"}     # a name Russian keeps as it is
DUMP = """(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms)), q = s => document.querySelector('#stx ' + s), qa = s => [...document.querySelectorAll('#stx ' + s)];
  const sig = s => { let h = 0; for(const c of s || '') h = (h * 31 + c.charCodeAt(0)) >>> 0; return h; };
  openSettings('lang'); await sleep(800);
  const nav = qa('.stx-nav .stx-item').map(b => [b.dataset.pg, b.textContent.trim(), b.title, sig((b.querySelector('svg') || {}).innerHTML)]);
  const pages = [];
  for(const [first] of nav){
    openSettings(first); await sleep(150);
    const sibs = q('.stx-sects').hidden ? [[first, q('.stx-top h2').textContent]] : qa('.stx-sects [data-pg]').map(b => [b.dataset.pg, b.textContent]);
    for(const [id, title] of sibs){
      openSettings(id); await sleep(150);
      pages.push({id, menu: first, group: q('.stx-top h2').textContent, title, expl: q('.stx-top .sub').textContent,
                  tabs: q('.stx-own').hidden ? [] : qa('.stx-own [data-t]').map(b => b.dataset.t + ':' + b.textContent)});
    }
  }
  openSettings('plugins', 'list'); await sleep(1500);
  const plugins = qa('.stx-about').map(d => { const r = d.previousElementSibling.querySelector('.rlabel'), c = r.querySelector('.bindcaption');
    return [r.childNodes[0].textContent, c ? c.textContent : null]; });
  return JSON.stringify({lang: window.I18N_LANG, nav, pages, plugins});
})()"""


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

        await call("Emulation.setDeviceMetricsOverride", width=1280, height=900, deviceScaleFactor=1, mobile=False)
        for lang in ("en", "ru"):
            await call("Page.navigate", url=url)
            await asyncio.sleep(4)
            await call("Runtime.evaluate", expression=f"localStorage.setItem('lang', '{lang}')")
            await call("Page.navigate", url=url)
            await asyncio.sleep(6)
            r = await call("Runtime.evaluate", expression=DUMP, awaitPromise=True, returnByValue=True)
            out[lang] = json.loads((r.get("result") or {}).get("value") or "{}") or {"error": json.dumps(r)[:600]}
    return out


@pytest.mark.skipif(CHROME is None, reason="no Chrome here")
def test_the_settings_menu_is_as_pinned(monkeypatch):
    sys.path.insert(0, str(ROOT / "tests"))
    import ui_sweep
    monkeypatch.setattr(ui_sweep, "_cdp", _run)
    r = ui_sweep.sweep()
    if os.environ.get("SETTINGS_MENU_DUMP"):
        pathlib.Path(os.environ["SETTINGS_MENU_DUMP"]).write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
        pytest.skip("dumped")
    en, ru = r["en"], r["ru"]
    assert en["lang"] == "en" and ru["lang"] == "ru", (en.get("lang"), ru.get("lang"))
    assert json.loads(GOLDEN.read_text(encoding="utf-8")) == {"nav": en["nav"], "pages": en["pages"], "plugins": en["plugins"]}
    def shape(d):                                                 # the same pages, buttons, icons and tabs in both languages
        return [x[0] for x in d["nav"]], [x[3] for x in d["nav"]], [(p["id"], p["menu"], [t.split(":")[0] for t in p["tabs"]]) for p in d["pages"]]
    assert shape(ru) == shape(en) and len(ru["plugins"]) == len(en["plugins"])
    for a, b in [(x[1], y[1]) for x, y in zip(en["nav"], ru["nav"])] + [(x[k], y[k]) for x, y in zip(en["pages"], ru["pages"]) for k in ("title", "expl")] \
            + [(x[k], y[k]) for x, y in zip(en["plugins"], ru["plugins"]) for k in (0, 1)]:
        assert a in RU_SAME or a is None or b != a, f"no Russian text for {a!r}"

