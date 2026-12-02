"""A far link (the house through a tunnel) pays a round trip per request: the dashboard asks its start lists together,
fetches every plug-in script at once (each still runs in turn), and the server sends text gzipped, with an ETag on the
built scripts so a reload of a current copy gets 304 and no body."""
import atexit
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if "app" not in sys.modules:
    _FIX = tempfile.mkdtemp(prefix="yashome-test-")
    atexit.register(shutil.rmtree, _FIX, ignore_errors=True)
    shutil.copytree(ROOT / "tests" / "fixtures", _FIX, dirs_exist_ok=True)
    os.environ["HOME_STACK_ROOT"] = _FIX
    os.environ.pop("HOUSE_ROOT", None)
sys.path.insert(0, str(ROOT))
import app  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


class Server(unittest.TestCase):
    def setUp(self):
        self.c = TestClient(app.app)

    def test_built_scripts_go_gzipped_with_an_etag_and_a_current_copy_gets_304(self):
        root = app.ROOT
        app.ROOT = Path(app.__file__).parent                 # the harness ROOT (a fixture house) has no i18n.js
        self.addCleanup(setattr, app, "ROOT", root)
        for path in ("/app.js", "/app.css", "/i18n.js"):
            r = self.c.get(path, headers={"Accept-Encoding": "gzip"})
            self.assertEqual(r.status_code, 200, path)
            self.assertEqual(r.headers.get("content-encoding"), "gzip", path)
            tag = r.headers.get("etag")
            self.assertTrue(tag, path)
            self.assertEqual(r.headers.get("cache-control"), "no-cache", path)
            again = self.c.get(path, headers={"Accept-Encoding": "gzip", "If-None-Match": tag})
            self.assertEqual((again.status_code, again.content), (304, b""), path)
            other = self.c.get(path, headers={"If-None-Match": '"0000"'})
            self.assertEqual(other.status_code, 200, path)

    def test_packed_files_are_not_gzipped_again(self):
        gz = [m for m in app.app.user_middleware if getattr(m.cls, "__name__", "") == "GZipMiddleware"]
        self.assertEqual(len(gz), 1)
        kw = getattr(gz[0], "kwargs", None) or getattr(gz[0], "options", {})
        self.assertIn("application/vnd.android.package-archive", kw["exclude_content_types"])
        self.assertIn("text/event-stream", kw["exclude_content_types"])


class Client(unittest.TestCase):
    js = (ROOT / "web" / "js" / "30-init.js").read_text(encoding="utf-8")
    plug = (ROOT / "web" / "js" / "25-plugins.js").read_text(encoding="utf-8")

    def test_the_start_lists_are_asked_together(self):
        fav = self.js[self.js.index("async function loadFavorites"):]
        fav = fav[:fav.index("\n}\n")]
        self.assertIn("Promise.all", fav)
        self.assertNotIn("await api(", fav)                 # no list waits for the one before it
        init = self.js[self.js.index("async function init"):]
        self.assertLess(init.index("api('/api/plugins')"), init.index("await Promise.all([loadFavorites()"))

    def test_every_plug_in_script_is_preloaded_before_the_first_runs(self):
        body = self.plug[self.plug.index("async function loadPlugins"):]
        self.assertLess(body.index("l.rel = 'preload'"), body.index("HomePlugins._cur = p"))
        self.assertIn("sc.src = uiSrc(p)", body)              # the same address: the run takes the preloaded copy


if __name__ == "__main__":
    unittest.main()
