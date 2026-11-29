# Four-category visual sorter

The classifier is an EfficientNet V2-S initialized from supervised ImageNet weights. Its material head has four fixed outputs, Paper, Can, Plastic and General waste. A separate binary head learns whether an item is present. The localizer is standard YOLO11s initialized from supervised COCO weights and fitted to the same four categories. Both models run on the laptop.

## Training and development results

| Category | Distinct classifier training photos | Distinct detector training photos | Publisher-annotated photos | Visually reviewed foreground extents |
| --- | ---: | ---: | ---: | ---: |
| Paper | 897 | 575 | 196 | 379 |
| Can | 809 | 751 | 751 | 0 |
| Plastic | 907 | 732 | 296 | 436 |
| General waste | 1,231 | 763 | 763 | 0 |

Both fits also used 155 background photos. The selected EfficientNet checkpoint came from epoch 5 of 7. On grouped calibration images it classified all 298 material crops correctly and separated all 20 backgrounds. A separately trained, aspect-preserving ResNet-18 comparison classified 292 of the 298 crops correctly. The deployed release uses EfficientNet for material recognition.

YOLO11s trained for 12 epochs. Validation of the stripped release checkpoint measured 0.771 box precision, 0.776 recall, 0.813 mAP50 and 0.615 mAP50–95 across 106 annotated objects on 115 images, including 20 backgrounds.

The full sorting pipeline returned the expected decision on 313 of 318 grouped development images. The per-category results were 67/69 Paper, 56/57 Can, 64/64 Plastic, 107/108 General waste and 19/20 empty background crops. These images were used for model development. The four dashboard references routed correctly at every quarter-turn, 16/16. Median warm end-to-end inference was 78 ms on the laptop RTX 4060 during that replay. On three full annotated development scenes containing clearly separated objects, it signaled multiple objects on two and treated one seven-item food scene as a single item. [Release weights, checksums and counts](release.json)

## Sorting behavior

One detected item routes to its identified category when it clears that category’s confidence setting. If the estimate is ambiguous or below the selected threshold, the route is General waste. The API sets routing_reason to ambiguous or below_threshold, preserves the candidate and its confidence, and reports the actual estimated probability for General waste. The dashboard shows “Fallback” in this case. A confident General waste classification is a separate result. An empty frame stays idle, and multiple distinct items pause the single-item route.

When the fixed-category localizer misses a centered item, the classifier can use its object-presence score and a connected foreground region or a spatial activation region. This last region is approximate. Four quarter-turns of each crop contribute to the material estimate. Training also uses camera roll, mild perspective variation, lighting and blur. Different real physical views remain important for evaluating foreshortening and occlusion.

## Rebuild

From the project root, use the environment that runs the local dashboard. The training environment uses PyTorch 2.11.0+cu128, torchvision 0.26.0+cu128, Ultralytics 8.4.143, OpenCV, NumPy and Pillow. The GPU is optional for inference. The manifest paths point to the actual training photos within the local project cache.

1. Supply the frozen train.json and val.json in this directory and their referenced photos. Each entry identifies the source photo and its physical group. Duplicate SHA-256s and cross-split physical groups are checked. Fine-tuning requires at least 501 distinct training photographs per material.
2. Run the classifier training command. Each original fit photo is loaded every epoch. Source boxes can isolate an annotated object for classification. Image-only labels also contribute to the classifier.
3. Place the official YOLO11s weights at vision/.runtime/fourclass-pretrained/yolo11s.pt. Provide the reviewer-approved supplemental extents in material-localization.json for photos without publisher boxes. The localizer reads publisher box labels and reviewed extents. Positive images without either kind of box do not enter its detection loss.
4. Run detector training and replay the development checks. Frozen weights are written to vision/closedset/weights/. Development logs and per-class supervision counts are written to vision/.runtime/fourclass-training/.

~~~powershell
python -m vision.closedset.train_classifier
python -m vision.closedset.train_detector
python -m vision.closedset.validate_development
python -m unittest discover -s vision -p "test*.py"
~~~

## Pretrained sources

The torchvision checkpoint is efficientnet_v2_s-dd5fe13b.pth, SHA-256 dd5fe13b1d60ec15317ccc8ca158186e134d3366c3dde9cb9a4e301f2dc66c74. The initial YOLO11s checkpoint is from Ultralytics release v8.3.0, SHA-256 85a76fe86dd8afe384648546b56a7a78580c7cb7b404fc595f97969322d502d5. Source photo licenses and attributions are recorded in the manifests. [Torchvision EfficientNet V2-S](https://docs.pytorch.org/vision/stable/models/generated/torchvision.models.efficientnet_v2_s.html) · [Ultralytics YOLO11](https://docs.ultralytics.com/models/yolo11/) · [YOLO11s release weights](https://github.com/ultralytics/assets/releases/download/v8.3.0/yolo11s.pt)
