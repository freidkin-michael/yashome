package com.yash.home

import android.content.Context
import android.content.Intent
import android.content.res.Configuration
import android.graphics.drawable.ColorDrawable
import android.net.Uri
import android.net.http.SslError
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.webkit.ConsoleMessage
import android.webkit.CookieManager
import android.webkit.RenderProcessGoneDetail
import android.webkit.SslErrorHandler
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebStorage
import android.webkit.WebView
import android.webkit.WebViewClient
import android.webkit.WebViewDatabase
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import org.json.JSONObject
import java.io.ByteArrayInputStream
import java.util.concurrent.Executors

/** A plug-in's page of the dashboard ("/?app=<id>", listed for this phone in /api/family/me/ui "pages") in a WebView with the
 *  phone's own key. The key goes to the loaded page by evaluateJavascript, never into an address. The WebView loads the house's
 *  own origin only; what it needs without a key of its own is fetched by HomeApi.page, where no redirect is followed. */
class PageActivity : AppCompatActivity() {
    companion object {
        const val EXTRA_ID = "page_id"
        const val EXTRA_LABEL = "page_label"
        private const val BACK_WAIT_MS = 500L
        private const val CHECK_GAP_MS = 10_000L
        private val ID = Regex("[a-z][a-z0-9_-]{0,31}")
        private val DROPPED = setOf("content-encoding", "content-length", "transfer-encoding", "set-cookie", "location")
        private val ICONS = mapOf("check" to R.drawable.pg_check, "archive" to R.drawable.pg_archive, "chart" to R.drawable.pg_chart,
            "map" to R.drawable.pg_map, "home" to R.drawable.pg_home, "people" to R.drawable.pg_people, "heart" to R.drawable.pg_heart,
            "shield" to R.drawable.pg_shield, "chat" to R.drawable.pg_chat, "puzzle" to R.drawable.pg_puzzle)

        fun icon(name: String): Int = ICONS[name] ?: R.drawable.pg_puzzle

        /** The pages the house lists for this phone; none from an older house, or when the house's address has a path. */
        fun list(ctx: Context, ui: JSONObject): List<Page> = if (HomeApi.origin(ctx).isEmpty()) emptyList() else listed(ui)

        private fun listed(ui: JSONObject): List<Page> {
            val a = ui.optJSONArray("pages") ?: return emptyList()
            return (0 until a.length()).mapNotNull { a.optJSONObject(it) }.filter { ID.matches(it.optString("id")) }
                .map { Page(it.optString("id"), it.optString("label").ifEmpty { it.optString("id") }, it.optString("icon")) }
        }
    }

    data class Page(val id: String, val label: String, val icon: String)

    private enum class St { CONNECTING, SHOWN, UNREACHED, REFUSED, NOT_YOURS, NO_VIEW }

    private val main = Handler(Looper.getMainLooper())
    private val io = Executors.newSingleThreadExecutor()
    private lateinit var root: FrameLayout
    private lateinit var panel: LinearLayout
    private lateinit var words: TextView
    private lateinit var again: Button
    private var web: WebView? = null
    private var serial = 0                                        // the number of the WebView now; a late answer of an older one is dropped
    @Volatile private var st = St.CONNECTING                      // also read on the WebView's threads
    private var id = ""
    private var origin = ""                                       // read together with the key, once per WebView
    private var key = ""
    private var backAsked = false
    private var checkedAt = 0L
    private var checking = false
    private var checkQueued = false
    private var seenOnce = false

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
    private fun lang() = resources.configuration.locales[0].language
    private fun theme() = if (resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK == Configuration.UI_MODE_NIGHT_YES) "dark" else "light"

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        id = intent.getStringExtra(EXTRA_ID).orEmpty()
        if (!ID.matches(id)) { finish(); return }
        words = TextView(this).apply { textSize = 16f; gravity = Gravity.CENTER }
        again = Button(this).apply { text = getString(R.string.nfcw_retry); setOnClickListener { open() } }
        panel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER; setPadding(dp(24), dp(24), dp(24), dp(24))
            addView(words, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
            addView(again, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { topMargin = dp(16) })
        }
        root = FrameLayout(this).apply { addView(panel, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT)) }
        setContentView(root)
        colours()
        PageStore.current = this
        open()
    }

    override fun onStart() {
        super.onStart()
        web?.onResume()
        if (seenOnce && (st == St.SHOWN || st == St.CONNECTING)) check()       // back on the screen: may this phone still see it
        seenOnce = true
    }

    override fun onStop() { web?.onPause(); super.onStop() }

    override fun onDestroy() {
        main.removeCallbacksAndMessages(null)
        io.shutdownNow()
        dropWeb()
        if (PageStore.current === this) { PageStore.current = null; PageStore.clear(this) }      // else a newer page is open: its close clears
        super.onDestroy()
    }

    /** Rotation and light / dark keep the page: its scroll and a typed text stay. */
    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        colours()
        if (st == St.SHOWN) web?.evaluateJavascript("window.yashApp && window.yashApp({theme: " + JSONObject.quote(theme()) + "})", null)
    }

    private fun colours() {
        Header.apply(this, intent.getStringExtra(EXTRA_LABEL))
        supportActionBar?.setBackgroundDrawable(ColorDrawable(getColor(R.color.brand_bar)))
        window.statusBarColor = getColor(R.color.brand_bar)
        window.navigationBarColor = getColor(R.color.brand_background)
        root.setBackgroundColor(getColor(R.color.brand_background))
        words.setTextColor(getColor(R.color.brand_text))
    }

    /** The page anew: a fresh WebView with the address and the key as they are stored now. */
    private fun open() {
        dropWeb()
        val (o, k) = HomeApi.home(this)
        if (o.isEmpty() || k.isEmpty()) { finish(); return }
        origin = o; key = k
        PageStore.clear(this)
        val w = try { WebView(this) } catch (e: Exception) { show(St.NO_VIEW); return }      // no WebView on this phone, or it is being updated
        PageStore.opened(this)
        web = w
        setUp(w)
        show(St.CONNECTING)
        root.addView(w, 0, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
        w.loadUrl("$origin/?app=$id&lang=" + Uri.encode(lang()))
    }

    @android.annotation.SuppressLint("SetJavaScriptEnabled")
    private fun setUp(w: WebView) {
        WebView.setWebContentsDebuggingEnabled(false)
        CookieManager.getInstance().setAcceptCookie(false)
        w.isSaveEnabled = false
        w.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true                              // the dashboard keeps its screen choices there; cleared with the page
            allowFileAccess = false
            allowContentAccess = false
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            cacheMode = WebSettings.LOAD_NO_CACHE
            setSupportMultipleWindows(false)
            javaScriptCanOpenWindowsAutomatically = false
        }
        w.setBackgroundColor(getColor(R.color.brand_background))
        w.webViewClient = Client(serial, origin, key)
        w.webChromeClient = object : WebChromeClient() {          // the page's confirm() works; permissions stay denied (the default)
            override fun onConsoleMessage(m: ConsoleMessage) = true                              // nothing of the page reaches logcat
        }
        w.setDownloadListener { _, _, _, _, _ -> refusedHere() }
    }

    private fun dropWeb() {
        serial++
        backAsked = false
        web?.let { it.stopLoading(); root.removeView(it); it.destroy() }
        web = null
    }

    private fun refusedHere() { Toast.makeText(this, R.string.page_refused, Toast.LENGTH_SHORT).show() }

    private fun show(s: St) {
        st = s
        web?.visibility = if (s == St.SHOWN) View.VISIBLE else View.INVISIBLE
        panel.visibility = if (s == St.SHOWN) View.GONE else View.VISIBLE
        again.visibility = if (s == St.UNREACHED) View.VISIBLE else View.GONE
        words.setText(when (s) {
            St.UNREACHED -> R.string.page_unreached
            St.REFUSED -> R.string.bad_token
            St.NOT_YOURS -> R.string.page_not_yours
            St.NO_VIEW -> R.string.page_no_view
            else -> R.string.connecting
        })
    }

    /** The end of this page for this phone: its key is refused, or the page is not listed for it any more. */
    private fun close(s: St) { dropWeb(); show(s); PageStore.clear(this) }

    /** What a WebView found out (any thread). The first of "not reached" and "refused" stays until Try again. */
    private fun tell(n: Int, s: St) {
        main.post {
            if (n != serial || isDestroyed || (st != St.CONNECTING && st != St.SHOWN)) return@post
            if (s == St.REFUSED) close(s) else { web?.stopLoading(); show(s) }
        }
    }

    /** The stored address or key is another one than this page was opened with (a new pairing). */
    fun stale(): Boolean {
        val (o, k) = HomeApi.home(this)
        return key.isNotEmpty() && (o != origin || k != key)
    }

    /** The page of an old pairing stops at once and closes. */
    fun leave() { dropWeb(); finish() }

    /** Asks the house whether this page is still this phone's: one at a time, at least CHECK_GAP_MS apart; a request in between
     *  runs once at the end of the gap (a phone with few rights always gets some 403s at the start of the page). */
    private fun check() {
        if (checkQueued || isDestroyed) return
        val wait = if (checkedAt == 0L) 0L else checkedAt + CHECK_GAP_MS - SystemClock.elapsedRealtime()
        if (checking || wait > 0) {
            checkQueued = true
            main.postDelayed({ checkQueued = false; check() }, wait.coerceAtLeast(200L))
            return
        }
        if (st != St.CONNECTING && st != St.SHOWN) return
        checking = true; checkedAt = SystemClock.elapsedRealtime()
        val n = serial; val app = applicationContext; val l = lang()
        io.execute {
            val end = try { if (listed(HomeApi.ui(app, l)).any { it.id == id }) null else St.NOT_YOURS }
                catch (e: HomeApi.ApiError) { if (e.code == 401) St.REFUSED else null }
                catch (e: Exception) { null }                     // no connection says nothing about rights
            main.post {
                checking = false
                if (end != null && n == serial && !isDestroyed) close(end)
            }
        }
    }

    /** Back: what is open in the page, then the page's own history, then the app. A page that does not answer holds nobody. */
    @Deprecated("the page closes its window first")
    override fun onBackPressed() {
        val w = web
        if (w == null || st != St.SHOWN) { finish(); return }
        if (backAsked) return
        backAsked = true
        val n = serial
        val leave = Runnable {
            if (n == serial && backAsked) { backAsked = false; if (w.canGoBack()) w.goBack() else finish() }
        }
        main.postDelayed(leave, BACK_WAIT_MS)
        w.evaluateJavascript("window.yashAppBack ? window.yashAppBack() : false") { r ->
            if (n == serial && backAsked) {
                main.removeCallbacks(leave)
                if (r != "true") leave.run()
                backAsked = false
            }
        }
    }

    private fun originOf(u: Uri): String {
        val s = u.scheme.orEmpty().lowercase()
        return s + "://" + u.host.orEmpty().lowercase() + ":" + if (u.port > 0) u.port else if (s == "https") 443 else 80
    }

    /** One WebView's rules: its number, the house it belongs to, and the key that goes only there. */
    private inner class Client(private val n: Int, private val origin: String, private val key: String) : WebViewClient() {
        private val house = originOf(Uri.parse(origin))

        private fun own(u: Uri) = u.userInfo == null && originOf(u) == house
        private fun isPage(u: Uri) = own(u) && u.path == "/" && u.getQueryParameter("app") == id
        private fun isApi(u: Uri) = u.path.orEmpty().startsWith("/api/")
        /** Without it there is no page: the document, and a script or style while the document loads. Later ones are a plug-in's
         *  own: the page says "No connection" and loads itself again (web/js/12-apppage.js). */
        private fun needed(r: WebResourceRequest) = r.isForMainFrame ||
            (st == St.CONNECTING && !isApi(r.url) && r.url.path.orEmpty().let { it.endsWith(".js") || it.endsWith(".css") })

        /** Runs on a WebView thread, where an exception would end the app: all of it is inside the one try. */
        override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? {
            try {
                val u = request.url
                if (u.scheme == "data" || u.scheme == "blob") return null
                if (!own(u) || (request.isForMainFrame && !(isPage(u) && request.method == "GET"))) return answer(null, 404)
                // the page's own calls carry the key already: they go as they are
                if (request.method != "GET" || request.requestHeaders.keys.any { it.equals("Authorization", ignoreCase = true) }) return null
                val r = HomeApi.page(origin, u.toString(), key, request.requestHeaders)
                val c = r.code
                when {
                    c in 200..299 -> {}
                    c in 400..499 && !request.isForMainFrame -> refusal(u, c)
                    needed(request) -> tell(n, St.UNREACHED)
                }
                return answer(r, c)
            } catch (e: Exception) {
                Prefs.logEvent(applicationContext, "page: ${e.javaClass.simpleName}")          // the class only: a message may hold the address
                if (needed(request)) tell(n, St.UNREACHED)
                return answer(null, 502)
            }
        }

        /** The only place that makes a WebResourceResponse: it throws on a 3xx, on a status outside 100-599 and on an empty or
         *  non-ASCII phrase (HTTP/2 has none), so none of them gets there. A redirect is neither followed nor passed on. */
        private fun answer(r: okhttp3.Response?, code: Int): WebResourceResponse {
            val status = if (code in 200..299 || code in 400..599) code else 502
            val said = r?.message.orEmpty().trim().takeIf { t -> status == code && t.isNotEmpty() && t.all { it in ' '..'~' } }
            val phrase = said ?: if (code in 300..399) "Refused" else if (status < 400) "OK" else "Error"
            if (r == null || status !in 200..299) {
                r?.close()
                return WebResourceResponse("text/plain", "utf-8", status, phrase, emptyMap(), ByteArrayInputStream(ByteArray(0)))
            }
            val type = r.body?.contentType()
            val head = LinkedHashMap<String, String>()
            for (name in r.headers.names()) if (name.lowercase() !in DROPPED) head[name] = r.headers(name).joinToString(", ")   // a second CSP counts too
            return WebResourceResponse(if (type == null) "application/octet-stream" else type.type + "/" + type.subtype, type?.charset()?.name(),
                status, phrase, head, r.body?.byteStream() ?: ByteArrayInputStream(ByteArray(0)))
        }

        /** 401: the house does not know this key any more. 403: a right was missing, perhaps the page's own: the house is asked. */
        private fun refusal(u: Uri, code: Int) {
            if (!own(u) || !isApi(u)) return
            if (code == 401) tell(n, St.REFUSED)
            if (code == 403) main.post { if (n == serial) check() }
        }

        override fun onReceivedHttpError(view: WebView, request: WebResourceRequest, errorResponse: WebResourceResponse) {
            if (!request.isForMainFrame) refusal(request.url, errorResponse.statusCode)
        }

        override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
            if (request.isForMainFrame) tell(n, St.UNREACHED)
        }

        override fun onReceivedSslError(view: WebView, handler: SslErrorHandler, error: SslError) { handler.cancel() }

        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            val u = request.url
            if (if (request.isForMainFrame) isPage(u) else own(u)) return false
            if (!request.isForMainFrame) return true
            val out = u.scheme == "https" && !own(u) && u.userInfo == null && !u.host.isNullOrEmpty() && request.hasGesture()
                && !u.toString().contains(key) && !Uri.decode(u.toString()).contains(key)
            try {
                if (out) startActivity(Intent(Intent.ACTION_VIEW, u).addCategory(Intent.CATEGORY_BROWSABLE)) else refusedHere()
            } catch (e: Exception) { refusedHere() }              // no browser on this phone
            return true
        }

        /** The page loads itself anew when it lost the house: hidden again until it has its key. */
        override fun onPageStarted(view: WebView, url: String, favicon: android.graphics.Bitmap?) {
            if (n == serial && st == St.SHOWN) show(St.CONNECTING)
        }

        override fun onPageFinished(view: WebView, url: String) {
            if (n != serial || st != St.CONNECTING) return
            if (!isPage(Uri.parse(url))) { tell(n, St.UNREACHED); return }
            val o = "{key: " + JSONObject.quote(key) + ", theme: " + JSONObject.quote(theme()) + "}"
            view.evaluateJavascript("window.yashApp ? window.yashApp($o) : false") { r ->
                if (n == serial && st == St.CONNECTING) show(if (r == "true") St.SHOWN else St.UNREACHED)       // another page: a proxy's, an older house's
            }
        }

        override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
            if (n == serial) { dropWeb(); show(St.UNREACHED) }
            return true
        }
    }
}

/** What the WebView keeps on disk goes when a page closes, before one opens, on a refusal, on a new pairing, and at the next start of
 *  the app when it was killed with a page open (a flag in the plain preferences says so; no secret in it). */
object PageStore {
    private const val OPENED = "page_opened"
    /** The page on the screen (main thread only); taken back in its onDestroy. */
    var current: PageActivity? = null

    private fun sp(ctx: Context) = ctx.getSharedPreferences("yash", Context.MODE_PRIVATE)

    fun opened(ctx: Context) { sp(ctx).edit().putBoolean(OPENED, true).commit() }

    /** Main thread. A phone without a WebView has nothing to clear. */
    fun clear(ctx: Context) {
        val app = ctx.applicationContext
        try {
            WebStorage.getInstance().deleteAllData()
            CookieManager.getInstance().apply { removeAllCookies(null); flush() }
            WebViewDatabase.getInstance(app).clearFormData()
            WebView(app).apply { clearCache(true); clearHistory(); destroy() }
            sp(app).edit().remove(OPENED).apply()
        } catch (e: Exception) { Prefs.logEvent(app, "page data not cleared: ${e.javaClass.simpleName}") }
    }

    /** The app starts: the leftovers of a page whose process was killed. */
    fun sweep(ctx: Context) { if (current == null && sp(ctx).getBoolean(OPENED, false)) clear(ctx) }

    /** The stored address or key was replaced or lost (HomeApi, any thread, also inside its lock): only posts. A page opened
     *  meanwhile with the new key stays; one of the old key closes, and its data goes. */
    fun pairingChanged(ctx: Context) {
        val app = ctx.applicationContext ?: ctx
        Handler(Looper.getMainLooper()).post {
            val p = current
            if (p != null && !p.stale()) return@post
            p?.leave()
            if (sp(app).getBoolean(OPENED, false)) clear(app)
        }
    }
}
