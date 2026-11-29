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
  int material = -1, channel = -1;
  int previewChannel = -1, previewDegrees = -1;
  char closedId[64]{};
};
bool begin();
State state();
// Glides to the angle. homeUs is the assumed start when the servo has not moved since boot.
bool previewAngle(int channel, int degrees, int homeUs);
bool endPreview(int homeUs);
bool cycle(int channel, int material, const CampusBin::ServoSetting& setting, const char* id);
}  // namespace Gates
#endif
