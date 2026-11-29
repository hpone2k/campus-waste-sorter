#pragma once

#include <cmath>
#include <cstdint>
#include <cstring>

namespace CampusBin {
constexpr int channels = 4;
constexpr int missing = -1;
constexpr int pulseMinimum = 500, pulseMaximum = 2500;
constexpr uint32_t openMilliseconds = 4000, returningMilliseconds = 700;
inline bool elapsed(uint32_t now, uint32_t since, uint32_t duration) {
  return now - since >= duration;
}
constexpr const char* materials[] = {"Metal", "Plastic", "Paper", "General waste"};
inline int materialId(const char* name) {
  for (int i = 0; name && i < channels; ++i)
    if (!strcmp(materials[i], name))
      return i;
  return missing;
}

struct ServoSetting {
  int material = missing, home = missing, open = missing;
};
struct LevelSetting {
  int material = missing;
  float empty = -1, full = -1;
};
struct Config {
  uint32_t format = 0x43425331;
  ServoSetting servos[channels];
  LevelSetting levels[channels];
  int fullPct = 95, gasBaseline = missing, gasDelta = 300, dhtType = 22;
  float tempOffset = 0, rhOffset = 0, tempHigh = 35, rhHigh = 80;
  bool calibration = true;
};
inline bool pulseValid(int us) {
  return us >= pulseMinimum && us <= pulseMaximum;
}
inline bool servoCalibrated(const ServoSetting& s) {
  return pulseValid(s.home) && pulseValid(s.open) && std::abs(s.home - s.open) >= 25;
}
inline bool validDistance(float cm) {
  return std::isfinite(cm) && cm >= 2 && cm <= 400;
}
inline int available(const LevelSetting& setting, float cm) {
  if (!validDistance(cm) || !validDistance(setting.empty) || !validDistance(setting.full) ||
      setting.empty - setting.full < 2)
    return missing;
  const float v = 100 * (cm - setting.full) / (setting.empty - setting.full);
  return v <= 0 ? 0 : v >= 100 ? 100 : static_cast<int>(std::lround(v));
}
template <typename Mapping>
inline int channelFor(const Mapping& entries, int material) {
  if (material < 0 || material >= channels)
    return missing;
  for (int i = 0; i < channels; ++i)
    if (entries[i].material == material)
      return i;
  return missing;
}
struct Decision {
  int destination, servo;
  const char* error;
};
inline Decision destination(const Config& config, const int (&freePct)[channels], int requested) {
  if (config.calibration)
    return {missing, missing, "Switch the controller to automatic mode."};
  if (requested < 0 || requested >= channels)
    return {missing, missing, "Unknown material."};
  if (freePct[requested] < 0)
    return {missing, missing, "Destination level is unassigned, uncalibrated or offline."};
  int target = requested;
  if (100 - freePct[requested] >= config.fullPct && requested == 1)
    target = 3;
  if (freePct[target] < 0)
    return {missing, missing, "Destination level is unassigned, uncalibrated or offline."};
  if (100 - freePct[target] >= config.fullPct)
    return {missing, missing, "Destination compartment is full."};
  int servo = channelFor(config.servos, target);
  if (servo < 0 || !servoCalibrated(config.servos[servo]))
    return {missing, missing, "Destination servo needs assignment and calibration."};
  return {target, servo, nullptr};
}

// The bridge uses a strictly increasing decimal microsecond sequence plus a nonce.
inline uint64_t sequenceOf(const char* id) {
  if (!id || !*id || strlen(id) > 63)
    return 0;
  uint64_t n = 0;
  const char* p = id;
  while (*p >= '0' && *p <= '9') {
    const uint8_t d = *p++ - '0';
    if (n > (UINT64_MAX - d) / 10)
      return 0;
    n = n * 10 + d;
  }
  if (!n || *p++ != '-' || !*p)
    return 0;
  for (; *p; ++p)
    if (!((*p >= '0' && *p <= '9') || (*p >= 'A' && *p <= 'Z') || (*p >= 'a' && *p <= 'z') || *p == '-' ||
          *p == '_'))
      return 0;
  return n;
}
enum class ReplayDecision { Invalid, Duplicate, Stale, Fresh };
inline ReplayDecision checkId(const char* id, const char* previous, uint64_t highest) {
  const uint64_t seq = sequenceOf(id);
  if (!seq)
    return ReplayDecision::Invalid;
  if (previous && !strcmp(id, previous))
    return ReplayDecision::Duplicate;
  return seq <= highest ? ReplayDecision::Stale : ReplayDecision::Fresh;
}

struct DistanceWindow {
  float samples[5]{};
  unsigned count = 0, cursor = 0, misses = 0;
  uint32_t lastGood = 0;
  void add(float cm, uint32_t now) {
    if (!validDistance(cm)) {
      if (++misses >= 2) {
        cursor = 0;
        count = 0;
      }
      return;
    }
    if (count && now - lastGood > 1500) {
      cursor = 0;
      count = 0;
    }
    misses = 0;
    lastGood = now;
    samples[cursor] = cm;
    cursor = (cursor + 1) % 5;
    if (count < 5)
      ++count;
  }
  float median(uint32_t now) const {
    if (count < 3 || now - lastGood > 1500)
      return -1;
    float sorted[5];
    for (unsigned i = 0; i < count; ++i) {
      unsigned j = i;
      while (j && sorted[j - 1] > samples[i]) {
        sorted[j] = sorted[j - 1];
        --j;
      }
      sorted[j] = samples[i];
    }
    return count % 2 ? sorted[count / 2] : (sorted[count / 2 - 1] + sorted[count / 2]) / 2;
  }
};
}  // namespace CampusBin
