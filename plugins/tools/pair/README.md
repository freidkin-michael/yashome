# pair - pairing a fwgen device (the house side)

The house side of docs/pairing.md. A fwgen firmware carries no house secret; at pairing the house gives it its own MQTT account,
its Wi-Fi and its OTA password. This plug-in holds the accounts and the passwords:

- `make_account(node, reads)`: a broker account `dev-<node>` made at run time through the broker's dynamic security (no broker
  restart) that reads and writes `<node>/#` and reads only `home/clock/#` and `home/weather` when asked; nothing of `home/state/`
  or `home/cmd/`. The broker's file for its next start is written by `tools/mkpasswd.py --accounts-only` from
  `plugin-state/pair/mqtt_accounts.json` (0600).
- `prepare(node, house_id)`: that account and the device's own OTA password, kept in `plugin-state/pair/pairings.json` (0600): what
  the pair request carries.
- `revoke(node)`: tells the device to wipe its record (`<node>/yash/unpair`), then deletes its account, its file entries and the OTA
  password; removing the device in the house does it too (`core.DEVICE_REMOVED`). The shared MQTT user `esp` of nodes not paired
  this way is never touched.
- `GET /api/pair` lists the paired nodes (no secrets) and the ones marked as moved, `DELETE /api/pair/{node}` revokes one,
  `POST /api/pair/{node}/moved` revokes one and keeps its card (offline): Unpair in the device window (house token).
  A record keeps `via` (wifi | thread): the window says what the device does after (setup AP / blue blink).
- The pairing window: `POST /api/pair/window {open}` (house token) opens it for 10 minutes (again: from now) or closes it,
  `GET /api/pair/window` says if it is open. Only while it is open the house looks for devices and pairs; the Pair dialog opens it
  and closes it when it closes. A pairing already sent finishes.
- `POST /api/pair/find` (house token, window open): every relay of the provision plug-in (its relay nodes and the host relay) scans
  once, a few seconds off its network; the answer lists the Yash setup APs (secured, one MAC) with who hears each and how loud,
  whether that relay may pair (a relay node only with its own broker account), the MAC and whether it is an Espressif one,
  and whether the node is paired already. Nothing is paired by a find: each device needs Pair with its code.
- `POST /api/pair/start {ap, code, via, bssid}` (house token, window open): pairs the device behind its setup AP `<node>-setup` (the
  AP key is the pairing code): makes its account and OTA password and has a relay join the AP and POST the form to `/yash/pair`
  (the house Wi-Fi, the broker as nodes reach it, the account, the OTA password); a refused or unreachable request leaves no account.
  `via`: `server` (the host relay, `/run/yashome/provision.sock`; the default), a relay node by name, or `auto`: the ready relay
  nodes that heard the AP in the last find, loudest first (at most two), the host last. A relay node gets the request on its own
  topic `<node>/provision/pair` (only its own account reads it), without the Wi-Fi: it adds the network it runs on itself, so no
  Wi-Fi password travels over MQTT; it joins only the MAC the find saw. A device's own answer (yes or no) ends the round; a
  relay that is busy or does not report hands over to the next.
- `POST /api/pair/relays/<node>/account` (house token): the own broker account of a relay node (`kind: relay`, made once, the same
  answer later): `<node>/#` plus its recovery topics (`provision/seen/<node>`, `provision/<node>/result`; reads `provision/scan`,
  `provision/<node>/do`). Its firmware build takes it from the house ESPHome secrets (`relay_<node>_mqtt_user` / `_password`,
  `-` as `_`), then the node is flashed with it; until then the node cannot pair devices (find shows it as not ready).
  After the device is online and has described itself (fwdesc) its card is made from the description (`POST /api/pair/{node}/card` does
  it by hand): sensor, binary_sensor, text_sensor and switch entities, and a number with a `command_topic` as a setting (min, max,
  step, unit; folded under Advanced with category config), topics expanded with the node's prefix; a switch's own `command_topic`
  wins over `<state topic>/../command`, its `payload_on`/`payload_off` over ON/OFF. A light (ESPHome MQTT JSON) is one zone:
  `state_<z>` (switch), `brightness_<z>` (0-255) and `color_<z>` (`#rrggbb`) on its state topic with `json_key`, commands as
  JSON on its command topic; `color_modes` / `supported_color_modes` in the description drop what it cannot do (none named:
  RGB). A select is a `setting_enum` of its `options` (a `setting_text` when the description names none), a text a
  `setting_text`, a button a `press` (folded, asked first). A command topic the description leaves out is ESPHome's
  `<state topic>/../command`.
- A yashGen node on the network with no card (`GET /api/pair/unbound`, house token; `unbound()`): a kept description
  (`plugin-data/fwgen/devices/<node>.json`), online on `<node>/status`, not paired here, no device of the house answers to the
  name. Typically a house board (fwgen "House board": plain ESPHome on the shared account `esp`, no `yash_pairing` component,
  so the house cannot give it its own account over the network; that needs a build with the pairing firmware). ESPHome
  discovery skips it (fwdesc) and `make_card` wants a pairing, so only this list shows it (the Add / bind window, plug-in
  connect). `POST /api/pair/{node}/bind {name, category}` (`bind_unpaired`) checks the same again and makes its card from the
  description (`card_from_description`, `made_by: pair`): a later pairing takes that card over with its name, room and rules.
- Pair's own card (bound or paired; `id` and `esphome_node` = the node, `made_by: pair`) follows the node's description:
  `follow_description(node)` (fwdesc calls it after every kept description) rebuilds its channels and model when its
  `description_hash` (the build its channels come from) is not the kept one; name, room, category, rules and `via` stay.
- `paired(node)` for other plug-ins (`core.use("pair")`): the Thread Nodes tab knows a yashGen node by it.
- The house's name a paired device stores: `yashome` (or the one a request names).

A panel of the house pairs with `kind: "panel"`: account `dev-<name>` on `panel/<name>/#`, done when `panel/<name>/status` is online, no card (see `docs/pairing.md`).

A restart before the device first connects does not strand the record: the wait resumes at startup.

Unpair, removal and a move also empty the node's retained topics (`<node>/#`; a panel's `panel/<node>/#` without its layout).

A paired node is skipped by the Add ESPHome discovery; unpair also empties its `homeassistant/+/<node>/+/config`.

| file | what |
|---|---|
| `__init__.py` | the accounts, the passwords, the routes above |
| `ui.js`, `i18n.json` | Add -> Pair a device: opens the pairing window, Find devices through the relays, the setup network `<name>-setup` and its code (or the QR of its label, `YASHPAIR:1:<name>-setup:<code>`) |
| `setup/broker.json` | names `mqtt_accounts.json`, so `tools/mkpasswd.py` adds the paired devices' accounts to the broker's file |

Setup: turn `pair` on (it needs the `provision` plug-in's host relay, `sudo sh tools/host-sockets.sh`,
and `HOUSE_WIFI_SSID` / `HOUSE_WIFI_PASSWORD` in `.env`). Then the header's Add -> Pair a device.
There is no Settings page.

## One board, one card

A yashGen node name ends with its chip's MAC tail (`air-acba98`): that tail is the board. When a card is made for a
paired node (`make_card`), every other card of the same board moves into it (`one_card`): an older firmware's card made
by pairing (`thread-kitchen-acba98`) and the leftovers of a removed one (Settings -> All devices -> Forgotten). Its
name, room, rules, favourites and history follow (`migrate_device_key`); a live older card goes with its broker
account. A removed card's leftovers stay under Forgotten until Forget there: the same board paired again gets them back.
`POST /api/pair/twins` (`?dry=true`: only the list) merges the boards that already have more than one card into the
card paired last. Names without the tail (`radar-1`) are not matched.
