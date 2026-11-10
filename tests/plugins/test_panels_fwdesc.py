"""The description in flash of the ESP panels (fwgen's fwdesc): the copies of fwgen's writer and partition tables,
what the generated YAML carries, and the header's description and hash."""
import copy
import hashlib
import json
import os
import re
import sys
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
FW = HERE.parents[1] / "plugins" / "devices" / "panels" / "firmware"
sys.path.insert(0, str(FW))
import gen  # noqa: E402
import test_panels_gen as tg  # noqa: E402

FWGEN = Path(os.environ.get("FWGEN_DIR", Path.home() / "fwgen"))
COPIES = {"fwgen_fwdesc.h": "tools/fwgen_fwdesc.h", **{f"fwgen-{s}.csv": f"partitions/fwgen-{s}.csv" for s in gen.FWDESC_SIZES}}


@pytest.mark.skipif(not (FWGEN / "tools" / "fwgen_fwdesc.h").is_file(), reason="no fwgen tree (FWGEN_DIR)")
@pytest.mark.parametrize("ours, theirs", sorted(COPIES.items()))
def test_copies_equal_fwgen(ours, theirs):
    assert (FW / ours).read_bytes() == (FWGEN / theirs).read_bytes(), f"{ours} drifted from fwgen's {theirs}: copy it again"


@pytest.mark.parametrize("size", gen.FWDESC_SIZES)
def test_table_layout(size):
    rows = {r[0]: r for r in ([x.strip() for x in ln.split(",")] for ln in (FW / f"fwgen-{size}.csv").read_text().splitlines()
                              if ln.strip() and not ln.startswith("#"))}
    off, n = ({k: int(r[i], 16) for k, r in rows.items()} for i in (3, 4))
    flash = int(size.removesuffix("MB")) << 20
    # two equal app slots on 64K, then fwdesc (8 KB) and nvs (128 KB + the leftover) up to the end of the flash
    assert n["app0"] == n["app1"] and off["app0"] == 0x10000 and off["app1"] == off["app0"] + n["app0"]
    assert off["app0"] % 0x10000 == off["app1"] % 0x10000 == n["app0"] % 0x10000 == 0
    assert off["fwdesc"] == off["app1"] + n["app1"] and n["fwdesc"] == 0x2000 and rows["fwdesc"][1:3] == ["data", "0x40"]
    assert off["nvs"] == off["fwdesc"] + 0x2000 and off["nvs"] + n["nvs"] == flash and 0x20000 <= n["nvs"] < 0x20000 + 0x10000



def header(files):
    h = files[gen.FWDESC_H].decode("utf-8")
    hash_ = re.search(r'FWGEN_HASH\[\] = "([0-9a-f]{12})"', h).group(1)
    raw = re.search(r'FWGEN_DESC\[\] = R"FWGEN\((.*)\)FWGEN"', h).group(1)
    return h, hash_, raw


@pytest.mark.parametrize("hw", tg.SCREENS)
def test_yaml_and_files(hw):
    files = gen.generate(tg.NAME, tg.layout(hw))
    doc = yaml.load(files["main.yaml"], Loader=tg.EspLoader)
    csv = doc["esp32"]["partitions"]
    assert csv == f"fwgen-{doc['esp32']['flash_size']}" + ".csv" and files[csv] == (FW / csv).read_bytes()
    assert doc["ota"][0]["allow_partition_access"] is True
    assert gen.FWDESC_H in doc["esphome"]["includes"]
    assert doc["esphome"]["on_boot"] == {"priority": -100, "then": [{"lambda": "fwgen_fwdesc_sync();"}]}
    h, _, _ = header(files)
    assert h.endswith((FW / "fwgen_fwdesc.h").read_text())


@pytest.mark.parametrize("hw", tg.SCREENS)
def test_description(hw):
    lay = dict(tg.layout(hw), title="Hall")
    files = gen.generate(tg.NAME, copy.deepcopy(lay))
    _, hash_, raw = header(files)
    d = json.loads(raw)
    canon = copy.deepcopy(d)
    canon["build"] = {}
    assert hash_ == d["build"]["hash"] == hashlib.sha256(json.dumps(canon, sort_keys=True, separators=(",", ":"),
                                                                    ensure_ascii=False).encode()).hexdigest()[:12]
    dev = d["device"]
    assert (d["schema"], dev["name"], dev["topic_prefix"], dev["friendly"], dev["chip"]) == (1, tg.NAME, tg.NAME, "Hall", "esp32-s3")
    assert dev["board"]["kind"] == "house" and dev["flash_size"] == "16MB"
    assert d["modules"] and all(re.fullmatch(r"(GPIO\d+|\w+\.\d+)(,GPIO\d+)*", p) for m in d["modules"] for p in m["pins"].values())
    assert d["buses"]["i2c"][0]["sda"].startswith("GPIO")
    assert d["panel"]["widget_count"] == sum(d["panel"]["widgets"].values()) == len(lay["widgets"])
    assert 64 + len(raw.encode()) <= 0x2000                                         # header + payload fit fwdesc
    assert gen.generate(tg.NAME, copy.deepcopy(lay)) == files                       # no date: same bytes every build


def test_starter_has_mac_suffix():
    _, _, raw = header(gen.generate(tg.NAME, {"hw": tg.SCREENS[0], "widgets": []}, starter=True))
    dev = json.loads(raw)["device"]
    assert dev["mac_suffix"] is True and "topic_prefix" not in dev


def test_no_table_without_flash_size():
    prof = {"yaml": "esp32:\n  board: x\n"}
    assert gen.fwdesc_csv(prof) is None and gen.fwdesc_esp32(prof["yaml"], None) == prof["yaml"]
    prof = {"yaml": "esp32:\n  flash_size: 4MB\n  board: x\n"}
    assert gen.fwdesc_esp32(prof["yaml"], gen.fwdesc_csv(prof)) == "esp32:\n  flash_size: 4MB\n  partitions: fwgen-4MB.csv\n  board: x\n"
