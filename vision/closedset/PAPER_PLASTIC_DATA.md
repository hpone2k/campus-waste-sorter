# Paper and Plastic training photographs

The frozen source manifest contains **828 Paper and 765 Plastic photographs** before the project's grouped validation and additional test splits. Each input is an original published image or its source-supplied, resized JPEG. There are no synthetic rotations in these counts. Training and test identities are assigned in the combined manifests. [Candidates](data-paper-plastic.json) · [Final split and evaluation](RESULTS.md)

| Source | Paper | Plastic | Source labels and rights |
| --- | ---: | ---: | --- |
| TrashNet | 539 | 226 | Strictly the project's earlier fitting split, using original paper, cardboard and plastic source files. The author repository supplies the MIT license. [Source](https://github.com/garythung/trashnet/tree/6fa2b878c6c1b4304b91109070ce0edf9279bb31) |
| RealWaste | 214 | 395 | Author-hosted cardboard, paper and plastic images. The repository states CC BY-NC-SA 4.0. Its UCI deposit states CC BY 4.0. Each selected file matches the Git blob in the pinned author revision. [Author repository](https://github.com/sam-single/realwaste/tree/156e8e9154eeb163df30fcfd767f55b19633bb06) · [UCI](https://doi.org/10.24432/C5SS4G) |
| Southeastern Bangladesh field scenes | 75 | 120 | Shazzad Hossain Mazumder's 2026 CC BY 4.0 release. The published canonical training export includes source polygons and boxes, EXIF-oriented and resized to 640×640. The per-export YAML supplies the class order. We preserved whole images and all selected native bounds. [Source and license](https://doi.org/10.5281/zenodo.22043339) |
| UCL Drinking Waste v2 | 0 | 24 | A small sample of original PET bottle photographs with supplied bounding boxes. The parent collection photographs the same specimens in multiple poses. All UCL images share one acquisition group. The dataset listing states CC0. [Author release](https://www.kaggle.com/datasets/arkadiyhacks/drinking-waste-classification/versions/2) |

Candidates were screened visually. Identifiable tissue, visibly heavily soiled paper, foam, uncertain materials and obvious repeated views were excluded. Accepted objects include sheets, books or magazines, paperboard packaging, cardboard boxes, rigid food tubs, clear clamshells, drink and detergent bottles, lids and identifiable plastic bags. Broader subtype names in the manifest preserve uncertainty in the source annotation. The whole-source RealWaste embargo in the earlier semantic experiment does **not** apply here. This training run shares the authors' environment and capture style with the RealWaste portion of the evaluation. That limits independent-source generalization claims.

The selector compared exact file hashes and 64-bit perceptual hashes for four quarter turns and their reflections. It excluded candidates within eight bits of a held photo or previously selected photo, including the frozen 400, full TACO sources, printed-label challenge, held UW angle images and dashboard examples. The published photos have source IDs, but most collections do not identify repeated physical items. The group field keeps nearby acquisition blocks together, with all UCL views under one identifier. Distinct accepted photos do not imply that each depicts a different product.

## Localization labels

The Bangladesh and UCL bounds come from the publishers. The separate SHA-256 keyed foreground-box file covers **414 Paper and 484 Plastic photos** whose publishers supplied only a photo-level class. On plain-background photos, a robust color fit along the border, edge information and GrabCut proposed one foreground extent. A separate visual pass checked every proposal overlaid on its original image, rejecting partial labels, isolated shadows, large excess margins and indistinct subjects. Only approved estimates are present. These approximate boxes are available for detector training and are counted separately from native annotations. [Approved extents](material-localization.json) · [Review decisions](material_box_review.json)

## Rebuild

From the project root, use the vision Python environment. The UCL collector uses its separately documented source archive. Local originals are stored under `vision/.runtime/closedset-data`. The fixed source manifests preserve the image and archive identities needed to recheck a rebuild.

```powershell
python vision/closedset/fetch_realwaste_materials.py
python vision/closedset/collect_field_materials.py
python vision/closedset/collect_drink_containers.py
python vision/closedset/collect_materials.py
python vision/closedset/prepare_material_boxes.py
```
