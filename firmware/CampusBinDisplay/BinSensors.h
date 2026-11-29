#pragma once
#include "ControllerBuild.h"
#if !CAMPUS_DISPLAY_DEMO
#include "BinLogic.h"
namespace BinSensors {
struct Snapshot {
  float cm[4], temperature, humidity;
  int freePct[4], gas;
  const char* gasState;
};
void begin(int dhtType);
void selectDht(int dhtType);
void tick();
Snapshot read(const CampusBin::Config& cfg);
}  // namespace BinSensors
#endif
