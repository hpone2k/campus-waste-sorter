# Waste400 photo set

The fixed evaluation set has 400 distinct source photographs. Each of the four sorting categories contributes 100. Every row in `manifest.json` identifies one upstream photograph and one local input. The manifest was selected from the source photographs and annotations before model scoring. The project reserves **all of TACO and RealWaste**, including their mirrors, from its training and calibration.

## Rebuild or verify

Run these commands from the repository root using a Python environment with Pillow. The reference JPEG encoder used Pillow 12.3.0 on Windows. Each download, input and output checksum must match the manifest. A change in an upstream file or in the crop encoding produces an error.

```powershell
python vision/benchmark400/build.py
python vision/benchmark400/build.py --verify-only
```

Input paths in the manifest are relative to the repository root. Photos are kept in `vision/.runtime/waste400/images/`. The builder skips valid local files. It can fetch any missing photo individually, without downloading whole datasets. It never sends an image to a recognition service.

## Label selection

| Category | Evidence for the label |
| --- | --- |
| Paper | TACO paper and paperboard annotations, plus RealWaste Paper and Cardboard. Examples include documents, newspapers, paper bags, folded cartons and corrugated boxes. |
| Can | The 43 selected TACO specimens have the **Drink can** annotation. The 57 RealWaste Metal photos each visibly show a food or drink can. Review excluded foil, trays, loose lids, tools, aerosol containers and ambiguous metal fragments. Upright, flattened, dented, side-on and end-on cans remain. |
| Plastic | TACO specific plastic-object annotations and visually reviewed RealWaste Plastic examples. Shapes include bottles, lids, food tubs, clamshells, film and bags. |
| General waste | Visible food or food remnants in RealWaste Food Organics, including peels, vegetable trimmings, bread, fruit, pizza and fish remnants. Review excluded opaque packaged food, closed printed compost bags and unclear fragments. |

TACO contains contextual photographs of litter in streets, grass and other outdoor settings. A TACO input is a crop around an actual annotated item, with surrounding scene retained. The manifest stores the COCO annotation ID, source class, decoded source dimensions, orientation handling and integer crop coordinates in left/top/right/bottom order. Each crop is limited to 640 pixels on its longest side. These annotations supply the target's position **before** inference. Results on this subset describe recognition of a prelocalized object. They do not measure full-scene object localization.

RealWaste inputs are whole, unmodified JPEGs from the authors’ collection of discarded objects. Visible material, object type and competing items were reviewed before selecting the final set. Some paperboard products have coatings, some plastics are soiled or translucent, and some decaying food fragments have little recognizable structure. The two collections have different backgrounds and viewpoints. Their camera angles were not measured in degrees. Distinct photos may show the same physical product from different viewpoints.

| Frozen input source | Paper | Can | Plastic | General waste | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| TACO annotated crop | 36 | 43 | 27 | 0 | 106 |
| RealWaste whole frame | 64 | 57 | 73 | 100 | 294 |
| Total | 100 | 100 | 100 | 100 | 400 |

The 64 RealWaste paper specimens comprise 37 labeled Paper and 27 labeled Cardboard. Source and category frequencies differ. In particular, the full General waste set shares RealWaste’s capture conditions.

## Provenance and duplicate checks

- Each record contains its `source_id`, `source_label`, retrieval `url`, `source_sha256` of the downloaded upstream image, and `sha256` of the exact local JPEG passed to evaluation. A TACO crop also records `crop_xyxy`. A full-frame RealWaste record has a null crop.
- Source photo IDs, upstream hashes and input hashes must each be unique across the entire set. Two crops from the same parent photo cannot both count.
- During selection, a 64-bit perceptual hash of each candidate was compared against already accepted inputs. A Hamming distance of seven bits or fewer excluded the candidate. Exact-byte matches against the local TrashNet training archive and perceptual matches within four bits were also excluded. This catches near-identical images but does not identify every repeated object or guarantee independence from the original pretraining data of a third-party model.
- RealWaste images were retrieved from author repository revision `156e8e9154eeb163df30fcfd767f55b19633bb06` and matched to the listed Git blob hash. TACO’s index was read from revision `70479ad9adc3da971a8ae75ac97eb1026910eec7`.

## Independent training-source overlap audit

The audit used the frozen Waste400 manifest (SHA-256 `7a2f71c5a2ce0d2d1b5f5a8be9cbe0a78e0e3659a724c21793c807d5fe9a093a`), the 21-photo printed-label challenge and the exported semantic training manifest (gzip SHA-256 `962e86297af71820af973e14567d8e1faaefd6290af8e9ab0e06917e2c65b83e`). It compared source records and pixels without running the sorter. All 421 evaluation inputs, all 106 uncropped TACO originals, and all 21 full-resolution Open Food Facts or Wikimedia Commons challenge originals were available. Whole-frame RealWaste images already equal their originals. This gave 548 distinct file renditions for comparisons.

* **Source IDs.** All 590 downloaded Open Images crops correspond to 590 distinct source records with a Flickr ID and original MD5, comprising 457 training and 133 validation photos. None of the 48 explicit TACO Flickr photo IDs or the one additional Flickr photo ID found in Wikimedia attribution matched the Open Images records. The remaining benchmarks expose IDs in different namespaces. Two Wikimedia photographer profile links did not identify a specific Flickr photograph.
* **File checksums.** The 548 evaluation-side files produced zero original-MD5 matches against Open Images and zero SHA-256 matches against downloaded Open Images crops. SHA-256 also found zero matches against the entire TrashNet archive, encompassing 1,610 training photos, 417 validation photos and 500 held-out photos. The audit checked each Open Images crop against its stored SHA-256.
* **Perceptual comparison.** Each evaluation file was EXIF-oriented, resized to 32×32 grayscale and compared using a 64-bit DCT hash in four quarter turns plus their reflections. Every pair within eight Hamming bits was reviewed side by side. Waste400 versus TrashNet yielded 33 candidates (22 train, 5 validation, 6 held out). All were distinct scenes, often similarly placed dark caps or centered containers against light backgrounds. None were the same photograph. Waste400 versus Open Images and the printed-label challenge versus either collection yielded zero candidates. The minimum distances for those three comparisons were 10, 10 (printed versus TrashNet), and 12 (printed versus Open Images), respectively.
* **UW object groups.** All ten held-out physical object IDs from the 120-view angle challenge were absent from the exported 684 UW development views and their 59 object groups. This was also verified against both 288-view local UW manifests and the 396-view supplemental source manifest. All sources use the UW archive's object ID, so another frame from the same training specimen would be detected even if its pixels differed.

The audit found no shared photographs or UW object IDs at these thresholds. Heavily cropped or edited reuse under another ID can evade full-frame perceptual hashing. The procedure compares the project’s known training and calibration assets. Foundation-model pretraining photos are outside its verified coverage.

To reproduce from the populated local development and evaluation datasets, run the following command in the vision environment (NumPy 2 or later, OpenCV, Pillow and the project's material training dependencies). It retrieves missing upstream originals and uses the cached Commons attribution pages' extracted IDs when available. The JSON report records candidate paths, distances, cohort counts, source identity comparisons, and UW groups.

```powershell
python vision/benchmark400/audit_sources.py
```

The report is saved at `vision/.runtime/waste400/source-overlap.json`.

## Attribution and usage

**TACO.** Pedro F. Proença and Pedro Simões. *TACO: Trash Annotations in Context for Litter Detection* (2020). The manifest preserves the attribution or license label supplied by TACO for each selected image. OpenLitterMap photos credit OpenLitterMap & Contributors. A bare “CC” in the source metadata does not specify a particular Creative Commons license or grant unrestricted redistribution. Consult the original photograph and its terms for reuse. [Source annotations](https://github.com/pedropro/TACO/blob/70479ad9adc3da971a8ae75ac97eb1026910eec7/data/annotations.json) · [Research paper](https://arxiv.org/abs/2003.06975) · [OpenLitterMap](https://openlittermap.com/)

**RealWaste.** Sam Single, Saeid Iranmanesh and Raad Raad (2023), *RealWaste*. The authors’ repository identifies CC BY-NC-SA 4.0. UCI lists CC BY 4.0 for its deposit. This builder retrieves the author-hosted images and retains both notices. [Author repository and terms](https://github.com/sam-single/realwaste/blob/156e8e9154eeb163df30fcfd767f55b19633bb06/README.md) · [UCI dataset](https://doi.org/10.24432/C5SS4G) · [Research paper](https://doi.org/10.3390/info14120633)
