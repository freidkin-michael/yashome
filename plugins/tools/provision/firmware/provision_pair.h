#pragma once
// The pair command of a relay node (provision.yaml prov_pair), no ESPHome in it: host-tested by
// tests/plugins/test_provision_pair.py. The house sends it on <node>/provision/pair (the node's own account
// only), the node joins the device's setup AP with the pairing code, adds the Wi-Fi it runs on to the form
// and posts it to /yash/pair; the device's answer goes back on <node>/provision/pair_result.

#include <cctype>
#include <cstring>
#include <string>

namespace home_provision_pair {

static const char *const SUFFIX = "-setup";
static const size_t FORM_MAX = 1500;

/// "<ap>|<bssid>|<code>|<id>|<form>": the setup AP, its MAC from the scan, the pairing code (the AP key), the
/// attempt id and the urlencoded pair form without the Wi-Fi fields. `error` says what was refused.
struct PairSpec {
  std::string ap, bssid, code, id, form, error;
};

inline bool only(const std::string &v, const char *extra, size_t max) {
  if (v.empty() || v.size() > max)
    return false;
  for (unsigned char c : v)
    if (!isalnum(c) && strchr(extra, c) == nullptr)
      return false;
  return true;
}

inline bool mac_ok(const std::string &b) {
  if (b.size() != 17)
    return false;
  for (size_t i = 0; i < 17; i++)
    if (i % 3 == 2 ? b[i] != ':' : !isxdigit((unsigned char) b[i]))
      return false;
  return true;
}

inline bool code_ok(const std::string &c) {
  if (c.size() != 8)
    return false;
  for (char ch : c)
    if (!((ch >= 'A' && ch <= 'Z') || (ch >= '2' && ch <= '7')))
      return false;
  return true;
}

inline PairSpec parse_pair(const std::string &p) {
  PairSpec s;
  std::string *head[] = {&s.ap, &s.bssid, &s.code, &s.id};
  size_t i = 0;
  for (auto *dst : head) {
    size_t j = p.find('|', i);
    if (j == std::string::npos) {
      s.error = "refused: a pair command has 5 fields";
      return s;
    }
    *dst = p.substr(i, j - i);
    i = j + 1;
  }
  s.form = p.substr(i);
  for (auto &c : s.bssid)
    c = (char) toupper((unsigned char) c);
  const size_t sl = strlen(SUFFIX);
  if (s.ap.size() <= sl || s.ap.size() > 32 || s.ap.compare(s.ap.size() - sl, sl, SUFFIX) != 0 ||
      !only(s.ap, "-_", 32))
    s.error = "refused: the AP must be a <name>-setup";
  else if (!mac_ok(s.bssid))
    s.error = "refused: the bssid";
  else if (!code_ok(s.code))
    s.error = "refused: the pairing code";
  else if (!only(s.id, "", 16))
    s.error = "refused: the attempt id";
  else if (!only(s.form, "%._~=&+-", FORM_MAX) || s.form.find("ssid=") != std::string::npos ||
           s.form.find("wifi_password=") != std::string::npos)
    s.error = "refused: the form (urlencoded, no Wi-Fi fields: the relay adds its own)";
  return s;
}

inline std::string esc(const std::string &in) {
  std::string out;
  for (char c : in) {
    if (c == '"' || c == '\\')
      out += '\\';
    if ((unsigned char) c >= 0x20)
      out += c;
  }
  return out;
}

/// <node>/provision/pair_result: {"node","ap","id","ok","busy","status","detail","reply"}; reply = the device's
/// own answer (its JSON, as text, at most 300 bytes), never the form.
inline std::string pair_result(const std::string &node, const PairSpec &s, bool ok, bool busy, int status,
                               const std::string &detail, const std::string &reply) {
  return "{\"node\":\"" + esc(node) + "\",\"ap\":\"" + esc(s.ap) + "\",\"id\":\"" + esc(s.id) + "\",\"ok\":" +
         (ok ? "true" : "false") + ",\"busy\":" + (busy ? "true" : "false") + ",\"status\":" + std::to_string(status) +
         ",\"detail\":\"" + esc(detail) + "\",\"reply\":\"" + esc(reply.substr(0, 300)) + "\"}";
}

}  // namespace home_provision_pair
