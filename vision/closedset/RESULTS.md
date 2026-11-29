# Campus waste sorter evaluation

These measurements describe the earlier fixed-label releases. The active YOLO-E prompt set has a [separate evaluation](../prompted_results/README.md).

## Deployed four-category sorter, 28 November 2026

The deployed model routed **317 of 400 photos correctly (79.25%)** on the balanced benchmark. It correctly routed **85 of 128 (66.4%)** on a newly reserved external set. On the 63 external photos independently marked as showing one clear item, it routed **48/63 (76.2%)** correctly. The dashboard runs the trained models locally on the laptop. The ESP32-CAM supplies images.

| Actual material | Distinct photos used by the field classifier | Correct out of 100 | Wrong bin | No single route | External correct out of 32 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Paper | 955 | 73 | 23 | 4 | 28 |
| Metal can | 867 | 67 | 31 | 2 | 13 |
| Plastic | 1,023 | 87 | 11 | 2 | 21 |
| General waste | 1,231 | 90 | 9 | 1 | 23 |
| **Total** | **4,076** | **317/400** | **74** | **9** | **85/128** |

The field classifier saw 155 additional backgrounds. The localizer was fitted on 575 Paper, 751 Can, 732 Plastic and 763 General waste photos with object boxes, plus 155 backgrounds. Counts exclude rotations and other augmentation. All models in the deployed path use fixed labels. The two material classifiers are EfficientNet V2-S and ResNet18, and the localizer is YOLO11s. [Training splits](DATA.md) · [Field training and release fingerprints](../closedset_v2/release.json) · [Model implementation and rebuild](../closedset_v2/README.md)

The original balanced set motivated the extra discarded-can training, so the 128 new external photos provide a separate check. Both supervised releases made identical single-bin decisions on all 128. Of those photos, 85 received the correct single route, ten received a wrong single route, and 33 produced no single-bin decision. The external set mixes 67 field, 46 tabletop and 15 isolated views. A later photo-count review flagged two possibly related pairs and one possible illustration. Excluding one image from each pair and the possible illustration gives 82/125 (65.6%) for both releases. Source labels stayed frozen. One oversized 25-megapixel source was resized identically for both. [External manifest and paired comparison](blind_field/README.md) · [Per-photo external decisions](results/blind-v2.csv) · [Single-item and other strata](results/blind-v2-strata.json)

On the same original 400 images, the archived open-vocabulary model scored **304/400 (76%)**, and the first supervised model scored **312/400 (78%)**. The field-trained model recovered five more cans, including four previously sent to Plastic. One incorrect paper route changed from General waste to Can. Other material totals stayed the same. Compared with the archived model, General waste rose from 46/100 to 90/100 and metal can fell from 90/100 to 67/100. The field version was selected for its better discarded-can score and unchanged external score. Its additional can evidence also increased false cans on unsupported objects. [Decision criteria](results/CANDIDATE_CHECK.md) · [400-photo predictions](results/v2/balanced.csv) · [Previous open-vocabulary predictions](results/previous.csv)

![Decisions of the deployed model on the balanced benchmark](results/v2/confusion.png)

### Physical angles, printed images and background clutter

| Test | Result from the deployed model |
| --- | --- |
| **144 actual turntable views of 14 sortable objects** | **141/144 (97.9%)**. All 40 can views, all 24 food views, 38/40 paper views and 39/40 plastic views passed. Both missed paper cases were front-facing cartons. The missed plastic bottle was viewed side-on and went to General waste by fallback. |
| **40 views of unsupported objects** | 25 went to General waste and 15 went to Can. Ten of those false cans were different views of the same mobile phone. The first supervised version had three false cans on this check. |
| **Fruit artwork versus real food** | The front and back of the same pear-labeled can and both views of a peach can went to Can. All 12 turntable views of a real pear went to General waste. Across the separate 21-photo printed-label and food challenge, 13 received the correct single route, three the wrong bin and five paused for multiple items. Two plastic bottles and one paper carton went to Can. None of the 15 printed packages went to General waste. |
| **106 uncropped outdoor scenes** | The correct material and box overlapped the target at IoU ≥0.50 in **28/106 (26.4%)** scenes. Counts by target size were 0/18 small, 8/49 medium and 20/39 large. This check uses the original scenes of items also represented by crops in the 400-photo benchmark. |
| **Separate supplemental set** | 60/81 materials received the correct single route. Of 18 empty background crops, 16 stayed idle and two received a fallback General waste route. |

The strongest results were on tightly framed objects with a visible outline. Distant objects and clutter remain difficult, and a confident wrong prediction can bypass the uncertainty fallback. No labeled live ESP32-CAM accuracy measurement was made. [Physical angle decisions](results/v2/angles.csv) · [Packaging decisions](results/v2/labels.csv) · [Uncropped scene results](results/v2/scenes.json) · [Supplemental results](results/v2/supplemental.json)

### Sorting behavior on the website

The model estimates four materials. For the campus bin, General waste includes food scraps, used tissues, foam and heavily food-soiled packaging. If one visible item's scores are too close or the top score falls below its category's slider, the dashboard explicitly marks the route to General waste as a fallback. Blank frames can stay idle, and several detected objects can pause single-item sorting. On the main 400, 90 direct General waste classifications were correct and one plastic item went to General by fallback. All 400 routing decisions were the same with all sliders at 31% and at 38%. [Singapore recycling guidance](https://www.cgs.gov.sg/recycleright/know-your-contaminants/) · [31% replay](results/v2/balanced-31.csv)

## First supervised release, 28 November 2026

The dashboard routed **312 of 400 held-out photos correctly (78.0%)**, using the four fixed material classes and a minimum confidence of 38% for each. The previous open-vocabulary release routed 304 of the same 400 photos correctly (76.0%). General waste improved by 44 photos, while metal can fell by 28. Of the 100 cans, 29 went to Plastic.

| Actual material | Distinct classifier fit photos | Distinct localizer fit photos | Correct single route out of 100 | Wrong bin | No single route | Previous correct |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Paper | 897 | 575 | 73 | 23 | 4 | 80 |
| Metal can | 809 | 751 | 62 | 36 | 2 | 90 |
| Plastic | 907 | 732 | 87 | 11 | 2 | 88 |
| General waste | 1,231 | 763 | 90 | 9 | 1 | 46 |
| **All** | **3,844** | **2,821** | **312** | **79** | **9** | **304** |

The classifiers also saw 155 distinct background crops during training. General waste includes food scraps, tissues, foam and heavily food-soiled packaging under the campus bin policy. The sorter recognized 49/50 food photos and 41/50 residual-waste photos. One plastic item took the low-confidence General waste fallback. All 90 correct General waste routes were direct material predictions. Changing all four thresholds to 31% produced identical routes on these 400 photos. [Singapore recycling guidance](https://www.cgs.gov.sg/recycleright/know-your-contaminants/) · [Photo-level decisions](results/balanced.csv) · [Previous model decisions](results/previous.csv) · [31% replay](results/balanced-31.csv)

![Dashboard choices on 400 held-out photos](results/confusion.png)

### Actual objects at different angles

The sorter routed **142/144 views correctly (98.6%)** across 14 physical objects. The Washington RGB-D set supplied three camera heights and four azimuths per object. The Columbia COIL-100 set supplied eight turntable views per object. Results were 40/40 metal cans, 39/40 paper, 39/40 plastic and 24/24 food. A front-facing carton went to Can and one side view of a plastic bottle took the General waste fallback. The 12 views of a real pear all went to General waste. Of 40 separate views of unsupported household objects, 37 went directly to General waste and three went to Can. [Angle results](results/angles.csv)

### Fruit pictures on packaging

Both the front and back photos of the same pear can, and both views of a peach can, went to Can. None of the 15 fruit-printed packages went to General waste. Two plastic pear-drink bottles and a paper carton went to Can. Across all 21 photos, including six real-food controls, there were **13 correct single routes, three wrong routes, and five multiple-item pauses**. [Printed-label results](results/labels.csv)

### Ordinary field photos and clutter

On a second reserved set, the system gave **61 correct single routes in 81 material photos**. These included 20/21 Paper, 9/20 Can, 18/20 Plastic and 14/20 General waste. Seven of the 11 Can pauses contained multiple publisher-annotated cans. Of 18 vetted empty background crops, 16 stayed idle and two received a General waste fallback. [Supplemental results](results/supplemental.csv)

On 106 uncropped outdoor scenes from TACO, the system found **28/106 intended items (26.4%)** with both the correct category and a box overlapping the labeled object at IoU ≥0.50. It found 20/43 cans, 1/29 paper items, 6/27 plastic items and 1/7 tissues. It found 0/18 small objects, 8/49 medium objects and 20/39 large objects. The same source scenes also contributed cropped items to the main test. The full-scene result measures a separate localization task. [Scene predictions](results/scenes.csv) · [Size definitions and counts](results/scenes.json)

### How to read the measurements

The main test counts a photo as correct when the dashboard emits one route matching the assigned material. Multiple detections and empty results count as misses. General waste confidence fallback counts as a correct route only when the material truly belongs in General waste. Tests used HTTP photo uploads through the same image handler, inference weights and routing logic as the website. The reported rates apply to these photos. Verification on labeled objects passing through the physical ESP32-CAM chute remains outstanding.

The fit uses a supervised EfficientNet V2-S classifier and YOLO11s localizer. The fit counts above exclude augmented copies. The 400-photo test uses 272 RealWaste photos, 124 TACO photos and four Washington RGB-D photos. Source photo identities, exact image hashes, available physical groups and near-duplicate fingerprints were checked across partitions. The dashboard's four built-in fixtures were part of development and are excluded from the independent accuracy figures. [Data sources and split audit](DATA.md) · [Model and training details](MODEL.md) · [Frozen release fingerprints](release.json)
