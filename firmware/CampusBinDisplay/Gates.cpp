#include "Gates.h"
#if !CAMPUS_DISPLAY_DEMO
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <freertos/semphr.h>
namespace Gates {
using namespace CampusBin;
namespace {
SemaphoreHandle_t lock = nullptr;
State current;
bool attached[4]{};
// Last pulse written to each servo and the pulse it is gliding toward.
int position[4] = {missing, missing, missing, missing};
int target[4] = {missing, missing, missing, missing};
int returnPulse = -1;
uint32_t since = 0;
bool settled = false;
char cycleId[64]{};

bool writePulse(int ch, int us) {
  const uint8_t pin = BinHardware::gates[ch].pin;
  if (!attached[ch]) {
    attached[ch] = ledcAttach(pin, 50, 14);
    if (!attached[ch])
      return false;
  }
  if (!ledcWrite(pin, (uint32_t(us) * 16384 + 10000) / 20000))
    return false;
  position[ch] = us;
  return true;
}
// Start a glide. The first command after boot has no known position, so it
// starts from startUs (the gate's home), exactly as the earlier driver did.
bool moveTo(int ch, int us, int startUs) {
  if (position[ch] == missing && !writePulse(ch, pulseValid(startUs) ? startUs : us))
    return false;
  target[ch] = us;
  return true;
}
bool arrived(int ch) {
  return ch >= 0 && target[ch] != missing && position[ch] == target[ch];
}
void glide() {
  for (int ch = 0; ch < channels; ++ch)
    if (target[ch] != missing && position[ch] != missing && position[ch] != target[ch])
      writePulse(ch, stepToward(position[ch], target[ch], motionStepUs));  // A failed write retries next tick.
}
void service(void*) {
  while (true) {
    xSemaphoreTake(lock, portMAX_DELAY);
    glide();
    const uint32_t now = millis();
    if (current.phase == Open && arrived(current.channel) && elapsed(now, since, openMilliseconds)) {
      if (moveTo(current.channel, returnPulse, returnPulse)) {
        current.phase = Returning;
        settled = false;
      }
    } else if (current.phase == Returning) {
      if (!settled && arrived(current.channel)) {
        settled = true;
        since = now;
      } else if (settled && elapsed(now, since, returningMilliseconds)) {
        // A serial bench test does not replace the receipt for a sorted item.
        if (cycleId[0])
          strlcpy(current.closedId, cycleId, sizeof(current.closedId));
        current.phase = Idle;
        current.channel = -1;
        current.material = -1;
      }
    }
    xSemaphoreGive(lock);
    vTaskDelay(pdMS_TO_TICKS(motionTickMilliseconds));
  }
}
}  // namespace
bool begin() {
  lock = xSemaphoreCreateMutex();
  if (!lock)
    return false;
  if (xTaskCreate(service, "bin-gates", 3072, nullptr, 3, nullptr) != pdPASS) {
    vSemaphoreDelete(lock);
    lock = nullptr;
    return false;
  }
  // The first PWM command comes from a confirmed item or a serial movement command.
  return true;
}
State state() {
  if (!lock)
    return {};
  xSemaphoreTake(lock, portMAX_DELAY);
  State snapshot = current;
  xSemaphoreGive(lock);
  return snapshot;
}
bool previewAngle(int ch, int degrees, int homeUs) {
  const int pulse = anglePulse(degrees);
  if (!lock || ch < 0 || ch >= channels || pulse == missing || !degreesAllowed(ch, degrees))
    return false;
  xSemaphoreTake(lock, portMAX_DELAY);
  const bool available = current.phase == Idle && (current.previewChannel == missing || current.previewChannel == ch);
  const bool ok = available && moveTo(ch, pulse, homeUs);
  if (ok) {
    current.previewChannel = ch;
    current.previewDegrees = degrees;
  }
  xSemaphoreGive(lock);
  return ok;
}
bool endPreview(int homeUs) {
  if (!lock)
    return false;
  xSemaphoreTake(lock, portMAX_DELAY);
  const int ch = current.previewChannel;
  bool ok = ch == missing;
  if (!ok && pulseValid(homeUs) && moveTo(ch, homeUs, homeUs)) {
    current.previewChannel = missing;
    current.previewDegrees = missing;
    current.channel = ch;
    current.material = missing;
    current.phase = Returning;
    settled = false;
    cycleId[0] = '\0';
    ok = true;
  }
  xSemaphoreGive(lock);
  return ok;
}
bool cycle(int ch, int material, const ServoSetting& setting, const char* id) {
  if (!lock || ch < 0 || ch > 3 || !servoAllowed(ch, setting))
    return false;
  xSemaphoreTake(lock, portMAX_DELAY);
  bool ok = false;
  if (current.phase == Idle && current.previewChannel == missing && moveTo(ch, setting.open, setting.home)) {
    returnPulse = setting.home;
    since = millis();
    current.channel = ch;
    current.material = material;
    current.phase = Open;
    strlcpy(cycleId, id ? id : "", sizeof(cycleId));
    ok = true;
  }
  xSemaphoreGive(lock);
  return ok;
}
}  // namespace Gates
#endif
