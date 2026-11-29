#include "ControllerBuild.h"
#if !CAMPUS_DISPLAY_DEMO
#include <Arduino.h>
#include <ArduinoJson.h>
#include <Preferences.h>
#include <HTTPClient.h>
#include <WebServer.h>
#include <WiFi.h>
#include <esp_random.h>
#include "BinSensors.h"
#include "Gates.h"
#include "CampusBinDisplay.h"

namespace {
using namespace CampusBin;
WebServer api(80);
Preferences store;
Config settings = compiledConfig();
uint32_t routingRevision = 0;
int serialTest = missing;
struct AngleSession {
  bool active = false;
  int channel = missing;
  int lastSaved = missing;
  int home = missing;
  int tried = missing;
  bool saved = false;
  bool web = false;  // Opened from the dashboard calibrator rather than Serial Monitor.
  uint32_t lastInput = 0;
} teaching;
void endTeaching();
constexpr uint32_t serialSessionTimeoutMs = 120000;
constexpr const char* angleKeys[] = {"angles1", "angles2", "angles3", "angles4"};
struct SavedAngles {
  uint8_t home, open;
};
static_assert(sizeof(SavedAngles) == 2, "NVS angle record uses two bytes");
bool taught[channels]{};
String bootId, key, lastId, lastDrop, lastDestination, lastReply;
int lastCode = 0;
uint64_t lastSequence = 0;
bool storageReady = false, gatesReady = false;
bool haveWifi = false;
uint32_t lastConnect = 0;
char serialLine[384];
size_t used = 0;
bool overflow = false;
DisplayScreen idleScreen = DisplayScreen::Ready;
uint32_t lastDisplayAt = 0;
uint32_t lastAuthenticatedAt = 0;
const DisplayScreen materialScreens[] = {DisplayScreen::Metal, DisplayScreen::Plastic, DisplayScreen::Paper,
                                         DisplayScreen::General};
// Items this controller dropped per material, and drops it refused (held). Saved in flash.
struct SortCounts {
  uint32_t sorted[channels];
  uint32_t held;
} counts{};
uint32_t countsVersion = 1;
// Idle display alternates "Ready to sort" with the statistics page.
constexpr uint32_t readyPageMs = 9000, statsPageMs = 6000;
bool statsPage = false;
uint32_t pageSince = 0, statsDrawnVersion = 0;

// Touch pages. A tap anywhere moves to the next page; sorting and calibration always take over the
// screen, and a chosen page returns to Status after a minute without a tap.
enum class LcdPage : uint8_t { Status, Stats, Camera, System };
constexpr int lcdPageCount = 4;
const char* const lcdPageNames[] = {"Status", "Statistics", "Live camera", "System"};
enum class Drawn : uint8_t { None, Art, Stats, Camera, System };
LcdPage lcdPage = LcdPage::Status;
Drawn drawn = Drawn::None;
constexpr uint32_t pinnedPageMs = 60000, cameraFrameMs = 350, systemRefreshMs = 2000;
uint32_t pageChosenAt = 0, lastTouchAt = 0, lastTouchPoll = 0, lastFrameAt = 0, systemDrawnAt = 0;
bool touchHeld = false;
// The laptop tells the controller where the ESP32-CAM is (op set_camera); kept in flash.
String cameraUrl;
uint8_t* cameraBuffer = nullptr;
constexpr size_t cameraCapacity = 96 * 1024;
uint32_t cameraFrames = 0;

const char* pageHint(LcdPage page) {
  static char hint[40];
  snprintf(hint, sizeof(hint), "Tap to switch  %d/%d", int(page) + 1, lcdPageCount);
  return hint;
}

void saveCounts() {
  ++countsVersion;
  if (storageReady)
    store.putBytes("counts_v1", &counts, sizeof(counts));
}

String randomId() {
  uint8_t bytes[16];
  esp_fill_random(bytes, sizeof(bytes));
  static const char hex[] = "0123456789abcdef";
  char text[33];
  for (unsigned i = 0; i < sizeof(bytes); ++i) {
    text[2 * i] = hex[bytes[i] >> 4];
    text[2 * i + 1] = hex[bytes[i] & 15];
  }
  text[32] = 0;
  return String(text);
}
void reply(int status, const String& json) {
  api.sendHeader("Cache-Control", "no-store");
  api.send(status, "application/json", json);
}
bool authenticated() {
  const String value = api.header("X-Bin-Key");
  uint8_t diff = 0;
  if (key.length() != 32 || value.length() != 32) {
    reply(403, "{\"error\":\"Invalid pairing key.\"}");
    return false;
  }
  for (unsigned i = 0; i < 32; ++i) diff |= value[i] ^ key[i];
  if (diff) {
    reply(403, "{\"error\":\"Invalid pairing key.\"}");
    return false;
  }
  lastAuthenticatedAt = millis();
  return true;
}
void numberOrNull(JsonVariant field, float value) {
  if (std::isfinite(value))
    field.set(value);
  else
    field.set(nullptr);
}
void nameOrNull(JsonVariant field, int material) {
  if (material >= 0 && material < 4)
    field.set(materials[material]);
  else
    field.set(nullptr);
}
void statusRequest() {
  if (!authenticated())
    return;
  DynamicJsonDocument doc(7168);
  doc["device"] = "campus-bin-s3";
  doc["protocol"] = 1;
  doc["boot"] = bootId;
  doc["configuration_source"] = "arduino";
  doc["routing_revision"] = routingRevision;
  doc["last_seq"] = lastSequence;
  doc["mode"] = settings.calibration || teaching.active ? "calibration" : "auto";
  doc["gate_test_menu"] = teaching.active && serialTest != missing;
  if (teaching.active) {
    JsonObject session = doc.createNestedObject("angle_calibration");
    session["source"] = teaching.web ? "dashboard" : "serial";
    if (teaching.channel == missing) {
      session["channel"] = nullptr;
      session["step"] = "select";
    } else {
      session["channel"] = teaching.channel;
      session["step"] = teaching.web ? "adjust" : teaching.home == missing ? "home" : "open";
    }
  } else
    doc["angle_calibration"] = nullptr;
  const auto motion = Gates::state();
  if (motion.previewChannel >= 0 && teaching.active)
    doc["angle_calibration"]["preview_deg"] = motion.previewDegrees;
  doc["gate"] = motion.phase == Gates::Open ? "open" : motion.phase == Gates::Returning ? "returning" : "idle";
  nameOrNull(doc["active_material"].to<JsonVariant>(), motion.material);
  if (lastDrop.length()) {
    doc["last_id"] = lastDrop;
    doc["last_destination"] = lastDestination;
  } else {
    doc["last_id"] = nullptr;
    doc["last_destination"] = nullptr;
  }
  if (motion.closedId[0])
    doc["last_closed_id"] = motion.closedId;
  else
    doc["last_closed_id"] = nullptr;
  doc["actuator_driver_ready"] = gatesReady;
  doc["gate_open_ms"] = openMilliseconds;
  if (cameraUrl.length())
    doc["camera_url"] = cameraUrl;
  else
    doc["camera_url"] = nullptr;
  doc["lcd_page"] = lcdPageNames[int(lcdPage)];
  JsonObject sortCounts = doc.createNestedObject("counts");
  for (int i = 0; i < channels; ++i)
    sortCounts[materials[i]] = counts.sorted[i];
  sortCounts["held"] = counts.held;
  JsonObject cfg = doc.createNestedObject("settings");
  JsonArray servos = cfg.createNestedArray("servos"), levels = cfg.createNestedArray("levels");
  for (int i = 0; i < 4; ++i) {
    JsonObject s = servos.createNestedObject();
    const auto& p = settings.servos[i];
    nameOrNull(s["material"].to<JsonVariant>(), p.material);
    s["home_deg"] = pulseAngle(p.home);
    s["open_deg"] = pulseAngle(p.open);
    s["angle_source"] = taught[i] ? "confirmed" : "sketch";
    s["enabled"] = gateEnabled(i);  // Installed in HardwareConfig.h and not out of service.
    s["installed"] = gateInstalled(i);
    s["min_deg"] = BinHardware::gates[i].minDeg;
    s["max_deg"] = BinHardware::gates[i].maxDeg;
    if (p.home >= 0)
      s["home_us"] = p.home;
    else
      s["home_us"] = nullptr;
    if (p.open >= 0)
      s["open_us"] = p.open;
    else
      s["open_us"] = nullptr;
    JsonObject l = levels.createNestedObject();
    const auto& range = settings.levels[i];
    nameOrNull(l["material"].to<JsonVariant>(), range.material);
    if (range.empty >= 0)
      l["empty_cm"] = range.empty;
    else
      l["empty_cm"] = nullptr;
    if (range.full >= 0)
      l["full_cm"] = range.full;
    else
      l["full_cm"] = nullptr;
  }
  cfg["full_pct"] = settings.fullPct;
  cfg["gas_delta"] = settings.gasDelta;
  if (settings.gasBaseline >= 0)
    cfg["gas_baseline"] = settings.gasBaseline;
  else
    cfg["gas_baseline"] = nullptr;
  cfg["dht_type"] = settings.dhtType == 11 ? "DHT11" : "DHT22";
  cfg["temp_offset"] = settings.tempOffset;
  cfg["rh_offset"] = settings.rhOffset;
  cfg["temp_high"] = settings.tempHigh;
  cfg["rh_high"] = settings.rhHigh;
  const auto sample = BinSensors::read(settings);
  JsonObject t = doc.createNestedObject("telemetry");
  JsonArray d = t.createNestedArray("distance_cm");
  JsonObject free = t.createNestedObject("available");
  for (int i = 0; i < 4; ++i) {
    if (sample.cm[i] >= 0)
      d.add(sample.cm[i]);
    else
      d.add(nullptr);
    if (sample.freePct[i] >= 0)
      free[materials[i]] = sample.freePct[i];
    else
      free[materials[i]] = nullptr;
  }
  numberOrNull(t["temperature_c"].to<JsonVariant>(), sample.temperature);
  numberOrNull(t["humidity_pct"].to<JsonVariant>(), sample.humidity);
  if (sample.gas >= 0)
    t["gas_raw"] = sample.gas;
  else
    t["gas_raw"] = nullptr;
  t["gas_state"] = sample.gasState;
  String json;
  serializeJson(doc, json);
  reply(200, json);
}

bool intIn(JsonVariantConst v, int low, int high, int& out) {
  if (!v.is<int>())
    return false;
  const int n = v.as<int>();
  if (n < low || n > high)
    return false;
  out = n;
  return true;
}
char calibrationMessage[96];
const char* travelMessage(int ch) {
  snprintf(calibrationMessage, sizeof(calibrationMessage), "Motor %d travel is %d-%d degrees.", ch + 1,
           BinHardware::gates[ch].minDeg, BinHardware::gates[ch].maxDeg);
  return calibrationMessage;
}
const char* outOfService(int ch) {
  snprintf(calibrationMessage, sizeof(calibrationMessage), "Motor %d is out of service and will not move.", ch + 1);
  return calibrationMessage;
}
// Dashboard calibrator: the same rules as the Serial Monitor wizard. Sorting pauses while a
// session is open, every angle stays inside the motor's travel, and two minutes without input
// returns the gate home (pollBinController).
const char* dashboardCalibration(const String& op, JsonObjectConst req) {
  if (teaching.active && !teaching.web)
    return "Gate angle calibration is active in Arduino Serial Monitor.";
  const auto motion = Gates::state();
  int ch;
  if (op == "test_gate") {
    if (teaching.active)
      return "Save or cancel calibration before testing a gate.";
    if (!intIn(req["channel"], 0, channels - 1, ch))
      return "Specify channel 0 to 3.";
    if (!gateEnabled(ch))
      return outOfService(ch);
    if (!gatesReady || serialTest != missing || motion.phase != Gates::Idle)
      return "A gate is already moving.";
    if (!Gates::cycle(ch, missing, settings.servos[ch], nullptr))
      return "Gate driver could not start the test.";
    ++routingRevision;
    serialTest = ch;
    Serial.printf("Dashboard TEST %d: open %d deg for %lu seconds, then closed %d deg.\n", ch + 1,
                  pulseAngle(settings.servos[ch].open), static_cast<unsigned long>(openMilliseconds / 1000),
                  pulseAngle(settings.servos[ch].home));
    return nullptr;
  }
  if (op == "calibrate_start") {
    if (!intIn(req["channel"], 0, channels - 1, ch))
      return "Specify channel 0 to 3.";
    if (!gateEnabled(ch))
      return outOfService(ch);
    if (teaching.active && teaching.channel == ch) {
      teaching.lastInput = millis();
      return nullptr;
    }
    if (teaching.active && teaching.channel != missing && !Gates::endPreview(settings.servos[teaching.channel].home))
      return "Could not return the previous gate home.";
    if (!teaching.active && (!storageReady || !gatesReady || serialTest != missing || motion.phase != Gates::Idle))
      return "Calibration needs an idle gate, a working driver and writable flash.";
    if (!teaching.active) {
      ++routingRevision;
      idleScreen = DisplayScreen::Ready;
    }
    teaching = AngleSession{};
    teaching.active = teaching.web = true;
    teaching.channel = ch;
    teaching.lastInput = millis();
    Serial.printf("Dashboard calibration opened for Gate %d. Sorting paused.\n", ch + 1);
    return nullptr;
  }
  if (!teaching.active || teaching.channel == missing)
    return op == "calibrate_cancel" ? nullptr : "Start calibration for a gate first.";
  ch = teaching.channel;
  teaching.lastInput = millis();
  if (op == "calibrate_preview") {
    int degrees;
    if (!intIn(req["degrees"], 0, 180, degrees))
      return "Specify an angle from 0 to 180.";
    if (!degreesInTravel(ch, degrees))
      return travelMessage(ch);
    if (motion.phase == Gates::Returning)
      return "The gate is returning home. Try again in a moment.";
    return Gates::previewAngle(ch, degrees, settings.servos[ch].home) ? nullptr : "Angle preview unavailable.";
  }
  if (op == "calibrate_save") {
    int home, open;
    if (!intIn(req["home"], 0, 180, home) || !intIn(req["open"], 0, 180, open))
      return "Specify closed and open angles from 0 to 180.";
    ServoSetting next = settings.servos[ch];
    next.home = anglePulse(home);
    next.open = anglePulse(open);
    if (!servoCalibrated(next))
      return "Open must be at least 3 degrees from closed.";
    if (!servoAllowed(ch, next))
      return travelMessage(ch);
    const SavedAngles pair{static_cast<uint8_t>(home), static_cast<uint8_t>(open)};
    if (!storageReady || store.putBytes(angleKeys[ch], &pair, sizeof(pair)) != sizeof(pair))
      return "Could not save angles to flash.";
    taught[ch] = true;
    settings.servos[ch] = next;
    ++routingRevision;
    Serial.printf("Dashboard saved Gate %d: closed %d deg, open %d deg.\n", ch + 1, home, open);
    if (!Gates::endPreview(next.home))
      return "Saved, but the gate could not be commanded home. Press Cancel to retry.";
    endTeaching();
    return nullptr;
  }
  if (op == "calibrate_cancel") {
    if (!Gates::endPreview(settings.servos[ch].home))
      return "Could not command the gate home. Try again.";
    endTeaching();
    Serial.println("Dashboard calibration closed. Saved angles are unchanged.");
    return nullptr;
  }
  return "Unknown calibration step.";
}

const char* operate(JsonObjectConst req, const String& id, int& destinationId) {
  const String op = req["op"] | "";
  if (op.startsWith("calibrate_") || op == "test_gate")
    return dashboardCalibration(op, req);
  if (teaching.active)
    return teaching.web ? "Gate calibration is open on the dashboard."
                        : "Gate angle calibration is active in Arduino Serial Monitor.";
  const auto motion = Gates::state();
  if (op == "display") {
    const String v = req["value"] | "";
    if (v == "Ready")
      idleScreen = DisplayScreen::Ready;
    else if (v == "Checking")
      idleScreen = DisplayScreen::Checking;
    else if (v == "Review")
      idleScreen = DisplayScreen::Review;
    else
      return "Unknown display state.";
    return nullptr;
  }
  if (op == "reset_counts") {
    counts = SortCounts{};
    saveCounts();
    return nullptr;
  }
  if (op == "set_camera") {
    const String url = req["url"] | "";
    if (url.length() < 12 || url.length() > 96 || !url.startsWith("http://") || url.indexOf(' ') >= 0 ||
        !(url.startsWith("http://10.") || url.startsWith("http://192.168.") || url.startsWith("http://172.")))
      return "Send the camera's local http:// snapshot address.";
    if (url != cameraUrl) {
      cameraUrl = url;
      if (storageReady)
        store.putString("camera_url", cameraUrl);
    }
    return nullptr;
  }
  if (motion.phase != Gates::Idle)
    return "A gate is already moving.";
  if (op == "drop") {
    if (!req["routing_revision"].is<uint32_t>() || req["routing_revision"].as<uint32_t>() != routingRevision)
      return "Routing state changed. Clear the sorting area and present the item again.";
    const auto sample = BinSensors::read(settings);
    const int requested = materialId(req["material"] | "");
    const auto plan = destination(settings, sample.freePct, requested);
    if (plan.error) {
      if (requested != missing) {
        ++counts.held;
        saveCounts();
      }
      return plan.error;
    }
    if (!Gates::cycle(plan.servo, plan.destination, settings.servos[plan.servo], id.c_str()))
      return "Gate driver unavailable.";
    ++counts.sorted[plan.destination];
    saveCounts();
    destinationId = plan.destination;
    lastDrop = id;
    lastDestination = materials[destinationId];
    idleScreen = DisplayScreen::Ready;
    return nullptr;
  }
  if (op == "set_service") {
    int gate;
    if (!intIn(req["channel"], 0, channels - 1, gate))
      return "Specify channel 0 to 3.";
    if (!req["in_service"].is<bool>())
      return "Specify in_service as true or false.";
    if (!gateInstalled(gate))
      return "This motor is disabled in HardwareConfig.h.";
    const bool inService = req["in_service"].as<bool>();
    const uint8_t next = inService ? outOfServiceMask & ~(1u << gate) : outOfServiceMask | (1u << gate);
    if (next != outOfServiceMask) {
      if (!storageReady || store.putUChar("service_v1", next) != 1)
        return "Could not save the gate service setting.";
      outOfServiceMask = next;
      ++routingRevision;
      idleScreen = DisplayScreen::Ready;
      Serial.printf("Dashboard: Motor %d %s.\n", gate + 1, inService ? "returned to service" : "taken out of service");
    }
    return nullptr;
  }
  if (op != "assign_servo" && op != "assign_level")
    return "Only compartment assignments can be changed over HTTP.";
  int ch;
  if (!intIn(req["channel"], 0, channels - 1, ch))
    return "Specify channel 0 to 3.";
  if (!req.containsKey("material"))
    return "Specify a material or null to unassign.";
  int material = missing;
  if (!req["material"].isNull()) {
    material = materialId(req["material"] | "");
    if (material == missing)
      return "Unknown material.";
  }
  Config next = settings;
  const bool changed = op == "assign_servo" ? assignMaterial(next.servos, ch, material)
                                            : assignMaterial(next.levels, ch, material);
  if (changed) {
    const auto mappings = materialAssignments(next);
    if (!storageReady || store.putBytes("mapping_v1", &mappings, sizeof(mappings)) != sizeof(mappings))
      return "Could not save compartment assignments.";
    updateReadiness(next);
    settings = next;
    ++routingRevision;
    idleScreen = DisplayScreen::Ready;
  }
  return nullptr;
}
void actionRequest() {
  if (!authenticated())
    return;
  const String body = api.arg("plain");
  if (!body.length() || body.length() > 2048) {
    reply(400, "{\"error\":\"Invalid command size.\"}");
    return;
  }
  DynamicJsonDocument doc(3072);
  if (deserializeJson(doc, body) || !doc.is<JsonObject>() || !doc["id"].is<const char*>() ||
      !doc["op"].is<const char*>()) {
    reply(400, "{\"error\":\"Invalid action JSON.\"}");
    return;
  }
  if (bootId != doc["boot"].as<String>()) {
    reply(409, "{\"error\":\"Boot ID changed. Refresh status.\"}");
    return;
  }
  const String id = doc["id"].as<String>();
  switch (checkId(id.c_str(), lastId.c_str(), lastSequence)) {
    case ReplayDecision::Invalid:
      reply(400, "{\"error\":\"Invalid time-prefixed command ID.\"}");
      return;
    case ReplayDecision::Duplicate:
      reply(lastCode, lastReply);
      return;
    case ReplayDecision::Stale:
      reply(409, "{\"error\":\"Stale action ID. Read last_id for the most recent accepted drop.\"}");
      return;
    case ReplayDecision::Fresh:
      break;
  }
  // Consume conflicts too: a delayed retry of a blocked drop can never move a later item.
  lastSequence = sequenceOf(id.c_str());
  lastId = id;
  int selected = missing;
  const char* error = operate(doc.as<JsonObjectConst>(), id, selected);
  DynamicJsonDocument ack(512);
  ack["id"] = id;
  ack["ok"] = !error;
  if (error)
    ack["error"] = error;
  if (selected >= 0)
    ack["destination"] = materials[selected];
  lastCode = error ? 409 : 200;
  lastReply = "";
  serializeJson(ack, lastReply);
  reply(lastCode, lastReply);
}

struct WifiLogin {
  char ssid[33]{}, password[65]{};
};
void serialInfo(bool pair) {
  DynamicJsonDocument d(512);
  d["device"] = "campus-bin-s3";
  d["boot"] = bootId;
  d["connected"] = WiFi.status() == WL_CONNECTED;
  if (WiFi.status() == WL_CONNECTED) {
    String ip = WiFi.localIP().toString();
    d["ip"] = ip;
    d["url"] = "http://" + ip;
  } else {
    d["ip"] = nullptr;
    d["url"] = nullptr;
  }
  if (pair && key.length() == 32)
    d["key"] = key;
  serializeJson(d, Serial);
  Serial.println();
}

void printAngles() {
  for (int ch = 0; ch < channels; ++ch) {
    const auto& gate = settings.servos[ch];
    Serial.printf("Gate %d: home %d deg, open %d deg (%s). Travel %d-%d deg%s.\n", ch + 1,
                  pulseAngle(gate.home), pulseAngle(gate.open), taught[ch] ? "confirmed" : "sketch default",
                  BinHardware::gates[ch].minDeg, BinHardware::gates[ch].maxDeg,
                  gateEnabled(ch) ? "" : ", OUT OF SERVICE");
  }
}

bool refuseDisabled(int ch) {
  if (gateEnabled(ch))
    return false;
  Serial.printf("Motor %d is out of service and will not move. %s\n", ch + 1,
                gateInstalled(ch) ? "Return it to service on the dashboard." : "It is disabled in HardwareConfig.h.");
  return true;
}

void promptAngle() {
  if (teaching.channel == missing) {
    Serial.print("Which motor do you want to try? Enter");
    for (int ch = 0; ch < channels; ++ch)
      if (gateEnabled(ch))
        Serial.printf(" %d", ch + 1);
    Serial.println(", or DONE to finish.");
    if (teaching.lastSaved != missing)
      Serial.printf("To test Motor %d with the angles you just saved, send TEST once it is home.\n", teaching.lastSaved + 1);
    return;
  }
  const bool home = teaching.home == missing;
  const auto& gate = settings.servos[teaching.channel];
  Serial.printf("Gate %d %s (current %d deg). Enter an angle %d-%d to try, then SAVE or CONFIRM.\n",
                teaching.channel + 1, home ? "HOME" : "OPEN", pulseAngle(home ? gate.home : gate.open),
                BinHardware::gates[teaching.channel].minDeg, BinHardware::gates[teaching.channel].maxDeg);
}

int unsignedInput(const char* text, int maximum) {
  while (*text == ' ') ++text;
  if (!*text) return missing;
  int value = 0;
  while (*text) {
    if (*text < '0' || *text > '9') return missing;
    value = value * 10 + (*text++ - '0');
    if (value > maximum) return missing;
  }
  return value;
}

bool parkPreview() {
  if (Gates::endPreview(settings.servos[teaching.channel].home)) return true;
  Serial.println("Could not command the home position. Sorting is paused. Check the driver, then send CANCEL to retry.");
  teaching.lastInput = millis();
  return false;
}

void endTeaching() {
  teaching = AngleSession{};
  ++routingRevision;
  idleScreen = DisplayScreen::Ready;
}

void cancelTeaching() {
  if (teaching.channel != missing && !parkPreview()) return;
  endTeaching();
  Serial.println("Calibration ended. Previously confirmed pairs remain saved.");
  if (serialTest != missing)
    Serial.println("The current test will finish and return the motor home.");
}

void confirmAngle() {
  const int ch = teaching.channel;
  if (!teaching.saved) {
    if (teaching.tried == missing) {
      Serial.println("Try an angle for this position before confirming it.");
      return;
    }
    if (teaching.home == missing) {
      teaching.home = teaching.tried;
      teaching.tried = missing;
      Serial.printf("Home %d deg selected. The pair is saved after you confirm OPEN.\n", teaching.home);
      promptAngle();
      return;
    }
    ServoSetting next = settings.servos[ch];
    next.home = anglePulse(teaching.home);
    next.open = anglePulse(teaching.tried);
    if (!servoCalibrated(next)) {
      Serial.println("Try an open angle at least 3 degrees from home.");
      return;
    }
    if (!servoAllowed(ch, next)) {
      Serial.printf("Motor %d must stay between %d and %d deg.\n", ch + 1, BinHardware::gates[ch].minDeg,
                    BinHardware::gates[ch].maxDeg);
      return;
    }
    const SavedAngles pair{static_cast<uint8_t>(teaching.home), static_cast<uint8_t>(teaching.tried)};
    if (store.putBytes(angleKeys[ch], &pair, sizeof(pair)) != sizeof(pair)) {
      Serial.println("Could not save angles to flash. Send SAVE to retry or CANCEL.");
      return;
    }
    teaching.saved = taught[ch] = true;
    settings.servos[ch] = next;
    ++routingRevision;
    Serial.printf("Gate %d saved: home %u deg, open %u deg.\n", ch + 1, unsigned(pair.home), unsigned(pair.open));
  }
  // A failed home command must keep sorting paused, even after a successful NVS write.
  if (!parkPreview()) return;
  teaching = AngleSession{};
  teaching.active = true;
  teaching.lastSaved = ch;
  teaching.lastInput = millis();
  promptAngle();
}

void runSerialTest(int ch) {
  if (refuseDisabled(ch))
    return;
  if (!gatesReady || serialTest != missing || Gates::state().phase != Gates::Idle) {
    Serial.println("Gate test unavailable: wait until the gate is home, then send TEST again. Check the driver if it stays unavailable.");
    return;
  }
  const auto& servo = settings.servos[ch];
  if (!Gates::cycle(ch, missing, servo, nullptr)) {
    Serial.println("Gate driver could not start the test. Check the settings and PWM driver.");
    return;
  }
  ++routingRevision;
  serialTest = ch;
  Serial.printf("TEST %d: drop %d us for %lu seconds, then closed %d us. Watch the gate.\n",
                ch + 1, servo.open, static_cast<unsigned long>(openMilliseconds / 1000), servo.home);
  Serial.printf("Motor %d on GPIO %u: open %d deg, home %d deg (%s).\n", ch + 1,
                unsigned(BinHardware::gates[ch].pin), pulseAngle(servo.open), pulseAngle(servo.home),
                taught[ch] ? "saved angles" : "sketch defaults");
}

void serialOperatorCommand(const char* line) {
  String command(line);
  command.trim();
  command.toUpperCase();
  // Inside the wizard TEST replays the last saved pair. From idle it begins angle entry.
  if (!teaching.active && command == "TEST") command = "CALIBRATE";
  const char* cmd = command.c_str();
  if (!strcmp(cmd, "INFO") || !strcmp(cmd, "PAIR")) {
    serialInfo(!strcmp(cmd, "PAIR"));
    return;
  }
  if (!strcmp(cmd, "HELP")) {
    Serial.println("CALIBRATE (choose a motor) or CALIBRATE 1-4 | ANGLE 0-180 | SAVE or CONFIRM | DONE or CANCEL | ANGLES");
    Serial.println("TEST (choose a motor and enter degrees) | TEST at the next motor prompt (cycle the last saved pair) | TEST 1-4 (one saved cycle from idle)");
    Serial.println("INFO | PAIR | WIFI {\"ssid\":\"...\",\"password\":\"...\"}");
    return;
  }
  if (!strcmp(cmd, "ANGLES")) {
    printAngles();
    return;
  }
  if (!strncmp(cmd, "CALIBRATE", 9)) {
    if (teaching.active) {
      Serial.println("Calibration already active. Finish this gate or send CANCEL to start over.");
      promptAngle();
      return;
    }
    const int motor = cmd[9] == ' ' ? unsignedInput(cmd + 10, channels) : missing;
    if (cmd[9] && motor < 1) {
      Serial.println("Use CALIBRATE or CALIBRATE 1 through CALIBRATE 4.");
      return;
    }
    if (motor != missing && refuseDisabled(motor - 1))
      return;
    if (!storageReady || !gatesReady || serialTest != missing || Gates::state().phase != Gates::Idle) {
      Serial.println("Calibration requires an idle gate, a working driver and writable flash.");
      return;
    }
    teaching.active = true;
    teaching.channel = motor == missing ? missing : motor - 1;
    teaching.lastInput = millis();
    ++routingRevision;
    idleScreen = DisplayScreen::Ready;
    Serial.println("Sorting paused. Keep the gate clear and watch the servo while trying angles. CANCEL exits.");
    promptAngle();
    return;
  }
  if (teaching.active && teaching.web) {
    if (!strcmp(cmd, "CANCEL") || !strcmp(cmd, "DONE")) {
      cancelTeaching();
      return;
    }
    Serial.println("Gate calibration is open on the dashboard. Finish it there, or send CANCEL here to close it.");
    return;
  }
  if (teaching.active) {
    if (!strcmp(cmd, "CANCEL") || !strcmp(cmd, "DONE")) {
      cancelTeaching();
      return;
    }
    if (teaching.channel == missing) {
      if (serialTest != missing) {
        Serial.println("Motor test in progress. Wait for the return home or send DONE to leave calibration.");
        return;
      }
      if (!strcmp(cmd, "TEST") && teaching.lastSaved != missing) {
        teaching.lastInput = millis();
        runSerialTest(teaching.lastSaved);
        return;
      }
      const int motor = unsignedInput(cmd, channels);
      teaching.lastInput = millis();
      if (motor >= 1 && !refuseDisabled(motor - 1))
        teaching.channel = motor - 1;
      promptAngle();
      return;
    }
    if (!strcmp(cmd, "SAVE") || !strcmp(cmd, "CONFIRM")) {
      teaching.lastInput = millis();
      confirmAngle();
      return;
    }
    if (teaching.saved) {
      Serial.println("Pair already saved. Send SAVE to retry returning home and continue, or CANCEL.");
      return;
    }
    if (!strncmp(cmd, "TEST", 4)) {
      Serial.println("Finish calibration or send CANCEL before a timed TEST.");
      return;
    }
    const int degrees = unsignedInput(!strncmp(cmd, "ANGLE ", 6) ? cmd + 6 : cmd, 180);
    if (degrees == missing) {
      teaching.tried = missing;
      Serial.println("Enter a whole angle from 0 to 180, SAVE, CONFIRM, or CANCEL.");
      return;
    }
    teaching.lastInput = millis();
    if (!degreesInTravel(teaching.channel, degrees)) {
      teaching.tried = missing;
      Serial.printf("Motor %d travel is %d-%d deg. Enter an angle inside that range.\n", teaching.channel + 1,
                    BinHardware::gates[teaching.channel].minDeg, BinHardware::gates[teaching.channel].maxDeg);
      return;
    }
    if (Gates::state().phase == Gates::Returning) {
      teaching.tried = missing;
      Serial.println("The previous gate is returning home. Wait a moment, then send the angle again.");
      return;
    }
    if (Gates::previewAngle(teaching.channel, degrees, settings.servos[teaching.channel].home)) {
      teaching.tried = degrees;
      Serial.printf("Gate %d commanded to %d deg. Try another angle or send SAVE.\n", teaching.channel + 1, degrees);
    } else {
      teaching.tried = missing;
      Serial.println("Angle preview unavailable. Wait for the gate to settle, then try the angle again.");
    }
    return;
  }
  if (strncmp(cmd, "TEST", 4)) {
    Serial.println("Send TEST to choose a motor and enter angles, or HELP.");
    return;
  }
  const int ch = serialTestChannel(cmd);
  if (ch == missing)
    Serial.println("Use TEST 1, TEST 2, TEST 3 or TEST 4.");
  else
    runSerialTest(ch);
}

void serialCommand(const char* line) {
  if (strncmp(line, "WIFI ", 5)) {
    serialOperatorCommand(line);
    return;
  }
  DynamicJsonDocument d(512);
  if (deserializeJson(d, line + 5) || !d["ssid"].is<const char*>() || !d["password"].is<const char*>()) {
    Serial.println("{\"error\":\"Expected ssid and password strings.\"}");
    return;
  }
  const char* ssid = d["ssid"];
  const char* pass = d["password"];
  const size_t pw = strlen(pass);
  if (!strlen(ssid) || strlen(ssid) > 32 || pw > 64 || (pw && pw < 8)) {
    Serial.println("{\"error\":\"Invalid Wi-Fi credential lengths.\"}");
    return;
  }
  WifiLogin login;
  strlcpy(login.ssid, ssid, sizeof(login.ssid));
  strlcpy(login.password, pass, sizeof(login.password));
  if (!storageReady || store.putBytes("wifi", &login, sizeof(login)) != sizeof(login)) {
    Serial.println("{\"error\":\"Could not persist Wi-Fi settings.\"}");
    return;
  }
  // Credentials never appear in HTTP, serial responses or startup logging.
  WiFi.disconnect(false, false);
  WiFi.begin(login.ssid, login.password);
  haveWifi = true;
  lastConnect = millis();
  Serial.println("{\"ok\":true,\"connecting\":true}");
}
void pollSerial() {
  for (unsigned n = 0; n < 128 && Serial.available(); ++n) {
    char c = Serial.read();
    if (c == '\r')
      continue;
    if (c == '\n') {
      if (overflow)
        Serial.println("{\"error\":\"Serial line too long.\"}");
      else if (used) {
        serialLine[used] = 0;
        serialCommand(serialLine);
      }
      memset(serialLine, 0, sizeof(serialLine));
      used = 0;
      overflow = false;
    } else if (used < sizeof(serialLine) - 1 && !overflow)
      serialLine[used++] = c;
    else
      overflow = true;
  }
}

StationStats currentStats(const BinSensors::Snapshot& sample) {
  StationStats stats;
  for (int i = 0; i < channels; ++i)
    stats.sorted[i] = counts.sorted[i];
  stats.held = counts.held;
  if (std::isfinite(sample.temperature))
    stats.temperatureC = sample.temperature;
  if (std::isfinite(sample.humidity))
    stats.humidityPct = sample.humidity;
  return stats;
}

// One JPEG from the ESP32-CAM snapshot address into cameraBuffer. Blocks for at most about 2 s.
bool fetchCameraFrame(size_t& length) {
  if (!cameraBuffer || !cameraUrl.length() || WiFi.status() != WL_CONNECTED)
    return false;
  HTTPClient http;
  http.setConnectTimeout(1200);
  http.setTimeout(1500);
  if (!http.begin(cameraUrl))
    return false;
  bool ok = false;
  if (http.GET() == 200) {
    const int size = http.getSize();
    WiFiClient* stream = http.getStreamPtr();
    if (size > 0 && size_t(size) <= cameraCapacity && stream) {
      size_t got = 0;
      const uint32_t start = millis();
      while (got < size_t(size) && millis() - start < 2000) {
        const int ready = stream->available();
        if (ready > 0)
          got += stream->readBytes(cameraBuffer + got, std::min(size_t(ready), size_t(size) - got));
        else
          delay(2);
      }
      ok = got == size_t(size);
      length = got;
    }
  }
  http.end();
  return ok;
}

void drawSystemPage(const BinSensors::Snapshot& sample, const char* hint) {
  static const char* const motorLabels[] = {"Motor 1", "Motor 2", "Motor 3", "Motor 4"};
  static char values[9][56];
  const char* labels[9];
  const char* rows[9];
  int n = 0;
  const bool online = WiFi.status() == WL_CONNECTED;
  labels[n] = "Wi-Fi";
  if (online)
    snprintf(values[n], sizeof(values[n]), "%s  (%d dBm)", WiFi.SSID().c_str(), int(WiFi.RSSI()));
  else
    snprintf(values[n], sizeof(values[n]), "Not connected");
  ++n;
  labels[n] = "Address";
  snprintf(values[n], sizeof(values[n]), "%s", online ? WiFi.localIP().toString().c_str() : "-");
  ++n;
  labels[n] = "Sorting";
  snprintf(values[n], sizeof(values[n]), "%s",
           teaching.active ? "Paused while calibrating"
                           : settings.calibration ? "Paused: assign gates and sensors" : "Automatic");
  ++n;
  for (int ch = 0; ch < channels; ++ch, ++n) {
    const auto& gate = settings.servos[ch];
    const int material = gate.material;
    labels[n] = motorLabels[ch];
    snprintf(values[n], sizeof(values[n]), "%s   closed %d / open %d deg%s",
             material >= 0 && material < channels ? materials[material] : "Unassigned", pulseAngle(gate.home),
             pulseAngle(gate.open), gateEnabled(ch) ? "" : "   OUT OF SERVICE");
  }
  labels[n] = "Space left";
  char parts[4][8];
  for (int i = 0; i < channels; ++i) {
    if (sample.freePct[i] >= 0)
      snprintf(parts[i], sizeof(parts[i]), "%d%%", sample.freePct[i]);
    else
      snprintf(parts[i], sizeof(parts[i]), "--");
  }
  snprintf(values[n], sizeof(values[n]), "Metal %s  Plastic %s  Paper %s  General %s", parts[0], parts[1], parts[2],
           parts[3]);
  ++n;
  labels[n] = "Climate";
  char temp[16] = "--", rh[16] = "--";
  if (std::isfinite(sample.temperature))
    snprintf(temp, sizeof(temp), "%.1f C", sample.temperature);
  if (std::isfinite(sample.humidity))
    snprintf(rh, sizeof(rh), "%.0f%%", sample.humidity);
  snprintf(values[n], sizeof(values[n]), "%s   %s humidity   gas %d (%s)", temp, rh, sample.gas, sample.gasState);
  ++n;
  for (int i = 0; i < n; ++i)
    rows[i] = values[i];
  showTextPage("System", labels, rows, n, hint);
}
}  // namespace

void beginBinController() {
  Serial.begin(115200);
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  bootId = randomId();
  storageReady = store.begin("campus-bin", false);
  if (storageReady) {
    Assignments mappings;
    if (store.isKey("mapping_v1")) {
      if (store.getBytesLength("mapping_v1") == sizeof(mappings) &&
          store.getBytes("mapping_v1", &mappings, sizeof(mappings)) == sizeof(mappings))
        restoreAssignments(settings, mappings);
    } else {
      Config legacy;
      if (store.getBytesLength("config") == sizeof(legacy) &&
          store.getBytes("config", &legacy, sizeof(legacy)) == sizeof(legacy) && legacy.format == settings.format)
        restoreAssignments(settings, materialAssignments(legacy));
    }
    outOfServiceMask = store.getUChar("service_v1", 0) & 0x0F;
    if (store.getBytesLength("counts_v1") == sizeof(counts))
      store.getBytes("counts_v1", &counts, sizeof(counts));
    cameraUrl = store.getString("camera_url", "");
    for (int ch = 0; ch < channels; ++ch) {
      SavedAngles pair;
      if (!store.isKey(angleKeys[ch]) || store.getBytesLength(angleKeys[ch]) != sizeof(pair) ||
          store.getBytes(angleKeys[ch], &pair, sizeof(pair)) != sizeof(pair)) continue;
      ServoSetting loaded = settings.servos[ch];
      loaded.home = anglePulse(pair.home);
      loaded.open = anglePulse(pair.open);
      // A pair saved before the travel limits existed falls back to the in-range sketch default.
      if (servoCalibrated(loaded) && pulseInTravel(ch, loaded.home) && pulseInTravel(ch, loaded.open)) {
        settings.servos[ch] = loaded;
        taught[ch] = true;
      }
    }
    key = store.getString("key", "");
    if (key.length() != 32) {
      key = randomId();
      if (store.putString("key", key) != key.length())
        key = "";
    }
    WifiLogin login;
    if (store.getBytesLength("wifi") == sizeof(login) &&
        store.getBytes("wifi", &login, sizeof(login)) == sizeof(login)) {
      login.ssid[32] = 0;
      login.password[64] = 0;
      if (login.ssid[0]) {
        WiFi.begin(login.ssid, login.password);
        haveWifi = true;
        lastConnect = millis();
      }
    }
  }
  gatesReady = Gates::begin();
  BinSensors::begin(settings.dhtType);
  const char* keys[] = {"X-Bin-Key"};
  api.collectHeaders(keys, 1);
  api.on("/api/status", HTTP_GET, statusRequest);
  api.on("/api/action", HTTP_POST, actionRequest);
  api.onNotFound([]() { reply(404, "{\"error\":\"Unknown endpoint.\"}"); });
  api.begin();
  Serial.println("Send TEST to choose a motor and try angles. Send TEST 1 through TEST 4 to cycle a gate at its saved angles.");
}
void pollBinController() {
  if (serialTest != missing && Gates::state().phase == Gates::Idle) {
    Serial.printf("TEST %d: closed pulse issued; cycle complete.\n", serialTest + 1);
    serialTest = missing;
    if (teaching.active) {
      teaching.lastInput = millis();
      promptAngle();
    }
  }
  if (teaching.active && elapsed(millis(), teaching.lastInput, serialSessionTimeoutMs)) {
    Serial.println("Gate calibration timed out after 120 seconds without input.");
    cancelTeaching();
  }
  pollSerial();
  BinSensors::tick();
  api.handleClient();
  const uint32_t now = millis();
  if (haveWifi && WiFi.status() != WL_CONNECTED && now - lastConnect >= 20000) {
    WiFi.reconnect();
    lastConnect = now;
  }
  // A tap anywhere on the touch screen moves to the next page. Resistive panels flicker during one
  // press, so a tap counts only after 3 steady readings (75 ms), and the next one only after the
  // finger has been off the screen for 8 readings (200 ms).
  if (now - lastTouchPoll >= 25) {
    lastTouchPoll = now;
    static uint8_t pressed = 0, released = 0;
    int tx = 0, ty = 0;
    if (readTouch(tx, ty)) {
      released = 0;
      if (pressed < 255)
        ++pressed;
      if (pressed >= 3 && !touchHeld && now - lastTouchAt >= 600) {
        touchHeld = true;
        lastTouchAt = now;
        lcdPage = static_cast<LcdPage>((int(lcdPage) + 1) % lcdPageCount);
        pageChosenAt = now;
        drawn = Drawn::None;
        statsPage = false;
        pageSince = now;
        lastDisplayAt = now - 180;  // Draw the new page on this pass.
      }
    } else {
      pressed = 0;
      if (released < 255)
        ++released;
      if (released >= 8)
        touchHeld = false;
    }
  }
  if (now - lastDisplayAt >= 180) {
    lastDisplayAt = now;
    const auto motion = Gates::state();
    // Camera prompts have no continuing meaning once the paired service stops
    // polling. A physical gate cycle keeps its own screen until its return ends.
    if (!settings.calibration && motion.phase == Gates::Idle && now - lastAuthenticatedAt >= 15000 &&
        (idleScreen == DisplayScreen::Checking || idleScreen == DisplayScreen::Review))
      idleScreen = DisplayScreen::Ready;
    const auto sample = BinSensors::read(settings);
    const auto screen =
        motion.phase != Gates::Idle && motion.material >= 0 ? materialScreens[motion.material] : idleScreen;
    if (lcdPage != LcdPage::Status && elapsed(now, pageChosenAt, pinnedPageMs)) {
      lcdPage = LcdPage::Status;
      drawn = Drawn::None;
    }
    if (lcdPage != LcdPage::Camera && cameraBuffer) {
      free(cameraBuffer);
      cameraBuffer = nullptr;
    }
    // Checking, sorting and calibration always show their screens, whatever page was chosen.
    const bool takeover = screen != DisplayScreen::Ready || motion.phase != Gates::Idle || teaching.active;
    if (takeover || lcdPage == LcdPage::Status) {
      // Status: while nothing is happening, alternate "Ready to sort" with the statistics page.
      if (takeover) {
        statsPage = false;
        pageSince = now;
      } else if (elapsed(now, pageSince, statsPage ? statsPageMs : readyPageMs)) {
        statsPage = !statsPage;
        pageSince = now;
        statsDrawnVersion = 0;
      }
      if (statsPage) {
        if (drawn != Drawn::Stats || statsDrawnVersion != countsVersion) {
          showStatsPage(currentStats(sample));
          statsDrawnVersion = countsVersion;
          drawn = Drawn::Stats;
        }
      } else {
        showDisplay(screen, {sample.freePct[0], sample.freePct[1], sample.freePct[2], sample.freePct[3]});
        drawn = Drawn::Art;
      }
    } else if (lcdPage == LcdPage::Stats) {
      if (drawn != Drawn::Stats || statsDrawnVersion != countsVersion) {
        showStatsPage(currentStats(sample), pageHint(lcdPage));
        statsDrawnVersion = countsVersion;
        drawn = Drawn::Stats;
      }
    } else if (lcdPage == LcdPage::System) {
      if (drawn != Drawn::System || elapsed(now, systemDrawnAt, systemRefreshMs)) {
        drawSystemPage(sample, pageHint(lcdPage));
        systemDrawnAt = now;
        drawn = Drawn::System;
      }
    } else if (drawn != Drawn::Camera || elapsed(now, lastFrameAt, cameraFrameMs)) {
      // Live camera: frames straight from the ESP32-CAM, about 2-3 per second.
      static bool framed = false;
      if (drawn != Drawn::Camera)
        framed = false;
      if (!cameraUrl.length()) {
        if (drawn != Drawn::Camera)
          showMessagePage("Live camera", "Waiting for the camera address", pageHint(lcdPage));
      } else {
        if (!cameraBuffer)
          cameraBuffer = static_cast<uint8_t*>(malloc(cameraCapacity));
        size_t length = 0;
        if (cameraBuffer && fetchCameraFrame(length)) {
          char caption[64];
          snprintf(caption, sizeof(caption), "ESP32-CAM  |  frame %lu", static_cast<unsigned long>(++cameraFrames));
          showCameraFrame(cameraBuffer, length, caption, pageHint(lcdPage), !framed);
          framed = true;
        } else if (!framed && drawn != Drawn::Camera) {
          showMessagePage("Live camera", cameraBuffer ? "Camera not reachable, retrying" : "Not enough memory",
                          pageHint(lcdPage));
        }
      }
      drawn = Drawn::Camera;
      lastFrameAt = millis();
    }
  }
  yield();
}
#endif
