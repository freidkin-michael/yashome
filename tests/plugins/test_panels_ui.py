"""panels ui.js in headless Chrome (panels_ui/apk.html, a stub Home): the launcher row names the published version and
draws a QR of its download with the address under it; a tablet behind it shows "old -> new" with its update error,
also for a build that ended while the tab was open (its line: "update available", the versions under Advanced); each tablet's
watchdog row shows on/off, its minutes, and its last raise or that the house cannot restart it. A card carries its room, Delete
and a tablet's Pair again as icons, nothing of the builder (its settings, open, beside, flash are there): a click on the card opens
it in the builder, a click on a control never; one switch over the cards fits every panel's content (mixed shown), Delete asks
first, and Pair a panel offers a tablet or an ESP screen."""
import html
import json
import pathlib
import re
import shutil
import subprocess
import time

import pytest

CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
PAGE = pathlib.Path(__file__).parent / "panels_ui" / "apk.html"


@pytest.mark.skipif(not CHROME, reason="no Chrome")
def test_the_launcher_row_names_its_version_and_a_tablet_behind_it_shows_the_step():
    dom = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-sandbox", "--allow-file-access-from-files", "--virtual-time-budget=10000",
                          "--dump-dom", PAGE.as_uri()], capture_output=True, text=True, timeout=60).stdout
    got = json.loads(html.unescape(re.search(r"<title>(.*)</title>", dom).group(1)))
    assert got["errors"] == [] and "error" not in got, got
    assert got["row"] == "panel.apk · 3.33 (37) · WHEN"              # the build that ended while the tab was open   # i18n
    assert got["qrHidden"] is False and got["qr"] == [True, True] and got["qrToggled"] is True
    assert got["details"] == 0                                                   # no "Manage panels" list: the cards carry it
    hall, kit, knob = got["cards"]
    # no pen, screen or chip on a card: the builder does that; a click on the card opens it there
    assert hall["acts"] == ["pn-repair", "room:", "pn-del"] and hall["note"] == "never seen"   # i18n
    assert knob["acts"] == ["room:", "pn-del"] and kit["acts"] == ["room:r1", "pn-del"]
    assert [hall["fit"], kit["fit"], knob["fit"]] == [False, False, False]      # no switch on a card
    assert got["builderRows"] == []                                              # the builder's settings are in the builder
    # one switch over the cards for every panel but the knob: hall off, kit on = mixed; a click turns all on, the next all off
    assert got["fitTop"] == [True, "Fit content to widgets 1/2"]                 # i18n; on of the panels it switches
    assert got["fitStates"] == [["mixed", False, True, "1/2"], ["true", True, False, ""], ["false", False, False, ""]]
    assert got["fitPuts"] == [["/api/panels/fit-all", {"on": True}], ["/api/panels/fit-all", {"on": False}]] and got["fitOnControl"] is False
    assert kit["note"] == "The screen is not on the network: switch it on"       # i18n
    assert hall["titles"] == ["Pair again", "Delete"]   # i18n
    assert hall["textButtons"] == [] and kit["textButtons"] == []               # icons only on a card
    assert got["builderOnControl"] is False and got["builderOnPicture"] is True
    assert "/panel-builder?embed=1&panel=kit" in got["builderOnCard"], got["builderOnCard"]
    assert got["asked"] == ["Delete panel Hall? What is on it goes, and its tablet must be connected again."]   # i18n
    assert got["chooser"] == ["__panels_pair_kind__", True, True]
    assert got["tablets"] == ["update available · the update failed", "update available"]   # i18n; the versions are under Advanced
    assert got["more"] == ["launcher 3.28 → 3.33 · update failed: no space", "launcher 3.32 → 3.33"]   # i18n
    at = time.strftime("%H:%M", time.localtime(1790000000))
    assert got["watch"] == [[True, f"Raise the launcher if it fell after min at most once in min last raise: {at} · failed: unreachable", "2", "10"],   # i18n
                            [False, "Raise the launcher if it fell after min at most once in min the house cannot restart it: turn on network debugging on the tablet", "3", "15"]]
