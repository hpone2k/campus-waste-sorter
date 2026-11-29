# Additional discarded-can photographs

The second can training run used 58 fitting photographs and 14 development photographs. Each row in `data-field-cans.json` includes the full frame, its SHA-256 digest, its assigned split, and normalized object bounds in xmin, ymin, xmax, ymax order.

| Collection | Fitting cans | Development cans | How the bounds were obtained |
|---|---:|---:|---|
| TACO core | 19 | 3 | Human COCO annotations for drink or food cans, manually checked against the photo |
| RealWaste | 11 | 7 | Hand-marked approximate extent on a reviewed Metal source photo |
| JAMSTEC J-Litter | 28 | 4 | Human COCO beverage-can bounds, checked against the source crop |

`field-jl-plastic-controls.json` adds ten fitting photos and four development photos of discarded plastic bottles in the same marine environments. The split follows the dive across both categories. One photo per dive per class was eligible. The marine input includes aged labels, distortion and low light. The two ground collections contribute 40 of the 72 cans.

`field-ground-development.json` contains a separate development panel of 34 discarded cans, six plastic bottles and two paper items. It was created after the fit inputs were frozen and was reserved for threshold selection. All 42 images have distinct group IDs. Ground litter appears among leaves, against street surfaces, and beside paths. Human review checked both the community-submitted target and the surrounding scene.

## Provenance and separation

- The TACO core and community annotation files are dated by upstream revision `3844bcd3535cd12ec0218494d1d79f1372f553cc`. The community annotations receive separate review. Each selected target retains the upstream box, annotation ID, source photo URI and the publisher's per-photo license value. Some TACO core photos have unspecified license metadata. The source link and credit are provided for local research use. [TACO project, credits and licensing](https://github.com/pedropro/TACO#license) · [Community annotations](https://github.com/pedropro/TACO/blob/3844bcd3535cd12ec0218494d1d79f1372f553cc/data/annotations_unofficial.json)
- RealWaste photos were retrieved from the author repository, revision `156e8e9154eeb163df30fcfd767f55b19633bb06`. The author lists CC BY-NC-SA 4.0. Previous Metal image IDs and their complete ten-image capture blocks were excluded. Concrete-floor backgrounds, similar brand impressions and repeated visible dent patterns were compared against the reserved photographs. Foil, scrap, aerosol bottles, separated lids and ambiguous containers were excluded. [RealWaste author repository](https://github.com/sam-single/realwaste)
- JAMSTEC owns the J-Litter deep-sea photographs. The image metadata in the published COCO file specifies CC BY-NC-SA 4.0. The manifest records the original name and the archived source bytes. Its public mirror is pinned at `2ad2bdaa094aea00052541612008cc2d30ed5613`. [JAMSTEC dataset record and usage policy](https://www.jamstec.go.jp/datadoi/doi/10.17596/0004172.html) · [Mirrored files](https://huggingface.co/datasets/LianhangZ/J-Litter)
- Source identities, normalized Flickr/other photo URLs, byte digests, full-frame and target crop perceptual hashes were checked. The perceptual check compares all eight rotation/mirror variants with a Hamming threshold of seven. The development panel additionally checks all 1,500 original TACO scenes and their visible annotated regions, the main and supplemental frozen partitions, and the 128-image blind field manifest as it stood at panel freeze. Community images are grouped by source capture blocks or OpenLitterMap path segments. Unknown physical identity cannot be proved from independent photos.
- The development panel SHA-256 is `fb344b33d78eee0531563403e1eacd13ccc9936e167ee0bc92c8fee58ef764d3`. No predictions were used in photo selection.

## Restore or verify

From the project root, run `python vision/closedset/fetch_field_additions.py` using the project Python environment with Requests and Pillow. To verify all existing bytes without contacting the sources, append `--verify-only`. Byte-exact restoration of JPEG derivatives requires a compatible Pillow/libjpeg build and an unchanged upstream source rendition.
