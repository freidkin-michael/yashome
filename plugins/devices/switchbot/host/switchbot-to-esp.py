#!/usr/bin/env python3
"""Moves a lock from the host bridge to an ESP32 bridge node: reads the lock's MAC and keys from the host bridge's env
file and gives them to the house for that node (PUT /api/switchbot/locks/<id>/bridge). Prints no key.
Usage, on the house host, from the checkout:  sudo python3 plugins/devices/switchbot/host/switchbot-to-esp.py <lock id> <node>
(README "ESP32 bridge"). The house env (.env of the checkout) gives the dashboard token and port."""
import argparse
import json
import sys
import urllib.error
import urllib.request


def read_env(path: str) -> dict:
    out = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def body(lock_env: dict, node: str) -> dict:
    return {"node": node, "mac": lock_env.get("SWITCHBOT_LOCK_MAC", ""), "key_id": lock_env.get("SWITCHBOT_LOCK_KEY_ID", ""),
            "key": lock_env.get("SWITCHBOT_LOCK_ENC_KEY", "")}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("lock_id")
    p.add_argument("node", help="the bridge node's topic prefix, e.g. lockbridge-a1b2c3 (Settings -> Devices)")
    p.add_argument("--lock-env", help="default /etc/yashome/switchbot-<lock id>.env")
    p.add_argument("--house-env", default=".env")
    a = p.parse_args(argv)
    lock = read_env(a.lock_env or f"/etc/yashome/switchbot-{a.lock_id}.env")
    house = read_env(a.house_env)
    url = f"http://127.0.0.1:{house.get('DASHBOARD_PORT') or 8765}/api/switchbot/locks/{a.lock_id}/bridge"
    req = urllib.request.Request(url, data=json.dumps(body(lock, a.node)).encode(), method="PUT",
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + house.get("DASHBOARD_TOKEN", "")})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            print(r.read().decode())
        return 0
    except urllib.error.HTTPError as e:
        print(f"refused {e.code}: {e.read().decode()[:300]}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
