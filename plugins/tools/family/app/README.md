# Yash! - the Android app of the family plug-in

The app of the people of the house: their devices, a ring that sounds even on silent, the house
state while away, widgets, a quick-settings tile for the lock, a touchpad for a TV player,
"Ask the house" by text or voice, and entry requests: a browser that asks to come in is allowed or denied from a notification. Built by the dashboard (Settings -> House -> Family -> App -> Build
the app, on the build server's app builder) or by `build.sh` (in a container, any host with docker) -
both with the house's key; the Family page offers the APK.

| file | what |
|---|---|
| `build.sh` | builds `app-release.apk` with the house's key and copies it to `plugin-state/family/yash.apk` (or the directory given) |
| `app/build.gradle.kts` | the app; Firebase only when `app/google-services.json` is there |
| `app/src/main/java/com/yash/home/` | `SetupActivity` (pairing, update check, Write a card for an administrator, whether room finding works), `DashboardActivity` (Home / Rooms / Security / All at the bottom, compact tiles, a tile's whole card on tap; Home edited here too - hold a tile: earlier, later, first, last, off Home; "+ Add to Home": a device of its rights, whole or one item (GET /api/family/me/screen/options, PUT /api/family/me/screen: the same screen the dashboard edits)), `PhonePrefs` (room finding, the debug log, the language and a log request, from the dashboard), `RingService` (the alarm), `LiveService` (the house link without Firebase), `Link` (pulls and reports; no service, no heartbeat), `PushService` (Firebase pushes), `Cloud` and `SyncWorker` (Firebase side), `HomeApi` (the house's REST and sockets), `NetInfo` (the network report), `AppUpdate` / `UpdateReceiver` (self-update), widgets (`DeviceWidget`, `DeviceWidgetConfig`, `WidgetState`), the lock tile (`LockTileService`, `LockActionActivity`), `Header` (the top of every screen: the Yash! wordmark, a tap brings Home; a screen of its own shows its name beside it; Ask, Touchmouse and Media are icons on the top bar, the menu has the pages of plug-ins and Settings; an administrator's phone also has the problems icon with a red count), `ProblemsActivity` (the house's problems: the list, a problem's card with a button to its device's card, pull to refresh; a notice's tap opens it at its problem, `Notice`), `PageActivity` (a plug-in's page of the dashboard, below), `MouseActivity` (the touchpad; its receivers come from the touchmouse plug-in; opened from Media it picks that screen's computer), `MediaActivity` (Films and the players as the dashboard's: find a film by its name or a page's address, its card - poster, year, cast, synopsis - with translation, season, episode, quality, subtitles and the player to watch on, Continue from its place; each player with what it plays, its place bar, keys, volume, the film's translation and quality, Move to another Media player, its touchmouse; Continue with Remove; Share -> Yash!: the first address of the shared text plays at once on the only screen or the one picked last, then the touchmouse opens), `AskActivity` (typed questions and push-to-talk, the voice plug-in; in Hebrew the phone's own recognizer hears the button and the text goes as a typed phrase), `GuestNotice` and `GuestActivity` (entry requests: the notification and the Allow / Deny screen), `NfcWriteActivity` (writing a door card: the phone carries the house's commands to the card), `DoorTapActivity` (an NFC door card tapped on the phone) |
| `tools/` | `svg2vd.py`, `ir_icons_to_vd.py`: icons to Android vector drawables (`ac_*.xml` from the dashboard's AC_ICON: cool, heat and dry in their own colour with a dark rim; `DashboardActivity` turns a lit mode button's icon white only for the others) |

## Two ways a ring reaches the phone

- **Firebase** (your `google-services.json` in the build, the house with `FAMILY_FIREBASE_*`): a
  push wakes the app anywhere.
- **The house link** (no Firebase): `LiveService` keeps `/api/family/live` open while the phone
  reaches the house - its Wi-Fi or a VPN. A quiet "Connected to the house" notification shows it; it
  comes back after a reboot. Away without a VPN, no ring arrives. Every minute it also sends the
  gateway of its Wi-Fi network (a VPN is skipped; no location permission): the house counts the phone as
  home when that is its router (the house learned it from a phone at home) and the Wi-Fi name matches one it learned (the
  app asks for the location permission once, to read the name).
  The same message carries the app's version; on the house's `update` command `AppUpdate` downloads the
  built APK, checks its sha256 and hands it to the system installer (`UpdateReceiver` gets the answer).
  A `guest` command (from the link or a pull) shows an entry request; it needs the notification permission.
  An administrator's phone has "Write a card" in Settings: it opens "Hold the card to the phone" and that phone carries the
  write (`NfcWriteActivity`). A new card is listed as "Card <n>" and the screen offers "Name this card"; a card already on
  the list keeps its name and rules and is not written until Rewrite is pressed.

## On the phone, once

1. Allow notifications (the ring's notification and its Stop button).
2. Allow the location permission ("Allow all the time" when asked): the app reads only the Wi-Fi name with it,
   for "at home"; the location itself is never read or sent.
3. The ring sounds on silent and on "Do not disturb" - except "Total silence", which mutes alarms
   too (the settings screen warns then). It stops by itself once the phone is in hand: the screen
   unlocked, a touch in the app, the app or its notification opened (not in the first 3 seconds);
   also on its timeout, on the house's stop and on the notification's Stop.

## Addresses

https anywhere; plain http only to a private address (192.168.x.x, 10.x, 172.16-31.x, 100.64-127.x
of a VPN) or a local name (`.local`, `.lan`, `.home.arpa`, `.internal`). A pairing link pointing
elsewhere is refused, and the confirmation shows the house's address - and warns when it would
replace the house the phone is connected to.

Pairing sends the phone's ANDROID_ID with the QR's one-time code, so pairing the same phone again
(a reinstall, a new QR) gives back its own entry in the house instead of a second one.

The server settings are encrypted with a key kept in the phone; they are not backed up and not
moved to a new phone: pair the new phone by a new QR.

## A plug-in's page

The menu lists the plug-in pages the house names for this phone (`pages` of `GET /api/family/me/ui`); `PageActivity` opens one,
`/?app=<id>` of the house, in a WebView. The phone's key is handed to the loaded page, never put into an address. The WebView loads the
house's own origin only; the document, scripts, styles and pictures are fetched by the app with the key, and no redirect is
followed. `PageStore` clears what the WebView kept on disk when the page closes, before one opens, when the key is refused and when the
phone is paired anew; after a killed process, at the next start.

"The house cannot be reached" with Try again also stands when something in front of the house (a login proxy) redirects or refuses the
page: the app does not show a proxy's sign-in. Let the proxy pass requests that carry the phone's Bearer key. When it passes only
those, the page works but its live link does not (a WebSocket of a page has no such header), and the page says there is no connection.

The tests read this code as text only. To check on a phone after a build:

1. Open a page; rotate while typing; the keyboard over a low field; switch dark mode; Back from a window; no help tip in the first seconds.
2. Airplane mode, open a page: the sentence and Try again, no crash; the network on, Try again: the page.
3. An https house behind a proxy with HTTP/2 (it sends no reason phrase): the page opens.
4. A house behind a login proxy that redirects (302): "cannot be reached", no crash, no login page, the browser does not open.
5. A plain http house on a private address; an invalid certificate (refused).
6. Revoke the phone while a page is open; tap a link to another site; pair anew by a QR while a page is open.
7. Look for the key in the app's WebView folder and in logcat: it is in neither.

## The event log

The debug log (set in the dashboard: Family -> this phone -> The app on this phone) keeps the last 300 events instead of 10;
Request the log there makes the phone send them to the house. A line about a state
(the Wi-Fi name, the push token published, a sync, a state push) is written only when that state changes.

## Widgets

- **Channel** (`DeviceWidget`, 1x1, the only widget; the house lock is a channel with the lock icon): one channel per widget, a short name and an icon picked when
  it is placed (lamp, plug, fan, AC, lock, door, gate, boiler, TV, water, garage, power).
  - switch: a tap flips it (shown at once, then confirmed by the house);
  - lock: open/closed picture; a tap locks at once, unlocking asks first (`LockActionActivity`);
  - dimmer: top third brighter, bottom third dimmer (the house steps a tenth, `"up"`/`"down"`),
    middle on/off of its paired switch; shows the percent. The pair is the house's rule: the switch on
    the same gang (`state_l2` for `brightness_l2`, `state` for `brightness`), else none;
  - air conditioner (a `mode` setting plus a power switch): the AC icon (a split unit) shows the current mode while on, a tap
    switches power.
  Offline or unknown = a dimmed icon.

Fresh state: the app tells the house which channels its widgets show,
`PUT /api/family/me/widgets {"items":[{"dev":"...","code":"..."}]}` (when a widget is placed or
removed, when the house link connects, and at app start at most once an hour). The house then sends
changes as `{"cmd":"state","values":{"<dev>":{"<code>":value,"online":true}}}` over the house link;
with Firebase, and only when the house allows it (Family phone -> "Widget states through Firebase",
off by default: the values then pass Google's servers), as an FCM data push `cmd=state` with `s` =
the full `values` object as a JSON string (split over several pushes when long). A 30-minute update
reads the state anyway, as a fallback.

The mouse screen: the pad, then a text field (Send types the text on the receiver) and a row of Back, Forward and Keyboard, then the four arrows as a cross with Enter in the middle.
