"""Plug-ins reach each other only through core.use(name) (what core.provide or the loader offers), never through
sys.modules or another plug-in's _private names; `after` orders the load without bringing a plug-in in."""
import ast
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import pluginlib  # noqa: E402

# what is left to move, per file: (sys.modules lookups of another plug-in, _private reads through such a handle), owner.
# A fix lowers its numbers here in the same commit; a new lookup or private read anywhere fails.
DEBT = {
    "plugins/tools/computers/__init__.py": (0, 1, "map session: a role plug-in's _cfg (its config offered publicly)"),
    "plugins/tools/map/__init__.py": (7, 6, "map session: R3 (MAP_THINGS / MAP_LINKS hooks)"),
    "plugins/tools/pair/__init__.py": (1, 4, "d0: provision and its privates"),
    "plugins/tools/connect/__init__.py": (0, 7, "d0 (onboarding): zigbee._pairing, panels._pair_load, panels._esp"),
    "plugins/tools/family/parts/03_apk_build.py": (1, 0, "d0: build"),
    "plugins/tools/family/parts/11_beacons.py": (1, 1, "d0: map._load (map offers the placed devices)"),
    "plugins/tools/family/_ui.py": (1, 0, "d0: tv"),
    "plugins/devices/switchbot/__init__.py": (1, 2, "d0: pair._load, _levels"),
    "plugins/transports/thread/__init__.py": (0, 1, "pair._taken: pair offers it (d0), then thread uses it"),
}


def _plugin_key(node) -> bool:
    """A key into sys.modules that names a plug-in package (by its name, or built from __package__ / __name__)."""
    src = ast.unparse(node)
    return "yashome_plugins" in src or (("__package__" in src or "__name__" in src) and src != "__package__")


def _is_lookup(node) -> bool:
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
        v = node.func.value
        return ast.unparse(v) == "sys.modules" and bool(node.args) and _plugin_key(node.args[0])
    if isinstance(node, ast.Subscript) and ast.unparse(node.value) == "sys.modules":
        return _plugin_key(node.slice)
    return False


def _is_use(node) -> bool:
    return isinstance(node, ast.Call) and ast.unparse(node.func) == "core.use"


def scan(path: pathlib.Path) -> tuple:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    lookups = sum(1 for n in ast.walk(tree) if _is_lookup(n))
    handles, getters = set(), set()
    for f in (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
        if any(isinstance(r, ast.Return) and r.value is not None and any(_is_lookup(x) or _is_use(x) for x in ast.walk(r.value))
               for r in ast.walk(f)):
            getters.add(f.name)                                          # def _pair(): return core.use("pair")
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and any(_is_lookup(x) or _is_use(x) or (isinstance(x, ast.Call) and ast.unparse(x.func) in getters)
                                             for x in ast.walk(n.value)):
            for t in n.targets:
                handles.update(x.id for x in ast.walk(t) if isinstance(x, ast.Name))
    def handle(v) -> bool:
        return (isinstance(v, ast.Name) and v.id in handles) or _is_use(v) or _is_lookup(v) or \
            (isinstance(v, ast.Call) and ast.unparse(v.func) in getters)

    def private_name(s) -> bool:
        return isinstance(s, str) and s.startswith("_") and not s.startswith("__")
    private = 0
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and private_name(n.attr) and handle(n.value):
            private += 1                                                 # pm._taken
        elif isinstance(n, ast.Call) and ast.unparse(n.func) in ("getattr", "hasattr", "setattr") and len(n.args) >= 2 \
                and isinstance(n.args[1], ast.Constant) and private_name(n.args[1].value) and handle(n.args[0]):
            private += 1                                                 # getattr(core.use("x"), "_y")
    return lookups, private


def test_plugins_reach_each_other_only_through_core_use():
    got = {}
    for p in sorted((ROOT / "plugins").rglob("*.py")):
        if "/tests/" in str(p) or "/app/" in str(p.relative_to(ROOT)):
            continue
        n = scan(p)
        if any(n):
            got[str(p.relative_to(ROOT))] = n
    want = {k: v[:2] for k, v in DEBT.items()}
    assert got == want, "a plug-in reached another one around core.use (or a fix left DEBT behind): " + repr(
        {k: (got.get(k), want.get(k)) for k in set(got) | set(want) if got.get(k) != want.get(k)})


def test_after_orders_the_load_and_brings_nothing_in(tmp_path):
    for name, after in (("alpha", "zulu"), ("zulu", ""), ("mid", "absent")):
        d = tmp_path / name
        d.mkdir()
        (d / "__init__.py").write_text("")
        if after:
            (d / "after").write_text(f"# first\n{after}\n")
    found, _ = pluginlib.discover([tmp_path])
    assert pluginlib.plan(found, None)["on"] == ["zulu", "alpha", "mid"]          # zulu first for alpha; "absent" is no error
    assert pluginlib.plan(found, {"alpha"})["on"] == ["alpha"]                    # after is no requirement: zulu stays off


def test_use_gives_what_a_plugin_provides_and_none_for_the_rest():
    import pytest
    import app as core
    assert core.use("no-such-plug-in") is None
    api = object()
    core.provide("zz_test_api", api)
    try:
        assert core.use("zz_test_api") is api
        core.provide("zz_test_api", api)                                   # the same again: fine
        with pytest.raises(ValueError):
            core.provide("zz_test_api", object())                          # another one under a taken name: refused
        assert core.use("zz_test_api") is api
    finally:
        core.PROVIDED.pop("zz_test_api", None)


def test_the_scan_sees_a_private_read_by_getattr(tmp_path):
    f = tmp_path / "x.py"
    f.write_text('import app as core\ndef f():\n    return getattr(core.use("pair"), "_taken", None)\n')
    assert scan(f) == (0, 1)
