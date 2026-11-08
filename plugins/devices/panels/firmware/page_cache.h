#pragma once
// The last payload of each widget topic, by the index gen.py gives it: a page shown again fills its widgets from here
// at once. The bytes go to PSRAM where the board has it, else to the normal heap; a failed allocation keeps the old one.
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>
#include "esp_heap_caps.h"

namespace page_cache {
struct Slot {
  char *p = nullptr;
  size_t n = 0, cap = 0;
};
inline std::vector<Slot> &slots() {
  static std::vector<Slot> s;
  return s;
}
inline void put(size_t i, const std::string &x) {
  auto &s = slots();
  if (i >= s.size()) s.resize(i + 1);
  Slot &k = s[i];
  if (x.size() + 1 > k.cap) {
    size_t cap = (x.size() + 16) & ~size_t(15);    // a few bytes of room: a value that grows by one digit stays put
    char *p = (char *) heap_caps_malloc(cap, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (p == nullptr) p = (char *) malloc(cap);
    if (p == nullptr) return;
    free(k.p);
    k.p = p;
    k.cap = cap;
  }
  memcpy(k.p, x.data(), x.size());
  k.n = x.size();
}
inline bool get(size_t i, std::string &out) {
  auto &s = slots();
  if (i >= s.size() || s[i].p == nullptr) return false;
  out.assign(s[i].p, s[i].n);
  return true;
}
}  // namespace page_cache
