// Native C++17 tests for the same decision and sensor functions compiled on the S3.
#include "../CampusBinDisplay/BinLogic.h"
#include <cassert>
#include <initializer_list>
using namespace CampusBin;

int main() {
  assert(anglePulse(-1) == missing && anglePulse(181) == missing);
  assert(pulseAngle(499) == missing && pulseAngle(2501) == missing);
  assert(anglePulse(0) == 500 && anglePulse(90) == 1500 && anglePulse(180) == 2500);
  for (int degrees = 0; degrees <= 180; ++degrees) {
    assert(pulseAngle(anglePulse(degrees)) == degrees);
    if (degrees > 0) assert(anglePulse(degrees) > anglePulse(degrees - 1));
  }
  Config installed = compiledConfig();
  assert(installed.calibration);
  for (int i = 0; i < channels; ++i) {
    assert(installed.servos[i].material == missing && installed.levels[i].material == missing);
    assert(installed.servos[i].home == BinHardware::gates[i].closedUs);
    assert(installed.levels[i].empty == BinHardware::levels[i].emptyCm);
    assert(servoCalibrated(installed.servos[i]) && available(installed.levels[i], installed.levels[i].full) == 0);
  }
  Config legacy;
  legacy.servos[2] = {1, 1111, 2222};
  legacy.levels[0] = {0, 50, 10};
  restoreAssignments(installed, materialAssignments(legacy));
  assert(installed.servos[2].material == 1 && installed.levels[0].material == 0);
  assert(installed.servos[2].home == BinHardware::gates[2].closedUs && installed.levels[0].empty == BinHardware::levels[0].emptyCm);
  assert(assignMaterial(installed.servos, 1, 1));  // Move into a previously unassigned channel.
  assert(installed.servos[2].material == missing);
  for (int i = 0; i < channels; ++i) {
    assignMaterial(installed.servos, i, i);
    assignMaterial(installed.levels, i, i);
  }
  updateReadiness(installed);
  assert(!installed.calibration && !assignMaterial(installed.servos, 1, 1));
  assert(assignMaterial(installed.servos, 1, 3));  // A complete mapping can be swapped atomically.
  assert(installed.servos[3].material == 1 && installed.servos[1].material == 3 && installed.levels[1].material == 1);
  assert(assignMaterial(installed.levels, 3, missing));
  updateReadiness(installed);
  assert(installed.calibration);
  restoreAssignments(installed, {{1, 1, -4, 12}, {0, 1, 2, 3}});
  assert(installed.calibration && installed.servos[0].material == 1);
  for (int i = 1; i < channels; ++i) assert(installed.servos[i].material == missing);
  assert(serialTestChannel("TEST 1") == 0 && serialTestChannel("TEST 4") == 3);
  for (const char* bad : {"", "TEST", "TEST 0", "TEST 5", "TEST 11", "TEST 1x", "TEST -1", "test 1"})
    assert(serialTestChannel(bad) == missing);
  Config config;
  int free[4] = {45, 45, 45, 45};
  assert(destination(config, free, 1).error);  // First boot is calibration mode.
  config.calibration = false;
  assert(destination(config, free, 1).error);  // No implicit material-to-channel order.
  // B01 motor plan: Motor 1 Paper, Motor 2 General waste, Motor 3 Plastic, Motor 4 Metal; 0-180 travel each.
  static_assert(gateInstalled(0) && gateInstalled(1) && gateInstalled(2) && gateInstalled(3) && !gateInstalled(4));
  static_assert(pulseInTravel(2, anglePulse(0)) && pulseInTravel(3, anglePulse(180)) && !pulseInTravel(3, 499));
  outOfServiceMask = 0;
  for (int ch = 0; ch < 4; ++ch)
    assert(gateEnabled(ch) && degreesAllowed(ch, 0) && degreesAllowed(ch, 180) && !degreesAllowed(ch, 181));
  assert(servoAllowed(1, {3, 2500, 500}) && servoAllowed(3, {0, anglePulse(15), anglePulse(170)}));
  // A gate taken out of service from the dashboard never moves; returning it restores it.
  outOfServiceMask = 1u << 1;
  assert(!gateEnabled(1) && gateEnabled(0) && !degreesAllowed(1, 90) && !servoAllowed(1, {3, 1500, 2000}));
  outOfServiceMask = 0;
  assert(gateEnabled(1));
  // Smooth gate motion: 90 deg/s at a 10 ms tick moves 10 us per step and never overshoots.
  static_assert(motionStepUs == 10);
  static_assert(stepToward(1500, 2000, 10) == 1510 && stepToward(2000, 1500, 10) == 1990);
  static_assert(stepToward(1995, 2000, 10) == 2000 && stepToward(1505, 1500, 10) == 1500 && stepToward(800, 800, 10) == 800);
  const int plan[4] = {2, 3, 1, 0};
  for (int ch = 0; ch < 4; ++ch) {
    config.servos[ch] = {plan[ch], BinHardware::gates[ch].closedUs, BinHardware::gates[ch].dropUs};
    config.levels[ch] = {plan[ch], 48.0f, 8.0f};
  }
  for (int material = 0; material < 4; ++material) {
    auto chosen = destination(config, free, material);
    assert(!chosen.error && chosen.destination == material && plan[chosen.servo] == material);
  }
  assert(destination(config, free, 0).servo == 3 && destination(config, free, 1).servo == 2 &&
         destination(config, free, 2).servo == 0 && destination(config, free, 3).servo == 1);
  free[1] = 5;
  assert(destination(config, free, 1).destination == 3);  // Full Plastic diverts to General waste (inclusive 95%).
  outOfServiceMask = 1u << 1;
  assert(destination(config, free, 1).error && destination(config, free, 3).error);  // Diverting gate out of service.
  free[1] = 45;
  assert(!destination(config, free, 1).error);  // Other gates keep sorting.
  outOfServiceMask = 0;
  free[1] = 5;
  free[3] = 5;
  assert(destination(config, free, 1).error);
  free[3] = -1;
  assert(destination(config, free, 1).error);
  free[3] = 50;
  free[1] = -1;
  assert(destination(config, free, 1).error);
  free[0] = 5;
  assert(destination(config, free, 0).error);
  free[1] = 6;
  assert(destination(config, free, 1).destination == 1);
  config.servos[2].open = config.servos[2].home;
  assert(destination(config, free, 1).error);
  assert(!pulseValid(499) && pulseValid(500) && pulseValid(2500) && !pulseValid(2501));
  assert(!servoCalibrated({1, 1000, 1024}) && servoCalibrated({1, 1025, 1000}));
  assert(materialId("General waste") == 3 && materialId("Can") == -1);

  LevelSetting limits{0, 48, 8};
  assert(available(limits, 48) == 100 && available(limits, 8) == 0 && available(limits, 28) == 50);
  assert(available(limits, 4) == 0 && available(limits, 100) == 100);
  assert(available(limits, 0) == -1 && available(limits, NAN) == -1 && available({0, 8, 7}, 8) == -1);
  DistanceWindow sensor;
  sensor.add(44, 0);
  sensor.add(43, 100);
  assert(sensor.median(200) < 0);
  sensor.add(300, 220);
  assert(sensor.median(250) == 44);
  sensor.add(42, 360);
  sensor.add(40, 490);
  assert(sensor.median(500) == 43);
  sensor.add(0, 600);
  assert(sensor.median(600) == 43);
  sensor.add(0, 750);
  assert(sensor.median(750) < 0);
  sensor.add(30, 900);
  sensor.add(32, 1000);
  sensor.add(31, 1200);
  assert(sensor.median(1200) == 31);
  assert(sensor.median(2800) < 0);
  sensor.add(24, 3000);
  assert(sensor.median(3000) < 0);
  constexpr uint32_t beforeRoll = 0xfffffff0u;
  static_assert(openMilliseconds == BinHardware::gateOpenMilliseconds && openMilliseconds == 6000);
  assert(!elapsed(beforeRoll + openMilliseconds - 1, beforeRoll, openMilliseconds));
  assert(elapsed(beforeRoll + openMilliseconds, beforeRoll, openMilliseconds));
  assert(elapsed(beforeRoll + 700u, beforeRoll, returningMilliseconds));

  assert(checkId("1780000000000001-first", "", 0) == ReplayDecision::Fresh);
  assert(checkId("1780000000000001-first", "1780000000000001-first", 1780000000000001ULL) ==
         ReplayDecision::Duplicate);
  assert(checkId("1780000000000001-other", "1780000000000001-first", 1780000000000001ULL) ==
         ReplayDecision::Stale);
  assert(checkId("1780000000000001-first", "1780000000000008-next", 1780000000000008ULL) ==
         ReplayDecision::Stale);
  for (const char* bad : {"", "0-no", "123-", "opaque", "18446744073709551616-x", "234-bad nonce"})
    assert(checkId(bad, "", 0) == ReplayDecision::Invalid);
}
