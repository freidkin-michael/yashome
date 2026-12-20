# fwdesc - what a firmware built by fwgen says of itself

The house side of docs/device-description.md. A device built by fwgen publishes, retained, `<node>/fwgen/description` (its
hardware description, JSON schema v1) and `<node>/fwgen/hash` on every connect. This plug-in:

- reads both (`core.NODE_SUBTOPICS["fwgen"]`): checks size, the `schema`, that `device.topic_prefix` is the topic's prefix and that
  no secret is inside (keys like password/token/key/ssid, values equal to the house's secrets), then keeps the device's copy in
  `plugin-data/fwgen/devices/<node>.json` with the last five replaced hashes;
- tells the device window which of three cases it is (`GET /api/devices/{id}/description`): a known hash, a new hash read from the
  device, or no hash topic at all (firmware not from Yash: no description);
- clears both retained topics and drops the copy when the device is removed (`core.DEVICE_REMOVED`);
- keeps BUILD RECORDS that the builder registers when it builds (`POST /api/fwgen/builds`, `GET /api/fwgen/builds/{hash}`): the house
  recomputes the hash (canonical JSON without `build.hash`/`build.date`, sha256, 12 hex) and refuses a record that does not match,
  holds secrets, or carries an SVG with a script or a reference. Who may call: the dashboard, or the builder with
  `FWGEN_BUILDER_TOKEN` (these two routes only).

A new hash never changes a card made by hand or by HA discovery: `changes` lists the channels the card lacks and the ones the
description lost. A card the pair plug-in made (bound from the description or paired) follows it: after every kept
description (a new hash, or the same one at a connect) `pair.follow_description(node)` rebuilds its channels and model when
the card was made from another build (its `description_hash`), its name, room, category and rules stay.

- other plug-ins ask through `core.use("fwdesc")`: `known(node)` (a description of the node is kept: a yashGen node; the
  Thread Nodes tab) and `description_of(device)` (its node and description with every `~/` topic expanded; the radar plug-in);
- a node with a description is skipped by the Add ESPHome discovery (`core.DISCOVERY_IGNORE`): its Home Assistant configs make no second card.
- removing the device also empties its `homeassistant/+/<node>/+/config`.

| file | what |
|---|---|
| `__init__.py` | the reading, the checks, the routes above |
| `ui.js`, `i18n.json` | the description section of the device window (the three cases, the build records) |
| `setup/env.example` | `FWGEN_BUILDER_TOKEN`; `ESPHOME_SECRETS`, the host path of your nodes' `secrets.yaml` |

Setup: turn `fwdesc` on in Settings -> Maintenance -> Plug-ins and update. Point `ESPHOME_SECRETS` at
the nodes' `secrets.yaml` (mounted read-only at `/run/esphome-secrets.yaml`) so a description that
holds one of its values is refused; without it the health page says so. There is no Settings page:
the description shows in each device's window.

## Rebuild bundles

Every Yash firmware carries what rebuilds and reflashes it (fwgen `docs/rebuild-bundle.md`): device.yaml, its YAML,
role and build in the open, its secrets sealed with the house key `rebuild_key`. When a node comes with a build whose
bundle is not kept, the house publishes `<node>/fwgen/rebuild/get` (at most once an hour per node: an older
firmware never answers) and keeps the answer `<node>/fwgen/rebuild` as it came in `plugin-data/fwgen/rebuild/<node>.json`
(the line, build, role, sealed or not, key id). Refused: another device's bundle, a house secret value in its open part,
too large. Opened with fwgen's `tools/rebuild.py open` and the house ESP secrets; `rebuild_of(node)` for other plug-ins.
Removing the device drops its bundle.
