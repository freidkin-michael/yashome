package com.yash.home

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import org.json.JSONObject

/** Something the owners must hear of (the house's core.owner_notice, e.g. a Thread border router without its radio):
 *  {cmd: notice, key, title, text} from the live link or a pull, already in the house's language. An administrator's phone
 *  gets it (the house sends it to no other). One notification per key: the house's next notice with that key ("it is back")
 *  replaces it. A tap opens the house's problems at the one it names (ProblemsActivity), whether the app is closed, in the
 *  background or open. No secret comes. */
object Notice {
    private const val CH = "notice"
    private const val BASE_ID = 3000
    private val KEY_RE = Regex("[A-Za-z0-9_.:-]{1,64}")

    fun show(ctx: Context, j: JSONObject) {
        val key = j.optString("key")
        if (!KEY_RE.matches(key)) return
        val title = j.optString("title").filter { it >= ' ' }.take(80)
        val text = j.optString("text").filter { it >= ' ' }.take(300)
        if (title.isEmpty() && text.isEmpty()) return
        if (Build.VERSION.SDK_INT >= 33 &&
            ctx.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            Prefs.logEvent(ctx, "notice: notifications not allowed")
            return
        }
        val nm = ctx.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CH, ctx.getString(R.string.ch_notice), NotificationManager.IMPORTANCE_HIGH).apply {
            lockscreenVisibility = Notification.VISIBILITY_PRIVATE
        })
        val n = BASE_ID + (key.hashCode() and 0x3ff)
        // the key's own data: two keys never share one PendingIntent (and so its extras), whatever their request codes
        val open = Intent(ctx, ProblemsActivity::class.java).putExtra(ProblemsActivity.EXTRA_KEY, key)
            .setData(ProblemsActivity.noticeUri(key))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        val tap = PendingIntent.getActivity(ctx, n, open, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        nm.notify(n, NotificationCompat.Builder(ctx, CH).setSmallIcon(R.drawable.ic_launcher_foreground)
            .setContentTitle(title).setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setContentIntent(tap)
            .setAutoCancel(true)
            .setPriority(NotificationCompat.PRIORITY_HIGH).setCategory(NotificationCompat.CATEGORY_STATUS).build())
        Prefs.logEvent(ctx, "notice: $key")
    }
}
