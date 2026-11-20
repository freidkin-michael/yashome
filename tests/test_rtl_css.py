"""A right-to-left page (Hebrew) mirrors every rule of web/app.css that names a physical side: the generated block at its end
(tools/rtl_css.py) is up to date, and the page sets dir=rtl for Hebrew only."""
import importlib.util
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("rtl_css", ROOT / "tools" / "rtl_css.py")
rtl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rtl)
NODE = shutil.which("node")


class RtlCss(unittest.TestCase):
    def test_the_mirror_block_is_current(self):
        css = (ROOT / "web" / "app.css").read_text(encoding="utf-8")
        self.assertEqual(rtl.updated(css), css, "run python3 tools/rtl_css.py")

    def test_a_side_is_mirrored_and_what_is_symmetric_or_physical_is_not(self):
        self.assertEqual(rtl.mirror("margin-left:6px;color:red"), "margin-right:6px;margin-left:0")
        self.assertEqual(rtl.mirror("text-align:left"), "text-align:right")
        self.assertEqual(rtl.mirror("padding:1px 2px 3px 4px"), "padding:1px 4px 3px 2px")
        self.assertEqual(rtl.mirror("left:0;right:0"), "")                                   # symmetric
        self.assertEqual(rtl.mirror("left:50%;transform:translateX(-50%)"), "")              # centred
        self.assertEqual(rtl.mirror("padding:0 env(safe-area-inset-right) 0 env(safe-area-inset-left)"), "")   # the notch
        self.assertEqual(rtl._prefix(".a, html.x"), "[dir=rtl] .a,html[dir=rtl].x")

    @unittest.skipIf(NODE is None, "no node")
    def test_hebrew_turns_the_page_right_to_left_and_the_others_do_not(self):
        for lang, want in (("he", "rtl"), ("ru", "ltr"), ("en", "ltr"), ("iw", "rtl")):
            js = ("const window={}; const location={search:''}; const navigator={language:'%s'};"
                  "const localStorage={getItem:()=>null,setItem:()=>{}}; const el={};"
                  "globalThis.document={documentElement:el};" % lang
                  + (ROOT / "i18n.js").read_text(encoding="utf-8") + "\nconsole.log(JSON.stringify([LANG, el.dir, i18nLangs()]))")
            out = json.loads(subprocess.run([NODE, "-"], input=js, capture_output=True, text=True, check=True).stdout)
            self.assertEqual(out[1], want, lang)
            self.assertEqual(out[2], ["en", "ru", "he"])


if __name__ == "__main__":
    unittest.main()
