# SortSmart: The Self-Sorting Campus Bin

**What the Hack 2026 · Sustainability theme**

> *How might we rethink the way we consume, manage and utilise our everyday resources to minimise waste, reduce our environmental impact and create more sustainable communities for the future?*

📊 **Pitch deck:** [SortSmart slides on Canva](https://canva.link/bdnxlfje7y8t3ew)

---

## The problem

Singapore already has recycling bins everywhere, often right beside the general waste bin. Yet most rubbish still ends up in general waste. People aren't sure what's recyclable, they're in a rush, or the item is a bit dirty, so they skip that one extra step and throw everything into the same bin. Dirty items that do reach the recycling bin can contaminate a whole batch.

**What if the bin just sorted it for you?** SortSmart takes the decision away from the user, so recycling happens by default.

## Who it's for

- **Students and staff** who want to recycle right but find it confusing
- **Cleaning teams** who waste trips checking bins that aren't full
- **The campus sustainability office**, which needs real data on what gets thrown away
- Deployed at **canteens, libraries and lecture halls**

## How it works

1. **Drop the item** on the sorting area. An ESP32-CAM streams the view to the laptop over Wi-Fi.
2. **The vision model classifies it** as **Metal, Plastic, Paper or General waste**, and the station's touchscreen shows the result.
3. **The matching gate opens** for four seconds, the item drops into the right compartment, and the gate returns home.
4. **Not sure?** Items without a confident majority go to General waste, so recycling stays clean.
5. **Sensors report bin health.** Ultrasonic sensors measure the space left in each compartment, and an MQ-3 gas sensor plus a DHT temperature/humidity sensor flag odour and moisture. The web dashboard shows which bins need emptying and tracks cleaning dates.

## What's inside

| Part | Role |
| --- | --- |
| **ESP32-S3** (controller "B01") | Runs the gates, sensors and display; talks to the laptop over Wi-Fi |
| **ESP32-CAM** (OV3660) | Streams JPEG frames to the laptop over Wi-Fi or USB |
| **4× MG90S servos** | One sorting gate per compartment |
| **4× HC-SR04 ultrasonic sensors** | Fill level for each compartment |
| **MQ-3 gas sensor** | Odour / alcohol-vapour signal, used as a contamination check |
| **DHT11 / DHT22** | Whole-bin temperature and humidity |
| **4.0" ST7796 480×320 display + XPT2046 touch** | On-bin status screen |
| **Laptop** | Runs the vision model, the dashboard and the sorting logic |

### Vision model

The sorter uses **YOLO-E 26s** with **73 waste prompts** covering 18 metal forms, 24 plastic forms, 21 paper forms and 10 general-waste items. A newly detected item is tracked for four seconds, and the material visible for more than half that window wins the vote. Each material has its own confidence slider in the dashboard (default 38%). Details and evaluations are in [`vision/README.md`](vision/README.md) and [`vision/prompted_results/README.md`](vision/prompted_results/README.md).

## Repository layout

```
campus-waste-sorter/
├── firmware/
│   ├── CampusBinDisplay/     # ESP32-S3 controller: gates, sensors, display, HTTP API
│   ├── CampusWasteCam/       # ESP32-CAM firmware: Wi-Fi / USB JPEG capture
│   ├── ESP32-S3-pinout.md    # Full wiring table
│   ├── display-art/          # On-bin screen graphics
│   └── tests/                # Firmware decision-logic tests
├── vision/                   # Laptop vision service, models, dashboard server, evaluations
├── design-preview/           # Dashboard web UI
├── Start-CampusVision.ps1    # Starts the vision service and dashboard
├── Start-CameraWiFi.ps1      # Starts the camera hotspot and pairs the ESP32-CAM
└── Pair-BinController.ps1    # Pairs the ESP32-S3 controller with the dashboard
```

## Wiring summary (ESP32-S3)

| Part | GPIO |
| --- | --- |
| Display CS / RESET / DC | 10 / 21 / 14 |
| SPI MOSI / SCK / MISO (display + touch) | 11 / 12 / 13 |
| Touch CS / IRQ | 39 / 40 |
| Servos 1–4 (signal) | 15, 16, 17, 18 |
| Ultrasonic US1–US4 TRIG | 47, 5, 7, 9 |
| Ultrasonic US1–US4 ECHO (level-converted) | 48, 6, 8, 41 |
| MQ-3 AO (through a 10k/20k divider) | 4 |
| DHT data | 1 |

Servos, MQ-3, ultrasonics and the display run from an **external 5 V supply**, sharing ground with the ESP32-S3. The full table and notes are in [`firmware/ESP32-S3-pinout.md`](firmware/ESP32-S3-pinout.md).

## Quick start (Windows)

1. **Flash the boards.**
   - ESP32-CAM: [`firmware/CampusWasteCam`](firmware/CampusWasteCam/README.md), board **AI Thinker ESP32-CAM**.
   - ESP32-S3: [`firmware/CampusBinDisplay`](firmware/CampusBinDisplay/README.md), board **ESP32S3 Dev Module**, with the LovyanGFX, ArduinoJson, DHT sensor library and Adafruit Unified Sensor libraries installed.
2. **Start the camera network:** `.\Start-CameraWiFi.ps1`
3. **Start the vision service and dashboard:** `.\Start-CampusVision.ps1`, then open the address it prints.
4. **Pair the controller:** `.\Pair-BinController.ps1 -Port COM9`, replacing `COM9` with the S3's port.
5. **Calibrate** in the dashboard's hardware section: gate open/home positions, empty/full distances per compartment, the MQ-3 baseline and the DHT type.
6. **Switch to automatic mode** and present one item at a time.

## Challenges we ran into

- **Power:** four servos plus the display and sensors draw far more than USB can supply, so the servos need their own 5 V rail.
- **Voltage levels:** 5 V sensor outputs (HC-SR04 ECHO, MQ-3 AO) had to be brought down to the S3's 3.3 V.
- **Touch calibration:** touches first registered mirrored left-to-right, and we fixed it by flipping the touch axis in the display configuration.
- **Pin planning:** fitting a display, touch, 4 gates, 4 ultrasonics and 2 sensors onto one board while avoiding the S3's boot, USB and PSRAM pins.
- **Non-blocking firmware:** gates, sensors, display and networking all run on timers so one slow part never freezes the rest.

## Impact

- 🌱 **Environment:** more items actually recycled and less contamination
- 🧹 **Operations:** fewer wasted cleaning trips and no overflowing bins
- 📊 **Data:** the campus learns what it throws away, where and when
- 🎓 **Behaviour:** on-screen feedback teaches people to sort correctly

## What's next

- More categories: e-waste, glass and food waste
- On-device vision for faster, offline sorting
- Campus-wide bin map with collection-route planning
- Rewards for correct sorting
- Solar or battery power, so bins can be placed anywhere

## Team

**Team SortSmart:** Cheryl Santono, [teammate names]
