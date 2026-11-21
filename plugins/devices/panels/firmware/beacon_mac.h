#pragma once
// The BLE address the house's beacon sends from (the public Bluetooth MAC), as AA:BB:CC:DD:EE:FF:
// the panel says it retained on panel/<name>/beacon/mac and the house maps it to the panel's room.
#include <esp_mac.h>
#include <cstdio>
#include <string>

namespace beacon_mac {
inline std::string text() {
  uint8_t m[6] = {0};
  if (esp_read_mac(m, ESP_MAC_BT) != ESP_OK) return std::string();
  char b[18];
  snprintf(b, sizeof(b), "%02X:%02X:%02X:%02X:%02X:%02X", m[0], m[1], m[2], m[3], m[4], m[5]);
  return std::string(b);
}
}  // namespace beacon_mac
