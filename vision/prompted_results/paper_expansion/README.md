# Crumpled-paper photo comparison

At the default 38% minimum for each bin, the **released model routed 4/16 photos to Paper (25%)**, compared with **1/16 (6.25%)** for the previous model. Four of its wrong routes went to Plastic, four to General waste and one to Can. Three photos had no single route. The model still struggles with wrinkled and printed paper. [Released per-photo results](release-crushed.csv) · [Four-category comparison](../README.md)

Enabling all 37 prompts without comparing competing material matches gave six correct routes but reduced accuracy on the separate four-category test. On this panel the unrestricted trial gained six correct routes and lost one. The crumpled advertising paper in `paper536.jpg` yielded two “crushed paper” detections in that trial. Its dashboard status was multiple, so it failed the single-route test. [Baseline and unrestricted trial totals](comparison.json) · [Baseline per-photo results](baseline.csv) · [Unrestricted trial per-photo results](expanded.csv)

| Same 16 inputs | Correct Paper | Wrong bin | No single route |
|---|---:|---:|---:|
| 32 prompts, `prompted-yoloe-26s-four-v2-2026-11-28` | 1 | 12 | 3 |
| 37 prompts, unrestricted trial | 6 | 7 | 3 |
| 37 prompts, released with competing material comparison | 4 | 9 | 3 |

Four of the unrestricted trial's seven wrong single decisions routed to Plastic, two to General waste and one to Can. Three of the Plastic cases matched “crushed plastic bottle.” The no-single results were two multiple detections and one empty frame. Five of the six correct singles matched “crushed paper” and one matched “folded sheet of paper.” The dashboard includes `paper123.jpg` from this panel as its **Crushed paper** reference photo.

## Images and interpretation

A reviewer inspected contact sheets of all 594 images in the publisher's Paper folder and enlarged a shortlist. Sixteen originals showing visible crushing, folding or extensive wrinkling were selected before either model scored the panel. They span white and handwritten paper, glossy multicolored advertisements, ruled paper and brown kraft paper. The panel contains no non-Paper controls, so it measures correct recognition on this selected subtype and provides no estimate of false Paper routes for other waste. The plain tabletop, lighting and appearance of the source limit generalization to an ESP32-CAM scene. The publisher supplies image IDs but does not identify every physical sheet. [Frozen selections and individual descriptions](manifest.json) · [TrashNet source](https://github.com/garythung/trashnet/tree/6fa2b878c6c1b4304b91109070ce0edf9279bb31) · [MIT license](https://github.com/garythung/trashnet/blob/6fa2b878c6c1b4304b91109070ce0edf9279bb31/LICENSE)

All 16 photo SHA-256 values are distinct and disjoint from the project's canonical 400-photo test. An eight-orientation 64-bit perceptual hash comparison gave minimum Hamming distances of 12 from that test and 14 within this panel. The photos have no exact byte matches in the historical closed-set train/validation manifests. A separate, older semantic model used 10 in training and 2 in validation. This project-level source overlap and the curated one-class sample make this a targeted diagnostic. Pretraining exposure cannot be excluded. Both prompted releases received exactly the same original JPEGs, verified by SHA-256, through the photo endpoint. No camera input or data augmentation was used.

After deployment, all 416 photos were replayed on the live dashboard server. Each detection, box, score and route matched the staged release. In the browser, both the built-in crushed-paper example and an upload of the same file showed **Crushed paper**, **Paper**, **72%**. Raising only the Paper minimum to 100% produced a General waste fallback. Resetting the sliders restored the Paper route. The ESP32 Wi-Fi endpoint also returned three camera frames using the released model.

`build_panel.py` extracts the 16 source JPEGs and checks the immutable manifest. Its SHA-256 is `73dd3b6573f0dc4e7aff4ef86141c1f265f7f553df7ec9e0c8e9a71282c7f30d`. Each CSV and JSON was recorded through `vision/closedset/evaluate.py` with `--confidence 0.38`.

