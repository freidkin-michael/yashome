"""Family phones (the Yash! app): one pairing QR, a server token per phone, rights, revoke, ring.

The Firebase side (custom tokens, FCM pushes, /state) is the family-bridge companion, the container
family-bridge on this host. Without Firebase (FAMILY_FIREBASE_DB empty) the plug-in works through the dashboard alone: the QR holds only the address
and the token, and a ring goes down /api/family/live, which the app keeps open on the house's network.
This plug-in owns the server tokens: every QR
carries a fresh `yfd_...` token for that name and only its sha256 is kept; revoking drops it. The
house token never goes to a phone. Rights per name: none = full access; otherwise
{device: "view" | "control"} and every other device is hidden, in REST and in /ws.
"""
import asyncio
import base64
import hashlib
import hmac
import ipaddress
import json
import os
import pathlib
import re
import secrets
import shutil
import sys
import struct
import threading
import time
import zipfile
import urllib.error
import urllib.parse
from typing import Optional
import urllib.request

from fastapi import HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from pydantic import Field
from starlette.concurrency import run_in_threadpool

import app as core

from . import _ui

PLUGIN = {"name": "Family phones", "version": "2.3.0", "icon": "people",
          "title": "Family phones",
          "description": ("The Yash! app on the family's phones: their devices, who is home, ringing a "
                          "phone, the door while away."),
          "menu_group": "house",
          "menu_order": 20,
          "menu_title": "Family",
          "menu_expl": "The people of the house: phones, rights, the app"}

# The rest of this plug-in is split for reading into parts/NN_<name>.py: core.run_parts runs them here, in PARTS
# order, in this one namespace (as app.py runs core/*.py), so they share every name and the routes keep their order.
# A part is not a module; tools/plugin_source.py joins them for lint. Tracebacks name the part file and its own line.
PARTS = ('00_base', '01_members', '02_ring', '03_apk_build', '04_rights', '05_screen', '06_logs', '07_widget_loop', '08_apk_update', '09_home_net', '10_presence', '11_beacons', '12_prefs', '13_problems')
core.run_parts(globals(), __file__, PARTS)
