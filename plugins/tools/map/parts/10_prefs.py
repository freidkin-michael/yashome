# ---- the map's dashboard settings (Settings -> Home map) ----
# settings.json section "map": tab_edit = editing tools on the map tab (off: the tab shows the view only);
# cluster_hint = the legend and the caption that explain a numbered badge (on); zoom_detail = names and
# values appear only once an icon is big enough (on; off: always drawn).
_cfg = core.cfg_section("map", {})
_prefs: dict = {"tab_edit": bool(_cfg.get("tab_edit")),
                "cluster_hint": bool(_cfg.get("cluster_hint", True)),
                "zoom_detail": bool(_cfg.get("zoom_detail", True))}
core.SETTINGS_SECTIONS["map"] = lambda: _prefs


class MapPrefs(core.Body):
    tab_edit: Optional[bool] = None
    cluster_hint: Optional[bool] = None
    zoom_detail: Optional[bool] = None


@core.app.get("/api/map/prefs")
def map_prefs_get(request: Request):
    _owner(request)
    return dict(_prefs)


@core.app.put("/api/map/prefs")
def map_prefs_put(body: MapPrefs, request: Request):
    _owner(request)
    for k in _prefs:                                      # a field that is not sent stays as it was
        if getattr(body, k) is not None:
            _prefs[k] = bool(getattr(body, k))
    core.save_settings()
    return dict(_prefs)
