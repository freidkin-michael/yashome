# radar - zones and calibration of a yashGen presence radar (LD2410, LD2420)

A yashGen device with an LD2410 module names its radar settings in its description by role (`radar_move_threshold`,
`radar_still_threshold`, `radar_move_energy`, `radar_still_energy` with a `gate` 0-8, `radar_max_move_gate`,
`radar_max_still_gate`, `radar_timeout`, `radar_engineering`; docs/device-description.md, "Radar roles"). This plug-in reads
them through `core.use("fwdesc").description_of(device)` and adds a "Presence radar" section to that device's window:

- **Zones** (folded): every gate's moving and still threshold (a gate is 0.75 m: the row says where it starts), the farthest
  moving and still gate and the hold time, as the device keeps them (its retained states). Send to the device writes the
  changed values (checked against each entity's `min`/`max`) in the background, as in "Writing" below, and the section shows
  "n of m written", then what the device took. The hold time is offered up to 600 s (the device takes 65535): Advanced ->
  Longest hold time offered (`timeout_max`, 10-65535). No engineering mode is involved.
- **Calibrate presence** (only with `radar_engineering` and energies in the description): a window in three steps.
  1. Leave the room empty: engineering mode on (the switch's `payload_on`/`payload_off`, ON/OFF by default), the energies of each gate measured for 30 s (the field takes 10-300) on a
     bar chart, the highest of each gate marked. Energies kept by the broker from before are no reading and are skipped. The
     device sends them at most every 2 s, so the shortest measure is 10 s (30 s = about 15 readings per gate).
  2. The proposal: threshold = that peak + a margin (10, 0-100), within the entity's limits; a gate with no reading keeps its
     value; a gate whose value the device never said (no state) is n/a, read-only with the reason as a tooltip, and is never
     written, here and in Zones (some radars ignore a still threshold at near gates). The table shows the empty room, the value
     now and the new one, each editable. Apply writes them in the background ("Writing" below); the check step shows the
     progress and the result, and draws what the device read back.
  3. The check: stand or sit at your spot; the device's binary sensors and the energies live against the new thresholds.
     Measure again (back to 1, engineering mode stays on) or Done, both once the write has ended. The window's footer is a plain Cancel (Close after an
     error): it ends the session like the x; the only primary button is Apply, then Done.

  Engineering mode is switched OFF at Done, on closing the window (any way), on an error, when the window stops asking for
  20 s (a closed tab, a lost phone), after 15 min and after a restart of the house (the sessions with engineering mode on
  are kept in `plugin-state/radar/open.json`; the loop sends OFF until the broker takes it). The seconds and the margin are
  set in the window; the last ones used are kept in `plugin-data/radar/settings.json` as the next defaults (with `timeout_max`, `gap`, `readback`, `tries`).

  **Sit still, then leave.** With "Sit still first" on (the default) the wizard starts with a sitting phase (`still_seconds`,
  30 s, 10-300): sit at your usual spot, the energies are kept as the signal; then "I have left", and the empty room is read
  after `leave_s` (15 s, 0-120) so the walk out is no noise. The proposal is the noise peak + the margin (the sitting
  energy only checks it), and each gate is checked: a threshold at the top of the scale (the gate's max, at most 100) is
  refused, measured or not (a line under the table says so, Apply is off, the server answers 400 and the wizard stays on
  the proposal); one under `min_ratio` (3, 1-10) times the noise is warned about (ghosts likely, compared unrounded); one
  at or above what the sitting person gave is warned about (the radar would not see them). Every warning of a gate gets
  its own line under the table and they follow the edits. The four settings are in the wizard's Advanced and in
  `PATCH /api/radar/settings`.

**The card's live state.** On a device with a presence the card shows, in words and bars, whether someone is here, what the
radar sees (moving at gate n, a still target, nobody; nothing while "Keep presence while still" is off, as the targets are
read only then), since when and why it is held, the last movement ("n min ago"), when and why it lets go, and the energy
of each gate against its threshold (only while engineering mode is on). It is read every `live_s` s (5, 2-60; "Card
refresh" in the Advanced of the card and of the wizard), and a failed read is tried again the next period; it comes from
what the core already knows, nothing is sent to the device and the hold logic is not touched.

**Keep presence while still** (off by default; on the card of any generic-MQTT device with a presence: a bool sensor
coded `presence`, or one whose topic ends in `presence/state`). An LD2410 says OFF when someone sits
or lies still long enough (and it sees no still target at all at gates 0-1). With the option on, a hold starts on the
first frame of someone coming in: the radar's presence going ON, or a live moving target (a moving frame that comes
before the presence one turns the presence ON itself; also when the radar's own presence never went OFF). While held,
the radar's OFF is not passed on. Motion and stillness count apart. The hold is released when:
- the radar saw nobody (no moving, no still target, its presence OFF) for the **leave delay** (on the card next to the
  option: 300 s, 1-3600); a target seen again stops that clock, also one that comes as a retained frame after a
  broker gap;
- the door gates are on (Advanced: "Release fast after a move at the door gates", off by default; gates from - to,
  0-8, by default the farthest moving gate), the last movement was there and then the room was empty for 20 s (3-600);
  moving at another gate after that cancels the exit. Set them to the gates by the door only: the farthest gate is often
  where people sit or stand, and a move there before a still person the radar cannot see released the hold in 20 s;
- a still target alone, with no movement, held it for 60 min (5 min - 12 h, counted from the last movement): a
  reflection that stays after everyone left. The presence becomes OFF (not the radar's ON), so the next entry is an edge.
  Only a still target with the moving one OFF counts; a moving target still ON, or a radar with no target topics (a
  presence alone), is never released this way. The cost: a person who really sits with no movement the radar can see
  (asleep on the sofa) for longer than this is released too; raise it (Advanced, up to 12 h) for a room like that;
- the radar was offline for the leave delay, at least 10 s: a broker reconnect is no leave (its availability topic, or no state for long: the core's liveness):
  its last still=ON does not keep the hold, and the presence becomes OFF ("radar offline");
- the option is turned off (the hold ends at once, the presence becomes the radar's own value).
The card says "Held since hh:mm" or "Released at hh:mm: <why>", and what the radar says now (moving at gate n, a still
target, nobody): walk out of the room and read the gate to set the door gates. The hold is applied where the core takes in a
generic-MQTT report (`core.VALUE_FILTERS`), so the status cache, the rules and bindings (a light bound to the presence), the history
and the dashboard all see the held value, with no edit of a rule. The radar's own value stays visible as the channel
`presence_raw`, beside `radar_moving`, `radar_still` and `radar_moving_distance` (cm; gate = distance / 75 cm on an LD2410 (0-8), / 70 cm on an LD2420 (0-15); the door gates always count 75 cm gates and need a moving-target topic, a stock LD2420 has none): a part
of the device (`radar-hold`) the plug-in adds while the option is on. Their topics are the ones the device has beside
the presence: a yashGen node (it has a description) `moving_target`, `still_target`, `sensor/moving_distance`, and none
it does not have (an LD2420 has no target topics: its presence alone keeps the hold); a device without a description
gets the house YAML names (`<x>_moving`, `<x>_still`, `sensor/<x>_moving_distance`). They can be set in Advanced. The settings
are kept in `plugin-data/radar/hold.json`, the holds and their timers in `plugin-state/radar/hold-state.json`: a restart
keeps a hold. Nothing is sent to the device. A release is a report of the device's presence (the radar's own value then).

**Writing.** An LD2410 drops writes sent back to back (radar-1, 05.10: it needed about 3 s between two). So Apply and
Send to the device run a job in the background: only the values that differ from the device's current ones are written,
one at a time, `gap` s apart (3 s; Advanced -> Pause between two writes, 0.5-10 s, `PATCH /api/radar/settings {gap}`);
then `radar_query_params` is pressed and the states are compared with what was asked for (Wait for the read-back, 8 s,
2-30, `readback`). A value that did not take is written again with the same pause, up to Tries per value in all (3, 1-5,
`tries`). All three are in Zones -> Advanced. The result says per value: taken, or not taken. A Zones
write uses a connection of its own (the retained states are the current values); Apply uses the calibration's connection.
One write per device at a time (409). Closing the calibration (Done, Cancel, x, the 20 s idle, 15 min) stops a running
write before engineering mode goes OFF, so no write follows the OFF.

The card's own channels of these entities (thresholds, energies, the engineering switch) are hidden from Readings and
Settings while the section shows them (`hideCodes` as a function of the device). After a settings write an LD2410 may see a
ghost for 10-20 s (the watchdog's `config_quiet` knows it); the check step says so.

The calibration has its own broker connection (the backend's account), subscribed to the radar's state topics; a fallback OFF
goes through the house's connection. Nothing is published to a device outside these routes.

Routes (all with the house token):

| route | what |
|---|---|
| `GET /api/radar/devices` | `{devices: {id: {calibrate, hide, zones, hold}}}`: the devices whose description has radar entities (zones), and those with a presence that can be held (hold) |
| `GET /api/radar/{id}` | the zones: `gates`, `gate_m`, `move`/`still` (lists per gate, null = not said), `limits`, `one` (`max_move_gate`, `max_still_gate`, `timeout`: value, min, max, step, unit), `calibrate`, `settings` |
| `POST /api/radar/{id}` | `{move, still, max_move_gate, max_still_gate, timeout}` (lists per gate, null = unchanged): the write job at once (see the jobs row); 409 when one runs for the device |
| `GET /api/radar/jobs/{jid}` | a write: `{state: reading / writing / checking / done / stopped / error, sent, total, round, gap, tries, error, items: [{key, way, gate, value, ok, tries, unchanged}]}` (`ok` null: no state topic, not read back) |
| `POST /api/radar/{id}/calibrate` | `{seconds, sit}`: engineering mode on, measuring (with `sit`: sitting still first, `still_seconds` s, state sitting then sat); the session (409 when one runs for the device) |
| `GET /api/radar/sessions/{sid}` | `{state: sitting / sat / sampling / sampled / checking, seconds, sit_seconds, grace, elapsed, gates, live, sit, peak, old, now, presence, job}` (`now`: the thresholds as last read back; `job`: the last Apply, as in the jobs row); each read keeps it alive |
| `GET /api/radar/{id}/hold` | keep presence while still: `{config (on, silent_s = the leave delay, exit_on, exit_from, exit_to, empty_s, max_s = a still target with no movement, the three topics), limits, state (held, since, last_motion, released {why: exit / max / silent / offline / off, at}, raw, moving, still, gate)}` |
| `PATCH /api/radar/{id}/hold` | `{on, exit_on, exit_from, exit_to, empty_s, max_s, silent_s, moving_topic, still_topic, distance_topic}`: clamped; off releases at once; as GET |
| `GET /api/radar/{id}/live` | the card's live state: `{device, present, raw, moving, still, gate, hold_on, held, since, last_motion_s, release: {why, in_s} or null, released, silent_s, energy: {gates, gate_m, move, still, move_threshold, still_threshold} or null, live_s, door_gate, gate_cm, triggers: {items: [{at, gate, cm, found, s, open, cut}] newest first, total, blips: [{gate, count}], n, blip_s, window_s, log, distance, module, gate_cm, max_gate}}` (energies only while engineering mode is on; `raw`, `moving`, `still`, `gate` are null while the hold is off) |
| `PATCH /api/radar/settings` | `{seconds, margin, timeout_max, gap, readback, tries, still_seconds, leave_s, min_ratio, live_s, trig_n, trig_blip_s, trig_window_s, trig_log}`: the settings, clamped (`trig_n` 1-50, `trig_blip_s` 1-120, `trig_window_s` 1-10, `trig_log` 0-1, `gap` 0.5-10 s, `readback` 2-30 s, `tries` 1-5, `still_seconds` 10-300, `leave_s` 0-120, `min_ratio` 1-10, `live_s` 2-60) |
| `POST /api/radar/sessions/{sid}/propose` | `{margin}`: `{margin, move, still, checks, min_ratio}` (lists per gate; `checks` as in the check row) |
| `POST /api/radar/sessions/{sid}/check` | `{move, still}` as edited: `{checks: {move, still}, min_ratio}`; per gate `{ratio, warn, warns}` or null; `warns` lists all of `ceiling`, `deaf`, `thin` that hold, `warn` is the first or null; `ratio` is cut to 0.1 for display |
| `POST /api/radar/sessions/{sid}/apply` | `{move, still}`: the changed thresholds written in the background (`job` of the view); state checking; 400 for a threshold at the top of the scale (100) |
| `POST /api/radar/sessions/{sid}/sample` | `{seconds}`: measure again, or the empty room after the sitting phase (the first `leave_s` s are not read) |
| `DELETE /api/radar/sessions/{sid}` | Done or cancel: engineering mode off; `{ok, off}` |

| file | what |
|---|---|
| `__init__.py` | the roles, the proposal, the sessions and their broker connection, the routes above |
| `_hold.py` | keep presence while still: the filter, the releases, its routes |
| `ui.js`, `i18n.json` | the section of the device window, the zones, the calibration window (`HomePlugins.openWindow('radar.calibrate', id)`) |
| `requires` | `fwdesc` |

Setup: turn `radar` on in Settings -> Maintenance -> Plug-ins and update (it brings `fwdesc`). There is no Settings page.

## LD2420

A description with `radar_apply` is an LD2420 (fwgen 0.8): 16 gates of ~0.7 m, thresholds as raw energies (0-65535,
the ranges come from the description), `radar_min_gate` / `radar_max_gate` and `radar_timeout`. Its numbers only stage
a new config: every write of the zones ends with Apply (`radar_apply`), which writes them into the module. It has no
per-gate energies, so the house wizard does not run on it; the module calibrates itself instead
(`POST /api/radar/{id}/module-calibrate {seconds}`, 30-300 s, 60 by default; a job like a write, `DELETE
/api/radar/jobs/{id}` stops it): Calibrate mode for the empty room, then Apply keeps the thresholds it found and puts
the module back to Normal. Once per LD2420, when it is first seen online, its presence timeout (`radar_timeout`, 30 s from
the factory) is set to 10 s and applied, so a light goes off soon after the room empties; a value set later in Zones
stays (`plugin-data/radar/module-defaults.json` lists the done ones). The mode must say Calibrate within 6 s; a module firmware older than 1.5.4 stays in Simple
mode, the job says so and sets Normal (nothing is kept). Stopped or failed: Normal, nothing kept. The zones show the
module firmware (`radar_firmware`).

## Last triggers

On every raw presence OFF->ON of a device with a presence (hold on or off) the plug-in records where it came from: the gate
of the moving distance at that moment, or the first reading within `trig_window_s` s after it (a reading just before counts
too), and how long the ON lasted. A radar with no distance channel records the gate as unknown. The card has a folded
"Last triggers" list (the last `trig_n` ones: time, gate, cm, length) and the count of short ones (under `trig_blip_s` s)
per gate for the last 24 h; an ON still open shows "still on", one cut by a restart has no length and is not counted as short.
With `trig_log` on each ON writes one history event (`radar_trigger`: gate, `distance_cm`); no per-reading events. A gate is
distance / 70 cm (0-15) on an LD2420 and / 75 cm (0-8) otherwise. The ring is `plugin-state/radar/triggers.json`.
Nothing is sent to the device.
