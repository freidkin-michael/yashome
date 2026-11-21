# panels - wall panels: a tablet in a browser, or an ESP screen

A panel is a layout of widgets (switches, dimmers, sensors, clock, weather, AC, cameras) for one wall
screen. The builder draws it; a tablet shows it in a browser; an ESP screen gets it over MQTT.

| part | where | what |
|---|---|---|
| this plug-in | the core | layouts, the Panels tab (a card per panel) and the same page in Settings -> Devices -> Panels, the builder `/panel-builder`, the kiosk page `/panel-view.html?panel=<name>`, pairing of Android tablets, Add -> "ESP screen: its first firmware over USB" |
| `discover.py` | the discovery module, run by the core's `discover` container in the host's network | invites tablets by a UDP broadcast (port 51823) while pairing is open; writes the host's neighbour table (`arp.json`) |

Files: the layouts are configuration, `plugin-data/panels/layouts.json` (kept in the house's git);
`plugin-state/panels/` holds the bound tablets (`paired.json`), the pairing window and who answered.

Setup: turn `panels` on in Settings -> Maintenance -> Plug-ins and update. `make install` /
`make update` makes the keys of `setup/env.example`. ESP screens and the launcher app also need the
`build` plug-in and a build server (Settings -> Devices -> Computers and servers).

## The Panels tab (and Settings -> Devices -> Panels)

On top: **Panel builder**, **Pair a panel** (Android tablet or ESP screen), the one **Fit content to widgets** switch for
every panel and the launcher row; nothing of the builder's own settings (they are in the builder). Each panel is a card with its
live picture (`/panel-view`); a click on the card opens it in the builder (`/panel-builder`) inside the tab,
"All panels" returns. The top of the canvas is the panel's status bar: the builder keeps new, moved and aligned widgets below it (36 px on an ESP screen, on Android the view's icon and its margin); a widget saved there earlier stays until it is moved. A widget's Icon field (bulb, socket, thermometer, drop, fan, TV, AC) is offered on any widget of an Android panel and on a toggle, dimmer, button or sensor of an ESP screen; the knob has none (the server refuses an icon elsewhere, and Save leaves it out of such a widget). The canvas draws it as the panel does: over the text, a sensor's own text as a caption above the value; yellow while the tile is on, blue on a sensor, grey otherwise. The error of a refused Save stays until the next change or Undo. A widget's **Layer** row says its place on the page ("3 of 7", 1 in front) and moves it to the front, one up, one down or to the back (the layout's order is the drawing order on both kinds of screen; each move is one Undo step); a selected widget only gets an outline and stays in its layer, and a second click on it selects the widget under it. The Panel builder button and a card open the builder in the same tab (no new window: an installed dashboard would open it as another app). A card has
only what the builder has not, as icon buttons with a tooltip: Pair again (tablet), the room, Delete; Build and flash, Open beside
and the builder settings are in the builder's header. Under them the tablet's last heartbeat, the ESP screen's MAC confirm and its firmware state. They work for an offline panel too.
Every card says its kind, with an icon: "Android tablet" (the launcher) or "ESP screen" (its own firmware).

The builder's header has **Open beside** (a screen icon, only inside the dashboard): it closes the builder and shows the panel
live in a large pane at the side of the dashboard, half the window wide and its full height (a phone: a tall bottom sheet);
presses act for real, its free edge or the arrows on its head set the width, it minimizes to a chip and stays over every tab.
Its gear opens the **builder settings**, the same for every panel and kept by the house: the snap distance, the fill from a
room (gap, tile width) and the content fit (padding, smallest and largest font, lines for a name, icon %); a change is stored
and used at once (the canvas asks its fit plans again), Esc or a click outside closes it.

The builder's left column is a palette of widget types (inline icons, no font glyphs): a click adds the type at a free place, a drag drops it where released; **Add widget** still adds a Text. Resize handles show only on the selected widget, the others get a faint dotted frame on hover and in grid mode, and **Clean preview** hides the grid, the status and corner bands, the frames and the handles to see the panel as on the wall (a view toggle, not stored, not an undo step). Properties lists only the fields the selected type draws (for example no Text, Icon or font fields on Weather, AC, Camera), the Remote key list and the side panes scroll inside themselves, and a long device name is the select's tooltip. On a fixed-size panel (a tablet, an ESP screen with our firmware, the knob) Size is read-only with its reason beside it; an Android panel's header has the Touchmouse select and the palette a line about it.

The builder also edits several widgets at once: Shift+click adds or removes one, a drag on an empty spot draws a lasso (a finger pans the canvas instead), and the group has a box, with the primary (the thick frame) named in Properties. A group moves by drag or arrows, is deleted and duplicated together, and each of these is one Undo step. The align buttons then work relative to each other (edges, centres, same width or height of the primary, equal gaps for three or more); a field that differs between the widgets shows as mixed and changes nothing until edited. While dragging or resizing, guide lines snap to the edges and centres of other widgets and of the screen (Alt, or the **Snap guides** box, turns it off); the snap distance is in the builder settings (the gear; 2-20 screen px, default 6). **Copy style** and **Paste style** (Ctrl+Alt+C and Ctrl+Alt+V) carry colours, font, size and padding to the selection and keep each widget's device and place. The canvas zooms to 50%, 100% or Fit (Ctrl+wheel too), and **Test state** (all on, all off, offline, long text) previews spacing and overflow on the canvas only: nothing of it is saved or sent to a panel.

**Fill from a room...** in the palette makes a title and one tile for every switch, light and dimmer of a room, plus its temperature and humidity, in a grid that fits the panel (below the status bar, outside the launcher corner), each bound like Device -> Channel. It shows a preview first; **Apply** is one Undo step. What does not fit goes to new pages while the panel allows pages, else it is listed, never dropped silently. **Templates...** starts a page from a layout (Clock + weather + 4 buttons, Remote + touchpad for TV, Room switches); a page that already has widgets asks first (Replace them, or On a new page). Types a panel cannot hold (a touchpad on an ESP screen) are named, not placed. Templates are data in `static/templates.json`: `{"templates": [{"id", "name" (an i18n key), "cells": [{"type", "x", "y", "w", "h", "text"?}], "portrait"?: [...], "fill"?: true}]}`, the cell numbers being fractions 0..1 of the usable area; more templates are added by editing that file only. The gap between widgets and the tile width are in the builder settings, **Fill from a room** (settings.json section `panels_fill`: `GET /api/panels/fill-settings` returns `{"gap_px": 10, "tile_px": 180}`, `PATCH` with the house key sets either one: gap 0-40, tile 120-400, else 400; a non-integer 422).

**Content fit** (`firmware/fit_engine.py`, stdlib only, next to the page engine; gen.py imports it): one engine plans how a widget's text, value and icon fill its box, the same for ESP and Android. `plan(w, kind, cfg, date_sample)` (kind `esp` or `android`) returns, in panel px from the widget's top-left, `{variant, px, lo, hi, bold, align, ellipsis, head, value_line, area: {x,y,w,h}, text: {x,y,w,h,lines,px,align}, icon: {x,y,s} | null, cap: {x,y,w,h,px,lines} | null}`, or null for a widget drawn as before (weather, ac, remote, touchmouse, camera, voice, climate; an empty or blank label/switch/button text; a date without a sample; a bad size). `variant` is `one` (label, switch, button), `clock`, `date`, `value`, `A` (the value on the last name line), `B` (the value on a line of its own) or `C` (the value alone, only when neither A nor B fits at the smallest font). The px lies within `[lo, hi]`: an Auto-size widget's `hi` is the largest font (`max_px`), a fixed size is an upper bound and is lowered to `max_px` too; an ESP screen stops at 240 px and its caption at 80 px. `align` is `left`, `center` or `right` (CSS `text-align`; LVGL `LV_TEXT_ALIGN_LEFT/CENTER/RIGHT`). `pre(plan)` is what goes before a live value (the name lines and a space, or a newline for B), `join(plan, value)` the whole text. Plans are never stored.

Each panel has a switch, its layout's `fit_content`: a panel created from now on (an Android bind, an ESP bind, a new PUT layout) starts `true`, an existing one without the key is off and looks as before, and the knob never has it. The builder's canvas bar has it for its panel; `PUT /api/panels/<name>/fit {"on": true|false}` sets one (404 an unknown panel, 400 the knob). The Panels page has one **Fit content to widgets** switch for all: `PUT /api/panels/fit-all {"on": true|false}` sets every panel but the knob, one save, and returns `{"panels": [names]}`; the switch shows on, off, or mixed (dashed, with how many are on), and a click on mixed turns all on. `PUT /api/panels/<name>/layout` stores `fit_content` when it is sent as true or false and keeps the stored value when it is absent. `GET /api/panels` shows each panel's `fit_content`. Only when the switch is on, `GET /api/panels/<name>/layout` adds `fit` (the plans by widget id; a widget without a plan is left out) and `fit_cfg` (the tunables). `POST /api/panels/fit {"hw", "widgets": [...]}` returns `{"plans": {id: plan | null}, "cfg"}` for at most 200 widgets (a caller with more sends batches and merges them); 400 for an unknown hw, more than 200 items, an item that is not an object, an id missing, not a string or empty, or an id twice; the knob gets null plans. The date is measured on the generator's own date sample in both. An ESP screen draws with the plans only from its next Build (Flash); with the switch off its firmware is as before. The tunables are in the builder settings, **Content fit** (settings.json section `panels_fit`: `GET /api/panels/fit-settings` returns `{"pad_px": 8, "min_px": 12, "max_px": 800, "max_lines": 2, "icon_pct": 40}`, `PATCH` with the house key sets any of them: padding 0-24, smallest font 10-40, largest font 40-800, lines for a name 1-3, icon 25-60 % of the smaller inner side, else 400; a non-integer 422).

The snap distance is stored in settings.json section `panels_builder`: `GET /api/panels/builder-settings` returns `{"snap_px": 6}`, `PATCH` with the house key sets it (an integer 2-20, else 400; a non-integer 422).

## A tablet

The panel launcher, Home Panel, is a small Android app in `launcher/` (a full-screen kiosk that
pairs, keeps the screen on and reports its battery; see its README). The self-update, the package
move and the reports below serve a launcher of your own that supports them; the shipped one does not. It needs Android 7 or newer.
Panels -> **Build the app** builds it on the build server's app builder (Settings -> Devices -> Computers
and servers: a computer with the Android app builder) with the house's key and offers it at `/plugins/panels/panel.apk` (open: a tablet has
no key before it pairs). A tablet can also show a panel in its browser: sign the browser in on the
dashboard (Settings -> This screen -> Sign-in -> Another browser) and open `/panel-view.html?panel=<name>`.

`GET /plugins/panels/app` (open) names the published launcher: `{code, name, package, size, sha256, path}`, read
from the APK's own manifest. A launcher that updates itself asks it, downloads `/plugins/panels/panel.apk` when
`package` is its own and `code` is newer, checks size and sha256 and hands it to the Android installer (the signature is checked
there). The heartbeat says when to: a tablet whose `caps.app_code` (or, when it sends no code, its `caps.app` name)
differs from the published launcher, on the same package (`caps.pkg`, when it sends one), gets `"update": true` in the heartbeat's answer, and a launcher that knows
it checks at once (a failed install is retried at most every 5 minutes) instead of at its half-hour check.
The launcher row (top of Panels) shows `panel.apk | <versionName> (<versionCode>) | <built>` (the version comes with
`GET /api/panels/launcher` as `apk_name`/`apk_code`) and a **QR** of the APK's address on this dashboard (written under it: through a tunnel it is no use), for a tablet's
camera (`static/qrcode.js`: qrcode-generator 1.4.4, Kazuhiko Arase, MIT - `static/qrcode-LICENSE.txt`). The tablet
list shows each tablet's launcher version from its last heartbeat, `3.28 -> 3.32` when it is behind the published
one (the same test as the heartbeat's, against the version a finished build shows), and its last update error.
A house with a launcher of its own puts that Gradle project in `plugin-data/panels/launcher/`
(it has `app/build.gradle.kts`): **Build the app** then builds it instead of the shipped `launcher/`.

**Another package name.** `PANELS_APP_ID` names the launcher package the house builds (`-PyashAppId`). A tablet
whose heartbeat carries a `caps.pkg` listed in `PANELS_MIGRATE_FROM` gets `"transfer_owner": <PANELS_APP_ID>` at
most every 10 minutes, and each ask is logged. The move is one way: a tablet on `PANELS_APP_ID` is never asked,
and one on a package that is not listed is not asked either (Health names it). A launcher that supports it does nothing while that package is not installed.
Once it is installed, the launcher hands over the device owner, HOME and all its settings (pairing included), then
goes quiet. Health warns when a tablet stays quiet 2 minutes after an ask and the new package never beat. The
package gets onto a tablet by `adb install`, one tablet at a time: a launcher that checks `package` never fetches
another package's APK. A launcher that does not check it installs any published APK with a higher `code`, and as
device owner it installs a different package silently. Every such tablet then moves at its next ask.
The package it moved from stays installed until it is removed (`adb uninstall`).

1. Install the launcher on the tablet (`http://<house>/plugins/panels/panel.apk`) and start it: it
   waits for an invitation.
2. Dashboard -> Panels -> **Pair a panel** -> **Android tablet** (with the `connect` plug-in: the Add / bind window, which the header's Add button
   opens too). For 5 minutes the house invites tablets of this network.
3. The tablet appears with a code on its screen: type the code, give the panel a name, **Bind**.
   The panel is made for that screen (its size, its camera and microphone).
   With the cameras plug-in on, the tablet's cameras become cameras of the house (Cameras tab).
4. Panels -> **Edit** opens the builder; the tablet shows the result at once.

On the tablet (docs/device-state.md) a widget whose device is offline (an AC and a remote too) is
greyed and takes no tap; one whose device waits for its report after a start or an outage is dimmed
less; there is no caption, only the shade. The tablet sees a change within its poll (3 s). After a tap
on a dimmer, its switch or a lock the widget pulses until the device reports (the panel looks again
every half second meanwhile) and says "No answer from <widget>" when it did not within 5 s; when the
server does not answer, the wait ends without that message (the status dot shows the link).

The tablet gets a key of its own (`ypk_...`), never the house token. It goes out once, within 10
minutes of the bind, and only to the address the tablet registered from; only its sha256 is kept.
The key opens the panel's own layout and only the devices and cameras its widgets use (their states
and snapshots; control only of a device a widget commands - its command topic, a remote key's device, or the state topic of
a toggle, button or dimmer the kiosk taps; only a toggle, dimmer, button, AC, remote or climate
widget gives control (a new widget type gives none until it is listed); `/api/devices`,
`/api/cameras` and `/ws` show only those), weather, health, the touchmouse receivers and the
heartbeat; nothing else (no settings, rules, pairing or other panels). A device added to the panel
is reachable once the layout is saved. Unbind, a new bind or deleting the panel kills the key, also
on an open `/ws`.

One tablet, one record. The launcher's id is `and-` + the tablet's full ANDROID_ID, which survives a
reinstall signed with the same key. A tablet paired again (**Pair again**, or it simply asks again)
keeps its record and its panel (a tablet that still has a working key asks again only after a long
press on its brand corner, and then keeps its code): the dashboard shows it waiting with its code,
its key works until a human checks that code, then a new key replaces it. A short id (`and-` +
8 characters) takes the full id in place at its first heartbeat with its own key (cutover-compat). **Delete** on a panel removes its layout, its tablets with their keys and
its retained messages; **Unbind** (in the tablets window: the card's **Pair again**) frees only the tablet.
`POST /api/panels/bind` with `keep_key: true` binds a tablet that is bound already (the code still checked) to a panel without a new
key: its next heartbeat names the panel; should its pairing screen poll within the key window, it gets a new key then. A tablet bound to
another panel leaves the one it served. A pairing-again from another address within 10 minutes is
refused, and one nobody confirms lapses after 10 minutes. A full id also drops a bound record of the
same tablet's short id (cutover-compat).
Binding, unbinding and deleting need the house token: a phone of the family plug-in cannot do them.

Tablets find the house by a broadcast, so they must be in the same network (Wi-Fi and LAN of one subnet).
The address they get is this host's LAN address and `DASHBOARD_PORT`; the broadcast is 255.255.255.255.
Tablets must reach the dashboard directly (its LAN address), not through a reverse proxy (pairing
through one is refused - the proxy must pass X-Forwarded-For, as the nginx example in docs/security.md
does, or every tablet would have the proxy's address): pairing counts
waiting tablets per address (5) and a tablet's camera is fetched from the address its heartbeat came from
(a loopback, link-local or docker-gateway address is never used; only the launcher's camera port 8081).

## Launcher watchdog

A bound tablet whose launcher stopped (no heartbeat) gets it started again. Each tablet's row in the tablets window (the panel card's
**Pair again**) has
**Raise the launcher if it fell** (on by default), **after N min** of silence (2) and **at most once in M min** (10), kept in
`paired.json` as `watch: {on, after_min, every_min}` (`PATCH /api/panels/bind/<id>/watch`, the house key; 1-60 and 1-240 min).
Every 30 s the plug-in looks at the bound tablets; of those silent for N minutes (counted from the plug-in's start after a
restart, when the beats in memory are gone) and not asked in the last M, the one asked longest ago gets one call of
`start_launcher` (one tablet per pass, one pass at a time). Each call is logged (`[panels] watchdog <id>: ...`); the row shows
**last raise: HH:MM** and a failure's reason, or **adb unavailable** when the tablet could not be reached (nothing was tried),
until it is heard again.

`start_launcher` asks the host, never adb itself: the adb key stays on the host, out of the web-facing container. The helper is
`tools/panel-start/panel_start.py`, started per connection, as the house's user (its adb key), on `/run/yashome/panel-start.sock`
(the house's group only; not installed: no try, "adb unavailable"). `sudo sh tools/host-sockets.sh` (once, and again after an update that changes the host pieces) installs the house's helpers
on its host: this one too when the plug-in is on and adb is
there. No port, no key, no address.

It takes one line, `start-launcher <tablet id>` (256 bytes, 5 s; 8 connections at most). It refuses
any other verb or argument count, an id that is not a bound tablet of `plugin-state/panels/paired.json`, and an
address outside the house LAN (a private IPv4 of the host's own interfaces; docker bridges, VPN and loopback do not count).
Then it runs only `adb devices`, `adb connect <ip>:5555` and `<ip>:<caps.adb.port>` when the tablet is not connected, and
`adb -s <serial> shell am start -a android.intent.action.MAIN -c android.intent.category.HOME` (the launcher the device owner pinned as HOME, whatever its package), 30 s in all; the plug-in waits 35 s. Its answer: `ok`,
a failure's `why`, `noadb` (no connection) or `refused`; no answer at all counts as `noadb`.

## Touchmouse in the status bar

An Android panel can show a mouse button in its status bar: pick a receiver (a TV box or a computer
from `GET /api/touchmouse`) in the builder's **Touchmouse** select. The layout keeps it as `"bar":
[{"type": "touchmouse", "receiver": "<receiver id>"}]` (at most 4 items; a `{"type":
"airmouse", "device": ...}` item is converted to it on save; cutover-compat). A tap on the button opens a
full-screen touchpad: a finger moves the pointer, a tap clicks, a two-finger tap right-clicks, two
fingers dragged up and down scroll, a three-finger tap clicks the wheel, plus Back, Home and
Keyboard (the key `kbd`, for a binding on the receiver). The launcher itself sends the UDP
(`Panel.touchmouseStart/tmMove/tmClick/tmMiddle/tmScroll/tmKey`; a launcher without `tmScroll`
keeps the pad working without the wheel); the
button shows only when the receiver exists and the launcher has the bridge. The touchpad closes
after 5 idle minutes or when the screen goes off. A panel key may read `/api/touchmouse`, not change
it. ESP screens have no bar.

## Touchmouse widget

An Android panel can also hold a **Touchmouse** widget (`{"type": "touchmouse", "receiver": "<receiver id>"}`, with x, y, w, h like
any widget): a touchpad, Back / Forward / Keyboard, the four arrows as a cross with Enter in the middle and a text field with Send,
all inside the layout and sent to the receiver by the launcher. A launcher without `Panel.tmText` shows only the pad, Back and
Keyboard; one without the bridge shows a note to update the app. A panel key may read the receivers of its widgets.

## Remote widget

A **Remote** widget (ESP screens and tablets) draws the keys of one device like a real remote. Bound to a TV it is the TV's one
remote, the same for every make: power and mute (each press switches them over; On and Off, the power switch itself - an LG
wakes by Wake-on-LAN - are offered unpicked), the TV's network keys, its player keys, the
keys of its IR remote the network lacks, then its inputs and apps as chips (a press picks that input or app). Bound to an IR
appliance it has that appliance's IR keys. The builder takes the list from `GET /api/panels/remote-keys/<device>`
(`{keys: [{id, label, group, dev?, code?, value?, off?}]}`; a key presses `dev`/`code` with `value`, by default the widget's
device, `ir_<id>` and true; `off`: not picked unless chosen, e.g. apps). The **Keys** field picks groups (power, arrows and OK,
volume, channels, menu/info/exit, inputs and apps, player, number keys, other) or single keys; the widget stores the picked keys
in `buttons` and their ids in `keys`, and lays out exactly those, so a widget with power and volume only can be small. The tile
cannot be made smaller than its keys need. A widget without `keys` (an IR tile from before) is drawn as it was. Power, On, Off,
Input and HDMI are plain keys of the keypad's size in one centred row (more than three wrap), on an ESP screen and a tablet alike.
A remote has no Channel field: each key says what it sends. An ESP screen
publishes a key on `panel/<name>/cmd/<dev>/<code>` with its value; the house takes only the keys of its widgets.

## The house's beacon

A panel can send the family plug-in's Bluetooth iBeacon, so a family phone with room finding on that hears it louder
than the other beacons is in the panel's room (the room on its card; without one the panel counts for nothing). The card's
**Send the house's beacon** (`PUT /api/panels/<name>/beacon {"on": true|false}`, the layout's `beacon`) is on by default on
an Android tablet and on a board whose profile says `ble: "on"` (`onx35`: 158 KB of heap free on the wall), off until turned
on where it says `ble: "opt"` (`waveshare7`: its draw buffer is in internal RAM, about 100 KB free; Bluetooth takes about
50); a board without `ble` (the knob) has none (400). The beacon is the family UUID, major 22864 and the panel's own minor
(its layout's `beacon_id`, made once, the lowest free one). A tablet gets `"beacon": {uuid, major, minor}` (null: none) in
its heartbeat answer and advertises it at once (launcher 4.5; Android 12 and newer ask once for Nearby devices) and says
`caps.beacon`: `on`, `off`, `no_bt`, `bt_off`, `no_perm`, `unsupported` or `failed:<code>`; the card shows it. An ESP
screen gets `esp32_ble_beacon` in its next Build and says its Bluetooth address retained on `panel/<name>/beacon/mac`
(`firmware/beacon_mac.h`); `GET /api/panels` has `beacon: {able, on, minor, state, mac}`.

## Charge window

A tablet on the wall charges all the time, which wears its battery out. With a smart plug on its charger
the house keeps the battery between two thresholds (`PUT /api/panels/<name>/charger` `{"device":
"<plug>", "min": 40, "max": 85}`); 40 and 85 are the defaults.

## ESP screens

One screen, one panel: a MAC that belongs to a panel already is not bound or confirmed under another
name (409, "this MAC is panel X's: one screen, one panel"); bind it under its own name, which keeps
its layout.

An ESP screen (a board with a profile in `profiles/`: `waveshare7`, `onx35`) runs ESPHome firmware made
from its layout by `firmware/gen.py`; the build plug-in compiles and flashes it: turn `build` on in
`PLUGINS` and give it a build server (Settings -> Devices -> Computers and servers). The screens join the
house Wi-Fi (`HOUSE_WIFI_SSID` / `HOUSE_WIFI_PASSWORD` in `.env`, 2.4 GHz), reach the broker at `BIND_ADDRESS`
and their firmware has no language: their labels are the layout's, typed by hand; the rest - the date
(`home/clock/date`) and the firmware's own words (the network state, the new screen, the AC card, the weather's
words) - the house sends in its language, retained on `home/clock/words`; a screen keeps the last ones in its flash
and shows English until the first come. A new language of the house needs no new firmware. `make install` / `make update` makes the screens'
broker account (`MQTT_PANELS_USER` / `MQTT_PANELS_PASSWORD`), their OTA password and the password of
their own fallback Wi-Fi (`PANELS_AP_PASSWORD`: a screen that loses yours opens `<name>-setup` after a
minute, to be given new Wi-Fi details from a phone).

1. Panels -> **Pair a panel** -> **ESP screen**: pick the board, **Build the first firmware**, **Download the
   firmware** and flash it over USB with ESPHome Web (web.esphome.io, Chrome or Edge) or
   `esptool.py write_flash 0 panel-<board>.factory.bin`. **Flash over USB (beta)** does the same from the
   dashboard (Chrome or Edge, dashboard over HTTPS; pick the screen's port, never a Zigbee stick); on
   Linux it connects to an ESP32-C3 only now and then, so the download is the dependable way. If a
   screen stays dark after any attempt, unplug it and plug it in again (it may wait in its loader).
2. The screen joins the Wi-Fi and shows a six-digit code; it appears in the same window. Type the code,
   name the panel (small latin letters, digits or -: it becomes the node name), **Bind**: the panel is
   made for that board and its own firmware goes to it over the air (through safe mode, like every flash);
   the screen stays listed as new until that firmware is in.
3. Edit the layout in the builder, then **Build and flash** there (it saves first). The screen restarts in safe mode first
   (no display, so the flash write is not starved by the screen), then takes the new firmware. A screen that
   does not restart within 30 s, or does not come back in safe mode within 90 s, ends the job: the build server drops it.

A screen built by this plug-in has a broker account of its own (see "Broker accounts of the screens"): it reads
the house state (`home/state/#`, `home/weather`, the clock on `home/clock/`) and writes only under its
own `panel/<name>/`. A screen whose firmware carries no own account uses the shared `panels` account,
which may write anywhere under `panel/`. Their commands go to
`panel/<name>/cmd/<device>/<code>`, and the plug-in passes on only the exact commands a widget of an ESP
panel sends (a device a panel only shows cannot be switched through it).

An icon on an ESP screen is a PNG (`firmware/icons/tile_<name>.png`, 64 px, white on alpha, drawn by `firmware/make_icons.py`
from the paths the Android view uses), resized at build time to 0.36 of the widget's smaller side; the firmware carries only the
icons and sizes its layout uses, and a widget without an icon is built exactly as before. The colour is LVGL's image recolour,
set by the widget's own topic, so a page shown again from its cache gets it at once.

On the screen (docs/device-state.md) a toggle, dimmer, sensor or temperature whose device is offline
is greyed and takes no tap, one waiting for its report dimmed: the plug-in publishes
`panel/<name>/away` (retained) within a second of a change. A tap on a dimmer leaves the bar where
it is and dims its fill until the device reports, 5 s at most.

What the shared account means: whoever takes a screen on it (or its broker password - such firmware
and the starter image carry it) sees the live state of every device
of the house and can send the commands that any ESP panel's widgets send. A screen with its own account
reaches only its own panel's commands. Restart and safe mode
take only a message with the panel's own key (a new one with every flash, known to the backend and that
firmware only; a new screen takes only its own code), so a broker client cannot loop the screens. The key
travels on the screen's own topic during a flash and is retired by the next good one; after a flash that
failed once the screen had been sent to safe mode, flash it again (or clear that topic) to retire the key
it heard; wiping a screen is a local 10 s hold only. Device accounts cannot read the codes of new screens
either. Flashing, binding and confirming a screen need the dashboard's own token (not a phone's, nor a
panel's key). It cannot reach devices no ESP panel commands, the core's `home/cmd`, settings or rules.

A flash goes only to the address the panel's MAC has on the network (the host's neighbour table, read
by `discover.py` in the core's `discover` container), checked again right before the upload; never to an address a broker
client claims. A panel gets its MAC by the bind with the code, or - one made in the builder or bound
before - from a human: its card shows the MAC and address its screen reports, **Yes, this is it**. A new
screen is flashed only when its announced address belongs to its MAC; two new screens with one code are
refused; the first announcement of a MAC stays until it is bound or 10 minutes pass, and the screens'
account cannot read the announcements (their codes) at all. A flash the screen did not take (it did not
restart into safe mode) is called off on the build server, so the next one can start at once.

The clock and the date on the screens are texts the core sends every minute (retained on
`home/clock/`, in `CLOCK_LANG`). A new board is a new file in
`profiles/` (the board, display, touch and backlight blocks); the generator draws the widgets. The
screens do not onboard other nodes (`provision`), and their fallback Wi-Fi has a password
(`PANELS_AP_PASSWORD`).

### The description in flash (fwdesc)

An ESP screen keeps a description of itself in flash, in fwgen's format (fwgen `docs/device-description.md`, the
section on the copy in flash), so a USB reader (fwgen's `tools/board_probe.py`, `tools/fwdesc.py`, the builder's
"Connect a board") tells what is on the board with no network:

- `firmware/gen.py` writes `fwgen_description.h` next to `main.yaml`: `FWGEN_HASH` and `FWGEN_DESC` (fwgen schema 1:
  `device` with name, title as `friendly`, chip, flash size, `board` = the hw profile, `kind: house`; `modules` with
  the profile's pins; `buses`; plus `panel`: hw, size, rotation, pages, widget types and count), then the writer
  `fwgen_fwdesc_sync()`. `esphome: on_boot` (priority -100) calls it: it writes the partition only when the
  description differs (log `fwdesc written: hash ...`, else `fwdesc up to date`). The description has no date: the
  same layout gives the same bytes and hash. A starter firmware says `mac_suffix: true` instead of a topic prefix.
- `esp32: partitions: fwgen-<flash size>.csv` (16MB for `waveshare7` and `onx35`): two equal app slots as large as
  64K alignment allows (16 MB: app0 0x10000 and app1 0x7F0000, 0x7E0000 = 8064 KB each), then `fwdesc` (data,
  subtype 0x40, 0x2000, at 0xFD0000) and nvs (0xFD2000, 184 KB: 128 KB + the alignment leftover) at the end. The
  `ota:` entry has `allow_partition_access: true`.
- `firmware/fwgen_fwdesc.h` and `firmware/fwgen-{2,4,8,16}MB.csv` are copies of fwgen's `tools/fwgen_fwdesc.h` and
  `partitions/`; `tests/plugins/test_panels_fwdesc.py` fails when they drift (fwgen tree at `FWGEN_DIR`, default
  `~/fwgen`). The knob (`gen_knob.py`) has no description yet.

A screen flashed over USB with a factory image gets the table at once. A screen already flashed keeps the table it
has (ESPHome's: app slots 0x7C0000 = 7936 KB; or fwgen's earlier one: app1 0x7BE000 = 7928 KB, fwdesc at 0xF8E000):
**Flash** sends only the app, and an app-only OTA fits while the image is at most 7928 KB. The images today (build
of 09.11) are about 2.8 MB (panel7 2793 KB, nexton4 2984 KB). The 95 % check below counts against the build's own
slot (8064 KB), not the screen's. A screen with ESPHome's table logs `no fwdesc partition (older partition table)`
until its table is changed once over the air, in two steps:

1. An ordinary flash (**Build and flash** in the builder) of a firmware built with this generator: the running firmware must
   carry `allow_partition_access`, or the screen refuses step 2 ("Device only supports app updates").
2. The partition table over OTA, with ESPHome 2026.7's `esphome upload <main.yaml> --device <ip>
   --partition-table` (the table of that build, `--file <partition-table.bin>` to name it). The house has no
   button for it: run it in the build server's container, where the build of step 1 left its files. The screen
   checks the table (the running app must keep its place), writes it and restarts; on its next boot it logs
   `fwdesc written`. The new table moves app1 (0x7D0000 -> 0x7F0000) and nvs (0xF90000 -> 0xFD2000): the screen
   must run from app0 for step 2 (else flash once more, so that app0 becomes the running slot), and nvs starts
   empty (its saved settings are gone).

Do not reset or unplug a screen within 60 s of either OTA: until safe mode marks the boot good (after a minute)
a reset counts as a failed boot and can roll back to the old firmware; during step 2 a power cut can leave a screen
that boots only after a flash over USB.

## Broker accounts of the screens

Each ESP panel gets a broker account of its own when its firmware is built: `panel-<name>`, which
may use only `panel/<name>/#` and read the house state, weather and clock. It is kept in
`plugin-state/panels/mqtt_accounts.json` (0600; the nightly backup holds it, like every file of
`plugin-state/`). The backend adds it to the running broker (`$CONTROL/dynamic-security`) and waits
up to 5 s for the broker's own answers (matched by correlation data, so another admin's traffic does
not count); the firmware carries it only then. A build of a panel whose account the broker has not
confirmed yet (a new one, a lost file entry, a failed earlier build) replaces it as a whole: deleted
and made again with the stored password and the current rights (a connected screen reconnects); a
confirmed account is not sent again. A broker started from a file without the backend's right on
`$CONTROL` cannot be told: the build then answers 503 "restart it once (docker compose restart
mosquitto), then build again", and the account is sent again at the next build. `make update`
restarts the broker only when its file changed, and the failed build has rewritten that file
already, so restart the broker itself. The broker's file is
rewritten too (`tools/mkpasswd.py --accounts-only`), for its next start; the broker's own "Error
saving Dynamic security plugin config ... Read-only file system" in its log is expected (its config
directory is read-only on purpose, the file is written by the backend).

Deleting a panel removes its account; a panel built again under the same name gets a new password,
so a screen whose firmware has the earlier password stays offline until it is flashed again. A
screen on the shared `panels` account keeps it until it is flashed again. Nothing retires that
account by itself: once every screen has its own account, change `MQTT_PANELS_PASSWORD` in `.env`
and run `make update`. That breaks every screen still on the shared account (a starter flashed but
not yet bound too), so flash those again first.

## The knob

A knob (`knob128`: a round 240x240 screen on an ESP32-C3, turned and pushed) is a panel of up to four
rows - switch, dimmer, air conditioner - made in the builder like any panel. Turning dims the row or sets
the temperature, a short push selects the next row, a long push switches it; holding it 10 s shows the
countdown to its factory reset. Its firmware is `firmware/gen_knob.py` with `profiles/knob128.yaml`
(`kind: list`; display, SPI, backlight, encoder and button pins); everything else - building, flashing
through safe mode, binding a new knob by its code, the broker rules - is the same as for the screens.

## Pages

A layout may hold `pages: [{id, name}]`, and a widget `page: <id>`; a widget without `page` is on the first page. One page or
none is stored as no `pages` at all, so such a panel's layout and firmware stay as they were. A widget on a page the layout does
not have is refused: the server never drops or moves a widget, a page goes with its widgets only when the request says so. A save
without `pages` on a panel that has them is refused too ("reload the builder"): it comes from a tab older than pages, which would
put every widget on the first page. The builder always sends `pages`. Where the limit is above 1 it shows tabs over the canvas: a
tap opens a page, a tap on the open one renames it, a drag reorders, + adds an empty page or a Clock page (a big clock and the
date under it, centred in the room the panel leaves below its status row, or below the launcher's corner on Android; a panel
without room for both is refused, one add runs at a time and a panel picked meanwhile gets nothing), the bin deletes the page
with its widgets (a second tap within 5 s confirms; Undo brings them back), the widget's Page field moves it. With 2+ pages every
widget carries its `page`, so a reorder moves none. The
limit and every other page rule come from ONE page engine, `firmware/page_engine.py` (Michael 07.11: one mechanism, not one per
panel): `RULES` = the limit (3), the idle time that brings the first page back (2 min), what a swipe is (1/8 of the width, twice
as far across as up or down, within 1 s on Android), that a swipe wraps past the ends, the name length; `clean()` and `on_pages()` check a layout's pages. A
panel kind says only whether its renderer draws pages (canvas ESP screens and Android: yes, the knob: no, so 1); a profile has
no `pages_max` of its own (refused). The server hands the rules out: `pages_max` and `page_rules` in `GET /api/panels/hw`,
`page_rules` in a layout (served, never stored); `gen.py` reads them when it writes the firmware, `view.html` from the layout.
A page costs an ESP screen about 1000 B of heap and 2 KB of the largest block (nexton4, panel7 on the wall 07.11).
Every clock and every date on every page has the time: one subscription per topic updates all of its labels.
On Android `view.html` draws the open page only. With 2+ pages their names are in the status line, right of the launcher's corner, and a
tap opens one; 2 minutes without a touch bring the first page back. A swipe turns the page too: to the left the next one, to the
right the one before, and past the last it goes to the first and back (Michael 07.11: the engine's `swipe_wrap`; with 2 pages
both ways toggle, with 1 a swipe does nothing). It is a swipe when one finger goes over an eighth of the width within a second, at least twice as far
across as up or down; the tile it started on takes no tap from it. It never starts on a dimmer, the AC slider, a camera, a touch-mouse
widget or the status line, nor in the launcher's corner. On a page out of sight a camera stops and the microphone is
told to stop, a touch-mouse widget is taken down, and its devices are not polled. The panel's card on the dashboard shows the first page.
On an ESP screen each page is an LVGL page and all of them are in memory from boot. With 2+ pages the screen keeps the last message of each topic a widget shows (in PSRAM where the board has it, else in the heap: about 3 KB) and, as a page is shown and before it is drawn, runs the handlers of its widgets again with those messages, and its clocks and dates take their topic's last text: a page shows the newest values without waiting for MQTT. One page keeps nothing. With 2+ pages the status row moves to the top layer, over
every page, with the names between the brand icon and Wi-Fi, in equal widths (a long name ends in dots); a tap opens a page, 2 minutes
without a touch bring the first one back, and a dimmer's touch zone works only on its own page. A swipe turns the page as on Android
(LVGL's gesture on each page, `on_swipe_left`/`on_swipe_right`, so the pages do not scroll): an eighth of the width (60 px on the 3.5 in,
100 on the 7 in), twice as far across as up or down from where the finger came down, past the last to the first and back; the touch is then spent, so
the button under it takes no click. It does not start in the status row (top 40 px) nor on a dimmer, whose zone acts as the finger
comes down. The names and their letters are in the
firmware: a new or renamed page needs a flash, and a name there, like any text of a widget on an ESP screen, holds no `$` (ESPHome reads it as a variable) and only letters of the screen's Roboto (no Hebrew, no emoji): the builder and the server refuse the rest. A name too long for its place still saves; Save says how many will end in dots, by the average letter. The Wi-Fi label is as wide as its text and the link and motion dots follow it. A font size that only sensor captions use carries only the captions' letters, not the Latin and Cyrillic sets: a caption is fixed text, so a new one needs a flash anyway.

Before a flash the house reads the size lines of the build log: over 95 % of the app partition, over 60 % of static RAM, or no such lines at all, and the screen is not touched; the job ends in an error that says why. A build for USB is not checked. A panel sends its free internal memory every 10 s; under 32 KB free or 16 KB in one block for 2 minutes, Health warns. Each firmware's memory is kept too (`heap_builds.json`, the last two builds of each panel): the median of both readings over its first 10 minutes of uptime, from a boot, once per build. Health warns when a new build leaves over 25 % less free memory, or a largest block over 33 % smaller, than the build before it, and when a panel's first measured build keeps under twice the floor (64 KB, 32 KB). PSRAM, where LVGL puts its objects first, is not watched.

On Android the launcher's corner (240x120 real pixels, top left) takes touches before the page: Save warns of widgets there, in canvas pixels, so a denser screen may be warned of more than is lost.

## On the dashboard

The plug-in's `ui.js` also loads `static/widgets.js` (`window.PW`, the panels' widget drawing) into
the dashboard. The `ir` cards use it to draw a remote layout with icons, and the `climate` cards use
it for the mode and fan icons. With this plug-in off, those cards fall back to plain buttons.
The AC icons cool, heat and dry are drawn in their own colour with a dark rim and keep it on every
button, lit (teal) or not, here and on an ESP screen (`firmware/icons/ac_*.png` are coloured and not
recoloured); the other AC icons follow the text colour (white on a lit button).

## A screen's own sensors

An ESP screen publishes its own sensors (temperature, humidity, light) on `panel/<name>/sensor/...` and
its status on `panel/<name>/status`. These two filters are open for reading, so a generic device in
`mqtt_devices.json` can show them (state topics only; the rest of `panel/` stays the plug-in's).

## Voice of a tablet

A tablet can be a voice satellite (the `voice` plug-in). `GET /api/panels/voice/next` is its long poll
for the commands the voice plug-in queued for it. `POST /api/panels/voice/event` is what it tells back:
a wake word, the player state, listening on or off, the volume.

## A file that does not parse

`layouts.json`, `paired.json` or `service_keys.json` that does not parse (a cut write, a hand edit) is
never written over with what the plug-in could read (nothing): every change that would save it answers
503, and the health page names the file. Fix or remove it; `paired.json` and the keys heal at once,
`layouts.json` after a restart (the layouts are read once). Tablets keep their keys meanwhile; a
heartbeat that would save the layout gets 503 (in the log) until then.

A tablet's heartbeat (once a minute) is kept in memory; `paired.json` is written when its address or
passport changes, or every 30 minutes, not on every beat. An ESP panel's layout is checked when it is
saved: the topics of a new or changed widget must belong to a device of the house (they are mapped to the
house bus at build; a widget whose device went away later stays, sends nothing and is logged), and every
number in a widget must be finite (position and size -10000..100000).

## Layouts and tablets from another install

<!-- cutover-compat -->

Copy that install's `panel_layouts.json` to `plugin-data/panels/layouts.json` and its `paired.json` to
`plugin-state/panels/paired.json`, then restart. A tablet bound there may hold the house token, not a key
of its own: it keeps working only while `DASHBOARD_TOKEN` stays the same. Bind each one again (Panels ->
Pair a panel -> Android tablet) to give it its own key.

## Third-party code

`static/esptool.mjs` is esptool-js 0.7.0 (Espressif, Apache License 2.0, `static/esptool-LICENSE.txt`),
the npm package's `bundle.js` unchanged: it writes the first firmware over USB from the browser. The
bundle carries pako (MIT and Zlib) and atob-lite (MIT) inside, with their notices.

A launcher of your own may also report, in its heartbeat (the shipped one does not), the wireless-adb state (`adb`: enabled, wifi, port, rooted) and the Do-Not-Disturb filter (`dnd`: alarms / no-access / ...); the panel's card shows them (`adb :5555`, `adb off`, do not disturb). A rooted tablet keeps `persist.adb.tcp.port` at 5555; on any tablet the launcher keeps "alarms only" once it holds the DND right (`cmd notification allow_dnd <launcher package>`, done by the launcher itself on a rooted tablet, else once over adb).

Such a launcher may also say whether the panel is in front (`front`). When it says no, the health page warns
"another app is in front of the panel".
