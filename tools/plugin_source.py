"""Print a split plug-in (<dir>/__init__.py with PARTS, its code in <dir>/parts/NN_<name>.py) as one text, in the order
its __init__ runs the parts: one namespace, so `make lint` checks this text (undefined names, a name defined twice,
unused imports) the way it checked one file. Usage: plugin_source.py <plug-in dir>"""
import ast
import pathlib
import sys
d = pathlib.Path(sys.argv[1])
init = (d / "__init__.py").read_text(encoding="utf-8")
parts = next(ast.literal_eval(n.value) for n in ast.parse(init).body
             if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "PARTS")
sys.stdout.write(init + "".join("\n\n" + (d / "parts" / f"{p}.py").read_text(encoding="utf-8") for p in parts))
