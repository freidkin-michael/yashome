#!/bin/sh
# What the helper runs on a computer (sudo sh -s < this, its arguments set at the top) to make it a Media player of the
# house: mpv (apt when missing), the media plug-in's files from the house (/plugins/media/host.tar.gz: the player's ctl.py,
# media-menu.lua, media-proxy.py, two user units, labels.json) in /opt/yashome-media, a venv there with curl_cffi for the
# proxy (plain urllib when pip cannot get it), both units enabled for the user the house logs in as (SUDO_USER): mpv waits
# in that user's graphical session and draws on its screen. No port open to the LAN (the proxy: 127.0.0.1 only), no key:
# the house drives it over ssh (ctl.py on stdin), like the plain player.
set -eu
HOUSE="${1:?the house's address}"
CURL_CFFI="curl_cffi==0.17.0"
get() {      # curl, or python3 where there is no curl
    if command -v curl >/dev/null 2>&1; then curl -fsS "$1"
    else python3 -c 'import sys, urllib.request; sys.stdout.buffer.write(urllib.request.urlopen(sys.argv[1], timeout=60).read())' "$1"; fi
}
fail() { echo "media: $*" >&2; exit 1; }
U="${SUDO_USER:-}"
[ -n "$U" ] && [ "$U" != root ] || fail "run through sudo as the user whose screen it plays on"
UID_="$(id -u "$U")"
command -v python3 >/dev/null 2>&1 || fail "python3 is missing"
need=""
command -v mpv >/dev/null 2>&1 || need="mpv"
python3 -c 'import ensurepip, venv' >/dev/null 2>&1 || need="$need python3-venv"
# MPRIS: the desktop's play / pause keys (the touchmouse sends them) reach mpv only through it;
# wpctl (wireplumber): ctl.py sets the computer's own volume, the one the touchmouse and the desktop set
if command -v dpkg >/dev/null 2>&1; then
    dpkg -s mpv-mpris >/dev/null 2>&1 || need="$need mpv-mpris"
fi
command -v wpctl >/dev/null 2>&1 || need="$need wireplumber"
if [ -n "$need" ]; then
    command -v apt-get >/dev/null 2>&1 || fail "no$(printf ' %s' $need) here and no apt-get to install it: install it, then again"
    echo "installing$(printf ' %s' $need) (apt)"
    DEBIAN_FRONTEND=noninteractive apt-get update -qq
    # shellcheck disable=SC2086 - the package names, split on purpose
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq $need >/dev/null
fi
DIR=/opt/yashome-media
mkdir -p "$DIR"
get "$HOUSE/plugins/media/host.tar.gz" | tar xzf - -C "$DIR" --no-same-owner
chmod 755 "$DIR" "$DIR/ctl.py" "$DIR/media-proxy.py"
if [ ! -x "$DIR/venv/bin/python" ]; then
    python3 -m venv "$DIR/venv" || fail "python3 -m venv failed"
fi
if ! "$DIR/venv/bin/python" -c 'import curl_cffi' >/dev/null 2>&1; then
    "$DIR/venv/bin/pip" install -q "$CURL_CFFI" >/dev/null 2>&1 \
        || echo "note: pip could not install $CURL_CFFI: the proxy works with plain urllib (some sites refuse it)"
fi
install -m 644 "$DIR/yashome-media.service" /etc/systemd/user/yashome-media.service
install -m 644 "$DIR/yashome-media-proxy.service" /etc/systemd/user/yashome-media-proxy.service
as_user() { runuser -u "$U" -- env XDG_RUNTIME_DIR="/run/user/$UID_" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$UID_/bus" "$@"; }
[ -d "/run/user/$UID_" ] || fail "$U is not logged in here: the media player runs in its graphical session (log in on the screen, then again)"
as_user systemctl --user daemon-reload
as_user systemctl --user enable yashome-media.service yashome-media-proxy.service
as_user systemctl --user restart yashome-media-proxy.service || fail "its proxy does not start: journalctl --user -u yashome-media-proxy (as $U)"
as_user systemctl --user restart yashome-media.service || fail "it does not start: journalctl --user -u yashome-media (as $U)"
for _ in 1 2 3 4 5 6 7 8 9 10; do
    if [ -S "/run/user/$UID_/yashome-media/mpv.sock" ]; then
        as_user systemctl --user show-environment | grep -qE '^(WAYLAND_DISPLAY|DISPLAY)=' \
            || echo "note: $U's session has no screen now (no WAYLAND_DISPLAY/DISPLAY): it plays once $U is logged in on the screen"
        echo "media player is ready on $(hostname) ($U's screen)"
        exit 0
    fi
    sleep 1
done
fail "mpv started but its socket did not come: journalctl --user -u yashome-media (as $U)"
