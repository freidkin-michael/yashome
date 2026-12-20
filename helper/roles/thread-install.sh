#!/bin/sh
# What the helper runs on a computer (sudo sh -s < this, its arguments set at the top) to make it a Thread border router of
# the house (plug-in thread): docker when missing, the OpenThread border router (OTBR, image pinned by digest) in
# /opt/yashome-thread, or natively (no docker: LibreELEC) in /storage/otbr. Every setting is an argument (the router's settings in the plug-in): radio, baud, backbone, TREL,
# data dir, vendor, model (where the agent takes them), REST port, log level, TX power. The REST and web page stay on the loopback:
# the house reaches the REST through the helper's ssh tunnel. The network (dataset) is the house's: given after the start.
set -eu
RADIO="${1:?the radio: a name in /dev/serial/by-id}"
BAUD="${2:?the baud rate of the radio}"
BB="${3:-}"                  # backbone interface ("" = the interface of the default route)
TREL="${4:-}"                # TREL interface ("" = the backbone)
DATA="${5:-}"                # the router's settings dir on this computer ("" = /opt/yashome-thread/data)
VENDOR="${6:-OpenThread}"
MODEL="${7:-BorderRouter}"
RESTPORT="${8:-8081}"
DEBUG="${9:-5}"
NATIVE="${10:-}"             # 1: a native router (the probe saw the pinned build in /storage/otbr/bin), no docker
TXPOWER="${11:-}"            # dBm the radio starts at (the radio URL; "" = the radio's own until the house sets it)
IMAGE="openthread/otbr@sha256:4a64c957909b708041e3afb6f7663837476907d0fee80e0ec964f4eb5db8f186"
# sha256 of that image's /app/etc/docker/test/docker_entrypoint.sh: entry.sh below mirrors it step by step
IMAGE_ENTRY_SHA=40329c4ae07428ed20b1a70c9758868120104c8d9d27989379f8a6cfc72cf033
DIR=/opt/yashome-thread
NAME=yashome-otbr
fail() { echo "thread: $*" >&2; exit 1; }
get() {      # get <url> [timeout]: curl, or python3 where there is no curl
    if command -v curl >/dev/null 2>&1; then curl -fsS -m "${2:-60}" "$1"
    else python3 -c 'import sys, urllib.request; sys.stdout.buffer.write(urllib.request.urlopen(sys.argv[1], timeout=float(sys.argv[2])).read())' "$1" "${2:-60}"; fi
}
# the same checks as the plug-in's: every value ends up in a compose file and a script line
ok() { printf '%s' "$2" | grep -Eq "$1"; }
case "$RADIO" in */*|.*) fail "not a name in /dev/serial/by-id: $RADIO" ;; esac
ok '^[A-Za-z0-9][A-Za-z0-9._:+@-]{0,200}$' "$RADIO" || fail "radio: not valid"
ok '^(115200|230400|460800|921600|1000000)$' "$BAUD" || fail "baud: not valid"
[ -z "$BB" ] || ok '^[A-Za-z0-9_.-]{1,15}$' "$BB" || fail "backbone: not an interface name"
[ -z "$TREL" ] || ok '^[A-Za-z0-9_.-]{1,15}$' "$TREL" || fail "TREL: not an interface name"
# realpath -m (GNU) or a plain one (busybox has no -m): a path that is not there yet stays as written
rp() { if realpath -m / >/dev/null 2>&1; then realpath -m "$1"; else realpath "$1" 2>/dev/null || printf '%s\n' "$1"; fi; }
# the data dir is bind-mounted into a privileged container and made here as root: below one of these, never one itself
# (the same rule as plug-in thread PATH_RE and helper THREAD_DATA_BASES): bases of our own only
inbase() {
    case "$1" in /opt/yashome-thread/?*|/var/lib/yashome-thread|/var/lib/yashome-thread/?*|/var/lib/yashome-thread-?*|/storage/otbr/?*) return 0 ;; esac
    return 1
}
DATA_RE='^(/opt/yashome-thread/[A-Za-z0-9_.-]+|/var/lib/yashome-thread(-[A-Za-z0-9_.-]+)?|/storage/otbr/[A-Za-z0-9_.-]+)(/[A-Za-z0-9_.-]+)*/?$'
[ -z "$DATA" ] || { [ ${#DATA} -le 200 ] && ok "$DATA_RE" "$DATA" && ! ok '(^|/)[.]{1,2}(/|$)' "$DATA" && inbase "$(rp "$DATA")"; } ||
    fail "data dir: a folder below /opt/yashome-thread/ or /storage/otbr/, or /var/lib/yashome-thread[-<x>]"
ok '^[A-Za-z0-9._:+-]{1,24}$' "$VENDOR" || fail "vendor: 1-24 of A-Z a-z 0-9 . _ : + -"
ok '^[A-Za-z0-9._:+-]{1,24}$' "$MODEL" || fail "model: 1-24 of A-Z a-z 0-9 . _ : + -"
if ! ok '^[0-9]{4,5}$' "$RESTPORT" || [ "$RESTPORT" -lt 1024 ] || [ "$RESTPORT" -gt 65535 ] || [ "$RESTPORT" = 8089 ]; then
    fail "REST port: 1024-65535, not 8089 (its web page)"
fi
ok '^[0-7]$' "$DEBUG" || fail "log level: 0-7"
case "$NATIVE" in ''|1) ;; *) fail "native: empty or 1" ;; esac
[ -z "$TXPOWER" ] || { ok '^-?[0-9]{1,2}$' "$TXPOWER" && [ "$TXPOWER" -ge -40 ] && [ "$TXPOWER" -le 30 ]; } || fail "TX power: -40 to 30 dBm"
TXQ=
[ -z "$TXPOWER" ] || TXQ="&tx-power=$TXPOWER"
[ -e "/dev/serial/by-id/$RADIO" ] || fail "no /dev/serial/by-id/$RADIO here: is the radio plugged in?"
[ -n "$BB" ] || BB=$(ip route 2>/dev/null | awk '/^default/{print $5; exit}')
[ -n "$BB" ] || fail "no default route: TREL and the backbone need the LAN interface"
[ -n "$TREL" ] || TREL=$BB
if [ "$NATIVE" = 1 ]; then
# ---- a native router (no docker, e.g. LibreELEC): the pinned build in /storage/otbr/bin, its own systemd unit ----
# The same settings as the docker one, every one an explicit flag of the agent; its data below /storage/otbr. ctl.sh
# there answers the house like the docker one does. The build: README of plug-in thread (native border router).
N=/storage/otbr
UNITS=/storage/.config/system.d
AGENT_SHA=32d59406a84d2e83f827b0e3220ef599be45d7e440af09b8804b07e47f4c7e15
OTCTL_SHA=2d252f6b568e4d4aaa5f47b3a066016495ca5f69804b25942bae58c14ca9e5a5
[ -d /storage ] && [ -w /storage ] || fail "native: no writable /storage here"
[ -n "$DATA" ] || DATA=$N/data
case "$DATA" in "$N"/?*) ;; *) fail "data dir: a native router keeps it below $N/" ;; esac
shaof() { sha256sum "$1" 2>/dev/null | awk '{print $1}'; }
[ "$(shaof "$N/bin/otbr-agent")" = "$AGENT_SHA" ] && [ "$(shaof "$N/bin/ot-ctl")" = "$OTCTL_SHA" ] ||
    fail "binaries missing/changed in $N/bin (otbr-agent, ot-ctl): copy the pinned build there (README of plug-in thread)"
umask 077
mkdir -p "$N" "$DATA" "$UNITS"
inbase "$(realpath "$DATA")" || fail "data dir: $DATA leads out of its base (a link?)"
URL="spinel+hdlc+uart:///dev/serial/by-id/$RADIO?uart-baudrate=$BAUD$TXQ"
cat > "$N/otbr.service" <<EOF
# Thread border router of the house (plug-in thread), native: written by helper/roles/thread-install.sh.
[Unit]
Description=OpenThread border router of the house (native)
After=network-online.target
Wants=network-online.target

[Service]
# accept_ra=2 BEFORE forwarding=1: a router keeps its SLAAC address (as the docker routers do)
ExecStartPre=/bin/sh -c 'echo 2 > /proc/sys/net/ipv6/conf/$BB/accept_ra && echo 1 > /proc/sys/net/ipv6/conf/all/forwarding'
ExecStart=$N/bin/otbr-agent -I wpan0 -B $BB -d $DEBUG --data-path $DATA --rest-listen-address 127.0.0.1 --rest-listen-port $RESTPORT --vendor-name $VENDOR --model-name $MODEL $URL trel://$TREL
# a radio unplugged or not there yet: try again, never give up
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
cat > "$N/installed.env" <<EOF
INSTALLED_BACKBONE=$BB
INSTALLED_TREL=$TREL
INSTALLED_DATA=$DATA
INSTALLED_VENDOR=$VENDOR
INSTALLED_MODEL=$MODEL
INSTALLED_RESTPORT=$RESTPORT
INSTALLED_DEBUG=$DEBUG
INSTALLED_KERNEL=$(uname -r)
INSTALLED_RADIO=$RADIO
INSTALLED_BAUD=$BAUD
EOF
cat > "$N/ctl.sh" <<'EOF'
#!/bin/sh
# ctl.sh status | restart | leaderweight <0-255> | txpower <dBm> | nat64 on|off | joiner | pair <IPv6> | unforward: the
# native router's answers to the house, the same as the docker one's (helper/roles/thread-install.sh); no docker, no
# firewall of its own, no NAT64.
set -u
N=/storage/otbr
cd "$N" || exit 1
LIMIT=${OT_LIMIT:-10}
# ot-ctl with a limit of LIMIT s (no timeout(1) here): polled every 0.1 s, so no sleeper outlives it
ot() {
    f=$(mktemp) || return 0
    "$N/bin/ot-ctl" "$@" > "$f" 2>/dev/null & p=$!
    i=0
    while kill -0 "$p" 2>/dev/null; do
        [ "$i" -ge $((LIMIT * 10)) ] && { kill "$p" 2>/dev/null; break; }
        sleep 0.1; i=$((i + 1))
    done
    wait "$p" 2>/dev/null
    tr -d '\r' < "$f"; rm -f "$f"
}
case "${1:-}" in
status)
    echo "routes_fixed=0"
    echo "native=1"
    r=$(systemctl is-active otbr 2>/dev/null)
    echo "running=$( [ "$r" = active ] && echo true || echo false)"
    rad=$(sed -n 's/^INSTALLED_RADIO=//p' installed.env)     # told while it is down too: without its radio the agent keeps failing
    echo "radio=$( [ -n "$rad" ] && [ -e "/dev/serial/by-id/$rad" ] && echo yes || echo no)"
    [ "$r" = active ] || exit 0
    echo "agent=$(pidof otbr-agent >/dev/null 2>&1 && echo up || echo down)"
    echo "state=$(ot state | head -1)"
    echo "leaderweight=$(ot leaderweight | head -1)"
    echo "txpower=$(ot txpower | head -1 | cut -d' ' -f1)"
    echo "nat64=off"
    echo "trel_peers=$(ot trel peers | grep -c '^| *[0-9]')"
    echo "kernel=$(uname -r)"
    awk -F= '/^INSTALLED_[A-Z]+=/ && $1 !~ /^INSTALLED_(VENDOR|MODEL)$/ {k = tolower(substr($1, 11)); sub(/^[^=]*=/, ""); print "installed_" k "=" $0}' installed.env
    echo "installed_vendor=$(ot vendor name | head -1)"         # as the agent has them (Settings shows the truth)
    echo "installed_model=$(ot vendor model | head -1)"
    echo "installed_names=own"                                  # its unit gives them to the agent
    ot srp server host | awk '/^[^ ]/ {h = $1; sub(/[.].*/, "", h)} /deleted: true/ {h = ""}
        /addresses:/ && h != "" {gsub(/[][,]/, " "); for (i = 2; i <= NF; i++) print "srp=" h " " $i}' ;;
restart)
    systemctl restart otbr && echo restarted ;;
pair)
    echo "${2:-}" | grep -Eq '^[0-9a-f:]{2,39}$' || { echo "an IPv6 address" >&2; exit 1; }
    python3 -c 'import sys, json, urllib.request, urllib.error
r = urllib.request.Request("http://[" + sys.argv[1] + "]/yash/pair", data=sys.stdin.buffer.read(4096),
                           headers={"Content-Type": "application/x-www-form-urlencoded"})
try:
    x = urllib.request.urlopen(r, timeout=25)
    c, b = x.status, x.read(600)
except urllib.error.HTTPError as e:
    c, b = e.code, e.read(600)
except Exception as e:
    c, b = 0, json.dumps({"ok": False, "error": str(e)[:120]}).encode()
print("pair_status=%d" % c)
print("pair_reply=" + b.decode("utf-8", "replace").replace("\n", " "))' "$2" ;;
unforward|routes|forward)
    exit 0 ;;
kick)
    echo "kick=none" ;;
txfall)
    echo "txfall=none" ;;
leaderweight)
    case "${2:-}" in ''|*[!0-9]*) echo "a number 0-255" >&2; exit 1 ;; esac
    [ "$2" -le 255 ] || { echo "a number 0-255" >&2; exit 1; }
    ot leaderweight "$2" | head -1 ;;
txpower)
    echo "${2:-}" | grep -Eq '^-?[0-9]{1,2}$' && [ "$2" -ge -40 ] && [ "$2" -le 30 ] || { echo "a number -40 to 30" >&2; exit 1; }
    was=$(ot txpower | head -1 | cut -d' ' -f1)
    ot txpower "$2" >/dev/null
    tx=$(ot txpower | head -1 | cut -d' ' -f1)
    [ "$tx" = "$was" ] || echo "tx power $was -> $tx dBm" | logger -t yashome-thread
    echo "txpower=$tx" ;;
nat64)
    [ "${2:-}" = off ] || { echo "this build has no NAT64" >&2; exit 1; }
    echo "nat64=off" ;;
joiner)
    read -r eui pskd || exit 1
    echo "$eui" | grep -Eq '^([0-9a-f]{16}|[*])$' || { echo "eui: 16 hex digits or *" >&2; exit 1; }
    echo "$pskd" | grep -Eq '^[0-9A-HJ-NPR-Y]{6,32}$' || { echo "not a PSKd" >&2; exit 1; }
    ot commissioner start >/dev/null
    for _ in 1 2 3 4 5 6 7 8 9 10; do ot commissioner state | grep -q '^active' && break; sleep 1; done
    ot commissioner joiner add "$eui" "$pskd" 180 | grep -q '^Done' && echo "joiner added" ;;
*)
    echo "status | restart | kick | txfall | leaderweight <n> | txpower <dBm> | nat64 on|off | joiner | pair <IPv6> | unforward" >&2; exit 1 ;;
esac
EOF
chmod 700 "$N/ctl.sh"
chmod 644 "$N/otbr.service"
cp "$N/otbr.service" "$UNITS/otbr.service"
systemctl daemon-reload
systemctl enable otbr.service
systemctl restart otbr.service || fail "not running: systemctl status otbr; journalctl -u otbr"
for _ in $(seq 1 30); do
    get "http://127.0.0.1:$RESTPORT/node/state" 3 >/dev/null 2>&1 && { "$N/ctl.sh" status >/dev/null || true; echo "the border router is up on $BB (radio $RADIO, native): the house gives it the network"; exit 0; }
    sleep 2
done
fail "it started but its REST does not answer on 127.0.0.1:$RESTPORT (the radio? journalctl -u otbr)"
fi
[ -n "$DATA" ] || DATA=$DIR/data
IF=$BB
if ! command -v docker >/dev/null 2>&1; then
    echo "installing docker (get.docker.com)"
    get https://get.docker.com > /tmp/get-docker.sh || fail "docker could not be downloaded"   # a file: a failed download never looks like success
    sh /tmp/get-docker.sh
fi
docker compose version >/dev/null 2>&1 || fail "docker compose is missing"
[ -S /run/systemd/journal/dev-log ] || fail "no systemd journal socket (/run/systemd/journal/dev-log) here"
# entry.sh copies the image's entrypoint: a changed one (another IMAGE) is read again before it runs
# pull only when the image is absent (docker run would print pull lines before the sha; a reinstall works offline)
docker image inspect "$IMAGE" >/dev/null 2>&1 || {
    pulled=$(docker pull -q "$IMAGE" 2>&1) || fail "the image could not be pulled: $(printf '%s' "$pulled" | tail -3)"
}
out=$(docker run --rm --entrypoint sha256sum "$IMAGE" /app/etc/docker/test/docker_entrypoint.sh 2>&1) || true
sha=$(printf '%s\n' "$out" | awk '$1 ~ /^[0-9a-f]{64}$/ {print $1; exit}')
[ -n "$sha" ] || fail "could not read the image (pull failed?): $(printf '%s' "$out" | tail -3)"
[ "$sha" = "$IMAGE_ENTRY_SHA" ] || fail "the image entrypoint changed; re-check entry.sh (helper/roles/thread-install.sh)"
# another OTBR on this computer holds the radio and the wpan0 interface: two would fight
other=$(docker ps --format '{{.Names}} {{.Image}}' | awk -v me="$NAME" '$1 != me && $1 != me "-routes" && $2 ~ /otbr/ {print $1}' | head -1)
[ -z "$other" ] || fail "another border router runs here (container $other): stop it first (README of plug-in thread: migration)"
# NAT44 of the OTBR uses iptables-legacy: these modules are not loaded on every host
for m in iptable_nat iptable_filter; do modprobe "$m" 2>/dev/null || echo "thread: could not load $m (NAT44 may not work)"; done
printf 'iptable_nat\niptable_filter\n' > /etc/modules-load.d/yashome-thread.conf
# Wi-Fi of this computer on the same LAN as its cable answered ARP for the cable's address: NetworkManager saw a conflict,
# dropped the cable's routes and the nodes' MQTT died in forward (15.12). Each interface answers only for its own address.
printf 'net.ipv4.conf.all.arp_ignore = 1\nnet.ipv4.conf.all.arp_announce = 2\n' > /etc/sysctl.d/60-yashome-thread-arp.conf
sysctl -q -p /etc/sysctl.d/60-yashome-thread-arp.conf >/dev/null 2>&1 || echo "thread: could not set the ARP sysctls"
umask 077
mkdir -p "$DIR" "$DATA"
inbase "$(realpath "$DATA")" || fail "data dir: $DATA leads out of its base (a link?)"
cd "$DIR"
touch syslog
echo "# yashome: no inputs, the router logs to the host journal (compose.yml)" > rsyslog.conf
cat > compose.yml <<EOF
# Thread border router of the house (plug-in thread, role "Thread border router"): written by helper/roles/thread-install.sh.
# Host network (it owns wpan0 and NAT64); its own ip6tables firewall is off (FIREWALL=0: it fails on nftables hosts).
services:
  otbr:
    image: $IMAGE
    container_name: $NAME
    restart: unless-stopped
    network_mode: host
    privileged: true
    tmpfs: [/run]
    labels:
      com.centurylinklabs.watchtower.enable: "false"
    volumes:
      - /dev:/dev
      # /dev is the host's: the image's rsyslogd would replace the host's /dev/log with its own socket. Without inputs
      # (rsyslog.conf) it leaves it alone, the host's link reaches the journal socket mounted below and the router logs
      # to the host journal (journalctl -t otbr-agent); the entrypoint waits for /var/log/syslog: an empty file
      - ./rsyslog.conf:/etc/rsyslog.conf:ro
      - /run/systemd/journal/dev-log:/run/systemd/journal/dev-log
      - ./syslog:/var/log/syslog
      - $DATA:/var/lib/thread
      - ./routes.sh:/routes.sh:ro
      - ./entry.sh:/entry.sh:ro
    environment:
      DEBUG_LEVEL: "$DEBUG"
      FIREWALL: "0"
      HTTP_HOST: 127.0.0.1
      HTTP_PORT: "8089"
      REST_HOST: 127.0.0.1
    # our entrypoint (entry.sh): the image's one drops every agent option but five
    entrypoint: ["/bin/bash", "/entry.sh"]
EOF
cat > entry.sh <<EOF
#!/bin/bash
# The container's entrypoint (written by helper/roles/thread-install.sh): the image's docker_entrypoint.sh, its steps
# in its order, with the agent's options from the house. "entry.sh opts" writes the two option files only (tests).
# INSTALLED_*: what it was installed with (ctl.sh status tells them as installed_<key>=...).
INSTALLED_BACKBONE=$BB
INSTALLED_TREL=$TREL
INSTALLED_DATA=$DATA
INSTALLED_VENDOR=$VENDOR
INSTALLED_MODEL=$MODEL
INSTALLED_RESTPORT=$RESTPORT
INSTALLED_DEBUG=$DEBUG
INSTALLED_RADIO=$RADIO
INSTALLED_BAUD=$BAUD
ETC="\${OTBR_ETC:-/etc}"
TXQ_USE="$TXQ"                 # the radio URL's tx-power; txfall empties it when the radio refused it at the agent's start
export LD_LIBRARY_PATH=/usr/local/lib:\$LD_LIBRARY_PATH      # original line 30
opts() {
    sed -i "s/\$INFRA_IF_NAME/$BB/" "\$ETC/sysctl.d/60-otbr-accept-ra.conf"      # original line 94
    # original line 96, every option given; vendor and model only where the agent takes them: the image's agent has
    # its own built in and refuses --vendor-name (ctl.sh status reads the ones it really has)
    NAMES=
    "\${OTBR_AGENT:-/usr/sbin/otbr-agent}" --help 2>&1 | grep -q -- --vendor-name && NAMES=" --vendor-name $VENDOR --model-name $MODEL"
    echo "OTBR_AGENT_OPTS=\"-I wpan0 -B $BB -d$DEBUG --rest-listen-address 127.0.0.1 --rest-listen-port $RESTPORT --data-path /var/lib/thread\$NAMES spinel+hdlc+uart:///dev/serial/by-id/$RADIO?uart-baudrate=$BAUD\$TXQ_USE trel://$TREL\"" > "\$ETC/default/otbr-agent"
    echo "OTBR_WEB_OPTS=\"-I wpan0 -d$DEBUG -a 127.0.0.1 -p 8089\"" > "\$ETC/default/otbr-web"     # original line 97
}
# A radio that refuses the tx-power of its URL kills the agent at its start (OpenThread's SuccessOrDie in radio.cpp). The
# agent logs to the host journal, so the host sees it (ctl.sh status: txpower_refused) and the house asks for
# "entry.sh txfall" (ctl.sh txfall): the agent starts again without the tx-power, the file says so (ctl.sh status:
# txpower_fallback=<dBm>). fresh() clears it at every start of the container (also a tmpfs there), so each start tries
# the tx-power again.
TXFALL_FILE="\${TXFALL_FILE:-/run/yashome-tx-fallback}"
fresh() { rm -f "\$TXFALL_FILE"; opts; }
txfall() {
    [ -n "\$TXQ_USE" ] || { echo "no tx-power asked" >&2; return 1; }
    echo "\${TXQ_USE#&tx-power=}" > "\$TXFALL_FILE"
    TXQ_USE=
    opts
    service otbr-agent restart >/dev/null 2>&1 || service otbr-agent start
}
if [ "\${1:-}" = opts ]; then opts; exit 0; fi
if [ "\${1:-}" = txfall ]; then txfall; exit \$?; fi
shutdown() { echo "Shutting down"; /app/script/server shutdown; exit 0; }      # original lines 68-73
trap shutdown TERM INT                                                         # original line 75
sh /routes.sh loop &                  # the routes guard beside the router (routes.sh)
fresh                                 # the options; no tx-power fallback of an earlier start (txfall)
/app/script/server                                                             # original line 99
while [[ ! -f /var/log/syslog ]]; do sleep 1; done                             # original lines 101-103
tail -f /var/log/syslog &                                                      # original lines 105-106
wait \$!
EOF
printf '#!/bin/sh\nBB=%s\n' "$IF" > routes.sh
cat >> routes.sh <<'EOF'
# routes.sh [loop]: each border router announces the shared Thread prefixes on the LAN; the other takes that RA route
# (kernel: OTBR sets accept_ra_rt_info_max_plen=64; NetworkManager: always, metric 105) over its own wpan0 (256) and the
# two loop the packets (NAT64 answers never reach a node). Sets the sysctl back to 0 and pins every wpan0 prefix that also
# has an RA route at metric PIN (gone with wpan0); deleting the RA route is no cure, NetworkManager adds it again in
# seconds. Prints only what it changed. loop: every 10 s (beside the router, in its container).
set -u
CONF="${ROUTES_CONF:-/proc/sys/net/ipv6/conf}"
PIN=10
fix() {
    f="$CONF/$BB/accept_ra_rt_info_max_plen"
    if [ -w "$f" ] && [ "$(cat "$f")" != 0 ]; then echo 0 > "$f" && echo "routes: $BB accept_ra_rt_info_max_plen -> 0"; fi
    own=$(ip -6 route show dev wpan0 2>/dev/null) || return 0
    ip -6 route show dev "$BB" proto ra | awk '$2 == "via" && $1 != "default" {print $1}' | sort -u | while read -r p; do
        echo "$own" | awk -v p="$p" '$1 == p {n++} END {exit !n}' || continue
        echo "$own" | awk -v p="$p" -v m="$PIN" '$1 == p {for (i = 2; i < NF; i++) if ($i == "metric" && $(i + 1) == m) n++} END {exit !n}' && continue
        ip -6 route add "$p" dev wpan0 proto static metric "$PIN" && echo "routes: $p pinned to wpan0 (an RA route to it via $BB)"
    done
}
if [ "${1:-}" = loop ]; then
    while :; do fix; sleep 10; done
fi
fix
EOF
cat > ctl.sh <<'EOF'
#!/bin/sh
# ctl.sh status | restart | leaderweight <0-255> | txpower <dBm> | nat64 on|off | joiner | pair <IPv6>: what the house may do here (the helper runs it with sudo, nothing
# else). status: runs routes.sh and forward, then key=value lines (routes_fixed, running, radio, state, leaderweight, txpower,
# nat64, trel_peers, srp=<host> <address> per SRP host this router serves), no dataset, no key. joiner: "<eui64|*> <PSKd>" on stdin (never on the
# helper's command line): the commissioner lets that device in for 180 s. leaderweight, txpower and nat64 are the house's settings: ot-ctl keeps none of them over a restart.
set -u
cd /opt/yashome-thread || exit 1
ot() { timeout 10 docker exec yashome-otbr ot-ctl "$@" 2>/dev/null | tr -d '\r'; }
# nat64=on (running or waiting for its turn), off, or empty when the agent does not tell
nat() {
    n=$(ot nat64 state | sed -n 's/^Translator: *//p' | head -1)
    case "$n" in '') echo "nat64=" ;; Disabled) echo "nat64=off" ;; *) echo "nat64=on" ;; esac
}
# Docker sets FORWARD to DROP: the nodes' NAT64 packets to the MQTT broker on the LAN die on this router. forward lets
# only that through (TCP 1883 from wpan0 into the LAN of the backbone) and the answers back; prints what it added.
# No chain DOCKER-USER: no docker rule, nothing to do. unforward takes the two rules away (the role's remove).
# A backbone with no LAN route (an address conflict made NetworkManager drop it) lets nothing through: forward says so.
fwd_rules() {
    bb=$(sed -n 's/^BB=//p' routes.sh)
    lan=$(ip -4 route show dev "$bb" scope link 2>/dev/null | awk 'NR == 1 {print $1}')
    command -v iptables >/dev/null 2>&1 && iptables -S DOCKER-USER >/dev/null 2>&1 || return 1
    [ -n "$lan" ] || { nolan=1; return 1; }
}
forward() {
    nolan=
    fwd_rules || { [ -z "$nolan" ] || echo "forward: no LAN route on $bb, the nodes' MQTT is not let through"; return 0; }
    iptables -C DOCKER-USER -i wpan0 -o "$bb" -d "$lan" -p tcp --dport 1883 -j ACCEPT 2>/dev/null ||
        { iptables -I DOCKER-USER -i wpan0 -o "$bb" -d "$lan" -p tcp --dport 1883 -j ACCEPT && echo "forward: MQTT from wpan0 to $lan let through"; }
    iptables -C DOCKER-USER -i "$bb" -o wpan0 -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT 2>/dev/null ||
        { iptables -I DOCKER-USER -i "$bb" -o wpan0 -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT && echo "forward: answers to wpan0 let through"; }
}
# The radio's USB place (3-2.3.1: bus 3, port 2, hub port 3, port 1), kept in radio-usb while it is there: kick needs it
# when it is gone. A nice!nano RCP hangs after a warm reboot of this computer (descriptor read error -110, 07.11) until
# its power goes: the kernel's power cycle of its own port does not cut it behind a dock hub, a power cycle of that hub's
# port does (it re-enumerates the hub and what is on it).
usb_place() {
    [ -n "$1" ] && [ -e "/dev/serial/by-id/$1" ] || return 0
    t=$(basename "$(readlink -f "/dev/serial/by-id/$1")")
    u=$(basename "$(dirname "$(readlink -f "/sys/class/tty/$t/device")")")
    echo "$u" | grep -Eq '^[0-9]+-[0-9]+([.][0-9]+)*$' || return 0
    [ "$u" = "$(cat radio-usb 2>/dev/null)" ] || echo "$u" > radio-usb
}
# kick: the radio is gone and sits behind a hub that is itself behind a hub (radio-usb 3-2.3.1: hub 3-2.3 on hub 3-2):
# that hub's port on its parent hub is off 5 s, then on; waits up to 60 s for the radio (07.11: 19 s).
# A hub straight on a root port (3-2, 1-4) is never cycled: its root port carries the whole dock, and its SuperSpeed twin
# the house's network adapter (the Dell's ethusb0 on 2-2.4); so a radio on a root port or on a first hub: kick=none.
# kick hung: the radio is there but silent (status said rcp_hung=1: 11.12 the nano on the WD19S hung after 16 min, a
# restart found it still silent): its hub is cycled all the same; still there after 5 s off, the cycle does not reach it.
# kick=present | none (nothing safe to cycle) | back | gone
kick() {
    rad=$1
    hung=$2
    [ -z "$hung" ] && [ -e "/dev/serial/by-id/$rad" ] && { echo "kick=present"; return 0; }
    u=$(cat radio-usb 2>/dev/null)
    echo "$u" | grep -Eq '^[0-9]+-[0-9]+([.][0-9]+){2,}$' || { echo "kick=none"; return 0; }   # no hub behind a hub
    hub=${u%.*}
    up=${hub%.*}
    f=/sys/bus/usb/devices/$up:1.0/$up-port${hub##*.}/disable
    [ -w "$f" ] || { echo "kick=none"; return 0; }
    w=gone; [ -n "$hung" ] && w=silent
    echo "radio $rad $w: hub $hub off for 5 s" | logger -t yashome-thread
    echo 1 > "$f"; sleep 5
    if [ -n "$hung" ] && [ -e "/dev/serial/by-id/$rad" ]; then
        echo 0 > "$f"; echo "kick=none"; return 0
    fi
    echo 0 > "$f"
    for _ in $(seq 1 60); do
        [ -e "/dev/serial/by-id/$rad" ] && { echo "kick=back"; echo "radio $rad back after the hub $hub power cycle" | logger -t yashome-thread; return 0; }
        sleep 1
    done
    echo "kick=gone"
}
case "${1:-}" in
status)
    fixed=$(sh ./routes.sh; forward)
    [ -z "$fixed" ] || echo "$fixed" | logger -t yashome-thread
    printf '%s\n' "$fixed" | grep -q '^forward: no LAN route' && echo "forward=no_lan"
    echo "routes_fixed=$(printf '%s' "$fixed" | grep -c '^routes:')"
    r=$(docker inspect -f '{{.State.Running}}' yashome-otbr 2>/dev/null || echo false)
    echo "running=$r"
    rad=$(sed -n 's|.*/dev/serial/by-id/\([^?]*\)?.*|\1|p' entry.sh | head -1)
    echo "radio=$( [ -n "$rad" ] && [ -e "/dev/serial/by-id/$rad" ] && echo yes || echo no)"
    usb_place "$rad"
    # tools/rcp-uf2-flash.sh at work (it writes flashing, its trap removes it): the house leaves the router alone; 10 min at most
    # (an mtime from the future counts only up to a minute ahead: a wrong clock never holds the router for good)
    m=$(stat -c %Y flashing 2>/dev/null) && age=$(( $(date +%s) - m )) && [ "$age" -ge -60 ] && [ "$age" -lt 600 ] && echo "flashing=1"
    [ "$r" = true ] || exit 0
    # the agent may die while its container runs (its radio unplugged: "RCP device disconnected"): with its radio there
    # the house restarts at once; with none it waits for the radio
    a=$(docker exec yashome-otbr pgrep -x otbr-agent >/dev/null 2>&1 && echo up || echo down)
    echo "agent=$a"
    # entry.sh started the agent without its tx-power: the radio refused it at the start (ctl.sh txfall)
    f=$(timeout 10 docker exec yashome-otbr cat /run/yashome-tx-fallback 2>/dev/null) || f=
    case "$f" in ''|*[!0-9-]*) f= ;; *) echo "txpower_fallback=$f" ;; esac     # dBm only
    # the agent died at this container's start of the tx-power in its URL: OpenThread's SuccessOrDie logs
    # "<function>() at radio.cpp:<line>: <exit code>" to this host's journal; of the URL only tx-power is read there (the
    # baud rate is the HDLC interface's). The house then calls ctl.sh txfall.
    tx=$(sed -n 's|^TXQ_USE="&tx-power=\(-\{0,1\}[0-9]\{1,2\}\)".*|\1|p' entry.sh | head -1)
    if [ "$a" = down ] && [ -n "$tx" ] && [ -z "$f" ]; then
        s=$(docker inspect -f '{{.State.StartedAt}}' yashome-otbr 2>/dev/null) && s=$(date -d "$s" '+%Y-%m-%d %H:%M:%S' 2>/dev/null) &&
            timeout 10 journalctl -t otbr-agent --since "$s" -o cat --no-pager 2>/dev/null | grep -q '() at radio[.]cpp:[0-9]*: ' &&
            echo "txpower_refused=$tx"
    fi
    # the agent died of a silent radio that is there (11.12: "HandleRcpTimeout() at radio_spinel.cpp:2102:
    # RadioSpinelNoResponse", after a restart "Init() at spinel_driver.cpp:87: Failure"): the house cycles its hub (kick hung)
    if [ "$a" = down ] && [ -n "$rad" ] && [ -e "/dev/serial/by-id/$rad" ]; then
        s=$(docker inspect -f '{{.State.StartedAt}}' yashome-otbr 2>/dev/null) && s=$(date -d "$s" '+%Y-%m-%d %H:%M:%S' 2>/dev/null) &&
            timeout 10 journalctl -t otbr-agent --since "$s" -o cat --no-pager 2>/dev/null |
            grep -Eq 'RadioSpinelNoResponse|\(\) at spinel_driver[.]cpp:[0-9]+: ' && echo "rcp_hung=1"
    fi
    echo "state=$(ot state | head -1)"
    echo "leaderweight=$(ot leaderweight | head -1)"
    echo "txpower=$(ot txpower | head -1 | cut -d' ' -f1)"
    nat
    echo "trel_peers=$(ot trel peers | grep -c '^| *[0-9]')"
    # the settings it was installed with (entry.sh): the house's tunnel follows the REST port it really has
    awk -F= '/^INSTALLED_[A-Z]+=/ && $1 !~ /^INSTALLED_(VENDOR|MODEL)$/ {k = tolower(substr($1, 11)); sub(/^[^=]*=/, ""); print "installed_" k "=" $0}' entry.sh
    echo "installed_vendor=$(ot vendor name | head -1)"         # as the agent has them: the image's are built in
    echo "installed_model=$(ot vendor model | head -1)"
    # entry.sh gave the names only to an agent that lists the option: without them they are the image's for good
    o=$(timeout 10 docker exec yashome-otbr cat /etc/default/otbr-agent 2>/dev/null)
    case "$o" in *--vendor-name*) echo "installed_names=own" ;; *OTBR_AGENT_OPTS*) echo "installed_names=image" ;; esac
    ot srp server host | awk '/^[^ ]/ {h = $1; sub(/[.].*/, "", h)} /deleted: true/ {h = ""}
        /addresses:/ && h != "" {gsub(/[][,]/, " "); for (i = 2; i <= NF; i++) print "srp=" h " " $i}' ;;
restart)
    timeout 120 docker compose restart && echo restarted ;;
kick)
    h=; [ "${2:-}" = hung ] && h=1
    kick "$(sed -n 's|.*/dev/serial/by-id/\([^?]*\)?.*|\1|p' entry.sh | head -1)" "$h" ;;
txfall)
    # the agent again without the tx-power its radio refused at the start (entry.sh txfall; status said txpower_refused)
    timeout 30 docker exec yashome-otbr bash /entry.sh txfall && echo "txfall=done" ;;
pair)
    # pair <IPv6>: the house's pair request (a form on stdin, docs/pairing.md) to a Thread node's /yash/pair; prints
    # pair_status=<HTTP code, 0 = not reached> and pair_reply=<its answer>. The form is never on a command line.
    echo "${2:-}" | grep -Eq '^[0-9a-f:]{2,39}$' || { echo "an IPv6 address" >&2; exit 1; }
    python3 -c 'import sys, json, urllib.request, urllib.error
r = urllib.request.Request("http://[" + sys.argv[1] + "]/yash/pair", data=sys.stdin.buffer.read(4096),
                           headers={"Content-Type": "application/x-www-form-urlencoded"})
try:
    x = urllib.request.urlopen(r, timeout=25)
    c, b = x.status, x.read(600)
except urllib.error.HTTPError as e:
    c, b = e.code, e.read(600)
except Exception as e:
    c, b = 0, json.dumps({"ok": False, "error": str(e)[:120]}).encode()
print("pair_status=%d" % c)
print("pair_reply=" + b.decode("utf-8", "replace").replace("\n", " "))' "$2" ;;
unforward)
    fwd_rules || exit 0
    iptables -D DOCKER-USER -i wpan0 -o "$bb" -d "$lan" -p tcp --dport 1883 -j ACCEPT 2>/dev/null
    iptables -D DOCKER-USER -i "$bb" -o wpan0 -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT 2>/dev/null; exit 0 ;;
leaderweight)
    case "${2:-}" in ''|*[!0-9]*) echo "a number 0-255" >&2; exit 1 ;; esac
    [ "$2" -le 255 ] || { echo "a number 0-255" >&2; exit 1; }
    ot leaderweight "$2" | head -1 ;;
txpower)
    echo "${2:-}" | grep -Eq '^-?[0-9]{1,2}$' && [ "$2" -ge -40 ] && [ "$2" -le 30 ] || { echo "a number -40 to 30" >&2; exit 1; }
    was=$(ot txpower | head -1 | cut -d' ' -f1)
    ot txpower "$2" >/dev/null
    tx=$(ot txpower | head -1 | cut -d' ' -f1)
    [ "$tx" = "$was" ] || echo "tx power $was -> $tx dBm" | logger -t yashome-thread
    echo "txpower=$tx" ;;
nat64)
    case "${2:-}" in on) c=enable ;; off) c=disable ;; *) echo "on or off" >&2; exit 1 ;; esac
    ot nat64 "$c" >/dev/null
    nat ;;
joiner)
    read -r eui pskd || exit 1
    echo "$eui" | grep -Eq '^([0-9a-f]{16}|[*])$' || { echo "eui: 16 hex digits or *" >&2; exit 1; }
    echo "$pskd" | grep -Eq '^[0-9A-HJ-NPR-Y]{6,32}$' || { echo "not a PSKd" >&2; exit 1; }
    ot commissioner start >/dev/null
    for _ in 1 2 3 4 5 6 7 8 9 10; do ot commissioner state | grep -q '^active' && break; sleep 1; done
    ot commissioner joiner add "$eui" "$pskd" 180 | grep -q '^Done' && echo "joiner added" ;;
*)
    echo "status | restart | kick | txfall | leaderweight <n> | txpower <dBm> | nat64 on|off | joiner | pair <IPv6> | unforward" >&2; exit 1 ;;
esac
EOF
chmod 700 ctl.sh routes.sh entry.sh
chmod 755 "$DIR"                 # the probe (not root) sees compose.yml: the role is there; the network data stays root's
chmod 644 compose.yml syslog rsyslog.conf
# a running container keeps its old entrypoint and agent options: it is made anew unless what it reads (compose file,
# entrypoint, routes guard, rsyslog.conf) is what it was last made from; kept only after that worked: a failed one is retried
sum=$(cat compose.yml entry.sh routes.sh rsyslog.conf | sha256sum)
if [ "$sum" = "$(cat made-from 2>/dev/null)" ]; then docker compose up -d --remove-orphans; else docker compose up -d --force-recreate --remove-orphans; fi ||
    fail "not running: fix the cause above, then  docker compose up -d --force-recreate  in $DIR"
printf '%s\n' "$sum" > made-from
for _ in $(seq 1 30); do
    get "http://127.0.0.1:$RESTPORT/node/state" 3 >/dev/null 2>&1 && { ./ctl.sh status >/dev/null || true; echo "the border router is up on $IF (radio $RADIO): the house gives it the network"; exit 0; }
    sleep 2
done
fail "it started but its REST does not answer on 127.0.0.1:$RESTPORT (the radio? journalctl -t otbr-agent)"
