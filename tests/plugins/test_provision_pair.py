"""provision_pair.h (the relay's pair command) on the host: a good command parses, every malformed field is
refused, the form never carries Wi-Fi fields, the result never carries the form. Needs g++ (skipped without)."""
import json
import pathlib
import shutil
import subprocess

import pytest

HDR = pathlib.Path(__file__).resolve().parents[2] / "plugins/tools/provision/firmware/provision_pair.h"
MAIN = r"""
#include <iostream>
#include "provision_pair.h"
int main() {
  std::string line;
  while (std::getline(std::cin, line)) {
    auto s = home_provision_pair::parse_pair(line);
    std::cout << home_provision_pair::pair_result("relay-1", s, s.error.empty(), false, 200, s.error, "{\"node\":\"x\"}")
              << "\n";
  }
}
"""
FORM = "code=ABCDEFGH&house_id=yashome&mqtt_host=192.0.2.10&mqtt_port=1883&mqtt_user=dev-x&mqtt_password=p%26q"
GOOD = f"lockbridge-74f100-setup|00:11:22:33:44:55|ABCDEFGH|a1b2|{FORM}"


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    if not shutil.which("g++"):
        pytest.skip("no g++")
    d = tmp_path_factory.mktemp("pair")
    (d / "main.cpp").write_text(MAIN)
    subprocess.run(["g++", "-std=c++17", "-Wall", "-Werror", "-I", str(HDR.parent), "-o", str(d / "t"), str(d / "main.cpp")],
                   check=True)

    def go(*lines):
        out = subprocess.run([str(d / "t")], input="\n".join(lines) + "\n", capture_output=True, text=True, check=True)
        return [json.loads(x) for x in out.stdout.splitlines()]
    return go


def test_a_good_command_parses_and_the_result_has_no_form(run):
    (r,) = run(GOOD)
    assert r["ok"] and r["detail"] == "" and r["ap"] == "lockbridge-74f100-setup" and r["id"] == "a1b2"
    assert r["status"] == 200 and json.loads(r["reply"]) == {"node": "x"}
    assert "mqtt_password" not in json.dumps(r)


@pytest.mark.parametrize("bad,why", [
    ("lockbridge-74f100|AA:BB:CC:DD:EE:FF|ABCDEFGH|a1|code=1", "AP must be"),
    ("x-setup|00:11:22:33:44|ABCDEFGH|a1|code=1", "bssid"),
    ("x-setup||ABCDEFGH|a1|code=1", "bssid"),
    ("x-setup|AA:BB:CC:DD:EE:FF|abcdefgh|a1|code=1", "pairing code"),
    ("x-setup|AA:BB:CC:DD:EE:FF|ABCDEFG1|a1|code=1", "pairing code"),
    ("x-setup|AA:BB:CC:DD:EE:FF|ABCDEFGH||code=1", "attempt id"),
    ("x-setup|AA:BB:CC:DD:EE:FF|ABCDEFGH|a1|code=1&ssid=evil", "form"),
    ("x-setup|AA:BB:CC:DD:EE:FF|ABCDEFGH|a1|code=1&wifi_password=evil", "form"),
    ("x-setup|AA:BB:CC:DD:EE:FF|ABCDEFGH|a1|code=1 2", "form"),
    ("x-setup|AA:BB:CC:DD:EE:FF|ABCDEFGH|a1|", "form"),
    ("x-setup|AA:BB:CC:DD:EE:FF|ABCDEFGH", "5 fields"),
])
def test_a_malformed_command_is_refused(run, bad, why):
    (r,) = run(bad)
    assert not r["ok"] and why in r["detail"]


def test_a_long_form_is_refused(run):
    (r,) = run(GOOD + "&pad=" + "a" * 1500)
    assert not r["ok"] and "form" in r["detail"]
