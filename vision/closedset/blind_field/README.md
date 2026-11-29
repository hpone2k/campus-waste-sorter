# Blind packaging and food-residue photographs

The external test contains **128 source images, 32 per routing category**. A reviewer selected photos using publisher labels, item visibility and the project's sorting rules before either release scored the images. The manifest SHA-256 at freeze was `fe9d8da98bc8e863649b1759a4f74d5371122a276a4a4f3d734beeb7132113aa`. Both releases must use these same bytes and ordering. The model developer was blinded to the selected photos and the baseline results. [Locked manifest](manifest.json) · [Freeze record](freeze.json)

| Expected bin | Subjects | Field | Tabletop | Isolated |
|---|---|---:|---:|---:|
| Paper | 21 cardboard or boxes, 10 newspapers, 1 other paper | 15 | 12 | 5 |
| Can | 22 TrashBox beverage cans, 2 TrashBox metal packaging photos, 8 identifiable Commons cans | 16 | 12 | 4 |
| Plastic | 27 bottles, 4 cups, 1 bag | 14 | 12 | 6 |
| General waste | 11 outdoor discarded cigarette butts, 11 Commons food-residue photos, 10 cafeteria plates with leftover food | 22 | 10 | 0 |

The 67 field photos have ordinary surroundings such as pavement, grass, recycling stacks or an on-site pile. The 46 tabletop photos show items in a handling, domestic or cafeteria setting. The remaining 15 have isolated backgrounds. Several images contain several items from the same bin category. A `multiple`, `none` or `uncertain` response counts as no single route. The score measures whether the website issues the expected decision for the photograph. This corpus has image-level labels and cannot measure localization IoU. The deliberately balanced categories and these viewing conditions differ from a campus camera's day-to-day traffic.

## Paired release result at 0.38

Both releases issued the same routing decision and status on all 128 inputs. Each made 85 correct single routes (66.4%), 10 incorrect single routes, and 33 decisions without a single route. Correctness among accepted single routes was 85/95 (89.5%). Each routed 48/63 clearly single-item frames correctly (76.2%), with 7 wrong and 8 without a single route. Under the prespecified sensitivity exclusions each reached 82/125 (65.6%). Confidence or other detection-record details differed on three photos. [Per-photo V1 records](../results/blind-v1.csv) · [Per-photo V2 records](../results/blind-v2.csv) · [Paired comparison and strata](../results/blind-paired.json)

| Expected bin (32 each) | Correct single | Wrong single | No single |
|---|---:|---:|---:|
| Paper | 28 | 2 | 2 |
| Can | 13 | 3 | 16 |
| Plastic | 21 | 5 | 6 |
| General waste | 23 | 0 | 9 |

All 23 frames that returned multiple detections included the expected class. In 21 of those frames, every detected item had the expected class. In a chute configured for one object per decision, these 23 frames still require another presentation. [V1 strata](../results/blind-v1-strata.json) · [V2 strata](../results/blind-v2-strata.json)

## Physical-item count and sensitivity analysis

A second review saw only the frozen source photos while labeling each frame as one clearly distinguishable sortable item (63), multiple such items (58), or unclear (7). Separately movable objects, including separated loose food scraps or newspaper copies, count individually. An attached banana peel, a folded box, an egg carton, or a single can with its removed lid counts as one item. Background scenery and incidental people are outside this count. Ambiguous assemblies or competing context are marked unclear. Count labels were frozen before V2 predictions, after the initial V1 score. The same labels and denominators apply to both releases. [Per-photo annotations](item-counts.json)

A closer count review found two probable related TrashBox Paper pairs that passed the perceptual hash screen. `news_paper 169.jpg` appears related to `news_paper 122.jpg` and `news_paper 136.jpg` appears related to `news_paper 41.jpg` with a different background. A third file, `beverage_cans 250.jpg`, has an artist signature and may be a photorealistic drawing. The primary analysis retains every locked image. A secondary 125-image sensitivity analysis drops exactly 169, 136 and the signed can, specified before V2 ran. The 63 clearly single-item photos do not include any of these three. The authors' web-sourced images prevent proving that every photographed object and background is independent. [Annotation lock and flags](item-counts.json)

## Sources and selection

- **TrashBox, 99 images.** These came from the authors' external test folders at commit `bdd4fca5c46615695a0995ba297becbac80db8ae`. Candidates were taken in deterministic order from material-specific subfolders. The reviewer excluded graphics, ambiguous materials, many catalog photos, and scenes with competing plausible target categories. The author repository contains web-sourced photos and requests citation. Individual original rights are not consistently specified. JPEGs remain in the local runtime cache. [Author repository](https://github.com/nikhilvenkatkumsetty/TrashBox-testandvalid) · [Authors' paper](https://ieeexplore.ieee.org/document/9770922)
- **Wikimedia Commons, 19 images.** The reviewer selected 8 metal cans and 11 identifiable food discards, including banana peel and kitchen scraps. The manifest records the individual author, source page, license, source SHA-1 and SHA-256 of the exact input. Where available the input is a Commons-generated thumbnail. [Wikimedia Commons](https://commons.wikimedia.org/) · [Per-file source and credit](manifest.json)
- **HPI / AI Service Centre Berlin-Brandenburg, 10 images.** Each photo shows plate leftovers for a different receipt and dish in a cafeteria test kitchen. The selected receipts have positive summed per-ingredient returned quantities. Only one camera view per receipt was used. The source's split name describes the upstream archive. Both archives were reserved from our fitting process. [Dataset and CC BY 4.0 license](https://huggingface.co/datasets/AI-ServicesBB/food-waste-dataset) · [Acquisition project](https://github.com/aihpi/pilotproject-food-waste)

All three sources were reserved from the candidate's training, validation and threshold calibration. The audit compared SHA-256, available publisher IDs and 64-bit perceptual hashes against prior project manifests, full local source and cropped photos, the entire original TrashNet archive, previous benchmarks, printed-label controls, multi-view sources and the latest available development photos. Perceptual comparison used quarter turns and horizontal reflections. Candidates at Hamming distance 8 or below from a prior or already selected image were skipped. Six exact/ID overlaps and two perceptual matches were excluded during selection. The prior inventory contained 12,510 distinct readable image byte streams and 6,984 source-ID pairs. Original author photo titles and tangible objects may recur across independent projects. Perceptual hashing has limited sensitivity to deep crops, web-source provenance is incomplete, and backbone pretraining photo inventories were unavailable.

## Reproduce

Run from the project root with the vision Python environment. `verify.py` validates the locked manifest and every local image SHA-256. Pass `--fetch` to recover missing images from the listed publishers. Rebuilding HPI entries requires DuckDB in addition to Pillow and Requests. Upstream image replacement produces a checksum failure. The source collection and perceptual audit scripts document the pre-freeze selection.

```powershell
python vision/closedset/blind_field/verify.py --fetch
python vision/closedset/blind_field/prepare_http.py
python vision/closedset/evaluate.py vision/closedset/blind_field/http-inputs.json vision/closedset/results/blind-v1.csv --endpoint http://127.0.0.1:8767/api/detect --confidence 0.38
python vision/closedset/blind_field/strata.py vision/closedset/results/blind-v1.csv
```

The HTTP endpoint accepts up to 24 megapixels. One original 4096×6144 image exceeded that limit. The input preparation step fits it to 853×1280 using an aspect-preserving Lanczos resize and writes a lossless PNG. The other 127 request bodies are the original published bytes. Original and derived photo digests are recorded together. The exact 128-body manifest SHA-256 is `8e795fdee688a777cf75b0ede599ada1d5fd8420f339624b5c5c2159500abf59`. [Exact HTTP input manifest](http-inputs.json)

Use the candidate's frozen endpoint and a different output filename for a paired comparison. The evaluator sends 0.38 for all four classes, verifies the server's echoed thresholds, and saves the returned boxes, routing status, model identifier and single-category decision for every input.
