# Campus Waste vision test

From PowerShell in the project directory, run `.\Start-CampusVision.ps1` and open the Wi-Fi dashboard address it prints. On the paired laptop hotspot this is [192.168.137.1](http://192.168.137.1:8765/?source=wifi#sorting). The [loopback dashboard](http://127.0.0.1:8765/#sorting) also works on the laptop. Both addresses use the same inference service. Browser settings and cleaning history are stored per website address. The launcher reuses the laptop’s BusGuard Python environment. Its optional `-Python` argument accepts another Python executable with the same dependencies. Use `-HotspotAddress` if the laptop’s hotspot interface has a different address.

Choose a sample or upload a photo, then run the test. **Rotate 90°** reruns inference on the rotated image. For a live test, select **ESP32-CAM · Wi-Fi** and start the camera. The dashboard can confirm a material with the B01 controller offline or waiting for compartment assignments. In either case the gates stay idle. When the controller returns to automatic mode, clear the sorting area and present the item again to start a fresh vote. The laptop can run automatic sorting while the dashboard is closed.

Under **Waste recognition**, expand **Minimum confidence** to adjust Metal, Plastic, Paper and General waste independently. Each slider ranges from 18% to 100% and starts at 38%. Saving new station thresholds interrupts a pending vote. The laptop stores the station settings for all viewers. An older Can threshold carries over to Metal in the browser.

On Wi-Fi or USB, point the camera at the sorting area and start it before presenting the next item. Leave the view still while the dashboard learns the background. It then checks newly visible regions for an object and draws accepted boxes over the original camera image. An item can stay still after you place it. Removing it clears the suggestion. If you change the setup, clear the sorting area and select **Reset background** to capture the new view. Reference photos and uploads use the whole image.

The laptop follows one newly detected item for three continuous seconds (`WINDOW` in `sort_decision.py`). It weights each observed material by the time it was visible. A material needs more than half the window to win. An identified object without a majority goes to General waste. Missing items, multiple detections and gaps over 1.25 seconds interrupt a pending vote. One confirmed item gets one gate command across all viewers. The gate holds its configured drop position for the controller's open time (6 s, `gateOpenMilliseconds`), then returns to its configured home position. A closed gate and a clear camera view rearm sorting. A full Plastic tank routes to General waste if that compartment has capacity. Full, uncalibrated or unavailable destinations hold the item.

B01 displays measured space for each compartment plus whole-bin temperature, relative humidity and gas status. The dashboard requests telemetry every five seconds. Unavailable readings display as unknown. The other 19 map locations use scenario data.

### Connect B01 and assign compartments

1. Load the [camera firmware](../firmware/CampusWasteCam/CampusWasteCam.ino) on the ESP32-CAM and the [controller firmware](../firmware/CampusBinDisplay/CampusBinDisplay.ino) on the ESP32-S3. Follow the [wiring and commissioning guide](../firmware/CampusBinDisplay/README.md) for board options, libraries and pin assignments.
2. Run `./Start-CameraWiFi.ps1` and `./Start-CampusVision.ps1`. With the S3 attached by USB, run `./Pair-BinController.ps1 -Port COM9`, replacing COM9 with its actual port. Manual serial provisioning and dashboard pairing are also available in the controller guide.
3. In Arduino Serial Monitor (115200 baud, Newline), send `CALIBRATE` and enter a motor number from 1 to 4. Try numeric angles and send `SAVE` for home, then for open. At the motor prompt, `TEST` cycles the gate you just saved. Choose another motor or send `DONE`. The ultrasonic empty/full distances, DHT model and MQ-3 baseline are in [HardwareConfig.h](../firmware/CampusBinDisplay/HardwareConfig.h). In **Hardware** on the dashboard, select and save a material for each gate and ultrasonic sensor.
4. With all eight channels assigned, clear the camera view and present one item. The LCD shows the check and selected route. The controller retains the material assignments after power cycling. The laptop must stay awake with the local vision service running.

**Cleaning log.** Choose a date and press **Mark as cleaned**. The date you save becomes that bin’s last cleaning date, even if you correct it to an earlier day already in the history. The elapsed days, next due date, overdue count and map use that date. The dashboard counts calendar days in Singapore, shows **Cleaning due today** on day seven and **Cleaning overdue** starting on day eight. Existing records from older dashboards remain available. Since they did not record when edits were made, the most recent calendar date is used until the next save.

The Wi-Fi capture worker keeps the snapshot connection open between frames and closes it after the capture session goes idle. The dashboard measures the current frame rate during capture. The rate varies with JPEG size, lighting, scene complexity and laptop load.

## Camera connection

To start the project camera network on this Windows laptop, run `.\Start-CameraWiFi.ps1` from the project directory. The helper starts a private 2.4 GHz hotspot, finds the paired camera, and checks its snapshot before saving the address for the dashboard. Keep the ESP32-CAM powered over USB or from its own suitable supply. Initial pairing uses its USB serial port.

Open the [Wi-Fi dashboard](http://192.168.137.1:8765/?source=wifi#sorting) and select **Start Wi-Fi camera**. The camera URL is filled from the most recent setup. On the laptop you can also enter the camera’s numeric local HTTP snapshot or MJPEG address. For USB capture, select **ESP32-CAM · USB**. [Camera board setup](../firmware/CampusWasteCam/README.md)

## Model and runtime

The sorter uses YOLO-E 26s with 73 waste prompts covering 18 metal forms, 24 plastic forms, 21 paper forms and 10 general-waste items. Clear plastic sheets, acrylic panels and plastic screen protectors belong in Plastic. A PET beverage can also belongs in Plastic, including one with an attached aluminum lid. Metal covers aluminum and steel cans, loose metal lids and caps, aluminum trays and foil. The model estimates material from visible features. Glare, an end-on view or an opaque drink can hide the body of the package. Uploaded photos, reference photos and both ESP32 inputs share the detector on the laptop. The page shows the matched phrase for a direct classification and marks uncertain suggestions as fallbacks. [Exact prompt list](yoloe_prompts.py) · [Prompted model evaluation](prompted_results/README.md)

The sorter compares the original and expanded vocabularies on the same neural-network output. A new phrase can supply the material for an uncertain item, or identify a second, clearly separated recyclable. A direct General waste match on the same object keeps its bin. The four confidence sliders still apply to the final suggestion.

To rebuild the vocabulary, run `python vision/bake_yoloe_prompts.py SOURCE` from the project root, replacing `SOURCE` with the folder containing `yoloe-26s-seg.pt` and `mobileclip2_b.ts`. The script reloads the newly generated checkpoint and checks every class index.

For a quick paper check, open the [Crushed paper reference photo](http://192.168.137.1:8765/?source=sample&sample=crushed-paper#sorting) and select **Analyze photo**. At the default 38% setting it shows **Crushed paper**, suggests **Paper** and displays a 72% match. The sorting guide lists the other supported paper forms.

For a capped clear bottle that resembles a crushed metal can, the sorter checks whether three cues agree. It looks for a bottle in a second view, a clear container body and a plastic cap inside that body’s outline. [Material evaluation](prompted_results/README.md)

The **flattened cardboard box** phrase ranks 12 percentage points lower when competing with other matches. A direct match requires a native score of at least 50% and must also meet the Paper slider’s minimum. The dashboard displays the native score. [Cardboard sensitivity check](prompted_results/README.md#flattened-cardboard-sensitivity)

### Earlier fixed-label sorters

The field-trained model used YOLO11s, EfficientNet V2-S and a separate ResNet18 for discarded cans. Its results and training data remain available for comparison. [Fixed-label evaluation](closedset/RESULTS.md) · [Field-model training](closedset_v2/README.md) · [Frozen weights and hashes](closedset_v2/release.json)

To run the first closed-set release for a comparison, start `python -m vision.closedset.serve_evaluation --port 8766`. This photo-only service reports `closedset-four-2026-11-28`.

### Earlier SigLIP 2 and YOLOE sorter

The previous model compared whole-image and object-crop embeddings and used YOLOE object proposals. Its published 400-photo comparison used a manual-review outcome, and its seven TACO tissue photos were labeled Paper under the previous policy. The recorded scores describe that model and policy. [Historical evaluation](benchmark400/RESULTS.md) · [Earlier model and rebuild instructions](SEMANTIC_MODEL.md)

The historical YOLOE detector used the waste vocabulary in `archived_openvocab.py`. To rebuild its checkpoint, run `vision/prepare_model.py` with the directory holding `yoloe-26s-seg.pt` and `mobileclip2_b.ts` as its argument. [Ultralytics YOLOE](https://docs.ultralytics.com/models/yoloe/)

### Previous YOLOE and ResNet sorter

The following architecture and measurements refer to the earlier version, available for comparisons by running `python vision/benchmark400/serve_evaluation.py --legacy` on a separate port.

A second model checks material using ResNet-18 image features and a classifier head fitted on 1,610 TrashNet photos. It groups paper and cardboard and distinguishes metal, plastic, glass and miscellaneous trash. The detector supplies the food and can evidence. You can reproduce the material training with `vision/train_material.py`. [TrashNet dataset](https://github.com/garythung/trashnet)

The detector retries ambiguous items at other rotations and compares the position of the predicted object across those views. A small head on the same image encoder was trained on 12,880 rotated and perspective-augmented views of 1,610 TrashNet training photos. For a single tightly framed item, an independent packaging classifier can also check predictions with extra space around the object. All boxes are mapped back into the displayed frame. Clear upright detections can return after the first pass. Crushed packaging, reflections and clutter can still result in an incorrect suggestion or manual review.

The packaging classifier was trained on 144 unmasked RGB views of six University of Washington specimens and calibrated on 144 views of six different specimens. Each object was photographed at three camera heights and eight azimuths. The UW data is available for non-commercial research and educational use. To reproduce the two extra heads with the supplied environment, run `vision/train_material.py --angle-head` with the TrashNet archive and `vision/train_viewpoint.py` with the raw UW training manifest and output checkpoint path. [University of Washington RGB-D Object Dataset](https://rgbd-dataset.cs.washington.edu/dataset.html)

### Historical viewpoint checks for the YOLOE and ResNet sorter

At the default 38% confidence setting, the four dashboard samples yielded 16 correct routes at 0°, 90°, 180° and 270°, compared with seven for the earlier detector. The sample set includes a discarded orange peel. Turning one photo tests camera roll. The following checks used real photographs taken from different physical viewpoints.

| Physical views in the check | Earlier correct | Revised correct | Revised wrong route | Revised withheld |
| --- | ---: | ---: | ---: | ---: |
| UW apple, banana, soda can and water bottle, 48 views at three camera heights | 28 | 37 | 0 | 11 |
| COIL-100 beverage cans, paper cartons and plastic bottles, 48 turntable views | 10 | 15 | 1 | 32 |

The UW result includes 12/12 for each fruit, 7/12 for the can and 6/12 for the bottle. On COIL the classifier routed 9/16 can views, 2/16 carton views and 4/16 bottle views correctly. Both versions withheld all 16 additional ceramic-mug views. These are repeated views of a few objects, so they measure viewpoint coverage for those specimens. [Columbia COIL-100](https://www.cs.columbia.edu/CAVE/software/softlib/coil-100.php)

On a separate set of 96 held-out TrashNet photos tested at eight rotations or synthetic tilts each, correct routes for the 512 target views rose from 105 to 149. Seven views went to the wrong target category in each version. Of the 256 unsupported glass and miscellaneous-trash views, false suggestions rose from 34 to 37. These figures use the dataset's material mapping, which groups cans with other metal. The test includes no food class.

With the historical model running, the following command repeats those checks through the dashboard API. Each reference row identifies an image file, a physical object and its expected category. The output records every abstention and wrong route.

```powershell
python vision/evaluate_views.py vision/.runtime/turntable-evaluation/manifest.json vision/.runtime/food-view-evaluation/manifest.json --output vision/.runtime/angle-final-api.json
```

Runtime dependencies include PyTorch, torchvision, Transformers, safetensors, Ultralytics, Pillow, NumPy, OpenCV and pyserial. The local build uses the BusGuard environment and a project-local copy of pyserial 3.5 in `vision/.runtime`. Install pyserial in your interpreter if moving the project to a new machine. The launcher writes diagnostics to `vision/.runtime/server.err.log`. [Sample image and illustration credits](../design-preview/test-photos/CREDITS.txt)
