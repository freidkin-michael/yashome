# ---- the facts for the voice: where things are and what controls them ----
def _room_of(item: dict, rooms: list) -> str:
    x, y = item["x"], item["y"]
    for r in rooms:
        pts = [(p["x"], p["y"]) for p in r.get("poly") or []]
        inside = False
        j = len(pts) - 1
        for i in range(len(pts)):
            if ((pts[i][1] > y) != (pts[j][1] > y)) and x < (pts[j][0] - pts[i][0]) * (y - pts[i][1]) / (pts[j][1] - pts[i][1] or 1e-12) + pts[i][0]:
                inside = not inside
            j = i
        if inside:
            return r["name"]
    return ""


@core.app.get("/api/map/facts")
def map_facts(request: Request):
    """Plain lines for the voice model: "<load name> (<room>, <type>): controlled by <device> / <channel>". Only what the owner put on the map."""
    _owner(request)
    items = facts_items()
    return {"lines": [i["text"] for i in items], "items": items}


def facts() -> list:
    return [i["text"] for i in facts_items()]


def facts_items() -> list:
    """[{text, load, controlled}]: a line per load (controlled = a device is linked to it) and per placed device that lies in a room."""
    d = _load()
    rooms = d["rooms"]
    devs = core.DEVICES
    links = _links(d)
    out = []
    for it in d["items"]:
        room = _room_of(it, rooms)
        if it["kind"] == "load":
            by = []
            for ln in links:
                if ln["load"] == it["id"] and ln["dev"] in devs:
                    ctl = next((c for c in devs[ln["dev"]].get("controls") or [] if c.get("code") == ln["code"]), {})
                    part = f" (part {ln['seg'][0] + 1}-{ln['seg'][1] + 1} of the strip)" if ln.get("seg") else ""
                    by.append(f"{devs[ln['dev']].get('name') or ln['dev']} / {ctl.get('label') or ln['code']}".strip(" /") + part)
            what = "LED strip" if it.get("path") else ""
            inner = ", ".join(x for x in (room, "" if what else it["type"]) if x)
            out.append({"text": f"{what + ' ' if what else ''}{it['name']}" + (f" ({inner})" if inner else "") + (f": controlled by {'; '.join(by)}" if by else ""),
                        "load": True, "controlled": bool(by)})
        elif it["dev"] in devs and room:
            out.append({"text": f"{devs[it['dev']].get('name') or it['dev']} is in {room}", "load": False, "controlled": False})
    return out


def forget_thing(dev: str) -> int:
    """A thing that is gone (a removed IR blaster): its icons and their links leave the map. -> how many icons went."""
    with _lock:
        d = _load()
        gone = {i["id"] for i in d["items"] if i.get("kind") == "device" and i.get("dev") == dev}
        if not gone:
            return 0
        d["items"] = [i for i in d["items"] if i["id"] not in gone]
        links = [ln for ln in _links(d) if ln.get("load") not in gone and ln.get("dev") != dev]
        if not core.wiring_owns("map"):
            d["links"] = links
        d["rev"] += 1
        _wiring_links(links)
        _save(d)
    return len(gone)
