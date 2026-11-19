"""media: the role Media player - mpv with a menu made for the touchmouse on the screen of a computer of the house.

A computer (plug-in computers) takes the role from its card (Install, helper/roles/media-install.sh): mpv waiting in its
user's graphical session (host/yashome-media.service) with its menu (host/media-menu.lua: voice, quality, subtitles,
opened by Enter, Menu or a right click - the touchmouse's keys), a local HLS proxy for the streams that need one
(host/media-proxy.py, 127.0.0.1:8767) and the player's ctl.py (plug-in player: the same commands, its own socket).
The house drives it like a player (plug-in player, when on: Films -> Watch on); this plug-in serves the files the
installer fetches and lets the role show on the Servers tab whether the plug-in player is on or not."""
import io
import json
import os
import tarfile
import time

from fastapi.responses import Response

import app as core

PLUGIN = {"name": "Media player", "version": "1.0.0", "icon": "play",
          "title": "Media player",
          "description": ("mpv with a touch menu (voice, quality, subtitles) on a computer at a TV; "
                          "installed from the computer's card.")}

_HERE = os.path.dirname(os.path.abspath(__file__))
_HOST = os.path.join(_HERE, "host")
CTL = os.path.join(_HERE, "..", "player", "host", "ctl.py")       # one ctl.py for both players
FILES = ("media-menu.lua", "media-proxy.py", "yashome-media.service", "yashome-media-proxy.service")
PROXY_PORT = 8767
# the menu's words (media-menu.lua keys) in English; labels.json carries them in the house's language
LABELS = {"voice": "Voice", "sound": "Sound", "quality": "Quality", "subs": "Subtitles", "off": "off", "subs_off": "Off",
          "auto": "Auto", "pause": "Pause", "resume": "Play", "close": "Close", "player": "Player"}


def labels(lang: str | None = None) -> dict:
    """The menu's words in that language (the house's by default); English where i18n.json has none."""
    lang = lang or core.house_lang()
    try:
        words = json.loads(open(os.path.join(_HERE, "i18n.json"), encoding="utf-8").read()).get(lang) or {}
    except (OSError, ValueError):
        words = {}
    return {k: words.get(v) or v for k, v in LABELS.items()}


def host_files():
    """What media-install.sh puts in /opt/yashome-media; no key in it."""
    def add(tar, name, data: bytes, mode):
        info = tarfile.TarInfo(name)
        info.size, info.mode, info.mtime = len(data), mode, int(time.time())
        tar.addfile(info, io.BytesIO(data))
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        add(tar, "ctl.py", open(CTL, "rb").read(), 0o755)
        for name in FILES:
            add(tar, name, open(os.path.join(_HOST, name), "rb").read(), 0o755 if name.endswith(".py") else 0o644)
        add(tar, "labels.json", json.dumps(labels(), ensure_ascii=False).encode(), 0o644)
        add(tar, "proxy.port", f"{PROXY_PORT}\n".encode(), 0o644)
    return Response(buf.getvalue(), media_type="application/gzip")


core.app.add_api_route("/plugins/media/host.tar.gz", host_files, methods=["GET"])
core.open_route(host_files)
