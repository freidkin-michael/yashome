"""The house's problems on an administrator's phone: GET /api/family/me/problems lists the watchdog's open issues and those solved
in the last day, in the house's language, and finds the problem a notice's key names; any other caller gets 403. The app: a notice's
tap opens that problem (ProblemsActivity, a PendingIntent per key), the list refreshes by a pull, the header's problems icon is for
administrators only."""
import json
import os
import pathlib
import re
import sys
import time

import pytest
from fastapi.testclient import TestClient

import app as core

me = sys.modules["yashome_plugins.family"]
wd = sys.modules["yashome_plugins.watchdog"]
HOUSE = {"Authorization": "Bearer " + os.environ["DASHBOARD_TOKEN"]}
ADMIN, FULL, KID = ("yfd_admin-token-for-tests-only-000000000", "yfd_full-token-for-tests-only-0000000000",
                    "yfd_kid-token-for-tests-only-00000000000")
URL = "/api/family/me/problems"
APP = pathlib.Path(me.__file__).parent / "app" / "app"
SRC = APP / "src" / "main" / "java" / "com" / "yash" / "home"
RES = APP / "src" / "main" / "res"
IEEE = "0x00000000aabbccdd"


def _phone(tok):
    return {"Authorization": "Bearer " + tok}


@pytest.fixture(autouse=True)
def _api_names_resolve_again():
    yield
    for name in core.PLUGIN_API:
        vars(core).pop(name, None)


@pytest.fixture
def house(monkeypatch):
    seen = sorted(core.DEVICES)[0]
    me.DB.write_text(json.dumps({
        "boss": {"sha256": me._sha(ADMIN), "name": "Boss", "admin": True},
        "adult": {"sha256": me._sha(FULL), "name": "Adult"},
        "kid": {"sha256": me._sha(KID), "name": "Kid", "rights": {seen: "view"}}}))
    me._cache["mtime"] = None
    for d in (wd._issues, wd._closed, wd._pending, wd._pending_words):
        d.clear()
    wd._resolved.clear()
    monkeypatch.setattr(wd, "_save", lambda: None)
    monkeypatch.setattr(core, "emit_event", lambda *a, **k: None)
    monkeypatch.setitem(core.DEVICES, "test_lamp", {"id": "test_lamp", "name": "Test lamp", "category": "switch", "ieee": IEEE, "controls": []})
    monkeypatch.setitem(core.DEVICES, "test_mic", {"id": "test_mic", "name": "Test mic", "category": "voice", "controls": []})
    monkeypatch.delitem(core.DEVICES, "presence", raising=False)             # the suite's fixtures have a device of that id
    monkeypatch.setattr(core, "get_rooms", lambda: [{"id": "hall", "name": "Hall", "devices": ["test_lamp"]}])
    monkeypatch.setattr(core, "house_lang", lambda: "en")
    yield monkeypatch
    me.DB.unlink(missing_ok=True)
    for d in (wd._issues, wd._closed):
        d.clear()
    wd._resolved.clear()


def _gone(key, subject, name, mins, now):
    return {key: ("alert", subject, wd._msg((wd.GONE, name, mins, "10:00", "mqtt"), hint=wd.HINT_GONE))}


def _open_two(now):
    """A lamp offline (red) and a tablet's parts offline (one issue of the panel), both a while ago."""
    found = {**_gone("gone:test_lamp", "test_lamp", "Test lamp (Hall)", 30, now), **_gone("gone:panel:tab", "test_mic", "Test tablet (Hall)", 20, now)}
    wd._sync("gone", found, now - 1800)
    wd._sync("presence", {"presence": ("warn", "presence", wd._msg((wd.PRESENCE, "home", "away", 40), hint=wd.HINT_PRESENCE))}, now - 60)


def test_an_administrator_phone_gets_the_open_problems_and_the_solved_ones_of_the_day(house):
    now = time.time()
    _open_two(now)
    wd._sync("gone", _gone("gone:panel:tab", "test_mic", "Test tablet (Hall)", 20, now), now - 120)    # the lamp is back
    r = TestClient(core.app).get(URL, headers=_phone(ADMIN))
    assert r.status_code == 200, r.text
    got = r.json()
    rows = {p["key"]: p for p in got["problems"]}
    assert [p["key"] for p in got["problems"]] == ["gone:panel:tab", "presence", "gone:test_lamp"]   # red first, then the rest, then solved
    assert got["count"] == 2
    lamp = rows["gone:test_lamp"]
    assert lamp["resolved"] is True and lamp["level"] == "ok" and lamp["until"] == int(now - 120) and lamp["since"] == int(now - 1800)
    assert lamp["device"] == "test_lamp" and lamp["notice"] == "watchdog.gone_test_lamp" and lamp["room"] == "Hall"
    tab = rows["gone:panel:tab"]
    assert tab["resolved"] is False and tab["level"] == "alert" and tab["until"] is None and tab["since"] == int(now - 1800)
    assert tab["name"] == "Test tablet (Hall)" and tab["device"] == "test_mic"                         # a panel's issue names its panel
    assert tab["text"] == "Test tablet (Hall): offline for 20 min, since 10:00 (mqtt)" and tab["hint"] == wd.HINT_GONE
    assert tab["title"] == "Device offline" and rows["presence"]["level"] == "warn" and rows["presence"]["device"] == ""
    assert rows["presence"]["text"] == "the phones say home, the router says away, for 40 min"
    assert got["focus"] is None


def test_a_solved_problem_older_than_a_day_and_one_open_again_are_not_listed_as_solved(house):
    now = time.time()
    wd._sync("gone", _gone("gone:test_lamp", "test_lamp", "Test lamp (Hall)", 30, now), now - 3 * 86400)
    wd._sync("gone", {}, now - 2 * 86400)                                                         # solved two days ago
    assert TestClient(core.app).get(URL, headers=_phone(ADMIN)).json()["problems"] == []
    wd._sync("gone", _gone("gone:test_lamp", "test_lamp", "Test lamp (Hall)", 30, now), now - 600)
    wd._sync("gone", {}, now - 300)
    wd._sync("gone", _gone("gone:test_lamp", "test_lamp", "Test lamp (Hall)", 30, now), now - 60)    # and lost again
    got = TestClient(core.app).get(URL, headers=_phone(ADMIN)).json()["problems"]
    assert [(p["key"], p["resolved"]) for p in got] == [("gone:test_lamp", False)]


def test_only_an_administrator_phone_gets_the_list(house):
    c = TestClient(core.app)
    for h in (_phone(FULL), _phone(KID), HOUSE):
        assert c.get(URL, headers=h).status_code == 403, h
    assert c.get(URL).status_code == 401
    data = json.loads(me.DB.read_text())
    data["boss"]["rights"] = {}                                       # the mark without full access counts for nothing
    me.DB.write_text(json.dumps(data))
    me._cache["mtime"] = None
    assert c.get(URL, headers=_phone(ADMIN)).status_code == 403


def test_without_the_watchdog_the_list_is_empty(house):
    _open_two(time.time())
    house.delitem(core.PROVIDED, "watchdog")
    got = TestClient(core.app).get(URL + "?key=watchdog.gone_test_lamp", headers=_phone(ADMIN)).json()
    assert got["problems"] == [] and got["count"] == 0
    assert got["focus"] == {"notice": "watchdog.gone_test_lamp", "problem": "", "device": "", "open": False}


@pytest.mark.parametrize("lang", ["he", "ru"])
def test_the_texts_are_in_the_house_language(house, lang):
    house.setattr(core, "house_lang", lambda: lang)
    _open_two(time.time())
    words = json.loads((pathlib.Path(wd.__file__).parent / "i18n.json").read_text(encoding="utf-8"))[lang]
    mine = json.loads((pathlib.Path(me.__file__).parent / "i18n.json").read_text(encoding="utf-8"))[lang]
    rows = {p["key"]: p for p in TestClient(core.app).get(URL, headers=_phone(ADMIN)).json()["problems"]}
    tab = rows["gone:panel:tab"]
    assert tab["text"] == words[wd.GONE].format("Test tablet (Hall)", "20", "10:00", "mqtt")
    assert tab["hint"] == words[wd.HINT_GONE] and tab["title"] == mine["Device offline"] != "Device offline"
    assert rows["presence"]["title"] == mine["Presence disagrees"]
    assert rows["presence"]["text"].startswith(words[wd.PRESENCE].split("{0}")[0]) and "Test" not in rows["presence"]["text"]


def test_a_notice_key_finds_its_problem_open_or_solved(house):
    now = time.time()
    _open_two(now)
    c = TestClient(core.app)
    focus = lambda key: c.get(URL, params={"key": key}, headers=_phone(ADMIN)).json()["focus"]     # noqa: E731
    assert focus("watchdog.gone_panel_tab") == {"notice": "watchdog.gone_panel_tab", "problem": "gone:panel:tab", "device": "test_mic", "open": True}
    assert focus("zigbee." + IEEE) == {"notice": "zigbee." + IEEE, "problem": "gone:test_lamp", "device": "test_lamp", "open": True}
    wd._sync("gone", _gone("gone:panel:tab", "test_mic", "Test tablet (Hall)", 20, now), now - 120)
    assert focus("zigbee." + IEEE) == {"notice": "zigbee." + IEEE, "problem": "gone:test_lamp", "device": "test_lamp", "open": False}
    assert focus("watchdog.gone_test_lamp")["problem"] == "gone:test_lamp"
    assert focus("watchdog.gone") == {"notice": "watchdog.gone", "problem": "", "device": "", "open": True}    # a burst: the list
    wd._sync("gone", {}, now - 60)
    assert focus("watchdog.gone")["open"] is False
    assert focus("zigbee.0x0000000000000000") == {"notice": "zigbee.0x0000000000000000", "problem": "", "device": "", "open": False}
    wd._sync("radios", {"radio:zigbee": ("alert", "zigbee", wd._msg((wd.RADIO_ZB, 3, 6), hint=wd.HINT_RADIO)),
                        "radio:thread:tbr-1": ("alert", "thread:tbr-1", wd._msg((wd.RADIO_THREAD, "Attic", 7), hint=wd.HINT_RADIO))}, now)
    assert focus("zigbee.bridge")["problem"] == "radio:zigbee"
    assert focus("thread.tbr-1.radio") == {"notice": "thread.tbr-1.radio", "problem": "radio:thread:tbr-1", "device": "", "open": True}


# ---- the app ----------------------------------------------------------------------------------------------------
def _kt(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_a_notice_tap_opens_its_problem_once_per_key_wherever_the_app_is():
    src = _kt("Notice.kt")
    assert "getLaunchIntentForPackage" not in src
    assert "Intent(ctx, ProblemsActivity::class.java)" in src and ".putExtra(ProblemsActivity.EXTRA_KEY, key)" in src
    assert "Intent.FLAG_ACTIVITY_SINGLE_TOP" in src and "Intent.FLAG_ACTIVITY_CLEAR_TOP" in src and "Intent.FLAG_ACTIVITY_NEW_TASK" in src
    assert ".setData(ProblemsActivity.noticeUri(key))" in src                                     # one PendingIntent per key, its own extras
    assert re.search(r"PendingIntent\.getActivity\(ctx, n, open, PendingIntent\.FLAG_IMMUTABLE or PendingIntent\.FLAG_UPDATE_CURRENT\)", src)
    act = _kt("ProblemsActivity.kt")
    assert "override fun onNewIntent(intent: Intent)" in act and "setIntent(intent)" in act
    assert "SwipeRefreshLayout" in act and "setOnRefreshListener" in act
    assert "HomeApi.problems(" in act and "DashboardActivity.EXTRA_DEVICE" in act
    assert '"/api/family/me/problems' in _kt("HomeApi.kt")
    man = (APP / "src" / "main" / "AndroidManifest.xml").read_text(encoding="utf-8")
    block = re.search(r'<activity android:name="\.ProblemsActivity"[^>]*>', man)
    assert block and 'android:launchMode="singleTop"' in block.group(0) and 'android:exported="false"' in block.group(0)
    assert "androidx.swiperefreshlayout:swiperefreshlayout" in (APP / "build.gradle.kts").read_text(encoding="utf-8")


def test_the_header_problems_icon_is_for_administrators_only_and_a_device_card_opens_from_a_problem():
    dash = _kt("DashboardActivity.kt")
    assert "Header.problemsIcon(" in dash and "isVisible = admin" in dash
    assert "if (isAdmin) HomeApi.problems(" in dash                                                # nobody else asks the house
    assert "const val EXTRA_DEVICE" in dash and "openDevice(" in dash
    head = _kt("Header.kt")
    assert "fun problemsIcon(" in head and "R.drawable.ic_problems" in head and "R.color.problem_alert" in head


def test_the_problem_words_are_in_english_russian_and_hebrew_and_the_code_is_ascii():
    keys = set(re.findall(r'<string name="(problem[a-z_]*)"', (RES / "values" / "strings.xml").read_text(encoding="utf-8")))
    used = set(re.findall(r"R\.string\.(problem[a-z_]*)", _kt("ProblemsActivity.kt") + _kt("Header.kt") + _kt("DashboardActivity.kt")))
    assert used and used <= keys
    for lang in ("values-ru", "values-iw"):
        other = set(re.findall(r'<string name="(problem[a-z_]*)"', (RES / lang / "strings.xml").read_text(encoding="utf-8")))
        assert other == keys, lang
    for f in ("ProblemsActivity.kt", "Notice.kt", "Header.kt", "DashboardActivity.kt", "HomeApi.kt"):
        assert _kt(f).isascii(), f


def test_the_app_version_went_up():
    g = (APP / "build.gradle.kts").read_text(encoding="utf-8")
    assert int(re.search(r"versionCode = (\d+)", g).group(1)) >= 83
