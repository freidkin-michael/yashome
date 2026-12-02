"""The panels plug-in asks for the published launcher (/plugins/panels/app) only where the server serves it: a restricted
server (the demo) that refuses the route is not asked, so a guest's console shows no 403."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

UI = Path(__file__).resolve().parents[2] / "plugins" / "devices" / "panels" / "ui.js"
NODE = shutil.which("node")


def asked(window):
    src = UI.read_text(encoding="utf-8")
    m = re.search(r"\n(    // the launcher the tablets update to.*?\n    if \(appOpen\).*?\n)", src, re.S)
    assert m, "the guarded request is not in ui.js"
    js = ("const window = %s; let published = 'x', calls = [];\n"
          "const Home = {api: async p => { calls.push(p); return {code: 1}; }};\n"
          "(async () => {\n%s\nconsole.log(JSON.stringify({calls, published}));\n})();") % (json.dumps(window), m.group(1))
    return json.loads(subprocess.run([NODE, "-"], input=js, capture_output=True, text=True, check=True, timeout=20).stdout)


@unittest.skipUnless(NODE, "no node here")
class LauncherRequest(unittest.TestCase):
    def test_a_house_asks(self):
        self.assertEqual(asked({"RESTRICTED": False})["calls"], ["/plugins/panels/app"])

    def test_a_restricted_server_that_refuses_the_route_is_not_asked(self):
        r = asked({"RESTRICTED": True, "RESTRICTED_ROUTES": ["GET /api/panels"]})
        self.assertEqual((r["calls"], r["published"]), ([], None))

    def test_a_restricted_server_that_allows_it_is_asked(self):
        r = asked({"RESTRICTED": True, "RESTRICTED_ROUTES": ["GET /plugins/panels/app"]})
        self.assertEqual(r["calls"], ["/plugins/panels/app"])


if __name__ == "__main__":
    unittest.main()
