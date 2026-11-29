#pragma once
#include "ControllerBuild.h"
#if !CAMPUS_DISPLAY_DEMO
#include <Arduino.h>
#include "BinLogic.h"

// All PWM transitions are serialized. Returning home has its own FreeRTOS
// task, so HTTP read timeouts, LCD writes and disconnected clients cannot hold a gate open.
namespace Gates {
enum Phase { Idle, Open, Returning };
struct State {
  Phase phase = Idle;
  int material = -1, channel = -1, previewChannel = -1, previewUs = -1;
  char closedId[64]{};
};
bool begin(const CampusBin::Config& settings);
State state();
bool cycle(int channel, int material, const CampusBin::ServoSetting& setting, const char* id);
bool preview(int channel, int pulse, const CampusBin::ServoSetting& setting);
void endPreview();
void savedHome(int channel, int pulse);
void homeCalibrated(const CampusBin::Config& settings);
}  // namespace Gates
#endif
