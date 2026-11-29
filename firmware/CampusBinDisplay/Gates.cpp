#include "Gates.h"
#if !CAMPUS_DISPLAY_DEMO
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <freertos/semphr.h>
namespace Gates {
using namespace CampusBin;
namespace {
constexpr uint8_t pins[] = {15, 16, 17, 18};
SemaphoreHandle_t lock = nullptr;
State current;
bool attached[4]{};
int lastPulse[4]{};
int returnPulse = -1, previewHome = -1, previewTarget = -1;
uint32_t since = 0, previewAt = 0, lastStep = 0;
char cycleId[64]{};

bool writePulse(int ch, int us) {
  if (!attached[ch]) {
    attached[ch] = ledcAttach(pins[ch], 50, 14);
    if (!attached[ch])
      return false;
  }
  if (!ledcWrite(pins[ch], (uint32_t(us) * 16384 + 10000) / 20000))
    return false;
  lastPulse[ch] = us;
  return true;
}
void stopPreview() {
  int ch = current.previewChannel;
  if (ch < 0)
    return;
  if (pulseValid(previewHome))
    writePulse(ch, previewHome);
  else if (attached[ch]) {
    ledcDetach(pins[ch]);
    attached[ch] = false;
    lastPulse[ch] = 0;
  }
  current.previewChannel = -1;
  current.previewUs = -1;
}
void service(void*) {
  while (true) {
    xSemaphoreTake(lock, portMAX_DELAY);
    const uint32_t now = millis();
    if (current.phase == Open && elapsed(now, since, openMilliseconds)) {
      if (writePulse(current.channel, returnPulse)) {
        current.phase = Returning;
        since = now;
      }
    } else if (current.phase == Returning && elapsed(now, since, returningMilliseconds)) {
      strlcpy(current.closedId, cycleId, sizeof(current.closedId));
      current.phase = Idle;
      current.channel = -1;
      current.material = -1;
    } else if (current.previewChannel >= 0) {
      if (now - previewAt >= 5000)
        stopPreview();
      else if (now - lastStep >= 20) {
        const int ch = current.previewChannel;
        const int diff = previewTarget - lastPulse[ch];
        if (diff)
          writePulse(ch, lastPulse[ch] + constrain(diff, -35, 35));
        current.previewUs = lastPulse[ch];
        lastStep = now;
      }
    }
    xSemaphoreGive(lock);
    vTaskDelay(pdMS_TO_TICKS(10));
  }
}
}  // namespace
bool begin(const Config& settings) {
  lock = xSemaphoreCreateMutex();
  if (!lock)
    return false;
  if (xTaskCreate(service, "bin-gates", 3072, nullptr, 3, nullptr) != pdPASS) {
    vSemaphoreDelete(lock);
    lock = nullptr;
    return false;
  }
  homeCalibrated(settings);
  return true;
}
void homeCalibrated(const Config& settings) {
  if (!lock)
    return;
  xSemaphoreTake(lock, portMAX_DELAY);
  if (current.phase == Idle) {
    stopPreview();
    for (int ch = 0; ch < 4; ++ch)
      if (servoCalibrated(settings.servos[ch]))
        writePulse(ch, settings.servos[ch].home);
  }
  xSemaphoreGive(lock);
}
State state() {
  if (!lock)
    return {};
  xSemaphoreTake(lock, portMAX_DELAY);
  State snapshot = current;
  xSemaphoreGive(lock);
  return snapshot;
}
bool cycle(int ch, int material, const ServoSetting& setting, const char* id) {
  if (!lock || ch < 0 || ch > 3 || !servoCalibrated(setting))
    return false;
  xSemaphoreTake(lock, portMAX_DELAY);
  bool ok = false;
  if (current.phase == Idle) {
    stopPreview();
    if (writePulse(ch, setting.open)) {
      returnPulse = setting.home;
      since = millis();
      current.channel = ch;
      current.material = material;
      current.phase = Open;
      strlcpy(cycleId, id, sizeof(cycleId));
      ok = true;
    }
  }
  xSemaphoreGive(lock);
  return ok;
}
bool preview(int ch, int pulse, const ServoSetting& setting) {
  if (!lock || ch < 0 || ch > 3 || !pulseValid(pulse))
    return false;
  xSemaphoreTake(lock, portMAX_DELAY);
  bool ok = current.phase == Idle;
  if (ok && current.previewChannel != ch) {
    stopPreview();
    const int initial = lastPulse[ch] ? lastPulse[ch] : pulseValid(setting.home) ? setting.home : 1500;
    ok = writePulse(ch, initial);
  }
  if (ok) {
    current.previewChannel = ch;
    current.previewUs = lastPulse[ch];
    previewTarget = pulse;
    previewHome = pulseValid(setting.home) ? setting.home : -1;
    previewAt = millis();
  }
  xSemaphoreGive(lock);
  return ok;
}
void endPreview() {
  if (!lock)
    return;
  xSemaphoreTake(lock, portMAX_DELAY);
  stopPreview();
  xSemaphoreGive(lock);
}
void savedHome(int channel, int pulse) {
  if (!lock)
    return;
  xSemaphoreTake(lock, portMAX_DELAY);
  if (current.previewChannel == channel)
    previewHome = pulse;
  xSemaphoreGive(lock);
}
}  // namespace Gates
#endif
