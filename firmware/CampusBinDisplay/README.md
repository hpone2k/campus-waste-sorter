# Campus bin controller

This sketch runs station B01's four MG90S gates, four HC-SR04 level sensors, DHT temperature/humidity sensor, MQ-3 analog input and 480 × 320 ST7796 display on an ESP32-S3. The ESP32-CAM supplies images separately. On first use, assign the four gates and four ultrasonic sensors to their compartments in the dashboard. [Wiring](../ESP32-S3-pinout.md) · [Display preview](../display-art/preview.png)

## Motor plan (B01)

| Motor | GPIO | Material (assign in dashboard) | Travel |
| --- | ---: | --- | --- |
| 1 | 15 | Paper | 0–180° |
| 2 | 16 | General waste (repaired) | 0–180° |
| 3 | 17 | Plastic | 0–180° |
| 4 | 18 | Metal (cans) | 0–180° |

**Out of service.** Under **Compartment assignments**, each gate has **Take out of service** / **Return to service**. An out-of-service gate never moves: its material's items are held, it cannot be calibrated or tested, and a full Plastic compartment holds the item instead of diverting to it. The controller saves this choice across restarts. `enabled = false` in [HardwareConfig.h](HardwareConfig.h) removes a motor permanently.

**Travel.** `minDeg`/`maxDeg` in [HardwareConfig.h](HardwareConfig.h) limit each motor (all 0–180° now). Calibration rejects angles outside a motor's travel, and a saved pair outside it is ignored at boot.

### Station control page

`http://127.0.0.1:8765/station.html` (also linked as **Station control** in the dashboard menu) gathers testing and operation in one page: system status, sorting statistics per material (saved in `vision/.runtime/sort-stats.json`), compartment fill, temperature, humidity and gas, the live camera with its current detection and 3-second decision, and one card per motor to reassign its material, test it, calibrate it inline or take it out of service. It also has material routing tests, **Test all in-service motors**, fill-sensor reassignment and an event log.

### Touch screen pages

The XPT2046 touch panel (T_CS GPIO 39, T_IRQ GPIO 40) switches pages: **tap anywhere** for the next one. **Status** (the normal screens, alternating with statistics while idle), **Statistics**, **Live camera** (the S3 fetches JPEGs from the ESP32-CAM at about 2–3 frames per second; the laptop sends it the camera address) and **System** (Wi-Fi, address, sorting mode, each motor's material/angles/service state, space left, climate). Checking, sorting and calibration always take over the screen. A chosen page returns to Status after 60 s without a tap. While the Live camera page is open the camera serves two viewers, so the laptop's frame rate can drop a little.

### Statistics on the bin display

While the bin is idle, its LCD alternates between **Ready to sort** (9 s) and a **Sorting statistics** page (6 s): total items sorted, a bar and count per material, items held, and temperature/humidity when the DHT reads. The controller counts its own drops (refused drops count as held) and keeps them in flash, so the page works without the laptop. Checking, sorting and calibration show their usual screens. **Reset counts** on Station control clears these counts and the laptop's statistics together.

### Dashboard gate calibrator and smooth motion

**Hardware settings → Gate calibration** on the dashboard picks a motor, moves it live with a slider (limited to that motor's travel), marks the closed and open points and saves them to the controller. Sorting uses those saved points for every open and close. **Test open and close** runs one open-and-close cycle. Sorting pauses while a session is open; two minutes without input returns the gate home. Serial Monitor calibration still works, but only one session can be open at a time.

Every move (sorting, tests and calibration previews) glides at `gateSpeedDegPerSec` (default 90°/s) in [HardwareConfig.h](HardwareConfig.h) instead of snapping. Each gate stays open for `gateOpenMilliseconds` (default 6 s) in [HardwareConfig.h](HardwareConfig.h), counted from the open command; it always finishes its glide first. The dashboards read this value from the controller.

### Wi-Fi

Run `.\Set-StationWiFi.ps1 -Ssid 'network name'` with the camera's USB base (COM5) and the S3 (COM10) plugged in and the laptop already on that 2.4 GHz network. A password window opens. The script moves both boards, re-pairs the controller with the dashboard, saves the camera address and stops the old laptop hotspot.

## Build and connect

B01 has a **16 MB ESP32-S3**. Select **ESP32S3 Dev Module**, **Flash Size → 16MB (128Mb)** and **Partition Scheme → Minimal SPIFFS (1.9MB APP with OTA/128KB SPIFFS)**. For its native USB connector (COM10 on this laptop), select **USB Mode → Hardware CDC and JTAG** and **USB CDC On Boot → Enabled**. For the CP210x UART connector, use **USB CDC On Boot → Disabled**. The first Verify builds the display and network libraries and can take several minutes before Arduino starts the USB transfer.

Use Arduino-ESP32 3.x, **LovyanGFX**, **ArduinoJson**, **DHT sensor library** by Adafruit and **Adafruit Unified Sensor**. Select the S3 board that matches the hardware. Enable USB CDC on boot if using the board’s native USB serial connector. The default build includes the controller. Building with `-DCAMPUS_DISPLAY_DEMO=1` selects the original seven-screen, display-only demonstration with sample space readings.

For a 4 MB ESP32-S3, choose **4MB (32Mb)** and **Minimal SPIFFS** to give the application approximately 1.9 MB.

On Windows, plug the programmed S3 into the laptop and run `.\Pair-BinController.ps1 -Port COM10` from the project root, replacing COM10 with the S3's port. The [pairing helper](../../Pair-BinController.ps1) verifies the board identity, joins it to the project hotspot and pairs it with the local dashboard.

For manual pairing, open the S3’s serial monitor at **115200 baud** with newline endings. Connect the board to the same reachable 2.4 GHz network used by the laptop.

| Serial line | Response |
| --- | --- |
| `WIFI {"ssid":"network name","password":"network password"}` | Saves the network and starts connecting |
| `INFO` | Reports connection state, address and boot identifier |
| `TEST` | Asks for a motor number, then a whole angle inside that motor's travel. Each angle moves that motor. Send `SAVE` for home and again for open. |
| `TEST 1` through `TEST 4` | Opens the selected gate for the configured open time (6 s) and commands its configured home position. |
| `CALIBRATE` or `CALIBRATE 3` | Choose motor 1–4, or begin directly at Gate 3. Type an angle to move that motor. |
| `ANGLES` | Lists the effective home and open positions for the four gates. |
| `PAIR` | Returns the controller URL and secret key to enter in the dashboard’s controller setup |

The controller stores network settings, its pairing key and material assignments in flash. A confirmed angle pair overrides that gate’s sketch defaults and survives normal uploads that preserve NVS. The sketch supplies sensor parameters and gate defaults. The board retries a lost Wi-Fi connection. If DHCP assigns the board a different address, rerun the pairing helper to update the laptop. Keep the pairing key on the laptop and keep the local HTTP interface on a trusted private network.

## Commission one physical station

1. Supply the servos with their external regulated rail and share ground with the S3. Level-convert all four ultrasonic ECHO signals. Use 3.3 V on the DHT data pull-up. Keep linkages unloaded while establishing initial pulse limits.
2. Enter the empty and full echo distances in centimetres for each ultrasonic sensor. Measure from the sensor face to the bottom and to the intended full level. The empty distance must exceed the full distance by at least 2 cm. Set the installed DHT model, the fullness threshold and the MQ-3 clean-air ADC baseline in the same file, then upload. A negative baseline leaves the gas level uncalibrated. [Arduino hardware settings](HardwareConfig.h)
3. Open **Serial Monitor** at **115200 baud** and choose **Newline**. With the chute clear, send `TEST`, then enter the motor number from `1` to `4`. The monitor shows that gate’s current home angle.
4. Enter a whole number from 0 to 180 to preview that angle. Try small changes until the gate sits closed, then send `SAVE`. Repeat for open and send `SAVE` again. The controller stores the two angles together, commands the gate home and asks which motor to calibrate next. At that prompt, `TEST` cycles the most recently saved motor once. Enter another motor number, or send `DONE` to finish and `ANGLES` to review. `CONFIRM` also accepts an angle. `CANCEL` or two minutes of inactivity ends calibration and preserves the last saved pair. The MG90S has no position feedback, so use the gate’s movement to judge each angle.
5. In **Hardware** on the dashboard, select a material for each gate and each ultrasonic sensor and save each selection. You can pair different gate and sensor channel numbers for the same compartment. Choosing a material already in use swaps the two assignments within that group.
6. Once all eight assignments are complete, clear the sorting area and present one item for the 3-second camera check. The controller requires a valid live level at the destination. A full Plastic compartment can divert to General waste when it has room. Missing readings or a full destination hold the item.

The S3 opens the gate for the configured open time (6 s), glides it home, then allows 700 ms to settle before accepting another drop. This timing runs independently of HTTP, the display and the laptop. The controller reports its commanded motion. Direct proof of physical closure or item passage would require a feedback sensor. If the laptop stops contacting the S3 for 15 seconds, an idle controller in automatic mode clears a stale Checking or Review screen.

A failed DHT reading or a missing ultrasonic echo clears the affected measurement. The MQ-3 analog line can still return an ADC value with the module disconnected. Confirm the module is connected and producing a responsive signal when setting its baseline.

## Local HTTP protocol

Both endpoints require the `X-Bin-Key` header. `GET /api/status` returns protocol version 1, boot ID, mode, gate state, last accepted drop, sequence watermark, settings and telemetry. The assignment firmware identifies itself with `configuration_source: "arduino"` and exposes a boot-scoped `routing_revision`. The revision changes when routing must restart, including assignment edits, serial gate tests and angle calibration sessions. Clear the sorting area and present a new item before the next automatic drop. Unavailable measurements serialize as JSON null.

`POST /api/action` accepts JSON with `op`, `boot` and `id`. The ID is a strictly increasing decimal microsecond sequence, a hyphen and a unique suffix, up to 63 characters total. Repeating the most recent request returns the same acknowledgement. An older sequence or boot ID is rejected. When a connection drops after a command, the bridge can compare `last_id` and `last_destination` to recover the most recent accepted drop. `last_closed_id` identifies the most recent automatic drop to finish its timed return. The serial monitor reports completion for local gate tests. `last_seq` includes consumed business conflicts, so retrying a previously blocked action cannot open a later item’s gate.

| Operation | Fields |
| --- | --- |
| `assign_servo`, `assign_level` | Zero-based `channel` and `material`, or null to unassign. |
| `drop` | The vision service supplies the material and the `routing_revision` observed during recognition. |
| `display` | The vision service supplies Ready, Checking or Review. An active gate takes display priority. |

The firmware decision tests are in [bin_logic_test.cpp](../tests/bin_logic_test.cpp). Compile with a native C++17 compiler and run the executable. Display JPEGs and glyphs are embedded in flash and can be regenerated with [render.py](../display-art/render.py).
