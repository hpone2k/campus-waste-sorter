# Waste sorter evaluation

At the default 38% threshold, the updated sorter routed **346/400 photos correctly (86.5%)**, up from 114/400 (28.5%). It sent **30 to a wrong bin** and **24 to review**. The previous model sent 27 to a wrong bin and 259 to review.

| Actual bin · 100 photos each | Previous correct | Wrong | Review | Updated correct | Wrong | Review |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Paper | 40 | 3 | 57 | 80 | 13 | 7 |
| Can | 13 | 6 | 81 | 90 | 7 | 3 |
| Plastic | 9 | 18 | 73 | 88 | 6 | 6 |
| General waste | 52 | 0 | 48 | 88 | 4 | 8 |

The update made 232 additional correct decisions and 3 more wrong-bin decisions. Among photos assigned a bin, correctness rose from 114/141 (80.9%) to 346/376 (92.0%). At the lower 31% threshold, the previous model had 120 correct, 31 wrong and 249 reviews. The updated model had 346 correct (86.5%), 30 wrong and 24 reviews. [Confusion matrices](results/confusion.png) · [Default-threshold results](results/updated-main.csv) · [31% results](results/updated-31.csv)

## Recognition in clutter

On the 106 TACO photos where the annotation supplied an object crop, correct routes rose from 12/106 to **87/106 (82.1%)**. Given the same 106 uncropped scenes, resized to a maximum of 640 pixels per side, the number of targets both correctly classified and localized rose from 15/106 to **33/106 (31.1%)**. For this check, a same-category box needed at least 0.50 intersection-over-union with the annotated target. A matching box could appear in a multi-item scene. On the 294 whole-frame RealWaste photos, correct single-item routes rose from 102 to 259. [Full-scene predictions](results/updated-scenes.csv)

## Physical camera views and unsupported objects

The UW turntable supplied 12 actual photographs for each of eight sortable specimens and two unsupported controls. Each was photographed at three camera heights (approximately 30°, 45°, 60° above the horizon), near 0°, 90°, 180° and 270° azimuth. The closest frames were within 4.8° of their target. [UW capture method](https://www.cs.washington.edu/ai/Mobile_Robotics/postscripts/rgbd-dataset-icra-11.pdf) · [Measured view manifest](angles.json)

Across the 96 sortable views, correct routes rose from 50/96 to **91/96 (94.8%)**. The update sent 5 views to review and 0 to a wrong bin. Correct counts by height sequence (1, 2, 4 in archive order, 32 views each) were 16 → 30, 17 → 29, 17 → 32. Updated counts by azimuth were 24, 22, 24, 21 of 24, respectively.

On the 24 unsupported mug and phone views, false positives changed from 1/24 to **3/24**. The updated model rejected 21/24. Its false routes were coffee mug → Plastic (sequence 1, 270°), coffee mug → Paper (sequence 2, 0°), coffee mug → Plastic (sequence 2, 270°). The previous false route was cell phone → Can (sequence 2, 180°). [Per-view decisions](results/updated-angles.csv)

## Real pears and fruit pictures on packaging

The 21-photo label challenge contains 14 packages with fruit graphics, one rear-view package control and six photos of real food. Correct routes rose from 2/21 to **16/21**. The update sent 1 to a wrong bin and 4 to review. For packages with printed fruit, previous correct / wrong / review counts were 0 / 1 / 13 and updated counts were 12 / 1 / 1. On the six real-food controls, the corresponding counts were 2 / 0 / 4 and 3 / 0 / 3. The rear-view pear can went from Review to Can.

| Photograph | Expected | Previous | Updated |
| --- | --- | --- | --- |
| Pear halves in syrup, metal can | Can | Review | Can |
| Jaouda pear nectar, carton | Paper | Review | Paper |
| Carrefour pear nectar, plastic bottle | Plastic | Review | Plastic |
| Yoga pear drink, plastic bottle | Plastic | General waste | Paper |
| Whole and cut real pear | General waste | Review | Review |
| Real pears on a branch | General waste | Review | Review |

The isolated UW pear was correctly assigned to General waste in 12/12 views, up from 11/12. The Commons whole-and-cut pear and pears on a branch returned the `multiple` status on both photos. [All challenge predictions](results/updated-labels.csv) · [Source pages and per-photo licenses](printed-labels.json) · [Actual pear photograph](https://commons.wikimedia.org/wiki/File:Pear_DS.jpg) · [Yoga bottle](https://world.openfoodfacts.org/product/8001440127571)

The running dashboard returned **Can at 92%** for the pear-halves can in juice. Photo by municorn-calorie-counter-app, with a detection box and dashboard added. [Pear-can dashboard capture](results/pear-can-dashboard.png) · [Open Food Facts](https://world.openfoodfacts.org/product/0024000167242) · [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)

## Test design

The same frozen inputs went through the dashboard’s `POST /api/detect` endpoint in each run. A photo counts as **correct** only when the endpoint returns exactly one object, at or above its category threshold, routed to the labeled bin. A wrong bin is a positive but incorrect routing decision. No detection, an uncertain result, or multiple objects count as **review**. For an unsupported control, any single accepted bin is a false positive. These are single-frame decisions. The live dashboard also waits for agreement over three consecutive frames before confirming a category.

The frozen set includes 294 whole RealWaste photos and 106 annotated TACO crops. Each class has 100 different source photos. General waste covers visible food and scraps. The Can class contains actual drink or food cans. TACO and RealWaste were reserved in full from local fitting and calibration. An audit of 421 evaluation and label-challenge photos against 590 Open Images and 2,527 TrashNet photos found no shared photograph. The ten held-out UW angle-test specimens were absent from all 59 UW development object IDs. Third-party foundation-model pretraining coverage is unknown. [Selection and overlap audit](DATA.md) · [TACO](https://github.com/pedropro/TACO) · [RealWaste](https://doi.org/10.24432/C5SS4G)

The previous system used YOLOE-26s and ResNet-18. The update combines YOLOE object proposals with a SigLIP 2 encoder and a locally fitted classifier. Training used 2,139 photos, with a further 735 used for calibration. The final scene-routing source had SHA-256 `1b815589f35e58d684949851a59161bf67634d14fd42eda743e8ff6a6f60be72`. A regression on a pre-existing website reference can prompted a routing fix before the final rerun. The frozen evaluation manifest and classifier weights stayed fixed. [Model, training data and weight hashes](../SEMANTIC_MODEL.md)

## Reproduce the measurements

From the project root, use the vision Python environment. On a fresh machine, restore the model weights using the project instructions. Build or verify the evaluation images, then start the previous and updated models in separate terminals. [Environment setup](../README.md) · [Model restoration](../SEMANTIC_MODEL.md)

```powershell
$bench = 'vision/benchmark400'
python "$bench/build.py"
python "$bench/build_printed_labels.py"
python "$bench/build_angles.py"

# Terminal A
python vision/benchmark400/serve_evaluation.py --legacy --port 8766

# Terminal B
python vision/benchmark400/serve_evaluation.py --port 8767
```

Run the following in a third terminal. It writes fresh summaries and per-photo CSVs to a separate directory. Each scorer verifies the input identity, and the routing scorer checks the four threshold values echoed by the server.

```powershell
$bench = 'vision/benchmark400'
$out = "$bench/results/rerun"
New-Item -ItemType Directory -Path $out -Force | Out-Null
$ports = @{ baseline = 8766; updated = 8767 }
foreach ($name in 'baseline', 'updated') {
    $endpoint = "http://127.0.0.1:$($ports[$name])/api/detect"
    python "$bench/score.py" "$bench/manifest.json" --endpoint $endpoint --per-class 100 --confidence 0.38 --output "$out/$name-main.json"
    python "$bench/score.py" "$bench/manifest.json" --endpoint $endpoint --per-class 100 --confidence 0.31 --output "$out/$name-31.json"
    python "$bench/score.py" "$bench/angles.json" --endpoint $endpoint --confidence 0.38 --output "$out/$name-angles.json"
    python "$bench/score.py" "$bench/printed-labels.json" --endpoint $endpoint --confidence 0.38 --output "$out/$name-labels.json"
    python "$bench/score_scenes.py" --endpoint $endpoint --confidence 0.38 --output "$out/$name-scenes.csv"
}
```

The 106 full scenes reuse source photos from the main test. The angle and label challenges have their own denominators. [Frozen photo manifest](manifest.json) · [Per-photo scores and summaries](results/)
