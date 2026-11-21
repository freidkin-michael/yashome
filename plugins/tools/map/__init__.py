"""map: the floor plan of the house, with the devices and loads on it and what controls what. OWNER ONLY (the house token): every route
answers 403 to anyone else, and the dashboard shows the tab only when the first call succeeds.

Data: plugin-data/map/map.json (the house repository keeps its history) and the house's vector scheme beside it (scheme.svg). Coordinates are 0..1 of the scheme.
An ITEM is a registry device that has a place ("device") or a load that has no device of its own - a lamp, a socket, a boiler ("load"); a LINK says
which channel of which device controls a load. Links the house already knows (rules, panel buttons, IR blasters) are computed on demand and
never stored (GET /api/map/auto)."""
import asyncio
import hashlib
import json
import math
import pathlib
import re
import xml.etree.ElementTree as ET
import threading
import time
import uuid
from typing import Optional

from fastapi import HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import ConfigDict, Field

import app as core

PLUGIN = {"name": "Home map", "version": "1.0.0", "icon": "map",
          "title": "Home map",
          "description": ("The floor plan with the rooms and every device in its place, live; the rooms of "
                          "the dashboard come from it."),
          "menu_id": "rooms",
          "menu_group": "house",
          "menu_order": 10,
          "menu_title": "Home map",
          "menu_expl": "The plan of the house; tap a room to rename it, pick its thermometer or delete it"}

# The rest of this plug-in is split for reading into parts/NN_<name>.py: core.run_parts runs them here, in PARTS
# order, in this one namespace (as app.py runs core/*.py), so they share every name and the routes keep their order.
# A part is not a module; tools/plugin_source.py joins them for lint. Tracebacks name the part file and its own line.
PARTS = ('00_base', '01_validation', '02_map', '03_scheme', '04_underlay', '05_things', '06_rooms', '07_links', '08_facts', '09_wiring', '10_prefs')
core.run_parts(globals(), __file__, PARTS)
