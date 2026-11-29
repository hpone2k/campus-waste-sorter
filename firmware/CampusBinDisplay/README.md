# Campus bin controller

This sketch runs station B01's four MG90S gates, four HC-SR04 level sensors, DHT temperature/humidity sensor, MQ-3 analog input and 480 × 320 ST7796 display on an ESP32-S3. The ESP32-CAM supplies images separately. The board starts in calibration mode on first use. [Wiring](../ESP32-S3-pinout.md) · [Display preview](../display-art/preview.png)

## Build and connect

The B01 controller identified on COM6 is an **ESP32-S3 with 16 MB flash**. For its CP210x USB serial connector, select **ESP32S3 Dev Module** from the Espressif package, **Flash Size → 16MB (128Mb)**, **Partition Scheme → Minimal SPIFFS (1.9MB APP with OTA/128KB SPIFFS)** and **USB CDC On Boot → Disabled**. The first Verify builds the display and network libraries and can take several minutes before Arduino starts the USB transfer.

Use Arduino-ESP32 3.x, **LovyanGFX**, **ArduinoJson**, **DHT sensor library** by Adafruit and **Adafruit Unified Sensor**. Select the S3 board that matches the hardware. Enable USB CDC on boot if using the board’s native USB serial connector. The default build includes the controller. Building with `-DCAMPUS_DISPLAY_DEMO=1` selects the original seven-screen, display-only demonstration with sample space readings.

For a generic **ESP32S3 Dev Module with 4 MB flash**, the tested Arduino-ESP32 3.3.5 configuration is **Flash Size → 4MB (32Mb)** and **Partition Scheme → Minimal SPIFFS (1.9MB APP with OTA/128KB SPIFFS)**. The Arduino CLI board identifier is `esp32:esp32:esp32s3:FlashSize=4M,PartitionScheme=min_spiffs`. The complete controller uses **1,305,755 of 1,966,080 application bytes** (66%) and 47,704 bytes of global RAM. The default partition also compiled at 1,305,723 of 1,310,720 bytes, leaving just 4,997 bytes. Check the module's flash capacity before choosing the board settings.

On Windows, plug the programmed S3 into the laptop and run `.\Pair-BinController.ps1 -Port COM9` from the project root, replacing COM9 with the S3's port. The [pairing helper](../../Pair-BinController.ps1) verifies the board identity, joins it to the project hotspot and pairs it with the local dashboard.

For manual pairing, open the S3’s serial monitor at **115200 baud** with newline endings. Connect the board to the same reachable 2.4 GHz network used by the laptop.

| Serial line | Response |
| --- | --- |
| `WIFI {"ssid":"network name","password":"network password"}` | Saves the network and starts connecting |
| `INFO` | Reports connection state, address and boot identifier |
| `PAIR` | Returns the controller URL and secret key to enter in the dashboard’s controller setup |

Network settings, pairing key, calibration and operating mode survive a restart. The board retries a lost Wi-Fi connection. If DHCP assigns the board a different address, rerun the pairing helper to update the laptop. Keep the pairing key on the laptop and keep the local HTTP interface on a trusted private network.

## Commission one physical station

1. Supply the servos with their external regulated rail and share ground with the S3. Level-convert all four ultrasonic ECHO signals. Use 3.3 V on the DHT data pull-up. Keep linkages unloaded while establishing initial pulse limits.
2. Enter calibration mode. Select a physical servo and preview small pulse adjustments around its safe neutral position. Save its closed/home position and its open position. The settings accept **500–2500 µs**, with at least **25 µs** between the two positions. The mechanism determines which values are safe. Preview ramps toward the requested pulse. Five seconds after the last preview, it returns to a saved home pulse or detaches if home is unknown. A test moves only that channel and returns home locally.
3. Assign the observed servo to its material. Repeat for all four gates. Assign the four ultrasonic channels separately by physical compartment. To exchange two assignments, unassign one first. The board starts with all assignments unknown.
4. Capture each sensor’s **empty** reading, then capture its **full** reference with a flat target at the service limit. Empty must be at least 2 cm farther than full. The board triggers one sensor at a time, at least 65 ms apart. It reports a median of up to five readings and requires at least three valid echoes. Two missed echoes or 1.5 seconds without a valid update clear that reading. The display shows available space. At the default 95% fullness limit, **5% available** counts as full.
5. Select the installed DHT11 or DHT22. The default is DHT22. Whole-bin temperature and air humidity update every 2.5 seconds. After sensor conditioning in accordance with its datasheet, capture an MQ-3 clean-air reference. The first three minutes after each power-up are marked **Warming up**. The gas delta is measured in 12-bit ADC counts above that reference. This is a relative alcohol-vapor signal. [MQ-3B manufacturer specification](https://www.winsen-sensor.com/d/files/manual/mq-3b.pdf)
6. Switch to automatic mode. A drop needs a calibrated assigned servo and a current calibrated level for the selected destination. A full Plastic compartment can divert to General waste if General has room and a calibrated gate. A full destination of another material, a missing reading or a busy gate blocks the drop.

The S3 commands the gate open for four seconds, commands home, then allows 700 ms for return before accepting another drop. This timing runs independently of HTTP, the display and the laptop. The controller reports its commanded motion. Direct proof of physical closure or item passage would require a feedback sensor. If the laptop stops contacting the S3 for 15 seconds, an idle controller in automatic mode clears a stale Checking or Review screen.

A failed DHT reading or a missing ultrasonic echo clears the affected measurement. The MQ-3 analog line can still return an ADC value with the module disconnected. Confirm the module is connected and producing a responsive signal when setting its baseline.

## Local HTTP protocol

Both endpoints require the `X-Bin-Key` header. `GET /api/status` returns protocol version 1, boot ID, mode, gate state, last accepted drop, sequence watermark, settings and telemetry. Unavailable measurements serialize as JSON null.

`POST /api/action` accepts JSON with `op`, `boot` and `id`. The ID is a strictly increasing decimal microsecond sequence, a hyphen and a unique suffix, up to 63 characters total. Repeating the most recent request returns the same acknowledgement. An older sequence or boot ID is rejected. When a connection drops after a command, the bridge can compare `last_id` and `last_destination` to recover the most recent accepted drop. `last_closed_id` identifies the most recent drop or test to finish its timed return. `last_seq` includes consumed business conflicts, so retrying a previously blocked action cannot open a later item’s gate.

| Operation | Fields |
| --- | --- |
| `mode` | `value` is `calibration` or `auto` |
| `preview`, `save_home`, `save_open` | Zero-based `channel`, `value` in microseconds |
| `test`, `capture_empty`, `capture_full` | Zero-based `channel` |
| `assign_servo`, `assign_level` | Zero-based `channel` and `material`, or null to unassign |
| `gas_baseline` | Captures the current onboard reading |
| `settings` | A `settings` object containing just the changed fields |
| `drop` | `material` is Metal, Plastic, Paper or General waste |
| `display` | `value` is Ready, Checking or Review; an active gate temporarily takes display priority |

The accepted settings ranges are `full_pct` 1–100, `gas_delta` 1–4095, `temp_offset` −20 to +20 °C, `rh_offset` −30 to +30 %RH, `temp_high` −40 to +80 °C, `rh_high` 0–100 %RH, and `dht_type` DHT11 or DHT22. The temperature and humidity upper limits are available to the dashboard for alerts.

The firmware decision tests are in [bin_logic_test.cpp](../tests/bin_logic_test.cpp). Compile with a native C++17 compiler and run the executable. Display JPEGs and glyphs are embedded in flash and can be regenerated with [render.py](../display-art/render.py).
