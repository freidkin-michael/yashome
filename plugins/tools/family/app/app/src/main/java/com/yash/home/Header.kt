package com.yash.home

import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Typeface
import android.graphics.drawable.BitmapDrawable
import android.graphics.drawable.Drawable
import android.view.Gravity
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import androidx.appcompat.app.ActionBar
import androidx.appcompat.app.AppCompatActivity
import androidx.appcompat.content.res.AppCompatResources

/** The top of every screen: the Yash! wordmark, always there; a tap on it brings the app's main screen (Home). A screen
 *  of its own (Media, Touchmouse, Ask, Settings) shows its name beside it. An administrator's phone also has the house's
 *  problems icon on the top bar (problemsIcon), with their count. */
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

    /** The top bar's problems icon (administrators only): a warning sign; with open problems a red badge with their count. */
    fun problemsIcon(act: AppCompatActivity, count: Int): Drawable? {
        val ctx = act.supportActionBar?.themedContext ?: act            // the bar's colours: a light sign on the dark bar
        val sign = AppCompatResources.getDrawable(ctx, R.drawable.ic_problems)?.mutate() ?: return null
        if (count <= 0) return sign
        val d = act.resources.displayMetrics.density
        val size = (24 * d).toInt()
        val bmp = Bitmap.createBitmap(size, size, Bitmap.Config.ARGB_8888)
        val c = Canvas(bmp)
        sign.setBounds(0, 0, size, size); sign.draw(c)
        val r = 7 * d
        c.drawCircle(size - r, r, r, Paint(Paint.ANTI_ALIAS_FLAG).apply { color = act.getColor(R.color.problem_alert) })
        val p = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Color.WHITE; textSize = 10 * d; typeface = Typeface.DEFAULT_BOLD; textAlign = Paint.Align.CENTER
        }
        c.drawText(if (count > 9) "9+" else count.toString(), size - r, r - (p.descent() + p.ascent()) / 2, p)
        return BitmapDrawable(act.resources, bmp)
    }
}
