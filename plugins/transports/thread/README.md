# thread - the house's Thread network

Thread for Yashome: the house's own network over one or more border routers (OpenThread OTBR), its nodes, pairing.
The nodes themselves (yashGen ESPHome nodes) are ordinary MQTT devices of the house: they reach the house's broker over
the border router's NAT64; this plug-in does the network around them. Requires `computers`.

## Border routers: a role of a computer

A border router is a computer of the house (plug-in computers) with the role **Thread border router**, installed from the
computer's card (Settings -> Devices -> Computers and servers): a radio is picked from the computer's `/dev/serial/by-id`
(the probe lists them; likely Thread radios first) and a baud rate (115200, 460800, 1000000; guessed from the name). The
house's own computer is a computer like any other: the role goes there over ssh too. Any number of routers; one network.

`helper/roles/thread-install.sh` (`sudo sh -s` there, its arguments checked by the helper):

- docker when missing; refused while another OTBR container runs there (it would fight for the radio and `wpan0`);
- the kernel modules `iptable_nat` and `iptable_filter` loaded and kept in `/etc/modules-load.d/yashome-thread.conf`
  (the OTBR's NAT44 uses iptables-legacy);
- `arp_ignore=1`, `arp_announce=2` set and kept in `/etc/sysctl.d/60-yashome-thread-arp.conf`: a second interface on
  the same LAN (Wi-Fi next to the cable) no longer answers ARP for the backbone's address, so NetworkManager sees no
  address conflict and keeps the backbone's routes (the role's remove deletes the file);
- its arguments: the radio and baud (the computer's card) and the router's settings (below); each is checked again here
  (the same rules as the plug-in's and the helper's), so no value can break the files it is written into; it refuses to
  run when the pinned image's `docker_entrypoint.sh` is not the one it was written for (its sha256 is in the script:
  "the image entrypoint changed; re-check entry.sh"), and when it cannot read it at all ("could not read the image (pull
  failed?)" with docker's own error);
- `/opt/yashome-thread/compose.yml`: `openthread/otbr` pinned by digest, container `yashome-otbr`, host network,
  privileged, `tmpfs: /run` (a restart hangs on a stale pid without it), `/dev:/dev`, `<data dir>:/var/lib/thread`,
  `FIREWALL=0` (its ip6tables-legacy firewall fails on nftables hosts), `DEBUG_LEVEL` = the log level, and
  `entry.sh` as the entrypoint;
- `/opt/yashome-thread/entry.sh`: the image's `docker_entrypoint.sh` step by step (each line names the one it copies),
  except that it gives the agent every option itself: the image's own entrypoint keeps only five and drops the rest.
  `OTBR_AGENT_OPTS` = `-I wpan0 -B <backbone> -d<log level> --rest-listen-address 127.0.0.1 --rest-listen-port <port>
  --data-path /var/lib/thread [--vendor-name <vendor> --model-name <model>]
  spinel+hdlc+uart:///dev/serial/by-id/<radio>?uart-baudrate=<baud>&tx-power=<dBm> trel://<trel>`; vendor and model only when the
  agent's `--help` (`OTBR_AGENT`, default `/usr/sbin/otbr-agent`) lists `--vendor-name`: the image's agent has its own built in (OpenThread, BorderRouter) and refuses
  the option (no `uart-flow-control`: the parameter
  turns flow control on; without the TREL URL TREL does nothing); the web page on `127.0.0.1:8089`; it also starts
  `routes.sh loop` beside the router. `entry.sh opts` writes only the two option files (`OTBR_ETC`: another /etc, for the tests);
- `/opt/yashome-thread/routes.sh`: each border router announces the shared Thread prefixes on the LAN in its RAs; the
  other one takes that route (the kernel, as the OTBR sets `accept_ra_rt_info_max_plen=64` at every start; NetworkManager
  always, metric 105, again within seconds when deleted) over its own `wpan0` route (256), and the two routers loop the
  packets: NAT64 answers never reach a node. routes.sh sets the sysctl back to 0 and pins every `wpan0` prefix that also
  has an RA route on the backbone to `wpan0` at metric 10 (the pin goes with `wpan0`). Every 10 s, and in `ctl.sh status`;
  it prints and logs only what it changed (`ROUTES_CONF`: another sysctl folder than `/proc/sys/net/ipv6/conf`, for the tests);
- `/opt/yashome-thread/ctl.sh` (root only): `status` (routes fixed, running, radio, state, leader weight, TX power, NAT64,
  TREL peers, the SRP hosts this router serves: `srp=<host> <address>`, the settings it was installed with: `installed_<key>=`),
  `restart`, `leaderweight <n>`, `txpower <dBm>` and `nat64 on|off` (each answers the value it then has), `joiner`
  (`<eui64|*> <PSKd>` on its stdin). `radio` is told even when the router is not running. It holds no setting of its own:
  the plug-in gives them. The helper runs it (`POST /v1/hosts/thread`) and nothing else there.

`helper/roles/thread-remove.sh` takes the container, the folder and the module list away (a data folder of its own,
`data_path`, stays).

### A new firmware on the radio: `tools/rcp-uf2-flash.sh`

`sudo sh tools/rcp-uf2-flash.sh <image.uf2> [radio by-id name]` on the router's computer (the docker router), for a nice!nano
RCP whose firmware has the 1200-baud touch (ot-rcp USB guard, 07.11; an older one needs one double-tap of reset by hand). It
stops the router, sets the radio's port to 1200 baud (the radio goes into its UF2 bootloader), checks the drive's
`INFO_UF2.TXT` (an nRF52840 UF2 bootloader), copies the image, waits for the radio and starts the router again, also when a
step failed or it was stopped (TERM, INT: exit 130). While it runs, `$OTBR_DIR/flashing` tells the house to leave that
router alone (`ctl.sh status` `flashing=1`, for 10 min at most): no restart, no kick of its hub, no count of a gone radio;
the row says "flashing its radio". No marker written, no flash (exit 2). Exit 0 flashed and back, 1 bad use, 2 no radio /
no drive / not a UF2 bootloader / no marker, 3 the copy did not take, 4 not back in time.
Its environment, each with a default for the docker router: `OTBR_DIR` (`/opt/yashome-thread`, where `entry.sh` names the
radio and `flashing` goes), `BYID` (`/dev/serial/by-id`), `BYLABEL` (`/dev/disk/by-label`) and `UF2_LABEL` (`NICENANO`, the
bootloader drive's label), `DRIVE_S` (30, seconds for the drive to come), `BACK_S` (60, for the radio to come back),
`TMPDIR` (`/tmp`, where it mounts the drive). Tests set them to stubs.

### A TX power the radio refuses at the start

A radio that refuses the tx-power of its URL kills the agent at its start (OpenThread's SuccessOrDie in radio.cpp, in the
host journal: `journalctl -t otbr-agent`). `ctl.sh status` reads that line since the container started and says
`txpower_refused=<dBm>`; the plug-in then asks `ctl.sh txfall` instead of a restart (a restart would die the same way), at
most once per restart gap: `entry.sh txfall` in the container writes the dBm to `TXFALL_FILE` (`/run/yashome-tx-fallback`,
a tmpfs), writes the options without the tx-power and starts the agent again. `ctl.sh status` then says
`txpower_fallback=<dBm>`, the house stops asking for that TX power and Health warns "the radio refused TX power N dBm at its
start: it runs at its own". Each start of the container clears the file and tries the tx-power again. A failed txfall is
that check's error, with no restart in the same check.

### A native border router (no docker: LibreELEC)

Where the probe sees the pinned native build (`/storage/otbr/bin/otbr-agent`, `thread_native=1`), the role install runs
the native branch of `thread-install.sh` (argument `native=1`): no docker, no firewall of its own, no NAT64 (the build has
none; the docker routers translate for the nodes). It checks the sha256 of `/storage/otbr/bin/otbr-agent` and `ot-ctl`
against the pinned build (`AGENT_SHA`, `OTCTL_SHA`; another one is refused: "binaries missing/changed") and writes, from
the same checked settings (its data dir below `/storage/otbr/`, default `/storage/otbr/data`):
- `/storage/otbr/otbr.service`, copied to `/storage/.config/system.d/` and enabled: `ExecStartPre` sets `accept_ra=2` on
  the backbone, then `all/forwarding=1`; `ExecStart` gives every agent option explicitly (`-I wpan0 -B -d --data-path
  --rest-listen-address 127.0.0.1 --rest-listen-port --vendor-name --model-name`, the radio with its `tx-power`, `trel://`); `Restart=always`
- `/storage/otbr/installed.env`: the settings it was installed with, its radio and baud, and the kernel (`uname -r`)
- `/storage/otbr/ctl.sh` (root): the same commands and status keys as the docker one, plus `native=1` and `kernel=`;
  `nat64` is always `off` (`nat64 on` is refused), `installed_names` always `own`; `running` is `systemctl is-active otbr`, `agent` `pidof otbr-agent`, `restart` `systemctl restart otbr`, `unforward`
  does nothing. Its `ot-ctl` calls end after 10 s (`OT_LIMIT`; there is no `timeout(1)`: a poll every 0.1 s, no sleeper left behind).
The build: `otbr-agent` + `ot-ctl` of the same ot-br-posix commit as the docker image, cross-built for aarch64 without
D-Bus, web, NAT64 or a compiled-in path; it is copied to `/storage/otbr/bin` by hand before the first install.

**The REST has no auth: it never leaves the router's loopback.** The house reaches router N through the helper's ssh tunnel
`thread<N>` (`helper:8180+N` -> that computer's `127.0.0.1:<its installed REST port>`, slots 1-8, kept in the settings).

## Each router's settings

`routers` in the settings section, by computer id; a setting not given has its default (the defaults are not stored):

| setting | default | what |
|---|---|---|
| `backbone` | `""` | the LAN interface (`""`: the one of the default route when it is installed) |
| `trel` | `""` | the TREL interface (`""`: the backbone) |
| `data_path` | `""` | the router's settings folder on that computer (`""`: `/opt/yashome-thread/data`): below `/opt/yashome-thread/` or `/storage/otbr/` (never those two themselves), or `/var/lib/yashome-thread[-<x>]`, no `..`; the installer refuses one whose real path (a link) leads out. A new one starts empty and rejoins from the dataset |
| `vendor`, `model` | `OpenThread`, `BorderRouter` | 1-24 of `A-Z a-z 0-9 . _ : + -` (OTBR's longest is 24); fixed on a router whose agent has them built in (below) |
| `rest_port` | 8081 | its REST port on its loopback, 1024-65535, not 8089 (its web page) |
| `debug` | 5 | the agent's log level 0-7 (5: notice and worse) |
| `txpower` | 20 | empty: the radio's own, nothing is asked of it (the way out for a radio that refuses `tx-power` at its start: save it empty and install again); else dBm, -40 to 30 (20: radios at their most: an EFR32 RCP caps a higher ask at 20, a far one falls back to 5; an nRF52840 RCP keeps the number and sends at its own top, +8) |
| `nat64` | true | NAT64 on that router (a native router: false and fixed, `router_settings(id)["fixed"]` says why) |
| `leader_weight` | none | 0-255; none: 255 for the main router, 64 for the others |

The first seven go to `thread-install.sh` (`install_args`), so a change takes effect when the role is installed again:
when the files its container reads (`compose.yml`, `entry.sh`, `routes.sh`, `rsyslog.conf`) are not the ones it was last
made from (their sum in `made-from`, written after a good `up`, so a failed one is tried again; no such file: not known),
the install makes the container anew (`--force-recreate`; a running one keeps its old agent options), else it stays as it runs.
`entry.sh` keeps what it was installed with (`INSTALLED_*`, also its radio and baud), `ctl.sh status` tells it
(`installed_<key>=`; vendor and model as the agent has them, `ot-ctl vendor name` / `vendor model`), and the plug-in keeps it per router (`router_settings(id)["installed"]`, in `GET /api/thread` as each
router's `settings`); the helper's tunnel goes to the installed REST port (8081 until a
status told one), never to a wanted one not installed yet. "installed" is kept in memory only: after a restart of the
house the first tunnel sync uses 8081 until the router's first status, so a router on another port is not reached for one check.
`leader_weight`, `txpower` and `nat64` are applied at run time: `ot-ctl` keeps none of them over a restart, so the plug-in
compares each with what `ctl.sh status` told and puts it right (`ctl.sh leaderweight`, `txpower`, `nat64`) at the check
after a change and after every start. A radio that answers another number than the one asked (it caps lower) is
asked once, and again when its status changes; a call that failed or told no value (an agent still starting, a `ctl.sh`
from before these commands) is an error of that check and is tried again at the next one. `install_args` also gives `txpower` to the installer, for the radio URL
(`tx-power=<dBm>`, `otbr-agent --help` of both builds lists it), so a started radio is at its power at once, not at 0
dBm until the first status; a value changed after the install is put right by the first check after each start (no reinstall needed).
NAT64 is on by the image's own start; off is `ot-ctl nat64 disable` (the translator and its prefix). A status with no
`nat64` value (an agent that does not tell) leaves it alone.
A bad stored value is dropped (its default); `PATCH
/api/thread` with `routers` refuses one (400), and null sets a setting back to its default. A computer taken off the list
(computers: Remove) takes its router settings with it.

Some settings a router cannot change; `router_settings(id)["fixed"]` is `{setting: why}` and the setting then has the value
the router really has: `nat64` on a native router, and `vendor` and `model` on a docker router whose agent has them built in.
`entry.sh` gives the names only to an agent whose `--help` lists `--vendor-name`, so `ctl.sh status` reads the options that
run got (`/etc/default/otbr-agent` in the container) and tells `installed_names=own` (it got them) or `image` (none: fixed by
the image), or nothing when it cannot read them; a failed status keeps the last one known, like every `installed` value.

Settings -> Devices -> Thread -> Network: each border router's card has a pen that opens its settings, every one of the
ten with what it was installed with ("installed: ...", "installed: not known yet" before its first status) or, for
`txpower`, `nat64` and `leader_weight`, "applied at the next check". A fixed setting is read-only and shows why instead. A
wanted value of the first seven that is not the installed one is marked "needs reinstall" (an empty one is the
installer's default, a fixed one can never be installed: neither is marked), and Reinstall is highlighted; a changed data folder warns that the router starts empty and joins the network again (nothing is moved).
Save sends the changed ones (`PATCH /api/thread {routers: {<id>: {...}}}`; an emptied number is null, its default); a
refusal shows its reason under that field. Reinstall first saves the edits on the screen the same way (a refused one
stops it: nothing is installed), then runs the computers role install (`POST
/api/computers/<id>/roles/thread {action: install, radio, baud}`) on the radio and baud it runs on (not known yet: without
them, and the computers plug-in picks the radio as on its card).

## The network is the house's

- The active dataset is kept in `plugin-state/thread/dataset.hex` (0600). It is never logged, never in an answer or a
  health row; the page shows only the name, channel and extended PAN id.
- The **main** router (Settings -> Devices -> Thread -> Network; default: the first computer with the role) takes the
  network: the house keeps the dataset the main router already has; with none there, the main router forms one (the name
  and channel of the settings, default `Yashome`, 15; the rest random) and the house keeps it.
- Every other router with no dataset gets the house's (`PUT /node/dataset/active`, then `enable`). A router on another
  network (another extended PAN id or key) is a red health row and is never overwritten: remove the role and install it again.
- **Leader weight**: the router's `leader_weight`; by default the main router 255, the others 64, checked every 5 minutes and at once when the router's state
  (REST) is not the one `ctl.sh status` saw last (`ot-ctl` does not keep it over a restart).
  This replaces a cron script on the router's host.

## Health (Settings -> Overview)

One row per router: its REST answers, its radio (RCP) answers (`/node/coprocessor/version`), it is in the house's network,
and with more than one router it sees another over the LAN (TREL peers > 0); a native router whose kernel is not the one
it was installed on (its system updated) is a warning to check it. One row "Thread leader": who leads. Any router or device may lead,
so it warns only when the main router is outside the network, or a border router is in another partition than the main one
2 checks in a row (one such check is a merge, or a router that just started and formed alone).
A router whose agent does not answer while its container runs, whose radio is there but does not answer, or that left the
network, is restarted (`docker compose restart` through ctl.sh) after 2 checks in a row (a check a minute), at most once in 3
minutes; a dead agent with its radio there at the first check. The restart and its cause stay on its row for 30 minutes.

A radio that is not on the computer at all (`radio=no` in `ctl.sh status` and no answer from the RCP) is no reason for a
restart, which cannot bring it back: the row says "no radio (RCP)", the house does not restart and reads the status at
every check. When `radio=yes` comes back a router that is not well (its agent exited with the radio) is restarted at
that check, and one that is well is left alone. A native router's systemd unit keeps trying by itself (`Restart=always`).

A radio behind a hub that sits behind a hub (a dock: `radio-usb` 3-2.3.1) gets that hub's port power-cycled (`ctl.sh kick`,
5 s off, up to 60 s for the radio) after 2 minutes gone, at most 3 times 5 minutes apart; on a root port or a first hub
nothing is cycled (`kick=none`: that port carries the whole dock and the house's network adapter). A radio that is there
but silent (`ctl.sh status` `rcp_hung=1`: its agent died of `RadioSpinelNoResponse`, or of `spinel_driver` at its start,
read in the host journal since the container started) gets the restart first; still silent at the next check, its hub is
cycled all the same (`ctl.sh kick hung`; still there after the 5 s off: `kick=none`). No restart while a kick runs; after
`kick=back` the router is restarted at once, the 3-minute gap does not hold it.

**The radio not answering is told.** A router whose radio does not answer for the house (gone from the computer, the RCP
silent, or the router no leader or router: the REST's state, else `ot-ctl state` in `ctl.sh status` while its agent runs, so
a tunnel down is no outage; never while it is flashed) for `alert_min` minutes (default 3, 1-60; Settings -> Devices ->
Thread -> Network, "Radio alert after, min"; `PATCH /api/thread {alert_min}`) gets one notice on the administrators' phones
(`core.owner_notice`, key `thread.<id>.radio`: "Thread radio not answering on <name> for N min: replug the nice!nano. The
house restarts the border router when it is back") and one more when it is well again; none in between. The count
(`unwell_since`, `radio_told`) survives a home restart (`radio.json`). The watchdog's `radios` check shows it (Health, the
family app's problems list) from that notice on and tells nothing itself.

**A backbone without a LAN route is told.** `ctl.sh status` prints `forward=no_lan` when docker's `DOCKER-USER` chain is
there but the backbone has no LAN route (its two MQTT forward rules need that LAN, so nothing goes through and the nodes
on this router cannot reach the broker). The owners get one notice (key `thread.<id>.lan`: "Thread border router <name>:
its LAN interface has no route, ...") and one more when the route is back.

## Nodes

Every 5 minutes the main router is asked for its device collection (`updateDeviceCollectionTask`, a task list of its
own: with a network diagnostic of the router itself in the same list it fails), a check later for the diagnostics (child
table, router neighbours) of every other router (one task runs at a time, so each next one gets a longer timeout). The list
(Settings -> Devices -> Thread -> Nodes) shows each node's role, its parent (a child), its links (a router: each neighbour's
RSSI and link quality 0-3; the main router's from its neighbours' tables) and its best link. Names: the device collection's
host name, else the SRP host of its OMR address on ANY router (`ctl.sh status`: a node registers with one SRP server,
often not the main router's), else the computer name of a border router. A node is the house device of that name (an
ESPHome node's id, `esphome_node` or topic prefix such as `home/thread-node-a`, `-` or `_`), or the one picked by hand
(kept by EUI-64 or extended address; `POST /api/thread/node`, no control in the UI). A node with no house device gets "Add to the house": its ESPHome
device by the host name (`POST /api/esphome/add`, the name asked), then it is matched again; a node with one shows that
device's name and opens its card. A yashGen node (`yash` in the view: fwdesc keeps its description or pair paired it) is never
in the ESPHome discovery: pair makes its card, so its button is "Open its card", which reads the list again and opens the card,
or says the node is still pairing (the tab reads the list every 5 s for 2 minutes until the card is there). Every
`GET /api/thread` matches the nodes again, so a card made after the last read shows at once; where a Thread section gives its role and links. A house device that is a Thread
router gets a "T" mark on the home map (`window.MapMarks`, `GET /api/thread/marks`).

The last list is kept in `plugin-state/thread/nodes.json`. After a restart of the house it stands in, stale, until the first
fresh read: the home map gets its bare routers from it (`core.MAP_THINGS`, no online state), the Nodes page shows it with a
line saying so. The first check (20 s after the start) reads the list. A main router that restarted, with the house or
alone, holds only itself until its first device collection: such a list replaces a longer one, kept or fresh, only a whole
collection time later, and the collection is asked as soon as the house sees it.

## Pairing

Add -> Thread (or Settings -> Devices -> Thread -> Pairing; owner only), one button: hold the device's button 5 s (it
blinks blue), press Let it in. The commissioner on the main router lets in for 3 minutes any device with the public joiner
code of the Yash firmware (`PUBLIC_PSKD`, yashGen builds it in; like Zigbee's well-known key it is no secret: only an open
pairing lets a device in). TREL makes the routers one network: a device near another router joins too.

Then the house pairs it itself (`_auto_pair`, until 2 minutes after the window): every SRP host of the routers and every
node's OMR address (a node that forgot its network has a new SRP key; its old name stays held by the old one) first
gets an empty request; a Yash node waiting for the house answers 400 with its name, a silent one is asked again in
8 s; a name that is not online and not a device the house has (its own kept card does not count) gets the pair request, through `ctl.sh pair <IPv6>` on the main
router (the form on stdin) to the node's `/yash/pair` (plug-in pair: `pair_with`, `thread_form`; no code, no Wi-Fi: the
request comes from inside the Thread network). The probes of a round go out at once (6 at a time): an old lease's dead address no longer holds a new node back by its whole timeout; the main router's device list is read fresh each round, so a node the SRP server refuses (paired again: a new SRP key, its old name held by the old one) is found by its OMR address within seconds. While the house pairs a node that joined, the pairing says so. A node paired again shows once in the node list: of two entries under one name, the one the router renewed last. The node keeps its own broker account and OTA password, reboots onto the
broker, and the pair plug-in makes its card from its description. A node that never answers (an older or a foreign
firmware) gets no account. The pairing's status lists the nodes paired.

The Add / bind window (plug-in connect) opens the same pairing while it is open: `pair_keep()` opens it on the public code,
or adds the public joiner again on the router and runs it 3 minutes from now (the same pairing: its auto pairing and its
paired list go on, a node that joined counts as known); `pair_stop()` closes it in the house (state `closed`; the auto
pairing still finishes a node that had joined). The router's joiner entry then runs out by itself within 3 minutes: ctl.sh
has no command to take it back. A pairing opened with an EUI-64 or its own code is left as it is by both. `pairing_open()`
says whether one is open; the window never closes one it did not open. Right after a start, before the first check has
read the routers (about 20 s and the check), `pair_keep()` answers state `waiting` instead of an error (the window says it
waits for the border routers) and the window's next renewal opens the pairing; a main router that does not answer after
a check keeps its error.

Another Thread device (`POST /api/thread/pair` with `pskd`, no control in the UI: such devices are rare, Matter ones
use their own code): its PSKd from the label and its EUI-64 when known. With an EUI-64: the REST task
`addThreadDeviceTask`, followed to joined / timeout / failed; without: `ctl.sh joiner` with `*`, and "joined" when a new
node shows in the device collection. A PSKd is not kept, logged or answered; it reaches ctl.sh on its stdin. Matter devices
join the network this way but get no card (no Matter controller yet).

Routes (house token): `GET|PATCH /api/thread` (`main`, `name`, `channel`, `alert_min`, `routers`), `GET /api/thread/marks`, `POST /api/thread/node`
(`node`, `device`), `POST|GET /api/thread/pair`.

| file | what |
|---|---|
| `__init__.py` | the routers' checks and settings (`install_args`), the dataset, leader weight, restarts, nodes, pairing, health rows, routes, `role_active` |
| `ui.js`, `i18n.json` | Settings -> Devices -> Thread (Network with each router's settings, Nodes, Pairing), Add -> Thread, the map mark |
| `requires` | `computers` |
| `setup/settings.example.json` | the settings section `thread` |
| `../../../helper/roles/thread-install.sh`, `thread-remove.sh` | the role on a computer |

## Limits

- The OTBR web page (127.0.0.1:8089) is not proxied; reach it with an ssh tunnel by hand.
- One radio per computer (one OTBR container); a radio on a network (Ethernet) bridge is not a role option yet.
- A node list entry needs the device collection of OTBR REST 0.3 or newer (the pinned image has it).
