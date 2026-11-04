# ---- the wiring: a load's links are wiring entries (core wiring.json); map.json's "links" is read only until it is taken over ----
def _link_entry(ln: dict) -> dict:
    return {"switch": {"dev": ln["dev"], "code": ln.get("code") or ""}, "target": {"load": ln["load"], "seg": list(ln.get("seg") or [])},
            "note": ln.get("note") or ""}


def _link_key(dev, code, load, seg) -> tuple:
    return dev, code or "", load, tuple(seg or ())


def _wiring_links(links: list) -> None:
    """The map's links become the wiring's load entries (an entry kept keeps its id); with a broken wiring list only map.json has them."""
    def change(ws):
        old = {_link_key(e["switch"]["dev"], e["switch"]["code"], e["target"].get("load"), e["target"].get("seg")): e["id"]
               for e in ws if e["target"].get("load")}
        new = []
        for ln in links:
            k = _link_key(ln["dev"], ln.get("code"), ln["load"], ln.get("seg"))
            new.append({**_link_entry(ln), **({"id": old[k]} if k in old else {})})
        return [e for e in ws if not e["target"].get("load")] + new
    try:
        core.wiring_edit(change, check=False)
    except core.WiringBroken as e:
        core.log.warning(f"[map] the links are kept in map.json only: {e}")


def _links(d: dict) -> list:
    """The links of the map: the wiring's load entries; map.json's own while the wiring does not speak for the map."""
    if not core.wiring_owns("map"):
        return d["links"]
    return [{"load": e["target"]["load"], "dev": e["switch"]["dev"], "code": e["switch"]["code"], "note": e.get("note") or "",
             "seg": list(e["target"].get("seg") or [])} for e in core.wiring() if e["target"].get("load")]


def _wiring_old() -> list:
    """WIRING_MIGRATORS: the links map.json kept before the wiring list."""
    return [_link_entry(ln) for ln in _load()["links"] if isinstance(ln, dict) and ln.get("load") and ln.get("dev")]


core.WIRING_MIGRATORS.append({"name": "map", "files": [_file()], "entries": _wiring_old})


def _move_stale_links() -> int:
    """map.json's links, once the wiring speaks for the map: a pair the wiring lacks moves into it (logged), then the file keeps
    none, so the wires have one source. -> how many moved."""
    if not core.wiring_owns("map"):
        return 0
    d = _load()
    old = [ln for ln in d.get("links") or [] if isinstance(ln, dict) and ln.get("load") and ln.get("dev")]
    if not d.get("links"):
        return 0
    have = {_link_key(e["switch"]["dev"], e["switch"].get("code"), e["target"].get("load"), e["target"].get("seg"))
            for e in core.wiring() if e["target"].get("load")}
    miss = [ln for ln in old if _link_key(ln["dev"], ln.get("code"), ln["load"], ln.get("seg")) not in have]
    if miss:
        core.wiring_edit(lambda ws: ws + [_link_entry(ln) for ln in miss], check=False)
    d["links"] = []
    _save(d)
    core.log.warning(f"[map] map.json links moved into the wiring: {len(miss)} new, {len(old) - len(miss)} already there; the file keeps none")
    return len(miss)


def _migrate_thing_names():
    """A "name" in things.json (the map's own name of a thing, before one name lived on the device) moves to a device that has no name of
    its own, or to a blaster with neither, and only then leaves the file; one that found no taker stays. A panel keeps its "label"."""
    f = core.plugin_data("map") / THINGS_FILE
    cfg = _things_cfg()
    things = [t for t in cfg.get("things") or [] if isinstance(t, dict)]
    named = [t for t in things if t.get("name") and not str(t.get("dev", "")).startswith("panel:")]
    if not named:
        return
    take = getattr(core.use("ir"), "blaster_take_name", None)
    gone = 0
    for t in named:
        dev, name = str(t.get("dev") or ""), str(t["name"]).strip()
        d = core.DEVICES.get(dev)
        if dev.startswith("blaster:") and take is not None:
            got = take(dev[len("blaster:"):], name)                  # the IR plug-in names its own blaster, under its lock
            if got and got[0] == "blaster":
                t.pop("name")
                gone += 1
                continue
            d, dev = (core.DEVICES.get(got[1]), got[1]) if got else (None, dev)
        if d is not None:
            if not d.get("name") or d.get("name") == dev:
                core.set_device_name(dev, name)
            t.pop("name")                                 # the device is there: its own name or this one, nothing is lost
            gone += 1
    if gone:
        core.atomic_json_dump(f, cfg, indent=1, ensure_ascii=False)
    core.log.warning(f"[map] things.json: {gone} of {len(named)} names settled on their devices, the rest wait for theirs")


async def _thing_names_task():
    """At start, once every plug-in's devices are in (Zigbee and webOS come later than the plug-ins load): the names move,
    and map.json's leftover links move into the wiring."""
    if await run_in_threadpool(core.wait_registry, 300):
        await run_in_threadpool(_migrate_thing_names)
        await run_in_threadpool(_move_stale_links)
    else:
        core.log.warning("[map] the device lists are not all in after 5 min: things.json names are left as they are")


_migrate_scheme()
_migrate_geometry()
core.STARTUP_TASKS.append(_thing_names_task)
