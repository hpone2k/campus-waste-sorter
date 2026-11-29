# Four-bin photo data

The fitting split has **3,844 distinct target photographs** and 155 background crops. Each input counts once by original source photo. Augmentation, object boxes and alternate encodings contribute no extra photographs to these counts.

| Target | Fit | Validation | Main test | Vetted supplemental test |
| --- | ---: | ---: | ---: | ---: |
| Paper | 897 | 69 | 100 | 21 |
| Can | 809 | 57 | 100 | 20 |
| Plastic | 907 | 64 | 100 | 20 |
| General waste | 1,231 | 108 | 100 | 20 |
| Background | 155 | 20 | 0 | 18 |
| **Total** | **3,999** | **318** | **400** | **99** |

Background teaches the system when there is no item to route. These samples come from regions outside TACO's annotated litter boxes. The supplemental reserve also retains two visually ambiguous background crops in `additional-test.json`. The scored list in `additional-vetted-test.json` omits those two.

## What the labels mean

**Paper** includes sheets, print publications and cardboard packaging. **Can** includes intact, opened and crushed food or drink cans. **Plastic** includes bottles and other accepted plastic packaging. **General waste** covers food, peels and leftovers along with the project's residual refuse examples. The main test contains 50 food-organic photos and 50 residual-item photos. The residual set includes tissues, wipes, snack wrappers, foam, cigarette ends, gloves and selected worn household items. Intact produce provides additional food examples during fitting. A confidence-based fallback to General waste is a routing decision and is reported separately from recognizing a General waste item.

The main test reuses 350 source photos from the previous 400-photo benchmark. Seven existing tissue photos move from Paper to General waste. Fifty new test photos enter the revised set, comprising seven Paper and 43 General waste cases. All 400 earlier sources stay reserved from fitting and validation, including the 50 omitted from the revised test.

## Supervision and sources

Publisher annotations supply normalized object boxes on **2,006 fitting photos**, comprising 196 Paper, 751 Can, 296 Plastic and 763 General waste photos. An additional **815 fitting photos** have reviewer-approved foreground extents, comprising 379 Paper and 436 Plastic photos. The proposals use background colour, edges and GrabCut. The review file records approval by photo SHA-256. Image-level labels support classifier fitting across the wider corpus. The detector uses source boxes, reviewed extents and background negatives.

| Collection | Fit photos including backgrounds | Source and processing |
| --- | ---: | --- |
| Open Images | 1,462 | Human-annotated boxes for objects including tins, food, toothbrushes, plastic bags, books and envelopes. The Can collection was screened visually against the metal-can definition. Attribution follows the original photo record. [Open Images](https://storage.googleapis.com/openimages/web/download_v6.html) |
| RealWaste | 877 | Original landfill photos with publisher material labels. Project review identified accepted packaging and residual subtypes in selected photos. The author's repository specifies CC BY-NC-SA 4.0. [RealWaste](https://github.com/sam-single/realwaste) |
| TrashNet | 684 | Project-reviewed paper, cardboard and plastic subsets of the photographed waste collection. Repository license is MIT. [TrashNet](https://github.com/garythung/trashnet) |
| TACO | 422 | Source litter annotations supply the target region. Negative crops use regions outside all annotated boxes. Image license metadata varies by contributor and is incomplete on some records. [TACO](https://github.com/pedropro/TACO) |
| UW RGB-D | 277 | Real turntable views grouped by the publisher's physical specimen identifiers. The project's copy is for noncommercial research and education. [UW RGB-D](https://rgbd-dataset.cs.washington.edu/dataset/) |
| Bangladesh recyclable waste | 190 | Shazzad Hossain Mazumder's field photos. Only reviewed photos from the canonical training folder enter the source pool. YOLO boxes and polygon bounds retain the publisher labels for paper, bottles, bags and other plastic. Capture names, timestamps and sequence blocks group related photos. CC BY 4.0. [Zenodo release](https://doi.org/10.5281/zenodo.22043339) |
| UCL Drinking Waste v2 | 87 | Arkadiy Serezhkin's labeled aluminum cans and PET bottles. Sparse selection reduces repeated views. All 87 remain together in fitting. Kaggle lists the release under CC0 and credits TrashNet for a portion of the collection. [UCL release](https://www.kaggle.com/datasets/arkadiyhacks/drinking-waste-classification/versions/2) |

## Leakage checks and repeatability

Run `python vision/closedset/audit_data.py` from the project root to verify the input files and print the four canonical manifest fingerprints. The audit checks source-photo IDs, image and crop SHA-256s, per-image URLs with archive-member identities, and declared specimen or capture groups across fit, validation, main test and supplemental reserve. All pairwise intersections are empty. The split builder also screens perceptual fingerprints under rotation and reflection. Where the source lacks specimen IDs, grouping relies on capture sequences or the photographer.

The original Open Images attribution records resolve all 1,531 photographs in the split. The partitions share zero original Flickr photo URLs and zero original-image MD5s. Older food crops use image-level group identifiers. Three photographers appear in both fitting and validation, and two appear in both fitting and the supplemental test, with different objects in their photos. Examples include cake versus a drinks can, and bread versus a plastic bag.

The training SHA-256 is `fe2fabb6ecba7b1722c6b0b9755ff41ee6d2fcce6a3a5548e45a9ab64323d1b9`. UW contributes 32 physical specimens to fitting, ten other specimens to validation and four others to the main test. The separate angle challenge uses ten more UW specimens in 120 frames, plus 64 frames of eight Columbia COIL-100 objects. A second challenge contains 21 fruit-label and real-food photos from Open Food Facts and Wikimedia Commons. Both challenges are held away from fitting and validation. [COIL-100](https://www.cs.columbia.edu/CAVE/software/softlib/coil-100.php) · [Printed-label manifest](../benchmark400/printed-labels.json)

To reconstruct the Can source pool, run `collect_can_sources.py`, `collect_drink_containers.py` and `prepare_cans.py` from this directory using the project Python environment. The first stages use the official Open Images CSVs and Kaggle v2 ZIP. Source IDs selected during image review live in `can-visual-selection.json`. The resulting pre-split Can pool has 794 distinct originals, including at least 70 explicitly identified food or pantry tins.

## Discarded-packaging training addendum

The second supervised fit adds 232 new source photos to the first release. It includes 58 metal cans (19 TACO, 11 RealWaste, 28 JAMSTEC J-Litter), 58 paper packages, and 116 plastic packages. Ten plastic controls come from separate JAMSTEC dives to reduce the association between an underwater background and the Can label. The remaining paper and plastic photos use publisher-annotated TACO targets screened for visible and identifiable packaging. Each source photo contributes once to the count.

| Material | Distinct photos used to fit the second classifier |
| --- | ---: |
| Paper | 955 |
| Can | 867 |
| Plastic | 1,023 |
| General waste | 1,231 |
| **Total material photos** | **4,076** |

An extra 37 field calibration photos cover 14 cans, five paper items and 18 plastic items. Training and calibration also retain the original background sets. The original YOLO localizer keeps its original 2,821 boxed material photos. An audit found zero intersections in declared groups, source-photo IDs, checksums and per-photo URLs across the enlarged fit, calibration and prior reserved evaluation sets. The fresh external comparison uses additional source checks. [Field can manifest](data-field-cans.json) · [Field packaging fit manifest](field-packaging-fit.json) · [JAMSTEC plastic controls](field-jl-plastic-controls.json) · [JAMSTEC dataset and usage terms](https://www.jamstec.go.jp/datadoi/doi/10.17596/0004172.html)
