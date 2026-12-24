# Security model

- **One bearer token.** `DASHBOARD_TOKEN` gates `/api` and `/ws`, sent as a header
  (`Authorization: Bearer`); only the WebSocket takes it as `?token=`, or as a subprotocol (docs/rest-api.md). A link of the form
  `http://<host>:8765/?token=<token>&tab=<tab>` signs a device in once: the page stores the token,
  removes it from the address bar at once, and the backend masks `token=` in its logs. Treat such
  a link like the token itself. Without a configured
  token every request is refused. Cross-site POSTs and WebSocket handshakes (an `Origin` that
  is not the dashboard's own host) are refused too, and the page carries a CSP that
  keeps scripts, requests and images on the dashboard's own origin (inline script is allowed,
  the page is built that way). The dashboard asks for it once and keeps it in the
  browser's local storage; Settings -> This screen -> Sign-in -> Log out forgets it.
- **Another browser (a one-time code).** Settings -> This screen -> Sign-in -> Another browser
  (`POST /api/signin/start`, house token) shows a 6-digit code. The new screen types it on its
  sign-in card (`POST /api/signin`, no token) and gets the house token. A code works once, for
  5 minutes, and 5 wrong tries burn it; a new code replaces the old one. Each wrong code and
  each sign-in is logged with the caller's address.
- **Authenticated broker with an ACL.** `allow_anonymous false`; accounts and roles through
  mosquitto's dynamic-security plug-in: `home` for the backend (all topics), one account per
  plug-in service that asks for it in its `setup/broker.json` with rights on its own topics only
  (the Zigbee plug-in: `z2m`, `zigbee2mqtt/#`), one account per ESP panel (`panel-<name>`, on its own
  `panel/<name>/#`; a plug-in may make such accounts at runtime), and optional device accounts (`MQTT_DEVICE_USERS`)
  that may do everything except publish to `home/state/#`, `home/clock/#`, to what a plug-in marks
  `device_readonly` (`zigbee2mqtt/#`) and to `MQTT_BACKEND_ONLY` - so a node cannot send what only
  the backend should (permit_join, a relay command). A new install has `MQTT_BACKEND_ONLY=home/cmd/#`:
  only the backend commands the house; `make update` adds the key empty to a `.env` that lacks it, and the owner sets it. Never give a node the backend account `home`: it
  may write everything, the state mirror included - nodes use a device account. `make
  secrets` writes `config/mosquitto/dynamic-security.json` from `.env`; rotate by editing `.env`
  and running `make update` (it restarts the broker). The broker reads that directory read-only. A change at run time
  (an account pair or panels make, switchbot's key-hiding rule) goes to the running broker over
  `$CONTROL/dynamic-security` and to the file the house's way: `tools/mkpasswd.py --accounts-only` after each account
  change, a plug-in's `setup/broker.json` for fixed rules. mosquitto's own save after such a change then logs
  "Error saving Dynamic security plugin config ... Read-only file system": expected, nothing is lost.
- **The helper holds the docker socket.** That is root on the host. It is a container of its own (not the
  backend), on a network it shares only with the backend, every call needs `HELPER_KEY`, and it does a
  fixed list of things (`helper/README.md`): write `PLUGINS` and the keys a plug-in's `setup/env.example`
  declares (never the core's own keys, nor a path or a device of the host), run `make update`, a fast-forward
  `git merge` after a backup, roll the code back, restore a backup, restart the stack. For the computers
  plug-in it logs in over ssh to the house's other computers with its deploy key, runs a fixed probe there
  and installs or removes a role (`helper/roles/`). The dashboard reaches it with the house token only (not
  a phone's, nor a panel's). It is always on, so treat the house token as root on the host: whoever holds it - or runs
  script in the dashboard, or is a plug-in (they run inside the backend) - can switch on a plug-in and
  run `make update`, or point a plug-in's account at a host
  of their own. Update pulls what the remote has, unsigned, with a deploy key of its own, never your
  `~/.ssh`. The host itself (and a plug-in on the host network) can reach the helper's container
  address: there `HELPER_KEY` is the only guard. Its jobs run in a one-shot container, so a job
  survives the helper being recreated.
- **No outbound connections from the core.** It talks only to your broker and your devices. Plug-ins
  that go out: `weather` (Open-Meteo for the forecast and the city search, the Israel Meteorological
  Service's public last-hour file, and ipwho.is once when no place is set yet), `voice` (the Silero
  speech models, downloaded once), `family` (Firebase, only when `FAMILY_FIREBASE_DB` is set) and
  `player` (the addresses you give it). Installing a role on a computer of the house fetches its
  software (Docker, Ollama).

## Do not expose the ports directly

`8765` (dashboard) and `1883` (broker) are published (zigbee2mqtt's page and the voice service's spoken files go through
`8765`) on all interfaces of the host so a fresh install just works
on the LAN; `BIND_ADDRESS` in `.env` (the LAN address) keeps them off the others. Do not forward them on the
router. For access from outside:

1. Put a reverse proxy with TLS in front of `8765` (nginx, Caddy, Traefik). The backend refuses
   changes whose `Origin` is not its own host, so the proxy must pass the original host on (or
   list the public address in `DASHBOARD_ORIGINS` in `.env`). Caddy does this by itself:

   ```
   home.example.org {
       reverse_proxy 127.0.0.1:8765
   }
   ```

   nginx needs the host and the WebSocket upgrade spelled out:

   ```
   location / {
       proxy_pass http://127.0.0.1:8765;
       proxy_set_header Host $http_host;      # with the port: the Origin check compares both
       proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;   # panels refuse to pair through a proxy
       proxy_http_version 1.1;
       proxy_set_header Upgrade $http_upgrade;
       proxy_set_header Connection "upgrade";
   }
   ```

2. Prefer a VPN (WireGuard) to a public hostname. If it must be public, add a second factor at
   the proxy (Authelia, Authentik); the proxy can inject the bearer token for authenticated
   sessions, so the in-page sign-in card never appears from outside.
3. Bind the dashboard, the broker and the zigbee2mqtt frontend to the LAN address once your
   nodes are known: `BIND_ADDRESS=192.0.2.10` in `.env`, then `make update` (a reverse proxy and
   local scripts then reach them at that address too).

## A family phone with full access

The family plug-in gives a phone either per-device rights (hidden / view / control) or full access.
Full access is "use the house, do not set it up": a phone reads everything the dashboard reads, but it
changes only the routes the core and the plug-ins mark `use_route` (`core.is_use_route`). Every other
change needs the house token, so a lost phone cannot rebuild the house.

A phone with full access **can**:
- see every device and control it (`/api/devices/{id}/control`, the live `/ws`);
- run, enable, delete and set rules, schedules and auto-off (`/api/rules/*`, `/api/bindings/*`, `/api/automation/*`);
- change its favourites;
- press an IR remote's button;
- play films on a player (search, play, pause, next, the recent list);
- ask the house in words (the text box, push-to-talk, the chat and its speech) and record voice samples; it cannot make the house's speakers talk (`/api/voice/say`).

It **cannot** (these need the house token, the dashboard's):
- pair, revoke or change phones, their rights, the family settings or the app build (`/api/family/*` admin);
- set a rule that rings a phone;
- add, remove, rename, merge or relink devices (Zigbee, ESPHome, generic MQTT, TVs, SwitchBot, NFC tags);
- edit rooms, the map, panel layouts, IR remotes and appliances, voice satellites and settings, wiring;
- open the panels' pairing window, bind, unbind or delete a panel, build or flash an ESP panel;
- computers and servers, the build server, provisioning an ESP over its setup AP;
- backups, the update helper, the sign-in codes for new devices, the health report, the ESP MQTT block.

A plug-in that adds a route a phone should use marks it: `@core.use_route` above `@core.app.post(...)`.

## A plug-in's page in the app

The Yash! app opens a plug-in's tab of the dashboard (docs/plugins.md, "A page in the app") in a WebView with the phone's own
key. The page can do what that key can do and no more: the house judges every request, and the list of pages is only a menu.

- The key is given to the loaded page and stays in its memory: not in an address, a cookie, the page's storage or a log. The live
  link carries it as a WebSocket subprotocol, which the house does not echo.
- The WebView loads the house's own origin only and follows no redirect of the page and its files. It has no file access, no mixed
  content, no debugging and no JavaScript interface of the app; an invalid certificate is refused. An https link of another
  site that is tapped opens in the phone's browser, without the key.
- The WebView's storage, cookies and cache are cleared when the page closes, before one opens, when the house refuses the key and
  when the phone is paired anew; after a crash at the next start of the app.
- `/?app=<id>` opened in a browser uses no stored key and offers no sign-in: it shows a sentence.

## Restricted mode (the public demo)

`YASHOME_RESTRICTED=1` in `.env` (`YASHOME_DEMO=1` is read too) turns on restricted mode. It is meant for
a public demo house, and a plug-in that runs the demo fills its tables (none ships in `plugins/`):

- A route answers only when `RESTRICTED_ALLOW` lists its method and route path; every other one is 403
  ("Not available here"). A new route stays closed until it is listed.
- A route is listed for `view` (anyone signed in to the demo) or `control` (the one guest in control
  now); a watcher calling a `control` route gets 403.
- A body over 64 KB is refused (413) before it is parsed; the plug-in's checks may refuse a body (400).
- One demo session holds at most 3 WebSockets.
- `GET /api/plugins` names no paths and no errors; the house speaks English only.
- The page sends a screen that is not signed in to `/try`, and Settings greys a page whose routes are not
  listed.

See docs/plugins.md (`core.RESTRICTED*`) for the hooks.

A phone with per-device rights reaches only the devices it may see, and controls only those marked control.

## What the token does not protect

Anyone on your Wi-Fi who can reach the broker with a valid account can switch devices; the
token protects the HTTP side. Keep the broker accounts as secret as the token.
