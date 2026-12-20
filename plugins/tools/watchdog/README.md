# watchdog - the house keeps itself consistent

One loop every 45 s runs checks so nobody has to babysit the house. A **data** fix (a retained ghost, a dangling reference) is made and
logged at once; an **actuation** fix only for a state a rule set, rate limited, and never for a lock (by its category or a "lock" channel), an air conditioner, the boiler or anything
marked sensitive; everything else is reported. Every fix is one log line with its reason (`[watchdog] <check> <subject>: <what>`).

| check | what it does |
|---|---|
| `rules` | a channel a rule switched (`core.bind_origin`) while the rule's source (a live binary sensor) has said the opposite for 2 minutes, and a plain on/off rule for that opposite exists for the same channel: that rule runs again (its conditions apply), once per 2 minutes, twice at most, then an alert. A channel nobody's rule switched (a hand, the app, voice) is never in the list; an IR remote (no feedback) is skipped; a target on the never list is only reported |
| `fresh` | an online sensor that has reported nothing for longer than its kind does (mains 20 min, battery 6 h; buttons, voice and indicators never) gets `stale: true` in its status: the dashboard dims its card (marked as stale), a room's temperature and the voice answers never use it; the next report clears it |
| `commands` | the newest command to a channel (`core.sent_commands`; the watchdog's own retry is no new command) while the device has reported since and, past the channel's confirm window, still says the value from before: sent again once (never for a never-actuate or IR device, nor a channel its plug-in marks `"toggle": true` (a key that only flips): those are open issues with "Send again"), then an alert; a channel the device lists in `no_enforce` (a TV that wakes by itself) is not checked at all |
| `ghosts` | the retained `home/state/<id>/*` of ids that are no device are cleared (every 10 minutes) |
| `refs` | a gone device's data (name, channel names, dim windows, favourites, rooms, tab order, tile sizes, a room's thermometer) is listed in one row "Forgotten devices" that opens Settings -> Devices -> All devices -> Forgotten (Forget removes it by hand). It is forgotten by itself only after `forget_days` (30; 0 = never; Settings -> Automation -> Watchdog) of absence, and only while its system runs: its plug-in is loaded and another device of its transport is here. A device the watchdog never saw is only listed; one held back by its system makes the row a warning. Rules, automations and panels that name it are reported after about 3 minutes, never touched |
| `presence` | the phones (Yash! app) and the router (presence host piece) disagree for 30 minutes: reported |
| `gone` | a device of the house (any transport) offline (its `offline_since`) longer than its kind allows (mains 15 min, battery the `fresh` battery window, 6 h) is a red issue naming it, its room, its transport and since when; it closes when the device reports again. The parts of one thing (`core.device_parts`: a tablet's microphone and speaker are of its panel) offline together are one issue naming the thing and its room (`gone:panel:<name>`), one notice and one back; a part offline while its sibling is up is its own issue, named with the thing's room. Never judged: buttons and remotes (a button category or only trigger channels), the `never` categories (`button`, `tv`: a TV is off by hand), phones, IR and virtual devices, a device of a plug-in that is off, a device whose bridge or broker is down (that radio's issue stands for it; its devices count from its return) |
| `on_long` | a switch channel with an auto-off (`inching_sec` > 0, its rule enabled) on longer than the auto-off plus `grace_s` (10 min), or a channel with a longest on (`max_on`, set in its device window, for one without an auto-off; with both the shorter): a red issue (`on_long:<device>/<code>`) naming it, how long it is on and its limit, and one owner notice (`core.owner_notice`) per ON period; it closes when the channel reports off, with one "off again" notice. The ON period is timed by the watchdog itself (first seen on) and kept in `state.json`, so a restart (a replayed or re-armed auto-off) does not start it again; an offline or unknown channel keeps its period and is not judged. The watchdog never switches it off: the auto-off timer does that |
| `radios` | the house's own radios: a Thread border router whose radio is gone, that does not answer or that is no leader or router (the thread plug-in's count), zigbee2mqtt offline (the issue counts its devices: "zigbee2mqtt offline: 14 devices"), the MQTT broker unreachable, for `radio_s` (5 min): a red issue each, closed when back. A border router the thread plug-in counts as down opens on its clock and at once when that plug-in told the owners (its `alert_min`), so the problems list has what the notice names |

The owner hears of a `gone` or `radios` issue (`core.owner_notice`, the administrators' phones): one notice when it opens, none while it is open,
one "back" when it has stayed closed 10 minutes (an hour when it came back within the hour: a flapping radio is no storm); three or more devices
lost in one loop are one notice. The zigbee plug-in's own notice is the one for its devices and its bridge while its notices are on (Settings ->
Zigbee -> Not answering, it has the steps to bring a device back), and for a device it told of already; the thread plug-in's own for a border router it counts as down (its radio gone or silent, or no leader or router).
The watchdog tells of the rest (a border router that does not answer, the broker, every other transport). A told issue survives a restart (`state.json`).
Settings -> Automation -> Watchdog -> Offline devices: the three times and the notices on or off (off: the issues still open); `GET|PUT /api/watchdog/gone`
`{mains_min, battery_h, radio_min, notify}` (the house token).
Settings -> Automation -> Watchdog -> On too long: the grace after the auto-off and its notices on or off; a channel's longest on is in its
device window ("Longest on"). `GET|PUT /api/watchdog/on-long` `{grace_min, notify, device, code, max_on_min}` (0: no longest on; the house
token) -> `{grace_min, notify, max_on: [{device, code, name, minutes}]}`.

An issue closes by itself when its cause is gone (it stays in `resolved` with its duration); one that comes back within the hour is the same
entry with a count (`opened`).

The dashboard has a "Health" button in the header beside History (owner only): its dot, and its border while something is open, take the colour of the worst open issue (green = nothing open, yellow = a warning, orange = a retry waiting for its answer, red = an alert), the number of open issues follows the word, and a press opens the report (open issues, fixes, solved by themselves, observations, the digest) in a dialog. A fix is listed only once the device confirmed it (the issue the house acted on is gone; a retry that fails is an alert, not a fix); a command speaks the device's own verb (unlock, turn off), never a field or True/False; the history shows the last 24 h, older rows behind "More N", and keeps 7 days. `GET /api/watchdog` (the house token): `{status, count, issues, fixes, resolved, digest}`; `status` is `green` (nothing open), `yellow` (a warning),
`orange` (a retry waiting for its answer; the history never colours it), `red` (an alert). A daily digest is made after 08:00. The row "Home watchdog" is on
Settings -> Overview.

The confirm window of a channel is learned from its own answers (`core.ON_REPORT`: the time from a command to the device's first report of the value, the last 20): max(15 s, 1.5 x their 90th percentile), at most 180 s, once 5 are known; before that the start value of the device's kind (`confirm_start`: a lock 60 s, a TV 90 s, else 15 s). The device window shows it ("answers in about N s, waits M s") and takes a wait by hand (`confirm`), which wins. An answer after the window, before any retry, is listed under "Answered slowly", not as a problem. `GET|PUT /api/watchdog/answers/{device}`, `POST /api/watchdog/resend {key}` (the house token).

`GET|PUT /api/watchdog/settings` reads and sets `forget_days` (Settings -> Automation -> Watchdog -> Forgetting).
`POST /api/watchdog/note {title, text}`: a helper of the house posts what it found; the last 20 are kept (in `state.json`) and shown
in the report. All with the house token.

Files: `plugin-state/watchdog/state.json` (the rule origins, so "a rule set it" survives a restart, the fixes, the slow answers, the digest, since when each gone device is gone and its plug-in and transport, the issues the owner was told of, since when each watched switch is on and which ON period was told); `plugin-data/watchdog/latency.json` (the answer times);
`plugin-data/watchdog/settings.json`, all optional:

    {"never_actuate": {"ids": ["water heater"], "categories": ["lock", "climate"]}, "checks": {"rules": true, "fresh": true, "commands": true, "ghosts": true, "refs": true, "presence": true, "gone": true, "radios": true, "on_long": true}, "fresh": {"mains_s": 1200, "battery_s": 21600}, "gone": {"mains_s": 900, "battery_s": 0, "radio_s": 300, "notify": true, "never": ["button", "tv"]}, "forget_days": 30, "confirm_start": {"lock": 60, "tv": 90}, "confirm": {"front_lock/locked": 90}, "on_long": {"grace_s": 600, "notify": true, "max_on": {"pump/state": 3600}}}

A device with `"sensitive": true` in its registry entry is never actuated either.

| file | what |
|---|---|
| `__init__.py` | the loop, the checks, the routes above, the health rows |
| `ui.js`, `i18n.json` | the Health button and its report, the Watchdog page in Settings (offline devices, on too long, forgetting), the device window's answer time and longest on |

Setup: turn `watchdog` on in Settings -> Maintenance -> Plug-ins and update. Everything else is optional (the file above).
