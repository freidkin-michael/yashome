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
 *  what is heard goes to the house, which takes the loudest node placed on its map. Never more than once a minute. */
object Beacons {
    private const val SCAN_MS = 4_000L
    private const val EVERY_MS = 60_000L
    private fun p(ctx: Context) = ctx.getSharedPreferences("yash", Context.MODE_PRIVATE)

    fun enabled(ctx: Context) = p(ctx).getBoolean("beacon_room", false)
    fun setEnabled(ctx: Context, on: Boolean) = p(ctx).edit().putBoolean("beacon_room", on).apply()

    /** The Android permission a scan needs: Bluetooth scan on 12+, the location before that. */
    fun permission(): String = if (Build.VERSION.SDK_INT >= 31) Manifest.permission.BLUETOOTH_SCAN else Manifest.permission.ACCESS_FINE_LOCATION
    fun allowed(ctx: Context) = ctx.checkSelfPermission(permission()) == PackageManager.PERMISSION_GRANTED

    /** Blocking (call off the main thread): scan, tell the house, log the room when it changes. */
    fun tick(ctx: Context) {
        if (!enabled(ctx) || !allowed(ctx) || !HomeApi.configured(ctx)) return
        val now = System.currentTimeMillis()
        if (now - p(ctx).getLong("beacon_at", 0L) < EVERY_MS) return
        p(ctx).edit().putLong("beacon_at", now).apply()
        try {
            val uuid = p(ctx).getString("beacon_uuid", null) ?: HomeApi.beaconUuid(ctx).also { p(ctx).edit().putString("beacon_uuid", it).apply() }
            val heard = scan(ctx, uuid)
            val room = HomeApi.near(ctx, JSONArray(heard.map { (mac, rssi) -> JSONObject().put("mac", mac).put("rssi", rssi) }))
            Prefs.logChange(ctx, "room", "room: ${room ?: "-"} (${heard.size} beacon(s))")
        } catch (e: Exception) {
            Prefs.logChange(ctx, "room", "room finding failed: ${e.message}")
        }
    }

    /** iBeacon = Apple manufacturer data 0x02 0x15 + the 16-byte UUID; the loudest reading per address. */
    @SuppressLint("MissingPermission")
    private fun scan(ctx: Context, uuid: String): Map<String, Int> {
        val scanner = (ctx.getSystemService(Context.BLUETOOTH_SERVICE) as BluetoothManager).adapter?.bluetoothLeScanner ?: return emptyMap()
        val hex = uuid.replace("-", "")
        val data = ByteArray(18).also { it[0] = 0x02; it[1] = 0x15 }
        for (i in 0 until 16) data[2 + i] = hex.substring(2 * i, 2 * i + 2).toInt(16).toByte()
        val filter = ScanFilter.Builder().setManufacturerData(0x004C, data, ByteArray(18) { 0xFF.toByte() }).build()
        val best = java.util.concurrent.ConcurrentHashMap<String, Int>()
        val cb = object : ScanCallback() {
            override fun onScanResult(type: Int, r: ScanResult) {
                val mac = r.device.address.uppercase()
                best.merge(mac, r.rssi) { a, b -> maxOf(a, b) }
            }
        }
        val settings = ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build()
        scanner.startScan(listOf(filter), settings, cb)
        try { Thread.sleep(SCAN_MS) } finally { scanner.stopScan(cb) }
        return best
    }
}
