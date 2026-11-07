"""tools/rcp-uf2-flash.sh against stubs: a radio port, a bootloader drive, docker; nothing real is touched."""
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "rcp-uf2-flash.sh"
RAD = "usb-Nordic_Semiconductor_ASA_Yashome_Thread_RCP_DF8D4DA734744E81-if00"
INFO = "UF2 Bootloader 0.6.0 lib/nrfx (v2.0.0) lib/tinyusb (0.10.1-41-gdf0cda2d)\nModel: nice!nano\nBoard-ID: nRF52840-nicenano\n"


def _world(tmp_path, info=INFO, drive=True, back=True, touch=True, stop=False):
    byid, bylabel, otbr, ub = tmp_path / "by-id", tmp_path / "by-label", tmp_path / "otbr", tmp_path / "ubin"
    for d in (byid, bylabel, otbr, ub):
        d.mkdir()
    (tmp_path / "ttyACM1").touch()
    (byid / RAD).symlink_to(tmp_path / "ttyACM1")
    (tmp_path / "sda1").touch()
    (otbr / "entry.sh").write_text(f"otbr-agent 'spinel+hdlc+uart:///dev/serial/by-id/{RAD}?uart-baudrate=1000000'\n")
    log = tmp_path / "log"
    stubs = {
        "docker": f'echo "docker $*" >> {log}',
        "logger": "cat > /dev/null",
        # the 1200 touch: the radio leaves, the bootloader's drive comes (if it has the touch)
        "stty": f'echo "stty $*" >> {log}\n[ -f {otbr / "flashing"} ] && echo "flashing during the touch" >> {log}\n'
                + ("kill -TERM $PPID\n" if stop else "") + (f'rm -f {byid / RAD}\n' + (f'ln -s {tmp_path / "sda1"} {bylabel / "NICENANO"}' if drive else "")
                                              if touch else ""),
        "mount": f'echo "mount $*" >> {log}\nprintf %s "$INFO" > "$2/INFO_UF2.TXT"\necho "$2" > {tmp_path / "mnt"}',
        "umount": f'echo "umount $*" >> {log}',
        "sync": "true",
        # each wait: once the image is on the drive the bootloader writes it and the radio comes back
        "sleep": (f'm=$(cat {tmp_path / "mnt"} 2>/dev/null); if [ -n "$m" ] && ls "$m"/*.uf2 >/dev/null 2>&1; then '
                  f'rm -f {bylabel / "NICENANO"}; ln -sf {tmp_path / "ttyACM1"} {byid / RAD}; fi' if back else "true"),
    }
    for n, body in stubs.items():
        (ub / n).write_text("#!/bin/sh\n" + body + "\n")
        (ub / n).chmod(0o755)
    img = tmp_path / "ot-rcp.uf2"
    img.write_bytes(b"UF2\n" * 10)
    (tmp_path / "tmp").mkdir()
    env = {"PATH": f"{ub}:/usr/bin:/bin", "OTBR_DIR": str(otbr), "BYID": str(byid), "BYLABEL": str(bylabel), "INFO": info,
           "DRIVE_S": "3", "BACK_S": "3", "TMPDIR": str(tmp_path / "tmp")}
    run = lambda *a: subprocess.run(["sh", str(SCRIPT), *a], capture_output=True, text=True, env=env, timeout=30)   # noqa: E731
    return run, img, log, tmp_path


def test_a_radio_goes_into_its_bootloader_by_the_touch_takes_the_image_and_comes_back(tmp_path):
    run, img, log, tmp = _world(tmp_path)
    r = run(str(img))
    assert r.returncode == 0, r.stdout + r.stderr
    steps = log.read_text().splitlines()
    assert steps[0] == "docker compose stop" and steps[-1] == "docker compose start"          # the router is back on
    assert f"stty -F {tmp / 'by-id' / RAD} 1200" in steps and any(s.startswith("mount ") for s in steps)
    assert (Path(open(tmp / "mnt").read().strip()) / "ot-rcp.uf2").read_bytes() == img.read_bytes()
    assert "back after the flash" in r.stdout and "UF2 Bootloader 0.6.0" in r.stdout
    assert "flashing during the touch" in steps and not (tmp / "otbr" / "flashing").exists()      # told the house, then gone


@pytest.mark.parametrize("info,why", [("", "no UF2 bootloader"), ("UF2 Bootloader 0.6.0\nBoard-ID: nRF52833-x\n", "not an nRF52840")])
def test_a_drive_that_is_no_nrf52840_uf2_bootloader_gets_nothing(tmp_path, info, why):
    run, img, log, tmp = _world(tmp_path, info=info)
    r = run(str(img))
    assert r.returncode == 2 and why in r.stdout
    assert not list(Path(open(tmp / "mnt").read().strip()).glob("*.uf2")) and log.read_text().splitlines()[-1] == "docker compose start"


def test_old_firmware_without_the_touch_says_so_and_the_router_starts_again(tmp_path):
    run, img, log, _ = _world(tmp_path, touch=False)
    r = run(str(img))
    assert r.returncode == 2 and "double-tap" in r.stdout and log.read_text().splitlines()[-1] == "docker compose start"
    assert not (tmp_path / "otbr" / "flashing").exists()                            # a failed flash leaves no marker


def test_a_radio_not_back_is_told(tmp_path):
    run, img, log, _ = _world(tmp_path, back=False)
    r = run(str(img))
    assert r.returncode == 3 and "did not take" in r.stdout and log.read_text().splitlines()[-1] == "docker compose start"


@pytest.mark.parametrize("args", [[], ["/nonexistent.uf2"], ["notes.txt"]])
def test_bad_use_touches_nothing(tmp_path, args):
    run, img, log, tmp = _world(tmp_path)
    (tmp / "notes.txt").write_text("x")
    r = run(*[str(tmp / a) if a == "notes.txt" else a for a in args])
    assert r.returncode == 1 and not log.exists()


def test_no_radio_touches_nothing(tmp_path):
    run, img, log, _ = _world(tmp_path)
    r = run(str(img), "usb-some-other-radio")
    assert r.returncode == 2 and not log.exists()


def test_a_stopped_script_starts_the_router_again_and_flashes_nothing(tmp_path):
    """TERM or INT (Ctrl-C, a killed ssh): the router starts again, the marker goes, and nothing more is done."""
    run, img, log, tmp = _world(tmp_path, stop=True)
    r = run(str(img))
    steps = log.read_text().splitlines()
    assert r.returncode == 130 and steps[-1] == "docker compose start" and steps.count("docker compose start") == 1
    assert not any(s.startswith("mount ") for s in steps) and not (tmp / "otbr" / "flashing").exists()


def test_no_marker_no_flash(tmp_path):
    """Without its marker the house would restart the router mid-flash: the script stops before it touches anything."""
    run, img, log, tmp = _world(tmp_path)
    (tmp / "otbr").chmod(0o555)
    try:
        r = run(str(img))
    finally:
        (tmp / "otbr").chmod(0o755)
    assert r.returncode == 2 and "cannot write" in r.stdout and not log.exists()


def test_the_script_is_plain_sh():
    assert subprocess.run(["sh", "-n", str(SCRIPT)]).returncode == 0 and os.access(SCRIPT, os.R_OK)
