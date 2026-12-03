"""A reinstalled computer taken in with its user and password ("Connect and set up access"). The helper's steps run against
a fake ssh: the remote scripts really run here in a sh, with a fake home, a fake /etc/sudoers.d, a fake sudo and visudo.
The plug-in's route runs with a fake helper. The password must never show in a file, a log, argv, env or a response."""
import base64
import html
import importlib.util
import json
import logging
import os
import re
import stat
import sys
from pathlib import Path
from urllib.parse import quote, quote_plus

import pytest
from fastapi.testclient import TestClient

import app as core

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("yashome_helper_enroll", REPO / "helper" / "helper.py")
helper = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(helper)
me = sys.modules["yashome_plugins.computers"]

PW = "S3cret-pw'with \"quotes\" $HOME `x`"
PLAIN = "PlainPassw0rd4Tests"                # no character any encoding escapes: a sink cannot hide it


def leaks(pw):
    """The password as every sink may write it: raw, JSON- or repr-escaped, url-quoted, base64, HTML."""
    return {pw, json.dumps(pw)[1:-1], repr(pw)[1:-1], quote(pw), quote(pw, safe=""), quote_plus(pw),
            base64.b64encode(pw.encode()).decode(), html.escape(pw)}


def _leaves(obj):
    """Every string in a dict or list (keys too), as it is, not JSON-encoded."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _leaves(k)
            yield from _leaves(v)
    elif isinstance(obj, (list, tuple, set)):
        for v in obj:
            yield from _leaves(v)
    else:
        yield obj.decode("utf-8", "replace") if isinstance(obj, bytes) else obj if isinstance(obj, str) else str(obj)


def no_leak(text, pw=PW, where=""):
    for t in _leaves(text):
        found = [f for f in leaks(pw) if f in t]
        assert not found, (where, found)
HOST = "192.168.4.1"
USER = "fraddy"
PUB = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHouseKeyForTestsOnly0000000000000000000000"
HOUSE = {"Authorization": "Bearer test-token-not-real"}

FAKE_SSH = r"""#!/bin/sh
. "@CONF@"
echo "ssh $*" >> "$LOG"
env >> "$LOG.env"
mode=key
while [ $# -gt 0 ]; do
  case "$1" in
    -o) case "$2" in BatchMode=no) mode=pw ;; UserKnownHostsFile=*) known=${2#UserKnownHostsFile=} ;; esac; shift 2 ;;
    -i) shift 2 ;;
    -l) user=$2; host=$3; cmd=$4; shift 4; break ;;
    *) shift ;;
  esac
done
if [ $mode = pw ]; then
  pw=$("$SSH_ASKPASS")
  [ "$(printf %s "$pw" | sha256sum | cut -d' ' -f1)" = "$PWSHA" ] || { echo "Permission denied, please try again." >&2; exit 255; }
  grep -q "^$host " "$known" 2>/dev/null || echo "$host ssh-ed25519 NEWKEY" >> "$known"
else
  grep -q "^$host ssh-ed25519 NEWKEY" "$known" 2>/dev/null || { echo "Host key verification failed." >&2; exit 255; }
  { [ ! -e "$FLAGS/key_refused" ] && grep -q yashome-house "$FHOME/.ssh/authorized_keys" 2>/dev/null; } || { echo "Permission denied (publickey)." >&2; exit 255; }
fi
script=$(sed "s#/etc/sudoers.d#$FROOT/sudoers.d#g")
printf '%s\n----\n' "$script" >> "$SCRIPTS"
[ $mode = pw ] && [ -e "$FLAGS/echo_pw" ] && { echo "debug1: sent $pw" >&2; exit 1; }
printf '%s\n' "$script" | HOME="$FHOME" PATH="$RBIN:$PATH" sh -c "$cmd"
"""

FAKE_KEYGEN = r"""#!/bin/sh
. "@CONF@"
echo "ssh-keygen $*" >> "$LOG"
case "$1" in
  -R) f=$4; if grep -q "^$2 " "$f"; then echo "# Host $2 found: line 1"; grep -v "^$2 " "$f" > "$f.n"; cat "$f.n" > "$f"; rm -f "$f.n"; fi ;;
  -l) echo "# Host $3 found: line 1"; echo "$3 ED25519 SHA256:fakeprint" ;;
esac
"""

FAKE_SUDO = r"""#!/bin/sh
. "@CONF@"
printf 'sudo %s\n' "$(printf '%s ' "$@" | tr '\n' ' ')" >> "$LOG"
env >> "$LOG.env"
case "$1" in
  -S) shift; [ "$1" = -p ] && shift 2
      IFS= read -r pw
      [ -e "$FLAGS/sudo_wrong" ] && { echo "sudo: 1 incorrect password attempt" >&2; exit 1; }
      [ "$(printf %s "$pw" | sha256sum | cut -d' ' -f1)" = "$PWSHA" ] || { echo "sudo: 1 incorrect password attempt" >&2; exit 1; }
      [ -e "$FLAGS/nosudo" ] && { echo "fraddy is not in the sudoers file." >&2; exit 1; }
      exec "$@" ;;
  -n) shift; [ -e "$FLAGS/sudo_still_asks" ] && { echo "sudo: a password is required" >&2; exit 1; }
      ls "$FROOT"/sudoers.d/yashome-* >/dev/null 2>&1 || { echo "sudo: a password is required" >&2; exit 1; }
      exec "$@" ;;
esac
exit 1
"""

FAKE_VISUDO = r"""#!/bin/sh
. "@CONF@"
if [ "$1" = -cf ]; then
  if [ -e "$FROOT/sudoers.d/yashome-fraddy" ]; then fin=yes; else fin=no; fi
  echo "visudo -cf $(basename "$2") mode=$(stat -c %a "$2") final=$fin" >> "$LOG"
  [ -e "$FLAGS/visudo_cf_fail" ] && exit 1
  grep -qx "fraddy ALL=(ALL) NOPASSWD:ALL" "$2"; exit $?
fi
echo "visudo $*" >> "$LOG"
[ -e "$FLAGS/visudo_c_fail" ] && exit 1
exit 0
"""


@pytest.fixture
def box(tmp_path, monkeypatch):
    """A fake reinstalled computer and the helper's own folder."""
    import hashlib
    d = {k: tmp_path / k for k in ("bin", "rbin", "home", "root", "flags", "keys", "co")}
    for p in d.values():
        p.mkdir()
    (d["root"] / "sudoers.d").mkdir()
    log = tmp_path / "log"
    conf = tmp_path / "conf"
    d["scripts"] = tmp_path.parent / (tmp_path.name + ".scripts")       # outside tmp_path: the password scan skips it
    conf.write_text(f'LOG="{log}"\nSCRIPTS="{d["scripts"]}"\nFHOME="{d["home"]}"\nFROOT="{d["root"]}"\nFLAGS="{d["flags"]}"\nRBIN="{d["rbin"]}"\n'
                    f'PWSHA="{hashlib.sha256(PW.encode()).hexdigest()}"\n')
    for where, name, text in (("bin", "ssh", FAKE_SSH), ("bin", "ssh-keygen", FAKE_KEYGEN), ("rbin", "sudo", FAKE_SUDO),
                              ("rbin", "visudo", FAKE_VISUDO), ("rbin", "id", "#!/bin/sh\necho 1000\n")):
        f = d[where] / name
        f.write_text(text.replace("@CONF@", str(conf)))
        f.chmod(0o755)
    (d["keys"] / "id").write_text("PRIVATE-KEY-NEVER-SENT")
    (d["keys"] / "id.pub").write_text(PUB + " house@dell\n")
    hello = d["co"] / "helper" / "roles"
    hello.mkdir(parents=True)
    (hello / "hello-install.sh").write_text('[ -e "@FLAGS@/hello_fail" ] && { echo "hello: python3 is missing" >&2; exit 1; }\necho hello-ok\n'
                                            .replace("@FLAGS@", str(d["flags"])))
    (d["co"] / ".helper").mkdir()
    (d["co"] / ".helper" / "hosts_known_hosts").write_text(f"{HOST} ssh-ed25519 OLDKEY\n192.168.1.9 ssh-ed25519 OTHER\n")
    monkeypatch.setenv("PATH", f"{d['bin']}:{os.environ['PATH']}")
    monkeypatch.setattr(helper, "SSH_KEYS", str(d["keys"]))
    monkeypatch.setattr(helper, "_enroll_tries", {})
    d["cfg"] = helper.Config({"YASHOME_DIR": str(d["co"]), "HELPER_KEY": "k"})
    d["log"], d["tmp"] = log, tmp_path
    return d


def enroll(box, **kw):
    return helper.post_hosts_enroll(box["cfg"], {"host": HOST, "user": USER, "password": PW, **kw})[1]


def sudoers(box):
    return sorted(p.name for p in (box["root"] / "sudoers.d").iterdir())


def no_password_anywhere(box, *extra, capfd=None):
    """Every file the test wrote (logs, the fake's env and argv, the helper's folder), what the helper printed and the
    extra texts, in every encoding; the scripts sent over ssh never hold the private key."""
    for p in box["tmp"].rglob("*"):
        if p.is_file():
            no_leak(p.read_bytes(), where=p)
    for t in extra:
        no_leak(t, where="answer")
    if capfd is not None:
        no_leak("".join(capfd.readouterr()), where="stdout/stderr")
    if box["scripts"].exists():
        assert "PRIVATE-KEY-NEVER-SENT" not in box["scripts"].read_text()


def test_the_steps_in_order_take_the_new_host_key_and_set_up_the_key_and_sudo(box, capfd):
    out = enroll(box)
    assert out["ok"], out
    assert [s["step"] for s in out["steps"]] == ["hostkey", "login", "key", "sudo", "verify", "hello"]
    assert all(s["ok"] for s in out["steps"])
    assert out["steps"][0]["detail"] == "the old key removed; {0}" and out["steps"][0]["args"] == ["SHA256:fakeprint"]
    known = (box["co"] / ".helper" / "hosts_known_hosts").read_text()
    assert "OLDKEY" not in known and f"{HOST} ssh-ed25519 NEWKEY" in known and "OTHER" in known    # only that host's key replaced
    log = box["log"].read_text().splitlines()
    assert log[0] == f"ssh-keygen -R {HOST} -f {box['co'] / '.helper' / 'hosts_known_hosts'}"     # before any login
    ssh = [ln for ln in log if ln.startswith("ssh ")]
    assert [("BatchMode=no" in ln) for ln in ssh] == [True, True, True, False, False]              # 3 password logins, then the key
    assert all("PubkeyAuthentication=no" in ln and "StrictHostKeyChecking=accept-new" in ln for ln in ssh[:3])
    assert all("StrictHostKeyChecking=yes" in ln and "BatchMode=yes" in ln for ln in ssh[3:])
    ssh_dir, ak = box["home"] / ".ssh", box["home"] / ".ssh" / "authorized_keys"
    assert stat.S_IMODE(ssh_dir.stat().st_mode) == 0o700 and stat.S_IMODE(ak.stat().st_mode) == 0o600
    assert ak.read_text() == PUB + " yashome-house\n"
    f = box["root"] / "sudoers.d" / "yashome-fraddy"
    assert sudoers(box) == ["yashome-fraddy"] and f.read_text() == "fraddy ALL=(ALL) NOPASSWD:ALL\n"
    assert stat.S_IMODE(f.stat().st_mode) == 0o440
    cf = [ln for ln in log if ln.startswith("visudo -cf")]
    assert cf == ["visudo -cf .yashome-fraddy.new mode=440 final=no"]                                # checked before it is in place
    assert log.index(cf[0]) < log.index("visudo -c")                                               # and the whole set after
    no_password_anywhere(box, out, capfd=capfd)
    assert "PRIVATE-KEY-NEVER-SENT" not in box["log"].read_text() + (box["tmp"] / "log.env").read_text()
    assert box["scripts"].read_text().count("----") == 5 and PUB in box["scripts"].read_text()     # the scan saw them all


def test_twice_adds_the_key_once_and_keeps_the_sudoers_file(box):
    (box["home"] / ".ssh").mkdir(mode=0o755)
    (box["home"] / ".ssh" / "authorized_keys").write_text("ssh-rsa AAAAother me@laptop")       # no newline at its end
    assert enroll(box)["ok"]
    out = enroll(box)
    assert out["ok"] and {s["step"]: s["detail"] for s in out["steps"]}["key"] == "there already"
    assert {s["step"]: s["detail"] for s in out["steps"]}["sudo"] == "there already"
    assert (box["home"] / ".ssh" / "authorized_keys").read_text() == f"ssh-rsa AAAAother me@laptop\n{PUB} yashome-house\n"
    assert sudoers(box) == ["yashome-fraddy"]


@pytest.mark.parametrize("flag,failed,why", [
    ("wrong_password", "login", "the user or the password is wrong"),
    ("home_ro", "key", "authorized_keys could not be written"),
    ("sudo_wrong", "sudo", "sudo refused the password"),
    ("nosudo", "sudo", "this user may not use sudo (not in the sudo group)"),
    ("visudo_cf_fail", "sudo", "visudo refused the line: nothing changed"),
    ("visudo_c_fail", "sudo", "the sudo settings there do not pass visudo: nothing changed"),
    ("sudo_still_asks", "verify", "sudo still asks for a password"),
    ("key_refused", "verify", "the house's key is still refused"),
    ("hello_fail", "hello", "hello: python3 is missing"),
])
def test_a_failing_step_ends_it_and_leaves_no_sudoers_file_nor_the_key(box, flag, failed, why, capfd):
    if flag == "home_ro":
        (box["home"] / ".ssh").write_text("not a folder")
    elif flag != "wrong_password":
        (box["flags"] / flag).write_text("")
    out = helper.post_hosts_enroll(box["cfg"], {"host": HOST, "user": USER, "password": "nope" if flag == "wrong_password" else PW})[1]
    names = [s["step"] for s in out["steps"]]
    assert not out["ok"] and failed in names and not next(s for s in out["steps"] if s["step"] == failed)["ok"]
    assert next(s for s in out["steps"] if s["step"] == failed)["detail"] == why
    assert names[names.index(failed) + 1:] in ([], ["undo"])                                 # nothing after the failed step
    if failed in ("sudo", "verify", "hello"):
        assert out["steps"][-1] == {"step": "undo", "ok": True, "detail": "what this setup added was taken off"}
    assert sudoers(box) == []                                                                 # no file, no half-written one
    ak = box["home"] / ".ssh" / "authorized_keys"
    assert not ak.is_file() or "yashome-house" not in ak.read_text()
    no_password_anywhere(box, out, capfd=capfd)


OLD_SUDOERS = "fraddy ALL=(ALL) ALL\n"


@pytest.mark.parametrize("flag", ["sudo_still_asks", "key_refused", "hello_fail"])
def test_a_sudoers_file_it_replaced_comes_back_when_a_later_step_fails(box, flag):
    f = box["root"] / "sudoers.d" / "yashome-fraddy"
    f.write_text(OLD_SUDOERS)
    f.chmod(0o440)
    (box["flags"] / flag).write_text("")
    out = enroll(box)
    s = {x["step"]: x for x in out["steps"]}
    assert not out["ok"] and s["sudo"]["ok"] and s["sudo"]["detail"] == "{0} (written anew)"
    assert s["sudo"]["args"] == ["/etc/sudoers.d/yashome-fraddy"]
    assert out["steps"][-1] == {"step": "undo", "ok": True, "detail": "what this setup added was taken off"}
    assert sudoers(box) == ["yashome-fraddy"] and f.read_text() == OLD_SUDOERS           # the old one, no .old left
    assert stat.S_IMODE(f.stat().st_mode) == 0o440
    no_password_anywhere(box, out)


def test_a_sudoers_file_it_replaced_goes_with_its_backup_when_all_steps_pass(box):
    f = box["root"] / "sudoers.d" / "yashome-fraddy"
    f.write_text(OLD_SUDOERS)
    f.chmod(0o440)
    out = enroll(box)
    assert out["ok"], out
    assert sudoers(box) == ["yashome-fraddy"] and f.read_text() == "fraddy ALL=(ALL) NOPASSWD:ALL\n"


def test_a_sudoers_file_it_replaced_stays_when_visudo_refuses(box):
    f = box["root"] / "sudoers.d" / "yashome-fraddy"
    f.write_text(OLD_SUDOERS)
    for flag in ("visudo_cf_fail", "visudo_c_fail"):
        (box["flags"] / flag).write_text("")
        assert not enroll(box)["ok"]
        assert sudoers(box) == ["yashome-fraddy"] and f.read_text() == OLD_SUDOERS
        (box["flags"] / flag).unlink()
        helper._enroll_tries.clear()


def _end_state(box, out):
    """What the answer says and what is left on the computer and in the helper's folder."""
    ak = box["home"] / ".ssh" / "authorized_keys"
    f = box["root"] / "sudoers.d" / "yashome-fraddy"
    return (out["ok"], [(s["step"], s["ok"], s["detail"], s.get("args")) for s in out["steps"]],
            ak.read_text() if ak.is_file() else None, sudoers(box), f.read_text() if f.is_file() else None,
            (box["co"] / ".helper" / "hosts_known_hosts").read_text())


def _fresh(box, pw):
    """The computer as before the setup, now with this password."""
    import hashlib
    import shutil
    shutil.rmtree(box["home"] / ".ssh", ignore_errors=True)
    for p in (box["root"] / "sudoers.d").iterdir():
        p.unlink()
    (box["co"] / ".helper" / "hosts_known_hosts").write_text(f"{HOST} ssh-ed25519 OLDKEY\n192.168.1.9 ssh-ed25519 OTHER\n")
    conf = box["tmp"] / "conf"
    conf.write_text(re.sub(r'PWSHA="[0-9a-f]*"', f'PWSHA="{hashlib.sha256(pw.encode()).hexdigest()}"', conf.read_text()))
    helper._enroll_tries.clear()


@pytest.mark.parametrize("pw", ["r", "added", "created", "home", PLAIN])
def test_a_password_that_is_a_piece_of_a_marker_gives_the_same_result(box, pw):
    normal = _end_state(box, enroll(box))
    assert normal[0] and normal[3] == ["yashome-fraddy"], normal
    _fresh(box, pw)
    assert _end_state(box, enroll(box, password=pw)) == normal
    _fresh(box, pw)                                         # a later failing step: the same undo as the normal case
    (box["flags"] / "hello_fail").write_text("")
    out = enroll(box, password=pw)
    assert not out["ok"] and out["steps"][-1] == {"step": "undo", "ok": True, "detail": "what this setup added was taken off"}
    assert sudoers(box) == [] and "yashome-house" not in (box["home"] / ".ssh" / "authorized_keys").read_text()


@pytest.mark.parametrize("old", [None, OLD_SUDOERS])
def test_no_answer_from_the_sudo_step_takes_off_only_what_it_may_have_put(box, monkeypatch, old):
    f = box["root"] / "sudoers.d" / "yashome-fraddy"
    if old:
        f.write_text(old)
    real = helper.password_ssh

    def lost(cfg, host, user, script, password, timeout=0):   # the sudo step runs there, its answer is lost
        res = real(cfg, host, user, script, password)
        return None if "sudo -S -p '' sh -c 'set -u" in script else res
    monkeypatch.setattr(helper, "password_ssh", lost)
    out = enroll(box)
    s = {x["step"]: x for x in out["steps"]}
    assert not out["ok"] and not s["sudo"]["ok"] and s["sudo"]["detail"] == "no answer"
    assert out["steps"][-1] == {"step": "undo", "ok": True, "detail": "what this setup added was taken off"}
    assert sudoers(box) == (["yashome-fraddy"] if old else []) and (not old or f.read_text() == old)
    _fresh(box, PW)                                          # a file of its own the setup did not write stays
    own = "fraddy ALL=(ALL) NOPASSWD:ALL\nDefaults:fraddy !lecture\n"
    f.write_text(own)
    assert not enroll(box)["ok"] and sudoers(box) == ["yashome-fraddy"] and f.read_text() == own


def test_bad_input_is_refused_before_any_login(box):
    for bad in ({"host": "8.8.8.8"}, {"host": "192.0.2.10"}, {"host": "127.0.0.1"}, {"host": "bedroom.local"},
                {"host": "-oProxyCommand=x"}, {"user": "Root"}, {"user": "-x"}, {"user": "a b"}, {"user": "x" * 33},
                {"password": ""}, {"password": "a\nb"}, {"password": 5}, {"password": "x" * 300}, {"password": "a\ud800b"}):
        with pytest.raises(helper.HttpError) as e:
            helper.post_hosts_enroll(box["cfg"], {"host": HOST, "user": USER, "password": PW, **bad})
        assert e.value.status == 400
        no_leak(e.value.message)
    assert not box["log"].exists()
    for ok in ("10.0.0.0", "172.16.0.0", "192.168.4.1", "169.254.10.1"):
        assert helper.lan_arg(ok) == ok


def test_five_tries_per_address_in_ten_minutes(box):
    for _ in range(5):
        helper.enroll_try("192.0.2.77", now=1000.0)
    with pytest.raises(helper.HttpError) as e:
        helper.enroll_try("192.0.2.77", now=1100.0)
    assert e.value.status == 429 and "too many tries" in e.value.message
    helper.enroll_try("192.0.2.78", now=1100.0)                       # another address: its own count
    helper.enroll_try("192.0.2.77", now=1000.0 + helper.ENROLL_WINDOW_S + 1)


def test_the_password_reaches_ssh_only_through_the_askpass_pipe(box, monkeypatch):
    seen = []
    real = helper.tempfile.mkdtemp
    monkeypatch.setattr(helper.tempfile, "mkdtemp", lambda **k: seen.append(real(**k)) or seen[-1])
    assert enroll(box)["ok"]
    argv = box["log"].read_text()
    env = (box["tmp"] / "log.env").read_text()
    assert PW not in argv and PW not in env and "SSH_ASKPASS_REQUIRE=force" in env
    assert len(seen) == 3 and not any(os.path.exists(p) for p in seen)          # the private folder of each login goes


def test_a_password_ssh_echoes_back_comes_out_as_stars(box, capfd):
    (box["flags"] / "echo_pw").write_text("")
    out = enroll(box)
    login = out["steps"][1]
    assert not out["ok"] and login["step"] == "login" and login["detail"] == "debug1: sent ***"
    no_password_anywhere(box, out, capfd=capfd)


def test_a_password_that_is_not_text_is_a_failed_login_not_an_error(box, capfd):
    res = helper.password_ssh(box["cfg"], HOST, USER, "echo yashome-login\n", "a\ud800b")
    assert res[0] == 255 and helper._login_why(res) == "the user or the password is wrong"
    assert not box["log"].exists()                                    # no ssh started
    assert "ud800" not in "".join(capfd.readouterr())


def test_the_route_is_registered():
    assert helper.ROUTES[("POST", "/v1/hosts/enroll")] is helper.post_hosts_enroll


# ---- the plug-in: its route, with a fake helper ----

@pytest.fixture
def house(monkeypatch, tmp_path):
    calls, state = [], {"ok": True, "roles": [], "serials": [], "group": {"state": "added", "groups": ["dialout"]}}

    def fake(method, path, body=None, timeout=15):
        calls.append((path, body))
        if path == "/v1/hosts/enroll":
            steps = [{"step": s, "ok": True, "detail": ""} for s in ("hostkey", "login", "key", "sudo", "verify", "hello")]
            if not state["ok"]:
                steps[3]["ok"] = False
            return {"host": body["host"], "user": body["user"], "ok": state["ok"], "steps": steps[:4] if not state["ok"] else steps}
        if path == "/v1/hosts/check":
            return {"hosts": [{"host": h["host"], "user": h["user"], "ok": True, "ssh": True, "sudo": True, "hostname": "bedroom",
                               "os": "Ubuntu 26.04", "roles": state["roles"], "screens": [], "serials": state["serials"]}
                              for h in body["hosts"]]}
        if path == "/v1/hosts/serial-group":
            return {"host": body["host"], "user": body["user"], **state["group"]}
        return {}
    monkeypatch.setattr(core, "_helper", fake)
    monkeypatch.setattr(me, "DATA", tmp_path / "computers.json")
    monkeypatch.setattr(me, "_computers", {})
    monkeypatch.setattr(me, "_status", {})
    monkeypatch.setattr(me, "_found", [])
    monkeypatch.setattr(me, "_enroll_tries", {})
    c = TestClient(core.app)
    c.calls, c.state = calls, state
    return c


def post(house, pw=PW, **kw):
    return house.post("/api/computers/enroll", headers=HOUSE, json={"host": HOST, "user": USER, "password": pw, **kw})


FAMILY_ADMIN = "yfd_admin-phone-token-for-enroll-tests-0000"
ISSUED = "issued-token-for-enroll-tests-only-0000"


def test_only_the_house_token_and_only_good_input(house):
    assert house.post("/api/computers/enroll", json={"host": HOST, "user": USER, "password": PW}).status_code in (401, 403)
    fam = sys.modules["yashome_plugins.family"]                       # an admin phone: a good key, not the house's
    fam.DB.write_text(json.dumps({"admin": {"sha256": fam._sha(FAMILY_ADMIN), "name": "Admin", "admin": True}}))
    fam._cache["mtime"] = None
    issued = lambda tok, method, path: tok == ISSUED                  # a key a plug-in issued that admits this very route
    core.TOKEN_CHECKS.append(issued)
    try:
        for tok in (FAMILY_ADMIN, ISSUED):
            phone = {"Authorization": "Bearer " + tok}
            assert house.get("/api/devices", headers=phone).status_code == 200, tok     # the key itself is good
            r = house.post("/api/computers/enroll", headers=phone, json={"host": HOST, "user": USER, "password": PW})
            assert r.status_code == 403, tok
            no_leak(r.text)
        assert r.json()["detail"] == "only the dashboard does this"                   # the route's own check refused it
    finally:
        core.TOKEN_CHECKS.remove(issued)
        fam.DB.unlink(missing_ok=True)
        fam._cache["mtime"] = None
    for bad in ({"host": "8.8.8.8"}, {"host": "192.0.2.33"}, {"host": "bedroom"}, {"user": "Bad User"}, {"user": ""},
                {"password": ""}, {"password": ["x"]}):
        r = post(house, **bad)
        assert r.status_code == 400, bad
        no_leak(r.text, where=bad)
    r = house.post("/api/computers/enroll", headers={**HOUSE, "Content-Type": "application/json"},       # a lone surrogate
                   content=json.dumps({"host": HOST, "user": USER, "password": "a\ud800b"}))
    assert r.status_code == 400 and "password" in r.json()["detail"]
    assert house.calls == []


def test_the_helpers_429_reaches_the_page(monkeypatch):
    import io
    import urllib.error
    import urllib.request
    from fastapi import HTTPException

    def refuse(req, timeout=0):
        raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {},
                                     io.BytesIO(b'{"error": "too many tries for this address: try again in 9 min"}'))
    monkeypatch.setenv("HELPER_KEY", "k")
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    with pytest.raises(HTTPException) as e:
        core._helper("POST", "/v1/hosts/enroll", {"host": HOST})
    assert e.value.status_code == 429 and "too many tries" in e.value.detail


def test_the_sixth_try_in_ten_minutes_is_refused(house):
    house.state["ok"] = False
    for _ in range(5):
        assert post(house).status_code == 200
    r = post(house)
    assert r.status_code == 429 and "too many tries" in r.json()["detail"]
    assert len([c for c in house.calls if c[0] == "/v1/hosts/enroll"]) == 5


def test_a_new_computer_is_added_after_the_steps(house):
    r = post(house, name="Bedroom PC").json()
    e = r["enroll"]
    names = [s["step"] for s in e["steps"]]
    assert e["ok"] and names[names.index("add") + 1:] == ["thread"] and _steps(r)["add"]["detail"] == "added"   # then the Thread note
    c = r["computers"][0]
    assert (c["id"], c["name"], c["host"], c["user"]) == (e["cid"], "Bedroom PC", HOST, USER)
    assert house.calls[0] == ("/v1/hosts/enroll", {"host": HOST, "user": USER, "password": PW})


def test_a_failed_setup_adds_nothing(house):
    house.state["ok"] = False
    r = post(house).json()
    assert not r["enroll"]["ok"] and r["computers"] == [] and r["enroll"]["steps"][-1]["step"] == "sudo"
    assert [c[0] for c in house.calls] == ["/v1/hosts/enroll"]


def test_an_existing_card_is_checked_again_and_nothing_is_installed(house):
    me._computers["bedroom"] = {"name": "Bedroom", "host": HOST, "user": "olduser", "hostname": "bedroom"}
    me._status["bedroom"] = {"ok": False, "ssh": False, "error": "the key is refused", "ts": 1.0}
    house.state["roles"] = ["player"]
    r = post(house).json()
    assert r["enroll"]["ok"] and _steps(r)["add"]["detail"] == "checked again" and r["enroll"]["cid"] == "bedroom"
    c = r["computers"][0]
    assert c["user"] == USER and c["status"]["ok"] and c["status"]["roles"] == ["player"]
    assert "former" not in c and "roles_seen" not in c
    assert not [x for x in house.calls if x[0] == "/v1/hosts/run"]       # nothing installed by itself
    saved = json.loads(me.DATA.read_text())["computers"]["bedroom"]
    assert saved["user"] == USER and "former" not in saved and "roles_seen" not in saved


def test_a_reinstalled_computer_at_a_new_address_moves_its_card(house):
    me._computers["bedroom"] = {"name": "Bedroom", "host": "192.168.4.0", "user": USER, "hostname": "bedroom"}
    r = post(house).json()
    assert [c["host"] for c in r["computers"]] == [HOST] and r["computers"][0]["id"] == "bedroom"


@pytest.mark.parametrize("pw", [PW, PLAIN])
@pytest.mark.parametrize("card", [True, False])
def test_the_password_is_in_no_file_log_or_answer(house, caplog, capfd, tmp_path, pw, card):
    caplog.set_level(logging.DEBUG)
    if card:
        me._computers["bedroom"] = {"name": "Bedroom", "host": HOST, "user": USER}
    answers = [post(house, pw).text]
    house.state["ok"] = False
    answers.append(post(house, pw).text)
    answers.append(post(house, pw, user="Bad").text)
    answers.append(house.get("/api/computers", headers=HOUSE).text)
    for a in answers:
        no_leak(a, pw, "answer")
    no_leak(caplog.text, pw, "log")
    no_leak("".join(capfd.readouterr()), pw, "stdout/stderr")
    assert me.DATA.is_file()                                          # the card was written: the scan below sees it
    for p in tmp_path.rglob("*"):
        if p.is_file():
            no_leak(p.read_bytes(), pw, p)
    no_leak(me._computers, pw, "cards")
    no_leak(me._status, pw, "status")


RADIO = "usb-ITead_Sonoff_Zigbee_3.0_USB_Dongle_Plus_abc-if00-port0"


def _steps(r):
    return {s["step"]: s for s in r["enroll"]["steps"]}


def test_a_thread_radio_gets_the_group_step_and_the_thread_offer(house, monkeypatch):
    monkeypatch.setattr(me, "_mod", lambda p: object() if p == "thread" else None)
    house.state["serials"] = [RADIO]
    r = post(house).json()
    s = _steps(r)
    assert r["enroll"]["ok"] and [x["step"] for x in r["enroll"]["steps"]][-3:] == ["add", "group", "thread"]
    assert s["group"]["ok"] and s["group"]["detail"] == "added to {0}" and s["group"]["args"] == ["dialout"]
    assert s["thread"]["ok"] and s["thread"]["args"] == [RADIO] and s["thread"]["detail"].startswith("ready to install")
    assert ("/v1/hosts/serial-group", {"host": HOST, "user": USER, "radios": [RADIO]}) in house.calls
    assert not [x for x in house.calls if x[0] == "/v1/hosts/run"]       # the role itself is not installed
    assert r["computers"][0]["radios"][0]["name"] == RADIO and r["computers"][0]["status"]["serials"] == [RADIO]


def test_without_a_radio_a_clear_reason_and_no_group_step(house, monkeypatch):
    monkeypatch.setattr(me, "_mod", lambda p: object() if p == "thread" else None)
    r = post(house).json()
    s = _steps(r)
    assert r["enroll"]["ok"] and "group" not in s
    assert not s["thread"]["ok"] and s["thread"]["note"] and s["thread"]["detail"] == "no Thread radio found: plug it in, then Check again"
    assert not [x for x in house.calls if x[0] == "/v1/hosts/serial-group"]


def test_a_failed_group_step_says_so_and_the_computer_is_added_anyway(house, monkeypatch):
    monkeypatch.setattr(me, "_mod", lambda p: object() if p == "thread" else None)
    house.state["serials"] = [RADIO]
    house.state["group"] = {"state": "failed", "groups": ["dialout"], "error": "usermod: failed"}
    r = post(house).json()
    s = _steps(r)
    assert r["enroll"]["ok"] and r["computers"]
    assert not s["group"]["ok"] and s["group"]["detail"] == "could not add the user to {0}"
    assert not s["thread"]["ok"] and s["thread"]["detail"] == "the user cannot open {0} yet" and s["thread"]["args"] == [RADIO]


def test_several_serial_devices_or_no_thread_plug_in_give_the_reason(house, monkeypatch):
    house.state["serials"] = ["usb-FTDI_A-if00", "usb-Prolific_B-if00"]
    monkeypatch.setattr(me, "_mod", lambda p: object() if p == "thread" else None)
    s = _steps(post(house).json())
    assert s["group"]["ok"] and s["thread"]["detail"].startswith("several serial devices")
    monkeypatch.setattr(me, "_mod", lambda p: None)
    s = _steps(post(house).json())
    assert s["thread"]["detail"] == "the plug-in thread is off: turn it on, then Install"


@pytest.mark.skipif(os.getgid() == 0, reason="as root the test device belongs to group root, which the helper never adds a user to")
def test_the_helper_adds_the_user_to_the_group_of_the_serial_device(box, monkeypatch):
    import grp
    dev = box["tmp"] / "dev"
    dev.mkdir()
    (dev / "ttyACM0").write_text("")
    (dev / RADIO).symlink_to(dev / "ttyACM0")
    group = grp.getgrgid(os.getgid()).gr_name
    rb = box["rbin"]
    (rb / "id").write_text("#!/bin/sh\necho users sudo\n")
    (rb / "usermod").write_text(f'#!/bin/sh\necho "usermod $*" >> "{box["log"]}"\n')
    (rb / "usermod").chmod(0o755)
    seen = []

    def fake_key_ssh(cfg, host, user, shell, script="", timeout=0):
        seen.append((host, user, shell, script))
        import subprocess
        r = subprocess.run(["sh", "-s"], input=script.replace("/dev/serial/by-id/", f"{dev}/"), capture_output=True, text=True,
                           env={"PATH": f"{rb}:{os.environ['PATH']}"})
        return r.returncode, r.stdout, r.stderr
    monkeypatch.setattr(helper, "key_ssh", fake_key_ssh)
    out = helper.post_hosts_serial_group(box["cfg"], {"host": HOST, "user": USER, "radios": [RADIO, "usb-missing-if00"]})[1]
    assert out["state"] == "added" and out["groups"] == [group], out
    assert out["devices"] == [{"name": RADIO, "group": group}, {"name": "usb-missing-if00", "group": ""}]
    assert f"usermod -aG {group} {USER}" in box["log"].read_text()
    assert "sudo -n" in seen[0][2]                                        # as root, with the house's key
    (rb / "id").write_text(f"#!/bin/sh\necho fraddy {group}\n")
    assert helper.post_hosts_serial_group(box["cfg"], {"host": HOST, "user": USER, "radios": [RADIO]})[1]["state"] == "same"
    for bad in ({"radios": ["../../etc/passwd"]}, {"radios": []}, {"radios": "x"}, {"host": "8.8.8.8"}, {"user": "Bad"},
                {"radios": ["a'b"]}):
        with pytest.raises(helper.HttpError):
            helper.post_hosts_serial_group(box["cfg"], {"host": HOST, "user": USER, "radios": [RADIO], **bad})
    assert helper.ROUTES[("POST", "/v1/hosts/serial-group")] is helper.post_hosts_serial_group


def test_the_add_row_is_address_user_password_add_cancel():
    js = (REPO / "plugins" / "tools" / "computers" / "ui.js").read_text(encoding="utf-8")
    row = js[js.index('class="row pc-addrow"'):js.index("data-adding-off", js.index('class="row pc-addrow"'))]
    assert "pc-newname" not in js and "flex-wrap:nowrap" in row
    assert row.index("pc-host") < row.index("${credFields(") < row.index("data-add>")
    assert re.search(r'class="pc-pass" type="password"[^>]*autocomplete="off"[^>]*width:150px', js)
    assert "data-setup=" in js                                           # a found computer opens the row with its address


def test_the_password_has_a_show_hide_toggle_kept_nowhere():
    js = (REPO / "plugins" / "tools" / "computers" / "ui.js").read_text(encoding="utf-8")
    ru = json.loads((REPO / "plugins" / "tools" / "computers" / "i18n.json").read_text(encoding="utf-8"))["ru"]
    cred = js[js.index("const credFields"):js.index("const masked")]
    assert re.search(r'class="pc-pass" type="password"[^>]*>\s*<button type="button" class="dlg-btn" data-show[^>]*>\$\{esc\(i18n\(\'Show\'\)\)\}</button>', cred)
    toggle = js[js.index("querySelectorAll('[data-show]')"):]
    toggle = toggle[:toggle.index("});") + 3]
    assert "f.type = 'text'" in toggle and "i18n('Hide')" in toggle and "masked(f)" in toggle
    assert "draw(" not in toggle                                          # no redraw, nothing saved
    assert "f.type = 'password'" in js[js.index("const masked"):js.index("const IPV4")]
    enroll = js[js.index("const enroll = async"):js.index("act('[data-add]'")]
    assert enroll.count("masked(pass)") == 2                             # masked again after a try and after a refused one
    assert not re.search(r"localStorage|sessionStorage|setAttribute\(\s*'type'|dataset\.show", js)
    assert "help: [" in js and "sel: '[data-show]', title: 'Show'" in js
    text = re.search(r"sel: '\[data-show\]', title: 'Show', text: '((?:[^'\\]|\\.)*)'", js).group(1)
    assert not [w for w in ("Show", "Hide", text) if w not in ru]
    assert all(ord(ch) < 128 for ch in js)


def test_a_card_kept_under_a_host_name_asks_for_the_address():
    js = (REPO / "plugins" / "tools" / "computers" / "ui.js").read_text(encoding="utf-8")
    form = js[js.index("const enrollForm"):js.index("const enrollSteps")]
    assert "IPV4.test(host" in form and 'class="pc-ehost"' in form
    assert "querySelector('.pc-ehost')" in js and "address" in json.loads(
        (REPO / "plugins" / "tools" / "computers" / "i18n.json").read_text(encoding="utf-8"))["ru"]


def test_a_device_of_the_root_group_adds_no_group(box, monkeypatch):
    import grp
    owned = next((p for p in ("/etc/passwd", "/etc/hostname", "/dev/null") if os.path.exists(p) and os.stat(p).st_gid == 0), None)
    if owned is None or grp.getgrgid(0).gr_name != "root":
        pytest.skip("no file of the root group here")
    dev = box["tmp"] / "dev"
    dev.mkdir()
    (dev / RADIO).symlink_to(owned)
    rb = box["rbin"]
    (rb / "id").write_text("#!/bin/sh\necho users sudo\n")
    (rb / "usermod").write_text(f'#!/bin/sh\necho "usermod $*" >> "{box["log"]}"\n')
    (rb / "usermod").chmod(0o755)

    def fake_key_ssh(cfg, host, user, shell, script="", timeout=0):
        import subprocess
        r = subprocess.run(["sh", "-s"], input=script.replace("/dev/serial/by-id/", f"{dev}/"), capture_output=True, text=True,
                           env={"PATH": f"{rb}:{os.environ['PATH']}"})
        return r.returncode, r.stdout, r.stderr
    monkeypatch.setattr(helper, "key_ssh", fake_key_ssh)
    out = helper.post_hosts_serial_group(box["cfg"], {"host": HOST, "user": USER, "radios": [RADIO]})[1]
    assert out["state"] == "nogroup" and out["groups"] == [] and out["devices"] == [{"name": RADIO, "group": "root"}], out
    assert not box["log"].exists() or "usermod" not in box["log"].read_text()


def test_the_page_has_the_fields_and_the_words():
    js = (REPO / "plugins" / "tools" / "computers" / "ui.js").read_text(encoding="utf-8")
    ru = json.loads((REPO / "plugins" / "tools" / "computers" / "i18n.json").read_text(encoding="utf-8"))["ru"]
    assert 'class="pc-pass" type="password"' in js and "data-enroll" in js and "'/api/computers/enroll'" in js
    assert "data-former-off" not in js and "Install again" not in js       # servers go back by hand
    import re
    new = ["User", "Password", "Connect and set up access", "Access set up", "Access not set up", "Close",
           "Give the user and the password", "Setting up...",
           "Set up access", "Access to the serial port", "not a computer of the house: {0}",
           "no Thread radio found: plug it in, then Check again", "added to {0}", "in {0} already",
           "ready to install: Install on Thread border router (radio {0})", "the user cannot open {0} yet",
           "several serial devices: pick the radio on the card ({0}), then Install", "the plug-in thread is off: turn it on, then Install",
           "the user or the password is wrong", "sudo refused the password", "visudo refused the line: nothing changed",
           "too many tries for this address: try again in {0} min", "the house's key is still refused", "checked again",
           "ssh failed", "sudo failed", "failed", "{0} is not in this checkout", "the old key removed; {0}", "not known before; {0}"]
    assert not [w for w in new if w not in ru]
    steps = re.search(r"const STEPS = \{(.*?)\};", js, re.S).group(1)
    assert not [w for w in re.findall(r": '((?:[^'\\]|\\.)*)'", steps) if w.replace("\\'", "'") not in ru]
    assert all(ord(ch) < 128 for ch in js)
