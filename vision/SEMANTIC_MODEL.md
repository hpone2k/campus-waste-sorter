# Earlier waste recognition model

This page documents the previous semantic sorter and its training run. The dashboard now uses a four-category supervised detector and classifier. [Current sorter and evaluation](closedset/RESULTS.md)

The semantic sorter used Google's SigLIP 2 B/16 vision encoder, a locally trained waste classifier and the project's YOLOE-26s object detector. Images stayed on the laptop. The text encoder and tokenizer ran during preparation. [Google model card](https://huggingface.co/google/siglip2-base-patch16-224) · [SigLIP 2 paper](https://arxiv.org/abs/2502.14786) · [Ultralytics YOLOE](https://docs.ultralytics.com/models/yoloe/)

## Routing and confidence

The classifier compares 105 descriptions of physical objects with whole-frame and object-crop embeddings. Descriptions include printed packaging, real food scraps, glass, common desk objects and empty backgrounds. A regularized linear classifier adjusts the language-based scores. The adjustments are bounded to preserve evidence for unfamiliar items. Predictions average each category's two strongest logits across four quarter-turns. A scalar temperature fitted on development images scales the scores before softmax.

The public labels are Plastic, Paper, Can and General waste. The last category covers food. An internal fifth class handles unsupported items. Confidence is a model estimate. The object detector groups nested proposals before classification. When there is no suitable proposal, the system can localize a prominent item using a connected foreground region or the spatial contrast between positive and negative text evidence on the 14-by-14 image patch grid. That fallback gives an approximate extent. Distinct qualifying objects produce a multiple-item decision. Per-category sliders filter the already identified objects.

For a single localized object, a packaging background can dominate the full image. When the crop classifier recognizes a can at 0.80 or higher, YOLOE can independently corroborate its metal-can shape. The object boxes must overlap by at least 0.55 IoU and the shape score must reach 0.50. If the original view lacks that evidence, two alternate quarter-turns must independently locate the same can. The reported score takes the lower of the crop and shape scores. This correction restored the original drink-can reference at all four rotations. All 16 combinations of reference and quarter-turn produced the corresponding single-item route.

## Development data

The adaptation used 2,139 source photos to fit the classifier and 735 to choose the logit adjustment limit, temperature and rejection margin. The fit added one rotated view of each photo. Development scores included all four quarter-turns of each photo as one observation. Source and category weighting reduced the influence of the largest dataset.

| Collection | Fit photos | Development photos | How the images were selected |
| --- | ---: | ---: | --- |
| TrashNet | 1,280 | 320 | Paper, cardboard, plastic and glass from grouped train and validation splits. Glass supplies negative examples. |
| Open Images V5 | 457 | 133 | Bounded objects including cans, food, paper, bags, electronics and people. All crops from an original photo share a split. |
| Washington RGB-D | 402 | 282 | 59 physical specimens in total, including labeled food cans, cartons, bottles, real produce and household objects. Each specimen belongs to one split. |

The development classifier selected the correct physical class or rejection for 710 of the 735 photos. At the default 0.38 score and the fitted 0.02 probability-gap threshold, 533 of 549 routed photos had the correct class. These figures measure the crop classifier on calibration data. Field performance also depends on lighting, object localization, clutter and camera distance. The project’s independent evaluation uses separate photos. TACO, RealWaste, COIL and the project's reserved UW specimens were excluded from this adaptation.

The end-to-end development replay completed 681 of 735 routing decisions correctly, counting the expected single route for a target and a withheld single route for an unsupported item. The localized can check produced identical outcomes on these 735 photos and recovered the four failing rotations of the website’s drink-can reference.

The frozen manifest records every selected source image, split and label. Open Images records also include the source Flickr ID, creator, landing URL, original MD5, crop coordinates and license. The academic RGB-D provider restricts its data to noncommercial research and educational use. The manifest contains metadata. Download original photos under their source terms. [TrashNet](https://github.com/garythung/trashnet) · [Open Images](https://storage.googleapis.com/openimages/web/index.html) · [UW RGB-D](https://rgbd-dataset.cs.washington.edu/dataset.html)

## Weights and notices

| Local file | Source and changes | SHA-256 |
| --- | --- | --- |
| siglip2-b16-vision.safetensors | Google SigLIP 2 B/16, revision 75de2d55ec2d0b4efc50b3e9ad70dba96a7b2fa2. Vision tower extracted and converted to FP16. | a20ef8062a8d15cd549eb99c4bfad69ef13721680d756ce2844348ad6bd6493d |
| waste-semantic-head.pt | Locally fitted material head, calibration parameters and 105 frozen SigLIP text vectors. | 0b78c1e94aa5d370bc9c47ab35a1942d1e8b49cab75a72d061412d9ae5b239e7 |

The Google checkpoint is released under Apache License 2.0, included in the weights directory. Google and the SigLIP 2 authors are the source of the pretrained vision and text parameters. The original checkpoint SHA-256 is 612923381c76ec5a9bed335d1c48827e3f2e506ac31b044b63b2031fadee6a0b. The existing YOLOE checkpoint retains its Ultralytics license. [Pinned Google model](https://huggingface.co/google/siglip2-base-patch16-224/tree/75de2d55ec2d0b4efc50b3e9ad70dba96a7b2fa2) · [Apache license](weights/LICENSE.siglip2.txt) · [Ultralytics license](weights/LICENSE.ultralytics.txt)

## Rebuild from a clean local cache

Use the same Python environment as the dashboard. Training and export were run on Python 3.12 with PyTorch 2.11.0+cu128, torchvision, transformers 4.57.1, safetensors 0.8.0, Pillow 12.3.0, NumPy 2.5.3, tokenizers, requests and OpenCV. The detector runtime also needs Ultralytics 8.4.143. CUDA is used when available. The shipped weights work without the training cache.

Run these commands from the project root, with the environment's Python executable. Model restoration verifies the pinned upstream weight hash. Data restoration retrieves the exact manifest records and checks their crop hashes. A fresh rebuild downloads the full Google checkpoint, TrashNet archive, selected Open Images originals and UW instance archives.

~~~powershell
python vision/restore_semantic.py model
python vision/train_semantic.py export
python vision/restore_semantic.py data
python vision/train_semantic.py train
python -m unittest discover -s vision -p "test*.py"
~~~

The comparison service supports the earlier YOLOE and ResNet model with its `--legacy` option. [Historical comparison service](benchmark400/serve_evaluation.py)
