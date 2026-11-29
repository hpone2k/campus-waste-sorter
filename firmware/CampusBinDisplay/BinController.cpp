#include "ControllerBuild.h"
#if !CAMPUS_DISPLAY_DEMO
#include <Arduino.h>
#include <ArduinoJson.h>
#include <Preferences.h>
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
Config settings;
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
bool save(const Config& next) {
  if (!storageReady)
    return false;
  if (!memcmp(&settings, &next, sizeof(next)))
    return true;
  if (store.putBytes("config", &next, sizeof(next)) != sizeof(next))
    return false;
  if (settings.dhtType != next.dhtType)
    BinSensors::selectDht(next.dhtType);
  settings = next;
  return true;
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
  doc["last_seq"] = lastSequence;
  doc["mode"] = settings.calibration ? "calibration" : "auto";
  const auto motion = Gates::state();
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
  if (motion.previewChannel >= 0) {
    doc["preview_channel"] = motion.previewChannel;
    doc["preview_us"] = motion.previewUs;
  } else {
    doc["preview_channel"] = nullptr;
    doc["preview_us"] = nullptr;
  }
  doc["actuator_driver_ready"] = gatesReady;
  JsonObject cfg = doc.createNestedObject("settings");
  JsonArray servos = cfg.createNestedArray("servos"), levels = cfg.createNestedArray("levels");
  for (int i = 0; i < 4; ++i) {
    JsonObject s = servos.createNestedObject();
    const auto& p = settings.servos[i];
    nameOrNull(s["material"].to<JsonVariant>(), p.material);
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
bool floatIn(JsonVariantConst v, float low, float high, float& out) {
  if (!v.is<float>())
    return false;
  const float n = v.as<float>();
  if (!std::isfinite(n) || n < low || n > high)
    return false;
  out = n;
  return true;
}
const char* changeSettings(JsonObjectConst values, Config& next, bool wrapped) {
  bool changed = false;
  for (JsonPairConst pair : values) {
    const String field = pair.key().c_str();
    const auto v = pair.value();
    if (!wrapped && (field == "op" || field == "id" || field == "boot"))
      continue;
    bool ok;
    if (field == "full_pct")
      ok = intIn(v, 1, 100, next.fullPct);
    else if (field == "gas_delta")
      ok = intIn(v, 1, 4095, next.gasDelta);
    else if (field == "temp_offset")
      ok = floatIn(v, -20, 20, next.tempOffset);
    else if (field == "rh_offset")
      ok = floatIn(v, -30, 30, next.rhOffset);
    else if (field == "temp_high")
      ok = floatIn(v, -40, 80, next.tempHigh);
    else if (field == "rh_high")
      ok = floatIn(v, 0, 100, next.rhHigh);
    else if (field == "dht_type") {
      const String kind = v.as<String>();
      ok = kind == "DHT11" || kind == "DHT22";
      if (ok)
        next.dhtType = kind == "DHT11" ? 11 : 22;
    } else
      return "Unknown setting.";
    if (!ok)
      return "Setting value is outside its allowed range.";
    changed = true;
  }
  return changed ? nullptr : "No settings were supplied.";
}

const char* operate(JsonObjectConst req, const String& id, int& destinationId) {
  const String op = req["op"] | "";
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
  if (motion.phase != Gates::Idle)
    return "A gate is already moving.";
  if (op == "drop") {
    const auto sample = BinSensors::read(settings);
    const auto plan = destination(settings, sample.freePct, materialId(req["material"] | ""));
    if (plan.error)
      return plan.error;
    if (!Gates::cycle(plan.servo, plan.destination, settings.servos[plan.servo], id.c_str()))
      return "Gate driver unavailable.";
    destinationId = plan.destination;
    lastDrop = id;
    lastDestination = materials[destinationId];
    idleScreen = DisplayScreen::Ready;
    return nullptr;
  }
  Config next = settings;
  if (op == "mode") {
    const String mode = req["value"] | "";
    if (mode != "calibration" && mode != "auto")
      return "Unknown mode.";
    next.calibration = mode == "calibration";
    if (!save(next))
      return "Could not save settings.";
    Gates::endPreview();
    if (!next.calibration)
      Gates::homeCalibrated(next);
    idleScreen = DisplayScreen::Ready;
    return nullptr;
  }
  if (!settings.calibration)
    return "Switch to calibration mode first.";
  if (op == "settings") {
    const bool wrapped = req.containsKey("settings");
    if (wrapped && !req["settings"].is<JsonObjectConst>())
      return "A settings object is required.";
    const auto error = changeSettings(wrapped ? req["settings"].as<JsonObjectConst>() : req, next, wrapped);
    if (error)
      return error;
  } else if (op == "gas_baseline") {
    const auto s = BinSensors::read(settings);
    if (s.gas < 0 || !strcmp(s.gasState, "Warming up"))
      return "Gas sensor is warming up or unavailable.";
    next.gasBaseline = s.gas;
  } else {
    int ch;
    if (!intIn(req["channel"], 0, 3, ch))
      return "Specify channel 0 to 3.";
    auto& servo = next.servos[ch];
    auto& range = next.levels[ch];
    if (op == "assign_servo" || op == "assign_level") {
      if (!req.containsKey("material"))
        return "Specify a material or null to unassign.";
      int m = missing;
      if (!req["material"].isNull()) {
        m = materialId(req["material"] | "");
        if (m < 0)
          return "Unknown material.";
        int other = op == "assign_servo" ? channelFor(next.servos, m) : channelFor(next.levels, m);
        if (other >= 0 && other != ch)
          return "Unassign the material from its other channel first.";
      }
      if (op == "assign_servo")
        servo.material = m;
      else
        range.material = m;
    } else if (op == "capture_empty" || op == "capture_full") {
      const float cm = BinSensors::read(settings).cm[ch];
      if (!validDistance(cm))
        return "No valid ultrasonic reading on this channel.";
      if (op == "capture_empty")
        range.empty = cm;
      else
        range.full = cm;
      if (range.empty >= 0 && range.full >= 0 && range.empty - range.full < 2)
        return "Empty distance must exceed full distance by at least 2 cm.";
    } else if (op == "test") {
      if (!servoCalibrated(servo))
        return "Teach distinct home and open pulses before testing.";
      return Gates::cycle(ch, servo.material, servo, id.c_str()) ? nullptr : "Gate driver unavailable.";
    } else if (op == "preview" || op == "save_home" || op == "save_open") {
      int us;
      if (!intIn(req["value"], pulseMinimum, pulseMaximum, us))
        return "Pulse must be 500 to 2500 microseconds.";
      if (op == "preview")
        return Gates::preview(ch, us, servo) ? nullptr : "Gate driver unavailable.";
      if (op == "save_home")
        servo.home = us;
      else
        servo.open = us;
      if (pulseValid(servo.home) && pulseValid(servo.open) && !servoCalibrated(servo))
        return "Home and open pulses must differ by at least 25 microseconds.";
    } else
      return "Unknown controller operation.";
  }
  if (!save(next))
    return "Could not persist settings.";
  if (op == "save_home") {
    const int ch = req["channel"].as<int>();
    Gates::savedHome(ch, settings.servos[ch].home);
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
void serialCommand(const char* line) {
  if (!strcmp(line, "INFO") || !strcmp(line, "PAIR")) {
    serialInfo(!strcmp(line, "PAIR"));
    return;
  }
  if (!strcmp(line, "HELP")) {
    Serial.println("INFO | PAIR | WIFI {\"ssid\":\"...\",\"password\":\"...\"}");
    return;
  }
  if (strncmp(line, "WIFI ", 5)) {
    Serial.println("{\"error\":\"Unknown command; use HELP.\"}");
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
}  // namespace

void beginBinController() {
  Serial.begin(115200);
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  bootId = randomId();
  storageReady = store.begin("campus-bin", false);
  if (storageReady) {
    Config saved;
    if (store.getBytesLength("config") == sizeof(saved) &&
        store.getBytes("config", &saved, sizeof(saved)) == sizeof(saved) && saved.format == settings.format)
      settings = saved;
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
  gatesReady = Gates::begin(settings);
  BinSensors::begin(settings.dhtType);
  const char* keys[] = {"X-Bin-Key"};
  api.collectHeaders(keys, 1);
  api.on("/api/status", HTTP_GET, statusRequest);
  api.on("/api/action", HTTP_POST, actionRequest);
  api.onNotFound([]() { reply(404, "{\"error\":\"Unknown endpoint.\"}"); });
  api.begin();
  Serial.println("Campus bin controller ready. Use INFO, WIFI or PAIR.");
}
void pollBinController() {
  pollSerial();
  BinSensors::tick();
  api.handleClient();
  const uint32_t now = millis();
  if (haveWifi && WiFi.status() != WL_CONNECTED && now - lastConnect >= 20000) {
    WiFi.reconnect();
    lastConnect = now;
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
    showDisplay(screen, {sample.freePct[0], sample.freePct[1], sample.freePct[2], sample.freePct[3]});
  }
  yield();
}
#endif
