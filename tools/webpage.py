"""The dashboard's script and style: web/js/*.js (in the order of their names) and web/app.css; and the
script of a plug-in, its ui.js or its ui/NN_<name>.js parts joined.

The script runs in one function scope, as it always did: only what its Object.assign(window, ...) names
reaches the plug-ins and the onclick= attributes. The parts are pieces of that one function, so they are
served joined: GET /app.js = app_js(). page() gives index.html with both put back inline, the one file
the page used to be (the tests and tools/check_js.py read that). A plug-in split the same way is served
joined at /plugins/<id>/ui.js: plugin_ui_js(). Standard library only: the core loads it by its path, the
tests import it."""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
HEAD = "// One scope: only the names below reach window (the plug-ins' ui.js and the onclick= attributes).\n(() => {\n"
TAIL = "})();\n"


def js_parts(root=ROOT) -> list:
    return sorted((pathlib.Path(root) / "web" / "js").glob("*.js"))


def app_js(root=ROOT) -> str:
    return HEAD + "".join(p.read_text(encoding="utf-8") for p in js_parts(root)) + TAIL


def app_css(root=ROOT) -> str:
    return (pathlib.Path(root) / "web" / "app.css").read_text(encoding="utf-8")


def page(root=ROOT) -> str:
    """index.html with /app.css and /app.js put back inline."""
    html = (pathlib.Path(root) / "index.html").read_text(encoding="utf-8")
    link, script = '<link rel="stylesheet" href="/app.css">\n', '<script src="/app.js"></script>\n'
    if html.count(link) != 1 or html.count(script) != 1:
        raise ValueError("index.html must load /app.css and /app.js once each")
    return html.replace(link, "<style>\n" + app_css(root) + "</style>\n").replace(script, "<script>\n" + app_js(root) + "</script>\n")


def plugin_ui_files(d) -> list:
    """The files of a plug-in's script: its ui/NN_<name>.js parts in name order, else its ui.js, else none."""
    d = pathlib.Path(d)
    parts = sorted((d / "ui").glob("[0-9][0-9]_*.js"))
    return parts or ([d / "ui.js"] if (d / "ui.js").is_file() else [])


def _plugin_ui_pieces(d) -> list:
    """(file, header, text) per file of the script; a part gets a header naming it, a lone ui.js none."""
    files = plugin_ui_files(d)
    if files == [pathlib.Path(d) / "ui.js"]:
        return [(files[0], "", files[0].read_text(encoding="utf-8"))]
    out = []
    for f in files:
        t = f.read_text(encoding="utf-8")
        out.append((f, f"// ui/{f.name}\n", t if t.endswith("\n") or not t else t + "\n"))
    return out


def plugin_ui_js(d) -> "str | None":
    """What /plugins/<id>/ui.js serves: the parts joined, each after a one-line comment with its name; None without a script."""
    pieces = _plugin_ui_pieces(d)
    return "".join(h + t for _, h, t in pieces) if pieces else None


def plugin_ui_where(d, line: int):
    """(file, its own line) of line `line` (1-based) of plugin_ui_js(d); (None, line) for a header or past the end."""
    at = 0
    for f, h, t in _plugin_ui_pieces(d):
        at += h.count("\n")
        if line <= at:
            return None, line
        n = t.count("\n")
        if line <= at + n:
            return f, line - at
        at += n
    return None, line


def plugin_ui_dirs(root=ROOT) -> list:
    """Every plugins/<group>/<name>/ of the checkout with a script (ui.js or ui/ parts), for the checks that read them all."""
    return sorted(q for q in (pathlib.Path(root) / "plugins").glob("*/*") if q.is_dir() and plugin_ui_files(q))
