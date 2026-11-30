package com.yash.home

import android.content.Intent
import android.graphics.BitmapFactory
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.text.TextUtils
import android.util.LruCache
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.inputmethod.EditorInfo
import android.widget.AdapterView
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.EditText
import android.widget.ImageButton
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.SeekBar
import android.widget.Spinner
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import org.json.JSONArray
import org.json.JSONObject
import java.net.URLEncoder

/** Films and the house's players, as the dashboard's Films tab (plug-in player, plug-in media): find a film by its name
 *  (or a page's address), its card (poster, year, cast, synopsis), its translation / season / episode / quality /
 *  subtitles and the player to watch it on; each player with what it plays (place, keys, volume, the film's voice and
 *  quality, Move to another Media player, its touchmouse); Continue. Share -> Yash!: the first address of the shared text
 *  plays at once on the only screen or the one picked last (plug-in media), then the touchmouse of that computer opens. */
class MediaActivity : AppCompatActivity() {
    private lateinit var query: EditText
    private lateinit var out: TextView
    private lateinit var results: LinearLayout
    private lateinit var playersBox: LinearLayout
    private lateinit var recentBox: LinearLayout
    private var players = listOf<JSONObject>()
    private var recent = listOf<JSONObject>()
    private var hosts = mapOf<String, String>()                  // player id -> its computer's address (the touchmouse)
    private var busy = false
    private var dialogOpen = false
    private val muted = Color.parseColor("#8A93A3")
    private val tick = Handler(Looper.getMainLooper())
    private val posters = LruCache<String, android.graphics.Bitmap>(40)
    private val again = object : Runnable {                     // the players every 5 s while this is open (a search box
        override fun run() { if (!busy && !dialogOpen) loadPlayers(); tick.postDelayed(this, 5000) }   // with the cursor too)
    }

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
    private val prefs get() = getSharedPreferences("media", MODE_PRIVATE)
    private fun enc(s: String) = URLEncoder.encode(s, "UTF-8")
    private fun card() = GradientDrawable().apply { cornerRadius = dp(10).toFloat(); setColor(Color.parseColor("#1F2633")) }
    private fun bg(work: () -> Unit) = Thread(work).start()
    private fun ui(work: () -> Unit) = runOnUiThread(work)
    private fun say(e: Exception) = ui { out.text = HomeApi.why(e) }
    private fun h(text: String) = TextView(this).apply { this.text = text; textSize = 18f; setPadding(0, dp(16), 0, dp(6)) }
    private fun small(text: String) = TextView(this).apply { this.text = text; setTextColor(muted); textSize = 13f }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        title = getString(R.string.media_title)
        Header.apply(this, title.toString())
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(12), dp(6), dp(12), dp(12)) }
        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        query = EditText(this).apply {
            hint = getString(R.string.film_search_hint); setSingleLine(); inputType = InputType.TYPE_CLASS_TEXT
            imeOptions = EditorInfo.IME_ACTION_SEARCH
            setOnEditorActionListener { _, a, _ -> if (a == EditorInfo.IME_ACTION_SEARCH) { find(); true } else false }
        }
        row.addView(query, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        row.addView(Button(this).apply { text = getString(R.string.film_find); setOnClickListener { find() } })
        root.addView(row)
        out = TextView(this).apply { setTextColor(muted); setPadding(0, dp(4), 0, dp(4)) }
        root.addView(out)
        val content = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        results = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        playersBox = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        recentBox = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        content.addView(results); content.addView(playersBox); content.addView(recentBox)
        root.addView(ScrollView(this).apply { addView(content) }, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
        setContentView(root)
        if (!HomeApi.configured(this)) { out.text = getString(R.string.media_not_paired); return }
        loadPlayers(); loadRecent()
        shared(intent)
    }

    override fun onResume() { super.onResume(); tick.postDelayed(again, 5000) }
    override fun onPause() { tick.removeCallbacksAndMessages(null); super.onPause() }      // the refresh and the checks after Watch
    override fun onNewIntent(intent: Intent) { super.onNewIntent(intent); shared(intent) }

    // ---- Share -> Yash!: played at once (plug-in media), then the touchmouse of that computer ----
    private fun shared(i: Intent?) {
        if (i?.action != Intent.ACTION_SEND || !HomeApi.configured(this)) return
        val u = Regex("https?://[^\\s\"'<>]+").find(i.getStringExtra(Intent.EXTRA_TEXT) ?: "")?.value
            ?.trimEnd('.', ',', ')', ';', '!', '?', '\u00bb')
        if (u == null) { out.text = getString(R.string.media_no_link); return }
        query.setText(u)
        out.text = getString(R.string.media_sending)
        bg {
            try {
                val ss = HomeApi.media(this).optJSONArray("screens") ?: JSONArray()
                val screens = (0 until ss.length()).map { ss.getJSONObject(it) }
                val kept = prefs.getString("screen", "")
                val one = screens.singleOrNull() ?: screens.firstOrNull { it.optString("id") == kept }
                ui {
                    when {
                        screens.isEmpty() -> out.text = getString(R.string.media_none)
                        one != null -> openOn(u, one)
                        else -> pickFrom(getString(R.string.media_screen), screens.map { it.optString("name") }) { openOn(u, screens[it]) }
                    }
                }
            } catch (e: Exception) { say(e) }
        }
    }

    private fun openOn(u: String, s: JSONObject) {
        prefs.edit().putString("screen", s.optString("id")).apply()
        bg {
            try {
                val d = HomeApi.mediaOpen(this, u, s.optString("id"), null)
                ui {
                    out.text = getString(R.string.media_plays, d.optString("screen_name"), d.optString("title"))
                    loadPlayers()
                    startActivity(Intent(this, MouseActivity::class.java).putExtra(MouseActivity.EXTRA_HOST, s.optString("host")))
                }
            } catch (e: Exception) { say(e) }
        }
    }

    // ---- find: a name searches every source; a page's address goes to the source of its site ----
    private fun find() {
        val q = query.text.toString().trim()
        if (q.isEmpty()) return
        out.text = getString(R.string.film_looking)
        results.removeAllViews()
        bg {
            try {
                if (Regex("^https?://\\S+$").matches(q)) {
                    val r = HomeApi.postJson(this, "/api/player/resolve", JSONObject().put("url", q))
                    ui { out.text = ""; film(r, JSONObject()) }
                } else {
                    val r = HomeApi.getJson(this, "/api/player/search?q=" + enc(q))
                    val a = r.optJSONArray("results") ?: JSONArray()
                    val items = (0 until a.length()).map { a.getJSONObject(it) }
                    ui { out.text = if (items.isEmpty()) getString(R.string.film_nothing) else ""; showResults(items) }
                }
            } catch (e: Exception) { say(e) }
        }
    }

    private fun showResults(items: List<JSONObject>) {
        results.removeAllViews()
        for (pair in items.chunked(2)) {
            val line = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            for (x in pair) line.addView(resultCard(x), LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f).apply { setMargins(dp(4), dp(4), dp(4), dp(4)) })
            if (pair.size == 1) line.addView(View(this), LinearLayout.LayoutParams(0, 1, 1f))
            results.addView(line)
        }
    }

    private fun resultCard(x: JSONObject) = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL; background = card(); setPadding(dp(6), dp(6), dp(6), dp(6))
        val img = ImageView(this@MediaActivity).apply { scaleType = ImageView.ScaleType.CENTER_CROP }
        addView(img, LinearLayout.LayoutParams(MATCH_PARENT, dp(220)))
        poster(img, x.optString("poster"))
        addView(TextView(this@MediaActivity).apply { text = x.optString("title"); textSize = 15f; maxLines = 2; ellipsize = TextUtils.TruncateAt.END })
        addView(small(listOf(x.optString("year"), x.optString("note")).filter { it.isNotEmpty() && it != "null" }.joinToString(" \u00b7 "))
            .apply { maxLines = 1; ellipsize = TextUtils.TruncateAt.END })
        setOnClickListener { info(x.optString("source"), x.optString("id"), JSONObject()) }
    }

    private fun poster(img: ImageView, u: String) {
        if (u.isEmpty() || u == "null") return
        posters.get(u)?.let { img.setImageBitmap(it); return }
        bg {
            try {
                val b = HomeApi.bytes(this, "/api/player/poster?u=" + enc(u))
                val bmp = BitmapFactory.decodeByteArray(b, 0, b.size) ?: return@bg
                posters.put(u, bmp)
                ui { img.setImageBitmap(bmp) }
            } catch (e: Exception) { }
        }
    }

    private fun info(source: String, id: String, opts: JSONObject) {
        out.text = getString(R.string.film_looking)
        bg {
            try {
                val r = HomeApi.getJson(this, "/api/player/info?source=" + enc(source) + "&id=" + enc(id) +
                    (if (opts.optString("translation").isNotEmpty()) "&translation=" + enc(opts.optString("translation")) else ""))
                ui { out.text = ""; film(r, opts) }
            } catch (e: Exception) { say(e) }
        }
    }

    // ---- a film's card: picks and the player ----
    private fun spinner(items: List<Pair<String, String>>, sel: String?, onPick: (String) -> Unit) = Spinner(this).apply {
        adapter = ArrayAdapter(this@MediaActivity, android.R.layout.simple_spinner_dropdown_item, items.map { it.second })
        setSelection(items.indexOfFirst { it.first == sel }.coerceAtLeast(0))
        var first = true
        onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(p: AdapterView<*>?, v: View?, pos: Int, id: Long) { if (first) { first = false; return }; onPick(items[pos].first) }
            override fun onNothingSelected(p: AdapterView<*>?) {}
        }
    }

    private fun labeled(label: String, v: View) = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL; setPadding(0, dp(6), 0, 0); addView(small(label)); addView(v)
    }

    private fun film(r: JSONObject, opts: JSONObject) {
        val source = r.optString("source"); val id = r.optString("id")
        var info = r.optJSONObject("info") ?: JSONObject()
        var tr = opts.optString("translation"); var season = opts.optInt("season", -1); var episode = opts.optInt("episode", -1)
        var quality = opts.optString("quality"); var sub = opts.optString("sub")
        var pid = prefs.getString("player", "") ?: ""
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(16), dp(8), dp(16), dp(8)) }
        val dlg = AlertDialog.Builder(this).setView(ScrollView(this).apply { addView(box) }).create()
        val status = small("")
        fun draw() {
            box.removeAllViews()
            val top = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            val img = ImageView(this).apply { scaleType = ImageView.ScaleType.CENTER_CROP }
            top.addView(img, LinearLayout.LayoutParams(dp(100), dp(150)))
            poster(img, info.optString("poster"))
            val head = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(10), 0, 0, 0) }
            head.addView(TextView(this).apply { text = info.optString("title", id); textSize = 18f })
            head.addView(small(listOf(info.optString("year"), r.optString("source_name")).filter { it.isNotEmpty() && it != "null" }.joinToString(" \u00b7 ")))
            top.addView(head, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
            box.addView(top)
            val desc = info.optString("description")
            if (desc.isNotEmpty() && desc != "null") box.addView(TextView(this).apply { text = desc; textSize = 14f; setPadding(0, dp(8), 0, 0) })
            fun list(key: String) = info.optJSONArray(key)?.let { a -> (0 until a.length()).map { a.get(it) } } ?: emptyList()
            val trs = list("translations").map { it as JSONObject }.map { it.optString("id") to it.optString("name", it.optString("id")) }
            if (trs.isNotEmpty() && trs.none { it.first == tr }) tr = trs[0].first
            if (trs.isNotEmpty()) box.addView(labeled(getString(R.string.film_translation), spinner(trs, tr) { v ->
                tr = v; status.text = getString(R.string.film_looking)
                bg {
                    try {
                        val n = HomeApi.getJson(this, "/api/player/info?source=" + enc(source) + "&id=" + enc(id) + "&translation=" + enc(v))
                        ui { info = n.optJSONObject("info") ?: info; draw() }
                    } catch (e: Exception) { ui { status.text = HomeApi.why(e) } }
                }
            }))
            val seasons = list("seasons").map { it as JSONObject }
            if (seasons.isNotEmpty()) {
                if (seasons.none { it.optInt("n") == season }) season = seasons[0].optInt("n")
                box.addView(labeled(getString(R.string.film_season), spinner(seasons.map { it.optString("n") to getString(R.string.film_season_n, it.optInt("n")) },
                    season.toString()) { season = it.toInt(); episode = -1; draw() }))
                val eps = seasons.first { it.optInt("n") == season }.optJSONArray("episodes")?.let { a -> (0 until a.length()).map { a.getJSONObject(it) } } ?: emptyList()
                if (eps.none { it.optInt("n") == episode }) episode = eps.firstOrNull()?.optInt("n") ?: -1
                if (eps.isNotEmpty()) box.addView(labeled(getString(R.string.film_episode), spinner(eps.map { it.optString("n") to getString(R.string.film_episode_n, it.optInt("n")) },
                    episode.toString()) { episode = it.toInt() }))
            } else { season = -1; episode = -1 }
            val qs = list("qualities").map { it.toString() }
            if (qs.isNotEmpty() && quality !in qs) quality = qs[0]
            if (qs.isNotEmpty()) box.addView(labeled(getString(R.string.film_quality), spinner(qs.map { it to it }, quality) { quality = it }))
            val subs = list("subtitles").map { it as JSONObject }
            if (subs.isNotEmpty()) box.addView(labeled(getString(R.string.film_subs),
                spinner(listOf("" to getString(R.string.film_none)) + subs.map { it.optString("id") to it.optString("name", it.optString("id")) }, sub) { sub = it }))
            if (players.isEmpty()) box.addView(small(getString(R.string.film_no_players)).apply { setPadding(0, dp(8), 0, 0) })
            else {
                if (players.none { it.optString("id") == pid }) pid = players[0].optString("id")
                box.addView(labeled(getString(R.string.film_watch_on), spinner(players.map { p ->
                    p.optString("id") to (p.optString("tv_name").let { t -> if (t.isNotEmpty() && t != "null") "$t (${p.optString("name")})" else p.optString("name") })
                }, pid) { pid = it; prefs.edit().putString("player", it).apply() }))
            }
            val rec = recent.firstOrNull { it.optString("source") == source && it.optString("id") == id &&
                (season < 0 || (it.optInt("season", -1) == season && it.optInt("episode", -1) == episode)) }
            val pos = rec?.optDouble("pos", 0.0) ?: 0.0
            val keys = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; setPadding(0, dp(10), 0, 0) }
            fun watch(start: Double) {
                if (pid.isEmpty()) return
                status.text = getString(R.string.media_sending)
                prefs.edit().putString("player", pid).apply()
                val b = JSONObject().put("source", source).put("id", id).put("title", info.optString("title")).put("poster", info.optString("poster"))
                if (tr.isNotEmpty()) b.put("translation", tr)
                if (season >= 0) b.put("season", season)
                if (episode >= 0) b.put("episode", episode)
                if (quality.isNotEmpty()) b.put("quality", quality)
                if (sub.isNotEmpty()) b.put("sub", sub)
                if (start > 0) b.put("start", start)
                bg {
                    try {
                        val p = HomeApi.postJson(this, "/api/player/" + enc(pid) + "/watch", b)
                        ui {
                            Toast.makeText(this, getString(R.string.film_playing_on, p.optString("tv_name").ifEmpty { p.optString("name") }), Toast.LENGTH_SHORT).show()
                            dlg.dismiss(); loadPlayers(); loadRecent()
                            tick.postDelayed({ loadPlayers() }, 3000)      // the film starts some seconds later:
                            tick.postDelayed({ loadPlayers() }, 8000)      // its title, place and length then
                        }
                    } catch (e: Exception) { ui { status.text = HomeApi.why(e) } }
                }
            }
            if (pos > 60) keys.addView(Button(this).apply { text = getString(R.string.film_continue_from, clock(pos)); setOnClickListener { watch(pos) } })
            keys.addView(Button(this).apply {
                text = getString(if (pos > 60) R.string.film_from_start else R.string.film_watch); isEnabled = players.isNotEmpty(); setOnClickListener { watch(0.0) }
            })
            box.addView(keys); box.addView(status)
        }
        draw()
        dialogOpen = true
        dlg.setOnDismissListener { dialogOpen = false }
        dlg.show()
    }

    // ---- the players: what each one plays and its keys ----
    private fun loadPlayers() {
        bg {
            try {
                val a = HomeApi.getJson(this, "/api/player").optJSONArray("players") ?: JSONArray()
                val ps = (0 until a.length()).map { a.getJSONObject(it) }
                val hs = try {
                    val ss = HomeApi.media(this).optJSONArray("screens") ?: JSONArray()
                    (0 until ss.length()).associate { ss.getJSONObject(it).let { s -> s.optString("id") to s.optString("host") } }
                } catch (e: Exception) { hosts }
                ui { players = ps; hosts = hs; showPlayers() }
            } catch (e: Exception) { say(e) }
        }
    }

    private fun cmd(p: JSONObject, body: JSONObject) {
        busy = true
        bg {
            try { HomeApi.postJson(this, "/api/player/" + enc(p.optString("id")) + "/cmd", body) } catch (e: Exception) { say(e) }
            ui { busy = false; loadPlayers() }
        }
    }

    // POST /api/player/{pid}/tv: the house says why when the TV does not follow (tv_note)
    private fun tvPower(p: JSONObject, on: Boolean) {
        busy = true; out.text = getString(R.string.media_sending)
        bg {
            try {
                val r = HomeApi.postJson(this, "/api/player/" + enc(p.optString("id")) + "/tv", JSONObject().put("on", on))
                val note = r.optString("tv_note")
                ui { out.text = if (note.isNotEmpty() && note != "null") note else "" }
            } catch (e: Exception) { say(e) }
            ui { busy = false; loadPlayers() }
        }
    }

    private fun iconKey(icon: Int, what: Int, act: () -> Unit) = ImageButton(this).apply {
        setImageResource(icon); contentDescription = getString(what); setOnClickListener { act() }
        scaleType = ImageView.ScaleType.FIT_CENTER; setPadding(dp(8), dp(8), dp(8), dp(8))
    }

    private fun textKey(word: Int, act: () -> Unit) = Button(this).apply { text = getString(word); isAllCaps = false; setOnClickListener { act() } }

    private fun showPlayers() {
        playersBox.removeAllViews()
        if (players.isEmpty()) return
        playersBox.addView(h(getString(R.string.film_players)))
        for (p in players) {
            val st = p.optJSONObject("state") ?: JSONObject()
            val w = p.optJSONObject("watching") ?: JSONObject()
            val on = p.optJSONObject("state") != null && !st.optBoolean("idle", true)
            val c = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; background = card(); setPadding(dp(10), dp(8), dp(10), dp(8)) }
            val tv = p.optString("tv_name").let { if (it.isNotEmpty() && it != "null") " \u00b7 $it" else "" }
            val err = p.optString("error").let { if (it.isNotEmpty() && it != "null") it else "" }
            c.addView(TextView(this).apply { text = p.optString("name") + tv; textSize = 16f })
            if (!on) c.addView(small(err.ifEmpty { getString(R.string.media_nothing_plays) }))
            else {
                c.addView(TextView(this).apply { text = st.optString("title"); maxLines = 1; ellipsize = TextUtils.TruncateAt.END })
                val dur = if (st.optDouble("duration", 0.0) > 0) st.optDouble("duration") else w.optDouble("duration", 0.0)
                val pos = st.optDouble("pos", 0.0)
                val time = small(clock(pos) + " / " + (if (dur > 0) clock(dur) else "--:--"))
                c.addView(SeekBar(this).apply {
                    max = dur.toInt().coerceAtLeast(1); progress = pos.toInt(); isEnabled = dur > 0
                    setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                        override fun onProgressChanged(s: SeekBar?, v: Int, user: Boolean) { if (user) time.text = clock(v.toDouble()) + " / " + clock(dur) }
                        override fun onStartTrackingTouch(s: SeekBar?) { busy = true }
                        override fun onStopTrackingTouch(s: SeekBar?) { busy = false; cmd(p, JSONObject().put("cmd", "seek").put("to", (s?.progress ?: 0).toDouble())) }
                    })
                })
                c.addView(time)
                val keys = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
                val k = LinearLayout.LayoutParams(0, dp(46), 1f)
                keys.addView(iconKey(R.drawable.ir_rew, R.string.film_back60) { cmd(p, JSONObject().put("cmd", "seek").put("by", -60)) }, k)
                keys.addView(iconKey(R.drawable.ir_left, R.string.film_back10) { cmd(p, JSONObject().put("cmd", "seek").put("by", -10)) }, k)
                keys.addView(iconKey(if (st.optBoolean("pause")) R.drawable.ir_play else R.drawable.ir_pause, R.string.media_pause) { cmd(p, JSONObject().put("cmd", "pause")) }, k)
                keys.addView(iconKey(R.drawable.ir_right, R.string.film_fwd10) { cmd(p, JSONObject().put("cmd", "seek").put("by", 10)) }, k)
                keys.addView(iconKey(R.drawable.ir_ff, R.string.film_fwd60) { cmd(p, JSONObject().put("cmd", "seek").put("by", 60)) }, k)
                keys.addView(iconKey(R.drawable.ir_stop, R.string.media_stop) { cmd(p, JSONObject().put("cmd", "stop")) }, k)
                c.addView(keys)
                if (w.has("episode") && !w.isNull("episode")) {          // a series: the episode before / after, the next season
                    val eps = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
                    fun step(s: String) {
                        busy = true; out.text = getString(R.string.media_sending)
                        bg {
                            try { HomeApi.postJson(this, "/api/player/" + enc(p.optString("id")) + "/next", JSONObject().put("step", s)); ui { out.text = "" } }
                            catch (e: Exception) { say(e) }
                            ui { busy = false; loadPlayers() }
                            tick.postDelayed({ loadPlayers() }, 5000)
                        }
                    }
                    eps.addView(small(getString(R.string.film_ep_now, w.optInt("season"), w.optInt("episode"))), LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
                    eps.addView(iconKey(R.drawable.ir_prev, R.string.film_prev) { step("prev") }, LinearLayout.LayoutParams(dp(52), dp(44)))
                    eps.addView(iconKey(R.drawable.ir_next, R.string.film_next) { step("next") }, LinearLayout.LayoutParams(dp(52), dp(44)))
                    eps.addView(textKey(R.string.film_next_season) { step("season") })
                    // any episode: the seasons, then that season's episodes (the one playing marked); one season: the episodes at once
                    fun pick(s: Int, e: Int) {
                        busy = true; out.text = getString(R.string.media_sending)
                        bg {
                            try { HomeApi.postJson(this, "/api/player/" + enc(p.optString("id")) + "/next",
                                JSONObject().put("step", "pick").put("season", s).put("episode", e)); ui { out.text = "" } }
                            catch (x: Exception) { say(x) }
                            ui { busy = false; loadPlayers() }
                            tick.postDelayed({ loadPlayers() }, 5000)
                        }
                    }
                    fun choose() = bg {
                        try {
                            val d = HomeApi.getJson(this, "/api/player/" + enc(p.optString("id")) + "/episodes")
                            val ss = d.getJSONArray("seasons")
                            val list = (0 until ss.length()).map { ss.getJSONArray(it) }
                            val cs = d.optInt("season"); val ce = d.optInt("episode")
                            ui {
                                fun episodes(si: Int) {
                                    val sn = list[si].getInt(0); val a = list[si].getJSONArray(1)
                                    val ns = (0 until a.length()).map { a.getInt(it) }
                                    pickFrom(getString(R.string.film_season_n, sn), ns.map { (if (sn == cs && it == ce) "\u25CF " else "") + getString(R.string.film_episode_n, it) }) { i ->
                                        if (!(sn == cs && ns[i] == ce)) pick(sn, ns[i]) }
                                }
                                if (list.size == 1) episodes(0)
                                else pickFrom(getString(R.string.film_season), list.map { (if (it.getInt(0) == cs) "\u25CF " else "") + getString(R.string.film_season_n, it.getInt(0)) }) { i -> episodes(i) }
                            }
                        } catch (x: Exception) { say(x) }
                    }
                    eps.addView(iconKey(R.drawable.ir_menu, R.string.film_choose_ep) { choose() }, LinearLayout.LayoutParams(dp(52), dp(44)))
                    c.addView(eps)
                }
                val film = st.optJSONObject("film")
                val vs = film?.optJSONArray("voices")
                if (film != null && vs != null && vs.length() > 0) {
                    c.addView(labeled(getString(R.string.film_translation), spinner((0 until vs.length()).map { (it + 1).toString() to vs.getString(it) },
                        film.optInt("voice").toString()) { v -> cmd(p, JSONObject().put("cmd", "pick").put("voice", v.toInt())) }))
                    val qs = film.optJSONArray("qualities")
                    if (qs != null && qs.length() > 0) c.addView(labeled(getString(R.string.film_quality), spinner((0 until qs.length()).map { qs.getString(it) to qs.getString(it) },
                        film.optString("quality")) { q -> cmd(p, JSONObject().put("cmd", "pick").put("quality", q)) }))
                }
                val tracks = st.optJSONArray("tracks")
                val subs = if (tracks == null) emptyList() else (0 until tracks.length()).map { tracks.getJSONObject(it) }.filter { it.optString("type") == "sub" }
                if (subs.isNotEmpty()) c.addView(labeled(getString(R.string.film_subs), spinner(listOf("0" to getString(R.string.film_none)) +
                    subs.map { it.optString("id") to listOf(it.optString("lang"), it.optString("title")).filter { s -> s.isNotEmpty() }.joinToString(" \u00b7 ") },
                    subs.firstOrNull { it.optBoolean("selected") }?.optString("id") ?: "0") { v -> cmd(p, JSONObject().put("cmd", "sub").put("id", v.toInt())) }))
            }
            val vol = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
            val vk = LinearLayout.LayoutParams(dp(52), dp(44))
            if (p.has("tv_on") && !p.isNull("tv_on")) {           // its TV's power first in the row, as on the dashboard: green while on
                val tvOn = p.optBoolean("tv_on")
                vol.addView(iconKey(R.drawable.ir_power, if (tvOn) R.string.media_tv_off else R.string.media_tv_on) { tvPower(p, !tvOn) }.apply {
                    setColorFilter(if (tvOn) Color.rgb(0x3A, 0xD2, 0x9F) else Color.LTGRAY)
                }, vk)
            }
            vol.addView(iconKey(R.drawable.ir_vol_down, R.string.mouse_voldown) { cmd(p, JSONObject().put("cmd", "volume").put("by", -5)) }, vk)
            vol.addView(small(if (st.has("volume")) "${st.optDouble("volume").toInt()}%" else "?%").apply { gravity = Gravity.CENTER }, LinearLayout.LayoutParams(dp(48), WRAP_CONTENT))
            vol.addView(iconKey(R.drawable.ir_vol_up, R.string.mouse_volup) { cmd(p, JSONObject().put("cmd", "volume").put("by", 5)) }, vk)
            vol.addView(iconKey(R.drawable.ir_mute, R.string.mouse_mute) { cmd(p, JSONObject().put("cmd", "mute")) }, vk)
            hosts[p.optString("id")]?.takeIf { it.isNotEmpty() }?.let { host ->
                vol.addView(iconKey(R.drawable.ic_mouse, R.string.media_mouse) {
                    startActivity(Intent(this, MouseActivity::class.java).putExtra(MouseActivity.EXTRA_HOST, host))
                }, vk)
            }
            c.addView(vol)
            val others = players.filter { it.optString("kind") == "media" && it.optString("id") != p.optString("id") }
            if (on && p.optString("kind") == "media" && others.isNotEmpty()) c.addView(textKey(R.string.media_move) {
                pickFrom(getString(R.string.media_move), others.map { it.optString("name") }) { i ->
                    busy = true
                    bg {
                        try {
                            val r = HomeApi.mediaMove(this, p.optString("id"), others[i].optString("id"))
                            ui { out.text = getString(R.string.media_moved, r.optString("screen_name")) }
                        } catch (e: Exception) { say(e) }
                        ui { busy = false; loadPlayers() }
                    }
                }
            })
            playersBox.addView(c, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(8) })
        }
    }

    // ---- Continue ----
    private fun loadRecent() {
        bg {
            try {
                val a = HomeApi.getJson(this, "/api/player/recent").optJSONArray("recent") ?: JSONArray()
                val rs = (0 until a.length()).map { a.getJSONObject(it) }
                ui { recent = rs; showRecent() }
            } catch (e: Exception) { }
        }
    }

    private fun showRecent() {
        recentBox.removeAllViews()
        if (recent.isEmpty()) return
        recentBox.addView(h(getString(R.string.film_continue)))
        for (r in recent.take(12)) {
            val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL; background = card(); setPadding(dp(10), dp(6), dp(6), dp(6)) }
            val pos = r.optDouble("pos", 0.0); val dur = r.optDouble("duration", 0.0)
            val txt = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            txt.addView(TextView(this).apply { text = r.optString("title").ifEmpty { r.optString("id") }; maxLines = 1; ellipsize = TextUtils.TruncateAt.END })
            txt.addView(small(if (pos > 0) clock(pos) + (if (dur > 0) " / " + clock(dur) else "") else ""))
            row.addView(txt, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
            row.addView(textKey(R.string.film_remove) {
                bg {
                    try { HomeApi.delete(this, "/api/player/recent?source=" + enc(r.optString("source")) + "&id=" + enc(r.optString("id"))) } catch (e: Exception) { }
                    loadRecent()
                }
            })
            row.setOnClickListener {
                val o = JSONObject()
                for (k in listOf("translation", "quality", "sub")) if (r.has(k) && !r.isNull(k)) o.put(k, r.optString(k))
                for (k in listOf("season", "episode")) if (r.has(k) && !r.isNull(k)) o.put(k, r.optInt(k))
                info(r.optString("source"), r.optString("id"), o)
            }
            recentBox.addView(row, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(6) })
        }
    }

    private fun pickFrom(title: String, names: List<String>, go: (Int) -> Unit) {
        AlertDialog.Builder(this).setTitle(title).setItems(names.toTypedArray()) { _, i -> go(i) }.show()
    }

    private fun clock(v: Double): String {
        val s = v.toLong(); val h = s / 3600; val m = s / 60 % 60; val x = s % 60
        return if (h > 0) "%d:%02d:%02d".format(h, m, x) else "%d:%02d".format(m, x)
    }
}
