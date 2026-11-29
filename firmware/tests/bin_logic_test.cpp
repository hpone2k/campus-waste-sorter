// Native C++17 tests for the same decision and sensor functions compiled on the S3.
#include "../CampusBinDisplay/BinLogic.h"
#include <cassert>
#include <initializer_list>
using namespace CampusBin;

int main() {
  Config config;
  int free[4] = {45, 45, 45, 45};
  assert(destination(config, free, 1).error);  // First boot is calibration mode.
  config.calibration = false;
  assert(destination(config, free, 1).error);  // No implicit material-to-channel order.
  for (int ch = 0; ch < 4; ++ch) {
    config.servos[ch] = {3 - ch, 1400, 800};  // Swapped physical order, reversed pulse direction.
    config.levels[ch] = {3 - ch, 48.0f, 8.0f};
  }
  for (int material = 0; material < 4; ++material) {
    auto chosen = destination(config, free, material);
    assert(!chosen.error && chosen.destination == material && chosen.servo == 3 - material);
    assert(channelFor(config.levels, material) == 3 - material);
  }
  free[1] = 5;
  assert(destination(config, free, 1).destination == 3);  // 95% full is inclusive.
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
  config.servos[2].open = 1400;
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
  assert(!elapsed(beforeRoll + 3999u, beforeRoll, 4000));
  assert(elapsed(beforeRoll + 4000u, beforeRoll, openMilliseconds));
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
