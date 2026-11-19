package com.yash.home

import android.content.Intent
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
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
            val line = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL; setPadding(0, dp(8), 0, dp(8)) }
            line.addView(TextView(this).apply {
                text = s.optString("name") + "\n" + (now?.optString("title") ?: getString(R.string.media_nothing))
                textSize = 15f }, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
            if (now != null) for ((cmd, word) in listOf("pause" to R.string.media_pause, "stop" to R.string.media_stop))
                line.addView(Button(this).apply { text = getString(word); setOnClickListener { command(s.optString("id"), cmd) } })
            list.addView(line)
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

    private fun command(id: String, cmd: String) {
        Thread {
            val r = try { Result.success(HomeApi.mediaCmd(this, id, cmd)) } catch (e: Exception) { Result.failure(e) }
            runOnUiThread { r.onFailure { out.text = HomeApi.why(it as Exception) }; if (r.isSuccess) load(false) }
        }.start()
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
