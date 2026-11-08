#pragma once
// MQTT 3.1.1 (3.8.4): a SUBSCRIBE of a topic already subscribed makes the broker send its retained value again,
// while ESPHome's subscription list (and so the topic's own trigger) stays as it is. ESPHome keeps subscribe_()
// protected and the client final: an explicit instantiation may name the private member (no access check there).
#include "esphome/components/mqtt/mqtt_client.h"

namespace mqtt_resync {
using Sub = bool (esphome::mqtt::MQTTClientComponent::*)(const char *, uint8_t);
template<Sub M> struct Grab { friend Sub sub_ptr() { return M; } };
Sub sub_ptr();
template struct Grab<&esphome::mqtt::MQTTClientComponent::subscribe_>;
inline bool again(esphome::mqtt::MQTTClientComponent *c, const char *topic) { return (c->*sub_ptr())(topic, 0); }
}  // namespace mqtt_resync
