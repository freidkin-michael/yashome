"""Wall panels: layouts drawn by the builder, shown by a tablet browser (/panel-view.html) or an ESP screen.

A layout is configuration (plugin-data/panels/layouts.json); an ESP panel gets it retained on
panel/<name>/layout. An Android tablet runs the kiosk launcher: it finds the server through the
discovery module (discover.py), shows a code, a human binds it on the dashboard, and the launcher collects
a key of its own (`ypk_...`, only its sha256 is kept). The key opens only what a panel needs.
"""
import asyncio
import functools
import hashlib
import hmac
import ipaddress
import json
import math
import os
import queue
import re
import secrets
import socket
import struct
import threading
import time
from typing import List, Literal, Optional

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import Field, model_validator

import app as core

PLUGIN = {"name": "Wall panels", "version": "2.1.0", "icon": "screen"}

# The rest of this plug-in is split for reading into parts/NN_<name>.py: they run here, in PARTS order, in this one
# namespace (as app.py runs core/*.py), so they share every name and the routes keep their order. A part is not a
# module; tools/plugin_source.py joins them for lint. Tracebacks name the part file and its own line.
PARTS = ('00_base', '01_auth', '02_layouts', '03_register', '04_health', '05_voice', '06_heartbeat', '07_views', '08_launcher', '09_watch')
for _part in PARTS:
    _file = os.path.join(os.path.dirname(__file__), "parts", f"{_part}.py")
    with open(_file, encoding="utf-8") as _f:
        exec(compile(_f.read(), _file, "exec"), globals())
del _part, _file, _f
