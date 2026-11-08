"""Every plug-in ui.js: no key twice in a HomePlugins.register({...}) object (a second onState silently replaced the
first in ir). Keys are read at the object's own indent, two spaces, as all plug-ins write them."""
import pathlib
import re

from tools.webpage import plugin_ui_js

ROOT = pathlib.Path(__file__).resolve().parents[2] / "plugins"


def _dupes(src: str) -> list:
    out, seen, on = [], set(), False
    for line in src.splitlines():
        if "HomePlugins.register({" in line:
            on, seen = True, set()
        elif on and line.startswith("});"):
            on = False
        elif on and (m := re.match(r"  ([A-Za-z_$][\w$]*)\s*:", line)):
            if m.group(1) in seen:
                out.append(m.group(1))
            seen.add(m.group(1))
    return out


def test_the_scan_finds_a_repeated_key():
    assert _dupes("HomePlugins.register({\n  onState: [a],\n  tabs: [],\n  onState: [b],\n});") == ["onState"]


def test_no_plugin_registers_a_key_twice():
    dirs = {p.parent for p in ROOT.rglob("ui.js")} | {p.parent.parent for p in ROOT.rglob("ui/[0-9][0-9]_*.js")}    # ui/ parts: as served
    hits = {str(q.relative_to(ROOT)): d for q in sorted(dirs) if (d := _dupes(plugin_ui_js(q)))}
    assert hits == {}
