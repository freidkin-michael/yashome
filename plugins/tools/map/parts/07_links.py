# ---- the links the house already knows (read only, computed on demand) ----
@core.app.get("/api/map/auto")
def map_auto(request: Request):
    """[{from, to, via, note}]: ids are registry ids (or panel:<name>); the dashboard draws the ones whose two ends are on the map."""
    _owner(request)
    out, seen = [], set()

    def add(a, b, via, note=""):
        if a and b and a != b and (a, b, via) not in seen:
            seen.add((a, b, via))
            out.append({"from": a, "to": b, "via": via, "note": note})
    with core.bindings_lock:
        for src, codes in core.bindings.items():
            for code, gestures in codes.items():
                for g, b in gestures.items():
                    tgt = b.get("target")
                    if tgt in core.DEVICES:
                        add(src, tgt, "rule", f"{code} {g}")
    for ln in _hook_rows(core.MAP_LINKS, "MAP_LINKS"):              # a panel's widgets, a blaster's appliances: their plug-ins say
        add(str(ln.get("from") or ""), str(ln.get("to") or ""), str(ln.get("via") or ""), str(ln.get("note") or ""))
    return out
