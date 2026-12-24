package com.yash.home

import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.Gravity
import android.view.Menu
import android.view.MenuItem
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.SeekBar
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.appcompat.widget.SwitchCompat
import com.google.firebase.database.DataSnapshot
import com.google.firebase.database.DatabaseError
import com.google.firebase.database.FirebaseDatabase
import com.google.firebase.database.ValueEventListener
import okhttp3.WebSocket
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.Executors

// AC modes drawn in a colour of their own (res/drawable/ac_<mode>.xml): never tinted
private val COLOURED = setOf("cool", "heat", "dry")
private const val KEEP_COLOUR = "keep-colour"

/** Native home dashboard: the screen the house made for this phone (/api/family/me/ui) in sections at the bottom - Main screen,
 *  Rooms (a grid of rooms, a room's tiles), Security, All (search) - each a grid of compact tiles; a tile's whole card opens on tap.
 *  Live from /ws, control via REST; the cloud /state box only while the house cannot be reached. The screen is set in the dashboard. */
class DashboardActivity : AppCompatActivity() {
    companion object {
        const val EXTRA_DEVICE = "device"              // a device's whole card opens once the screen is in (from a problem)
        private const val PAGE_ITEM = 100              // the menu ids of the plug-in pages: this and up
    }

    private val io = Executors.newSingleThreadExecutor()
    private val main = Handler(Looper.getMainLooper())
    private lateinit var statusView: TextView
    private lateinit var navRow: LinearLayout
    private lateinit var list: LinearLayout
    private lateinit var scroll: ScrollView
    private lateinit var cloudBox: LinearLayout
    private var cloudListener: ValueEventListener? = null

    private var screen = JSONObject()                             // what the house shows this phone (/api/family/me/ui)
    private var state = JSONObject()
    private var section = "my"                                    // my, rooms, sec, all
    private var room: String? = null                              // the open room of Rooms (its tab id)
    private var online = false
    private var ws: WebSocket? = null
    private var started = false
    private val tileBinders = mutableListOf<(JSONObject) -> Unit>()
    private val sheetBinders = mutableListOf<(JSONObject) -> Unit>()
    private var binders = tileBinders                             // where the item views being drawn register
    private val touchedAt = mutableMapOf<String, Long>()
    private var query = ""
    private var admin = false                                     // the house says so (/api/family/me): the problems icon
    private var problemCount = 0
    private var pages: List<PageActivity.Page> = emptyList()      // plug-in pages the house lists for this phone: entries of the menu
    private var wantDevice: String? = null                        // EXTRA_DEVICE not opened yet

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        statusView = TextView(this).apply {
            setPadding(dp(16), dp(6), dp(16), dp(6)); textSize = 13f; visibility = View.GONE
            setTextColor(android.graphics.Color.WHITE); setBackgroundColor(getColor(R.color.brand_muted))
        }
        list = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(10), dp(4), dp(10), dp(24)) }
        cloudBox = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(12), 0, dp(12), 0) }
        navRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL; setBackgroundColor(getColor(R.color.brand_surface)); elevation = dp(6).toFloat()
        }
        val content = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; addView(cloudBox); addView(list) }
        root.addView(statusView)
        scroll = ScrollView(this).apply { addView(content) }
        root.addView(scroll, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
        root.addView(navRow, LinearLayout.LayoutParams(MATCH_PARENT, dp(58)))
        setContentView(root)
        Header.apply(this) { home() }                  // the wordmark: Home, rooms closed, at the top
        Perms.firstRun(this)
        Perms.askLocationOnce(this)
        Perms.askBackgroundOnce(this)
        val prefs = getPreferences(MODE_PRIVATE)
        section = savedInstanceState?.getString("section") ?: prefs.getString("section", "my")!!
        room = savedInstanceState?.getString("room") ?: prefs.getString("room", null)
        if (savedInstanceState == null) wantDevice = intent.getStringExtra(EXTRA_DEVICE)
    }

    override fun onRequestPermissionsResult(code: Int, perms: Array<out String>, res: IntArray) {
        super.onRequestPermissionsResult(code, perms, res)
        if (code == Perms.REQ_NOTIF) Perms.firstRun(this)
        if (code == Perms.REQ_LOC && res.firstOrNull() == android.content.pm.PackageManager.PERMISSION_GRANTED) Perms.askBackgroundOnce(this)
    }

    override fun onSaveInstanceState(out: Bundle) { super.onSaveInstanceState(out); out.putString("section", section); out.putString("room", room) }

    override fun onStart() {
        super.onStart()
        PageStore.sweep(this)
        if (!HomeApi.configured(this)) setPages(emptyList())
        if (HomeApi.configured(this)) PullWorker.enqueue(this, false, all = true)         // opening the screen refreshes the widgets too
        started = true
        val paired = Cloud.uid() != null
        if (!HomeApi.configured(this) && !paired) {
            startActivity(Intent(this, SetupActivity::class.java)); return
        }
        if (paired) attachCloud()
        if (HomeApi.configured(this)) load()
        else { setStatus(getString(R.string.server_not_set)); navRow.removeAllViews(); list.removeAllViews() }
    }

    override fun onStop() {
        started = false
        ws?.close(1000, null); ws = null
        cloudListener?.let { FirebaseDatabase.getInstance().getReference("state").removeEventListener(it) }
        cloudListener = null
        main.removeCallbacksAndMessages(null)
        super.onStop()
    }

    override fun onCreateOptionsMenu(menu: Menu): Boolean {
        menu.add(0, 7, 0, getString(R.string.problems_count, problemCount)).apply {
            icon = Header.problemsIcon(this@DashboardActivity, problemCount); isVisible = admin; setShowAsAction(MenuItem.SHOW_AS_ACTION_ALWAYS)
        }
        menu.add(0, 5, 0, R.string.ask_title).setIcon(android.R.drawable.ic_btn_speak_now).setShowAsAction(MenuItem.SHOW_AS_ACTION_ALWAYS)
        menu.add(0, 4, 0, R.string.mouse_title).setIcon(R.drawable.ic_mouse).setShowAsAction(MenuItem.SHOW_AS_ACTION_ALWAYS)
        menu.add(0, 6, 0, R.string.media_title).setIcon(R.drawable.tm_playpause).setShowAsAction(MenuItem.SHOW_AS_ACTION_ALWAYS)   // beside Touchmouse, never in the menu
        if (pages.isNotEmpty()) showMenuIcons(menu)
        pages.forEachIndexed { i, p ->
            menu.add(0, PAGE_ITEM + i, 1, p.label).icon = androidx.appcompat.content.res.AppCompatResources.getDrawable(this, PageActivity.icon(p.icon))
                ?.mutate()?.apply { setTint(getColor(R.color.brand_text)) }
        }
        menu.add(0, 2, 1, R.string.settings)
        return true
    }

    /** The overflow menu hides icons unless told otherwise. */
    @android.annotation.SuppressLint("RestrictedApi")
    private fun showMenuIcons(menu: Menu) { (menu as? androidx.appcompat.view.menu.MenuBuilder)?.setOptionalIconsVisible(true) }

    private fun setPages(p: List<PageActivity.Page>) { if (p != pages) { pages = p; invalidateOptionsMenu() } }

    private fun openPage(p: PageActivity.Page) = startActivity(Intent(this, PageActivity::class.java)
        .putExtra(PageActivity.EXTRA_ID, p.id).putExtra(PageActivity.EXTRA_LABEL, p.label))

    override fun onOptionsItemSelected(item: MenuItem): Boolean = when (item.itemId) {
        2 -> { startActivity(Intent(this, SetupActivity::class.java)); true }
        4 -> { startActivity(Intent(this, MouseActivity::class.java)); true }
        6 -> { startActivity(Intent(this, MediaActivity::class.java)); true }
        5 -> { startActivity(Intent(this, AskActivity::class.java)); true }
        7 -> { startActivity(Intent(this, ProblemsActivity::class.java)); true }
        else -> pages.getOrNull(item.itemId - PAGE_ITEM)?.let { openPage(it); true } ?: super.onOptionsItemSelected(item)
    }

    @Deprecated("the back key closes an open room first")
    override fun onBackPressed() {
        if (section == "rooms" && room != null) { openRoom(null); return }
        @Suppress("DEPRECATION") super.onBackPressed()
    }

    private fun load() {
        setStatus(getString(R.string.connecting))
        io.execute {
            try {
                val scr = HomeApi.ui(this, lang())
                val me = try { HomeApi.me(this) } catch (_: Exception) { null }
                PhonePrefs.fromMe(this, me)                                  // the app's settings from the dashboard; a log it asked for
                val isAdmin = me?.optBoolean("admin") == true
                val count = try { if (isAdmin) HomeApi.problems(this, "").optInt("count") else 0 } catch (_: Exception) { 0 }
                val listed = PageActivity.list(this, scr)
                main.post {
                    screen = scr
                    render()
                    setPages(listed)
                    if (isAdmin != admin || count != problemCount) { admin = isAdmin; problemCount = count; invalidateOptionsMenu() }
                    wantDevice?.let { openDevice(it) }
                    connectLive()
                    askBeacons()
                }
            } catch (e: Exception) {
                main.post {
                    if (e is HomeApi.ApiError && e.code == 401) setPages(emptyList())
                    setStatus(errorText(e)); retryLater { load() }
                }
            }
        }
    }

    /** Room finding was turned on in the dashboard: Android's permission for the scan is asked once (Settings shows how it stands). */
    private fun askBeacons() {
        val p = getSharedPreferences("yash", MODE_PRIVATE)
        if (!Beacons.enabled(this) || Beacons.allowed(this) || p.getBoolean(PhonePrefs.BEACON_ASKED, false)) return
        p.edit().putBoolean(PhonePrefs.BEACON_ASKED, true).apply()
        requestPermissions(arrayOf(Beacons.permission()), 11)
    }

    // ---- cloud /state (works without the home server): shown only while the house cannot be reached ----------
    private fun attachCloud() {
        FirebaseDatabase.getInstance().getReference("i18n").child(lang()).get().addOnSuccessListener { snap ->
            @Suppress("UNCHECKED_CAST")
            dict = (snap.value as? Map<String, String>) ?: emptyMap()
            renderCloud(StateCache.load(this))
        }
        renderCloud(StateCache.load(this))
        if (cloudListener != null) return
        cloudListener = object : ValueEventListener {
            override fun onDataChange(snap: DataSnapshot) {
                StateCache.save(this@DashboardActivity, snap.value)
                renderCloud(StateCache.load(this@DashboardActivity))
            }
            override fun onCancelled(err: DatabaseError) { Prefs.logEvent(this@DashboardActivity, "state: ${err.message}") }
        }.also { FirebaseDatabase.getInstance().getReference("state").addValueEventListener(it) }
    }

    private fun renderCloud(st: JSONObject) {
        cloudBox.removeAllViews()
        if (st.length() == 0 || online) return
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(14), dp(10), dp(14), dp(10))
            setBackgroundResource(R.drawable.card_bg)
            layoutParams = LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(8) }
        }
        box.addView(TextView(this).apply { text = getString(R.string.cloud_title); textSize = 17f; typeface = heading; setTextColor(getColor(R.color.brand_primary)) })
        var newest = 0L
        st.keys().asSequence().mapNotNull { st.optJSONObject(it) }.sortedBy { loc(it, "label") }.forEach { e ->
            newest = maxOf(newest, e.optLong("ts"))
            box.addView(TextView(this).apply { textSize = 15f; setPadding(0, dp(4), 0, dp(4)); text = "${loc(e, "label")}: ${cloudValue(e)}" })
        }
        if (newest > 0) box.addView(TextView(this).apply {
            textSize = 12f; setTextColor(getColor(R.color.brand_muted))
            text = getString(R.string.cloud_age, java.text.SimpleDateFormat("dd.MM HH:mm", java.util.Locale.US).format(java.util.Date(newest)))
        })
        cloudBox.addView(box)
    }

    private fun lang() = resources.configuration.locales[0].language

    /** /state texts are English keys; /i18n/<lang> (published by the bridge from the plug-in i18n.json) translates them. */
    private var dict: Map<String, String> = emptyMap()
    private fun tr(s: String) = dict[s.replace(Regex("[.#$/\\[\\]]"), "_")] ?: s
    private fun loc(e: JSONObject, key: String) = tr(e.optString(key))

    private fun cloudValue(e: JSONObject): String {
        val v = e.opt("v")
        return when (e.optString("kind")) {
            "bool" -> if (truthy(v)) loc(e, "on").ifEmpty { getString(R.string.yes) } else loc(e, "off").ifEmpty { getString(R.string.no) }
            "enum" -> tr(e.optJSONObject("map")?.optString(v.toString(), v.toString()) ?: v.toString())
            "num" -> ((v as? Number)?.let { String.format(java.util.Locale.US, "%.1f", it.toDouble()) } ?: v.toString()) +
                     e.optString("unit").let { if (it.isEmpty()) "" else " $it" }
            else -> v?.toString() ?: "-"
        }
    }

    private fun connectLive() {
        ws?.close(1000, null)
        ws = HomeApi.live(this, { snap -> main.post { state = snap; setOnline(true); applyState() } },
            { why -> main.post { setStatus(getString(R.string.offline, why)); retryLater { connectLive() } } })
    }

    private fun retryLater(what: () -> Unit) {
        if (!started) return
        main.removeCallbacksAndMessages(null)
        main.postDelayed({ if (started) what() }, 5000)
    }

    private fun errorText(e: Exception) = when {
        e is HomeApi.ApiError && e.code == 401 -> getString(R.string.bad_token)
        else -> getString(R.string.offline, e.message ?: e.javaClass.simpleName)
    }

    /** The line at the top says only what is wrong (connecting, offline); while the house answers it is gone. */
    private fun setStatus(s: String) { statusView.text = s; statusView.visibility = View.VISIBLE; setOnline(false) }

    private fun setOnline(on: Boolean) {
        if (on) statusView.visibility = View.GONE
        if (on == online) return
        online = on
        renderCloud(StateCache.load(this))
    }

    // ---- the sections: the house's tabs (/api/family/me/ui) grouped; rooms as a grid ------------------------
    private fun tabList(): List<JSONObject> = screen.optJSONArray("tabs")?.let { a -> (0 until a.length()).map { a.getJSONObject(it) } } ?: emptyList()

    private fun cardsOf(t: JSONObject?): List<JSONObject> = t?.optJSONArray("cards")?.let { a -> (0 until a.length()).map { a.getJSONObject(it) } } ?: emptyList()

    private fun tab(id: String) = tabList().firstOrNull { it.optString("id") == id }

    private fun roomTabs() = tabList().filter { it.optString("id").startsWith("room:") }

    private fun sections(): List<Pair<String, Int>> = listOfNotNull("my" to R.string.nav_home, if (roomTabs().isNotEmpty()) "rooms" to R.string.nav_rooms else null,
        if (tab("sec") != null) "sec" to R.string.tab_security else null, "all" to R.string.tab_all)

    private fun go(s: String) {
        section = s; if (s != "rooms") room = null
        getPreferences(MODE_PRIVATE).edit().putString("section", section).putString("room", room).apply()
        render()
    }

    /** The app's main screen: Home, no room open, scrolled to the top (the wordmark, and a screen's wordmark back here). */
    private fun home() { room = null; go("my"); scroll.post { scroll.scrollTo(0, 0) } }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (intent.getBooleanExtra(Header.EXTRA_HOME, false) && ::scroll.isInitialized) home()
        intent.getStringExtra(EXTRA_DEVICE)?.let { wantDevice = it; if (screen.has("tabs")) openDevice(it) }
    }

    /** A device's whole card (a problem's button): the first tile of it on this phone's screen; none - a word why not. */
    private fun openDevice(dev: String) {
        wantDevice = null
        val c = tabList().asSequence().flatMap { cardsOf(it).asSequence() }.firstOrNull { it.optString("id") == dev }
        if (c != null) openCard(c) else Toast.makeText(this, R.string.problems_no_device, Toast.LENGTH_LONG).show()
    }

    private fun openRoom(id: String?) { room = id; getPreferences(MODE_PRIVATE).edit().putString("room", room).apply(); render() }

    private fun render() {
        navRow.removeAllViews(); list.removeAllViews(); tileBinders.clear(); binders = tileBinders
        val secs = sections()
        if (secs.none { it.first == section }) section = "my"
        if (room != null && roomTabs().none { it.optString("id") == room }) room = null
        for ((id, label) in secs) navRow.addView(Button(this, null, android.R.attr.borderlessButtonStyle).apply {
            text = getString(label); isAllCaps = false; textSize = 14f; tag = id
            typeface = if (id == section) heading else android.graphics.Typeface.SANS_SERIF
            setTextColor(getColor(if (id == section) R.color.brand_primary else R.color.brand_muted))
            setOnClickListener { if (id == section && id == "rooms") openRoom(null) else go(id) }
        }, LinearLayout.LayoutParams(0, MATCH_PARENT, 1f))
        when (section) {
            "my" -> {
                val t = tab("my"); val cards = cardsOf(t)
                if (t?.optString("from") == "favourites" && cards.isNotEmpty()) list.addView(note(getString(R.string.home_from_favourites)))
                if (cards.isEmpty()) list.addView(note(getString(R.string.home_empty))) else grid(cards, editable = true)
                list.addView(Button(this, null, android.R.attr.borderlessButtonStyle).apply {
                    text = getString(R.string.home_add); isAllCaps = false; setTextColor(getColor(R.color.brand_primary))
                    setOnClickListener { addToHome() }
                })
                if (cards.isNotEmpty()) list.addView(note(getString(R.string.home_edit_hint)))
            }
            "rooms" -> if (room == null) roomGrid() else {
                val t = tab(room!!)
                list.addView(Button(this, null, android.R.attr.borderlessButtonStyle).apply {
                    text = getString(R.string.rooms_back); isAllCaps = false; gravity = Gravity.START or Gravity.CENTER_VERTICAL
                    setTextColor(getColor(R.color.brand_primary)); setOnClickListener { openRoom(null) }
                })
                list.addView(TextView(this).apply { text = t?.optString("title"); textSize = 22f; typeface = heading; setPadding(dp(4), 0, 0, dp(4)) })
                grid(cardsOf(t))
            }
            "sec" -> grid(cardsOf(tab("sec")))
            "all" -> allView()
        }
        if (list.childCount == 0) list.addView(note(getString(R.string.empty)))
        applyState()
    }

    private fun note(s: String) = TextView(this).apply { text = s; textSize = 14f; setTextColor(getColor(R.color.brand_muted)); setPadding(dp(6), dp(12), dp(6), dp(4)) }

    /** The rooms as tiles, two in a row: the name, how many of its things are on, its temperature when one is read there. */
    private fun roomGrid() {
        val rooms = roomTabs()
        rooms.chunked(2).forEach { pair ->
            val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            pair.forEach { t ->
                val cards = cardsOf(t)
                val box = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL; setPadding(dp(14), dp(12), dp(14), dp(12)); minimumHeight = dp(96)
                    setBackgroundResource(R.drawable.card_bg); isClickable = true; isFocusable = true
                    setOnClickListener { openRoom(t.optString("id")) }
                }
                box.addView(TextView(this).apply { text = t.optString("title"); textSize = 17f; typeface = heading; maxLines = 2
                    ellipsize = android.text.TextUtils.TruncateAt.END })
                val info = TextView(this).apply { textSize = 13f; setTextColor(getColor(R.color.brand_muted)) }
                box.addView(info)
                binders += { st ->
                    val on = cards.count { c -> items(c).any { it.optString("t") == "switch" && truthy(value(st, it.optString("dev", c.optString("id")), it.optString("code"))) } }
                    val temp = cards.asSequence().flatMap { c -> items(c).asSequence() }
                        .firstOrNull { it.optString("t") == "value" && it.optString("code").contains("temperature") }
                        ?.let { (value(st, it.optString("dev"), it.optString("code")) as? Number)?.let { v -> String.format(java.util.Locale.US, "%.1f\u00b0", v.toDouble()) } }
                    info.text = listOfNotNull(temp, if (on > 0) getString(R.string.n_on, on) else null,
                        resources.getQuantityString(R.plurals.n_devices, cards.size, cards.size)).joinToString(" \u00b7 ")
                }
                row.addView(box, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f).apply { setMargins(dp(4), dp(4), dp(4), dp(4)) })
            }
            if (pair.size == 1) row.addView(View(this), LinearLayout.LayoutParams(0, 1, 1f).apply { setMargins(dp(4), 0, dp(4), 0) })
            list.addView(row)
        }
    }

    /** All: a search box and every device as a tile, by room. */
    private fun allView() {
        val cards = cardsOf(tab("all"))
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        fun fill() {
            box.removeAllViews(); tileBinders.clear(); binders = tileBinders
            val q = query.trim().lowercase()
            val hit = cards.filter { q.isEmpty() || it.optString("title").lowercase().contains(q) || it.optString("sub").lowercase().contains(q) }
            hit.groupBy { it.optString("sub") }.toSortedMap(compareBy({ it.isEmpty() }, { it })).forEach { (r, cs) ->
                box.addView(caption(r.ifEmpty { getString(R.string.no_room) }))
                grid(cs, box)
            }
            if (hit.isEmpty()) box.addView(note(getString(R.string.empty)))
        }
        list.addView(EditText(this).apply {
            hint = getString(R.string.search_hint); setText(query); isSingleLine = true
            addTextChangedListener(object : android.text.TextWatcher {
                override fun beforeTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
                override fun onTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
                override fun afterTextChanged(s: android.text.Editable?) { query = s?.toString() ?: ""; fill(); applyState() }
            })
        })
        list.addView(box); fill()
    }

    private fun items(c: JSONObject): List<JSONObject> = c.optJSONArray("items")?.let { a -> (0 until a.length()).map { a.getJSONObject(it) } } ?: emptyList()

    private fun grid(cards: List<JSONObject>, into: LinearLayout = list, editable: Boolean = false) {
        cards.chunked(2).forEach { pair ->
            val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            pair.forEach { row.addView(tileView(it).apply { if (editable) setOnLongClickListener { _ -> editTile(it); true } }, LinearLayout.LayoutParams(0, MATCH_PARENT, 1f).apply { setMargins(dp(4), dp(4), dp(4), dp(4)) }) }
            if (pair.size == 1) row.addView(View(this), LinearLayout.LayoutParams(0, MATCH_PARENT, 1f).apply { setMargins(dp(4), 0, dp(4), 0) })
            into.addView(row)
        }
    }

    /** A compact tile: its name, what it is doing now, and its switch when it has one it may use; a tap opens its whole card. */
    private fun tileView(c: JSONObject): View {
        val dev = c.optString("id")
        val its = items(c)
        val sw = its.firstOrNull { it.optString("t") == "switch" }
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; setPadding(dp(12), dp(10), dp(8), dp(10)); minimumHeight = dp(92)
            setBackgroundResource(R.drawable.card_bg); isClickable = true; isFocusable = true
            setOnClickListener { openCard(c) }
        }
        val head = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.TOP }
        head.addView(TextView(this).apply { text = c.optString("title"); textSize = 15f; typeface = heading; maxLines = 2
            ellipsize = android.text.TextUtils.TruncateAt.END }, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        val toggle = if (sw != null && !sw.optBoolean("ro")) SwitchCompat(this).also { head.addView(it) } else null
        box.addView(head)
        val now = TextView(this).apply { textSize = 13f; setTextColor(getColor(R.color.brand_muted)); maxLines = 2
            ellipsize = android.text.TextUtils.TruncateAt.END; setPadding(0, dp(4), 0, 0) }
        box.addView(now)
        if (toggle != null) {
            val sdev = sw!!.optString("dev", dev); val code = sw.optString("code")
            var binding = false
            toggle.setOnCheckedChangeListener { _, on ->
                if (binding) return@setOnCheckedChangeListener
                if (sw.optBoolean("confirm_off") && !on) {
                    AlertDialog.Builder(this).setTitle(R.string.unlock_title).setMessage(getString(R.string.unlock_text, c.optString("title")))
                        .setPositiveButton(R.string.unlock_ok) { _, _ -> send(sdev, code, false) }
                        .setNegativeButton(android.R.string.cancel) { _, _ -> binding = true; toggle.isChecked = true; binding = false }
                        .setOnCancelListener { binding = true; toggle.isChecked = true; binding = false }
                        .show()
                } else send(sdev, code, on)
            }
            binders += { st -> if (!recentlyTouched("$sdev/$code")) { binding = true; toggle.isChecked = truthy(value(st, sdev, code)); binding = false } }
        }
        binders += { st ->
            val s = st.optJSONObject(dev)
            val switches = its.filter { it.optString("t") == "switch" }
            val anyOn = switches.any { truthy(value(st, it.optString("dev", dev), it.optString("code"))) }
            if (switches.isNotEmpty()) tint(box, anyOn)
            box.alpha = if (s?.optBoolean("online") == true) 1f else 0.45f
            now.text = when {
                s?.optBoolean("online") != true -> getString(R.string.tile_offline)
                switches.isNotEmpty() -> getString(if (anyOn) R.string.tile_on else R.string.tile_off)
                else -> its.firstOrNull { it.optString("t") == "value" }?.let { v ->
                    val x = value(st, v.optString("dev", dev), v.optString("code"))
                    if (x == null || x == JSONObject.NULL) "-" else (if (x is Double) String.format(java.util.Locale.US, "%.1f", x) else x.toString()) +
                        v.optString("unit").let { u -> if (u.isEmpty()) "" else " $u" }
                } ?: ""
            }
        }
        return box
    }

    // ---- Home edited on the phone: the same screen the dashboard edits (Family -> phone -> Screen), PUT /api/family/me/screen ----
    private fun pick(o: JSONObject?) = o?.let { JSONObject().put("dev", it.optString("dev")).put("code", it.optString("code")) }

    /** What Home shows now as {dev, code}: its own items, or the house favourites it shows until it has some. */
    private fun homeItems(): MutableList<JSONObject> = cardsOf(tab("my")).mapNotNull { pick(it.optJSONObject("my") ?: it.optJSONObject("fav")) }.toMutableList()

    private fun same(a: JSONObject, b: JSONObject) = a.optString("dev") == b.optString("dev") && a.optString("code") == b.optString("code")

    private fun saveHome(items: List<JSONObject>) {
        android.widget.Toast.makeText(this, R.string.home_saving, android.widget.Toast.LENGTH_SHORT).show()
        io.execute {
            try {
                HomeApi.putScreen(this, JSONArray(items))
                val scr = HomeApi.ui(this, lang())
                val listed = PageActivity.list(this, scr)
                main.post { screen = scr; render(); setPages(listed) }
            } catch (e: Exception) {
                main.post { android.widget.Toast.makeText(this, HomeApi.why(e), android.widget.Toast.LENGTH_LONG).show() }
            }
        }
    }

    /** A long press on a Home tile: earlier, later, first, last, or off Home. */
    private fun editTile(c: JSONObject) {
        val me = pick(c.optJSONObject("my") ?: c.optJSONObject("fav")) ?: return
        val items = homeItems()
        val i = items.indexOfFirst { same(it, me) }
        if (i < 0) return
        val acts = listOf(R.string.home_earlier, R.string.home_later, R.string.home_first, R.string.home_last, R.string.home_remove)
        AlertDialog.Builder(this).setTitle(c.optString("title"))
            .setItems(acts.map { getString(it) }.toTypedArray()) { _, w ->
                val x = items.removeAt(i)
                when (w) {
                    0 -> items.add((i - 1).coerceAtLeast(0), x)
                    1 -> items.add((i + 1).coerceAtMost(items.size), x)
                    2 -> items.add(0, x)
                    3 -> items.add(x)
                    else -> {}
                }
                saveHome(items)
            }.setNegativeButton(android.R.string.cancel, null).show()
    }

    /** "+": a device this phone may see (searched by name or room), whole or one of its items, at the end of Home. */
    private fun addToHome() {
        io.execute {
            try {
                val o = HomeApi.getJson(this, "/api/family/me/screen/options?lang=" + java.net.URLEncoder.encode(lang(), "UTF-8"))
                val a = o.optJSONArray("devices") ?: JSONArray()
                val devs = (0 until a.length()).map { a.getJSONObject(it) }
                main.post { chooseDevice(devs) }
            } catch (e: Exception) {
                main.post { android.widget.Toast.makeText(this, HomeApi.why(e), android.widget.Toast.LENGTH_LONG).show() }
            }
        }
    }

    private fun chooseDevice(devs: List<JSONObject>) {
        val label = { d: JSONObject -> d.optString("name") + d.optString("room").let { if (it.isEmpty()) "" else " \u00b7 $it" } }
        var shown = devs
        val adapter = android.widget.ArrayAdapter(this, android.R.layout.simple_list_item_1, devs.map(label).toMutableList())
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(16), dp(4), dp(16), 0) }
        val listView = android.widget.ListView(this).apply { this.adapter = adapter }
        lateinit var dlg: AlertDialog
        box.addView(EditText(this).apply {
            hint = getString(R.string.search_hint); isSingleLine = true
            addTextChangedListener(object : android.text.TextWatcher {
                override fun beforeTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
                override fun onTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
                override fun afterTextChanged(s: android.text.Editable?) {
                    val q = s?.toString()?.trim()?.lowercase() ?: ""
                    shown = devs.filter { q.isEmpty() || label(it).lowercase().contains(q) }
                    adapter.clear(); adapter.addAll(shown.map(label))
                }
            })
        })
        box.addView(listView, LinearLayout.LayoutParams(MATCH_PARENT, dp(380)))
        listView.setOnItemClickListener { _, _, pos, _ -> dlg.dismiss(); chooseItem(shown[pos]) }
        dlg = AlertDialog.Builder(this).setTitle(R.string.home_add).setView(box).setNegativeButton(android.R.string.cancel, null).create()
        dlg.show()
    }

    private fun chooseItem(d: JSONObject) {
        val a = d.optJSONArray("items") ?: JSONArray()
        val choices = listOf("" to getString(R.string.home_whole)) + (0 until a.length()).map { a.getJSONObject(it) }.map { it.optString("code") to it.optString("label") }
        fun add(code: String) {
            val items = homeItems()
            val x = JSONObject().put("dev", d.optString("dev")).put("code", code)
            if (items.any { same(it, x) }) { android.widget.Toast.makeText(this, R.string.home_already, android.widget.Toast.LENGTH_SHORT).show(); return }
            items.add(x); saveHome(items)
        }
        if (choices.size == 1) { add(""); return }
        AlertDialog.Builder(this).setTitle(d.optString("name"))
            .setItems(choices.map { it.second }.toTypedArray()) { _, w -> add(choices[w].first) }
            .setNegativeButton(android.R.string.cancel, null).show()
    }

    /** The whole card of a tile: every item, live, in a sheet over the screen. */
    private fun openCard(c: JSONObject) {
        sheetBinders.clear(); binders = sheetBinders
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(20), dp(4), dp(20), dp(8)) }
        if (c.optString("sub").isNotEmpty()) box.addView(note(c.optString("sub")))
        for (it in items(c)) box.addView(itemView(it, c.optString("title")))
        binders = tileBinders
        val d = AlertDialog.Builder(this).setTitle(c.optString("title")).setView(ScrollView(this).apply { addView(box) })
            .setPositiveButton(R.string.close, null).create()
        d.setOnDismissListener { sheetBinders.clear() }
        d.show()
        for (b in sheetBinders) b(state)
    }

    private fun caption(t: String) = TextView(this).apply {
        text = t.uppercase(); textSize = 12f; isSingleLine = true; ellipsize = android.text.TextUtils.TruncateAt.END; setTextColor(getColor(R.color.brand_muted)); setPadding(dp(3), dp(10), 0, dp(2)) }

    private fun paint(v: View, sel: Boolean) {
        v.background = android.graphics.drawable.GradientDrawable().apply {
            cornerRadius = dp(14).toFloat(); setColor(if (sel) getColor(R.color.brand_fill) else getColor(R.color.rm_key)) }
        when (v) {
            // cool, heat, dry keep their own colour (a dark rim reads on the lit fill); the rest turn white
            is android.widget.ImageButton -> if (sel && v.tag != KEEP_COLOUR) v.setColorFilter(android.graphics.Color.WHITE) else v.clearColorFilter()
            is Button -> v.setTextColor(if (sel) android.graphics.Color.WHITE else getColor(R.color.brand_text))
        }
    }

    /** One item of a card, drawn by its type; a type this app does not know shows its label. */
    private fun itemView(it: JSONObject, title: String): View {
        val dev = it.optString("dev"); val code = it.optString("code"); val label = it.optString("label")
        val ro = it.optBoolean("ro")
        val view = when (it.optString("t")) {
            "switch" -> switchView(dev, code, label, title, it.optBoolean("confirm_off"))
            "slider" -> sliderView(dev, code, label, it)
            "select" -> selectView(dev, code, label, it.optJSONArray("options") ?: JSONArray())
            "value" -> valueView(dev, code, label, it.optString("unit"))
            "remote" -> remoteView(it.optJSONArray("keys") ?: JSONArray())
            else -> TextView(this).apply { text = label; textSize = 15f; setPadding(0, dp(4), 0, dp(4)) }
        }
        if (ro) { view.isEnabled = false; view.alpha = 0.6f; disable(view) }
        return view
    }

    private fun disable(v: View) {
        v.isEnabled = false
        if (v is android.view.ViewGroup) for (i in 0 until v.childCount) disable(v.getChildAt(i))
    }

    private fun switchView(dev: String, code: String, label: String, title: String, confirmOff: Boolean): View {
        val sw = SwitchCompat(this).apply { text = label.ifEmpty { getString(R.string.power) }; minHeight = dp(44); isSingleLine = true; ellipsize = android.text.TextUtils.TruncateAt.END }
        var binding = false
        sw.setOnCheckedChangeListener { _, on ->
            if (binding) return@setOnCheckedChangeListener
            if (confirmOff && !on) {
                // opening a door is the one action that must not happen by a stray tap
                AlertDialog.Builder(this)
                    .setTitle(R.string.unlock_title).setMessage(getString(R.string.unlock_text, title))
                    .setPositiveButton(R.string.unlock_ok) { _, _ -> send(dev, code, false) }
                    .setNegativeButton(android.R.string.cancel) { _, _ -> binding = true; sw.isChecked = true; binding = false }
                    .setOnCancelListener { binding = true; sw.isChecked = true; binding = false }
                    .show()
            } else send(dev, code, on)
        }
        binders += { st -> if (!recentlyTouched("$dev/$code")) { binding = true; sw.isChecked = truthy(value(st, dev, code)); binding = false } }
        return sw
    }

    /** pct: 0..100 sent, min..max the state's raw scale; values: the knob stops at these and sends them; else min..max as is. */
    private fun sliderView(dev: String, code: String, label: String, it: JSONObject): View {
        val vals = it.optJSONArray("values")?.let { a -> (0 until a.length()).map { a.get(it).toString() } }
        val pct = it.optBoolean("pct"); val lo = it.optDouble("min", 0.0); val hi = it.optDouble("max", 100.0)
        val unit = it.optString("unit")
        val row = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val line = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        val big = TextView(this).apply { textSize = if (vals != null) 30f else 16f; typeface = heading; setPadding(dp(8), 0, 0, 0) }
        val bar = SeekBar(this).apply { max = vals?.let { (it.size - 1).coerceAtLeast(0) } ?: if (pct) 100 else (hi - lo).toInt().coerceAtLeast(1); minimumHeight = dp(36) }
        fun shown(p: Int) = (vals?.getOrNull(p) ?: if (pct) "$p%" else (lo + p).toInt().toString()) + (if (vals != null) unit else "")
        var dragging = false
        bar.setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(s: SeekBar, p: Int, user: Boolean) { if (user) big.text = shown(p) }
            override fun onStartTrackingTouch(s: SeekBar) { dragging = true }
            override fun onStopTrackingTouch(s: SeekBar) {
                dragging = false
                val v: Any = vals?.getOrNull(s.progress) ?: if (pct) s.progress else (lo + s.progress).toInt()
                send(dev, code, v)
            }
        })
        binders += { st ->
            val raw = value(st, dev, code)
            val p = when {
                raw == null || raw == JSONObject.NULL -> null
                vals != null -> vals.indexOfFirst { v -> v == raw.toString() || (raw as? Number)?.toDouble() == v.toDoubleOrNull() }.takeIf { it >= 0 }
                pct -> (raw as? Number)?.let { (((it.toDouble() - lo) / ((hi - lo).takeIf { d -> d != 0.0 } ?: 1.0)) * 100).toInt().coerceIn(0, 100) }
                else -> (raw as? Number)?.let { (it.toDouble() - lo).toInt().coerceIn(0, bar.max) }
            }
            if (!dragging && !recentlyTouched("$dev/$code") && p != null) { bar.progress = p; big.text = shown(p) }
        }
        row.addView(caption(label))
        line.addView(bar, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f)); line.addView(big)
        row.addView(line)
        return row
    }

    /** A row of choices: an icon when the app has one for the value (ac_<value>), else its label; the current one lit. */
    private fun selectView(dev: String, code: String, label: String, options: JSONArray): View {
        val row = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        row.addView(caption(label))
        val chips = (0 until options.length()).map { i ->
            val o = options.getJSONArray(i); val v = o.get(0).toString(); val name = o.optString(1, v)
            val res = resources.getIdentifier("ac_" + v.lowercase().replace(Regex("[^a-z0-9_]"), "_"), "drawable", packageName)
            val b: View = if (res != 0) android.widget.ImageButton(this).apply {
                setImageResource(res); scaleType = android.widget.ImageView.ScaleType.CENTER_INSIDE; setPadding(dp(10), dp(10), dp(10), dp(10))
                if (v.lowercase() in COLOURED) tag = KEEP_COLOUR }
            else Button(this, null, android.R.attr.borderlessButtonStyle).apply {
                text = name; isAllCaps = false; Remote.oneLine(this); setPadding(dp(6), 0, dp(6), 0)
            }
            b.contentDescription = name
            b.setOnClickListener { send(dev, code, v) }
            v to b
        }
        // as many in a row as their words allow: a long name gets a wider key; one line always (the type shrinks to fit)
        val longest = (0 until options.length()).maxOfOrNull { options.getJSONArray(it).optString(1, "").length } ?: 0
        val perRow = when { longest > 12 -> 2; longest > 7 -> 3; else -> 4 }
        chips.chunked(perRow).forEach { line ->
            row.addView(LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                line.forEach { (_, b) ->
                    addView(b, LinearLayout.LayoutParams(0, dp(46), 1f).apply { setMargins(dp(3), dp(3), dp(3), dp(3)) })
                }
                repeat(perRow - line.size) { addView(View(this@DashboardActivity), LinearLayout.LayoutParams(0, 1, 1f)) }
            })
        }
        binders += { st -> if (!recentlyTouched("$dev/$code")) { val cur = value(st, dev, code)?.toString(); for ((v, b) in chips) paint(b, v == cur) } }
        return row
    }

    private fun valueView(dev: String, code: String, label: String, unit: String): View {
        val tv = TextView(this).apply { textSize = 15f; gravity = Gravity.START; setPadding(0, dp(4), 0, dp(4)); isSingleLine = true; ellipsize = android.text.TextUtils.TruncateAt.END }
        binders += { st ->
            val v = value(st, dev, code)
            val shown = when {
                v == null || v == JSONObject.NULL -> "-"
                v is Boolean -> getString(if (v) R.string.yes else R.string.no)
                v is Double -> String.format(java.util.Locale.US, "%.1f", v)
                else -> v.toString()
            }
            tv.text = listOf(label, "$shown ${if (shown != "-") unit else ""}".trim()).filter { it.isNotEmpty() }.joinToString(": ")
        }
        return tv
    }

    /** The keys sit at the places the house names (slot); a press sends its value (default on) to its own channel. */
    private fun remoteView(keys: JSONArray): View {
        val ks = (0 until keys.length()).map { keys.getJSONObject(it) }
        return Remote.build(this, ks.mapIndexed { i, k -> Remote.Key(i.toString(), k.optString("label"), k.optString("slot")) }) { idx, v ->
            val k = ks.getOrNull(idx.toIntOrNull() ?: -1) ?: return@build
            v.alpha = 0.45f; v.postDelayed({ v.alpha = 1f }, 350)
            send(k.optString("dev"), k.optString("code"), k.opt("value") ?: true)
        }
    }

    private fun value(st: JSONObject, dev: String, code: String): Any? =
        st.optJSONObject(dev)?.optJSONObject("values")?.opt(code)

    private fun truthy(v: Any?): Boolean = when (v) {
        is Boolean -> v
        is Number -> v.toDouble() != 0.0
        is String -> v.lowercase() in setOf("on", "true", "1", "open", "locked")
        else -> false
    }

    // a card of a unit that is on glows warm, as on the dashboard
    private fun tint(box: View, on: Boolean) {
        val surface = getColor(R.color.brand_surface)
        box.background = android.graphics.drawable.GradientDrawable(android.graphics.drawable.GradientDrawable.Orientation.TL_BR,
            intArrayOf(if (on) 0xFF322712.toInt() else surface, surface)).apply {
            cornerRadius = dp(14).toFloat(); if (on) setStroke(dp(1), 0xFF5A4A1E.toInt()) }
    }

    private fun recentlyTouched(key: String) = SystemClock.elapsedRealtime() - (touchedAt[key] ?: 0L) < 3000

    private fun applyState() { for (b in tileBinders) b(state); for (b in sheetBinders) b(state) }

    private fun send(dev: String, code: String, value: Any) {
        touchedAt["$dev/$code"] = SystemClock.elapsedRealtime()
        io.execute {
            try { HomeApi.control(this, dev, code, value) }
            catch (e: Exception) { main.post { Toast.makeText(this, errorText(e), Toast.LENGTH_LONG).show() } }
        }
    }

    private val heading: android.graphics.Typeface = android.graphics.Typeface.create("sans-serif-black", android.graphics.Typeface.NORMAL)

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
}
