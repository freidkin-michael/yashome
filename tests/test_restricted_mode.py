"""Demo mode in the core: only routes RESTRICTED_ALLOW names run, "control" ones only for the guest in control,
a session counts as the house token, the house is English only. The demo plug-in's own sweep is in
tests/plugins/test_demo.py."""
import atexit
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

if "app" not in sys.modules:                 # alone: the core on a private copy of the fixtures, as test_pure does
    _FIX = tempfile.mkdtemp(prefix="yashome-test-")
    atexit.register(shutil.rmtree, _FIX, ignore_errors=True)
    shutil.copytree(os.path.join(os.path.dirname(__file__), "fixtures"), _FIX, dirs_exist_ok=True)
    os.environ["HOME_STACK_ROOT"] = _FIX
    os.environ.pop("HOUSE_ROOT", None)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import app  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402

HOUSE = "demo-test-house-token-0123456789"
ROLES = {"viewer-token-0123456789": "view", "control-token-0123456789": "control"}


def bearer(t):
    return {"authorization": "Bearer " + t}


class DemoMode(unittest.TestCase):
    def setUp(self):
        self.saved = (app.DASHBOARD_TOKEN, app.RESTRICTED, dict(app.RESTRICTED_ALLOW), list(app.RESTRICTED_ROLE), list(app.TOKEN_CHECKS),
                      list(app.RESTRICTED_CHECKS))
        app.DASHBOARD_TOKEN, app.RESTRICTED = HOUSE, True
        app.RESTRICTED_ALLOW.clear()
        app.RESTRICTED_ALLOW.update({("GET", "/api/devices"): "view", ("GET", "/api/health"): "view",
                               ("POST", "/api/resync"): "control", ("WS", "/ws"): "view", ("GET", "/i18n.js"): "view",
                               ("POST", "/api/rules/run"): "control", ("GET", "/api/plugins"): "view"})
        app.RESTRICTED_ROLE[:] = [lambda tok, m, p: ROLES.get(tok)]
        app.TOKEN_CHECKS[:] = [lambda tok, m, p: tok in ROLES]
        self.c = TestClient(app.app)

    def tearDown(self):
        app.DASHBOARD_TOKEN, app.RESTRICTED = self.saved[0], self.saved[1]
        app.RESTRICTED_ALLOW.clear()
        app.RESTRICTED_ALLOW.update(self.saved[2])
        app.RESTRICTED_ROLE[:], app.TOKEN_CHECKS[:], app.RESTRICTED_CHECKS[:] = self.saved[3], self.saved[4], self.saved[5]

    def test_a_route_the_list_does_not_name_is_refused_even_with_the_house_token(self):
        for method, path in (("GET", "/api/backups"), ("POST", "/api/signin/start"), ("POST", "/api/esphome/add"),
                             ("GET", "/api/helper/state"), ("GET", "/no-such-page"), ("OPTIONS", "/api/devices")):
            r = self.c.request(method, path, headers=bearer(HOUSE))
            self.assertEqual((r.status_code, r.json()["detail"]), (403, app.RESTRICTED_REFUSED), (method, path))

    def test_a_viewer_reads_but_does_not_control(self):
        self.assertEqual(self.c.get("/api/devices", headers=bearer("viewer-token-0123456789")).status_code, 200)
        r = self.c.post("/api/resync", headers=bearer("viewer-token-0123456789"))
        self.assertEqual(r.status_code, 403)
        self.assertIn("wait for your turn", r.json()["detail"])

    def test_the_guest_in_control_passes_the_gate(self):
        r = self.c.post("/api/resync", headers=bearer("control-token-0123456789"))
        self.assertNotEqual(r.status_code, 403)

    def test_no_session_is_401_on_a_listed_route_and_403_on_a_control_one(self):
        self.assertEqual(self.c.get("/api/devices").status_code, 401)
        self.assertEqual(self.c.get("/api/devices", headers=bearer("nobody-0123456789")).status_code, 401)
        self.assertEqual(self.c.post("/api/resync", headers=bearer(HOUSE)).status_code, 403)     # not even the house token
        self.assertEqual(self.c.post("/api/resync").status_code, 403)

    def test_a_big_body_is_refused_before_it_is_read(self):
        h = {**bearer("control-token-0123456789"), "content-type": "application/json"}
        r = self.c.post("/api/rules/run", headers=h, content=b'{"id": "' + b"x" * app.RESTRICTED_BODY_MAX + b'"}')
        self.assertEqual(r.status_code, 413)

    def test_demo_checks_judge_the_body_and_the_route_still_reads_it(self):
        seen = []
        app.RESTRICTED_CHECKS.append(lambda m, p, params, body: seen.append((m, p, body)) or ("no" if b"bad" in body else None))
        h = bearer("control-token-0123456789")
        r = self.c.post("/api/rules/run", headers=h, json={"id": "bad"})
        self.assertEqual((r.status_code, r.json()["detail"]), (400, "no"))
        r = self.c.post("/api/rules/run", headers=h, json={"id": "b|nope|x|y"})
        self.assertEqual(r.status_code, 404)                        # the route parsed the body the check read
        self.assertEqual(seen[-1][:2], ("POST", "/api/rules/run"))
        app.RESTRICTED_CHECKS[:] = [lambda m, p, params, body: 1 / 0]
        self.assertEqual(self.c.post("/api/rules/run", headers=h, json={"id": "b|nope|x|y"}).status_code, 400)

    def test_the_plugin_list_names_no_paths_or_errors(self):
        d = self.c.get("/api/plugins", headers=bearer("viewer-token-0123456789")).json()
        self.assertEqual((d["dirs"], d["off"]), ([], []))
        self.assertTrue(all(set(f) == {"id"} for f in d["failed"]))

    def test_the_guest_in_control_is_the_house_token_a_watcher_only_on_a_view_route(self):
        self.assertTrue(app.is_house_token(bearer("control-token-0123456789")))
        self.assertFalse(app.is_house_token(bearer("viewer-token-0123456789")))
        tok = app._RESTRICTED_NEED.set("view")
        try:
            self.assertTrue(app.is_house_token(bearer("viewer-token-0123456789")))
        finally:
            app._RESTRICTED_NEED.reset(tok)
        tok = app._RESTRICTED_NEED.set("control")
        try:
            self.assertFalse(app.is_house_token(bearer("viewer-token-0123456789")))
        finally:
            app._RESTRICTED_NEED.reset(tok)
        self.assertFalse(app.is_house_token(bearer("nobody-0123456789")))
        app.RESTRICTED = False
        self.assertFalse(app.is_house_token(bearer("viewer-token-0123456789")))
        self.assertIsNone(app.restricted_role(bearer("control-token-0123456789")))

    def test_a_broken_role_check_gives_no_role(self):
        app.RESTRICTED_ROLE[:] = [lambda tok, m, p: 1 / 0]
        self.assertIsNone(app.restricted_role(bearer("control-token-0123456789")))

    def test_websockets_go_through_the_gate(self):
        with self.c.websocket_connect("/ws?token=viewer-token-0123456789") as ws:
            self.assertIsInstance(ws.receive_text(), str)
        del app.RESTRICTED_ALLOW[("WS", "/ws")]
        with self.assertRaises(WebSocketDisconnect) as e:
            with self.c.websocket_connect("/ws?token=control-token-0123456789") as ws:
                ws.receive_text()
        self.assertEqual(e.exception.code, 4403)

    def test_a_session_holds_at_most_three_websockets(self):
        url = "/ws?token=viewer-token-0123456789"
        with self.c.websocket_connect(url) as a, self.c.websocket_connect(url) as b, self.c.websocket_connect(url) as c:
            for w in (a, b, c):
                w.receive_text()
            with self.assertRaises(WebSocketDisconnect) as e:
                with self.c.websocket_connect(url) as d:
                    d.receive_text()
            self.assertEqual(e.exception.code, 4429)
        with self.c.websocket_connect(url) as again:                 # closed ones are counted out
            self.assertIsInstance(again.receive_text(), str)

    def test_a_random_query_token_beside_the_real_bearer_counts_as_the_same_session(self):
        h, socks = bearer("viewer-token-0123456789"), []
        try:
            for i in range(3):
                socks.append(self.c.websocket_connect(f"/ws?token=junk{i}", headers=h).__enter__())
                socks[-1].receive_text()
            with self.assertRaises(WebSocketDisconnect) as e:
                with self.c.websocket_connect("/ws?token=junk9", headers=h) as d:
                    d.receive_text()
            self.assertEqual(e.exception.code, 4429)
        finally:
            for w in socks:
                w.__exit__(None, None, None)

    def test_a_chunked_body_with_no_length_is_cut_at_the_limit(self):
        h = {**bearer("control-token-0123456789"), "content-type": "application/json"}
        big = (b"x" * 4096 for _ in range(app.RESTRICTED_BODY_MAX // 4096 + 2))
        self.assertEqual(self.c.post("/api/rules/run", headers=h, content=big).status_code, 413)
        small = iter([b'{"id": ', b'"b|nope|x|y"}'])                # chunked, small: the route still reads it
        self.assertEqual(self.c.post("/api/rules/run", headers=h, content=small).status_code, 404)

    def test_english_only(self):
        self.assertEqual(app.house_langs(), ["en"])
        root, app.ROOT = app.ROOT, pathlib.Path(app.__file__).parent      # the fixtures hold no i18n.js
        try:
            self.assertIn("window.RESTRICTED = true;", self.c.get("/i18n.js").text)
            app.RESTRICTED = False
            self.assertIn("window.RESTRICTED = false;", self.c.get("/i18n.js").text)
        finally:
            app.ROOT = root

    def test_a_plugin_entry_must_be_method_path_to_a_role(self):
        snap = app._hooks_snapshot()
        app.RESTRICTED_ALLOW[("GET", "/api/x")] = "admin"
        with self.assertRaises(ValueError):
            app._hooks_check("t", snap)


if __name__ == "__main__":
    unittest.main()


NODE = shutil.which("node")


@unittest.skipUnless(NODE, "no node here")
class Languages(unittest.TestCase):
    """English only unless the plug-in that turns the mode on opens a language; a screen's own language then counts."""

    def lang(self, lang_query="", restricted=True, open_langs=None, stored=None):
        head = f"const window={{RESTRICTED:{json.dumps(restricted)},RESTRICTED_LANGS:{json.dumps(open_langs)},HOUSE_LANG:'en'}};"
        head += f"const location={{search:{json.dumps(lang_query)}}};const navigator={{language:'ru'}};"
        head += f"const store={{lang:{json.dumps(stored)}}};const localStorage={{getItem:k=>store[k],setItem:(k,v)=>{{store[k]=v}}}};"
        tail = "\nconsole.log(JSON.stringify({lang:LANG,have:Object.keys(I18N).sort(),stored:store.lang||null}));"
        src = head + (pathlib.Path(app.__file__).parent / "i18n.js").read_text(encoding="utf-8") + tail
        return json.loads(subprocess.run([NODE, "-"], input=src, capture_output=True, text=True, check=True, timeout=20).stdout)

    def test_no_language_opened_is_english_with_no_dictionary_as_before(self):
        self.assertEqual(self.lang("?lang=ru", open_langs=[]), {"lang": "en", "have": [], "stored": None})     # ?lang is not even kept
        self.assertEqual(self.lang("?lang=ru", open_langs=None), {"lang": "en", "have": [], "stored": None})

    def test_an_opened_language_is_kept_and_a_screen_may_take_it(self):
        self.assertEqual(self.lang("?lang=ru", open_langs=["ru"])["lang"], "ru")
        self.assertEqual(self.lang("", open_langs=["ru"], stored="ru")["have"], ["ru"])

    def test_a_language_not_opened_falls_back_to_english(self):
        self.assertEqual(self.lang("?lang=fr", open_langs=["ru"])["lang"], "en")

    def test_a_house_not_restricted_is_as_it_was(self):
        self.assertEqual(self.lang("?lang=ru", restricted=False)["lang"], "ru")


@unittest.skipUnless(NODE, "no node here")
class ShowName(unittest.TestCase):
    """A name as drawn: an exact key, only in a restricted house that opened the language this screen speaks."""
    WORDS = {"Kitchen": "Kuhnya"}

    def show(self, *names, restricted=True, open_langs=("ru",), lang="ru", words=WORDS, table="ru"):
        head = f"const window={{RESTRICTED:{json.dumps(restricted)},RESTRICTED_LANGS:{json.dumps(list(open_langs))},HOUSE_LANG:'en'}};"
        head += f"const location={{search:'?lang={lang}'}};const navigator={{language:'en'}};"
        head += "const store={};const localStorage={getItem:k=>store[k],setItem:(k,v)=>{store[k]=v}};"
        tail = f"\nI18N.{table}=Object.assign(I18N.{table}||{{}},{json.dumps(words)});console.log(JSON.stringify({json.dumps(list(names))}.map(showName)));"
        src = head + (pathlib.Path(app.__file__).parent / "i18n.js").read_text(encoding="utf-8") + tail
        return json.loads(subprocess.run([NODE, "-"], input=src, capture_output=True, text=True, check=True, timeout=20).stdout)

    def localized(self, restricted):
        head = f"const window={{RESTRICTED:{json.dumps(restricted)},RESTRICTED_LANGS:['ru'],HOUSE_LANG:'en'}};"
        head += "const location={search:'?lang=ru'};const navigator={language:'en'};"
        head += "const store={};const localStorage={getItem:k=>store[k],setItem:(k,v)=>{store[k]=v}};"
        tail = """\nI18N.ru=Object.assign(I18N.ru||{},{Radar:'Radar-ru',Left:'Left-ru'});
const once=localizeDevices([{transport:'presence',name:'Radar',controls:[{label:'Left'}]}]);
console.log(JSON.stringify(localizeDevices(once)[0]));"""
        src = head + (pathlib.Path(app.__file__).parent / "i18n.js").read_text(encoding="utf-8") + tail
        return json.loads(subprocess.run([NODE, "-"], input=src, capture_output=True, text=True, check=True, timeout=20).stdout)

    def test_a_restricted_house_keeps_a_device_s_name_and_a_label_s_real_text_even_when_localized_twice(self):
        d = self.localized(True)
        self.assertEqual((d["name"], d["controls"][0]["label"], d["controls"][0]["label_real"]), ("Radar", "Left-ru", "Left"))

    def test_a_real_house_localizes_as_it_did(self):
        d = self.localized(False)
        self.assertEqual((d["name"], d["controls"][0]), ("Radar-ru", {"label": "Left-ru"}))

    def test_a_second_pass_translates_the_source_not_the_first_pass_s_half(self):
        # the core knows "Power", a plug-in's dictionary (in only at the second pass) knows "Power draw"
        head = "const window={RESTRICTED:false,HOUSE_LANG:'en'};const location={search:'?lang=he'};const navigator={language:'en'};"
        head += "const store={};const localStorage={getItem:k=>store[k],setItem:(k,v)=>{store[k]=v}};"
        tail = """\nI18N.he=Object.assign(I18N.he||{},{Power:'P-he',Radar:'R-he'});
const once=localizeDevices([{transport:'presence',name:'Radar zone',controls:[{label:'Power draw'}]}]);
const first=[once[0].name,once[0].controls[0].label];
Object.assign(I18N.he,{'Power draw':'PD-he','Radar zone':'RZ-he'});
const d=localizeDevices(once)[0];
console.log(JSON.stringify({first,second:[d.name,d.controls[0].label],json:JSON.stringify(d)}));"""
        src = head + (pathlib.Path(app.__file__).parent / "i18n.js").read_text(encoding="utf-8") + tail
        o = json.loads(subprocess.run([NODE, "-"], input=src, capture_output=True, text=True, check=True, timeout=20).stdout)
        self.assertEqual(o["first"], ["R-he zone", "P-he draw"])
        self.assertEqual(o["second"], ["RZ-he", "PD-he"])
        self.assertNotIn("_src", o["json"])                  # hidden from what is saved

    def in_node(self, restricted, tail):
        head = f"const window={{RESTRICTED:{json.dumps(restricted)},RESTRICTED_LANGS:['ru'],HOUSE_LANG:'en'}};"
        head += "const location={search:'?lang=ru'};const navigator={language:'en'};"
        head += "const store={};const localStorage={getItem:k=>store[k],setItem:(k,v)=>{store[k]=v}};"
        root = pathlib.Path(app.__file__).parent
        modal = (root / "web" / "js" / "80-modal.js").read_text(encoding="utf-8")
        rename = modal[modal.index("async function renameChannel"):modal.index("async function renameDevice")]
        boot = (root / "web" / "js" / "90-boot.js").read_text(encoding="utf-8")
        reload = boot[boot.index("let _lastSoftReload"):boot.index("document.addEventListener('visibilitychange'")]
        reload += "\nlet devicesGen=0,_initDone=true,gridEditMode=false,resizing=false,RULES,activeTab='room:x',openModalId='x';const ST={},RULE_WATCH=new Set(),HomePlugins={reload(){}},"
        reload += "loadFavorites=async()=>{},allTabs=()=>[],CSS={escape:s=>s},document={querySelector:()=>null};let DEVICES=[],BY_ID={};\n"
        src = head + (root / "i18n.js").read_text(encoding="utf-8") + "\n" + rename + "\n" + reload + tail
        return json.loads(subprocess.run([NODE, "-"], input=src, capture_output=True, text=True, check=True, timeout=20).stdout)

    def test_a_channel_with_no_label_saves_no_word_of_this_screen_in_a_restricted_house(self):
        tail = "I18N.ru=Object.assign(I18N.ru||{},{Power:'Pitanie'});const [d]=localizeDevices([{controls:[{code:'state'}]}]);const c=d.controls[0];"
        tail += "console.log(JSON.stringify([savedLabel(c,'Power',c.label||i18n('Power')),savedLabel(c,'2',c.label||'2')]));"
        self.assertEqual(self.in_node(True, tail), ["Power", "2"])
        self.assertEqual(self.in_node(False, tail), ["Pitanie", "2"])          # a real ru house saves what it always did

    def test_a_rename_moves_the_real_label_so_the_next_opens_with_it_and_going_back_is_sent(self):
        tail = """I18N.ru=Object.assign(I18N.ru||{},{Left:'Left-ru'});
const [d]=localizeDevices([{id:'x',controls:[{code:'a',label:'Left'}]}]);BY_ID={x:d};const seen=[],sent=[],answers=['New','Left'];
const askText=async(m,cur)=>{seen.push(cur);return answers.shift();},api=async(u,o)=>{const n=JSON.parse(o.body).name;sent.push(n);return {label:n};};
const render=()=>{},alert=e=>{throw new Error(e);};
(async()=>{await renameChannel('x','a');await renameChannel('x','a');console.log(JSON.stringify({seen,sent,real:d.controls[0].label_real,saved:savedLabel(d.controls[0],'Power','z')}));})();"""
        self.assertEqual(self.in_node(True, tail), {"seen": ["Left", "New"], "sent": ["New", "Left"], "real": "Left", "saved": "Left"})

    REAL_RELOAD = """I18N.ru=Object.assign(I18N.ru||{},{Left:'Left-ru'});
const server=()=>[{id:'x',controls:[{code:'a',label:label}]}];let label='Left',hold=null;
DEVICES=localizeDevices(server());BY_ID={x:DEVICES[0]};const seen=[],sent=[],answers=['New','Left'];
const api=async(u,o)=>{if(o){const n=JSON.parse(o.body).name;label=n;sent.push(n);return {label:n};}
  const l=server();if(hold){await hold;}return l;};
const render=()=>{},alert=e=>{throw new Error(e);};
"""

    def test_a_list_read_while_the_question_is_open_does_not_lose_the_rename(self):
        tail = self.REAL_RELOAD + """let first=true;const askText=async(m,cur)=>{seen.push(cur);if(first){first=false;await softReload();}return answers.shift();};
(async()=>{await renameChannel('x','a');await renameChannel('x','a');console.log(JSON.stringify({seen,sent}));})();"""
        self.assertEqual(self.in_node(True, tail), {"seen": ["Left", "New"], "sent": ["New", "Left"]})

    def test_a_list_read_before_the_rename_and_landing_after_it_is_dropped(self):
        tail = self.REAL_RELOAD + """let go;hold=new Promise(r=>{go=r;});const askText=async(m,cur)=>{seen.push(cur);return answers.shift();};
(async()=>{const p=softReload();await renameChannel('x','a');go();await p;hold=null;await renameChannel('x','a');console.log(JSON.stringify({seen,sent}));})();"""
        self.assertEqual(self.in_node(True, tail), {"seen": ["Left", "New"], "sent": ["New", "Left"]})

    def test_the_words_about_names_change_only_where_names_do(self):
        tail = "console.log(JSON.stringify(namesFollow()));"
        self.assertIs(self.in_node(True, tail), True)
        self.assertIs(self.in_node(False, tail), False)

    def test_a_name_with_a_key_is_drawn_in_the_language(self):
        self.assertEqual(self.show("Kitchen"), ["Kuhnya"])

    def test_a_name_without_a_key_stays_as_typed(self):
        self.assertEqual(self.show("Grandma's lamp"), ["Grandma's lamp"])

    def test_a_key_that_is_only_a_prefix_changes_nothing(self):
        self.assertEqual(self.show("Kitchen lamp 2", "Kitchen \u00b7 lamp"), ["Kitchen lamp 2", "Kitchen \u00b7 lamp"])

    def test_nothing_opened_is_as_typed(self):
        self.assertEqual(self.show("Kitchen", open_langs=()), ["Kitchen"])

    def test_a_screen_in_english_is_as_typed_though_the_house_opened_russian(self):
        self.assertEqual(self.show("Kitchen", lang="en"), ["Kitchen"])

    def test_a_dictionary_for_a_language_nobody_opened_is_not_used(self):
        self.assertEqual(self.show("Kitchen", open_langs=(), lang="en", table="en"), ["Kitchen"])

    def test_a_real_house_never_translates_a_name(self):
        self.assertEqual(self.show("Kitchen", restricted=False), ["Kitchen"])
        self.assertEqual(self.show("Kitchen", restricted=False, open_langs=()), ["Kitchen"])

    def test_a_name_that_is_a_word_of_javascript_is_no_key(self):
        self.assertEqual(self.show("constructor", "__proto__", "toString"), ["constructor", "__proto__", "toString"])

    def test_what_is_no_name_passes(self):
        self.assertEqual(self.show("", None, 7), ["", None, 7])


class LanguagesServed(unittest.TestCase):
    def test_the_page_is_told_what_is_open_only_in_restricted_mode(self):
        was, langs, root = app.RESTRICTED, list(app.RESTRICTED_LANGS), app.ROOT
        try:
            app.RESTRICTED, app.ROOT = True, pathlib.Path(app.__file__).parent       # the harness's ROOT has no i18n.js
            app.RESTRICTED_LANGS[:] = ["ru"]
            self.assertIn('window.RESTRICTED_LANGS = ["ru"];', app.i18n_js().body.decode())
            app.RESTRICTED = False
            self.assertNotIn("RESTRICTED_LANGS =", app.i18n_js().body.decode().split("const ")[0])
        finally:
            app.RESTRICTED, app.ROOT = was, root
            app.RESTRICTED_LANGS[:] = langs
