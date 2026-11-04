def _watch_pass(now: float) -> list:
    with _lock:
        db = _pair_load(PAIR_DB, {})
        due = []
        for did, d in db.items():
            if not isinstance(d, dict) or d.get("status") != "bound":
                continue
            w, last = _watch_of(d), _WATCH.get(did) or {}
            beat = max(float(_live(did, d).get("beat") or 0), _WATCH_SINCE)
            if not w["on"]:
                _WATCH.pop(did, None)
                continue
            if now - beat < w["after_min"] * 60:          # alive: the "no way in" hint waits for the next silence
                last.pop("noadb", None)
                continue
            if last.get("asked") and now - last["asked"] < w["every_min"] * 60:
                continue
            due.append((did, dict(_live(did, d))))
    due.sort(key=lambda x: (_WATCH.get(x[0]) or {}).get("asked") or 0)
    tried = []
    for did, rec in due[:1]:                          # one per tick: a slow tablet holds the others back one tick at most
        try:
            r = start_launcher(did, rec) or {}
        except Exception as e:                        # noqa: BLE001  a failed try is logged and waits for every_min
            r = {"ok": False, "why": f"{type(e).__name__}: {e}"}
        if r.get("noadb"):                            # nothing tried; asked again after every_min, like a try
            _WATCH[did] = {**(_WATCH.get(did) or {}), "asked": now, "noadb": True}
            core.log.info(f"[panels] watchdog {did}: no way in: {str(r.get('why') or '')[:200]}")
            continue
        _WATCH[did] = {"asked": now, "at": now, "ok": bool(r.get("ok")), "why": str(r.get("why") or "")[:200]}
        tried.append(did)
        core.log.info(f"[panels] watchdog {did}: silent {int(now - max(float(rec.get('beat') or 0), _WATCH_SINCE))} s, am start -> "
                      f"{'ok' if r.get('ok') else 'failed: ' + _WATCH[did]['why']}")
    return tried


async def _watch_loop():
    while True:
        await asyncio.sleep(WATCH_TICK_S)
        try:
            await asyncio.to_thread(_watch_tick)
        except Exception as e:                        # noqa: BLE001  the loop must outlive one bad pass
            core.log.warning(f"[panels] watchdog: {type(e).__name__}: {e}")


core.STARTUP_TASKS.append(_watch_loop)


class WatchBody(core.Body):
    on: Optional[bool] = None
    after_min: Optional[int] = Field(None, ge=1, le=60)
    every_min: Optional[int] = Field(None, ge=1, le=240)


@core.app.patch("/api/panels/bind/{dev_id}/watch")
@_locked
def watch_set(dev_id: str, body: WatchBody, request: Request):
    """Panels -> Tablets: raise the launcher when it fell (on), after how many silent minutes, at most once per every_min."""
    core.house_token_only(request)
    db = _pair_load(PAIR_DB, {})
    d = db.get(dev_id)
    if not isinstance(d, dict) or d.get("status") != "bound":
        raise HTTPException(404, "unknown device")
    d["watch"] = {**_watch_of(d), **body.model_dump(exclude_none=True)}
    _pair_save(PAIR_DB, db)
    if not d["watch"]["on"]:
        _WATCH.pop(dev_id, None)
    return {"ok": True, "watch": d["watch"]}
