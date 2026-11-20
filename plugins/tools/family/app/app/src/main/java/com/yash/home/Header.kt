package com.yash.home

import android.content.Intent
import android.view.Gravity
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import androidx.appcompat.app.ActionBar
import androidx.appcompat.app.AppCompatActivity

/** The top of every screen: the Yash! wordmark, always there; a tap on it brings the app's main screen (Home). A screen
 *  of its own (Media, Touchmouse, Ask, Settings) shows its name beside it. */
object Header {
    const val EXTRA_HOME = "home"                      // DashboardActivity: back to Home, rooms closed, at the top

    fun apply(act: AppCompatActivity, title: String? = null, onHome: (() -> Unit)? = null) {
        val bar = act.supportActionBar ?: return
        val d = act.resources.displayMetrics.density
        val row = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
            contentDescription = act.getString(R.string.app_name); isClickable = true
            setOnClickListener {
                if (onHome != null) onHome()
                else act.startActivity(Intent(act, DashboardActivity::class.java).putExtra(EXTRA_HOME, true)
                    .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP))
            }
        }
        row.addView(ImageView(act).apply { setImageResource(R.drawable.yash_wordmark_header); adjustViewBounds = true },
            LinearLayout.LayoutParams(WRAP_CONTENT, (36 * d).toInt()))
        if (!title.isNullOrEmpty()) row.addView(TextView(act).apply {
            text = title; textSize = 16f; setPadding((10 * d).toInt(), 0, 0, 0); setTextColor(act.getColor(R.color.brand_muted))
            maxLines = 1
        })
        bar.setDisplayShowTitleEnabled(false)
        bar.setDisplayShowCustomEnabled(true)
        bar.setCustomView(row, ActionBar.LayoutParams(WRAP_CONTENT, MATCH_PARENT))
    }
}
