# ---- the map's dashboard setting: the editing tools on the map tab (Settings -> Home map always has them) ----
# settings.json section "map": {"tab_edit": bool}; off by default, so the map tab shows the view only.
_prefs: dict = {"tab_edit": bool(core.cfg_section("map", {}).get("tab_edit"))}
core.SETTINGS_SECTIONS["map"] = lambda: _prefs


class MapPrefs(core.Body):
    tab_edit: bool = False


@core.app.get("/api/map/prefs")
def map_prefs_get(request: Request):
    _owner(request)
    return dict(_prefs)


@core.app.put("/api/map/prefs")
def map_prefs_put(body: MapPrefs, request: Request):
    _owner(request)
    _prefs["tab_edit"] = bool(body.tab_edit)
    core.save_settings()
    return dict(_prefs)
