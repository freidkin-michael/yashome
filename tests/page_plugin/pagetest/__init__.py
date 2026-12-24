"""pagetest: a test-only plug-in that offers its dashboard tab to the family app. It has no device and no action."""
import app as core

PLUGIN = {"name": "Page test", "version": "1.0.0"}


@core.app.get("/api/pagetest")
def pagetest():
    return {"ok": True}


if hasattr(core, "APP_PAGES"):
    core.APP_PAGES.append({"id": "pagetest", "label": "Page under test", "icon": "puzzle", "route": "/api/pagetest",
                           "allow": lambda request: True})
