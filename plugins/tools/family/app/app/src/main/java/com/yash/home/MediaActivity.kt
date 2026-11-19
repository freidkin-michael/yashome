package com.yash.home

import android.content.Intent
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Spinner
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import org.json.JSONObject

/** The house's Media players (plug-in media): a link played at once on a screen (the house takes it apart), what each
 *  screen plays (Pause, Stop), the films sent lately (Continue), the touchmouse of a screen. Also Share -> Yash!: the
 *  first http(s) address of the shared text plays at once on the only screen or the one picked last, then the
 *  touchmouse of that computer opens (Enter there opens the player's menu: voice, quality, subtitles). */
class MediaActivity : AppCompatActivity() {
    private var screens = listOf<JSONObject>()
    private var recent = listOf<JSONObject>()
    private lateinit var picker: Spinner
    private lateinit var link: EditText
    private lateinit var from: EditText
    private lateinit var watch: Button
    private lateinit var out: TextView
    private lateinit var list: LinearLayout
    private var shared = false
    private val muted = Color.parseColor("#8A93A3")
    private val tick = Handler(Looper.getMainLooper())
    private var busy = false
    private val again = object : Runnable {                // what the screens play, every 5 s while this is open
        override fun run() { if (!busy && !link.hasFocus() && !from.hasFocus()) load(false); tick.postDelayed(this, 5000) }
    }

    override fun onResume() { super.onResume(); tick.postDelayed(again, 5000) }
    override fun onPause() { tick.removeCallbacks(again); super.onPause() }

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
    private val prefs get() = getSharedPreferences("media", MODE_PRIVATE)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        title = getString(R.string.media_title)
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(16), dp(8), dp(16), dp(16)) }
        picker = Spinner(this).apply { contentDescription = getString(R.string.media_screen) }
        root.addView(picker, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        link = EditText(this).apply {
            hint = getString(R.string.media_link); inputType = InputType.TYPE_TEXT_VARIATION_URI; setSingleLine() }
        root.addView(link, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        from = EditText(this).apply { hint = getString(R.string.media_start); inputType = InputType.TYPE_CLASS_DATETIME; setSingleLine() }
        row.addView(from, LinearLayout.LayoutParams(dp(110), WRAP_CONTENT))
        watch = Button(this).apply { text = getString(R.string.media_watch); setOnClickListener { play() } }
        row.addView(watch, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f).apply { marginStart = dp(8) })
        row.addView(Button(this).apply { text = getString(R.string.media_mouse); setOnClickListener { mouse() } },
            LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { marginStart = dp(8) })
        root.addView(row, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        out = TextView(this).apply { setTextColor(muted); setPadding(0, dp(6), 0, dp(6)) }
        root.addView(out, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        list = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        root.addView(ScrollView(this).apply { addView(list) }, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
        setContentView(root)
        take(intent)
        if (!HomeApi.configured(this)) { out.text = getString(R.string.media_not_paired); watch.isEnabled = false; return }
        load(shared)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        take(intent)
        if (shared && HomeApi.configured(this)) load(true)
    }

    /** Share -> Yash!: the first http(s) address of the text. */
    private fun take(i: Intent?) {
        if (i?.action != Intent.ACTION_SEND) return
        val text = i.getStringExtra(Intent.EXTRA_TEXT) ?: ""
        val u = Regex("https?://[^\\s\"'<>]+").find(text)?.value?.trimEnd('.', ',', ')', ';', '!', '?', '\u00bb')
        if (u == null) { out.text = getString(R.string.media_no_link); return }
        link.setText(u)
        shared = true
    }

    private fun load(autoplay: Boolean) {
        out.text = getString(R.string.media_loading)
        Thread {
            val r = try { Result.success(HomeApi.media(this)) } catch (e: Exception) { Result.failure(e) }
            runOnUiThread {
                r.onFailure { out.text = HomeApi.why(it as Exception); return@runOnUiThread }
                val d = r.getOrThrow()
                val ss = d.optJSONArray("screens"); val rr = d.optJSONArray("recent")
                screens = if (ss == null) emptyList() else (0 until ss.length()).map { ss.getJSONObject(it) }
                recent = if (rr == null) emptyList() else (0 until rr.length()).map { rr.getJSONObject(it) }
                show()
                val kept = prefs.getString("screen", "")
                if (autoplay && (screens.size == 1 || screens.any { it.optString("id") == kept })) play()
            }
        }.start()
    }

    private fun show() {
        if (screens.isEmpty()) { out.text = getString(R.string.media_none); watch.isEnabled = false } else { out.text = ""; watch.isEnabled = true }
        picker.adapter = ArrayAdapter(this, android.R.layout.simple_spinner_dropdown_item,
            screens.map { it.optString("name") + (it.optString("tv_name").let { t -> if (t.isNotEmpty() && t != "null") " \u00b7 $t" else "" }) })
        val kept = prefs.getString("screen", "")
        picker.setSelection(screens.indexOfFirst { it.optString("id") == kept }.coerceAtLeast(0))
        picker.visibility = if (screens.size > 1) View.VISIBLE else View.GONE
        list.removeAllViews()
        for (s in screens) {
            val now = s.optJSONObject("now")
            val st = s.optJSONObject("state")
            val on = st != null && !st.optBoolean("idle", true)
            val what = if (on) listOf(st!!.optString("title"), now?.optString("translation_name") ?: "", now?.optString("quality") ?: "")
                .filter { it.isNotEmpty() && it != "null" }.joinToString(" \u00b7 ") + "\n" + clock(st.optDouble("pos", 0.0)) +
                " / " + clock(st.optDouble("duration", 0.0))
                else s.optString("error").let { e -> if (e.isNotEmpty() && e != "null") e else getString(R.string.media_nothing_plays) }
            list.addView(TextView(this).apply {
                text = s.optString("name") + "\n" + what; textSize = 15f; setPadding(0, dp(10), 0, dp(4)) })
            if (!on) continue
            val id = s.optString("id")
            val keys = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            fun key(word: Int, act: () -> Unit) = keys.addView(Button(this).apply { text = getString(word); setOnClickListener { act() } },
                LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
            key(R.string.media_back30) { command(id, "seek", -30.0) }
            key(if (st!!.optBoolean("pause")) R.string.media_go_on else R.string.media_pause) { command(id, "pause") }
            key(R.string.media_fwd30) { command(id, "seek", 30.0) }
            key(R.string.media_stop) { command(id, "stop") }
            list.addView(keys)
            val others = screens.filter { it.optString("id") != id }
            if (now != null && others.isNotEmpty()) list.addView(Button(this).apply {
                text = getString(R.string.media_move); setOnClickListener { move(id, others) } })
        }
        val films = recent.filter { it.optString("id").startsWith("http") }.take(8)
        if (films.isNotEmpty()) list.addView(TextView(this).apply {
            text = getString(R.string.media_lately); setTextColor(muted); setPadding(0, dp(14), 0, dp(4)) })
        for (f in films) {
            val pos = f.optDouble("pos", 0.0)
            list.addView(TextView(this).apply {
                text = f.optString("title") + "\n" + listOf(f.optString("translation_name"), f.optString("quality"),
                    if (pos > 60) getString(R.string.media_stopped_at, clock(pos)) else "")
                    .filter { it.isNotEmpty() && it != "null" }.joinToString(" \u00b7 ")
                setPadding(0, dp(8), 0, dp(8)); textSize = 15f
                background = GradientDrawable().apply { cornerRadius = dp(8).toFloat(); setColor(Color.parseColor("#1F2633")) }
                setOnClickListener { link.setText(f.optString("id")); from.setText(""); play() }
            }, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(4) })
        }
    }

    private fun screen(): JSONObject? = screens.getOrNull(picker.selectedItemPosition.coerceAtLeast(0))

    private fun play() {
        val u = link.text.toString().trim()
        if (!Regex("^https?://\\S+$").matches(u)) { out.text = getString(R.string.media_no_link); return }
        val at = seconds(from.text.toString())
        if (at != null && at < 0) { out.text = getString(R.string.media_bad_start); return }
        val s = screen() ?: run { out.text = getString(R.string.media_none); return }
        prefs.edit().putString("screen", s.optString("id")).apply()
        watch.isEnabled = false
        out.text = getString(R.string.media_sending)
        Thread {
            val r = try { Result.success(HomeApi.mediaOpen(this, u, s.optString("id"), at)) } catch (e: Exception) { Result.failure(e) }
            runOnUiThread {
                watch.isEnabled = true
                r.onFailure { out.text = HomeApi.why(it as Exception); return@runOnUiThread }
                val d = r.getOrThrow()
                out.text = getString(R.string.media_plays, d.optString("screen_name"),
                    listOf(d.optString("title"), d.optString("translation_name"), d.optString("quality"))
                        .filter { it.isNotEmpty() && it != "null" }.joinToString(" \u00b7 "))
                link.setText("")
                val wasShared = shared
                shared = false
                load(false)
                if (wasShared) mouse()          // shared: on to the touchmouse of that screen
            }
        }.start()
    }

    private fun command(id: String, cmd: String, by: Double? = null) {
        busy = true
        Thread {
            val r = try { Result.success(HomeApi.mediaCmd(this, id, cmd, by)) } catch (e: Exception) { Result.failure(e) }
            runOnUiThread { busy = false; r.onFailure { out.text = HomeApi.why(it as Exception) }; if (r.isSuccess) load(false) }
        }.start()
    }

    /** The film on this screen goes on on another one (a pick when there are more than one). */
    private fun move(id: String, others: List<JSONObject>) {
        val go = { to: JSONObject ->
            busy = true
            out.text = getString(R.string.media_sending)
            Thread {
                val r = try { Result.success(HomeApi.mediaMove(this, id, to.optString("id"))) } catch (e: Exception) { Result.failure(e) }
                runOnUiThread {
                    busy = false
                    r.onFailure { out.text = HomeApi.why(it as Exception); return@runOnUiThread }
                    out.text = getString(R.string.media_moved, r.getOrThrow().optString("screen_name"))
                    prefs.edit().putString("screen", to.optString("id")).apply()
                    load(false)
                }
            }.start()
        }
        if (others.size == 1) { go(others[0]); return }
        androidx.appcompat.app.AlertDialog.Builder(this).setTitle(R.string.media_move)
            .setItems(others.map { it.optString("name") }.toTypedArray()) { _, i -> go(others[i]) }.show()
    }

    private fun mouse() {
        startActivity(Intent(this, MouseActivity::class.java).putExtra(MouseActivity.EXTRA_HOST, screen()?.optString("host") ?: ""))
    }

    /** 26:36, 1:26:36 or seconds; null = empty; -1 = not a time. */
    private fun seconds(t: String): Double? {
        val s = t.trim()
        if (s.isEmpty()) return null
        if (!Regex("^\\d+(:\\d{1,2}){0,2}$").matches(s)) return -1.0
        return s.split(":").fold(0.0) { a, x -> a * 60 + x.toDouble() }
    }

    private fun clock(v: Double): String {
        val s = v.toLong(); val h = s / 3600; val m = s / 60 % 60; val x = s % 60
        return if (h > 0) "%d:%02d:%02d".format(h, m, x) else "%d:%02d".format(m, x)
    }
}
