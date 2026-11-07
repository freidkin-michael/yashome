#!/bin/sh
# rcp-uf2-flash.sh <image.uf2> [radio by-id name]: a new firmware onto a Thread border router's nice!nano RCP, no wire bridged.
# Run as root on the router's computer (the docker router in /opt/yashome-thread). Needs RCP firmware with the 1200-baud
# touch (ot-rcp USB guard, 07.11). Earlier firmware needs one double-tap of reset by hand.
#   1. stops the router (its agent holds the radio's port)
#   2. sets the port to 1200 baud: the radio goes into its UF2 bootloader (GPREGRET 0x57), a drive NICENANO comes
#   3. checks INFO_UF2.TXT (an nRF52840 UF2 bootloader) and copies the image; the bootloader writes it and starts it
#   4. waits for the radio to come back, starts the router again - also when a step failed
# While it runs, $OTBR_DIR/flashing tells the house (ctl.sh status flashing=1) not to restart the router nor kick its hub.
# Exit: 0 flashed and back; 1 bad use; 2 no radio / no drive / not a UF2 bootloader / no marker; 3 the copy failed;
# 4 not back in time; 130 stopped (TERM, INT): the router starts again and nothing more is done.
set -u
OTBR_DIR=${OTBR_DIR:-/opt/yashome-thread}
BYID=${BYID:-/dev/serial/by-id}
BYLABEL=${BYLABEL:-/dev/disk/by-label}
LABEL=${UF2_LABEL:-NICENANO}
DRIVE_S=${DRIVE_S:-30}            # the drive comes within ~10 s (watchdog reset up to 8 s + enumeration)
BACK_S=${BACK_S:-60}

say() { echo "rcp-uf2-flash: $*"; echo "rcp-uf2-flash: $*" | logger -t yashome-thread 2>/dev/null || true; }

img=${1:-}
[ -n "$img" ] && [ -f "$img" ] || { echo "usage: $0 <image.uf2> [radio by-id name]" >&2; exit 1; }
case "$img" in *.uf2) ;; *) echo "$img: not a .uf2" >&2; exit 1 ;; esac
rad=${2:-$(sed -n 's|.*/dev/serial/by-id/\([^?]*\)?.*|\1|p' "$OTBR_DIR/entry.sh" 2>/dev/null | head -1)}
[ -n "$rad" ] || { say "no radio named and none in $OTBR_DIR/entry.sh"; exit 2; }
[ -e "$BYID/$rad" ] || { say "radio $rad is not on this computer"; exit 2; }

mnt=""
started=0
finish() {
    [ -n "$mnt" ] && { umount "$mnt" 2>/dev/null; rmdir "$mnt" 2>/dev/null; }
    if [ "$started" = 0 ]; then
        (cd "$OTBR_DIR" && timeout 120 docker compose start >/dev/null 2>&1) && say "router started again" || say "router start FAILED"
        started=1
    fi
    rm -f "$OTBR_DIR/flashing"
}
# the house leaves this router alone while the file is there (ctl.sh status flashing=1, 10 min at most): no restart, no
# kick. Without it the house would fight the flash: no file, no flash (before the router is touched)
echo "$$ $(date +%s)" > "$OTBR_DIR/flashing" 2>/dev/null || { say "cannot write $OTBR_DIR/flashing: nothing done"; exit 2; }
trap finish EXIT
trap 'exit 130' INT TERM      # stopped: finish (router on, marker gone) runs once from EXIT, and nothing after it

say "radio $rad: stopping the router"
(cd "$OTBR_DIR" && timeout 120 docker compose stop >/dev/null 2>&1) || { say "the router did not stop"; exit 2; }

say "1200-baud touch on $rad"
stty -F "$BYID/$rad" 1200 2>/dev/null || true      # the radio leaves at once: stty may see its port go

dev=""
i=0
while [ "$i" -lt "$DRIVE_S" ]; do
    [ -e "$BYLABEL/$LABEL" ] && { dev=$(readlink -f "$BYLABEL/$LABEL"); break; }
    sleep 1; i=$((i + 1))
done
[ -n "$dev" ] || { say "no $LABEL drive within ${DRIVE_S} s: firmware without the touch? (a double-tap of reset by hand)"; exit 2; }

mnt=$(mktemp -d "${TMPDIR:-/tmp}/rcp-uf2.XXXXXX")
mount "$dev" "$mnt" || { say "$dev did not mount"; exit 2; }
info=$(cat "$mnt/INFO_UF2.TXT" 2>/dev/null)
case "$info" in *"UF2 Bootloader"*) ;; *) say "$dev has no UF2 bootloader's INFO_UF2.TXT"; exit 2 ;; esac
case "$info" in *nRF52840*) ;; *) say "$dev is not an nRF52840 bootloader"; exit 2 ;; esac
say "$(echo "$info" | head -1); copying $(basename "$img")"
# the bootloader writes the image as it comes and restarts when the last block is in: the drive may vanish under cp/sync
cp "$img" "$mnt/" 2>/dev/null; sync 2>/dev/null
umount "$mnt" 2>/dev/null; rmdir "$mnt" 2>/dev/null; mnt=""

i=0
while [ "$i" -lt "$BACK_S" ]; do
    if [ -e "$BYID/$rad" ]; then
        say "radio $rad back after the flash"
        exit 0
    fi
    sleep 1; i=$((i + 1))
done
[ -e "$BYLABEL/$LABEL" ] && { say "the bootloader is still there: the copy did not take"; exit 3; }
say "radio $rad not back within ${BACK_S} s"
exit 4
