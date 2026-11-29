#pragma once
#include <cstdint>

// Edit this tab in Arduino IDE and upload CampusBinDisplay after changing it.
// Rows follow the physical connectors. The dashboard assigns their materials.
namespace BinHardware {
struct Gate {
  uint8_t pin;
  int closedUs;
  int dropUs;
  // enabled=false removes a motor permanently (no drops, TEST or calibration). For a temporary
  // fault, use "Take out of service" on the dashboard instead; it is saved on the controller.
  bool enabled;
  // Safe travel in whole degrees. Calibrated angles must stay inside this range.
  int minDeg, maxDeg;
};
// Motor plan for station B01 (materials are assigned on the dashboard):
//   Motor 1 (GPIO 15) = Paper
//   Motor 2 (GPIO 16) = General waste   (repaired)
//   Motor 3 (GPIO 17) = Plastic
//   Motor 4 (GPIO 18) = Metal (cans)
// All four use the full 0-180 degree travel; narrow minDeg/maxDeg to protect a linkage.
// Starting positions in microseconds. The dashboard calibrator or CALIBRATE in Serial
// Monitor teaches closed and open angles per gate. A saved pair overrides these defaults.
constexpr Gate gates[] = {
    {15, 1500, 2000, true, 0, 180},  // Motor 1: Paper
    {16, 1500, 2000, true, 0, 180},  // Motor 2: General waste
    {17, 1500, 2000, true, 0, 180},  // Motor 3: Plastic
    {18, 1500, 1000, true, 0, 180}   // Motor 4: Metal (cans)
};
// Gates glide between positions at this speed instead of jumping (MG90S unloaded is ~600 deg/s).
// 90 deg/s opens a 90 degree gate in about one second. Calibration previews use the same speed.
constexpr int gateSpeedDegPerSec = 90;
static_assert(gateSpeedDegPerSec >= 20 && gateSpeedDegPerSec <= 600, "Use a gate speed of 20-600 deg/s.");
// How long a gate stays open for each item and test, counted from the open command
// (it always finishes its glide first). The dashboards read this value from the controller.
constexpr uint32_t gateOpenMilliseconds = 6000;
static_assert(gateOpenMilliseconds >= 1000 && gateOpenMilliseconds <= 20000, "Use a gate open time of 1-20 s.");

struct LevelSensor {
  uint8_t trig, echo;
  float emptyCm, fullCm;
};
// Starting dimensions in cm. Measure from the sensor face to the empty tank
// bottom and to the intended full level for each installed compartment.
constexpr LevelSensor levels[] = {
    {47, 48, 25.0f, 5.0f},  // US 1
    { 5,  6, 25.0f, 5.0f},  // US 2
    { 7,  8, 25.0f, 5.0f},  // US 3
    { 9, 41, 25.0f, 5.0f}   // US 4
};
constexpr int fullPercent = 95;
constexpr uint8_t dhtPin = 1, gasPin = 4;
constexpr int dhtType = 22;  // 11 for DHT11, 22 for DHT22
constexpr float temperatureOffsetC = 0, humidityOffsetPct = 0;
constexpr float highTemperatureC = 35, highHumidityPct = 80;
constexpr int gasBaselineAdc = -1;  // Set to the clean-air ADC reading after warm-up.
constexpr int gasRiseAdc = 300;

constexpr bool validChannels() {
  for (const auto& gate : gates) {
    const int travel = gate.closedUs - gate.dropUs;
    if (gate.closedUs < 500 || gate.closedUs > 2500 || gate.dropUs < 500 || gate.dropUs > 2500 ||
        (travel > -25 && travel < 25) || gate.minDeg < 0 || gate.maxDeg > 180 || gate.maxDeg - gate.minDeg < 25)
      return false;
  }
  for (const auto& sensor : levels)
    if (!(sensor.fullCm >= 2 && sensor.emptyCm <= 400 && sensor.emptyCm - sensor.fullCm >= 2))
      return false;
  return true;
}
static_assert(sizeof(gates) / sizeof(gates[0]) == 4 && sizeof(levels) / sizeof(levels[0]) == 4,
              "Define four gates and four ultrasonic sensors.");
static_assert(validChannels(), "Check gate pulses and empty/full sensor distances in HardwareConfig.h.");
static_assert(dhtType == 11 || dhtType == 22, "Use 11 or 22 for the DHT type.");
static_assert(fullPercent >= 1 && fullPercent <= 100 && gasBaselineAdc >= -1 && gasBaselineAdc <= 4095 &&
              gasRiseAdc >= 1 && gasRiseAdc <= 4095, "Check fullness and MQ-3 thresholds.");
static_assert(temperatureOffsetC >= -20 && temperatureOffsetC <= 20 && humidityOffsetPct >= -30 &&
              humidityOffsetPct <= 30 && highTemperatureC >= -40 && highTemperatureC <= 80 &&
              highHumidityPct >= 0 && highHumidityPct <= 100, "Check temperature and humidity settings.");
}  // namespace BinHardware
