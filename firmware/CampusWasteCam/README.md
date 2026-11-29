# ESP32-CAM for the waste sorting dashboard

The project hardware is an AI Thinker–pinout ESP32-CAM on a USB programmer base with an OV3660 camera. The base carries JPEG frames to the laptop. The dashboard runs the classifier on the laptop.

### Wi-Fi capture identity

Firmware protocol 2 adds a read-only `GET /status` on the snapshot port. It reports the camera service, boot identifier, station connection state, capture path, stream path and timestamp units. `GET /capture` on port 80 still returns one JPEG, and `GET /stream` on port 81 still returns a multipart JPEG stream.

Each snapshot and each individual stream part carries `X-Frame-Id` and `X-Frame-Timestamp` when the camera supplies a valid timestamp. The ID combines a per-boot nonce with the microseconds since boot captured at the frame’s first DMA buffer. Use the complete ID for duplicate detection. The timestamp orders captures within one boot and is independent of the laptop clock. A client connected to older firmware can detect the absent headers. USB retains its existing `SNAP` header and optional CRC. [Espressif camera frame definition](https://github.com/espressif/esp32-camera/blob/master/driver/include/esp_camera.h)

An earlier firmware build on the project board reported `OV3660 PID=0x3660` and produced 50 consecutive CRC-checked 640 × 480 JPEGs at 1.5 Mbaud on COM5. With roughly 12 kB per image, USB capture and JPEG decoding sustained 10.7 frames per second on the project laptop. Select the adapter’s current port in the dashboard for USB capture. A successful response from `/status` reporting `protocol_version: 2` identifies the new Wi-Fi build.

## First installation

1. Check the board and camera markings. The board selected in Arduino IDE must match the wiring. Installing this sketch replaces the existing application. Save its flash contents first if you need to restore it.
2. Open `CampusWasteCam.ino` in Arduino IDE. Install the **esp32 by Espressif Systems** board package and select **AI Thinker ESP32-CAM**. The sketch was compiled with board package 3.3.5.
3. Select the USB adapter's port (COM5 on the project laptop), then upload. On a manual USB-to-serial adapter, use the board's programming mode for upload and return it to normal boot afterward. Close Arduino Serial Monitor to release the port for the dashboard.
4. Start the local dashboard server and select the ESP32 USB source and port. Hold one waste item in view at a time.

## Camera Wi-Fi on the project laptop

From the project directory, run `.\Start-CameraWiFi.ps1`. On first setup, power the board through its USB base and stop USB capture in the dashboard. The script starts a separate 2.4 GHz WPA2 Windows mobile hotspot, provisions the camera through COM5, and verifies a JPEG over Wi-Fi. The laptop keeps its regular network connection. The Wi-Fi camera address is saved in `vision/.runtime/wifi-camera.json` for the dashboard. Use `-Port COM6` if Windows assigns a different port.

The ESP32 saves the dedicated hotspot settings and reconnects after a power cycle. Once provisioned, the board only needs USB power or another suitable power source. If the laptop restarts, run the same command to restore the hotspot and look up the camera's current DHCP address. The script keeps the generated hotspot key encrypted for the current Windows user under Local AppData. Use Windows **Settings → Network & internet → Mobile hotspot** to turn the hotspot off.

## Standalone camera access point

Open Serial Monitor at **460800 baud** with a newline ending and send `WIFI`. The board prints a password for its **CampusWaste-Cam** Wi-Fi network and the camera URLs. Connect the laptop to that network and use the printed snapshot URL in the dashboard. The usual snapshot URL is `http://192.168.4.1/capture` and the browser stream is `http://192.168.4.1:81/stream`. Power cycling turns off the hotspot and clears the password. USB capture works without this step.

## Checking the camera connection

- `PING` followed by a newline at 460800 baud returns `CW1 READY` after the camera initializes. `CW1 CAMERA_FAILED` means the board answered but camera initialization failed. Power the board down and check the ribbon seating and the board pinout before trying again.
- Send `INFO` to read the name and product ID detected by the camera driver. The OV3660 reports `PID=0x3660`. The sketch applies Espressif's OV3660 orientation, brightness and saturation settings when it detects that ID.
- At 460800 baud, a `SNAP` request returns `JPEG <number of bytes>` and a newline followed by that many JPEG bytes. The dashboard handles this exchange.
- Firmware with fast USB support includes `fast=1500000` in its `INFO` response. The dashboard negotiates 1.5 Mbaud for capture and checks each fast frame against its CRC32. It retries at 921600 baud, then 460800, if negotiation or a fast frame fails. Earlier firmware continues to work at 460800 baud.
- Stop capture before opening Serial Monitor. The laptop releases a fast connection after two idle seconds, or a standard connection after eight. The board returns to 460800 baud within 3.5 idle seconds even if the laptop disconnects unexpectedly.
