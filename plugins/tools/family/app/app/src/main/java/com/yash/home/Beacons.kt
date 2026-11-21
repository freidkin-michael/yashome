package com.yash.home

import android.Manifest
import android.annotation.SuppressLint
import android.bluetooth.BluetoothManager
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import org.json.JSONArray
import org.json.JSONObject

/** Room finding by the house's BLE beacons (Settings switch, off by default): a short scan for the house's iBeacon UUID,
 *  what is heard goes to the house, which takes the loudest node placed on its map or panel in a room (a panel by its
 *  major/minor too: a tablet sends from an address that changes). Never more than once a minute. */
object Beacons {
    private const val SCAN_MS = 4_000L
    private const val EVERY_MS = 60_000L
    private fun p(ctx: Context) = ctx.getSharedPreferences("yash", Context.MODE_PRIVATE)

    fun enabled(ctx: Context) = p(ctx).getBoolean("beacon_room", false)
    fun setEnabled(ctx: Context, on: Boolean) = p(ctx).edit().putBoolean("beacon_room", on).apply()

    /** The Android permission a scan needs: Bluetooth scan on 12+, the location before that. */
    fun permission(): String = if (Build.VERSION.SDK_INT >= 31) Manifest.permission.BLUETOOTH_SCAN else Manifest.permission.ACCESS_FINE_LOCATION
    fun allowed(ctx: Context) = ctx.checkSelfPermission(permission()) == PackageManager.PERMISSION_GRANTED

    /** What Settings shows under the switch: the last room and when, or why it does not run. */
    fun state(ctx: Context): String {
        if (!enabled(ctx)) return ctx.getString(R.string.beacon_off)
        if (!allowed(ctx)) return ctx.getString(R.string.beacon_no_perm)
        if (!HomeApi.configured(ctx)) return ctx.getString(R.string.log_not_paired)
        return p(ctx).getString("beacon_state", null) ?: ctx.getString(R.string.beacon_waiting)
    }

    private fun note(ctx: Context, s: String) =
        p(ctx).edit().putString("beacon_state", java.text.SimpleDateFormat("HH:mm", java.util.Locale.ROOT).format(java.util.Date()) + "  " + s).apply()

    /** Blocking (call off the main thread): scan, tell the house, log the room when it changes. */
    fun tick(ctx: Context) {
        if (!enabled(ctx) || !allowed(ctx) || !HomeApi.configured(ctx)) return
        val now = System.currentTimeMillis()
        if (now - p(ctx).getLong("beacon_at", 0L) < EVERY_MS) return
        p(ctx).edit().putLong("beacon_at", now).apply()
        try {
            val uuid = p(ctx).getString("beacon_uuid", null) ?: HomeApi.beaconUuid(ctx).also { p(ctx).edit().putString("beacon_uuid", it).apply() }
            val heard = scan(ctx, uuid)
            val room = HomeApi.near(ctx, JSONArray(heard.map { (mac, h) ->
                JSONObject().put("mac", mac).put("rssi", h.rssi).also { o -> if (h.major >= 0) o.put("major", h.major).put("minor", h.minor) }
            }))
            Prefs.logChange(ctx, "room", "room: ${room ?: "-"} (${heard.size} beacon(s))")
            note(ctx, room ?: ctx.getString(R.string.beacon_no_room, heard.size))
        } catch (e: Exception) {
            Prefs.logChange(ctx, "room", "room finding failed: ${e.message}")
            note(ctx, ctx.getString(R.string.beacon_failed, e.message ?: "?"))
        }
    }

    /** One address heard: its loudest reading, and the major/minor it sends (-1: not read). */
    data class Heard(val rssi: Int, val major: Int, val minor: Int)

    /** major and minor of iBeacon manufacturer data (0x02 0x15, UUID, major, minor, power), big-endian; null: too short. */
    fun ids(d: ByteArray?): Pair<Int, Int>? {
        if (d == null || d.size < 22) return null
        val u = { i: Int -> ((d[i].toInt() and 0xFF) shl 8) or (d[i + 1].toInt() and 0xFF) }
        return Pair(u(18), u(20))
    }

    /** iBeacon = Apple manufacturer data 0x02 0x15 + the 16-byte UUID; the loudest reading per address. */
    @SuppressLint("MissingPermission")
    private fun scan(ctx: Context, uuid: String): Map<String, Heard> {
        val scanner = (ctx.getSystemService(Context.BLUETOOTH_SERVICE) as BluetoothManager).adapter?.bluetoothLeScanner ?: return emptyMap()
        val hex = uuid.replace("-", "")
        val bytes = ByteArray(16) { i -> hex.substring(2 * i, 2 * i + 2).toInt(16).toByte() }
        val mask = ByteArray(18) { 0xFF.toByte() }
        val data = ByteArray(18).also { it[0] = 0x02; it[1] = 0x15 }
        bytes.copyInto(data, 2)
        val filters = listOf(ScanFilter.Builder().setManufacturerData(0x004C, data, mask).build())
        val best = java.util.concurrent.ConcurrentHashMap<String, Heard>()
        val cb = object : ScanCallback() {
            override fun onScanResult(type: Int, r: ScanResult) {
                val mac = r.device.address.uppercase()
                val id = ids(r.scanRecord?.getManufacturerSpecificData(0x004C))
                val h = Heard(r.rssi, id?.first ?: -1, id?.second ?: -1)
                best.merge(mac, h) { a, b -> if (b.rssi > a.rssi) b else a }
            }
        }
        val settings = ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build()
        scanner.startScan(filters, settings, cb)
        try { Thread.sleep(SCAN_MS) } finally { scanner.stopScan(cb) }
        return best
    }
}
