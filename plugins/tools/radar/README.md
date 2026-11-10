# radar - zones and calibration of a yashGen presence radar (LD2410)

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

**Keep presence while still** (off by default; on the card of any generic-MQTT device with a presence: a bool sensor
coded `presence`, or one whose topic ends in `presence/state`). An LD2410 says OFF when someone sits
or lies still long enough. With the option on, once the presence goes ON it stays ON while the radar reports any target
(its moving or still target, or its own presence); the radar's OFF is not passed on. The hold is released when:
- someone moved at the exit gates (Advanced: from - to, 0-8, by default the farthest moving gate) and then the room was
  empty (no moving and no still target) for 20 s (3-600); moving at another gate after that cancels the exit;
- the longest hold passed (2 h, 5 min - 12 h);
- the radar reported no target at all for 10 min (1-60 min): a stuck radar;
- the radar was offline for that same time (its availability topic, or no state for long: the core's liveness):
  its last still=ON does not keep the hold, and the presence becomes OFF ("radar offline");
- the option is turned off (the hold ends at once).
The card says "Held since hh:mm" or "Released at hh:mm: <why>". The hold is applied where the core takes in a
generic-MQTT report (`core.VALUE_FILTERS`), so the status cache, the rules and bindings (a light bound to the presence), the history
and the dashboard all see the held value, with no edit of a rule. The radar's own value stays visible as the channel
`presence_raw`, beside `radar_moving`, `radar_still` and `radar_moving_distance` (cm; gate = distance / 75 cm): a part
of the device (`radar-hold`) the plug-in adds while the option is on. Their topics default to ESPHome's ld2410 names
beside the presence (`<x>_moving`, `<x>_still`, `sensor/<x>_moving_distance`) and can be set in Advanced. The settings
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
| `POST /api/radar/{id}/calibrate` | `{seconds}`: engineering mode on, measuring; the session (409 when one runs for the device) |
| `GET /api/radar/sessions/{sid}` | `{state: sampling / sampled / checking, seconds, elapsed, gates, live, peak, old, now, presence, job}` (`now`: the thresholds as last read back; `job`: the last Apply, as in the jobs row); each read keeps it alive |
| `GET /api/radar/{id}/hold` | keep presence while still: `{config (exit_from, exit_to, empty_s, max_s, silent_s, the three topics, on), limits, state (held, since, released {why: exit / max / silent / offline / off, at}, raw, moving, still, gate)}` |
| `PATCH /api/radar/{id}/hold` | `{on, exit_from, exit_to, empty_s, max_s, silent_s, moving_topic, still_topic, distance_topic}`: clamped; off releases at once; as GET |
| `PATCH /api/radar/settings` | `{seconds, margin, timeout_max, gap, readback, tries}`: the settings, clamped (`gap` 0.5-10 s, `readback` 2-30 s, `tries` 1-5) |
| `POST /api/radar/sessions/{sid}/propose` | `{margin}`: `{margin, move, still}` (lists per gate) |
| `POST /api/radar/sessions/{sid}/apply` | `{move, still}`: the changed thresholds written in the background (`job` of the view); state checking |
| `POST /api/radar/sessions/{sid}/sample` | `{seconds}`: measure again |
| `DELETE /api/radar/sessions/{sid}` | Done or cancel: engineering mode off; `{ok, off}` |

| file | what |
|---|---|
| `__init__.py` | the roles, the proposal, the sessions and their broker connection, the routes above |
| `_hold.py` | keep presence while still: the filter, the releases, its routes |
| `ui.js`, `i18n.json` | the section of the device window, the zones, the calibration window (`HomePlugins.openWindow('radar.calibrate', id)`) |
| `requires` | `fwdesc` |

Setup: turn `radar` on in Settings -> Maintenance -> Plug-ins and update (it brings `fwdesc`). There is no Settings page.
