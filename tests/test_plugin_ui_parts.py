"""A plug-in script split into ui/NN_<name>.js: joined in name order with a header per part (tools/webpage.py),
served joined at /plugins/<id>/ui.js, its build (ui_v) follows the newest part, an error line maps back to its part."""
import os
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import test_pure  # noqa: E402,F401  (sets HOME_STACK_ROOT to a private copy of the fixtures)
import app  # noqa: E402
from tools import webpage  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _plug(root, name, files: dict) -> pathlib.Path:
    d = pathlib.Path(root) / name
    for rel, body in {"__init__.py": "", **files}.items():
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_text(body, encoding="utf-8")
    return d


PARTS = {"ui/00_a.js": "(() => {\n  const a = 1;\n", "ui/10_c.js": "  window.C = a;\n})();\n", "ui/09_b.js": "  const b = 2;\n"}


class Join(unittest.TestCase):
    def test_parts_join_in_name_order_each_after_its_header(self):
        with tempfile.TemporaryDirectory() as t:
            d = _plug(t, "p", {**PARTS, "ui/notes.txt": "x", "ui/x_d.js": "no number: not a part\n"})
            self.assertEqual([f.name for f in webpage.plugin_ui_files(d)], ["00_a.js", "09_b.js", "10_c.js"])
            self.assertEqual(webpage.plugin_ui_js(d), "// ui/00_a.js\n(() => {\n  const a = 1;\n// ui/09_b.js\n  const b = 2;\n"
                                                      "// ui/10_c.js\n  window.C = a;\n})();\n")

    def test_a_lone_ui_js_is_served_as_it_is(self):
        with tempfile.TemporaryDirectory() as t:
            d = _plug(t, "p", {"ui.js": "const a = 1;"})
            self.assertEqual(webpage.plugin_ui_js(d), "const a = 1;")
            self.assertIsNone(webpage.plugin_ui_js(_plug(t, "q", {})))

    def test_a_line_of_the_join_maps_back_to_its_part(self):
        with tempfile.TemporaryDirectory() as t:
            d = _plug(t, "p", PARTS)
            got = [(f.name if f else None, n) for f, n in (webpage.plugin_ui_where(d, i) for i in range(1, 10))]
            self.assertEqual(got, [(None, 1), ("00_a.js", 1), ("00_a.js", 2), (None, 4), ("09_b.js", 1),
                                   (None, 6), ("10_c.js", 1), ("10_c.js", 2), (None, 9)])

    def test_the_map_is_served_from_its_parts(self):
        d = ROOT / "plugins" / "tools" / "map"
        self.assertFalse((d / "ui.js").exists())
        files = webpage.plugin_ui_files(d)
        js = webpage.plugin_ui_js(d)
        self.assertGreater(len(files), 10)
        self.assertEqual([ln[6:] for ln in js.splitlines() if ln.startswith("// ui/")], [f.name for f in files])
        self.assertEqual("".join(ln for ln in js.splitlines(True) if not ln.startswith("// ui/")),
                         "".join(f.read_text(encoding="utf-8") for f in files))


class Build(unittest.TestCase):
    def test_ui_v_follows_the_newest_part_and_a_removed_one(self):
        with tempfile.TemporaryDirectory() as t:
            d = _plug(t, "p", PARTS)
            for i, f in enumerate(sorted((d / "ui").glob("*.js"))):
                os.utime(f, (1_000_000 + i, 1_000_000 + i))
            os.utime(d / "ui", (900_000, 900_000))
            self.assertEqual(app.plugin_ui_v(d), 1_000_002)
            os.utime(d / "ui" / "00_a.js", (2_000_000, 2_000_000))
            self.assertEqual(app.plugin_ui_v(d), 2_000_000)                     # an older part changed: the build moves
            (d / "ui" / "09_b.js").unlink()                                     # a part removed: its folder's mtime moves
            os.utime(d / "ui" / "00_a.js", (1_000_000, 1_000_000))
            os.utime(d / "ui", (3_000_000, 3_000_000))
            self.assertEqual(app.plugin_ui_v(d), 3_000_000)
            self.assertIsNone(app.plugin_ui_v(_plug(t, "q", {})))


class Served(unittest.TestCase):
    def test_ui_js_is_the_join_and_a_part_is_not_served(self):
        with tempfile.TemporaryDirectory() as t:
            _plug(t, "splitui", PARTS)
            keep = app.PLUGINS_DIR
            app.PLUGINS_DIR = pathlib.Path(t)
            try:
                self.assertEqual(app._load_plugins(pathlib.Path(t), top="t_splitui"), ["splitui"])
                m = next(m for m in app.PLUGINS if m["id"] == "splitui")
                self.assertEqual(m["ui"], "/plugins/splitui/ui.js")
                r = app.plugin_asset("splitui", "ui.js")
                self.assertEqual(r.body.decode(), webpage.plugin_ui_js(pathlib.Path(t) / "splitui"))
                self.assertEqual(r.media_type, "application/javascript")
                listed = next(m for m in app.api_plugins()["loaded"] if m["id"] == "splitui")
                self.assertEqual(listed["ui_v"], app.plugin_ui_v(pathlib.Path(t) / "splitui"))
                for f in ("ui/00_a.js", "ui/", "ui"):
                    with self.assertRaises(app.HTTPException, msg=f):
                        app.plugin_asset("splitui", f)
                out = pathlib.Path(t) / "secret.js"
                out.write_text("const secret = 1;\n")
                (pathlib.Path(t) / "splitui" / "ui" / "05_out.js").symlink_to(out)     # a part linked out of the package
                with self.assertRaises(app.HTTPException):
                    app.plugin_asset("splitui", "ui.js")
            finally:
                app.PLUGINS_DIR = keep
                app.PLUGINS[:] = [m for m in app.PLUGINS if m["id"] != "splitui"]


if __name__ == "__main__":
    unittest.main()
