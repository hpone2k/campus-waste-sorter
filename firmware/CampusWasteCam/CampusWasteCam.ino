// AI Thinker ESP32-CAM pin assignment from Espressif's CameraWebServer example.
#include <WiFi.h>
#include <Preferences.h>
#include <esp_camera.h>
#include <esp_http_server.h>
#include <esp_random.h>
#include <esp_rom_crc.h>
#include "FrameStamp.h"

static bool cameraReady = false;
static bool apReady = false;
static bool serversReady = false;
struct StationSettings { char ssid[33]; char password[64]; };
static StationSettings station = {};
static uint32_t stationAttempt = 0;
static constexpr uint32_t CONTROL_BAUD = 460800;
static constexpr uint32_t FAST_BAUD = 1500000;
static constexpr uint32_t BACKUP_BAUD = 921600;
static bool fastSerial = false;
static uint32_t lastSerialRequest = 0;
static char apPassword[17];
static uint64_t bootId;
static httpd_handle_t snapshotServer, streamServer;

static void printCameraInfo() {
  sensor_t *sensor = esp_camera_sensor_get();
  if (cameraReady && sensor) {
    const auto *info = esp_camera_sensor_get_info(&sensor->id);
    Serial.printf("CampusWasteCam/1 camera=%s PID=0x%04x fast=%u\n",
                  info ? info->name : "unknown", (unsigned)sensor->id.PID, FAST_BAUD);
  } else {
    Serial.println("CampusWasteCam/1 camera=unavailable");
  }
}

static esp_err_t capture(httpd_req_t *req) {
  camera_fb_t *frame = esp_camera_fb_get();
  if (!frame) {
    httpd_resp_set_status(req, "503 Service Unavailable");
    return httpd_resp_sendstr(req, "Frame unavailable");
  }
  httpd_resp_set_type(req, "image/jpeg");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  FrameStamp stamp;
  if (formatFrameStamp(stamp, bootId, frame->timestamp.tv_sec, frame->timestamp.tv_usec)) {
    httpd_resp_set_hdr(req, "X-Frame-Id", stamp.id);
    httpd_resp_set_hdr(req, "X-Frame-Timestamp", stamp.micros);
  }
  esp_err_t result = httpd_resp_send(req, (const char *)frame->buf, frame->len);
  esp_camera_fb_return(frame);
  return result;
}

static esp_err_t stream(httpd_req_t *req) {
  httpd_resp_set_type(req, "multipart/x-mixed-replace; boundary=frame");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  for (;;) {
    camera_fb_t *frame = esp_camera_fb_get();
    if (!frame) return ESP_FAIL;
    FrameStamp stamp;
    const bool stamped = formatFrameStamp(stamp, bootId, frame->timestamp.tv_sec, frame->timestamp.tv_usec);
    char header[192];
    int length = snprintf(header, sizeof(header),
      "\r\n--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %u\r\n", (unsigned)frame->len);
    if (stamped) {
      length += snprintf(header + length, sizeof(header) - length,
        "X-Frame-Id: %s\r\nX-Frame-Timestamp: %s\r\n", stamp.id, stamp.micros);
    }
    if (length < 0 || (size_t)length + 2 > sizeof(header)) {
      esp_camera_fb_return(frame);
      return ESP_FAIL;
    }
    header[length++] = '\r';
    header[length++] = '\n';
    esp_err_t result = httpd_resp_send_chunk(req, header, length);
    if (result == ESP_OK) result = httpd_resp_send_chunk(req, (const char *)frame->buf, frame->len);
    esp_camera_fb_return(frame);
    if (result != ESP_OK) return result;
    delay(70);
  }
}

static esp_err_t serviceInfo(httpd_req_t *req) {
  char json[384];
  const int length = snprintf(json, sizeof(json),
    "{\"service\":\"campus-waste-cam\",\"protocol_version\":2,\"boot_id\":\"%016" PRIx64
    "\",\"camera_ready\":%s,\"station_connected\":%s,\"capture\":\"/capture\","
    "\"stream_port\":81,\"stream_path\":\"/stream\",\"frame_id_header\":\"X-Frame-Id\","
    "\"timestamp_header\":\"X-Frame-Timestamp\",\"timestamp_unit\":\"microseconds_since_boot\"}",
    bootId, cameraReady ? "true" : "false", WiFi.status() == WL_CONNECTED ? "true" : "false");
  httpd_resp_set_type(req, "application/json");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  return httpd_resp_send(req, json, length);
}

static bool serve(httpd_handle_t *server, uint16_t port, const char *path,
                  esp_err_t (*handler)(httpd_req_t *)) {
  httpd_config_t config = HTTPD_DEFAULT_CONFIG();
  config.server_port = port;
  config.ctrl_port += port - 80;
  config.lru_purge_enable = true;
  config.send_wait_timeout = 3;
  if (httpd_start(server, &config) != ESP_OK) return false;
  httpd_uri_t uri = {};
  uri.uri = path;
  uri.method = HTTP_GET;
  uri.handler = handler;
  return httpd_register_uri_handler(*server, &uri) == ESP_OK;
}

static bool startServers() {
  if (!serversReady) {
    // Wi-Fi is active here and supplies entropy for the per-boot identifier.
    if (!bootId) bootId = ((uint64_t)esp_random() << 32) | esp_random();
    serversReady = serve(&snapshotServer, 80, "/capture", capture) &&
                   serve(&streamServer, 81, "/stream", stream);
    if (serversReady) {
      httpd_uri_t info = {};
      info.uri = "/status";
      info.method = HTTP_GET;
      info.handler = serviceInfo;
      serversReady = httpd_register_uri_handler(snapshotServer, &info) == ESP_OK;
    }
    if (!serversReady) {
      if (snapshotServer) { httpd_stop(snapshotServer); snapshotServer = nullptr; }
      if (streamServer) { httpd_stop(streamServer); streamServer = nullptr; }
    }
  }
  return serversReady;
}

static void startStation() {
  WiFi.mode(apReady ? WIFI_AP_STA : WIFI_STA);
  WiFi.setSleep(false);
  WiFi.setAutoReconnect(true);
  WiFi.begin(station.ssid, station.password);
  stationAttempt = millis();
}

static void provisionStation(char *ssid) {
  char *password = strchr(ssid, '\t');
  if (!password) { Serial.println("ERR Wi-Fi settings"); return; }
  *password++ = 0;
  if (!strlen(ssid) || strlen(ssid) > 32 || strlen(password) < 8 || strlen(password) > 63) {
    Serial.println("ERR Wi-Fi settings"); return;
  }
  StationSettings next = {};
  strlcpy(next.ssid, ssid, sizeof(next.ssid));
  strlcpy(next.password, password, sizeof(next.password));
  if (memcmp(&next, &station, sizeof(next)) != 0) {
    Preferences store;
    if (!store.begin("campuscam", false) || store.putBytes("station", &next, sizeof(next)) != sizeof(next)) {
      Serial.println("ERR Wi-Fi settings storage"); return;
    }
    store.end();
    station = next;
    startStation();
  }
  Serial.println("CW1 JOINING");
}

static void startHotspot() {
  if (!apReady) {
    snprintf(apPassword, sizeof(apPassword), "%08lx%08lx",
             (unsigned long)esp_random(), (unsigned long)esp_random());
    WiFi.mode(station.ssid[0] ? WIFI_AP_STA : WIFI_AP);
    apReady = WiFi.softAP("CampusWaste-Cam", apPassword) && startServers();
    if (!apReady) {
      WiFi.softAPdisconnect(false);
      Serial.println("ERR hotspot initialization failed");
      return;
    }
  }
  Serial.printf("WiFi: CampusWaste-Cam  Password: %s\n", apPassword);
  Serial.printf("Snapshot: http://%s/capture\n", WiFi.softAPIP().toString().c_str());
  Serial.printf("Stream: http://%s:81/stream\n", WiFi.softAPIP().toString().c_str());
}

void setup() {
  Serial.begin(CONTROL_BAUD);
  camera_config_t c = {};
  c.ledc_channel = LEDC_CHANNEL_0;
  c.ledc_timer = LEDC_TIMER_0;
  c.pin_d0 = 5; c.pin_d1 = 18; c.pin_d2 = 19; c.pin_d3 = 21;
  c.pin_d4 = 36; c.pin_d5 = 39; c.pin_d6 = 34; c.pin_d7 = 35;
  c.pin_xclk = 0; c.pin_pclk = 22; c.pin_vsync = 25; c.pin_href = 23;
  c.pin_sccb_sda = 26; c.pin_sccb_scl = 27; c.pin_pwdn = 32; c.pin_reset = -1;
  c.xclk_freq_hz = 20000000;
  c.pixel_format = PIXFORMAT_JPEG;
  const bool hasPsram = psramFound();
  c.frame_size = hasPsram ? FRAMESIZE_VGA : FRAMESIZE_QVGA;
  c.jpeg_quality = 12;
  c.fb_count = hasPsram ? 2 : 1;
  c.grab_mode = hasPsram ? CAMERA_GRAB_LATEST : CAMERA_GRAB_WHEN_EMPTY;
  c.fb_location = hasPsram ? CAMERA_FB_IN_PSRAM : CAMERA_FB_IN_DRAM;
  esp_err_t result = esp_camera_init(&c);
  cameraReady = result == ESP_OK;
  if (cameraReady) {
    sensor_t *sensor = esp_camera_sensor_get();
    if (sensor && sensor->id.PID == OV3660_PID) {
      // Espressif's CameraWebServer defaults for the OV3660.
      sensor->set_vflip(sensor, 1);
      sensor->set_brightness(sensor, 1);
      sensor->set_saturation(sensor, -2);
    }
    printCameraInfo();
    WiFi.persistent(false);
    WiFi.setHostname("campus-waste-cam");
    Preferences store;
    if (store.begin("campuscam", true)) {
      if (store.getBytesLength("station") == sizeof(station)) {
        store.getBytes("station", &station, sizeof(station));
        station.ssid[32] = 0;
        station.password[63] = 0;
      }
      store.end();
    }
    if (station.ssid[0]) startStation();
  } else {
    Serial.printf("CampusWasteCam/1 camera=failed (0x%x)\n", result);
  }
}

void loop() {
  static char command[112];
  static size_t length = 0;
  if (station.ssid[0] && !serversReady && WiFi.status() == WL_CONNECTED &&
      millis() - stationAttempt >= 1000) {
    stationAttempt = millis();
    startServers();
  }
  if (station.ssid[0] && WiFi.status() != WL_CONNECTED && millis() - stationAttempt >= 15000) {
    stationAttempt = millis();
    WiFi.reconnect();
  }
  if (fastSerial && millis() - lastSerialRequest > 3500) {
    Serial.flush(true);
    Serial.updateBaudRate(CONTROL_BAUD);
    fastSerial = false;
    length = 0;
  }
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c != '\n') {
      if (length < sizeof(command) - 1) command[length++] = c;
      continue;
    }
    command[length] = 0;
    length = 0;
    if (strcmp(command, "PING") == 0) {
      lastSerialRequest = millis();
      Serial.println(cameraReady ? "CW1 READY" : "CW1 CAMERA_FAILED");
    } else if (strcmp(command, "INFO") == 0) {
      printCameraInfo();
    } else if (!cameraReady) {
      Serial.println("ERR camera initialization failed");
    } else if (strncmp(command, "JOIN\t", 5) == 0) {
      provisionStation(command + 5);
      memset(command, 0, sizeof(command));
    } else if (strcmp(command, "NET") == 0) {
      const bool online = WiFi.status() == WL_CONNECTED && serversReady;
      Serial.printf("CW1 NET %s %s\n", WiFi.macAddress().c_str(),
                    online ? WiFi.localIP().toString().c_str() : "0.0.0.0");
    } else if (!fastSerial && (strcmp(command, "FAST") == 0 || strcmp(command, "FAST921") == 0)) {
      const uint32_t rate = strcmp(command, "FAST921") == 0 ? BACKUP_BAUD : FAST_BAUD;
      Serial.printf("CW1 BAUD %u\n", rate);
      Serial.flush(true);
      Serial.updateBaudRate(rate);
      fastSerial = true;
      lastSerialRequest = millis();
    } else if (strcmp(command, "SLOW") == 0 && fastSerial) {
      Serial.flush(true);
      Serial.updateBaudRate(CONTROL_BAUD);
      fastSerial = false;
    } else if (strcmp(command, "SNAP") == 0) {
      camera_fb_t *frame = esp_camera_fb_get();
      if (!frame) { Serial.println("ERR frame unavailable"); continue; }
      if (fastSerial) {
        const uint32_t checksum = esp_rom_crc32_le(0, frame->buf, frame->len);
        Serial.printf("JPEG %u %08x\n", (unsigned)frame->len, (unsigned)checksum);
      } else {
        Serial.printf("JPEG %u\n", (unsigned)frame->len);
      }
      if (fastSerial) {
        // Let the CH340 service its USB receive buffers between UART bursts.
        for (size_t offset = 0; offset < frame->len; offset += 256) {
          const size_t count = min((size_t)256, frame->len - offset);
          Serial.write(frame->buf + offset, count);
          Serial.flush(true);
          delayMicroseconds(150);
        }
      } else {
        Serial.write(frame->buf, frame->len);
      }
      esp_camera_fb_return(frame);
      lastSerialRequest = millis();
    } else if (strcmp(command, "WIFI") == 0) {
      startHotspot();
    }
  }
  delay(1);
}
