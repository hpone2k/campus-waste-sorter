# Smart bin controller pinout

Cheryl supplied these assignments on 28 November 2026 for the ESP32-S3 that drives the display, servos and sensors. The separate ESP32-CAM supplies video to the dashboard.

## Display and touch

The 4.0-inch ST7796 display and XPT2046 touch controller share SPI2. The sketch excerpt specifies SPI mode 0, a 27 MHz write clock and a 16 MHz read clock for the display bus.

| Signal | ESP32-S3 GPIO |
| --- | ---: |
| Display CS | 10 |
| Display RESET | 21 |
| Display DC/RS | 14 |
| Display SDI/MOSI and touch T_DIN | 11 |
| Display SCK and touch T_CLK | 12 |
| Display SDO/MISO and touch T_DO | 13 |
| Touch T_CS | 39 |
| Touch T_IRQ | 40 |

## Motors and distance sensors

The channel numbers below are the IDs in Cheryl’s wiring notes. The physical positions for **Metal, Plastic, Paper and General waste** are unspecified.

The current controller uses **four MG90S servos** on GPIO **15, 16, 17 and 18**, respectively. GPIO 42 is spare. The earlier wiring sketch listed SG90s on these four channels and proposed a fifth motor. The new controller uses four outputs. On the servos, brown is ground, red is the external 5 V supply and orange is signal.

| HC-SR04 distance sensor | TRIG GPIO | ECHO GPIO |
| --- | ---: | ---: |
| US1 | 47 | 48 |
| US2 | 5 | 6 |
| US3 | 7 | 8 |
| US4 | 9 | 41 |

Standard 5 V HC-SR04 modules output 5 V on ECHO. Each ECHO signal needs level conversion before it reaches its assigned ESP32-S3 input. [HC-SR04 signal levels](https://learn.adafruit.com/ultrasonic-sonar-distance-sensors/pinouts)

## Gas sensor and power

| Connection | Assignment |
| --- | --- |
| MQ3 AO | AO → 10 kΩ → junction → 20 kΩ → GND. The junction connects to GPIO 4. |
| MQ3 DO | Unused in the controller. Route and calibrate the analog signal on GPIO 4. Keep the S3 input within its permitted voltage range over the actual supply’s full tolerance. |
| DHT11 or DHT22 | Data on GPIO 1, pull up to 3.3 V if the breakout has no suitable pull-up. Measures whole-bin temperature and air humidity. |
| External 5 V | Servos, MQ3, four HC-SR04 modules and display VCC |
| Display LED | 3V3 |
| Common ground | External supply GND, peripherals and ESP32-S3 GND |
| ESP32-S3 power and programming | USB, also used for Serial Monitor |

GPIO 2 and GPIO 42 remain spare. Pins reserved from use in this project are GPIO 0, 3, 19, 20, 35, 36, 37, 45 and 46.

The current controller uses **LovyanGFX** for the display and the S3 LEDC peripheral for hardware servo pulses. Firmware setup and calibration are described in the [controller guide](CampusBinDisplay/README.md).
