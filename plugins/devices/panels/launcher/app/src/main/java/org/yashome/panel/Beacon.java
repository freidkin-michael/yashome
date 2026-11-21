package org.yashome.panel;

import android.annotation.SuppressLint;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothManager;
import android.bluetooth.le.AdvertiseCallback;
import android.bluetooth.le.AdvertiseData;
import android.bluetooth.le.AdvertiseSettings;
import android.bluetooth.le.BluetoothLeAdvertiser;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageManager;
import android.os.Build;

import org.json.JSONObject;

/** The house's iBeacon (the family plug-in's room finding): the heartbeat answer names its UUID, major and minor,
 *  or null, and the tablet advertises it or stops. Its state goes back with the passport (caps.beacon): on, off,
 *  no_bt, no_perm, bt_off, unsupported or failed:<code>. Named classes only (d8, see Launcher). */
public final class Beacon {
    static final int APPLE = 0x004C;
    private static JSONObject last;          // the house's last wish, applied again when Bluetooth comes on
    private static String running = "";      // "uuid/major/minor" being advertised; "" = nothing
    private static String state = "off";
    private static Callback cb;
    private static boolean listening;

    private Beacon() { }

    public static synchronized String state() { return state; }

    /** What the tablet does with the wish, in the order the reasons are reported. */
    static String check(boolean wanted, boolean le, boolean allowed, boolean enabled, boolean advertiser) {
        if (!wanted) return "off";
        if (!le) return "no_bt";
        if (!allowed) return "no_perm";
        if (!enabled) return "bt_off";
        if (!advertiser) return "unsupported";
        return "on";
    }

    /** iBeacon manufacturer data: 0x02 0x15, the 16-byte UUID, major and minor big-endian, the power at 1 m. */
    static byte[] payload(String uuid, int major, int minor) {
        String hex = uuid == null ? "" : uuid.replace("-", "");
        if (!hex.matches("[0-9a-fA-F]{32}") || major < 0 || major > 65535 || minor < 0 || minor > 65535) {
            throw new IllegalArgumentException("beacon: uuid, major and minor 0-65535");
        }
        byte[] d = new byte[23];
        d[0] = 0x02;
        d[1] = 0x15;
        for (int i = 0; i < 16; i++) d[2 + i] = (byte) Integer.parseInt(hex.substring(2 * i, 2 * i + 2), 16);
        d[18] = (byte) (major >> 8);
        d[19] = (byte) major;
        d[20] = (byte) (minor >> 8);
        d[21] = (byte) minor;
        d[22] = (byte) -59;
        return d;
    }

    /** The permission advertising needs: Nearby devices on Android 12+, nothing to ask before. */
    static boolean allowed(Context c) {
        return Build.VERSION.SDK_INT < 31 || c.checkSelfPermission(android.Manifest.permission.BLUETOOTH_ADVERTISE)
                == PackageManager.PERMISSION_GRANTED;
    }

    static boolean hasLe(Context c) {
        return c.getPackageManager().hasSystemFeature(PackageManager.FEATURE_BLUETOOTH_LE);
    }

    private static BluetoothAdapter adapter(Context c) {
        BluetoothManager bm = (BluetoothManager) c.getSystemService(Context.BLUETOOTH_SERVICE);
        return bm == null ? null : bm.getAdapter();
    }

    /** The heartbeat's "beacon": {uuid, major, minor} sends it, null (or an older house without it) stops it. */
    @SuppressLint("MissingPermission")
    public static synchronized void apply(Context ctx, JSONObject b) {
        Context c = ctx.getApplicationContext();
        last = b;
        listen(c);
        byte[] data = null;
        String what = "";
        if (b != null) {
            try {
                data = payload(b.getString("uuid"), b.getInt("major"), b.getInt("minor"));
                what = b.getString("uuid") + "/" + b.getInt("major") + "/" + b.getInt("minor");
            } catch (Exception e) {
                data = null;
            }
        }
        BluetoothAdapter ad = adapter(c);
        boolean le = ad != null && hasLe(c), ok = le && allowed(c), enabled = false;
        BluetoothLeAdvertiser adv = null;
        try {
            enabled = ok && ad.isEnabled();
            if (enabled && ad.isMultipleAdvertisementSupported()) adv = ad.getBluetoothLeAdvertiser();
        } catch (SecurityException e) {
            ok = false;
        }
        String s = check(data != null, le, ok, enabled, adv != null);
        if (!"on".equals(s)) {
            stop(adv);
            state = s;
            return;
        }
        if (what.equals(running) && cb != null) return;
        stop(adv);
        AdvertiseSettings set = new AdvertiseSettings.Builder()
                .setAdvertiseMode(AdvertiseSettings.ADVERTISE_MODE_BALANCED)
                .setTxPowerLevel(AdvertiseSettings.ADVERTISE_TX_POWER_MEDIUM)
                .setConnectable(false)
                .setTimeout(0)
                .build();
        AdvertiseData d = new AdvertiseData.Builder()
                .setIncludeDeviceName(false)
                .setIncludeTxPowerLevel(false)
                .addManufacturerData(APPLE, data)
                .build();
        cb = new Callback();
        try {
            adv.startAdvertising(set, d, cb);
            running = what;
        } catch (RuntimeException e) {
            cb = null;
            running = "";
            state = "failed";
        }
    }

    @SuppressLint("MissingPermission")
    private static void stop(BluetoothLeAdvertiser adv) {
        if (cb != null && adv != null) {
            try {
                adv.stopAdvertising(cb);
            } catch (RuntimeException e) {
                // Bluetooth went off meanwhile: nothing is advertised any more
            }
        }
        cb = null;
        running = "";
    }

    static synchronized void started(Callback c, boolean ok, int code) {
        if (c != cb) return;
        if (ok || code == AdvertiseCallback.ADVERTISE_FAILED_ALREADY_STARTED) {
            state = "on";
            return;
        }
        cb = null;
        running = "";
        state = "failed:" + code;
    }

    /** Bluetooth off drops the advertising; on again, the last wish is applied at once. */
    static synchronized void changed(Context c, int st) {
        if (st == BluetoothAdapter.STATE_TURNING_OFF || st == BluetoothAdapter.STATE_OFF) {
            cb = null;
            running = "";
            if (last != null) state = "bt_off";
        } else if (st == BluetoothAdapter.STATE_ON && last != null) {
            apply(c, last);
        }
    }

    private static void listen(Context c) {
        if (listening) return;
        listening = true;
        c.registerReceiver(new BtState(), new IntentFilter(BluetoothAdapter.ACTION_STATE_CHANGED));
    }

    static final class Callback extends AdvertiseCallback {
        @Override public void onStartSuccess(AdvertiseSettings s) { started(this, true, 0); }
        @Override public void onStartFailure(int code) { started(this, false, code); }
    }

    static final class BtState extends BroadcastReceiver {
        @Override public void onReceive(Context c, Intent i) {
            changed(c, i.getIntExtra(BluetoothAdapter.EXTRA_STATE, BluetoothAdapter.ERROR));
        }
    }
}
