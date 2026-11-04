# ---- the scheme of the house ----
@core.app.get("/api/map/scheme")
def map_scheme(request: Request):
    """The house's scheme (an SVG drawing, checked) with a sandboxing Content-Security-Policy."""
    _owner(request)
    if _scheme() is None:
        raise HTTPException(404, "the house has no scheme: put scheme.svg into plugin-data/map")
    return FileResponse(core.plugin_data("map") / SCHEME_FILE, media_type="image/svg+xml",
                        headers={"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff",
                                 "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox"})
