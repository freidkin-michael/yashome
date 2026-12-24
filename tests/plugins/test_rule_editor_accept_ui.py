"""The rule editor in a real page (the sweep's temp house, fixtures only): Apply and Exit in the head, no Save in the body and no footer,
Apply on only with a change (edit) or a complete rule (new), Apply saves and stays, Exit closes (asking while something is unsaved),
a refused save keeps the window, 1280 and 390 wide, from the tab, a device window and the map popup, an old Close button setting off. Nothing here touches a real device: the house
is a copy (plus a wall button, two NFC tags, a second sensor and eight sockets), its broker unreachable."""
import asyncio
import json
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
import ui_page  # noqa: E402
import ui_sweep  # noqa: E402

HELPER = """(() => {
  const of = window.fetch.bind(window);
  window.fetch = (u, o) => {
    const m = ((o && o.method) || 'GET').toUpperCase();
    if(m !== 'GET' && /\\/api\\/(bindings|automation|rules)/.test(String(u))){
      T.log.push(m + ' ' + String(u).split('?')[0]);
      if(T.fail) return Promise.resolve(new Response(JSON.stringify({detail: 'refused by the test'}), {status: 400}));
    }
    return of(u, o);
  };
  const T = window.T = {
    log: [], fail: false, saved: {},
    sleep: ms => new Promise(r => setTimeout(r, ms)),
    el: s => (s[0] === '.' || s[0] === '#') ? document.querySelector(s) : document.getElementById(s),
    fire: (e, t) => e.dispatchEvent(new Event(t, {bubbles: true})),
    set(id, v){ const e = T.el(id); e.value = v; T.fire(e, 'input'); T.fire(e, 'change'); },
    val: id => T.el(id).value,
    other(id){ const o = [...T.el(id).options || []].map(x => x.value).find(v => v !== T.el(id).value); return o; },
    m(id){ const o = T.other(id); if(o === undefined) return false; T.saved[id] = T.val(id); T.set(id, o); return true; },
    mv(id, v){ T.saved[id] = T.val(id); T.set(id, v); return true; },
    r(id){ if(!(id in T.saved)) return false; T.set(id, T.saved[id]); delete T.saved[id]; return true; },
    md(id, ...deps){ T.saved['@' + id] = deps.map(d => [d, T.val(d)]); return T.m(id); },
    rd(id){ if(!T.r(id)) return false; for(const [d, v] of T.saved['@' + id] || []) T.set(d, v); delete T.saved['@' + id]; return true; },
    chk(id){ const e = T.el(id); e.checked = !e.checked; T.fire(e, 'input'); T.fire(e, 'change'); return true; },
    click(e){ if(!e) return false; e.click(); return true; },
    pick(id){ const e = T.el(id), o = e && [...e.options].find(x => x.value); if(!o) return false; T.set(id, o.value); return true; },
    acc: () => { const b = document.querySelector('#md .applybtn'); return b ? b.disabled : null; },
    // Apply (the window stays: T.stayed), then Exit: nothing is left unsaved, so no question
    async save(){ let m = __ui.mark(); const n = T.log.length; T.el('#md .applybtn').click(); await T.sent(n, m); T.stayed = Home.modalId(); T.asked = 0;
                  m = __ui.mark(); document.querySelector('#md .closebtn').click(); await __ui.settled({since: m}); T.asked = document.querySelectorAll('.askbd').length; },
    // a request beyond the `n` logged, then everything begun after the mark `m`; when none comes the assertions on the log report it
    async sent(n, m){ await __ui.until(() => T.log.length > n, 'a request to save', {ms: 5000, soft: true}); await __ui.settled({since: m}); },
    // Exit with changes: the question, then Don't save
    async drop(){ document.querySelector('#md .closebtn').click(); await T.sleep(200);   /* # fixed wait: nothing may be sent */
                  const q = document.querySelector('.askbd [data-ask=drop]');
                  T.asked = q ? 1 : 0; if(q) q.click(); await T.sleep(300); },            /* # fixed wait: nothing may be sent */
    settle: () => __ui.synced(),
    async del(id){      // through the app's own delete button, so the request carries the page's sign-in
      const r = (await Home.rules()).find(x => x.id === id); if(!r) return false;
      const m = __ui.mark(), n = T.log.length;
      const c = window.confirm; window.confirm = () => true; Home.ruleCard(r).querySelector('.rule-del').click(); window.confirm = c;
      await T.sent(n, m); await Home.rules(); T.take(); return true;
    },
    shown: sel => document.getElementById('bd').classList.contains('show') && document.querySelector(sel),
    async close(){ Home.closeModal(); await __ui.synced(); },
    // the rule editor that `act` opens, filled
    async editor(act){
      const m = __ui.mark(); act(); await __ui.until(() => T.shown('#md .applybtn'), 'the rule editor'); await __ui.settled({since: m});
    },
    // a device's window with its list of rules
    async win(dev){
      const m = __ui.mark(); Home.openDevice(dev);
      await __ui.until(() => Home.modalId() === dev && T.shown('#md .devrule-new'), 'the window of ' + dev);
      await __ui.settled({since: m});
    },
    take(){ const l = T.log.slice(); T.log.length = 0; return l; },
    tab: () => Home.activeTab(),
    modal: () => Home.modalId(),
    async fromDevice(dev, test){
      for(let i = 0; i < 12; i++){
        await T.close(); await T.win(dev);
        const bs = [...document.querySelectorAll('#md .devrule-edit')];
        if(i >= bs.length) return false;
        const m = __ui.mark(); bs[i].click();
        await __ui.until(() => T.shown('#md .applybtn'), 'the rule editor', {ms: 5000, soft: true});
        await __ui.settled({since: m});
        if(document.querySelector('#md .applybtn') && test()) return true;
      }
      return false;
    },
    async fromCard(rule){ await T.close(); await T.editor(() => Home.ruleCard(rule).querySelector('.rule-main').click()); return true; },
    async rule(kind){
      const all = await Home.rules();
      const mine = r => !r.id.startsWith('a|lamp/state|');     // the fixture's own rows name a device the editor does not list
      const pick = {sensor: r => r.id.startsWith('b|sensor_1|motion|'), noend: r => r.id.startsWith('b|sensor_1|motion|false'),
                    time: r => r.id.includes('|sched|'), deviceon: r => r.id.endsWith('|inch'),
                    button: r => r.when[0].device === BTN, plugin: r => r.when[0].device === 'nfc'}[kind];
      return all.find(r => mine(r) && pick(r));
    },
  };
  return 1;
})()""".replace("BTN", "'sweep-btn'")

HEAD = """JSON.stringify((() => { const md = document.getElementById('md'), h = md.querySelector(':scope > .head');
  const a = md.querySelector('.applybtn'), c = md.querySelector('.closebtn'), t = h.querySelector('h2');
  const r = e => { const b = e.getBoundingClientRect(); return [b.left, b.top, b.right, b.bottom]; };
  const hit = (p, q) => p[0] < q[2] && q[0] < p[2] && p[1] < q[3] && q[1] < p[3];
  const m = r(md), seen = e => { const b = e.getBoundingClientRect(), s = getComputedStyle(e); return b.width > 0 && b.height > 0 && s.display !== 'none' && s.visibility !== 'hidden'; };
  return {inHead: h.contains(a) && h.contains(c), save: !!document.getElementById('rb-save'), foot: md.querySelectorAll('.mfoot').length,
          ok: md.querySelectorAll('[data-mf=ok]').length, shown: seen(a) && seen(c),
          inside: [a, c].every(e => { const x = r(e); return x[0] >= m[0] - 1 && x[2] <= m[2] + 1 && x[1] >= m[1] - 1 && x[3] <= m[3] + 1; }),
          overlap: hit(r(a), r(t)) || hit(r(c), r(t)) || hit(r(a), r(c)), hscroll: md.scrollWidth > md.clientWidth,
          pscroll: document.documentElement.scrollWidth > innerWidth, aText: a.textContent, cText: c.textContent,
          check: !!document.getElementById('rb-check') && seen(document.getElementById('rb-check')), topClose: [...md.querySelectorAll('.closebtn')].filter(seen).length,
          col: [a, c].map(e => { const s = getComputedStyle(e); return [s.color, s.backgroundColor]; }), mdBg: getComputedStyle(md).backgroundColor}; })())"""

# every kind of change: (label, mutate, revert); each one must really change the form (a mutate answers false when it cannot)
CHANGES = {
    "sensor": [
        ("trigger device", "T.md('rb-sdev', 'rb-scode', 'rb-sedge')", "T.rd('rb-sdev')"),
        ("edge", "T.m('rb-sedge')", "T.r('rb-sedge')"),
        ("target", "T.m('rb-atgt')", "T.r('rb-atgt')"),
        ("action", "T.m('rb-aact')", "T.r('rb-aact')"),
        ("duration", "T.mv('rb-for', '5')", "T.r('rb-for')"),
        ("end off", "T.chk('rb-end-on')", "T.chk('rb-end-on')"),
        ("end delay", "T.mv('rb-end-delay', '3')", "T.r('rb-end-delay')"),
        ("end action", "T.m('rb-end-act')", "T.r('rb-end-act')"),
        ("window on", "T.chk('rb-tw-on')", "T.chk('rb-tw-on')"),
        ("window time", "T.mv('rb-tw-from', '21:30')", "T.r('rb-tw-from')"),
        ("window day", "T.click(T.el('#rb-twin .rb-day'))", "T.click(T.el('#rb-twin .rb-day'))"),
        ("condition add", "T.click(T.el('#rb-addcond'))", "T.click([...document.querySelectorAll('.rb-del')].pop())"),
        ("condition edit", "T.click(T.el('#rb-addcond')) && T.mv('.rb-cond-row .rbc-val', '5')", "T.click([...document.querySelectorAll('.rb-del')].pop())"),
    ],
    "noend": [
        ("trigger device", "T.md('rb-sdev', 'rb-scode', 'rb-sedge')", "T.rd('rb-sdev')"),
        ("edge", "T.m('rb-sedge')", "T.r('rb-sedge')"),
        ("target", "T.m('rb-atgt')", "T.r('rb-atgt')"),
        ("action", "T.m('rb-aact')", "T.r('rb-aact')"),
        ("duration", "T.mv('rb-for', '5')", "T.r('rb-for')"),
        ("end on", "T.chk('rb-end-on')", "T.chk('rb-end-on')"),
        ("end on and delay", "T.chk('rb-end-on') && T.mv('rb-end-delay', '3')", "(T.r('rb-end-delay'), T.chk('rb-end-on'))"),
        ("window on", "T.chk('rb-tw-on')", "T.chk('rb-tw-on')"),
        ("window time", "T.mv('rb-tw-from', '21:30')", "T.r('rb-tw-from')"),
        ("window day", "T.click(T.el('#rb-twin .rb-day'))", "T.click(T.el('#rb-twin .rb-day'))"),
        ("condition add", "T.click(T.el('#rb-addcond'))", "T.click([...document.querySelectorAll('.rb-del')].pop())"),
        ("condition edit", "T.click(T.el('#rb-addcond')) && T.mv('.rb-cond-row .rbc-val', '5')", "T.click([...document.querySelectorAll('.rb-del')].pop())"),
    ],
    "button": [
        ("device", "T.md('rb-bdev', 'rb-bgest')", "T.rd('rb-bdev')"),
        ("gesture", "T.m('rb-bgest')", "T.r('rb-bgest')"),
        ("target", "T.m('rb-atgt')", "T.r('rb-atgt')"),
        ("action", "T.m('rb-aact')", "T.r('rb-aact')"),
        ("window on", "T.chk('rb-tw-on')", "T.chk('rb-tw-on')"),
        ("window on and time", "T.chk('rb-tw-on') && T.mv('rb-tw-from', '21:30')", "(T.r('rb-tw-from'), T.chk('rb-tw-on'))"),
        ("condition add", "T.click(T.el('#rb-addcond'))", "T.click([...document.querySelectorAll('.rb-del')].pop())"),
        ("condition edit", "T.click(T.el('#rb-addcond')) && T.mv('.rb-cond-row .rbc-val', '5')", "T.click([...document.querySelectorAll('.rb-del')].pop())"),
    ],
    "plugin": [
        ("gesture", "T.m('rb-bgest')", "T.r('rb-bgest')"),
        ("target", "T.m('rb-atgt')", "T.r('rb-atgt')"),
        ("action", "T.m('rb-aact')", "T.r('rb-aact')"),
        ("window on", "T.chk('rb-tw-on')", "T.chk('rb-tw-on')"),
        ("window on and time", "T.chk('rb-tw-on') && T.mv('rb-tw-from', '21:30')", "(T.r('rb-tw-from'), T.chk('rb-tw-on'))"),
        ("condition add", "T.click(T.el('#rb-addcond'))", "T.click([...document.querySelectorAll('.rb-del')].pop())"),
        ("condition edit", "T.click(T.el('#rb-addcond')) && T.mv('.rb-cond-row .rbc-val', '5')", "T.click([...document.querySelectorAll('.rb-del')].pop())"),
    ],
    "time": [
        ("time", "T.mv('rb-time', '09:15')", "T.r('rb-time')"),
        ("day", "T.click(T.el('#rb-tfields .rb-day'))", "T.click(T.el('#rb-tfields .rb-day'))"),
        ("target", "T.m('rb-atgt')", "T.r('rb-atgt')"),
        ("action", "T.m('rb-aact')", "T.r('rb-aact')"),
    ],
    "deviceon": [
        ("after", "T.mv('rb-after', '9')", "T.r('rb-after')"),
        ("device", "T.m('rb-odev')", "T.r('rb-odev')"),
    ],
}
FINAL = {"sensor": "const want = '10:45'; T.m('rb-aact')", "noend": "const want = '10:45'; T.m('rb-aact')",
         "button": "const want = '10:45'; T.m('rb-aact')", "plugin": "const want = '10:45'; T.m('rb-aact')",
         "time": "const want = T.val('rb-time') === '10:45' ? '11:15' : '10:45'; T.mv('rb-time', want)",
         "deviceon": "const want = T.val('rb-after') === '11' ? '12' : '11'; T.mv('rb-after', want)"}
OPENED = {"sensor": "T.val('rb-scode') === 'motion' && T.val('rb-sedge') === 'true' && T.el('rb-end-on').checked",
          "noend": "T.val('rb-scode') === 'motion' && T.val('rb-sedge') === 'false' && !T.el('rb-end-on').checked",
          "button": "T.val('rb-ttype') === 'button' && T.val('rb-bdev') === 'sweep-btn'", "plugin": "T.val('rb-ttype') === 'nfc' && T.val('rb-bdev') === 'nfc'",
          "time": "T.el('rb-time')", "deviceon": "!!T.el('rb-after')"}
DEVICE = {"sensor": "'sensor_1'", "noend": "'sensor_1'", "button": "'sweep-btn'", "plugin": "'nfc'", "time": "(await T.rule('time')).then[0].device", "deviceon": "(await T.rule('deviceon')).then[0].device"}


async def _run(ws_url, url, safe=False):
    import websockets
    out = {}
    async with websockets.connect(ws_url, max_size=None) as ws:
        n = 0

        async def call(method, **params):
            nonlocal n
            n += 1
            await ws.send(json.dumps({"id": n, "method": method, "params": params}))
            while True:
                m = json.loads(await asyncio.wait_for(ws.recv(), 60))
                if m.get("id") == n:
                    return m.get("result", {})

        async def ev(expr):
            r = await call("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
            if r.get("exceptionDetails"):
                return {"js_error": json.dumps(r["exceptionDetails"])[:400], "expr": expr[:200]}
            v = (r.get("result") or {}).get("value")
            return json.loads(v) if isinstance(v, str) else v

        def js(body):                                   # an async body that answers a JSON value
            return "(async () => JSON.stringify(await (async () => {" + body + "})()))()"
        async def redrawn():                            # after a change of the width or the colours
            await ui_page.frames(call)
            await ui_page.settled(call)

        await ui_page.install(call)
        await call("Page.addScriptToEvaluateOnNewDocument", source="localStorage.setItem('help.tip', '1')")
        await call("Emulation.setDeviceMetricsOverride", width=1280, height=900, deviceScaleFactor=1, mobile=False)
        await ui_page.goto(call, url, "DASH")
        await call("Runtime.evaluate", expression=HELPER)

        # new rules, one per entry point: the tab's + New rule, a device window's + New rule, Home.newRule(preset)
        out["new_a"] = await ev(js("""
          Home.closeModal(); const m = __ui.mark(); Home.openTab('auto'); await __ui.settled({since: m});
          const nb = await __ui.until(() => [...document.querySelectorAll('#rb-new')].find(b => b.offsetWidth > 0), '+ New rule');
          await T.editor(() => nb.click());
          const r = {open: T.acc()};
          T.set('rb-ttype', 'sensor'); T.set('rb-sdev', 'sensor_1'); T.set('rb-scode', 'motion'); r.dev = 'sensor_1'; r.code = T.val('rb-scode'); await T.settle(); r.noTarget = T.acc();
          T.pick('rb-atgt'); await T.settle(); r.limit = T.acc();
          T.take(); await T.save();
          r.msg = (T.el('rb-msg') || {}).textContent; r.log = T.take(); r.modal = T.modal(); r.stayed = T.stayed; r.asked = T.asked; r.tab = T.tab(); return r;"""))
        out["new_b"] = await ev(js("""
          await T.close();
          await T.del('b|sensor_1|motion|true'); await T.win('sensor_1');
          const before = document.querySelectorAll('#md .devrule').length;
          await T.editor(() => document.querySelector('#md .devrule-new').click());
          const r = {before};
          T.set('rb-scode', 'motion'); T.set('rb-sedge', 'false'); r.code = T.val('rb-scode'); r.numeric = T.el('rb-sthr').style.display !== 'none';
          r.noTarget = T.acc(); T.pick('rb-atgt'); await T.settle(); r.limit = T.acc();
          T.take(); await T.save();
          r.log = T.take(); r.modal = T.modal(); r.stayed = T.stayed; r.asked = T.asked; r.after = document.querySelectorAll('#md .devrule').length; return r;"""))
        out["new_c"] = await ev(js("""
          await T.close();
          await T.del('b|sensor_1|motion|false');
          await T.editor(() => Home.newRule({type: 'sensor', as: 'trigger', device: 'sensor_1'}));
          const r = {};
          T.set('rb-scode', 'motion'); await T.settle(); r.noTarget = T.acc(); T.pick('rb-atgt'); await T.settle(); r.complete = T.acc();
          T.take(); await T.save();
          r.log = T.take(); r.modal = T.modal(); r.stayed = T.stayed; r.asked = T.asked; return r;"""))
        out["new_time"] = await ev(js("""
          await T.editor(() => Home.newRule());
          T.set('rb-ttype', 'time'); T.pick('rb-atgt'); await T.settle(); const r = {open: T.acc()};
          T.set('rb-time', ''); await T.settle(); r.empty = T.acc();
          T.set('rb-time', '7pm'); await T.settle(); r.bad = T.acc();
          T.set('rb-time', '07:30'); await T.settle(); r.good = T.acc();
          T.take(); await T.save();
          r.log = T.take(); r.modal = T.modal(); r.stayed = T.stayed; r.asked = T.asked; return r;"""))
        out["new_deviceon"] = await ev(js("""
          await T.editor(() => Home.newRule());
          T.set('rb-ttype', 'deviceon'); T.pick('rb-atgt'); T.pick('rb-odev'); await T.settle(); const r = {open: T.acc()};
          T.set('rb-after', '0'); await T.settle(); r.zero = T.acc();
          T.set('rb-after', '5'); await T.settle(); r.good = T.acc();
          T.take(); await T.save();
          r.log = T.take(); r.modal = T.modal(); r.stayed = T.stayed; r.asked = T.asked; return r;"""))
        out["new_button"] = await ev(js("""
          await T.editor(() => Home.newRule());
          T.set('rb-ttype', 'button'); T.set('rb-bdev', 'sweep-btn'); T.pick('rb-bgest'); await T.settle();
          const r = {dev: T.val('rb-bdev'), open: T.acc()};
          T.pick('rb-atgt'); await T.settle(); r.ok = T.acc();
          T.take(); await T.save();
          r.log = T.take(); r.modal = T.modal(); r.stayed = T.stayed; r.asked = T.asked; return r;"""))
        out["new_plugin"] = await ev(js("""
          await T.close(); await T.editor(() => Home.newRule({trigger: 'nfc'}));
          const r = {tt: T.val('rb-ttype'), dev: T.val('rb-bdev'), open: T.acc()};
          T.pick('rb-bgest'); T.pick('rb-atgt'); await T.settle(); r.ok = T.acc();
          T.take(); await T.save();
          r.log = T.take(); r.modal = T.modal(); r.stayed = T.stayed; r.asked = T.asked; return r;"""))
        out["rules"] = await ev(js("return (await Home.rules()).map(r => r.id);"))

        # the head at 1280 and 390, a new rule and an edit
        for w in (1280, 390):
            await call("Emulation.setDeviceMetricsOverride", width=w, height=800, deviceScaleFactor=1, mobile=w < 600)
            await redrawn()
            await ev(js("await T.close(); await T.editor(() => Home.newRule({type: 'sensor', as: 'trigger', device: 'sensor_1'})); return 1;"))
            out[f"head_new@{w}"] = await ev(HEAD)
            await ev(js("await T.close(); await T.fromCard(await T.rule('sensor')); return 1;"))
            out[f"head_edit@{w}"] = await ev(HEAD)
            await call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "light"}])
            await redrawn()
            out[f"head_light@{w}"] = await ev(HEAD)
            await call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "dark"}])
            await redrawn()
        await call("Emulation.setDeviceMetricsOverride", width=1280, height=900, deviceScaleFactor=1, mobile=False)

        # edit: each kind of change enables Apply and the revert disables it; a final save
        for kind in ("sensor", "noend", "time", "deviceon", "button", "plugin"):
            if kind == "noend":              # the rule that ends on 'false' blocks a rule of its own: swap it for one without an end
                out["mk_noend"] = await ev(js("""
                  await T.close(); await T.del('b|sensor_1|motion|true');
                  await T.editor(() => Home.newRule({type: 'sensor', as: 'trigger', device: 'sensor_1'}));
                  T.set('rb-scode', 'motion'); T.set('rb-sedge', 'false'); T.pick('rb-atgt'); await T.settle();
                  if(T.el('rb-end-on').checked) T.chk('rb-end-on');
                  await T.settle(); T.take(); await T.save();
                  return {log: T.take(), modal: T.modal(), stayed: T.stayed, asked: T.asked};"""))
            for entry in ("card", "device"):
                key = f"edit_{kind}_{entry}"
                if entry == "card":
                    opened = await ev(js(f"await T.fromCard(await T.rule('{kind}')); return T.el('#md .applybtn') ? !!({OPENED[kind]}) : false;"))
                else:
                    opened = await ev(js(f"return await T.fromDevice({DEVICE[kind]}, () => !!({OPENED[kind]}));"))
                res = {"opened": opened, "onOpen": await ev(js("return T.acc();")), "changes": {}, "msg": await ev(js("return T.el('rb-msg').textContent;"))}
                # typing in a device list's search box narrows the list, it changes nothing of the rule
                res["find"] = await ev(js("""const f = [...document.querySelectorAll('#md .rb-find')], r = {n: f.length};
                  if(f.length){ f[0].value = 'zz'; T.fire(f[0], 'input'); await T.settle(); r.off = T.acc(); f[0].value = ''; T.fire(f[0], 'input'); await T.settle(); }
                  return r;"""))
                for label, mut, rev in CHANGES[kind]:
                    res["changes"][label] = await ev(js(
                        f"T.take(); const did = {mut}; await T.settle(); const on = T.acc(); const back = {rev}; await T.settle(); return {{did, on, off: T.acc()}};"))
                res["final"] = await ev(js(f"""
                  T.take(); {FINAL[kind]}; await T.settle(); const before = T.acc();
                  await T.save();
                  return {{before, log: T.take(), modal: T.modal(), stayed: T.stayed, asked: T.asked, tab: T.tab(), rows: document.querySelectorAll('#md .devrule').length,
                           text: document.getElementById('md').textContent.includes(want)}};"""))
                out[key] = res

        # close sends nothing: new and edit, from the tab and from a device
        out["close"] = {}
        for label, opener in (
            ("new_tab", "await T.editor(() => Home.newRule({type: 'sensor', as: 'trigger', device: 'sensor_1'}));"),
            ("new_device", "await T.win('sensor_1'); await T.editor(() => document.querySelector('#md .devrule-new').click());"),
            ("edit_tab", "await T.fromCard(await T.rule('sensor'));"),
            ("edit_device", "await T.fromDevice('sensor_1', () => T.val('rb-scode') === 'motion');"),
        ):
            out["close"][label] = await ev(js(f"""
              await T.close(); {opener}
              const r = {{open: Home.modalId()}};
              if(T.el('rb-atgt')){{ T.pick('rb-atgt'); if(T.el('rb-sthr')) T.set('rb-sthr', '20'); await T.settle(); }}
              T.m('rb-aact'); await T.settle(); r.dirty = !T.acc();
              T.take(); await T.drop(); await T.sleep(400);   /* # fixed wait: nothing may be sent */
              r.log = T.take(); r.asked = T.asked; r.modal = Home.modalId(); r.shown = document.getElementById('bd').classList.contains('show'); return r;"""))

        # the map popup's automations (Home.deviceRules: from a device, no window to go back to)
        out["map"] = {}
        for label, act in (("edit", "accept"), ("edit", "close"), ("new", "accept"), ("new", "close")):
            out["map"][label + "_" + act] = await ev(js(f"""
              await T.close(); const tab = T.tab(); if('{label}' === 'new') await T.del('b|sensor_1|motion|true');
              let box = document.getElementById('t-map'); if(box) box.remove();
              box = document.createElement('div'); box.id = 't-map'; document.body.appendChild(box);
              const m = __ui.mark(); Home.deviceRules(box, 'sensor_1', {{compact: true}});
              await __ui.until(() => box.querySelector('.devrule-new'), "the map popup's rules"); await __ui.settled({{since: m}});
              const r = {{rows: box.querySelectorAll('.devrule').length}};
              const b = box.querySelector('{label}' === 'edit' ? '.devrule-edit' : '.devrule-new'); r.btn = !!b; if(!b) return r;
              await T.editor(() => b.click()); r.open = T.modal(); r.off = T.acc();
              if('{label}' === 'new'){{ T.set('rb-scode', 'motion'); T.set('rb-sedge', 'true'); T.pick('rb-atgt'); if(T.el('rb-end-on').checked) T.chk('rb-end-on'); }}
              else T.m('rb-aact');
              await T.settle(); r.on = T.acc(); T.take();
              if('{act}' === 'accept'){{ await T.save();
                await __ui.until(() => box.querySelectorAll('.devrule').length === r.rows + ('{label}' === 'new' ? 1 : 0), 'the refreshed rows', {{ms: 5000, soft: true}}); }}
              else {{ await T.drop(); await T.sleep(1200); }}   /* # fixed wait: nothing may be sent */
              r.stayed = T.stayed; r.asked = T.asked; r.log = T.take(); r.modal = T.modal(); r.stayed = T.stayed; r.asked = T.asked; r.msg = (T.el('rb-msg') || {{}}).textContent; r.tab = T.tab() === tab; r.after = box.querySelectorAll('.devrule').length; box.remove(); return r;"""))

        # a screen that switched the old Close button in windows off: Exit still shows (it is the one way out) and closes
        async def reload():
            await ui_page.goto(call, url, "DASH", reload=True)
            await call("Runtime.evaluate", expression=HELPER)
        await ev("localStorage.setItem('modal.cross', '0'); 1")
        await reload()
        out["nocross"] = {}
        for label, opener in (("new", "await T.editor(() => Home.newRule());"), ("edit", "await T.fromCard(await T.rule('sensor'));"),
                              ("device", "await T.win('sensor_1');")):
            out["nocross"][label] = await ev(js(f"""
              await T.close(); {opener}
              const c = [...document.querySelectorAll('#md .closebtn')], b = c[0].getBoundingClientRect(), h = {{n: c.length, w: b.width, d: getComputedStyle(c[0]).display}};
              T.take(); c[0].click(); await T.sleep(500);   /* # fixed wait: nothing may be sent */
              return {{h, modal: Home.modalId(), log: T.take(), ask: document.querySelectorAll('.askbd').length}};"""))
        await call("Emulation.setDeviceMetricsOverride", width=390, height=800, deviceScaleFactor=1, mobile=True)
        await redrawn()
        await ev(js("await T.close(); await T.fromCard(await T.rule('sensor')); return 1;"))
        out["nocross"]["head@390"] = await ev(HEAD)
        await call("Emulation.setDeviceMetricsOverride", width=1280, height=900, deviceScaleFactor=1, mobile=False)
        await ev("localStorage.removeItem('modal.cross'); 1")
        await reload()

        # a rule the editor cannot show: Apply stays off whatever changes
        out["unshowable"] = await ev(js("""
          await T.close();
          const base = await T.rule('sensor'), ghost = JSON.parse(JSON.stringify(base));
          ghost.id = 'b|ghost|action|1_single'; ghost.when = [{type: 'button', device: 'ghost', code: 'action', gesture: '1_single'}];
          await T.editor(() => Home.ruleCard(ghost).querySelector('.rule-main').click());
          const r = {msg: document.getElementById('rb-msg').textContent.slice(0, 17), open: T.acc()};
          T.take(); T.m('rb-atgt'); T.m('rb-aact'); await T.settle(); r.changed = T.acc();
          T.el('#md .applybtn').click(); await T.sleep(300);   /* # fixed wait: nothing may be sent */
          r.log = T.take(); r.modal = Home.modalId(); return r;"""))

        # the server refuses the save: the window stays, the message shows, Apply is usable again
        out["refused"] = await ev(js("""
          await T.close(); await T.editor(() => Home.newRule());
          T.set('rb-ttype', 'time'); T.pick('rb-atgt'); await T.settle(); T.set('rb-time', '06:10'); await T.settle();
          T.fail = true; T.take(); let m = __ui.mark(); T.el('#md .applybtn').click();
          await __ui.until(() => T.log.length && document.getElementById('rb-msg').textContent, 'the refusal', {ms: 5000, soft: true});
          await __ui.settled({since: m});
          const r = {modal: Home.modalId(), msg: document.getElementById('rb-msg').textContent.slice(0, 7), acc: T.acc(), log: T.take()};
          document.querySelector('#md .closebtn').click(); await __ui.synced();
          m = __ui.mark(); document.querySelector('.askbd [data-ask=save]').click(); await T.sent(0, m);
          r.again = {modal: Home.modalId(), log: T.take(), ask: document.querySelectorAll('.askbd').length}; T.fail = false;   // Save in the question, refused: stays
          await T.drop(); r.dropped = Home.modalId(); return r;"""))

        # the setting: Check without running hidden / shown, Apply in the head either way
        out["preview"] = {}
        for v in ("0", "1"):
            await ev(f"localStorage.setItem('rb.preview', '{v}'); 1")
            await ev(js("await T.close(); await T.editor(() => Home.newRule()); return 1;"))
            out["preview"][v] = await ev(HEAD)
        await ev("localStorage.removeItem('rb.preview'); Home.closeModal(); 1")
    return out


def _house(tmp):
    """The sweep's house plus a wall button and two NFC tags (a button rule and a plug-in trigger rule to edit)."""
    house = tmp / "house"
    shutil.copytree(ROOT / "tests" / "fixtures", house, ignore=shutil.ignore_patterns(".git", "esphome", "voice", "*.db"))
    shutil.copytree(ROOT / "tests" / "ui_sweep_house", house, dirs_exist_ok=True)
    devs = house / "mqtt_devices.json"
    d = json.loads(devs.read_text(encoding="utf-8"))
    d.append({"id": "sweep-btn", "name": "Wall button", "category": "sensor", "state_topic": "sweep-btn/state",
              "controls": [{"kind": "trigger_text", "code": "action", "label": "Action", "values": ["1_single", "2_single"], "ro": True}]})
    s1 = next(x for x in d if x["id"] == "sensor_1")      # a second sensor: the trigger device can change
    d.append(json.loads(json.dumps(s1).replace("sensor_1", "sweep-pir").replace("Sensor 1", "Hall PIR")))
    for i in range(8):                     # a target list long enough for its search box
        d.append({"id": f"sweep-sw{i}", "name": f"Socket {i}", "category": "switch",
                  "controls": [{"kind": "switch", "code": "power", "label": "Power", "state_topic": f"sweep-sw{i}/state", "command_topic": f"sweep-sw{i}/set"}]})
    devs.write_text(json.dumps(d, indent=1), encoding="utf-8")
    (house / "plugin-data" / "nfc").mkdir(parents=True, exist_ok=True)
    (house / "plugin-data" / "nfc" / "cards.json").write_text(json.dumps({"cards": {"04a1b2c3d4e5f6": "Door tag", "04a1b2c3d4e5f7": "Desk tag"}}), encoding="utf-8")
    return house


@pytest.fixture(scope="module")
def got(tmp_path_factory):
    if not ui_sweep.CHROME:
        pytest.skip("no Chrome")
    mp = pytest.MonkeyPatch()
    mp.setattr(ui_sweep, "_cdp", _run)
    try:
        return ui_sweep.sweep(_house(tmp_path_factory.mktemp("rb")))
    finally:
        mp.undo()


def test_new_rule_from_every_entry_point(got):
    a, b, c = got["new_a"], got["new_b"], got["new_c"]
    assert a["open"] is True and a["noTarget"] is True and a["limit"] is False, a      # the tab: off while incomplete, on when complete
    assert a["code"] and len(a["log"]) == 1 and a["log"][0].startswith(f"PUT /api/bindings/{a['dev']}/{a['code']}/"), a
    assert a["stayed"] == "__rule_builder__" and a["asked"] == 0, a                                                 # Apply saves and stays; Exit then asks nothing
    assert a["modal"] is None and a["tab"] == "auto", (a["msg"], a["modal"], a["tab"])                             # Exit: closed, on Automations
    assert b["numeric"] is False and b["noTarget"] is True and b["limit"] is False, json.dumps(b)  # a device window's + New rule
    assert b["code"] and len(b["log"]) == 1 and b["log"][0].startswith(f"PUT /api/bindings/sensor_1/{b['code']}/"), b
    assert b["stayed"] == "__rule_builder__" and b["asked"] == 0, b
    assert b["modal"] == "sensor_1" and b["after"] == b["before"] + 1, b              # Exit: back to the device, its list refreshed
    assert c["noTarget"] is True and c["complete"] is False, c                           # Home.newRule(preset)
    assert len(c["log"]) == 1 and c["log"][0].startswith("PUT /api/bindings/sensor_1/motion/true") and c["modal"] is None, c
    t, d = got["new_time"], got["new_deviceon"]
    assert [t["empty"], t["bad"], t["good"]] == [True, True, False], t
    assert len(t["log"]) == 1 and t["log"][0].startswith("POST /api/automation/") and t["modal"] is None, t
    assert [d["zero"], d["good"]] == [True, False], d
    assert len(d["log"]) == 1 and d["log"][0].startswith("POST /api/automation/") and d["modal"] is None, d
    assert any(i.startswith("b|sensor_1|motion|") for i in got["rules"]) and any("|sched|" in i for i in got["rules"]) and any(i.endswith("|inch") for i in got["rules"]), got["rules"]


@pytest.mark.parametrize("kind", ["sensor", "noend", "time", "deviceon", "button", "plugin"])
@pytest.mark.parametrize("entry", ["card", "device"])
def test_edit_each_change_enables_apply_and_the_revert_disables_it(got, kind, entry):
    r = got[f"edit_{kind}_{entry}"]
    assert r["opened"] is True, r
    assert r["onOpen"] is True and r["msg"] == "", r                                 # nothing changed: off; the editor shows all of it
    assert r["find"]["n"] >= 1 and r["find"]["off"] is True, r["find"]                # the search box narrows a list, the rule is unchanged
    done = [k for k, v in r["changes"].items() if isinstance(v, dict) and v.get("did")]
    assert sorted(done) == sorted(k for k, _, _ in CHANGES[kind]), r["changes"]       # every listed change really changed the form
    for k in done:
        v = r["changes"][k]
        assert v["on"] is False and v["off"] is True, (k, r["msg"], r["changes"])
    f = r["final"]
    assert f["before"] is False and f["stayed"] == "__rule_builder__" and f["asked"] == 0, f
    want = {"sensor": 1, "noend": 1, "time": 2, "deviceon": 1, "button": 1, "plugin": 1}[kind]                                # a new id also deletes the old rule
    assert len(f["log"]) == want, f
    if entry == "card":
        assert f["modal"] is None and f["tab"] == "auto", f
    else:
        assert f["modal"] not in (None, "__rule_builder__"), f                         # back to the device window
        assert f["rows"] >= 1, f
        if kind == "time":
            assert f["text"] is True, f                                                # its list shows the new time


def test_the_head_has_apply_and_exit_and_no_save_or_footer(got):
    for w in (1280, 390):
        for k in ("new", "edit"):
            h = got[f"head_{k}@{w}"]
            assert h["inHead"] and h["shown"] and h["inside"] and not h["overlap"], (k, w, h)
            assert not h["save"] and h["foot"] == 0 and h["ok"] == 0, (k, w, h)
            assert not h["hscroll"] and not h["pscroll"], (k, w, h)
            assert h["aText"] == "Apply" and h["cText"] == "Exit" and h["topClose"] == 1, (k, w, h)
            assert all(fg != bg for fg, bg in h["col"]) and h["col"][0][1] != h["mdBg"], (k, w, h["col"])   # readable on the window
        light = got[f"head_light@{w}"]                                                 # the page has one (dark) theme: a light preference changes nothing
        assert light == got[f"head_edit@{w}"], (w, light)


def test_new_rule_without_an_end(got):
    m = got["mk_noend"]
    assert len(m["log"]) == 1 and m["log"][0].startswith("PUT /api/bindings/sensor_1/motion/false") and m["modal"] is None, m


def test_new_button_and_plugin_rules(got):
    b, p = got["new_button"], got["new_plugin"]
    assert b["dev"] == "sweep-btn" and p["tt"] == "nfc" and p["dev"] == "nfc", (b, p)
    for k, r, url in (("button", b, "PUT /api/bindings/sweep-btn/action/"), ("plugin", p, "PUT /api/bindings/nfc/card/")):
        assert r["open"] is True and r["ok"] is False, (k, r)                          # off until it has a target, then on
        assert len(r["log"]) == 1 and r["log"][0].startswith(url) and r["modal"] is None, (k, r)


def test_from_the_map_popup(got):
    m = got["map"]
    for k, v in m.items():
        assert v["btn"] and v["open"] == "__rule_builder__" and v["off"] is True and v["on"] is False, (k, v)
        assert v["modal"] is None and v["tab"] is True, (k, v["msg"])                         # nothing to go back to, the page stays
    assert m["edit_close"]["log"] == [] and m["new_close"]["log"] == [] and m["edit_close"]["asked"] == m["new_close"]["asked"] == 1, m
    assert len(m["edit_accept"]["log"]) == 1 and m["edit_accept"]["log"][0].startswith("PUT /api/bindings/sensor_1/"), m["edit_accept"]
    assert len(m["new_accept"]["log"]) == 1 and m["new_accept"]["log"][0].startswith("PUT /api/bindings/sensor_1/motion/true"), m["new_accept"]
    assert m["new_accept"]["after"] == m["new_accept"]["rows"] + 1, m["new_accept"]   # its list refreshed


def test_exit_stays_when_the_old_window_cross_setting_is_off(got):
    n = got["nocross"]
    for k in ("new", "edit", "device"):
        v = n[k]
        assert v["h"]["n"] == 1 and v["h"]["d"] != "none" and v["h"]["w"] > 0 and v["log"] == [] and v["modal"] is None and v["ask"] == 0, (k, v)
    h = n["head@390"]
    assert h["shown"] and h["inside"] and not h["overlap"] and not h["hscroll"] and not h["pscroll"] and h["topClose"] == 1, h


def test_exit_with_changes_asks_dont_save_sends_nothing_and_returns(got):
    c = got["close"]
    for k, v in c.items():
        assert v["log"] == [] and v["open"] == "__rule_builder__" and v["dirty"] is True and v["asked"] == 1, (k, v)
    assert c["new_tab"]["modal"] is None and c["edit_tab"]["modal"] is None, c
    assert c["new_device"]["modal"] == "sensor_1" and c["edit_device"]["modal"] == "sensor_1", c


def test_a_rule_the_editor_cannot_show_keeps_apply_off(got):
    u = got["unshowable"]
    assert u["msg"] == "The editor cannot" and u["open"] is True and u["changed"] is True and u["log"] == [], u


def test_a_refused_save_keeps_the_window_and_apply(got):
    r = got["refused"]
    assert r["modal"] == "__rule_builder__" and r["msg"] == "Error: " and r["acc"] is False and len(r["log"]) == 1, r
    assert r["again"]["modal"] == "__rule_builder__" and len(r["again"]["log"]) == 1 and r["again"]["ask"] == 0, r   # Save in the question, refused
    assert r["dropped"] is None, r


def test_check_without_running_follows_its_setting(got):
    p = got["preview"]
    assert p["0"]["check"] is False and p["1"]["check"] is True, p
    assert p["0"]["inHead"] and p["1"]["inHead"] and p["0"]["foot"] == 0 and p["1"]["foot"] == 0, p
