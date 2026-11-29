#pragma once

#include <cmath>
#include <cstdint>
#include <cstring>
#include "HardwareConfig.h"

namespace CampusBin {
constexpr int channels = 4;
constexpr int missing = -1;
constexpr int pulseMinimum = 500, pulseMaximum = 2500;
// openMilliseconds runs from the open command and also waits for the glide to finish.
// returningMilliseconds is the settle time after the gate has glided back home.
constexpr uint32_t openMilliseconds = BinHardware::gateOpenMilliseconds, returningMilliseconds = 700;
constexpr uint32_t motionTickMilliseconds = 10;
// Pulse change per tick for the configured glide speed (180 deg = 2000 us).
constexpr int motionStepUs = (BinHardware::gateSpeedDegPerSec * 2000 * motionTickMilliseconds + 90000) / 180000 > 0
                                 ? (BinHardware::gateSpeedDegPerSec * 2000 * motionTickMilliseconds + 90000) / 180000
                                 : 1;
constexpr int stepToward(int current, int target, int step) {
  return current < target ? (target - current > step ? current + step : target)
                          : (current - target > step ? current - step : target);
}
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
  // Keep this layout readable for legacy NVS "config" blobs. Only their
  // channel-to-material assignments migrate into the current controller.
  uint32_t format = 0x43425331;
  ServoSetting servos[channels];
  LevelSetting levels[channels];
  int fullPct = 95, gasBaseline = missing, gasDelta = 300, dhtType = 22;
  float tempOffset = 0, rhOffset = 0, tempHigh = 35, rhHigh = 80;
  bool calibration = true;
};
inline Config compiledConfig() {
  Config cfg;
  for (int i = 0; i < channels; ++i) {
    cfg.servos[i] = {missing, BinHardware::gates[i].closedUs, BinHardware::gates[i].dropUs};
    cfg.levels[i] = {missing, BinHardware::levels[i].emptyCm, BinHardware::levels[i].fullCm};
  }
  cfg.fullPct = BinHardware::fullPercent;
  cfg.gasBaseline = BinHardware::gasBaselineAdc;
  cfg.gasDelta = BinHardware::gasRiseAdc;
  cfg.dhtType = BinHardware::dhtType;
  cfg.tempOffset = BinHardware::temperatureOffsetC;
  cfg.rhOffset = BinHardware::humidityOffsetPct;
  cfg.tempHigh = BinHardware::highTemperatureC;
  cfg.rhHigh = BinHardware::highHumidityPct;
  return cfg;
}
constexpr bool pulseValid(int us) {
  return us >= pulseMinimum && us <= pulseMaximum;
}
// MG90S commanded angles use the same pulse scale for preview and sorting.
// Round to the nearest microsecond or degree, including both endpoints.
constexpr int anglePulse(int degrees) {
  constexpr int span = pulseMaximum - pulseMinimum;
  return degrees >= 0 && degrees <= 180 ? pulseMinimum + (degrees * span + 90) / 180 : missing;
}
constexpr int pulseAngle(int us) {
  constexpr int span = pulseMaximum - pulseMinimum;
  return us >= pulseMinimum && us <= pulseMaximum ? ((us - pulseMinimum) * 180 + span / 2) / span : missing;
}
// Per-motor safe travel from HardwareConfig.h, in whole degrees (inclusive).
// Gates taken out of service from the dashboard, one bit per channel. The controller
// restores this from flash at boot. An out-of-service gate never moves.
inline uint8_t outOfServiceMask = 0;
constexpr bool gateInstalled(int ch) {
  return ch >= 0 && ch < channels && BinHardware::gates[ch].enabled;
}
inline bool gateEnabled(int ch) {
  return gateInstalled(ch) && !(outOfServiceMask & (1u << ch));
}
constexpr bool degreesInTravel(int ch, int degrees) {
  return ch >= 0 && ch < channels && degrees >= BinHardware::gates[ch].minDeg &&
         degrees <= BinHardware::gates[ch].maxDeg;
}
constexpr bool pulseInTravel(int ch, int us) {
  return ch >= 0 && ch < channels && pulseValid(us) && us >= anglePulse(BinHardware::gates[ch].minDeg) &&
         us <= anglePulse(BinHardware::gates[ch].maxDeg);
}
// A gate may move only when enabled and only inside its safe travel.
inline bool degreesAllowed(int ch, int degrees) {
  return gateEnabled(ch) && degreesInTravel(ch, degrees);
}
inline bool servoCalibrated(const ServoSetting& s) {
  return pulseValid(s.home) && pulseValid(s.open) && std::abs(s.home - s.open) >= 25;
}
inline bool servoAllowed(int ch, const ServoSetting& s) {
  return gateEnabled(ch) && servoCalibrated(s) && pulseInTravel(ch, s.home) && pulseInTravel(ch, s.open);
}
constexpr bool defaultsWithinTravel() {
  for (int ch = 0; ch < channels; ++ch)
    if (!pulseInTravel(ch, BinHardware::gates[ch].closedUs) || !pulseInTravel(ch, BinHardware::gates[ch].dropUs))
      return false;
  return true;
}
static_assert(defaultsWithinTravel(), "Each default gate pulse must fall inside that gate's minDeg..maxDeg travel.");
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
struct Assignments {
  int8_t servos[channels], levels[channels];
};
inline Assignments materialAssignments(const Config& cfg) {
  Assignments out{};
  for (int i = 0; i < channels; ++i) {
    const int gate = cfg.servos[i].material, level = cfg.levels[i].material;
    out.servos[i] = static_cast<int8_t>(gate >= 0 && gate < channels ? gate : missing);
    out.levels[i] = static_cast<int8_t>(level >= 0 && level < channels ? level : missing);
  }
  return out;
}
inline void updateReadiness(Config& cfg) {
  cfg.calibration = false;
  for (int m = 0; m < channels; ++m)
    if (channelFor(cfg.servos, m) < 0 || channelFor(cfg.levels, m) < 0)
      cfg.calibration = true;
}
inline void restoreAssignments(Config& cfg, const Assignments& saved) {
  // Reject invalid or duplicate entries individually, leaving those channels unassigned.
  bool seenGate[channels]{}, seenLevel[channels]{};
  for (int i = 0; i < channels; ++i) {
    const int g = saved.servos[i], l = saved.levels[i];
    cfg.servos[i].material = missing;
    cfg.levels[i].material = missing;
    if (g >= 0 && g < channels && !seenGate[g]) {
      cfg.servos[i].material = g;
      seenGate[g] = true;
    }
    if (l >= 0 && l < channels && !seenLevel[l]) {
      cfg.levels[i].material = l;
      seenLevel[l] = true;
    }
  }
  updateReadiness(cfg);
}
template <class Mapping>
inline bool assignMaterial(Mapping& entries, int ch, int material) {
  const int old = entries[ch].material;
  if (old == material)
    return false;
  const int other = channelFor(entries, material);
  if (other >= 0)
    entries[other].material = old;
  entries[ch].material = material;
  return true;
}
inline int serialTestChannel(const char* line) {
  if (strncmp(line, "TEST ", 5) || line[5] < '1' || line[5] > '4' || line[6] != '\0')
    return missing;
  return line[5] - '1';
}
struct Decision {
  int destination, servo;
  const char* error;
};
inline Decision destination(const Config& config, const int (&freePct)[channels], int requested) {
  if (config.calibration)
    return {missing, missing, "Assign all four gates and all four fill sensors before sorting."};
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
  if (servo >= 0 && !gateEnabled(servo))
    return {missing, missing, "The destination gate is out of service."};
  if (servo < 0 || !servoAllowed(servo, config.servos[servo]))
    return {missing, missing, "Check the gate assignment and its angles against the motor's travel limits."};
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
