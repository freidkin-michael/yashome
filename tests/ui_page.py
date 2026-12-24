"""Waits for the page tests: a condition of the page instead of a fixed pause. `install` puts UI_JS into every document before
the page's own scripts; the functions take the `call(method, **params)` of a test's DevTools session. A hard wait fails with
what never came; a soft one goes on, so that the test's own assertion reports the fault. The soft Python helpers print what
never came; the soft forms inside the page (`__ui.until` with soft, `__ui.settled`, `__ui.synced`) only return false."""
import asyncio
import json
import re
import sys
import time

POLL_S = 0.05
HARD_S = 30        # a slow machine: only the success is fast

UI_JS = r"""
(() => {
  if(window.__ui) return;
  const st = window.setTimeout.bind(window), ct = window.clearTimeout.bind(window), now = () => performance.now();
  let seq = 0;
  const items = [], timers = new Map(), errors = [];     // items: requests and short page timers, {n, b, e, method, url}
  const begin = extra => { const it = Object.assign({n: ++seq, b: now(), e: null}, extra); items.push(it); return it; };
  const end = it => { if(it.e === null) it.e = now(); };
  const frames = () => new Promise(r => { requestAnimationFrame(() => requestAnimationFrame(r)); st(r, 500); });
  const pause = ms => new Promise(r => st(r, ms));
  const of = window.fetch;
  window.fetch = function(input, init){
    const it = begin({method: String((init && init.method) || (input && input.method) || 'GET').toUpperCase(), url: String((input && input.url) || input)});
    const p = of.apply(this, arguments);
    p.then(r => { it.ok = r.ok; r.clone().arrayBuffer().then(() => end(it), () => end(it)); }, () => end(it));   // open until its body is read
    return p;
  };
  window.setTimeout = function(fn, ms, ...args){
    if(typeof fn !== 'function' || (ms || 0) > 700) return st(fn, ms, ...args);
    const it = begin({});
    const id = st(function(){ timers.delete(id); end(it); return fn.apply(this, args); }, ms);
    timers.set(id, it);
    return id;
  };
  window.clearTimeout = function(id){ const it = timers.get(id); if(it){ timers.delete(id); end(it); } return ct(id); };
  const WS = window.WebSocket;
  const Wrapped = function(url, protocols){
    const s = protocols === undefined ? new WS(url) : new WS(url, protocols);
    s.addEventListener('message', () => { U.messages++; }, {once: true});
    return s;
  };
  Wrapped.prototype = WS.prototype;
  for(const k of ['CONNECTING', 'OPEN', 'CLOSING', 'CLOSED']) Wrapped[k] = WS[k];
  window.WebSocket = Wrapped;
  addEventListener('click', () => { U.clicks++; }, true);
  addEventListener('error', e => errors.push(String(e.message)));
  addEventListener('unhandledrejection', e => errors.push(String(e.reason && e.reason.message || e.reason)));
  const openFetches = () => items.filter(i => i.method && i.e === null);
  const calm = (since, t0, quiet) => {
    let last = t0;
    for(const i of items){
      if(since !== undefined && i.n <= since) continue;
      if(i.e === null) return false;
      last = Math.max(last, i.b, i.e);
    }
    return now() - last >= quiet && document.fonts.status === 'loaded' && !document.getAnimations().some(a =>
      a.playState === 'running' && a.effect && isFinite(a.effect.getComputedTiming().endTime));
  };
  const U = window.__ui = {
    messages: 0, clicks: 0, frames,
    mark: () => ++seq,
    sent: () => items.filter(i => i.method && i.method !== 'GET' && i.method !== 'HEAD').length,
    done: (method, part, since) => items.filter(i => i.method === method && i.n > since && i.e !== null && i.ok && i.url.includes(part)).length,
    async settled({since, quiet = 200, max = 3000} = {}){
      const t0 = now();
      for(;;){
        if(calm(since, t0, quiet)){ await frames(); if(calm(since, t0, quiet)) return true; }
        if(now() - t0 >= max) return false;
        await pause(20);
      }
    },
    async until(fn, what, {ms = 15000, soft = false} = {}){
      const t0 = now();
      for(;;){
        let v = false; try { v = fn(); } catch(e){}
        if(v) return v;
        if(now() - t0 >= ms){ if(soft) return false; throw new Error('never came: ' + what + ' at ' + location.pathname); }
        await pause(50);
      }
    },
    async synced({max = 1000} = {}){
      const t0 = now(), step = async () => { await frames(); await pause(0); await pause(0); };
      await step();
      while(openFetches().length && now() - t0 < max) await pause(20);
      await step();
      return !openFetches().length;
    },
    ready(name){
      try {
        if(name === 'DASH') return document.readyState === 'complete' && !!(document.getElementById('bd') || {}).onclick;
        if(name === 'BUILDER') return !!(layout !== undefined && curPanel && document.querySelector('#typePal .ptype'));
        if(name === 'VIEW') return !!(loaded && drawn);
      } catch(e){}
      return false;
    },
    report: () => location.pathname + ' | open: ' + openFetches().map(i => i.url.split('?')[0]).join(' ') + ' | errors: ' + errors.slice(0, 3).join(' ; ').slice(0, 300),
  };
})()
"""


async def install(call):
    """First in each `_run`: the test's own fetch wrappers then lie over this one."""
    await call("Page.enable")                              # without it Chrome may not run the script in new documents
    await call("Page.addScriptToEvaluateOnNewDocument", source=UI_JS)


async def _eval(call, js):
    """The value, or None while the page cannot answer (its context is gone during a navigation)."""
    r = await call("Runtime.evaluate", expression=js, returnByValue=True, awaitPromise=True)
    return None if r.get("exceptionDetails") else (r.get("result") or {}).get("value")


async def _never(call, what, soft):
    where = await _eval(call, "window.__ui ? __ui.report() : location.pathname")
    where = re.sub(r"token=[^&\s]+", "token=***", str(where))
    text = f"never came: {what} ({where})"
    if not soft:
        raise AssertionError(text)
    print(text, file=sys.stderr)
    return False


async def wait(call, js, what, timeout=HARD_S, soft=False) -> bool:
    """Poll the JS expression until it is true."""
    end = time.monotonic() + timeout
    while True:
        if await _eval(call, "(() => { try { return !!(%s); } catch(e) { return false; } })()" % js):
            return True
        if time.monotonic() > end:
            return await _never(call, what, soft)
        await asyncio.sleep(POLL_S)


async def settled(call, quiet=200, max=3000, since=None, what="the page to settle") -> bool:
    """No request or short timer open (begun after `since`, when given) for `quiet` ms; soft at `max` ms."""
    opts = {"quiet": quiet, "max": max, **({} if since is None else {"since": since})}
    if await _eval(call, "window.__ui.settled(%s)" % json.dumps(opts)):
        return True
    return await _never(call, what, True)


async def mark(call) -> int:
    return await _eval(call, "__ui.mark()")


async def sent(call) -> int:
    """The non-GET requests begun in this document."""
    return await _eval(call, "__ui.sent()")


async def frames(call):
    await _eval(call, "__ui.frames()")


async def goto(call, url, ready, timeout=HARD_S, quiet_max=10, reload=False):
    """Navigate (or reload), wait for `ready` ('DASH', 'BUILDER', 'VIEW') in the new document, then for it to settle."""
    await _eval(call, "window.__uiStale = true")
    if reload:
        await call("Page.reload")
    else:
        r = await call("Page.navigate", url=url)
        assert not r.get("errorText"), r["errorText"]
    await wait(call, f"!window.__uiStale && window.__ui && __ui.ready('{ready}')", f"{ready} ready", timeout)
    if ready == "DASH":
        await wait(call, "__ui.messages > 0", "the first WebSocket message", quiet_max, soft=True)
    await settled(call, max=quiet_max * 1000, what=f"a quiet page after the load of {ready}")
