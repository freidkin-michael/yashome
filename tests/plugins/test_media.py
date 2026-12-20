"""media: the role Media player - its files for the installer (ctl.py of the player, the menu, the proxy, the units, the
menu's words), ctl.py in its folder (its socket, the proxy, the menu), the proxy itself (headers in the path, playlists
rewritten, retries, the server that answered, segments ahead), the plug-in player driving it, computers installing it."""
import importlib.util
import io
import json
import re
import shutil
import sys
import tarfile
from pathlib import Path

import threading
import time

import pytest
from fastapi.testclient import TestClient

import app as core

REPO = Path(__file__).resolve().parents[2]
me = sys.modules["yashome_plugins.media"]
player = sys.modules["yashome_plugins.player"]
pcs = sys.modules["yashome_plugins.computers"]
HOUSE = {"Authorization": "Bearer test-token-not-real"}
HOST = REPO / "plugins/tools/media/host"


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


proxy = load(HOST / "media-proxy.py", "media_proxy")


@pytest.fixture
def media_ctl(tmp_path):
    """ctl.py as installed in /opt/yashome-media: a copy in a folder of that name, with its proxy.port beside it."""
    d = tmp_path / "yashome-media"
    d.mkdir()
    shutil.copy(REPO / "plugins/tools/player/host/ctl.py", d / "ctl.py")
    (d / "proxy.port").write_text("8767\n")
    return load(d / "ctl.py", "media_ctl")


class Mpv:
    """What ctl.run needs of mpv: commands logged, properties kept."""

    def __init__(self):
        self.log, self.props = [], {"idle-active": True, "volume": 100.0, "mute": False}

    def __call__(self, *cmd):
        self.log.append(list(cmd))
        if cmd[0] == "set_property":
            self.props[cmd[1]] = cmd[2]
        if cmd[0] == "loadfile":
            self.props.update({"idle-active": False, "path": cmd[1]})

    def get(self, prop, default=None):
        return self.props.get(prop, default)


def test_the_installer_gets_ctl_the_menu_the_proxy_the_units_and_the_words_without_the_token(monkeypatch):
    c = TestClient(core.app)
    monkeypatch.setattr(core, "house_lang", lambda: "ru")
    r = c.get("/plugins/media/host.tar.gz")
    assert r.status_code == 200
    with tarfile.open(fileobj=io.BytesIO(r.content)) as t:
        assert sorted(t.getnames()) == ["ctl.py", "labels.json", "media-menu.lua", "media-proxy.py", "proxy.port",
                                        "yashome-media-proxy.service", "yashome-media.service"]
        assert t.getmember("ctl.py").mode == 0o755 and t.getmember("media-proxy.py").mode == 0o755
        assert t.getmember("yashome-media.service").mode == 0o644 and t.getmember("ctl.py").uid == 0
        assert t.extractfile("ctl.py").read() == (REPO / "plugins/tools/player/host/ctl.py").read_bytes()
        words = json.loads(t.extractfile("labels.json").read())
        assert t.extractfile("proxy.port").read().strip() == b"8767"
    assert words["voice"] == "Озвучка" and words["subs_off"] == "Выключены" and set(words) == set(me.LABELS)   # i18n: the menu's words
    assert me.labels("en") == me.LABELS and me.labels("xx")["close"] == "Close"           # no dictionary: English


def test_the_menus_words_and_keys_match_its_script():
    lua = (HOST / "media-menu.lua").read_text()
    table = re.search(r"local L = \{(.*?)\}", lua, re.S).group(1)
    assert set(re.findall(r"(\w+) = \"", table)) == set(me.LABELS)                       # every word labels.json can carry
    menu_keys = set(re.findall(r'"(\w+)"', re.search(r"local MENU_KEYS = \{(.*?)\}", lua).group(1)))
    open_keys = set(re.findall(r'"(\w+)"', re.search(r"local OPEN_KEYS = \{(.*?)\}", lua).group(1)))
    assert open_keys == {"ENTER", "KP_ENTER", "MENU", "MBTN_RIGHT"}
    assert not menu_keys & open_keys            # one section per script: closing the menu must not drop the open keys
    assert {"UP", "DOWN", "BACK", "MBTN_LEFT", "WHEEL_UP", "WHEEL_DOWN"} <= menu_keys
    unit = (HOST / "yashome-media.service").read_text()
    assert "--script=/opt/yashome-media/media-menu.lua" in unit and "%t/yashome-media/mpv.sock" in unit
    assert "RuntimeDirectory=yashome-media" in unit
    assert "ExecStart=/opt/yashome-media/venv/bin/python /opt/yashome-media/media-proxy.py 8767" in (
        HOST / "yashome-media-proxy.service").read_text()


def test_ctl_in_the_media_folder_uses_its_socket_and_the_plain_one_its_own(media_ctl):
    assert media_ctl.ROLE_DIR == "yashome-media" and media_ctl.SOCK.endswith("/yashome-media/mpv.sock")
    plain = load(REPO / "plugins/tools/player/host/ctl.py", "plain_ctl")
    assert plain.ROLE_DIR == "yashome-player" and plain.proxy_port() is None


def test_ctl_sends_a_proxied_film_with_its_menu_to_the_menu_script(media_ctl):
    m = Mpv()
    voices = [{"title": "Dub", "qualities": ["720", "480"], "urls": {"480": "https://cdn.example.com/m/480.m3u8",
                                                                     "720": "https://cdn.example.com/m/720.m3u8"},
               "subs": [{"title": "English", "lang": "eng", "url": "https://site.example.com/e.vtt"}]},
              {"title": "Original", "urls": {"480": "https://cdn.example.com/o/480.m3u8"}}]
    media_ctl.run({"cmd": "play", "url": "https://cdn.example.com/m/480.m3u8", "title": "A film", "start": 1596, "proxy": True,
                   "headers": {"Referer": "https://site.example.com/"},
                   "menu": {"voice": 1, "quality": "480", "voices": voices}}, m)
    msg = next(c for c in m.log if c[0] == "script-message")
    assert msg[1] == "media-load" and not any(c[0] == "loadfile" for c in m.log)       # the script opens it
    d = json.loads(msg[2])
    assert (d["title"], d["start"], d["voice"], d["quality"]) == ("A film", 1596, 1, "480")
    u = d["voices"][0]["urls"]["480"]
    assert u.startswith("http://127.0.0.1:8767/p/") and u.endswith("/https/cdn.example.com/m/480.m3u8")
    h, url, _ = proxy.split(u.split("127.0.0.1:8767", 1)[1])
    assert h == {"Referer": "https://site.example.com/"} and url == "https://cdn.example.com/m/480.m3u8"
    assert d["voices"][0]["subs"][0]["url"].startswith("http://127.0.0.1:8767/p/")
    assert d["voices"][1]["qualities"] == ["480"]                                       # none given: its addresses'
    assert m.props["http-header-fields"] == [] and m.props["pause"] is False            # the headers went to the proxy
    m2 = Mpv()                                                                          # no menu: ctl opens it, proxied
    media_ctl.run({"cmd": "play", "url": "https://cdn.example.com/a%20b.m3u8", "proxy": True}, m2)
    load_ = next(c for c in m2.log if c[0] == "loadfile")
    assert load_[1] == "http://127.0.0.1:8767/p/e30/https/cdn.example.com/a%20b.m3u8"
    for bad in ({"menu": {"voices": []}}, {"menu": {"voices": [{"urls": {"1": "file:///x"}}]}}, {"menu": "x"}):
        with pytest.raises(media_ctl.Error):
            media_ctl.run({"cmd": "play", "url": "https://cdn.example.com/a.m3u8", **bad}, Mpv())


def test_the_plain_player_refuses_a_proxy_film_and_ignores_a_menu():
    plain = load(REPO / "plugins/tools/player/host/ctl.py", "plain_ctl2")
    with pytest.raises(plain.Error, match="media player"):
        plain.run({"cmd": "play", "url": "https://cdn.example.com/a.m3u8", "proxy": True}, Mpv())
    m = Mpv()
    plain.run({"cmd": "play", "url": "https://cdn.example.com/a.m3u8",
               "menu": {"voices": [{"urls": {"480": "https://cdn.example.com/a.m3u8"}}]}}, m)
    assert ["loadfile", "https://cdn.example.com/a.m3u8", "replace"] in m.log and not any(c[0] == "script-message" for c in m.log)


def test_the_proxy_reads_its_headers_from_the_path_and_takes_nothing_else():
    h = proxy.encode_headers({"Referer": "https://site.example.com/", "Origin": "https://site.example.com"})
    got, url, prefix = proxy.split(f"/p/{h}/https/cdn.example.com/movies/1/480.mp4:hls:manifest-v1-a4.m3u8")
    assert got == {"Referer": "https://site.example.com/", "Origin": "https://site.example.com"}
    assert url == "https://cdn.example.com/movies/1/480.mp4:hls:manifest-v1-a4.m3u8" and prefix == f"/p/{h}/"
    bad = proxy.encode_headers({"Bad name": "x", "X": "a\r\nB: c", "Ok": "fine"})
    assert proxy.split(f"/p/{bad}/https/a.example.com/x")[0] == {"Ok": "fine"}
    assert proxy.split("/p/e30/file/etc/passwd") is None and proxy.split("/etc/passwd") is None
    assert proxy.decode_headers("!!!") == {} and proxy.decode_headers(proxy.encode_headers({})) == {}


def test_a_playlist_comes_back_with_every_address_through_the_proxy_in_order():
    text = ("#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI=\"key.bin\"\n#EXTINF:6.0,\n./720.mp4:hls:seg-1-v1-a4.ts\n"
            "#EXTINF:6.0,\nhttps://other.example.com/seg-2.ts\n")
    out, order = proxy.rewrite_playlist(text, "https://edge.example.com/movies/1/720.mp4:hls:manifest.m3u8", "/p/e30/")
    assert order == ["/p/e30/https/edge.example.com/movies/1/720.mp4:hls:seg-1-v1-a4.ts", "/p/e30/https/other.example.com/seg-2.ts"]
    assert 'URI="/p/e30/https/edge.example.com/movies/1/key.bin"' in out and "#EXTINF:6.0," in out


class Up:
    """A flaky upstream: the first tries fail, a redirect names the server that answered."""

    def __init__(self, bodies, fail=1):
        self.bodies, self.fail, self.seen = bodies, fail, []

    def _get(self, url, headers):
        self.seen.append((url, headers))
        if self.fail:
            self.fail -= 1
            raise OSError("timed out")
        path = url.split("://", 1)[1].split("/", 1)[1]
        body = self.bodies.get(path)
        return (200, "video/mp2t", body, "https://edge.example.com/" + path) if body is not None else (404, "", b"", url)


def test_the_proxy_retries_remembers_the_server_and_fetches_the_next_segments_ahead(monkeypatch):
    monkeypatch.setattr(proxy.time, "sleep", lambda s: None)
    playlist = "#EXTM3U\n" + "".join(f"#EXTINF:6,\nseg-{i}.ts\n" for i in range(1, 8))
    bodies = {"m/v.m3u8": playlist.encode(), **{f"m/seg-{i}.ts": f"S{i}".encode() for i in range(1, 8)}}
    up = proxy.Upstream()
    fake = Up(bodies)
    monkeypatch.setattr(up, "_get", fake._get)
    p = proxy.Proxy(up)
    h = proxy.encode_headers({"Referer": "https://site.example.com/"})
    code, ctype, body = p.get(f"/p/{h}/https/host.example.com/m/v.m3u8")
    assert code == 200 and ctype == "application/vnd.apple.mpegurl" and len(fake.seen) == 2     # one retry
    assert fake.seen[-1][1] == {"Referer": "https://site.example.com/"} and up.edge == {"host.example.com": "edge.example.com"}
    first = body.decode().splitlines()[2]
    assert first == f"/p/{h}/https/edge.example.com/m/seg-1.ts"
    assert p.get(first)[2] == b"S1"
    p.pool.shutdown(wait=True)                                    # segments 2-5 came ahead
    p.pool = proxy.ThreadPoolExecutor(3)
    assert {f"/p/{h}/https/edge.example.com/m/seg-{i}.ts" for i in range(2, 6)} <= set(p.cache)
    assert p.get(f"/p/{h}/https/edge.example.com/m/seg-3.ts")[2] == b"S3"                       # from the cache:
    assert sum(1 for u, _ in fake.seen if u.endswith("/seg-3.ts")) == 1                             # asked once
    p2 = proxy.Proxy(up)
    assert p2.get(f"/p/{h}/https/host.example.com/m/none.ts")[0] == 404
    fake.fail = 99
    with pytest.raises(OSError):
        p2.get(f"/p/{h}/https/host.example.com/m/seg-7.ts")


def test_a_fetch_with_no_answer_gets_a_second_one_beside_it_and_the_first_good_answer_wins(monkeypatch):
    """The film CDN leaves some new connections hanging (20.11): after HEDGE_S a second fetch runs; both failing is an error."""
    monkeypatch.setattr(proxy, "HEDGE_S", 0.2)
    monkeypatch.setattr(proxy.time, "sleep", lambda s: None)
    up = proxy.Upstream(sessions=2)
    calls, release = [], threading.Event()

    def get(url, headers):
        calls.append(url)
        if len(calls) == 1:
            release.wait(5)                                   # the hanging one
            return 200, "video/mp2t", b"late", url
        return 200, "video/mp2t", b"fast", url

    monkeypatch.setattr(up, "_get", get)
    t = time.monotonic()
    assert up.fetch("https://cdn.example.com/s.ts", {})[2] == b"fast" and time.monotonic() - t < 2 and len(calls) == 2
    release.set()
    monkeypatch.setattr(up, "_get", lambda url, h: (_ for _ in ()).throw(OSError("timed out")))
    with pytest.raises(OSError):
        up.fetch("https://cdn.example.com/s.ts", {})
    assert proxy.AHEAD * 6 >= 180 and proxy.CONNECT_S <= 2                     # 3 min of film ahead, a hanging connect let go


@pytest.fixture
def house(monkeypatch, tmp_path):
    calls = []

    def helper(method, path, body=None, timeout=15):
        calls.append((path, body))
        if path == "/v1/hosts/player":
            return {"ok": True, "state": {"idle": body["cmd"] != "play"}}
        if path == "/v1/hosts/run":
            return {"run": {"host": body["host"], "role": body["role"], "state": "running"}}
        return {}

    monkeypatch.setattr(core, "_helper", helper)
    monkeypatch.setattr(core, "get_status", lambda dev: {})
    monkeypatch.setattr(pcs, "DATA", tmp_path / "computers.json")
    monkeypatch.setattr(pcs, "_computers", {
        "living-pc": {"name": "living-pc", "host": "192.0.2.61", "user": "tester"},
        "bedroom": {"name": "bedroom", "host": "192.0.2.62", "user": "tester"},
        "both": {"name": "both", "host": "192.0.2.64", "user": "tester"},
        "kid": {"name": "Kid PC", "host": "192.0.2.63", "user": "kid", "wsl": "Ubuntu/kid"},
        "dell": {"name": "Dell", "host": "192.0.2.10", "user": "tester"}})
    monkeypatch.setattr(pcs, "_status", {"living-pc": {"ok": True, "roles": ["media"]}, "bedroom": {"ok": True, "roles": ["player"]},
                                         "both": {"ok": True, "roles": ["player", "media"]},
                                         "kid": {"ok": True, "roles": ["media"]}, "dell": {"ok": True, "roles": []}})
    monkeypatch.setattr(player, "_cache", {})
    c = TestClient(core.app)
    c.calls = calls
    return c


def test_the_players_are_both_kinds_and_a_computer_with_both_is_its_media_player(house):
    ps = {p["id"]: p for p in house.get("/api/player", headers=HOUSE).json()["players"]}
    assert {k: p["kind"] for k, p in ps.items()} == {"living-pc": "media", "bedroom": "player", "both": "media"}   # no WSL
    house.post("/api/player/living-pc/cmd", headers=HOUSE, json={"cmd": "pause"})
    assert house.calls[-1] == ("/v1/hosts/player", {"host": "192.0.2.61", "user": "tester", "kind": "media", "cmd": "pause"})
    house.post("/api/player/bedroom/cmd", headers=HOUSE, json={"cmd": "pause"})
    assert house.calls[-1] == ("/v1/hosts/player", {"host": "192.0.2.62", "user": "tester", "cmd": "pause"})   # as before


SOURCE = '''
NAME = "Proxied"

def info(id, translation=None):
    return {"title": "Film", "translations": [{"id": "a4", "name": "Dub"}], "qualities": ["480"]}

def stream(id, translation=None, season=None, episode=None, quality=None):
    return {"url": "https://cdn.example.com/480.m3u8", "headers": {"Referer": "https://site.example.com/"}, "proxy": True,
            "menu": {"voice": 1, "quality": "480", "voices": [{"title": "Dub", "qualities": ["480"],
                     "urls": {"480": "https://cdn.example.com/480.m3u8"}, "subs": []}]}}
'''


def test_a_film_that_needs_the_proxy_plays_on_a_media_player_with_its_menu_and_not_on_a_plain_one(house, monkeypatch, tmp_path):
    d = tmp_path / "sources"
    d.mkdir()
    (d / "proxied.py").write_text(SOURCE)
    src = sys.modules["yashome_plugins.player._sources"]
    monkeypatch.setattr(src, "USER_DIR", d)
    monkeypatch.setattr(src, "_user", {})
    monkeypatch.setattr(player, "WATCH", tmp_path / "watching.json")
    monkeypatch.setattr(player, "_watch", {"now": {}, "recent": []})
    body = {"source": "proxied", "id": "f1", "translation": "a4", "quality": "480", "title": "Film", "start": 90}
    r = house.post("/api/player/bedroom/watch", headers=HOUSE, json=body)
    assert r.status_code == 409 and "Media player" in r.json()["detail"]
    assert not any(c[0] == "/v1/hosts/player" and c[1].get("cmd") == "play" for c in house.calls)
    r = house.post("/api/player/living-pc/watch", headers=HOUSE, json=body)
    assert r.status_code == 200, r.text
    sent = house.calls[-1][1]
    assert sent["kind"] == "media" and sent["proxy"] is True and sent["start"] == 90
    assert sent["menu"]["title"] == "Film" and sent["menu"]["voices"][0]["urls"] == {"480": "https://cdn.example.com/480.m3u8"}


def test_the_media_player_brings_the_touchmouse_along_when_that_plug_in_is_on_and_it_is_not_there(house, monkeypatch):
    real = pcs._mod
    monkeypatch.setattr(pcs, "_mod", lambda name: object() if name == "touchmouse" else real(name))
    house.post("/api/computers/dell/roles/media", headers=HOUSE, json={"action": "install"})
    assert house.calls[-1][1]["role"] == "media" and house.calls[-1][1]["then"] is True
    pcs._status["dell"]["roles"] = ["touchmouse"]                               # there already: only the media player
    house.post("/api/computers/dell/roles/media", headers=HOUSE, json={"action": "install"})
    assert "then" not in house.calls[-1][1]
    house.post("/api/computers/living-pc/roles/media", headers=HOUSE, json={"action": "remove"})
    assert "then" not in house.calls[-1][1]                                     # removing leaves the touchmouse
    monkeypatch.setattr(pcs, "_mod", lambda name: None if name == "touchmouse" else real(name))
    pcs._status["dell"]["roles"] = []
    house.post("/api/computers/dell/roles/media", headers=HOUSE, json={"action": "install"})
    assert "then" not in house.calls[-1][1]                                     # its plug-in is off: nothing to install it from


def test_computers_installs_the_media_player_anywhere_but_in_a_wsl_and_lists_it(house):
    v = house.get("/api/computers", headers=HOUSE).json()
    assert v["roles"]["media"] == {"title": "Media player", "on": True}
    roles = {c["id"]: c["roles"]["media"] for c in v["computers"]}
    assert roles["living-pc"] == {"installed": True, "active": False, "many": True} and not roles["dell"]["installed"]
    r = house.post("/api/computers/dell/roles/media", headers=HOUSE, json={"action": "install"})
    assert r.status_code == 200
    assert house.calls[-1] == ("/v1/hosts/run", {"host": "192.0.2.10", "user": "tester", "role": "media", "action": "install",
                                                 "args": {"house": "http://192.0.2.10:8765"}, "then": True})    # + the touchmouse
    assert house.post("/api/computers/living-pc/roles/media", headers=HOUSE, json={"action": "use"}).status_code == 400
    assert house.post("/api/computers/kid/roles/media", headers=HOUSE, json={"action": "install"}).status_code == 409
    house.post("/api/computers/living-pc/roles/media", headers=HOUSE, json={"action": "remove"})
    assert house.calls[-1][1]["action"] == "remove" and house.calls[-1][1]["args"] == {}


def test_the_probe_the_hello_responder_and_the_page_know_the_media_player():
    assert "[ -f /opt/yashome-media/ctl.py ] && echo role=media" in (REPO / "helper/host_probe.sh").read_text()
    assert '"/opt/yashome-media/ctl.py"' in (REPO / "helper/roles/hello-install.sh").read_text()
    ui = (REPO / "plugins/tools/computers/ui.js").read_text()
    assert re.search(r"const SERVERS = \[[^\]]*'media'", ui) and re.search(r"const MANY = \[[^\]]*'media'", ui)
    assert "media" in pcs.MANY and pcs.ROLES["media"]["plugin"] == "media"
    for name in ("media-install.sh", "media-remove.sh"):
        text = (REPO / "helper/roles" / name).read_text()
        assert "/opt/yashome-media" in text and "SUDO_USER" in text


FILMS = '''
NAME = "Films"
CALLS = []

def match(url):
    return url if url.startswith("https://films.example.com/") else None

def info(id, translation=None):
    return {"title": "Film " + id.rsplit("/", 1)[-1], "translations": [{"id": "t1", "name": "Dub (studio)"},
            {"id": "t2", "name": "Yarotsky Mikhail"}], "qualities": ["720", "480"]}

def stream(id, translation=None, season=None, episode=None, quality=None):
    CALLS.append((id, translation, quality))
    u = "https://cdn.example.com/%s/%s.m3u8" % (translation, quality or "480")
    return {"url": u, "headers": {"Referer": "https://films.example.com/"}, "proxy": True,
            "subs": [{"url": "https://films.example.com/s.vtt"}],
            "duration": 6575, "menu": {"voice": 1, "quality": quality or "480", "voices": [{"title": "Dub", "urls": {"480": u},
                     "subs": [{"title": "English", "lang": "eng", "url": "https://films.example.com/e.vtt"}]}]}}
'''


@pytest.fixture
def handler(house, monkeypatch, tmp_path):
    d = tmp_path / "sources"
    d.mkdir()
    (d / "films.py").write_text(FILMS)
    src = me.sources_mod()
    monkeypatch.setattr(src, "USER_DIR", d)
    monkeypatch.setattr(src, "_user", {})
    monkeypatch.setattr(me, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(me, "_st", {"recent": [], "prefs": {}, "now": {}})
    status = {"idle": False, "pos": 600.0, "duration": 5400.0}
    real = core._helper

    def helper(method, path, body=None, timeout=15):
        if path == "/v1/hosts/player" and body.get("cmd") == "status":
            house.calls.append((path, body))
            return {"ok": True, "state": dict(status)}
        return real(method, path, body, timeout)
    monkeypatch.setattr(core, "_helper", helper)
    house.status = status
    return house


def calls_of(n):
    return sys.modules["yashome_player_source_films"].CALLS[-n:]


def test_open_takes_a_link_apart_here_and_sends_the_screen_a_ready_play(handler):
    url = "https://films.example.com/f/1"
    r = handler.post("/api/media/open", headers=HOUSE, json={"url": url})
    assert r.status_code == 400 and "living-pc" in r.json()["detail"] and "both" in r.json()["detail"]   # two screens, no WSL
    assert handler.post("/api/media/open", headers=HOUSE, json={"url": url, "screen": "bedroom"}).status_code == 404  # a plain player
    r = handler.post("/api/media/open", headers=HOUSE, json={"url": url, "screen": "Living-PC"})
    assert r.status_code == 200, r.text
    assert (r.json()["screen"], r.json()["translation_name"], r.json()["quality"]) == ("living-pc", "Dub (studio)", "480")   # the source's pick
    path, sent = handler.calls[-1]
    assert path == "/v1/hosts/player" and sent["kind"] == "media" and sent["cmd"] == "play" and sent["proxy"] is True
    assert sent["url"] == "https://cdn.example.com/t1/480.m3u8" and sent["headers"] == {"Referer": "https://films.example.com/"}
    assert sent["subs"] == ["https://films.example.com/s.vtt"] and sent["menu"]["title"] == "Film 1" and "start" not in sent
    assert json.loads(me.STATE.read_text())["now"]["living-pc"]["id"] == url
    r = handler.post("/api/media/open", headers=HOUSE, json={"url": "https://nowhere.example.net/x", "screen": "living-pc"})
    assert r.status_code in (404, 503)
    assert handler.post("/api/media/open", headers=HOUSE, json={"url": "ftp://x", "screen": "living-pc"}).status_code == 400


def test_the_voice_picked_is_kept_by_name_for_the_next_film_and_a_film_seen_before_goes_on(handler):
    handler.post("/api/media/open", headers=HOUSE, json={"url": "https://films.example.com/f/1", "screen": "living-pc",
                                                         "translation": "yaro", "quality": "720"})
    assert calls_of(1) == [("https://films.example.com/f/1", "t2", "720")]
    assert me._st["prefs"]["films"] == {"translation_name": "Yarotsky Mikhail", "quality": "720"}
    me._poll_once()                                                   # the screen plays at 600 s: the place for Continue
    assert me._st["recent"][0]["pos"] == 600.0 and me._st["now"]["living-pc"]["playing"] is True
    r = handler.post("/api/media/open", headers=HOUSE, json={"url": "https://films.example.com/f/2", "screen": "living-pc"}).json()
    assert calls_of(1) == [("https://films.example.com/f/2", "t2", "720")] and r["translation_name"] == "Yarotsky Mikhail"
    r = handler.post("/api/media/open", headers=HOUSE, json={"url": "https://films.example.com/f/1", "screen": "living-pc"}).json()
    assert r["start"] == 600.0 and handler.calls[-1][1]["start"] == 600.0 and calls_of(1)[0][1:] == ("t2", "720")
    me._poll_once()
    handler.status.update(idle=True)                                  # it ended: the screen is free again
    me._poll_once()
    assert "living-pc" not in me._st["now"]
    handler.post("/api/media/open", headers=HOUSE, json={"url": "https://films.example.com/f/2", "screen": "living-pc"})
    me._poll_once()                                                   # idle at once: waits a while for the start
    assert "living-pc" in me._st["now"]
    me._st["now"]["living-pc"]["sent"] -= me.SETTLE_S + 1
    me._poll_once()                                                   # never started: free again
    assert "living-pc" not in me._st["now"]


def test_pause_and_stop_on_a_screen_and_one_screen_needs_no_name(handler, monkeypatch):
    handler.post("/api/media/open", headers=HOUSE, json={"url": "https://films.example.com/f/1", "screen": "both"})
    assert handler.post("/api/media/both/cmd", headers=HOUSE, json={"cmd": "pause"}).status_code == 200
    assert handler.calls[-1][1]["cmd"] == "pause" and handler.calls[-1][1]["kind"] == "media"
    assert handler.post("/api/media/both/cmd", headers=HOUSE, json={"cmd": "seek"}).status_code == 400
    handler.post("/api/media/both/cmd", headers=HOUSE, json={"cmd": "stop"})
    assert "both" not in me._st["now"]
    v = handler.get("/api/media", headers=HOUSE).json()
    assert [s["id"] for s in v["screens"]] == ["living-pc", "both"] and v["recent"][0]["id"] == "https://films.example.com/f/1"
    assert [s["host"] for s in v["screens"]] == ["192.0.2.61", "192.0.2.64"]           # the app finds that computer's touchmouse
    monkeypatch.setitem(pcs._status["both"], "roles", ["player"])
    r = handler.post("/api/media/open", headers=HOUSE, json={"url": "https://films.example.com/f/3"})
    assert r.status_code == 200 and r.json()["screen"] == "living-pc"


def test_the_handler_loads_the_sources_itself_when_the_plug_in_player_is_off(monkeypatch):
    monkeypatch.delitem(core.PROVIDED, "player")                                       # core.use("player") is None
    monkeypatch.delitem(sys.modules, "yashome_media_sources", raising=False)
    m = me.sources_mod()
    assert m.__name__ == "yashome_media_sources" and callable(m.sources) and "link" in m.sources()
    ui = (REPO / "plugins/tools/media/ui.js").read_text()
    assert "/api/media/open" in ui and "modalSections" in ui and "header:" not in ui      # in a TV's window, not the header


def test_the_list_carries_each_screens_state_and_the_quality_the_source_picked(handler):
    handler.post("/api/media/open", headers=HOUSE, json={"url": "https://films.example.com/f/1", "screen": "living-pc"})
    assert me._st["recent"][0]["quality"] == "480"                      # none asked: the source's own pick (its menu)
    me._cache.clear()
    v = handler.get("/api/media", headers=HOUSE).json()
    s = {x["id"]: x for x in v["screens"]}
    assert s["living-pc"]["state"]["pos"] == 600.0 and s["living-pc"]["error"] is None and s["living-pc"]["now"]["quality"] == "480"
    n = len(handler.calls)
    handler.get("/api/media", headers=HOUSE)
    assert len(handler.calls) == n                                       # asked again only after STATE_TTL


def test_seek_volume_and_mute_reach_the_screen_with_only_their_fields(handler):
    for body, sent in (({"cmd": "seek", "by": -30}, {"cmd": "seek", "by": -30.0}), ({"cmd": "seek", "to": 600}, {"cmd": "seek", "to": 600.0}),
                       ({"cmd": "volume", "by": 5, "to": 9}, {"cmd": "volume", "by": 5.0}), ({"cmd": "mute"}, {"cmd": "mute"}),
                       ({"cmd": "pause", "on": False}, {"cmd": "pause", "on": False})):
        r = handler.post("/api/media/living-pc/cmd", headers=HOUSE, json=body)
        assert r.status_code == 200, (body, r.text)
        assert handler.calls[-1][1] == {"host": "192.0.2.61", "user": "tester", "kind": "media", **sent}
    for bad in ({"cmd": "seek"}, {"cmd": "volume"}, {"cmd": "seek", "to": -1}, {"cmd": "volume", "level": 500}, {"cmd": "rm"}):
        assert handler.post("/api/media/living-pc/cmd", headers=HOUSE, json=bad).status_code in (400, 422), bad


def test_the_menus_words_are_its_own_list_not_the_dashboards():
    d = json.loads((REPO / "plugins/tools/media/i18n.json").read_text())["ru"]
    assert not {"Voice", "Off", "off", "Resume", "Close", "Player", "Play"} & set(d)     # another plug-in's "Voice" stays its own
    assert me.labels("ru")["voice"] != "Voice" and me.labels("ru")["resume"] != "Resume"
    ui = (REPO / "plugins/tools/player/ui.js").read_text()
    assert "!mediaOwns(p)" in ui and "i18n('waiting')" not in ui                          # one section per screen


def test_a_film_moves_to_another_screen_from_its_place_with_its_picks(handler):
    url = "https://films.example.com/f/9"
    handler.post("/api/media/open", headers=HOUSE, json={"url": url, "screen": "living-pc", "translation": "yaro", "quality": "720"})
    assert handler.post("/api/media/living-pc/move", headers=HOUSE, json={"to": "living-pc"}).status_code == 400
    assert handler.post("/api/media/living-pc/move", headers=HOUSE, json={"to": "nope"}).status_code == 404
    assert handler.post("/api/media/both/move", headers=HOUSE, json={"to": "living-pc"}).status_code == 409   # nothing sent there
    n = len(handler.calls)
    r = handler.post("/api/media/living-pc/move", headers=HOUSE, json={"to": "both"})
    assert r.status_code == 200, r.text
    sent = [c[1] for c in handler.calls[n:] if c[0] == "/v1/hosts/player"]
    play = next(c for c in sent if c["cmd"] == "play")
    assert play["host"] == "192.0.2.64" and play["start"] == 600.0                # the place the first screen was at
    assert calls_of(1) == [(url, "t2", "720")] and r.json()["translation_name"] == "Yarotsky Mikhail"
    assert sent[-1] == {"host": "192.0.2.61", "user": "tester", "kind": "media", "cmd": "stop"}   # then the first one stops
    assert set(me._st["now"]) == {"both"} and r.json()["from"] == "living-pc"
    ui = (REPO / "plugins/tools/media/ui.js").read_text()
    assert "/move`" in ui and "data-move-to" in ui



def test_films_watch_on_a_media_player_goes_through_the_media_plug_in_with_the_subtitles_picked(handler, monkeypatch, tmp_path):
    monkeypatch.setattr(player, "WATCH", tmp_path / "watching.json")
    monkeypatch.setattr(player, "_watch", {"now": {}, "recent": []})
    r = handler.post("/api/player/living-pc/watch", headers=HOUSE, json={"source": "films", "id": "https://films.example.com/f/5",
                                                                           "translation": "t2", "quality": "720", "title": "Film 5", "sub": "eng"})
    assert r.status_code == 200, r.text
    sent = handler.calls[-1][1]
    assert sent["kind"] == "media" and sent["menu"]["sub"] == "English" and sent["proxy"] is True
    assert me._st["now"]["living-pc"]["id"] == "https://films.example.com/f/5" and me._st["now"]["living-pc"]["sub"] == "eng"
    assert player._watch["recent"][0]["id"] == "https://films.example.com/f/5"          # Films' Continue too
    r = handler.post("/api/media/living-pc/move", headers=HOUSE, json={"to": "both"})    # so it moves like any film of media
    assert r.status_code == 200 and handler.calls[-2][1]["menu"]["sub"] == "English"


def test_the_subtitles_picked_reach_the_menu_script(media_ctl):
    m = Mpv()
    media_ctl.run({"cmd": "play", "url": "https://cdn.example.com/a.m3u8", "menu": {"sub": "English", "voices": [
        {"title": "Dub", "urls": {"480": "https://cdn.example.com/a.m3u8"}}]}}, m)
    assert json.loads(next(c for c in m.log if c[0] == "script-message")[2])["sub"] == "English"
    lua = (HOST / "media-menu.lua").read_text()
    assert "sub = type(d.sub) == \"string\"" in lua



def test_the_proxy_keeps_its_cache_within_a_size_and_closes_a_session_that_failed(monkeypatch):
    monkeypatch.setattr(proxy, "CACHE_BYTES", 5)
    up = proxy.Upstream(sessions=1)
    monkeypatch.setattr(up, "_get", lambda url, h: (200, "video/mp2t", b"abc", url))
    p = proxy.Proxy(up)
    for i in range(4):
        p.get(f"/p/e30/https/a.example.com/seg-{i}.ts")
    assert p.size <= 5 and len(p.cache) == 1                          # the oldest go first
    closed = []

    class S:
        def get(self, *a, **k):
            raise OSError("reset")

        def close(self):
            closed.append(1)
    up2 = proxy.Upstream(sessions=1)
    monkeypatch.setattr(proxy, "_new_session", lambda: ("cffi", S()))
    with pytest.raises(OSError):
        up2._get("https://a.example.com/x", {})
    assert closed == [1] and up2.pool.get() is None                   # closed, not left behind; a new one next time
    assert "MemoryMax=" in (HOST / "yashome-media-proxy.service").read_text()


def test_the_media_players_buffer_reads_far_ahead_and_the_source_length_shows_at_once(media_ctl, handler):
    m = Mpv()
    media_ctl.run({"cmd": "play", "url": "https://cdn.example.com/a.m3u8"}, m)
    assert ["set_property", "demuxer-readahead-secs", 600] in m.log and ["set_property", "demuxer-max-bytes", "1500MiB"] in m.log and ["set_property", "cache-pause-wait", 5] in m.log
    plain = load(REPO / "plugins/tools/player/host/ctl.py", "plain_ctl3")
    m2 = Mpv()
    plain.run({"cmd": "play", "url": "https://cdn.example.com/a.m3u8"}, m2)
    assert not any(c[:2] == ["set_property", "demuxer-readahead-secs"] for c in m2.log)
    r = handler.post("/api/media/open", headers=HOUSE, json={"url": "https://films.example.com/f/7", "screen": "living-pc"})
    assert r.json()["duration"] == 6575.0 and me._st["now"]["living-pc"]["duration"] == 6575.0
    assert "_duration" not in handler.calls[-1][1]                    # the player never gets it


def test_the_cards_pick_another_voice_or_quality_through_the_films_menu(media_ctl, handler):
    m = Mpv()
    m.props.update({"idle-active": False, "user-data/media-film": {"voice": 2, "quality": "480", "voices": ["Dub", "Yarotsky"],
                                                                     "qualities": ["720", "480"]}})
    st = media_ctl.run({"cmd": "pick", "voice": 1}, m)
    assert m.log[-1][:2] == ["get_property", "pause"] or any(c[:2] == ["script-message", "media-pick"] for c in m.log)
    assert ["script-message", "media-pick", "1", ""] in m.log
    assert st["film"] == {"voice": 2, "quality": "480", "voices": ["Dub", "Yarotsky"], "qualities": ["720", "480"]}
    media_ctl.run({"cmd": "pick", "quality": "720"}, m)
    assert ["script-message", "media-pick", "0", "720"] in m.log
    for bad in ({"voice": 99}, {"quality": "a b"}):
        with pytest.raises(media_ctl.Error):
            media_ctl.run({"cmd": "pick", **bad}, Mpv())
    plain = load(REPO / "plugins/tools/player/host/ctl.py", "plain_ctl4")
    with pytest.raises(plain.Error, match="Media player"):
        plain.run({"cmd": "pick", "voice": 1}, Mpv())
    r = handler.post("/api/media/living-pc/cmd", headers=HOUSE, json={"cmd": "pick", "quality": "720"})
    assert r.status_code == 200 and handler.calls[-1][1] == {"host": "192.0.2.61", "user": "tester", "kind": "media", "cmd": "pick",
                                                             "quality": "720"}
    assert handler.post("/api/media/living-pc/cmd", headers=HOUSE, json={"cmd": "pick"}).status_code == 400
    lua = (HOST / "media-menu.lua").read_text()
    assert 'register_script_message("media-pick"' in lua and '"user-data/media-film"' in lua


SERIES = '''
NAME = "Series"
CALLS = []

def match(url):
    return url if url.startswith("https://series.example.com/") else None

def info(id, translation=None):
    return {"title": "Show", "kind": "series", "translations": [{"id": "LostFilm", "name": "LostFilm"}], "qualities": ["720"],
            "seasons": [{"n": 1, "episodes": [{"n": 1}, {"n": 2}]}, {"n": 2, "episodes": [{"n": 1}]}]}

def stream(id, translation=None, season=None, episode=None, quality=None):
    CALLS.append((season, episode, translation))
    u = "https://cdn.example.com/s%se%s.m3u8" % (season, episode)
    return {"url": u, "proxy": True, "duration": 2700, "season": season, "episode": episode,
            "menu": {"voice": 1, "quality": "720", "voices": [{"title": "LostFilm", "urls": {"720": u}}]}}
'''


@pytest.fixture
def series(handler):
    d = me.sources_mod().USER_DIR
    (d / "series.py").write_text(SERIES)
    me.sources_mod()._user.clear()
    return handler


def eps_sent(c, n=1):
    return [(b["url"], b.get("menu", {}).get("series")) for p, b in c.calls if p == "/v1/hosts/player" and b.get("cmd") == "play"][-n:]


def test_a_series_steps_to_the_next_and_previous_episode_and_the_next_season_by_hand(series):
    """The cards (and the app) step a series on a Media player: next, prev, season; the TV's menu learns where it is."""
    r = series.post("/api/media/open", headers=HOUSE, json={"url": "https://series.example.com/show", "screen": "living-pc"})
    assert r.status_code == 200, r.text
    assert eps_sent(series) == [("https://cdn.example.com/s1e1.m3u8",
                                 {"season": 1, "episode": 1, "prev": False, "next": True, "season_next": True, "seasons": [[1, [1, 2]], [2, [1]]]})]
    assert series.post("/api/media/living-pc/episode", headers=HOUSE, json={"step": "prev"}).status_code == 409   # the first
    assert series.post("/api/media/living-pc/episode", headers=HOUSE, json={"step": "next"}).status_code == 200
    assert eps_sent(series)[0] == ("https://cdn.example.com/s1e2.m3u8",
                                   {"season": 1, "episode": 2, "prev": True, "next": True, "season_next": True, "seasons": [[1, [1, 2]], [2, [1]]]})
    assert sys.modules["yashome_player_source_series"].CALLS[-1] == (1, 2, "LostFilm")          # its translation kept
    r = series.post("/api/player/living-pc/next", headers=HOUSE, json={"step": "season"})       # Films' card: the same
    assert r.status_code == 200, r.text
    assert eps_sent(series)[0][0] == "https://cdn.example.com/s2e1.m3u8"
    assert (player._watch["now"]["living-pc"]["season"], player._watch["now"]["living-pc"]["episode"]) == (2, 1)
    r = series.post("/api/media/living-pc/episode", headers=HOUSE, json={"step": "next"})
    assert r.status_code == 409 and "last" in r.json()["detail"]
    assert series.post("/api/media/living-pc/episode", headers=HOUSE, json={"step": "back"}).status_code == 422
    assert series.post("/api/player/living-pc/next", headers=HOUSE, json={"step": "prev"}).status_code == 200
    assert eps_sent(series)[0][0] == "https://cdn.example.com/s1e2.m3u8"
    series.post("/api/media/open", headers=HOUSE, json={"url": "https://films.example.com/f/1", "screen": "living-pc"})
    r = series.post("/api/media/living-pc/episode", headers=HOUSE, json={"step": "next"})
    assert r.status_code == 409 and "no series" in r.json()["detail"]                           # a film
    assert eps_sent(series)[0][1] is None                                                        # its menu: no episode items



def test_any_episode_of_a_series_is_picked_by_its_season_and_number(series):
    """The TV's menu lists the seasons and their episodes; a card or the menu picks one (the house checks the series has it)."""
    import asyncio
    series.post("/api/media/open", headers=HOUSE, json={"url": "https://series.example.com/show", "screen": "living-pc"})
    pick = lambda **b: series.post("/api/media/living-pc/episode", headers=HOUSE, json={"step": "pick", **b})   # noqa: E731
    r = pick(season=2, episode=1)
    assert r.status_code == 200, r.text
    assert eps_sent(series)[0] == ("https://cdn.example.com/s2e1.m3u8",
                                   {"season": 2, "episode": 1, "prev": True, "next": False, "season_next": False, "seasons": [[1, [1, 2]], [2, [1]]]})
    assert sys.modules["yashome_player_source_series"].CALLS[-1] == (2, 1, "LostFilm")         # its translation kept
    r = pick(season=1, episode=7)
    assert r.status_code == 409 and "no such episode" in r.json()["detail"]                    # not in the series
    assert pick(season=1).status_code == 400 and pick(season=1, episode=-1).status_code == 422
    series.status.update(idle=False, pos=100.0, duration=2700.0, ask={"n": 6, "ask": "pick", "season": 1, "episode": 2})
    todo = me._poll_once()
    assert [(sid, step, f["pick"]) for sid, step, f in todo] == [("living-pc", "pick", [1, 2])]  # asked on the TV's menu
    asyncio.run(me.episode_step(todo[0][0], "pick", todo[0][2], tuple(todo[0][2]["pick"])))
    assert eps_sent(series)[0][0] == "https://cdn.example.com/s1e2.m3u8"
    series.status.update(ask={"n": 7, "ask": "pick", "season": "1", "episode": 2})
    assert me._poll_once() == []                                                               # not whole numbers: nothing
    order = [(1, 1), (1, 2), (2, 1)]
    assert me.step_of(order, (1, 1), "pick", (2, 1)) == (2, 1) and me.step_of(order, (1, 1), "pick", (3, 1)) is None
    r = series.post("/api/player/living-pc/next", headers=HOUSE, json={"step": "pick", "season": 2, "episode": 1})   # a Media player's card
    assert r.status_code == 200, r.text
    assert eps_sent(series)[0][0] == "https://cdn.example.com/s2e1.m3u8"
    assert series.get("/api/player/living-pc/episodes", headers=HOUSE).json()["seasons"] == [[1, [1, 2]], [2, [1]]]


def test_ctl_and_the_helper_carry_the_seasons_and_a_picked_episode(media_ctl):
    sr = {"season": 1, "episode": 2, "next": True, "seasons": [[1, [1, 2, "x", True, -1]], [2, [1]], ["3", [1]], [4, []], [5]]}
    assert media_ctl.series_of(sr)["seasons"] == [[1, [1, 2]], [2, [1]]]                       # whole numbers in range only
    assert "seasons" not in media_ctl.series_of({"season": 1, "episode": 2, "seasons": "1-3"})
    big = media_ctl.series_of({"season": 1, "episode": 1, "seasons": [[s, list(range(1, 700))] for s in range(150)]})["seasons"]
    assert len(big) == 100 and len(big[1][1]) == 500
    mpv = Mpv()
    mpv.props.update({"idle-active": False, "user-data/media-ask": {"n": 8, "ask": "pick", "season": 3, "episode": 4}})
    assert media_ctl.state(mpv)["ask"] == {"n": 8, "ask": "pick", "season": 3, "episode": 4}
    for bad in ({"season": 3}, {"season": 3, "episode": True}, {"season": 5000, "episode": 1}):
        mpv.props["user-data/media-ask"] = {"n": 9, "ask": "pick", **bad}
        assert "ask" not in media_ctl.state(mpv), bad
    hp = load(REPO / "helper/helper.py", "helper_seasons")
    got = hp.player_menu({"voices": [{"urls": {"720": "https://cdn.example.com/a.m3u8"}}], "series": sr})
    assert got["series"]["seasons"] == [[1, [1, 2, -1]], [2, [1]], [4, []]]                     # the helper keeps the shape, ctl.py the ranges
    lua = (HOST / "media-menu.lua").read_text()
    assert 'ask("pick", season, e)' in lua and "local function season_menu()" in lua and "local function episode_menu(" in lua
    assert "MAX_ROWS = 12" in lua and "menu.top" in lua                                         # a long episode list scrolls

def test_an_episode_asked_on_the_tvs_menu_or_seen_to_its_end_starts_the_next_by_itself(series):
    import asyncio
    series.post("/api/media/open", headers=HOUSE, json={"url": "https://series.example.com/show", "screen": "living-pc"})
    series.status.update(idle=False, pos=100.0, duration=2700.0, ask={"n": 3, "ask": "next"})
    assert [(sid, step) for sid, step, f in me._poll_once()] == [("living-pc", "next")]          # asked on the TV
    assert me._poll_once() == []                                                                  # once
    series.status.update(pos=2600.0)
    me._poll_once()
    series.status.clear()
    series.status.update(idle=True)                                                               # mpv idles at the end
    todo = me._poll_once()
    assert [(sid, step, f["episode"]) for sid, step, f in todo] == [("living-pc", "next", 1)]
    out = asyncio.run(me.episode_step(*todo[0]))
    assert out["title"].endswith("S1E2") and eps_sent(series)[0][0] == "https://cdn.example.com/s1e2.m3u8"
    me._st["now"]["living-pc"].update(playing=True, pos=300.0, duration=2700.0)                  # stopped early: no next
    assert me._poll_once() == [] and "living-pc" not in me._st["now"]


def test_the_next_episode_is_made_ready_before_this_one_ends_and_starts_from_it(series, monkeypatch):
    """PREFETCH_S before an episode's end the house asks the source for the next one and has the screen's proxy load its
    start (ctl.py warm); when this one ends (or the next is asked) the play made ready goes at once, the source not asked
    again. Too old, or another episode asked: asked as before."""
    import asyncio
    monkeypatch.setattr(me, "_ready", {})
    series.post("/api/media/open", headers=HOUSE, json={"url": "https://series.example.com/show", "screen": "living-pc"})
    calls = sys.modules["yashome_player_source_series"].CALLS
    series.status.update(idle=False, pos=1000.0, duration=2700.0)
    assert me._poll_once() == []                                                                  # far from the end
    series.status.update(pos=2700.0 - me.PREFETCH_S + 10)
    todo = me._poll_once()
    assert [(sid, step, f["episode"]) for sid, step, f in todo] == [("living-pc", "prefetch", 1)]
    assert me._poll_once() == []                                                                  # once an episode
    asked = len(calls)
    assert asyncio.run(me.prefetch(todo[0][0], todo[0][2])) == "S1E2 ready, its start loaded"
    assert calls[asked:] == [(1, 2, "LostFilm")]
    warm = [b for p, b in series.calls if p == "/v1/hosts/player" and b.get("cmd") == "warm"]
    assert warm == [{"host": "192.0.2.61", "user": "tester", "kind": "media", "cmd": "warm",
                     "url": "https://cdn.example.com/s1e2.m3u8", "headers": {}}]
    series.status.update(pos=2650.0)
    me._poll_once()
    series.status.clear()
    series.status.update(idle=True)
    nxt = me._poll_once()
    assert [(sid, step) for sid, step, f in nxt] == [("living-pc", "next")]
    asked = len(calls)
    out = asyncio.run(me.episode_step(*nxt[0]))
    assert out["title"].endswith("S1E2") and eps_sent(series)[0][0] == "https://cdn.example.com/s1e2.m3u8"
    assert calls[asked:] == [] and me._ready == {}                                               # the ready one, used up
    assert eps_sent(series)[0][1]["episode"] == 2                                                # its menu: where it is
    # made ready but too old, or another episode asked: the source is asked as before
    asyncio.run(me.prefetch("living-pc", dict(me._st["now"]["living-pc"])))                     # S2E1 ready
    me._ready["living-pc"]["at"] -= me.PREFETCH_TTL_S + 1
    asked = len(calls)
    asyncio.run(me.episode_step("living-pc", "next"))
    assert calls[asked:] == [(2, 1, "LostFilm")]
    asyncio.run(me.prefetch("living-pc", dict(me._st["now"]["living-pc"], season=1, episode=1)))   # S1E2 ready
    asked = len(calls)
    asyncio.run(me.episode_step("living-pc", "pick", None, (1, 1)))
    assert calls[asked:] == [(1, 1, "LostFilm")] and me._ready == {}
    assert asyncio.run(me.prefetch("living-pc", dict(me._st["now"]["living-pc"], season=2, episode=1))) == ""   # the last


def test_ctl_warms_the_proxy_with_a_streams_best_variant_and_first_segment(media_ctl, monkeypatch):
    got = []
    pages = {"master.m3u8": b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=800000\nlow/v.m3u8\n#EXT-X-STREAM-INF:BANDWIDTH=2000000\nhigh/v.m3u8\n",
             "high/v.m3u8": b"#EXTM3U\n#EXTINF:6,\nseg-1.ts\n#EXTINF:6,\nseg-2.ts\n", "high/seg-1.ts": b"x" * 5000}

    class R(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def urlopen(u, timeout=None):
        got.append(u)
        assert u.startswith("http://127.0.0.1:8767/p/") and timeout <= media_ctl.WARM_S
        return R(pages[next(k for k in pages if u.endswith(k))])
    monkeypatch.setattr(media_ctl.urllib.request, "urlopen", urlopen)
    m = Mpv()
    st = media_ctl.run({"cmd": "warm", "url": "https://cdn.example.com/f/master.m3u8", "headers": {"Referer": "https://site.example.com/"}}, m)
    assert st["warm"] == 5000 and st["idle"] is True and not any(c[0] in ("loadfile", "set_property") for c in m.log)   # nothing shown
    assert [u.rsplit("/", 2)[-2:] for u in got] == [["f", "master.m3u8"], ["high", "v.m3u8"], ["high", "seg-1.ts"]]
    pages["master.m3u8"] = b"<html>no</html>"
    assert media_ctl.run({"cmd": "warm", "url": "https://cdn.example.com/f/master.m3u8"}, Mpv())["warm"] == 0
    monkeypatch.setattr(media_ctl.urllib.request, "urlopen", lambda u, timeout=None: (_ for _ in ()).throw(OSError("refused")))
    assert media_ctl.run({"cmd": "warm", "url": "https://cdn.example.com/f/master.m3u8"}, Mpv())["warm"] == 0   # the proxy away
    for bad in ({"url": "file:///etc/passwd"}, {"url": "https://a.example.com/", "headers": {"a b": "c"}}):
        with pytest.raises(media_ctl.Error):
            media_ctl.run({"cmd": "warm", **bad}, Mpv())
    plain = load(REPO / "plugins/tools/player/host/ctl.py", "plain_ctl_warm")
    with pytest.raises(plain.Error, match="proxy"):
        plain.run({"cmd": "warm", "url": "https://cdn.example.com/a.m3u8"}, Mpv())
    hp = load(REPO / "helper/helper.py", "helper_warm")
    assert hp.player_cmd({"cmd": "warm", "url": "https://cdn.example.com/a.m3u8", "headers": {"Referer": "x"}, "menu": {}}) == {
        "cmd": "warm", "url": "https://cdn.example.com/a.m3u8", "headers": {"Referer": "x"}}


def test_the_menu_shows_the_osc_on_a_move_without_resetting_it_on_every_move():
    """mpv's osc-visibility hides the OSC and turns its buttons off on every call, the same mode too (mpv 0.37): sent on
    each pointer move it flickered and took no click. The menu sends a change only (checked in Lua by hand: 50 moves ->
    one "auto"; the test house has no Lua)."""
    lua = (HOST / "media-menu.lua").read_text()
    body = lua[lua.index("local function osc(mode)"):lua.index('mp.register_event("file-loaded", function() osc_on = nil')]
    assert 'if osc_on == (mode == "auto") then return end' in body.split("\n", 2)[1]       # before the message goes
    assert body.index("osc_on = (mode == \"auto\")") < body.index('"osc-visibility"')
    assert 'osc_timer = mp.add_timeout(OSC_HIDE_S, function() osc("never") end)' in body


def test_ctl_and_the_helper_carry_a_series_place_and_the_menus_ask(media_ctl):
    m = media_ctl.check_menu({"voices": [{"urls": {"720": "https://cdn.example.com/a.m3u8"}}],
                              "series": {"season": 2, "episode": 5, "prev": True, "next": 1, "x": "y"}}, {}, None)
    assert m["series"] == {"season": 2, "episode": 5, "prev": True, "next": False, "season_next": False}
    assert "series" not in media_ctl.check_menu({"voices": [{"urls": {"720": "https://cdn.example.com/a.m3u8"}}],
                                                 "series": {"season": "2", "episode": 5}}, {}, None)
    mpv = Mpv()
    mpv.props.update({"idle-active": False, "user-data/media-ask": {"n": 4, "ask": "season"}})
    assert media_ctl.state(mpv)["ask"] == {"n": 4, "ask": "season"}
    mpv.props["user-data/media-ask"] = {"n": 5, "ask": "rm -rf"}
    assert "ask" not in media_ctl.state(mpv)
    hp = load(REPO / "helper/helper.py", "helper_series")
    got = hp.player_menu({"voices": [{"urls": {"720": "https://cdn.example.com/a.m3u8"}}], "series": {"season": 1, "episode": 2, "next": True}})
    assert got["series"] == {"season": 1, "episode": 2, "prev": False, "next": True, "season_next": False}
    lua = (HOST / "media-menu.lua").read_text()
    assert 'mp.set_property_native("user-data/media-ask", {n = ask_n, ask = kind, season = s, episode = e})' in lua
    assert all(f'ask("{k}"' in lua for k in media_ctl.ASKS) and set(media_ctl.ASKS) == set(me.STEPS)


def test_the_proxy_counts_what_the_site_gave_in_the_last_minute(monkeypatch):
    monkeypatch.setattr(proxy.time, "sleep", lambda s: None)
    playlist = "#EXTM3U\n" + "".join(f"#EXTINF:6,\nseg-{i}.ts\n" for i in range(1, 4))
    bodies = {"m/v.m3u8": playlist.encode(), **{f"m/seg-{i}.ts": b"x" * 600 for i in range(1, 4)}}
    up = proxy.Upstream()
    fake = Up(bodies)
    monkeypatch.setattr(up, "_get", fake._get)
    p = proxy.Proxy(up)
    h = proxy.encode_headers({})
    assert p.stats() == {"rate": 0, "need": None, "host": "", "ok": 0, "fails": 0, "hosts": []}
    body = p.get(f"/p/{h}/https/host.example.com/m/v.m3u8", ahead=False)[2].decode()
    p.get(body.splitlines()[2], ahead=False)
    st = p.stats()
    assert st["need"] == 100 and st["ok"] == 2 and st["fails"] == 1      # 600 bytes a 6 s segment; one retry
    assert st["rate"] > 0 and st["host"] == "edge.example.com" and st["hosts"] == ["edge.example.com", "host.example.com"]
    up.got.appendleft((proxy.time.time() - 120, 10 ** 9, "old.example.com"))      # older than the minute: not counted
    assert p.stats()["rate"] < 10 ** 6


def test_ctl_says_what_the_proxy_saw_while_waiting_and_shows_a_note(media_ctl, monkeypatch):
    class R:
        def __init__(self, b):
            self.b = b

        def read(self, n):
            return self.b

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    asked = []
    monkeypatch.setattr(media_ctl.urllib.request, "urlopen",
                        lambda u, timeout: asked.append(u) or R(b'{"rate": 7000, "need": 300000, "host": "nova", "ok": 1, "fails": 9, "hosts": ["nova"], "x": 1}'))
    mpv = Mpv()
    mpv.props.update({"idle-active": False, "time-pos": 2.6, "paused-for-cache": False})
    assert "net" not in media_ctl.state(mpv) and not asked                       # playing on: the proxy is not asked
    mpv.props["paused-for-cache"] = True
    assert media_ctl.state(mpv)["net"] == {"rate": 7000, "need": 300000, "host": "nova", "ok": 1, "fails": 9, "hosts": ["nova"]}
    assert asked == ["http://127.0.0.1:8767/stats"]
    media_ctl.run({"cmd": "note", "text": "The server is slow.\nLooking...", "secs": 7}, mpv)
    assert mpv.log[-1] == ["show-text", "The server is slow.\nLooking...", 7000]
    for bad in ("", "x" * 401, "a\x1bb"):
        with pytest.raises(media_ctl.Error):
            media_ctl.run({"cmd": "note", "text": bad}, mpv)
    hp = load(REPO / "helper/helper.py", "helper_note")
    assert hp.player_cmd({"cmd": "note", "text": "slow\nlooking", "secs": 8, "url": "x"}) == {"cmd": "note", "text": "slow\nlooking", "secs": 8}
    with pytest.raises(hp.HttpError):
        hp.player_cmd({"cmd": "note", "text": "a\x07b"})


OTHER = '''NAME = "Other films"


def search(query):
    return [{"id": "https://other.example.com/9", "title": "Film 12"}, {"id": "https://other.example.com/1", "title": "Film  1"}]


def info(id, translation=None):
    return {"title": "Film 1", "translations": [{"id": "o1", "name": "Original"}, {"id": "o2", "name": "Dub (studio)"}],
            "qualities": ["480"]}


def stream(id, translation=None, season=None, episode=None, quality=None):
    return {"url": "https://cdn.other.example.com/%s.m3u8" % translation, "proxy": True,
            "menu": {"voice": 1, "quality": "480", "voices": [{"title": "Dub", "urls": {"480": "https://cdn.other.example.com/x.m3u8"}}]}}
'''


def sent(c, cmd):
    return [b for p, b in c.calls if p == "/v1/hosts/player" and b.get("cmd") == cmd]


def test_a_film_that_waits_for_its_site_says_why_tries_a_lower_quality_then_another_site(handler):
    import asyncio
    handler.post("/api/media/open", headers=HOUSE, json={"url": "https://films.example.com/f/1", "screen": "living-pc"})
    handler.status.update(idle=False, pos=2.6, duration=5400.0, buffering=True,
                          film={"quality": "720", "qualities": ["480", "720"], "voices": ["Dub"]},
                          net={"rate": 7 * 1024, "need": 300 * 1024, "host": "nova.example.com", "ok": 2, "fails": 30,
                               "hosts": ["consul.example.com", "nova.example.com"]})
    assert me._poll_once() == [] and me._st["now"]["living-pc"]["stall"]["pos"] == 2.6     # a wait starts: not yet a problem
    me._st["now"]["living-pc"]["stall"]["at"] = 0                                          # STALL_S later
    todo = me._poll_once()
    assert [(sid, step) for sid, step, f in todo] == [("living-pc", "fix")]
    asyncio.run(me.fix_stall(*[todo[0][0], todo[0][2]]))
    p = me._st["now"]["living-pc"]["problem"]
    assert p["why"] == "The film's server nova.example.com gives 7 KB/s, the film needs 300 KB/s (2 servers tried)"
    assert p["doing"] == "Trying a lower quality: 480p"
    assert sent(handler, "pick")[-1]["quality"] == "480" and me._st["now"]["living-pc"]["quality"] == "480"
    assert sent(handler, "note")[-1]["text"] == p["why"] + ".\n" + p["doing"]
    todo = me._poll_once()                                                   # still waiting: the line stays on the screen
    assert [step for sid, step, f in todo] == ["note"]
    me._st["now"]["living-pc"]["stall"]["at"] = 0                            # STEP_S later: no other site in the house
    todo = me._poll_once()
    asyncio.run(me.fix_stall(todo[-1][0], todo[-1][2]))
    assert me._st["now"]["living-pc"]["problem"]["doing"] == "No other source of the house has it (1 asked). Try later or another link."
    handler.status.update(buffering=False, pos=40.0)                         # it plays again: the problem is gone
    me._poll_once()
    assert "problem" not in me._st["now"]["living-pc"] and "stall" not in me._st["now"]["living-pc"]


def test_the_same_film_on_another_site_goes_on_from_the_same_second_with_the_voice_kept(handler):
    import asyncio
    (me.sources_mod().USER_DIR / "other.py").write_text(OTHER)
    me.sources_mod()._user.clear()
    handler.post("/api/media/open", headers=HOUSE, json={"url": "https://films.example.com/f/1", "screen": "living-pc"})
    f = dict(me._st["now"]["living-pc"], pos=1234.0, _net={}, _film={"quality": "480", "qualities": ["480"]})
    asyncio.run(me.fix_stall("living-pc", f))
    play = sent(handler, "play")[-1]
    assert play["url"] == "https://cdn.other.example.com/o2.m3u8" and play["start"] == 1234.0    # Dub (studio) kept by name
    now = me._st["now"]["living-pc"]
    assert (now["source"], now["id"], now["translation_name"]) == ("other", "https://other.example.com/1", "Dub (studio)")
    assert sent(handler, "note")[-1]["text"] == "Found on Other films: going on from 20:34"
    assert me.why_text({}) == "The film does not load"
    assert me.why_text({"ok": 0, "fails": 5, "host": "nova:443", "hosts": ["nova"]}) == "The film's server nova does not answer"
