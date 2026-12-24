"""The app's side of a plug-in's page (PageActivity, PageStore, HomeApi.page, the menu), read as text: there are no Android tools
here. What a phone does with it is the operator's list in the app's README."""
import json
import pathlib
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

import app as core  # noqa: F401  loads the plug-ins

me = sys.modules["yashome_plugins.family"]
REPO = pathlib.Path(__file__).resolve().parents[2]
APP = pathlib.Path(me.__file__).parent / "app" / "app"
SRC = APP / "src" / "main" / "java" / "com" / "yash" / "home"
RES = APP / "src" / "main" / "res"
ANDROID = "{http://schemas.android.com/apk/res/android}"
ICONS = ("check", "archive", "chart", "map", "home", "people", "heart", "shield", "chat", "puzzle")


def _kt(name):
    return (SRC / name).read_text(encoding="utf-8")


def _code(name):
    """The source without its comments: a word in a comment proves nothing."""
    return re.sub(r"/\*.*?\*/|(?<![:\"])//[^\n]*", "", _kt(name), flags=re.S)


def _body(src, head):
    """The text of the function that starts with head, braces included."""
    at = src.index(head)
    start = src.index("{", at)
    depth = 0
    for i in range(start, len(src)):
        depth += {"{": 1, "}": -1}.get(src[i], 0)
        if depth == 0:
            return src[start:i + 1]
    raise AssertionError("no end of " + head)


def test_the_webview_is_shut():
    src = _code("PageActivity.kt")
    for line in ("allowFileAccess = false", "allowContentAccess = false", "WebSettings.MIXED_CONTENT_NEVER_ALLOW",
                 "WebSettings.LOAD_NO_CACHE", "setSupportMultipleWindows(false)", "setWebContentsDebuggingEnabled(false)",
                 "setAcceptCookie(false)", "isSaveEnabled = false", "domStorageEnabled = true", "javaScriptEnabled = true"):
        assert line in src, line
    assert "addJavascriptInterface" not in src and "proceed(" not in src
    assert "handler.cancel()" in _body(src, "fun onReceivedSslError")
    assert re.search(r"onConsoleMessage\(m: ConsoleMessage\) = true", src)
    assert "setDownloadListener" in src and "refusedHere()" in src[src.index("setDownloadListener"):][:80]
    # a phone without a WebView, and a render process that died, end in a sentence
    assert re.search(r"try \{ WebView\(this\) \} catch \(e: Exception\) \{ show\(St\.NO_VIEW\)", src)
    gone = _body(src, "fun onRenderProcessGone")
    assert "St.UNREACHED" in gone and "return true" in gone


def test_the_key_goes_nowhere_but_to_the_house_and_the_page():
    src = _code("PageActivity.kt")
    loads = re.findall(r"loadUrl\(.*", src)
    assert loads == ['loadUrl("$origin/?app=$id&lang=" + Uri.encode(lang()))']
    logs = re.findall(r"(?:logEvent|Log\.\w+)\(.*", src)
    assert len(logs) == 2
    for call in logs:
        assert not re.search(r"\bkey\b|token|\.message|\bu\b|\burl\b", call), call
    dash = _code("DashboardActivity.kt")
    at = dash.index("private fun openPage(p")
    extras = re.findall(r"putExtra\(([^()]*)\)", dash[at:at + 260])
    assert extras == ["PageActivity.EXTRA_ID, p.id", "PageActivity.EXTRA_LABEL, p.label"] and "putExtra" not in src
    assert src.count("JSONObject.quote(key)") == 1 and "evaluateJavascript" in src
    assert "?token=" not in src + _code("HomeApi.kt") and "token=" not in src
    out = _body(src, "fun shouldOverrideUrlLoading")
    assert all(x in out for x in ('u.scheme == "https"', "!own(u)", "u.userInfo == null", "hasGesture()", "!u.toString().contains(key)"))
    page = _body(_code("HomeApi.kt"), "fun page(")
    assert "require(" in page and page.index("require(") < page.index('"Bearer $key"') < page.index("straight.newCall")
    assert re.findall(r'k\.equals\("([^"]+)"', page) == ["Accept", "Range"]


def test_no_redirect_is_followed_and_every_answer_is_mapped():
    api, src = _code("HomeApi.kt"), _code("PageActivity.kt")
    assert re.search(r"val straight by lazy \{ http\.newBuilder\(\)\.followRedirects\(false\)\.followSslRedirects\(false\)\.build\(\)", api)
    answer = _body(src, "private fun answer(")
    assert src.count("WebResourceResponse(") == answer.count("WebResourceResponse(") == 2
    assert "code in 200..299 || code in 400..599) code else 502" in answer          # a 3xx, a 1xx and a strange status: 502
    assert 'if (code in 300..399) "Refused" else if (status < 400) "OK" else "Error"' in answer
    assert "t.isNotEmpty() && t.all { it in ' '..'~' }" in answer and "r?.close()" in answer
    assert '"application/octet-stream"' in answer and 'joinToString(", ")' in answer
    dropped = re.search(r"DROPPED = setOf\((.*?)\)", src).group(1)
    assert set(re.findall(r'"([^"]+)"', dropped)) == {"content-encoding", "content-length", "transfer-encoding", "set-cookie", "location"}


def test_the_request_hook_cannot_throw():
    src = _code("PageActivity.kt")
    hook = _body(src, "fun shouldInterceptRequest")
    inner = hook[1:-1].strip()
    assert inner.startswith("try {") and inner.count("try {") == 1
    tried = _body(inner, "try {")
    rest = inner[len("try ") + len(tried):].strip()
    assert rest.startswith("catch (e: Exception) {") and rest.endswith("}")
    assert _body(rest, "catch (e: Exception)") == rest[rest.index("{"):]             # nothing after the catch
    assert "tell(n, St.UNREACHED)" in rest and "return answer(null, 502)" in rest and "e.javaClass.simpleName" in rest
    assert "return answer(null, 404)" in tried                                       # another origin
    assert tried.index("!own(u)") < tried.index("HomeApi.page(") and '"Authorization"' in tried
    tell = _body(src, "private fun tell(")
    assert "main.post" in tell and "n != serial" in tell                             # a late answer of an older WebView


def test_the_states_of_a_page():
    src = _code("PageActivity.kt")
    show = _body(src, "private fun show(")
    for s, word in (("UNREACHED", "page_unreached"), ("REFUSED", "bad_token"), ("NOT_YOURS", "page_not_yours"), ("NO_VIEW", "page_no_view")):
        assert f"St.{s} -> R.string.{word}" in show
    assert "again.visibility = if (s == St.UNREACHED)" in show and "R.string.nfcw_retry" in src
    refusal = _body(src, "private fun refusal(")
    assert "if (code == 401) tell(n, St.REFUSED)" in refusal and "code == 403" in refusal and "check()" in refusal
    check = _body(src, "private fun check(")
    assert "HomeApi.ui(" in check and "catch (e: Exception) { null }" in check       # no connection is not a missing right
    close = _body(src, "private fun close(")
    assert "dropWeb()" in close and "PageStore.clear(this)" in close
    done = _body(src, "fun onPageFinished")
    assert done.index("isPage(") < done.index("quote(key)") and 'if (r == "true") St.SHOWN else St.UNREACHED' in done
    back = _body(src, "fun onBackPressed")
    assert "yashAppBack" in back and "canGoBack()" in back and "BACK_WAIT_MS" in back
    turn = _body(src, "fun onConfigurationChanged")
    assert "yashApp({theme: " in turn and "colours()" in turn


def test_what_the_webview_kept_is_cleared():
    src, api, dash = _code("PageActivity.kt"), _code("HomeApi.kt"), _code("DashboardActivity.kt")
    clear = _body(src, "fun clear(ctx: Context)")
    for x in ("WebStorage.getInstance().deleteAllData()", "removeAllCookies(null)", "clearCache(true)", "clearFormData()", "clearHistory()",
              "catch (e: Exception)"):
        assert x in clear, x
    assert "PageStore.clear(this)" in _body(src, "override fun onDestroy()")
    opened = _body(src, "private fun open()")
    assert opened.index("PageStore.clear(this)") < opened.index("PageStore.opened(this)") < opened.index("loadUrl")
    paired = _body(src, "fun pairingChanged(")
    assert "Handler(Looper.getMainLooper()).post" in paired and paired.index("post") < paired.index("stale()") < paired.index("clear(app)")
    assert "PageStore.pairingChanged(ctx)" in _body(api, "fun save(") and "PageStore.pairingChanged(ctx)" in _body(api, "private fun prefs(")
    assert "pairingChanged" not in _body(api, "fun adopt(")                          # the same house: a form being typed stays
    assert "PageStore.sweep(this)" in _body(dash, "override fun onStart()")


def test_the_menu_lists_the_pages_of_the_house():
    src, dash = _code("PageActivity.kt"), _code("DashboardActivity.kt")
    assert 'ui.optJSONArray("pages") ?: return emptyList()' in src                   # an older house
    assert "HomeApi.origin(ctx).isEmpty()) emptyList()" in src                       # an address with a path
    menu = _body(dash, "fun onCreateOptionsMenu")
    assert menu.index("pages.forEachIndexed") < menu.index("R.string.settings") and "PageActivity.icon(p.icon)" in menu
    assert "setOptionalIconsVisible(true)" in dash
    load = _body(dash, "private fun load()")
    assert "setPages(listed)" in load and "e.code == 401) setPages(emptyList())" in load
    assert "setPages(listed)" in _body(dash, "private fun saveHome(")
    assert "invalidateOptionsMenu()" in _body(dash, "private fun setPages(")


def test_the_manifest():
    root = ET.parse(APP / "src" / "main" / "AndroidManifest.xml").getroot()
    act = next(a for a in root.iter("activity") if a.get(ANDROID + "name") == ".PageActivity")
    assert act.get(ANDROID + "exported") == "false" and act.get(ANDROID + "windowSoftInputMode") == "adjustResize"
    assert set(act.get(ANDROID + "configChanges").split("|")) == {"orientation", "screenSize", "smallestScreenSize", "screenLayout",
                                                                  "keyboard", "keyboardHidden", "uiMode"}


@pytest.mark.parametrize("name", ICONS)
def test_an_icon(name):
    vec = ET.parse(RES / "drawable" / f"pg_{name}.xml").getroot()
    assert vec.tag == "vector" and all(p.get(ANDROID + "pathData") for p in vec.iter("path")) and vec.find("path") is not None
    src = _code("PageActivity.kt")
    assert f'"{name}" to R.drawable.pg_{name}' in src and "ICONS[name] ?: R.drawable.pg_puzzle" in src
    assert f"`{name}`" in (REPO / "docs" / "plugins.md").read_text(encoding="utf-8").split("## A page in the app")[1]


@pytest.mark.parametrize("folder", ["values", "values-ru", "values-iw"])
def test_the_strings_of_the_app(folder):
    have = {s.get("name"): s.text for s in ET.parse(RES / folder / "strings.xml").getroot().iter("string")}
    for name in ("page_unreached", "page_not_yours", "page_no_view", "page_refused", "bad_token", "connecting", "nfcw_retry"):
        assert have.get(name), name
    used = set(re.findall(r"R\.string\.(\w+)", _kt("PageActivity.kt")))
    assert used <= set(have)
    english = {s.get("name"): s.text for s in ET.parse(RES / "values" / "strings.xml").getroot().iter("string")}
    if folder != "values":
        assert all(have[n] != english[n] for n in used if n.startswith("page_"))


def test_the_sentences_of_the_page_in_both_languages():
    js = (REPO / "web" / "js" / "12-apppage.js").read_text(encoding="utf-8")
    says = re.findall(r"^  \w+: '([^']+)',$", js[js.index("const APP_SAYS"):], flags=re.M)
    assert len(says) == 6
    table = (REPO / "i18n.js").read_text(encoding="utf-8").split("\nconst ENTITY_LABELS")[0]
    out = subprocess.run(["node", "-"], input=table + "\nprocess.stdout.write(JSON.stringify({ru: I18N.ru, he: I18N.he}));",
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr[-500:]
    words = json.loads(out.stdout)
    for text in [s.replace("\\u2026", "\u2026") for s in says] + ["Try again"]:
        assert words["ru"].get(text) and words["he"].get(text), text


def test_plain_ascii_and_a_higher_version():
    for f in ("PageActivity.kt", "HomeApi.kt", "DashboardActivity.kt"):
        assert _kt(f).isascii(), f
    gradle = (APP / "build.gradle.kts").read_text()
    assert int(re.search(r"versionCode = (\d+)", gradle).group(1)) >= 86


def test_the_example_loads_on_an_older_house():
    """docs/plugins.md: its code runs as it is on a core with the list and on one without."""
    doc = (REPO / "docs" / "plugins.md").read_text(encoding="utf-8").split("## A page in the app")[1]
    code = re.search(r"```python\n(.*?)```", doc, flags=re.S).group(1)
    new = type("C", (), {"APP_PAGES": [], "is_admin_request": staticmethod(core.is_admin_request)})
    exec(code, {"core": new})                          # noqa: S102  our own docs
    assert [p["id"] for p in new.APP_PAGES] == ["hello"]
    core._app_page_check(new.APP_PAGES[0])
    exec(code, {"core": type("Old", (), {})})          # noqa: S102
