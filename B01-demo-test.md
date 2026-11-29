# B01 demo test

Firmware with the motor plan is already on the ESP32-S3 (COM10). Material assignments are saved on the dashboard.

| Motor | GPIO | Material | Home / open | Allowed travel |
| --- | ---: | --- | --- | --- |
| 1 | 15 | Paper | 0° / 90° | 0–180° |
| 2 | 16 | General waste | — | Out of service, never moves |
| 3 | 17 | Plastic | 70° / 140° | 70–140° |
| 4 | 18 | Metal (cans) | 15° / 90° | 15–90° |

## 1. Before you start

1. Run `.\Start-CampusVision.ps1` if the dashboard at http://127.0.0.1:8765/ is not open.
2. On the dashboard, **Hardware settings** should read *Controller online* and *8 of 8 assigned · Automatic sorting enabled.*
3. In **Waste recognition**, choose **ESP32-CAM · Wi-Fi** and press **Start Wi-Fi camera**.
4. Close Arduino Serial Monitor before uploading. Keep it closed during step 3 if you like; it is not needed for sorting.

## 2. Serial Monitor checks (no motor moves)

Arduino Serial Monitor, **115200 baud**, **Newline**.

| Send | Expected reply |
| --- | --- |
| `ANGLES` | Gate 1 home 0 open 90, Gate 2 `OUT OF SERVICE`, Gate 3 home 70 open 140 travel 70-140, Gate 4 home 15 open 90 travel 15-90 |
| `TEST 2` | `Motor 2 is out of service ... and will not move.` |
| `TEST`, then `3`, then `160` | `Motor 3 travel is 70-140 deg. Enter an angle inside that range.` |
| `CANCEL` | `Calibration ended. Previously confirmed pairs remain saved.` |

Send `CANCEL` (or `DONE`) before the live test. Sorting stays paused while calibration is open.

## 3. One-cycle motor checks (each moves one gate)

Keep fingers clear of the gate. From idle:

| Send | Expected |
| --- | --- |
| `TEST 1` | Motor 1 opens to 90° for 6 s, returns to 0° |
| `TEST 3` | Motor 3 opens to 140° for 6 s, returns to 70° |
| `TEST 4` | Motor 4 opens to 90° for 6 s, returns to 15° |

Wait for `cycle complete` before the next one.

## 4. Live camera → controller → motor

1. In PowerShell from this folder, run `.\Watch-Sorting.ps1`. Leave it open.
2. Clear the sorting area and keep hands out of view until the watcher shows `ready: Ready for an item.` (the camera needs 3 steady frames to learn the empty background).
3. Present one item at a time, hold it still for 3 seconds, then remove it and wait for `ready` again.

| Item | Watcher should show | Physical result |
| --- | --- | --- |
| Paper | `confirmed: Routing to Paper. \| Paper -> Motor 1 \| GATE COMMANDED` | Motor 1 opens 6 s, then closes |
| Plastic bottle | `... Plastic -> Motor 3 \| GATE COMMANDED` | Motor 3 opens 6 s, then closes |
| Drink can | `... Metal -> Motor 4 \| GATE COMMANDED` | Motor 4 opens 6 s, then closes |
| General waste | `... General waste -> Motor 2 \| GATE COMMANDED` | Motor 2 opens 6 s, then closes (held instead if Motor 2 is out of service) |

`Clear the sorting area to resume.` after a gate cycle is normal. Remove the item and the next one is accepted.

## If something goes wrong

Copy these into the chat:
- the exact Serial Monitor lines you sent and every reply
- the `Watch-Sorting.ps1` lines around the problem
- which motor moved (or did not) and what item was in view

Common messages:
- `Clear the sorting area to resume.` A hand or item is still in view, or the camera is still learning the background.
- `Destination compartment is full.` That bin's ultrasonic sensor reads 95 % full or more.
- `Destination level is unassigned, uncalibrated or offline.` That bin's ultrasonic sensor gave no valid echo.
- `Gate angle calibration is active in Arduino Serial Monitor.` Send `CANCEL` in Serial Monitor.
