# REST API

Everything under `/api` needs `Authorization: Bearer <DASHBOARD_TOKEN>` (or the header
`X-Token`); `/ws` takes it as `?token=` because a browser cannot set headers on a WebSocket. A page that must not have
a key in an address offers two subprotocols instead, `yash` and `yash.key.<the key in base64url, no padding>`: the house answers
`yash` and reads the key as a Bearer header (one that is sent too wins). For a WebSocket only; over HTTP it counts for nothing.
The page itself accepts `/?token=<token>&tab=<tab>` once to sign a device in (see security.md).
Any method but GET, HEAD and OPTIONS with an `Origin` other than the dashboard's host gets 403 (the
host is `Host` or `X-Forwarded-Host`; `DASHBOARD_ORIGINS` adds names a proxy uses). The page, its script,
`/i18n.js`, `/display.js`, the PWA files, `/guest`, `POST /api/signin` and the two guest request routes are open. In restricted mode
(`YASHOME_RESTRICTED=1`, security.md) only the routes a plug-in lists answer; every other one is 403.

## Devices and control

```
GET    /api/devices                             devices + controls
GET    /api/devices/{id}/status                 cached state {online, values, raw, last_seen?, waiting?
                                                ("start" | "return"), waiting_since?, offline_since?, cmd_wait?
                                                {code: value sent, in the device's own units: a raw brightness,
                                                true/false}, ...}: online = live (docs/device-state.md)
POST   /api/devices/{id}/control                {code, value} -> {ok, code, value, waiting?, via?} - the only actuation
                                                path; waiting: a confirm channel shows the device's report, not
                                                the value sent; 409 when the device is offline (never for a device
                                                marked wakes, a TV; via: a part of it, an IR remote, sent it instead);
                                                a brightness value is 0-100 % of the full range (home/cmd on the
                                                bus takes percent of the dim window)
POST   /api/devices/{id}/rename                 {name}: the display name only
PUT    /api/devices/{id}/serves                 {room}: the room it serves (voice, the room tabs, family rights); "" = the room it stands in
PUT    /api/devices/{id}/kind                   {kind}: the kind the owner gives it (the Kind field of its window; 400 for an unknown one); "" = worked out from its channels
PUT    /api/devices/{id}/tab                    {tab}: the dashboard tab the owner picks (the Add window): the device list gives it as the category; "" = its own category
POST   /api/devices/{id}/channel/{code}/rename  {name}: the channel label
POST   /api/devices/{id}/channel/{code}/dimrange {floor, ceil} -> {ok, code, floor, ceil}: the window of a
                                                brightness channel
GET    /api/devices/{id}/events                 {items}: its last events (at most 20)
GET    /api/devices/{id}/rules                  rules it takes part in
POST   /api/devices/relink                      {stale, into} -> {ok, id, from, migrated}: move every reference of an
                                                id that is gone onto a live one
GET    /api/devices/merge-plan?old=&new=        {old, new, moves: {what: count}, codes_only_old}: the dry run of a
                                                merge (house token; docs/devices.md)
POST   /api/devices/merge                       {old, new} -> {ok, backup, plan, migrated}: a light backup first
                                                (503 and no merge when it fails), then old becomes part of new
                                                (its alias) (house token)
GET    /api/devices/forgotten                   {items: [{id, name, data, kept}]}: gone devices still stored (house token);
                                                data = "kind:where" leftovers, kept = rules and panels naming it
GET    /api/devices/attention                   {items: [{id, name, room, transport, level, why, args, since, actions}],
                                                infra: [health rows]}: devices that need a look (house token): why
                                                offline (over 10 min) | no_reply | battery (< 20 %) | signal (zigbee
                                                linkquality < 30) | no_name | no_room, args {battery: [v], signal: [v]},
                                                level bad | warn, red first; actions pair | names | card; infra = the
                                                radios' and bridges' rows (broker, zigbee, thread, matter, ir) not ok
DELETE /api/devices/{id}/leftovers              {ok, removed, kept}: forget a gone device's data in one step (house
                                                token); 400 when it is here, 404 when nothing is stored
POST   /api/resync                              plug-in transports ask their devices to report now,
                                                the home/state mirror is republished: {ok, asked, devices}
GET    /api/wiring                              {entries: [{id, switch: {dev, code}, target: {dev} | {load, seg?},
                                                note}], state: ok | warn | bad} (house token; README "Wiring")
PUT    /api/wiring                              {entries}: the whole list; a new or changed entry must name a
                                                switch channel and an existing dev target (400), 409 while
                                                wiring.json is lost or broken
GET    /api/health                              {ok, mqtt, ts} - liveness
GET    /api/health/report                       {rows: [{id, state, title, detail, fix, args}], worst, ts}:
                                                Settings -> Overview (house token)
POST   /api/notice                              {key, title, text} -> {ok, sent}: a notice on the administrators' phones, for
                                                scripts (house token). key 1-64 of A-Za-z0-9._-, title 1-80, text 1-300
                                                characters after trimming, plain text (line breaks and control characters
                                                become spaces); 400 names the bad field; the same key replaces the earlier
                                                notice. sent: handed over to a plug-in, not delivered to a phone; 503
                                                {ok: false, sent: false, detail} when nobody took it (the family plug-in is
                                                off or failed)
WS     /ws                                      full state snapshot: when a status changed, at most one
                                                every 0.25 s (the latest), an unchanged one only every 2 s
```

## Rules

```
GET    /api/rules                               one view over bindings and automations: [{id, kind, enabled,
                                                when, conditions, then, title, ...}]; id b|<src>|<code>|<gesture>
                                                (a binding) or a|<device>/<code>|sched|<time>|<action>, a|...|inch;
                                                a binding with an end has end: {type, device, device_name, code,
                                                action, delay, gesture}; both rules of an old on/off pair that
                                                can merge have pair: <the other id>
POST   /api/rules/run                           {id} -> {ok, ...}: run a rule now (its window and conditions
                                                ignored; a rule with an end runs its start only);
                                                a binding adds what it did, a schedule {results};
                                                409 when its target is offline or gone (nothing sent), 502 when the
                                                command did not go out (e.g. a zigbee publish that failed)
POST   /api/rules/enable                        {id, enabled?} -> {ok, enabled}: false (or 0) disables, absent or null enables
POST   /api/rules/delete                        {id}
POST   /api/rules/merge                         {id} (either rule of a pair) -> {ok, id}: the on rule gets
                                                end {action of the off rule, delay 0}, the off rule goes;
                                                409 "not a pair any more"
POST   /api/rules/split                         {id} -> {ok, ids: [id, new id]}: the end becomes a rule of
                                                its own on the opposite edge (the delay is lost); 400 no end
                                                or a numeric trigger, 409 when that slot is taken
PUT    /api/bindings/{src}/{code}/{gesture}     create or change a binding: {target, code, action,
                                                for_sec?, retrigger?, conditions?, time_window?,
                                                threshold?, hyst?, end?: {action, delay_s}} (docs/rules.md);
                                                end: 400 unless a sensor gesture (true/false on a yes/no
                                                sensor, below/above on a numeric one), action and end.action
                                                on/off, no for_sec, delay_s 0..7 days, not a plug-in action;
                                                409 when the opposite yes/no slot is taken, or when writing
                                                into the end slot of a rule with an end; a changed or removed
                                                end cancels its waiting shot; a plug-in action
                                                marked house_token_only: 403 for any other token, also
                                                on rules/run, enable and delete
GET    /api/automation/{dev}/{code}             auto-off + schedule of a channel
POST   /api/automation/{dev}/{code}             {inching_sec?, schedule?: [{time, days, action}]};
                                                a field left out keeps its current value; a write that
                                                takes a set auto-off to 0 is logged at WARNING with the
                                                route and who sent it (rules/delete of an inch rule too)
```

## Favourites, rooms, layout

```
GET    /api/favorites
PUT    /api/favorites/{device}/{code}           {alias} -> {ok, favorite}: switch channels only (else 400)
DELETE /api/favorites/{device}/{code}           -> {ok, removed}
POST   /api/favorites/reorder                   {order: ["device/code", ...]}
GET    /api/scenes                              -> [{id, name, actions: [{device, code, value}]}]: a scene is a named list of on/off channel commands (Settings -> Scenes); Favourites shows a button for each
POST   /api/scenes                              {name, actions?} -> {ok, scene}: at most 30 scenes of 50 actions; a name taken by another scene is 409; an action on a known device must name a switch channel of it (else 400), one on a missing device is kept
PUT    /api/scenes/{id}                         {name, actions} -> {ok, scene}: replaces the scene (404 unknown; actions checked as in POST)
DELETE /api/scenes/{id}                         -> {ok, removed}
POST   /api/scenes/{id}/run                     -> {ok, sent, errors: [{device, code, error}]}: each action goes through the device control path in turn; a device that is gone or refuses is skipped and listed in errors, the rest still go; an empty scene sends nothing
POST   /api/rooms/{id}/lights_off               -> {ok, sent, errors}: OFF to every power switch of the lights serving the room, the ones its tab shows (the "all lights off" button of the room header)
GET    /api/rooms                               -> [{id, name, devices, serves, sensors: {temperature|humidity: {pick, order}}}]: devices = those standing in it (the map), serves = those serving it; order = the sources the room's reading is tried in
GET    /api/rooms/locked                        -> {devices, rooms, hidden}: what a plug-in owns (the map) and the rooms with no tab; a PUT that would move such a device answers 409
POST   /api/rooms                               {name, devices?} -> {ok, room: {id, name, devices}}: made by the map (a room with no outline yet)
PUT    /api/rooms/{id}                          {name?, devices?} -> {ok, room}: what is left out stays; a new name renames its outline too
GET    /api/rooms/{id}/sensors                  -> {temperature|humidity: {pick, order, options: [{dev, code, name, value, advanced, preferred}], reading, silent}}: what may read the room, what reads it now; silent: a hand choice that gives nothing (its last report)
PUT    /api/rooms/{id}/sensors                  {kind: temperature|humidity, source: auto|"dev/code"} -> {ok, pick, order}: one of the room's options; auto never takes a module's own board
GET    /api/rooms/{id}/refs                     -> {named_by: [{kind: rule|panel|satellite, name}]}: what still names it, asked before a delete; changes nothing
DELETE /api/rooms/{id}                          -> {ok, removed, named_by}: the room and its outline on the map; its tile sizes and tab order go with it
GET    /api/tab_order
POST   /api/tab_order/{tab}                     {order: [device ids]} -> {ok, tab, count}; a narrow screen (<= 640 px)
                                                keeps its own under {tab}@narrow (till then it draws {tab})
GET    /api/tile_sizes
PUT    /api/tile_sizes/{scope}                  {device, w?, h?, col?, hn?, cn?} -> {ok, scope, device, w, h, col, hn, cn}: w columns
                                                (0-8), h min height px (0-2000), col pinned column (-1-32), hn min height
                                                px and cn pinned column on a narrow screen (<= 640 px; absent = kept as
                                                stored; no cn = auto there), clamped; all 0 and col, cn -1 = auto, the entry is dropped
GET    /api/house                               -> {lang, langs, backup_at?, demo_host?, rule_end_delay_s?}: the house language (Settings -> House language) and the ones there are
                                                (English + every dictionary of i18n.json)
PUT    /api/house                               {lang?, backup_at?, demo_host?, rule_end_delay_s?} -> the same as GET: the house token only; /i18n.js leads with it.
                                                rule_end_delay_s: 0..86400, the delay a new rule's When it ended starts with (Settings -> Rules);
                                                backup_at: HH:MM or off (Settings -> Backups, the nightly loop takes it at once), "" = BACKUP_AT of .env;
                                                demo_host: host[:port] (443) the health page checks by a TCP connect, "" = none
                                                (window.HOUSE_LANG), the default of a screen where nobody picked a language
```

`/api/devices/relink` is the repair after an id changed behind the dashboard's back (a device
renamed in its own system, a node re-flashed under another name): bindings (source, target,
condition), favourites, rooms, automations, disabled-rule ids, name and channel overrides, wiring
entries, state, events and timers move onto the live id, and the old retained mirror is cleared. The reference
audit at start-up logs every stored id that resolves to nothing. `/api/devices/{id}/rename`
changes only what you see.

## Generic MQTT / ESPHome discovery

```
GET    /api/esphome/discover                    {nodes: [{node, title, model, availability_topic, alive, controls,
                                                n_controls, skipped, registered, device_id}]}: nodes publishing
                                                homeassistant/*/config; a control with ent_cat config/diagnostic
                                                is aux (no say in the category), a config number a folded setting_int
POST   /api/esphome/add                         {node, id?, name?, category?, codes?, force?} -> mqtt_devices.json,
                                                answer {id, name, category, controls, subscribed} (force: add a
                                                node that is not answering now)
POST   /api/esphome/remove                      {id} -> {ok, id}: a generic MQTT device off the dashboard
POST   /api/esphome/purge_discovery             {node, force?}: drop the retained configs of a dead node
GET    /api/esphome/mqtt_block?account=         {accounts, account, yaml, warning, secret}: the mqtt: block for a
                                                node's yaml with a device account (house token: it shows a password);
                                                an unknown account: the first by name; secret may carry ap_password;
                                                no device account (MQTT_DEVICE_USERS, each with its password):
                                                only {accounts: [], yaml: "", secret: ""}
```

discover and add answer 503 "broker not reachable" while the backend has no broker connection.

## Signing in, backups, update

```
POST   /api/signin/start                        -> {code, valid_s}: a 6-digit code for a new screen (house token)
POST   /api/signin                              {code} -> {token}: no token needed; once, within 5 min, 5 tries
POST   /api/guest/request                       -> {id, secret, code}: a browser asks to come in (/guest); no token, 5 per IP in 10 min
GET    /api/guest/request/{id}?secret=          {state: pending|allowed|denied|expired}; allowed: {token, hours} once
GET    /api/guest                               {pending: [{id, code, ip, ua, age_s}], guests: [{gid, label, scope, expires, ip, ua}]} (an administrator)
POST   /api/guest/{id}/allow                    {hours: 1|2|8|24, scope: no_locks|view} -> a yg_ key for that browser (an administrator)
GET    /api/guest/settings                      {accept, paused_until}: does the house take entry requests (an administrator)
PUT    /api/guest/settings                      {accept}: the switch; more than 10 requests an hour pause them for an hour by themselves
POST   /api/guest/{id}/deny                     the request is refused (an administrator)
DELETE /api/guest/keys/{gid}                    the guest key stops working (an administrator)
GET    /api/backups                             {items, age_s, error, warnings, at, nightly, keep} (house token)
POST   /api/backups                             a backup now: {ok, name, warnings} (house token)
GET    /api/backups/{name}                      the archive (house token)
POST   /api/backups/upload                      the raw body of a backup file, kept as a new archive: {ok, name} (house token)
GET    /api/helper/state                        the update helper's view: plug-ins, keys, versions (house token)
POST   /api/helper/plugins                      {on: [names]}: the plug-ins to run (house token)
POST   /api/helper/env                          {key, value}: a key of .env (house token)
POST   /api/helper/jobs                         {kind: apply | update | rollback | restore | restart, file: a backups/
                                                archive for restore} (house token); 404 no such backup
GET    /api/helper/jobs/current                 the running or last job (house token)
```

"House token" here: the dashboard's own token; a phone's token or a panel's key get 403. The
helper routes answer 503 when the host has no helper (run `make update` once there) or it does not answer.

A merge makes a light backup (`yashome-backup-<date>-<time>-light.tar.gz`): the house's settings and
data without the ESPHome build cache and the voice recordings. It is listed and restorable like the
others; the newest 5 stay, and it never counts as the nightly backup. Settings -> Sign in from
another screen asks for the code; the new screen types it on its sign-in card.

## Plug-ins

```
GET    /api/plugins                             {loaded: [{id, name, version, ui, ui_v, i18n, group, requires, icon, menu_group, menu, title?, description?, menu_id?, menu_title?, menu_expl?, menu_order?, required_by}], failed: [{id, error}], off: [id], dirs, about: {id: {title?, description?, i18n}} (off and failed ones)}
GET    /plugins/{name}/ui.js                    the public files of a loaded plug-in, no token (GET and HEAD)
GET    /plugins/{name}/i18n.json
GET    /plugins/{name}/static/{file}            .js .mjs .css .json .png .svg
```

Plug-ins add their own routes. They need the token, except the few a plug-in opens itself: pairing
(`POST /api/family/claim` -> {tok, uid, name}, `POST /api/panels/register`, `GET /api/panels/register/{id}`), the files a
computer of the house installs (`/plugins/build/server.tar.gz`, `/plugins/player/host.tar.gz`,
`/plugins/touchmouse/host.tar.gz`, `/plugins/voice/tts.tar.gz`), the satellites' spoken files
(`/plugins/voice/tts/{kind}/{name}.wav`), the apps (`/plugins/family/yash.apk`, `/plugins/panels/panel.apk`,
`/plugins/panels/app`: the launcher's version), `/nfc` (GET and POST), the panel pages (`/panel-view`, `/panel-view.html`,
`/panel-builder`) and zigbee2mqtt's page (`/plugins/zigbee/ui`, with the pass below). A plug-in's README describes its
routes; the Zigbee plug-in:

```
POST   /api/zigbee/pair/start                   permit_join on
POST   /api/zigbee/pair/stop                    permit_join off
GET    /api/zigbee/pair/status                  {active, remaining, found, orphans}
POST   /api/zigbee/pair/add                     {ieee, friendly_name?, name?, room?} - name a newly joined device (a room with no name: "<Room> <kind>");
                                                409 a name taken, 504 (renamed) / 500 the device did not register
POST   /api/zigbee/device/rename                {id, to} - renames in zigbee2mqtt AND moves every reference
POST   /api/zigbee/device/remove                {id, force?}
GET    /api/zigbee/gateway                      {port, adapter, coordinator, firmware, ieee, channel, pan_id, ext_pan_id,
                                                key_set, version, online, since, info_at} (house token)
GET    /api/zigbee/gateway/key                  {key}: the network key (house token)
POST   /api/zigbee/gateway/check                {port?} -> {ok, how, args}: a TCP connect to a network coordinator (house token)
GET    /api/zigbee/reach                        {settings, defaults, bounds, down: [{id, name, room, router, since, by, told}],
                                                heal: {open, until, remaining, last, why, human}, heals} (house token)
PUT    /api/zigbee/reach                        {fails?, notify?, notify_min?, heal?, heal_min?, window_s?, every_min?} -> the view;
                                                422 out of bounds (house token)
POST   /api/zigbee/reach/pair                   {id} -> {open, until, remaining, by}: Open for pairing for a device not answering
                                                (permit_join {"time": window_s}, closed after); 404, 409 it answers, 503 (house token)
POST   /api/zigbee/ui                           {url}: a pass (a cookie for /plugins/zigbee/ui, 12 h) to zigbee2mqtt's page (house token)
```

The panels plug-in's content fit has `GET`/`PATCH /api/panels/fit-settings` (its tunables, PATCH with the house token),
`POST /api/panels/fit` (the plans of up to 200 widgets) and `PUT /api/panels/{name}/fit` (a panel's switch); its README
describes them.
`PUT /api/panels/{name}/beacon` `{on}` is a panel's "Send the house's beacon" (400 for a board without Bluetooth);
`GET /api/panels` shows it as `beacon: {able, on, minor, state, mac}`, and `GET /api/family/beacon` lists the panels
that send it from a room (`panels: [{panel, room, major, minor, mac}]`); both READMEs describe them.
`GET|PUT /api/watchdog/on-long` `{grace_min, notify, device, code, max_on_min}` is the watchdog's "On too long": the grace after a
switch's auto-off, the owner's notices, a channel's longest on (0: none) (house token); the watchdog README describes it.
`GET /api/family/me/problems[?key=<notice key>]` is the house's problems for an administrator's phone (its own token; any other
caller 403): `{count, problems: [{key, notice, check, level, resolved, since, until, title, name, text, hint, device, room}], focus}`,
the watchdog's open issues and those solved in the last day, in the house's language; the family README describes it.
`GET /api/family/me/ui?lang=<xx>` is a phone's own screen (its own token); it has `pages: [{id, label, icon}]`, the plug-in pages
this phone may open in the app, only when there is at least one. `GET|PUT /api/family/settings` `{app_pages}` (default true; PUT
with the house token) lists them or not; docs/plugins.md, "A page in the app", says how a plug-in offers one.
