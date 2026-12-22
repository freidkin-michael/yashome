"""POST /api/notice: a host script (house token only) puts one notice on the administrators' phones.
OWNER_NOTICE holds only recording hooks here, so nothing leaves the process."""
import atexit
import os
import re
import shutil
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

HOUSE = "notice-test-house-token-0123456789"
PANEL = "notice-test-panel-key-0123456789"
ADMIN = "notice-test-admin-key-0123456789"
FAMILY = "notice-test-family-key-0123456789"
SENT = {"ok": True, "sent": True}
GOOD = {"key": "backup.nightly", "title": "Backup", "text": "The night backup failed"}


def bearer(t):
    return {"authorization": "Bearer " + t}


def shown(n, field):
    """What a phone reads: {N} filled from args once, as the family plug-in does."""
    a = n["args"]
    return re.sub(r"\{(\d+)\}", lambda m: a[int(m[1])] if int(m[1]) < len(a) else m[0], n[field])


def _clear_guests():
    app._guest_reqs.clear(); app._guest_hits.clear(); app._guest_keys.clear(); app._guest_recent.clear()
    app._guest_pause["until"] = 0.0
    app._guest_cfg["accept"] = True


class NoticeApi(unittest.TestCase):
    LISTS = ("OWNER_NOTICE", "TOKEN_CHECKS", "KEY_REFUSALS", "ADMIN_CHECKS", "RESTRICTED_ROLE")

    def setUp(self):
        self.saved = (app.DASHBOARD_TOKEN, app.RESTRICTED, dict(app.RESTRICTED_ALLOW))
        self.lists = {name: list(getattr(app, name)) for name in self.LISTS}
        app.DASHBOARD_TOKEN, app.RESTRICTED = HOUSE, False
        self.heard = []
        app.OWNER_NOTICE[:] = [self.heard.append]
        _clear_guests()
        self.c = TestClient(app.app)

    def tearDown(self):
        app.DASHBOARD_TOKEN, app.RESTRICTED = self.saved[0], self.saved[1]
        app.RESTRICTED_ALLOW.clear(); app.RESTRICTED_ALLOW.update(self.saved[2])
        for name, was in self.lists.items():
            getattr(app, name)[:] = was
        _clear_guests()

    def post(self, body=None, headers=None, **kw):
        if "content" not in kw:
            kw["json"] = GOOD if body is None else body
        return self.c.post("/api/notice", headers=bearer(HOUSE) if headers is None else headers, **kw)

    def refused_field(self, body, field):
        r = self.post(body)
        self.assertEqual(r.status_code, 400, (body, r.text))
        self.assertTrue(r.json()["detail"].startswith(field + ":"), (body, r.text))
        self.assertEqual(self.heard, [], body)

    def test_the_house_token_hands_one_notice_over(self):
        for headers in (bearer(HOUSE), {"x-token": HOUSE}):
            self.heard.clear()
            r = self.post(headers=headers)
            self.assertEqual((r.status_code, r.json()), (200, SENT))
            self.assertEqual([(n["key"], shown(n, "title"), shown(n, "text")) for n in self.heard],
                             [(GOOD["key"], GOOD["title"], GOOD["text"])])

    def guest_key(self):
        req = self.c.post("/api/guest/request", headers={"x-real-ip": "203.0.113.7"}).json()
        r = self.c.post(f"/api/guest/{req['id']}/allow", json={"hours": 2, "scope": "no_locks"}, headers=bearer(HOUSE))
        self.assertEqual(r.status_code, 200, r.text)
        return self.c.get(f"/api/guest/request/{req['id']}", params={"secret": req["secret"]}).json()["token"]

    def foreign_keys(self):
        app.TOKEN_CHECKS.append(lambda tok, method, path: tok in (PANEL, ADMIN))
        app.ADMIN_CHECKS.append(lambda request: app.request_token(request.headers) == ADMIN)
        app.KEY_REFUSALS.append(lambda tok, method, path: "this phone may not" if tok == FAMILY else None)
        return [("no key", {}, 401), ("unknown", bearer("nope"), 401), ("panel", bearer(PANEL), 403),
                ("administrator", bearer(ADMIN), 403), ("family", bearer(FAMILY), 403),
                ("guest", bearer(self.guest_key()), 403)]

    def test_no_other_key_sends_a_notice(self):
        for who, headers, code in self.foreign_keys():
            self.assertEqual(self.post(headers=headers).status_code, code, who)
        self.assertEqual(self.heard, [])

    def test_a_foreign_key_is_refused_before_its_body_is_read(self):
        for who, headers, code in self.foreign_keys():
            self.assertEqual(self.post(headers=headers, content=b"{not json").status_code, code, who)
        self.assertEqual(self.heard, [])

    def test_restricted_mode_refuses_even_the_one_in_control(self):
        app.RESTRICTED = True
        app.RESTRICTED_ROLE.append(lambda tok, method, path: "control" if tok == PANEL else None)
        for headers in (bearer(HOUSE), bearer(PANEL)):
            r = self.post(headers=headers)
            self.assertEqual((r.status_code, r.json()["detail"]), (403, app.RESTRICTED_REFUSED))
        self.assertEqual(self.heard, [])

    def test_a_good_key_passes(self):
        for key in ("a", "k" * 64, "a.B_9-"):
            self.heard.clear()
            self.assertEqual(self.post({**GOOD, "key": key}).json(), SENT, key)
            self.assertEqual(self.heard[0]["key"], key)

    def test_a_bad_key_is_named(self):
        for key in ("", "k" * 65, "a b", " a", "a/b", "caf\u00e9", "a\n", None, 7, ["a"], {"a": 1}, True):
            self.refused_field({**GOOD, "key": key}, "key")
        self.refused_field({"title": "T", "text": "x"}, "key")

    def test_title_and_text_at_their_bounds(self):
        for field, most in (("title", 80), ("text", 300)):
            for value in ("x", "y" * most, "  " + "z" * most + " \n", " w "):
                self.heard.clear()
                self.assertEqual(self.post({**GOOD, field: value}).json(), SENT, (field, value))
                self.assertEqual(shown(self.heard[0], field), value.strip())

    def test_a_bad_title_or_text_is_named(self):
        for field, most in (("title", 80), ("text", 300)):
            for value in ("", "   ", "\r\n\t", "x" * (most + 1), None, 7, True, ["a"], {"a": 1}):
                self.refused_field({**GOOD, field: value}, field)
            self.refused_field({k: v for k, v in GOOD.items() if k != field}, field)
            # half a surrogate pair: valid JSON, not text
            r = self.post(content=b'{"key": "k", "title": "t", "text": "x", "%s": "a\\ud800b"}' % field.encode())
            self.assertEqual(r.status_code, 400, r.text)
            self.assertTrue(r.json()["detail"].startswith(field + ":"), r.text)
            self.assertEqual(self.heard, [])

    def test_a_body_that_is_no_json_object(self):
        for raw in (b"{not json", b"", b"[1]", b'"text"', b"null", b"7", b'{"key": "\xff"}', b"[NaN]", b"[" * 100000):
            r = self.post(content=raw)
            self.assertEqual(r.status_code, 400, (raw[:20], r.text))
            self.assertTrue(r.json()["detail"].startswith("body:"), r.text)
        self.assertEqual(self.heard, [])

    def test_braces_reach_the_phone_as_they_are(self):
        for words in ("{0}", "{1}", "{}", "{x}", "{", "}}", "a \\ b \\1 {9}"):
            self.heard.clear()
            self.assertEqual(self.post({"key": "k", "title": words, "text": "t " + words}).json(), SENT, words)
            n = self.heard[0]
            # templates of nothing but a place: the plug-in's translator never sees the caller's words
            self.assertEqual((n["title"], n["text"], n["args"]), ("{0}", "{1}", [words, "t " + words]))
            self.assertEqual((shown(n, "title"), shown(n, "text")), (words, "t " + words))

    def test_one_call_is_one_log_line(self):
        for ch in ("\r", "\n", "\t", "\x00", "\x1b", "\x7f", "\x85", "\u2028", "\u2029"):
            self.heard.clear()
            with self.assertLogs(app.log, "WARNING") as got:
                self.assertEqual(self.post({"key": "k", "title": f"a{ch}b", "text": f"c{ch}{ch}d"}).json(), SENT, repr(ch))
            self.assertEqual(self.heard[0]["args"], ["a b", "c  d"], repr(ch))
            self.assertEqual([r.getMessage() for r in got.records], ["[notice] k: c  d"])
            self.assertEqual(len(got.records[0].getMessage().splitlines()), 1)

    def test_nobody_listening_is_no_success(self):
        app.OWNER_NOTICE[:] = []
        r = self.post()
        self.assertEqual(r.status_code, 503)
        self.assertEqual((r.json()["ok"], r.json()["sent"]), (False, False))

    def test_a_failed_hook_does_not_count(self):
        def broken(n):
            raise RuntimeError("no phone")
        app.OWNER_NOTICE[:] = [broken]
        with self.assertLogs(app.log, "ERROR"):
            r = self.post()
        self.assertEqual((r.status_code, r.json()["sent"]), (503, False))
        app.OWNER_NOTICE[:] = [broken, self.heard.append]
        with self.assertLogs(app.log, "ERROR"):
            r = self.post()
        self.assertEqual((r.status_code, r.json()), (200, SENT))
        self.assertEqual(len(self.heard), 1)

    def test_the_hooks_run_off_the_event_loop(self):
        import asyncio
        on_loop = []

        def hook(n):
            try:
                asyncio.get_running_loop()
                on_loop.append(True)
            except RuntimeError:
                on_loop.append(False)
        app.OWNER_NOTICE[:] = [hook]
        self.assertEqual(self.post().status_code, 200)
        self.assertEqual(on_loop, [False])

    def test_the_same_key_again_is_handed_over_again(self):
        for text in ("first", "second"):
            self.assertEqual(self.post({**GOOD, "text": text}).json(), SENT)
        self.assertEqual([(n["key"], shown(n, "text")) for n in self.heard],
                         [(GOOD["key"], "first"), (GOOD["key"], "second")])


if __name__ == "__main__":
    unittest.main()
