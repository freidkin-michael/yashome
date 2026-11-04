#pragma once
// The BLE address this node advertises from ("" before Bluetooth is up): beacon.yaml publishes it on
// <node>/beacon/mac so the house can tell which node a phone hears.
#include <cstdio>
#include <string>
#include <esp_bt_device.h>

inline std::string beacon_mac() {
  const uint8_t *a = esp_bt_dev_get_address();
  if (a == nullptr)
    return "";
  char buf[18];
  snprintf(buf, sizeof(buf), "%02X:%02X:%02X:%02X:%02X:%02X", a[0], a[1], a[2], a[3], a[4], a[5]);
  return buf;
}
