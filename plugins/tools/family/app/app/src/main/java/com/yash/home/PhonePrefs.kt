package com.yash.home

import android.content.Context
import android.os.Build
import android.os.Handler
import android.os.Looper
import org.json.JSONObject

/** The app's settings the house keeps for this phone (Family -> phone in the dashboard): room finding, the debug log, the language.
 *  A value the dashboard never set is null and the phone keeps its own. They come with GET me and as a "prefs" command;
 *  a "log" command (or log_wanted in me) sends the debug log to the house. */
object PhonePrefs {
    const val BEACON_ASKED = "beacon_perm_asked"              // the scan permission was asked since room finding was turned on

    fun apply(ctx: Context, p: JSONObject?) {
        if (p == null) return
        if (p.has("beacons") && !p.isNull("beacons")) {
            val on = p.optBoolean("beacons")
            if (on != Beacons.enabled(ctx)) {
                Beacons.setEnabled(ctx, on)
                if (on) ctx.getSharedPreferences("yash", Context.MODE_PRIVATE).edit().remove(BEACON_ASKED).apply()
                Prefs.logEvent(ctx, "prefs: room finding " + (if (on) "on" else "off"))
            }
        }
        if (p.has("debug") && !p.isNull("debug")) {
            val on = p.optBoolean("debug")
            if (on != Prefs.debugLog(ctx)) Prefs.setDebugLog(ctx, on)
        }
        if (p.has("lang") && !p.isNull("lang")) {
            val want = p.optString("lang")
            Handler(Looper.getMainLooper()).post {
                val cur = androidx.appcompat.app.AppCompatDelegate.getApplicationLocales().toLanguageTags()
                if (cur.substringBefore(',') != want)
                    androidx.appcompat.app.AppCompatDelegate.setApplicationLocales(androidx.core.os.LocaleListCompat.forLanguageTags(want))
            }
        }
    }

    /** GET me: its prefs, and the log when the house asked for one. Not on the main thread. */
    fun fromMe(ctx: Context, me: JSONObject?) {
        val p = me?.optJSONObject("prefs") ?: return
        apply(ctx, p)
        if (p.optBoolean("log_wanted")) sendLog(ctx)
    }

    /** The event log to the house (the Family page shows it), with the app's version, Android and the model on top. Not on the main thread. */
    fun sendLog(ctx: Context): Boolean {
        val text = "Yash! ${AppUpdate.installedName(ctx)} (${AppUpdate.installedCode(ctx)}), " +
            "Android ${Build.VERSION.RELEASE}, ${Build.MANUFACTURER} ${Build.MODEL}\n\n" + Prefs.events(ctx)
        return LogOutbox.send(ctx, text)
    }

    /** A command from the house (the live link or a pull). True when it was one of these. */
    fun command(ctx: Context, c: JSONObject): Boolean = when (c.optString("cmd")) {
        "prefs" -> { apply(ctx, c); true }
        "log" -> { Thread { sendLog(ctx) }.start(); true }
        else -> false
    }
}
