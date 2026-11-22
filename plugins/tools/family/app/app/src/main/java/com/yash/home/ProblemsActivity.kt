package com.yash.home

import android.content.Intent
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Bundle
import android.text.format.DateUtils
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.swiperefreshlayout.widget.SwipeRefreshLayout
import org.json.JSONObject
import java.text.DateFormat
import java.util.concurrent.Executors

/** The house's problems on an administrator's phone (GET /api/family/me/problems): the open ones, worst and newest first, then
 *  those solved in the last day; a coloured dot per level. A tap opens a problem's card: what, since when, what to do, and its
 *  device's card. A notice's tap comes here with its key (EXTRA_KEY) and opens the problem it names, or says it is no longer open.
 *  Pull down to refresh. */
class ProblemsActivity : AppCompatActivity() {
    companion object {
        const val EXTRA_KEY = "notice_key"

        /** A notice's own address: its PendingIntent differs from every other key's (extras alone do not tell them apart). */
        fun noticeUri(key: String): Uri = Uri.parse("yash-notice://problem/" + Uri.encode(key))
    }

    private val io = Executors.newSingleThreadExecutor()
    private lateinit var swipe: SwipeRefreshLayout
    private lateinit var list: LinearLayout
    private var key = ""                                          // the tapped notice's key until its problem has been shown
    private var card: AlertDialog? = null

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Header.apply(this, getString(R.string.problems_title))
        list = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(12), dp(8), dp(12), dp(24)) }
        swipe = SwipeRefreshLayout(this).apply {
            setColorSchemeColors(getColor(R.color.brand_primary))
            addView(ScrollView(this@ProblemsActivity).apply { addView(list, MATCH_PARENT, WRAP_CONTENT) }, MATCH_PARENT, MATCH_PARENT)
            setOnRefreshListener { load() }
        }
        setContentView(swipe)
        if (savedInstanceState == null) key = intent.getStringExtra(EXTRA_KEY).orEmpty()
        load()
    }

    /** Another notice tapped while this screen is up: its problem now. */
    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        key = intent.getStringExtra(EXTRA_KEY).orEmpty()
        load()
    }

    override fun onDestroy() { io.shutdownNow(); card?.dismiss(); super.onDestroy() }

    @Deprecated("opened from a notice with the app closed: back goes to the app's main screen, not out")
    override fun onBackPressed() {
        if (isTaskRoot) startActivity(Intent(this, DashboardActivity::class.java))
        @Suppress("DEPRECATION") super.onBackPressed()
    }

    private fun load() {
        swipe.isRefreshing = true
        val app = applicationContext
        val k = key
        io.execute {
            var got: JSONObject? = null
            val err: String? = try { got = HomeApi.problems(app, k); null }
                catch (e: HomeApi.ApiError) { if (e.code == 403) getString(R.string.problems_admins) else HomeApi.detail(e) ?: e.message }
                catch (e: Exception) { getString(R.string.offline, e.message ?: e.javaClass.simpleName) }
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                swipe.isRefreshing = false
                val j = got
                if (j != null) show(j, k) else { list.removeAllViews(); list.addView(note(err ?: "")) }
            }
        }
    }

    private fun rows(j: JSONObject): List<JSONObject> = j.optJSONArray("problems")?.let { a -> (0 until a.length()).map { a.getJSONObject(it) } } ?: emptyList()

    private fun show(j: JSONObject, k: String) {
        list.removeAllViews()
        val all = rows(j)
        val focus = j.optJSONObject("focus")
        if (k.isNotEmpty() && k == key) key = ""                  // a refresh does not open the card again
        if (focus != null && !focus.optBoolean("open")) list.addView(banner(getString(R.string.problems_gone)))
        if (all.isEmpty()) list.addView(note(getString(R.string.problems_none)))
        for (p in all) list.addView(rowView(p), LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { bottomMargin = dp(8) })
        val hit = focus?.optString("problem")?.takeIf { it.isNotEmpty() }?.let { f -> all.firstOrNull { it.optString("key") == f } }
        if (hit != null) openProblem(hit)
    }

    private fun levelColour(p: JSONObject) = getColor(when (p.optString("level")) {
        "alert" -> R.color.problem_alert
        "retry" -> R.color.problem_retry
        "warn" -> R.color.problem_warn
        "ok" -> R.color.problem_ok
        else -> R.color.problem_info
    })

    private fun dot(p: JSONObject, size: Int) = View(this).apply {
        background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(levelColour(p)) }
        layoutParams = LinearLayout.LayoutParams(dp(size), dp(size)).apply { marginEnd = dp(12); topMargin = dp(4) }
    }

    private fun whenText(sec: Long): String {
        val ms = sec * 1000
        return DateUtils.formatSameDayTime(ms, System.currentTimeMillis(), DateFormat.SHORT, DateFormat.SHORT).toString()
    }

    private fun sinceLine(p: JSONObject): String =
        if (p.optBoolean("resolved") && p.optLong("until") > 0) getString(R.string.problems_until, whenText(p.optLong("until")))
        else getString(R.string.problems_since, whenText(p.optLong("since")))

    private fun heading(p: JSONObject) = p.optString("name").ifEmpty { p.optString("title") }

    /** One problem in the list: its dot, its name (or what it is about), the house's words, since when and the room. */
    private fun rowView(p: JSONObject): View {
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.TOP; setPadding(dp(12), dp(12), dp(12), dp(12))
            setBackgroundResource(R.drawable.card_bg); isClickable = true; isFocusable = true
            alpha = if (p.optBoolean("resolved")) 0.6f else 1f
            setOnClickListener { openProblem(p) }
        }
        row.addView(dot(p, 12))
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        col.addView(TextView(this).apply { text = heading(p); textSize = 16f; typeface = Typeface.DEFAULT_BOLD; maxLines = 2 })
        col.addView(TextView(this).apply { text = p.optString("text"); textSize = 14f; maxLines = 3; setPadding(0, dp(2), 0, 0) })
        val room = p.optString("room").takeIf { it.isNotEmpty() && !heading(p).contains(it, ignoreCase = true) }
        col.addView(TextView(this).apply {
            text = listOfNotNull(sinceLine(p), room).joinToString("  -  "); textSize = 12f; setTextColor(getColor(R.color.brand_muted))
            setPadding(0, dp(4), 0, 0)
        })
        row.addView(col, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        return row
    }

    /** A problem's card: what, since when (or solved when), what to do, and a way to its device's card. */
    private fun openProblem(p: JSONObject) {
        card?.dismiss()
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(20), dp(8), dp(20), dp(8)) }
        val top = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.TOP }
        top.addView(dot(p, 16))
        top.addView(TextView(this).apply { text = heading(p); textSize = 17f; typeface = Typeface.DEFAULT_BOLD },
            LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        box.addView(top)
        if (p.optBoolean("resolved")) box.addView(TextView(this).apply {
            text = getString(R.string.problems_resolved); textSize = 14f; typeface = Typeface.DEFAULT_BOLD
            setTextColor(getColor(R.color.problem_ok)); setPadding(0, dp(6), 0, 0)
        })
        box.addView(TextView(this).apply { text = p.optString("text"); textSize = 15f; setPadding(0, dp(8), 0, 0) })
        box.addView(TextView(this).apply {
            text = listOfNotNull(sinceLine(p), p.optString("room").ifEmpty { null }).joinToString("  -  ")
            textSize = 13f; setTextColor(getColor(R.color.brand_muted)); setPadding(0, dp(6), 0, 0)
        })
        val hint = p.optString("hint")
        if (hint.isNotEmpty() && !p.optBoolean("resolved")) {
            box.addView(TextView(this).apply {
                text = getString(R.string.problems_hint); textSize = 14f; typeface = Typeface.DEFAULT_BOLD
                setTextColor(getColor(R.color.brand_primary)); setPadding(0, dp(14), 0, dp(2))
            })
            box.addView(TextView(this).apply { text = hint; textSize = 14f })
        }
        val dev = p.optString("device")
        if (dev.isNotEmpty()) box.addView(Button(this).apply {
            text = getString(R.string.problems_device)
            setOnClickListener {
                card?.dismiss()
                startActivity(Intent(this@ProblemsActivity, DashboardActivity::class.java).putExtra(DashboardActivity.EXTRA_DEVICE, dev)
                    .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP))
            }
        }, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(16) })
        card = AlertDialog.Builder(this).setTitle(p.optString("title")).setView(ScrollView(this).apply { addView(box) })
            .setPositiveButton(R.string.close, null).create().also { it.show() }
    }

    private fun note(s: String) = TextView(this).apply {
        text = s; textSize = 15f; gravity = Gravity.CENTER; setTextColor(getColor(R.color.brand_muted)); setPadding(dp(8), dp(32), dp(8), dp(8))
    }

    private fun banner(s: String) = TextView(this).apply {
        text = s; textSize = 15f; typeface = Typeface.DEFAULT_BOLD; setTextColor(getColor(R.color.problem_ok))
        setPadding(dp(8), dp(4), dp(8), dp(12))
    }
}
