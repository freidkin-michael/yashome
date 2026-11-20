# zigbee - Zigbee through zigbee2mqtt

Zigbee for Yashome through [zigbee2mqtt](https://www.zigbee2mqtt.io/), with its container.

## What it does

- **Devices.** The coordinator's retained `zigbee2mqtt/bridge/devices` becomes devices of
  transport `z2m` through the core's `register_device` / `update_device` / `remove_device`. The
  zigbee2mqtt friendly name is the device id (spaces and any script are fine); channels come from
  the device's `exposes`: switches and dimmers per gang (`state_l2`, `brightness_l2`), read-only
  sensors, battery, the `action` of a remote. A device z2m could not identify is registered with a
  signal readout and `unsupported`, so it can be removed and paired again. EF00-only (Tuya
  datapoint) devices are never asked with `/get`.
- **State.** `zigbee2mqtt/<name>` frames into the core's cache; `.../availability` and
  `bridge/state` mark devices offline at once (zigbee2mqtt down = all of them); a button's
  `action` goes into the rule engine as gesture `<action>` of code `action`, once per press.
- **Actuation.** `zigbee2mqtt/<id>/set`; a rule targeting a Zigbee device sends what the device
  does itself (`TOGGLE`, a relative brightness step on the right gang); an EF00-only one takes the
  core's generic path.
- **Keeping in sync.** Every 30 s the controllable devices that did not report by themselves are
  asked (`/get`), with a 10 min backoff for one that does not answer; `POST /api/resync` asks all.
  A device back after an outage (or waiting since the start) that has not reported in 5 s is asked
  once (`core.STATE_ASK`, docs/device-state.md).
- **Leaving.** A device out of the list keeps its state for 10 min (a rejoin or a rename brings it back); then the
  plug-ins hear `DEVICE_REMOVED` once (an unpair from the dashboard: at once). A device back in a list drops its record.
  While the last list is empty or lacks more than half of the known devices (waiting records count), nobody is told.
  The waiting records are kept in `plugin-data/zigbee/gone.json`, so a restart does not lose them.
- **Dashboard.** "Add" -> Zigbee (with the `connect` plug-in: the Add / bind window opens it with everything else): permit_join for 254 s, the devices that join with their interview
  state, a room and a name for each, leftovers of failed pairings to remove. A room picked with no name typed names the
  device "<Room> <kind>" ("Hallway motion sensor", the kind in the house language); moved to another room later (the
  device window, the map, a renamed room), such an automatic name follows the room, a typed one never changes. A Zigbee device's modal has
  "Rename in zigbee2mqtt": the key itself changes, and the core moves every binding, favourite,
  room, automation and timer with it.
- **Settings -> Devices -> Zigbee.** Three tabs: Devices (every Zigbee device; a tap opens its
  window), Pairing (the same pairing window) and Gateway (the coordinator, its network, the
  connection; zigbee2mqtt's own page).

Routes (token needed): `POST /api/zigbee/pair/start|stop`, `GET /api/zigbee/pair/status`,
`POST /api/zigbee/pair/add`, `POST /api/zigbee/device/rename`, `POST /api/zigbee/device/remove`,
`GET /api/zigbee/gateway`, `GET /api/zigbee/gateway/key`, `POST /api/zigbee/gateway/check`, `POST /api/zigbee/ui`
(Settings -> Devices -> Zigbee -> Gateway: the
coordinator and its network from bridge/info, else configuration.yaml and the coordinator backup; the connection and adapter
are saved through the helper as Z2M_SERIAL / Z2M_ADAPTER and applied).

## Not answering and Open for pairing

A device that drops out of the network (after a power cut a plug may never rejoin by itself) is shown,
reported and can be let back in from the dashboard:

- **Detection.** Every `/get` the house sends opens an ask; no live frame within 30 s, or zigbee2mqtt's log line
  `Publish 'get'|'set' ... to '<name>' failed` (topic `zigbee2mqtt/bridge/logging`), counts one failure. After
  `fails` failures in a row (default 2) with zigbee2mqtt online the device is marked offline: `availability`
  offline, `online` false and `no_reply` true. The card and its window say "not answering since HH:MM"; panels,
  the map and favourites show it offline; a command gets 409 instead of going nowhere. A device that failed is asked
  again every 2 min. Any live frame, an `online` availability (not a retained one) or a `device_announce` (which asks
  it) brings it back. zigbee2mqtt's own `availability: offline` marks it the same way (the only way for a battery device).
- **Notice.** After `notify_min` (default 15) the owners get one notice (core.owner_notice, key `zigbee.<ieee>`) with
  the device, its room and what to do: hold the plug's button about 5 s until it blinks fast, then press Open for
  pairing; and one more when it answers again. While zigbee2mqtt itself is offline there is no notice per device, only
  one for the bridge (`zigbee.bridge`); devices count from its return. A short drop says nothing.
- **Open for pairing** in the device's window and in Settings -> Zigbee -> Not answering (`POST /api/zigbee/reach/pair`):
  joining opens for `window_s` (default 180 s) with a countdown and is closed after
  (`zigbee2mqtt/bridge/request/permit_join` `{"time": 180}`, then `{"time": 0}`). The device comes back with the same
  ieee and keeps its name, room, bindings and rules. A window opened by hand (Add Zigbee, or extended in zigbee2mqtt's
  page) is never shortened or closed.
- **Self-heal** (secondary, not proven to help: on 17.11 the plugs needed a hand on their button). A mains device
  (router) down `heal_min` (default 10) with zigbee2mqtt online makes the house open joining for `window_s` itself, at
  most once per `every_min` (default 30); never for a battery device; off with Self-heal. Every window is logged and
  listed on the page with the devices back, missing and any new one that joined.
- **Settings**: Settings -> Zigbee -> Not answering (`zigbee.reach` in plugin-data/zigbee/settings.json). The marks and
  the window are kept in plugin-state/zigbee/reach.json: a window open when home stops is closed at the next start.

**zigbee2mqtt availability** (a step for the owner, in the house's own configuration, not done by an update): turn it on in
config/zigbee2mqtt/configuration.yaml as the template does: `availability: {enabled: true, active: {timeout: 10},
passive: {timeout: 1500}}` (routers pinged every 10 min, battery devices offline after 25 h of silence), then restart
zigbee2mqtt (Settings -> Zigbee -> Gateway -> Save and restart Zigbee, or `docker compose restart zigbee2mqtt`). The house
reads it through `zigbee2mqtt/<name>/availability`; its own asks are still needed: availability may be off, a failed
command is caught at once.

## Setup

`make install` / `make update` of the core run `setup/`:

| key in `.env` | what |
|---|---|
| `Z2M_SERIAL` | the coordinator: a stick by its `/dev/serial/by-id/` path, or a network one as `tcp://host:port` (SMLIGHT SLZB, ZigStar); found or asked at install (USB, then mDNS); Settings may set a `tcp://` one or `none` (`[network-ok]`), a stick only on the host; empty or `none` = no zigbee2mqtt; `external` = it runs elsewhere on this broker |
| `Z2M_DEVICE` | set by `make update` from `Z2M_SERIAL`: the device passed into the container, `/dev/null` for a network coordinator |
| `Z2M_ADAPTER` | `ember` (Silicon Labs EFR32) or `zstack` (TI CC2652); at install from the stick's name or the radio type a network coordinator announces; empty keeps the one in `configuration.yaml` |
| `Z2M_AUTH_TOKEN` | the frontend login (generated); the dashboard fills it in, nobody types it |
| `MQTT_Z2M_USER`, `MQTT_Z2M_PASSWORD` | zigbee2mqtt's broker account (generated); role `zigbee2mqtt`, rights on `zigbee2mqtt/#` only |
| `Z2M_DATA_DIR` | zigbee2mqtt's data: `configuration.yaml`, `database.db`, the network. Set by `make update`: `./config/zigbee2mqtt` when a network is already there (an existing zigbee2mqtt network), else `./plugin-data/zigbee/zigbee2mqtt` |

- `setup/compose.yml`: the `zigbee2mqtt` service, profile `zigbee`; `setup/secrets.sh` switches
  that profile on exactly when `Z2M_SERIAL` names a coordinator and sets `Z2M_DEVICE`; `setup/update.sh` removes the
  container when it went off and restarts it when its secrets or its coordinator changed.
- `setup/secrets.py` writes `secret.yaml` into `Z2M_DATA_DIR`, on the first run
  `configuration.yaml` from `setup/configuration.example.yaml`, and on every run the `serial:` block in step with
  `Z2M_SERIAL`: `port: /dev/ttyUSB0` for a stick, `port: tcp://...` with `baudrate: 115200` and `rtscts: false` for a
  network coordinator; the rest of the file stays. Values are compared, not text, so zigbee2mqtt's own rewrite of
  the file is no change.
- `setup/discover.sh`: network coordinators announced over mDNS (`_slzb-06._tcp`, `_zigstar_gw._tcp`,
  `_tubeszb._tcp`, needs `avahi-browse`), as `tcp://IP:PORT ADAPTER`; `setup/install.sh` and `setup/detect.sh` use it.
- `setup/broker.json`: device accounts may read `zigbee2mqtt/#` but never publish into it, so a
  node cannot pair, remove or switch a Zigbee device; only the backend and zigbee2mqtt can.
- `setup/preflight.sh` (the stick, or that a network coordinator answers on its port), `setup/smoke.sh` (zigbee2mqtt reports
  online), `setup/summary.sh` (where the frontend is).
- zigbee2mqtt's own page publishes no port: Settings -> Devices -> Zigbee -> Gateway -> Open zigbee2mqtt. The dashboard hands it on at
  `/plugins/zigbee/ui/` (its `frontend.base_url`, set in `setup/compose.yml`) to whoever got a pass there (`POST /api/zigbee/ui`,
  the house token: a cookie for that path only, 12 hours) and fills in zigbee2mqtt's login itself.

### Moving the network to another coordinator

Same chip family only (EFR32 to EFR32, CC2652 to CC2652), the old one unplugged before the new one
starts: two coordinators with one network fight. Set `Z2M_SERIAL` (and `Z2M_ADAPTER` if needed),
`make update`: zigbee2mqtt finds a radio whose network differs from `configuration.yaml` and forms it
again from `coordinator_backup.json`. The `ember` adapter does not carry over the coordinator's
address (IEEE), and devices bound to it stop reporting: stop zigbee2mqtt, write the old address
(`ieeeAddr` of the Coordinator in `database.db`) with `universal-silabs-flasher --device
socket://<host>:<port> write-ieee --ieee <it>`, make the radio leave its network (bellows `leave`),
start zigbee2mqtt so it forms from the backup once more. A network coordinator needs a steady 5 V
supply: a weak one resets it the moment the radio starts sending.

Nothing of one house lives in this folder: the network, the device names and the secrets are in
`Z2M_DATA_DIR` and `.env`.

## Tests

`tests/plugins/test_zigbee.py`: exposes, sync, state and availability, bridge state, actuation and
rule shortcuts, the periodic /get, pairing, the key rename, the setup files (`mkpasswd.py` with
`broker.json`, `secret.yaml`), and a frozen check - `tests/plugins/zigbee_parity/`: a made-up
device list (`make_fixture.py`) fed with the same frames through the plug-in must give exactly the
devices, channels, states, fired rules and published topics recorded in `expected.json`.

## zigbee2mqtt that hangs

Its coordinator's fatal error can stop zigbee2mqtt (restart=false) while its container stays up, unhealthy (19.11:
80 minutes without Zigbee). Every minute the plug-in looks: its bridge offline, or its container unhealthy, for 3
minutes -> the helper restarts that one service (`POST /v1/containers/restart {service: zigbee2mqtt}`, the only service
it restarts, at most every 10 min; here at most every 15). The health page says "restarted by itself at HH:MM" for a
day. `ZIGBEE_AUTORESTART=0` in .env turns it off.

