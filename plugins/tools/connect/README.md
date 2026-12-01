# connect - one Add / bind window for every way a device joins

The header's Add button opens one window (owner) that starts every way at once and lists everything new in one live list, each row
tagged with its kind and bound in place:

| kind | found by | bound with |
|---|---|---|
| Zigbee | permit-join of the `zigbee` plug-in (opened with the window) | a name, `POST /api/zigbee/pair/add` |
| Thread | the joiner on the public code of the `thread` plug-in (opened with the window): a node that joined, then the ones it paired (`GET /api/thread/pair`) | by itself: the house pairs a Yash node that joined |
| Matter | a Matter setup code typed in the top box | `POST /api/connect/code` starts `matter`'s commissioning; its row follows `GET /api/matter/commission` |
| ESPHome | the core's MQTT discovery (online nodes with channels, not added yet) | a name and a tab, `POST /api/esphome/add` |
| yashGen | a secured `<name>-setup` network in the scan of the `provision` plug-in | the code on its label, `POST /api/pair/start` (`pair`) |
| yashGen, on the network | `GET /api/pair/unbound`: a kept description (`fwdesc`), online, not paired, no card | a name, `POST /api/pair/<node>/bind`: its card from the description |
| Lost its Wi-Fi | an open `<name>-setup` network in the same scan | Send Wi-Fi, `POST /api/esphome/ap/provision` (the closest relay) |
| Tablet | the `panels` invite (opened with the window), the launcher answers | the code on its screen and a panel name, `POST /api/panels/bind` |
| ESP screen | a new screen's announce (`panels`) | the code on its screen and a panel name, `POST /api/panels/bind_esp` |

Every row that binds a device asks its name, its tab (pre-picked from what it has: "looks like a switch") and its room (the
map's rooms, `Home.rooms()`; none is fine: it then shows under New); a Thread node the house paired and a commissioned Matter
device get the same row on the card that is there. After the bind the tab goes to the device (`PUT /api/devices/{id}/tab`),
it moves into the room (`Home.moveToRoom`, not for a device whose room the map sets) and its window opens (the Add window
closes with it). A yashGen setup network, a tablet and an ESP screen ask no tab or room: their card comes later or they are
panels.

A code typed in the top box is matched against every waiting tablet and ESP screen (`POST /api/connect/code`, house token: the
kind, id and model of each match, never a code); the row is filled and shown, Bind stays a human's press. A tablet that is bound
already and shows its code again (its pairing screen) is matched too: "This is X, bound already to panel P. Bind it again?" binds it
with `keep_key` (below), so a known tablet needs no invitation over the network. A yashGen code is its
setup network's key, which no list knows: with exactly one yashGen device in sight the code goes into its row. A Matter setup
code (`MT:...`, or the 11 or 21 digits; dashes and spaces are fine; the `matter` plug-in's `parse_code` decides) that no
tablet or screen shows starts its commissioning (`matter.start_commission`): the answer's `matter` is the job, a failed start
(no controller, one runs already) comes back as `state: failed` with its reason. Other codes work as before; the box takes 64
characters.

A yashGen node on the network with no card is typically a house board (fwgen "House board": plain ESPHome on the shared MQTT
account `esp`, no pairing component): ESPHome discovery skips it (it has a description) and pairing cannot reach it. Bind
makes its card from its description, `made_by: pair`, so a later pairing takes the card over; it stays on the shared account
(its own account needs a build with the pairing firmware) and the row says so.

`POST /api/connect/start` opens Zigbee pairing, the Thread joiner (`thread.pair_keep`: the public code `YASH4THREAD`) and the
tablet invite (a source that fails is named in `errors`, the others stay open), `POST /api/connect/stop` closes them
(`thread.pair_stop`); the window calls stop when it closes. A Thread pairing the Thread page opened with an EUI-64 or its
own code is left as it is (the public code would replace it on the router). Right after a home restart the routers are
not read yet: Thread says it waits for them (no error) and the next renewal opens it. The router's joiner entry runs out by itself
(3 minutes at most) after a stop; the house pairs nothing more, except a node that had joined already. Each window (its own id, required) holds the ways it
keeps open on a lease of 120 s, renewed by its start every 60 s: a dead tab lets go, a window back from a long sleep or whose renewal
failed keeps its hold, and a way opened on the Zigbee, Thread or Panels page is never closed by a window. The setup network scan repeats every 40 s (and on
"Look for networks again"), the lists (with the Thread pairing and a Matter commissioning) every 2 s, ESPHome discovery and the yashGen nodes with no card every 6 s. A plug-in that is off is skipped.

What no scan finds stays under "Other ways" in the same window: the `addMenu` rows without `scan: true` (an ESP screen's first
firmware over USB, pairing a yashGen device by its QR, the family phone, SwitchBot, Touchmouse). The Panels tab's "Connect an Android tablet"
opens this window too. Without this plug-in the Add button opens the Add menu (the same rows, one by one).

| file | what |
|---|---|
| `__init__.py` | `POST /api/connect/start`, `/stop`, `/code` (the house token) |
| `ui.js`, `i18n.json` | the Add / bind window |

Setup: turn `connect` on in Settings -> Maintenance -> Plug-ins and update; it uses the plug-ins of the kinds above that are on.
There is no Settings page.
