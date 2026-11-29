#include "BinSensors.h"
#if !CAMPUS_DISPLAY_DEMO
#include <Arduino.h>
#include <DHT.h>
namespace BinSensors {
using namespace CampusBin;
namespace {
DistanceWindow sonar[4];
DHT lowRange(BinHardware::dhtPin, DHT11), highRange(BinHardware::dhtPin, DHT22);
DHT* climate = nullptr;
uint32_t lastPing = 0, lastClimate = 0, lastGas = 0, bootAt = 0;
unsigned channel = 0;
float temperature = NAN, humidity = NAN;
int gas = -1;
bool warming = true;
}  // namespace
void selectDht(int type) {
  climate = type == 11 ? &lowRange : &highRange;
  climate->begin();
  temperature = NAN;
  humidity = NAN;
  lastClimate = millis();
}
void begin(int type) {
  for (int i = 0; i < 4; ++i) {
    pinMode(BinHardware::levels[i].trig, OUTPUT);
    digitalWrite(BinHardware::levels[i].trig, LOW);
    pinMode(BinHardware::levels[i].echo, INPUT);
  }
  pinMode(BinHardware::gasPin, INPUT);
  analogReadResolution(12);
  bootAt = millis();
  selectDht(type);
}
void tick() {
  const uint32_t now = millis();
  if (now - lastPing >= 65) {
    lastPing = now;
    digitalWrite(BinHardware::levels[channel].trig, HIGH);
    delayMicroseconds(10);
    digitalWrite(BinHardware::levels[channel].trig, LOW);
    const unsigned long duration = pulseIn(BinHardware::levels[channel].echo, HIGH, 24500);
    sonar[channel].add(duration * .0343f / 2.f, millis());
    channel = (channel + 1) % 4;
  }
  if (now - lastClimate >= 2500) {
    lastClimate = now;
    humidity = climate->readHumidity();
    temperature = climate->readTemperature();
  }
  if (now - lastGas >= 300) {
    lastGas = now;
    unsigned sum = 0;
    for (int i = 0; i < 8; ++i) sum += analogRead(BinHardware::gasPin);
    gas = (sum + 4) / 8;
  }
  if (warming && now - bootAt >= 180000)
    warming = false;
}
Snapshot read(const Config& cfg) {
  Snapshot s{};
  const uint32_t now = millis();
  for (int mat = 0; mat < 4; ++mat) s.freePct[mat] = -1;
  for (int i = 0; i < 4; ++i) {
    s.cm[i] = sonar[i].median(now);
    const int mat = cfg.levels[i].material;
    if (mat >= 0 && mat < 4)
      s.freePct[mat] = available(cfg.levels[i], s.cm[i]);
  }
  const bool fresh = now - lastClimate <= 6000;
  s.temperature = fresh ? temperature + cfg.tempOffset : NAN;
  s.humidity = fresh && std::isfinite(humidity) ? constrain(humidity + cfg.rhOffset, 0.f, 100.f) : NAN;
  s.gas = now - lastGas <= 2000 ? gas : -1;
  s.gasState = warming                                   ? "Warming up"
               : s.gas < 0 || cfg.gasBaseline < 0        ? "Uncalibrated"
               : s.gas - cfg.gasBaseline >= cfg.gasDelta ? "Elevated"
                                                         : "Normal";
  return s;
}
}  // namespace BinSensors
#endif
