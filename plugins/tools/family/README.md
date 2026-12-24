# family - the Yash! app for the people of the house

The phones of the house get the dashboard in an app: their devices, ring a phone, the house state
while away. Each phone is paired by one QR from the dashboard and gets a token of its own; the
house token (`DASHBOARD_TOKEN`) never goes to a phone.

| part | where | what |
|---|---|---|
| this plug-in | the core | phone tokens, rights, the pairing page `/plugins/family/static/pair.html` (it only opens the app), the app download `/plugins/family/yash.apk` (the link, the build and the pairing of new phones are all on the Family page) |
| `bridge/` | a container on this host - optional (below) | Firebase: the sign-in token the app gets once with its claim, pushes (ring, sync), `/state` for the phones |
| `static/` | served by the core | `pair.html` (the QR's landing page; it clears the code from the address bar and the history), `qrcode.js` (qrcode-generator 1.4.4, Kazuhiko Arase, MIT - `qrcode-LICENSE.txt`; its few block characters written as `\u` escapes) |
| `app/` | Build the app in the dashboard, or `app/build.sh` | the Android app; the APK lands in `plugin-state/family/yash.apk` (outside git and backups: it is rebuilt); Firebase in it only with your `google-services.json` |

## With Firebase or without

- **With Firebase** (`FAMILY_FIREBASE_DB` set): steps
  1-5 below. A ring is a push and reaches the phone anywhere. Widgets and app updates go by a
  data-less "tickle" (`{cmd: pull}`): the phone then asks the house over HTTPS
  (`GET /api/family/me/pull`) and tells it its network (`X-Net-*` headers, a report) and the
  answer it applied last (`ack`); a network change is `POST /api/family/me/report`. The phone has no
  service and no open connection; `/api/family/live` is open only while the app screen is.
  The phones see the house state while away (`/state`).
- **Without** (both empty): no Firebase account, no bridge container. Step 4 (the app) and step 5 (pair): the
  address for the phones is this house on its network (`BIND_ADDRESS` and the dashboard's port) unless Settings ->
  House -> Family -> App names another. The
  QR holds that address and a one-time code the app swaps for its token; the app keeps a connection to the house open
  (`/api/family/live`, a quiet notification shows it), and rings, widget state and updates go down it - only while the
  phone is on the house's network or the VPN. No away state.

A ring goes every way there is (the live connection and the push), and the list shows "reachable
now" when the phone holds the connection; only "last ring ack" says the phone really rang. Rules
can ring a phone too: Rules -> then -> "Ring a phone" (5-300 seconds, or Stop ringing); a rule rings
a phone at most once a minute. Only the dashboard (the house token) stores or runs such a rule - a
phone with full access cannot ring the others. "Stop" in the list ends a ring.

The app talks to the address for the phones (Settings -> House -> Family -> App; empty = this house on its network) over https, or
plain http on your own network or VPN - never plain http over the internet. **With Firebase, use an address
the phones reach from outside**: with a LAN or VPN-only address the tickle still wakes the phone
away from home, but its pull fails (widgets and updates do not arrive); the house logs a warning at
start. An address set there reaches the phones already paired too: each pull carries it (`srv`), and the app
moves to it once its own token works there (at most one try an hour) - no new QR. On each phone, once: allow notifications and the location permissions (app/README.md); the app never asks to skip
battery optimisation, and its ring stops by itself once the phone is in hand.

## Presence: who is home

The Family button in the header (before Log out; also Family phone in the Add menu) opens the Family page, the same as
Settings -> House -> Family: a strip with the add form and the app, a square per phone that opens its window lists each paired phone with a dot - at home, away or
not known yet - and "At home: ... Away: ..." above the list, next to Rights, Ring and Delete. Each phone
also has a device `person_<name>` (hidden from the tab grids) with `home` (true / false) and the event
`arrival` / `departure` for rules. A phone is home while the house believes it is on the house network. The app tells the house - when its network changes and when it
starts, not by a heartbeat - the gateway of its Wi-Fi network (a VPN is skipped), its OWN address on that network and, with the location
permission, the network's name (`POST /api/family/me/report`). The report is a state: home stays until a later report says otherwise (a
network that is gone is a report) or for 24 hours (`NET_HOME_MAX_S`) without any contact. Home drops only on a positive away report (a report or a pull from another
network or from mobile data), never on silence alone: a still phone in deep Doze may run no work for hours. A pull or report from the home
network renews the 24 hours; the last reports survive a house
restart (`plugin-state/family/net_home.json`; the entry of a revoked phone is forgotten, so a phone paired again does not inherit it). The open app screen's live link (`/api/family/live`) from a house-network address
(the house's network: `BIND_ADDRESS`'s /24, else that of the phones' address when it is a private IPv4 one, else none) counts too. A reported address in the house's network, or a gateway the house learned,
makes the phone home even with an always-on VPN; once the house learned a Wi-Fi name the name must match too, so a router elsewhere with
the same default address does not count. Nothing is set by hand: a report from the house's network teaches the house its router's
address and Wi-Fi name (`plugin-state/family/home_wifi.json`; the name is learned once, from the first report that has one; a report whose name does not match teaches nothing). Android lets an app read the name only with the location permission (the app asks once, then once more for
"Allow all the time", and explains; the location itself is never read or sent). A phone that could not read the name reports
`ssid_known=false` (the app keeps the last known name for the same gateway when a read fails): the name is then not asked and the address alone decides. The surest signal is the phone's MAC seen on the house Wi-Fi by the presence
plug-in: the phone's window on the Family page -> "Also at home when" -> that presence device (`PUT /api/family/<phone>/presence`). After the last such moment the phone stays home for 600 seconds
(default 600). After a house restart nothing is published, and no event fires, until a report is read back or the grace has passed.

## The room of a phone: the house's Bluetooth beacons

Nodes with Bluetooth send the house's iBeacon (`provision/firmware/beacon.yaml` in a house node, the `yash_beacon` part of a
yashGen Yash build) and say the address they send from on `<node>/beacon/mac` (retained). Only nodes PLACED ON THE MAP count:
a node's room is the room of its device on the map; a node that is not on the map is ignored, and moving it on the map moves
its room without a new firmware. The app's Settings has "Find my room by the house beacons" (off by default; on asks Android
for the Bluetooth scan, the location on Android 11 and older): once a minute it listens 4 s for the house's UUID
(`GET /api/family/me/beacons`) and sends what it hears (`POST /api/family/me/near {heard: [{mac, rssi, major, minor}]}`); the house takes the
loudest placed node and answers the room. The Family page shows "in <room>" for 3 minutes after the last answer.
`GET /api/family/beacon` (dashboard): the UUID (made once, `plugin-state/family/beacon.json`; firmware builds take it as the
secret `beacon_uuid`) and which nodes send, from where, and `panels: [{panel, room, major, minor, mac}]`.

The wall panels send it too (the panels plug-in: Panels -> a panel's card -> "Send the house's beacon"): a panel counts in
the room its card names, not by the map; a panel without a room counts for nothing. An ESP screen is known by its address
(`panel/<name>/beacon/mac`, retained), a tablet by major 22864 and the minor the house gave the panel (Android sends
from an address that changes; the app sends major and minor from version 0.48.0, an older app finds the ESP screens only).

## Updating the app from the house

Build the app (Build the app, or `app/build.sh`): the APK in `plugin-state/family/yash.apk` is the one
the phones fetch; Settings -> House -> Family -> App shows `yash.apk | <versionName> (<versionCode>) | <built>`. The app tells the house its version with each report and each pull; the list shows it and, when it is
older than the built APK, an "Update app" button (`POST /api/family/update`, the dashboard only; `name`
empty = every phone with an older app). The house then sends `update` down the phone's live link when its app screen is
open; otherwise the command waits for the phone's next pull and the phone is woken by a high-priority, data-less Firebase message. The
app downloads the APK from its own house address (not one named in the command), checks its sha256 and
size, and hands it to Android's installer, which accepts only an APK signed with the same key. From
Android 12 an app that installed the previous version updates without a tap; otherwise a notification
asks for one. Once per phone: Settings -> Apps -> Yash! -> Install unknown apps -> allow (the app
notifies when that is missing). The house also sends the command by itself, at most once an hour per phone, when a
phone reports an older version; the app's settings have "Check for an update" (`GET /api/family/me/app`).

## Entry requests on the phone

When a browser asks to come in through the house's guest access (`/guest`), every administrator's phone gets a notification
"A browser asks to come in" with the code the browser shows and its kind. The house sends `{cmd: guest, id, code, ua}` down the
phone's live link; without one the command waits for the phone's next pull (at most 5 entry requests are kept per phone) and the
phone is woken by a high-priority, data-less Firebase message. Any other phone never gets one, and the house refuses its answer
(403). Tapping the
notification opens a screen with the code, for how long (1, 2, 8 or 24 hours) and the rights (everything except locks and the
gate, or look only), and Allow / Deny; the phone answers with its own token (`POST /api/guest/{id}/allow` or `/deny`).

## The house's problems on the phone

An administrator's phone also gets the house's notices (a device offline, a radio down, a rule that did not hold, a switch on too long: the watchdog's
issues, a Zigbee device or bridge, a Thread border router's radio), `{cmd: notice, key, title, text}`. Tapping one opens the app's
Problems screen at the problem its key names, whether the app is closed, in the background or open; a problem the house no longer
has open says so. The screen lists the open problems, worst and newest first, then those solved in the last day, each with a
coloured dot for its level, since when and its room; a problem's card has the house's words, what to do and a button to its
device's card. Pull down to refresh. The top bar of an administrator's phone has the problems icon, with a red count when any is
open. The list is `GET /api/family/me/problems[?key=<notice key>]` (this phone's token; any other phone 403) ->
`{count, problems: [{key, notice, check, level, resolved, since, until, title, name, text, hint, device, room}], focus}`, in the
house's language; `focus` = `{notice, problem, device, open}` for a key. Without the watchdog plug-in the list is empty.

## Writing door cards from a phone

An administrator's phone is the antenna for writing an NTAG 424 DNA door card (plugins/sources/nfc/README.md). The write
starts in the app only ("Write a card" in its Settings, shown to administrators only), and the phone that starts it carries it:
it relays the card's commands; no other phone is told and the keys never leave the house.

## The app's screen and settings, from the dashboard

Family -> a phone -> Screen... sets what the app shows: its Main screen (whole cards, single channels or a remote, in order;
nothing chosen = the house favourites) and the rooms it has as tabs (every room it may see, or the ticked ones). Apply saves
(`PUT /api/family/{uid}/screen` with `items` and `rooms`; `GET .../screen/options` lists what the phone may show, by its rights).
The app's own edit (`PUT /api/family/me/screen`, items only) keeps the rooms. There is no separate Favourites tab in the app.

Under "The app on this phone" the dashboard sets room finding by beacons, the debug log and the app's language
(`PUT /api/family/{uid}/prefs`; a value never set here is null and the phone keeps its own), and asks for the log (`POST /api/family/{uid}/logrequest`). Each goes down the phone's live
link as `{cmd: "prefs", ...}` / `{cmd: "log"}`, else waits for its next pull (the phone is tickled); `GET /api/family/me`
carries `prefs` (with `log_wanted` until a log arrives), so a phone that was away takes them at its next start.

## Pages of other plug-ins in the app

A plug-in may offer its dashboard tab to the app (docs/plugins.md, "A page in the app"). From version 0.52.0 the app's menu lists
the pages this phone may see, above Settings, each with its icon and its name in the app's language; one opens as a page of its own
with the phone's key, and Back returns to the app. The list comes with the screen: `GET /api/family/me/ui` has `pages:
[{id, label, icon}]` when there is at least one; an older app ignores it. What a page may do is decided by the house at every
request, by the phone's rights. Settings -> House -> Family -> App -> "Plug-in pages in the app" (`app_pages` of
`GET/PUT /api/family/settings`, on by default) hides the entries on every phone; it changes no rights. A house whose address has a
path (`https://name/house`) has no pages in the app.

## Widgets on the phone

The Yash! app has one home-screen widget, Channel (1x1): a switch, a lock, a dimmer (top third
brighter, bottom third dimmer, middle on/off) or an air conditioner (its mode), with a short name
and an icon of your choice (app/README.md). The app tells the house which channels its widgets
show (`PUT /api/family/me/widgets`, within the phone's rights); the house looks at them every 2 s.
In a house without Firebase the change goes down the live link (`{cmd: state}`). In a Firebase house, only if you allow it
(Family phone -> "Widget states through Firebase", off by default) the house sends a tickle and the phone pulls the change over
HTTPS: nothing of the house goes through Google. The tickle gaps, per phone: a normal change at most once per 120 s; a
lock's change (high priority) after 10 s; a tickle the phone has not answered with a pull is repeated after 600 s, and a lock's gap
doubles with each unanswered tickle (10, 20, 40 ... up to 600 s). Without the setting the widgets update when tapped, every 15 minutes
and when the app is opened; while the phone charges the app also pulls every 2 minutes (battery is no concern then).

## The keys and tokens at a glance

| what | where you get it | where it goes | secret? |
|---|---|---|---|
| `google-services.json` | Firebase console -> Project settings -> Your apps -> the Android app -> download | `plugins/tools/family/app/app/google-services.json` (git ignores it) | no (it is inside the APK), but it is yours |
| service account key (JSON) | Firebase console -> Project settings -> Service accounts -> Generate new private key | a file outside every repository, e.g. `/srv/secrets/firebase-key.json`; its full path in `FAMILY_FIREBASE_KEY` | **yes** - full admin of the Firebase project |
| database URL | Firebase console -> Realtime Database -> the URL at the top (`https://<project>-default-rtdb.<region>.firebasedatabase.app`) | `FAMILY_FIREBASE_DB` | no |
| package name | you choose it once (default `com.yash.home`) | the Android app in Firebase, and `FAMILY_APP_ID` | no |
| address for the phones | this house on its network by default; a domain over https, a VPN address: Settings -> House -> Family -> App | settings `family.server_url` | no |
| `FAMILY_BRIDGE_KEY` | `make install` / `make update` generates it | `.env` (and the bridge host's `.env`, the same value) | **yes** |
| `MQTT_FAMILY_PASSWORD` | `make install` / `make update` generates it | `.env` (and the bridge host's `.env`) | **yes** |
| a phone's token (`yfd_...`) | made when the app swaps the QR's one-time code (`yfc_...`) | nowhere by hand: the app keeps it | **yes** - only its sha256 is kept here |
| release signing key | made by the first Build the app, or your existing key imported (step 4) | `plugin-state/family/app.keystore` + `app.keystore.pass` | **yes** |

## Step by step

### 1. A Firebase project of your own

1. <https://console.firebase.google.com> -> Add project (Analytics is not needed).
2. Build -> Realtime Database -> Create database (pick a region; start in locked mode - the bridge
   writes the real rules in step 3).
3. Build -> Authentication -> Get started (no sign-in provider needs enabling: the app signs in with
   custom tokens the bridge makes).
4. Project settings -> General -> Your apps -> Add app -> Android. Package name: `com.yash.home`, or
   your own (then set `FAMILY_APP_ID` to the same). Download `google-services.json` and put it at
   `plugins/tools/family/app/app/google-services.json`.
5. Project settings -> Service accounts -> Firebase Admin SDK -> Generate new private key. Store the
   JSON file outside every repository (not in the house repository either), readable by the user
   the containers run as (`PUID`), for example:

       sudo install -d -m 700 -o $(id -u) /srv/secrets
       mv ~/Downloads/<project>-firebase-adminsdk-*.json /srv/secrets/firebase-key.json
       chmod 600 /srv/secrets/firebase-key.json

### 2. `.env` of the house

    PLUGINS=...,family
    FAMILY_FIREBASE_DB=https://<project>-default-rtdb.<region>.firebasedatabase.app
    FAMILY_FIREBASE_KEY=/srv/secrets/firebase-key.json
    # FAMILY_APP_ID=org.example.yash      only if you chose another package name

A full path for `FAMILY_FIREBASE_KEY` (no `~`). Then `make update`: it generates `FAMILY_BRIDGE_KEY`
and `MQTT_FAMILY_PASSWORD`, creates the bridge's broker account (it writes `family/#`, reads
`home/state/#`), switches the compose profile `family` on and starts the bridge.

### 3. The database rules (once)

    docker compose run --rm family-bridge python yash_bridge.py rules

(after `make update`, which builds the bridge image).

### 4. Build the app

Settings -> House -> Family -> App -> Build the app: the build server's app builder (Settings -> Devices -> Computers and
servers: a computer with the Android app builder) builds it from `app/` here, signs it with the house's key and puts it where the pairing
page offers it. The key is made at the first build and kept in `plugin-state/family/app.keystore`
(with `app.keystore.pass`) - in the backup; lose it and every phone has to uninstall the app once.
With Firebase, put your `google-services.json` into `plugin-data/family/` first.

**A key you already have** (phones run an app signed with it): BEFORE the first Build, put it there
yourself - the keystore as `plugin-state/family/app.keystore`, its password as `app.keystore.pass`
and its alias as `app.keystore.alias` (when not `home`), each `chmod 600`. The package must be the
same too (`FAMILY_APP_ID`). Otherwise the first Build makes a new key and the phones cannot update.

By hand, on any host with docker - the same key (the house's, when there is one):

    plugins/tools/family/app/build.sh

It builds in a container and copies the APK to `plugin-state/family/yash.apk`, where the Family page
offers it. Without `app/google-services.json` it builds an app without Firebase (for a house without
it): the phone then keeps a link to the house open - a quiet "Connected to the house" notification -
and starts it again after a reboot. The signing key: the house's (`plugin-state/family/app.keystore`,
under a name of its own for the build, never touching an `app/release.keystore`); without one,
`app/release.keystore` with `ANDROID_KEYSTORE_PASSWORD` in the environment, else `app/debug.keystore`
(made once by build.sh - keep it, a new key means uninstalling the app on every phone). With both a
house key and a different `app/release.keystore`, build.sh stops: import yours as the house's key
first (above), so the dashboard and build.sh sign with the same one.

### 5. Pair a phone

Dashboard -> Add -> Family phone -> a name in latin letters (`kid`, `phone1`), tick Full access only
for a phone that may do everything the dashboard does -> Create QR. Scan the
QR with the phone's camera: the page installs the app (allow installs from the browser when Android
asks) and opens it; the phone connects by itself. The QR holds a one-time code, not the phone's
token: the app swaps it for a token of its own at once, and the code dies (a second scan, or a photo
of the QR, gets nothing). Unused, it dies after one hour (the list shows waiting / connected / qr
expired). Until the phone has used it, whoever scans it first gets the phone's place: show it only
to the phone, close it after the scan.
"New QR" in a phone's row (a new phone, a reinstalled app, an expired QR) makes a new token for that
name at once - the old one stops working - and keeps its name and rights. So does Add with a listed
name: the Full access box counts only for a name not in the list; Rights changes a listed one.

One phone, one entry: the app sends the phone's ANDROID_ID (`and-...`, it survives a reinstall signed
with the same key) when it claims a QR. A phone the house knows by that id gets its own entry back (its
name, widgets and the rules that ring it), when the QR was made for a new name; its old token dies,
and the QR's placeholder entry goes. Never matched by name. An app that sends no id still
pairs by its QR alone; the list marks a phone paired without the id ("New QR with an updated app
stops duplicates"). The absorbed entry keeps its name, widgets and rules; its rights and screen come
from the new QR (the admin's latest choice: a restricted QR never hands out the old full rights). A
New QR of a listed phone is never folded into another entry: claimed by a phone known under another
name, it is refused (409, "delete one of the two, then pair").

Delete (the dashboard, the house token only) removes a phone for good: its entry (token, QR code,
widgets, rights), its open sockets, its Firebase sign-in and push token, and the rules that ring it. A
row only Firebase still lists ("only in Firebase: a leftover") is deleted the same way.

A renamed device keeps its place on every phone: the rights, the app screen and the widgets follow the
new id.

Full access is "use the house, do not set it up": such a phone reads everything and changes devices,
rules, favourites, the player and voice, nothing else; the list is in docs/security.md ("A family phone with full access").

Administrator (above Full access in Rights) is full access plus: writes NFC cards and lets guests in. Only an administrator's
phone hears of a browser that asks to come in and may allow or deny it, list the guests and revoke a guest key; Administrator
ticks Full access with it. The member row says the level: administrator, full access, or limited: N devices.

Rights: Family phone -> Rights. Three levels: Administrator, Full access, or Limited. Limited lists the devices by the room
they serve (a device's Serves in its window, else the room it stands in; the phone's room tabs go by it too)
(a room's selector sets all its devices, opened it sets one), with locks and the gate apart at the top (hidden until chosen;
Control asks first) and devices with no room or of the house's machinery (Zigbee repeaters, speakers and microphones) under
Other; a search field shows with more than 15 devices. Per device: hidden / view / control; hidden devices
never reach the phone from the house server. A new phone without Full access sees nothing there until
you give it devices. The away state (the topics of state.json, through Firebase) is the same for
every paired phone: rights do not cover it.

### Logs from a phone

The app's Settings -> Send log posts its event log (with the app's version, Android and the model) to
`POST /api/family/me/log` with the phone's own token; a phone that cannot reach the house keeps the latest
one and sends it with its next pull or report. The house keeps the last 5 per phone, 256 KB each, text only,
in `plugin-state/family/logs/<uid>/<epoch ms>.txt` (removed with the phone), at most 12 an hour. The Family
page shows them in each phone's window ("Logs": their times, each opens the text; the dashboard only). The
app's address and key come only from a pairing QR: there is no field to type them.

## The bridge's own environment

`setup/compose.yml` sets them from the house's keys, never by hand: `YASH_FB_DB` (=
`FAMILY_FIREBASE_DB`), `YASH_FB_KEY` (the key file mounted from `FAMILY_FIREBASE_KEY`), `YASH_STATE_CFG`
(the whitelist, `/house/state.json`), `BRIDGE_KEY` (= `FAMILY_BRIDGE_KEY`), `MQTT_HOST` / `MQTT_PORT` /
`MQTT_USER` / `MQTT_PASS` (the broker `mosquitto:1883`, `MQTT_FAMILY_USER`, `MQTT_FAMILY_PASSWORD`). Three keep the code's default: `BRIDGE_PORT` (8790), `YASH_I18N` (`/app/i18n.json`, the labels) and
`YASH_QR_DIR` (`.`, where pairing QR images go).

## What the phones see while away

`plugin-data/family/state.json` (made from `setup/state.example.json` at the first `make update`)
lists the topics that go to Firebase `/state` - Google sees them, so list only what you want there.
The bridge account reads `family/#` and `home/state/#` only. Labels are English; the `"i18n"` part
adds the house's own words per language.
