// Keeps FWGEN_DESC in the flash partition "fwdesc", so a USB reader gets it with no network (tools/fwdesc.py).
// Header (little endian, 64 bytes): "FWDS", u16 version 1, u16 header size 64, char hash[16], u32 length,
// u32 crc32 of the payload, zero padding; then the payload = FWGEN_DESC as published over MQTT.
#include <cstring>
#include "esp_partition.h"

static uint32_t fwgen_crc32(uint32_t crc, const uint8_t *p, size_t n) {
  crc = ~crc;
  while (n--) {
    crc ^= *p++;
    for (int k = 0; k < 8; k++)
      crc = (crc >> 1) ^ (0xEDB88320u & (0u - (crc & 1u)));
  }
  return ~crc;
}

static void fwgen_put32(uint8_t *p, uint32_t v) {
  for (int i = 0; i < 4; i++)
    p[i] = (uint8_t) (v >> (8 * i));
}

// At boot: compare the stored header and payload with this firmware's; erase and write only when they differ.
// The header goes last, so a write cut by a power loss leaves no valid header and is redone on the next boot.
static void fwgen_fwdesc_sync() {
  static const char *const TAG = "fwgen";
  const esp_partition_t *part = esp_partition_find_first(ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_ANY, "fwdesc");
  if (part == nullptr) {
    ESP_LOGI(TAG, "no fwdesc partition (older partition table): description not stored in flash");
    return;
  }
  const uint8_t *desc = (const uint8_t *) FWGEN_DESC;
  const size_t len = sizeof(FWGEN_DESC) - 1, head = 64;
  if (head + len > part->size) {
    ESP_LOGW(TAG, "description (%u bytes) does not fit fwdesc (%u bytes): not stored", (unsigned) len,
             (unsigned) part->size);
    return;
  }
  uint8_t want[64] = {'F', 'W', 'D', 'S', 1, 0, (uint8_t) head, 0};
  strncpy((char *) want + 8, FWGEN_HASH, 16);
  const uint32_t crc = fwgen_crc32(0, desc, len);
  fwgen_put32(want + 24, len);
  fwgen_put32(want + 28, crc);
  uint8_t buf[256];
  bool same = esp_partition_read(part, 0, buf, head) == ESP_OK && memcmp(buf, want, head) == 0;
  uint32_t have = 0;
  for (size_t o = 0; same && o < len; o += sizeof(buf)) {
    const size_t n = len - o < sizeof(buf) ? len - o : sizeof(buf);
    same = esp_partition_read(part, head + o, buf, n) == ESP_OK;
    have = fwgen_crc32(have, buf, n);
  }
  if (same && have == crc) {
    ESP_LOGI(TAG, "fwdesc up to date: hash %s, %u bytes", FWGEN_HASH, (unsigned) len);
    return;
  }
  esp_err_t err = esp_partition_erase_range(part, 0, part->size);
  if (err == ESP_OK)
    err = esp_partition_write(part, head, desc, len);
  if (err == ESP_OK)
    err = esp_partition_write(part, 0, want, head);
  if (err == ESP_OK)
    ESP_LOGI(TAG, "fwdesc written: hash %s, %u bytes", FWGEN_HASH, (unsigned) len);
  else
    ESP_LOGW(TAG, "fwdesc write failed: %s", esp_err_to_name(err));
}
