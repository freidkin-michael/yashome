"""The channels and modes of a matrix clock (an ESPHome node with two lights, a mode select and a text) read whole in
Russian and Hebrew: "Clock brightness" is not "<Clock> brightness", the select's options have enum: words."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
LABELS = ["Uptime", "WiFi Signal", "Heap Free", "Reset Reason", "Clock", "Clock brightness", "Clock colour", "Background",
          "Background brightness", "Background colour", "Mode", "Text"]
OPTIONS = ["Clock", "Text", "Test", "Off"]


def words(lang):
    head = "const window={RESTRICTED:false,HOUSE_LANG:'en'};const location={search:'?lang=%s'};const navigator={language:'en'};" % lang
    head += "const store={};const localStorage={getItem:k=>store[k],setItem:(k,v)=>{store[k]=v}};"
    tail = ("\nconsole.log(JSON.stringify({labels:%s.map(i18nLabel),options:%s.map(o=>i18n('enum:'+o))}));"
            % (json.dumps(LABELS), json.dumps(OPTIONS)))
    src = head + (ROOT / "i18n.js").read_text(encoding="utf-8") + tail
    return json.loads(subprocess.run([NODE, "-"], input=src, capture_output=True, text=True, check=True, timeout=20).stdout)


@unittest.skipUnless(NODE, "no node here")
class ClockLabels(unittest.TestCase):
    def test_every_channel_and_mode_reads_whole_in_russian_and_hebrew(self):
        # i18n: the letter ranges a translated label must be in (Cyrillic, Hebrew)
        for lang, letters in (("ru", "[\u0400-\u04ff]"), ("he", "[\u0590-\u05ff]")):
            got = words(lang)
            for en, x in zip(LABELS, got["labels"]):
                self.assertTrue(re.search(letters, x) and not re.search("[A-Za-z]{3}", x), (lang, en, x))
            for en, x in zip(OPTIONS, got["options"]):
                self.assertTrue(re.search(letters, x) and not x.startswith("enum:"), (lang, en, x))


if __name__ == "__main__":
    unittest.main()
