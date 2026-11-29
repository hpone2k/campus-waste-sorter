# YOLO-E campus waste prompts

The current YOLO-E 26s checkpoint contains 73 waste phrases and three internal cues for hands, people and foreground objects. Across the four sorting bins it includes 18 Metal, 24 Plastic, 21 Paper and 10 General waste phrases. The new phrases describe PET cans and canisters, clear sheets and screen protectors, aluminum foil and trays, and loose metal lids and caps. [Exact phrases and bin assignments](../yoloe_prompts.py) · [Checkpoint rebuild](../bake_yoloe_prompts.py) · [Routing implementation](../prompted_yoloe.py)

The dashboard displays the winning prompt on a direct single-item decision. Scores below the selected category minimum, close competing categories, and a localized object with no reliable material match can produce an explicit General waste fallback. When the model detects zero objects, the dashboard clears the suggested bin. The resolver uses object extent and segmentation overlap to distinguish artwork within packaging from a separately detected food item.

All measurements below use a 38% minimum for every bin. The historical measurements use the dashboard photo endpoint. The v11 comparison replays its production detector directly. A correct route means one material was returned and matched the expected bin. Both a wrong bin and a paused or empty frame miss the strict single-item test. A fallback is counted as a correct route only when General waste is the expected destination.

The v8 release used the same checkpoint as v7. If material selection would discard a localized object, v8 keeps its bounding box and routes it to General waste. An empty detection list leaves the bin unassigned. The benchmark tables identify the version that produced each result.

## Material-based sorting

A cap-first plastic bottle can look like an opened metal can. Release `prompted-yoloe-26s-materials-v11-2026-11-29` recognizes a whole plastic bottle on a second rotated view when the first view supplies two matching parts. The clear-body score must reach 50% and equal or exceed the competing Metal score. A separately localized plastic cap must reach 50%, sit inside the body, cover at most 30% of its box, and outrank a competing metal-cap match on that cap. The dashboard uses the native whole-bottle score for its Plastic slider. The comparison uses existing detections from the same 73-prompt checkpoint.

The cap-first dashboard photograph changed from Metal to Plastic at all four quarter turns, with a whole-bottle score of 54.8%. The drink can, newspaper, crushed paper and orange peel retained their correct routes at all four turns. Of five PET-can product photos, four produced single Plastic decisions and one showed multiple objects. Of four metal-bottle photos featuring plastic closures, two produced single Metal decisions, one showed multiple objects and one fell below threshold. These nine product-photo decisions were unchanged. [Paired results and product sources](materials/capped-bottle-v11.json)

On the same 400 photographs in the released v10 report, v11 retained every route, box and confidence score. Both versions correctly routed **206/400 (51.5%)**, with 50 Paper, 68 Metal, 30 Plastic and 58 General waste successes among 100 images each. The cap-first photograph is a development reference and is outside this benchmark. [Benchmark comparison](materials/capped-bottle-v11.json) · [Individual v10 photo decisions](materials/balanced.csv)

A plastic-bodied beverage can with an attached aluminum lid belongs in Plastic. An aluminum or steel can, detached metal lid, foil tray or loose aluminum foil belongs in Metal. Plastic also includes loose acrylic panels, plastic sheets and protective film. The project’s four bins place unidentified objects and glass in General waste. Camera scores describe how closely an object matches a visual phrase.

Release `prompted-yoloe-26s-materials-v10-2026-11-28` checks the original material decision and the new phrases using the same neural predictions for each view. It retains an established paper or metal classification when the competing prompt only describes a transparent sheet on the same object. A PET-body match can identify the body of a can even when the end also looks metallic. The checkpoint SHA-256 is `c26dea5e6fe76bd5636888ecfe8b1c011dc068cd4c6aa664d1d1faa92c07bf8f`.

The focused check includes five PET-can photographs from two packaging suppliers, four acrylic sheet or film product images, six non-can metal controls and three clear-glass controls. Two PET examples use crops to isolate a container in the supplier’s original image. Some photographs also contain a display stand, food or a separate lid. Each photograph’s source, crop, checksum, detection count status and predicted phrases are recorded in the comparison. The acrylic products and PET photographs helped check the routing rules during development. [Material examples and outcomes](materials/examples.csv) · [Guangzhou Huihua PET can](https://www.papercanspackaging.com/sale-53706750-250ml-pet-beverage-can-for-juice-and-soft-drinks-with-easy-open-lid.html) · [Shanghai Copak PET cans](https://www.copakcups.com/pet-plastic-beverage-cans-with-easy-open-ends-product/) · [Canal Plastics acrylic film](https://www.canalplastic.com/products/clear-acrylic-film)

At the default 38% threshold, v10 returned a single Plastic result on 4/5 PET-can photos. The fruit dessert photo returned Plastic and General waste. Two acrylic photos produced a single Plastic result, a third produced two Plastic boxes, and the fourth was classified as Paper. Four of six non-can metal controls received a single Metal result. The three glass controls all went to other bins, two to Plastic and one to Metal. Three uniform frames produced zero detections. These product checks show specific successes and failures. They do not measure performance on live campus waste.

On the same 400 historical waste photos, v10 correctly routed 206 (51.5%) compared with 198 (49.5%) for the previous live release. Each category has 100 photos. The Metal benchmark uses the archived Can ground truth for both releases. In the non-can metal checks above, the model correctly routed loose lids and foil trays and missed two pieces of foil. [400-photo v10 decisions](materials/balanced.csv) · [v10 category counts](materials/balanced.json) · [v8 baseline](materials/baseline.json)

| Correct single-bin suggestions | Previous v8 | Released v10 |
| --- | ---: | ---: |
| Metal (formerly Can) | 71/100 | 68/100 |
| Plastic | 18/100 | 30/100 |
| Paper | 51/100 | 50/100 |
| General waste | 58/100 | 58/100 |
| **Overall** | **198/400** | **206/400** |

## Expanded recycling vocabulary

Release `prompted-yoloe-26s-recyclables-v7-2026-11-28` adds 24 descriptions of recyclable objects. Plastic examples include detergent bottles, bottle caps and food tubs. Can examples include pull-tab drink cans and ribbed soup tins. Paper examples include notebook pages, egg cartons and cardboard tubes. The ten General waste phrases and the discounted flattened-cardboard phrase retain their earlier definitions. The new checkpoint SHA-256 is `2d19cd75b1927a428d4b11db0e0b6a3cb858fe8704c0041fd3260b7e7a30ff9e`.

The unrestricted vocabulary mislabeled an orange peel as a plastic tray in all four rotations. The released sorter compares evidence from both vocabularies within one model pass per view. New phrases can corroborate an existing tentative material match or supply a classification when the earlier model would fall back. It keeps a direct General waste classification for the same item. It discards a new detection spanning almost the entire image when a conflicting established material is localized within it.

On the 318-image development set, including 20 background controls, correct outcomes rose from 182 with v5 to 195 with v7. Simply combining all prompts gave 128. On the four website reference photos at four rotations, v7 routed 12/16 correctly, up from 8/16. The newspaper, can and peel routed correctly at each rotation. The end-on bottle missed at all four rotations. On the separate 16-photo crumpled-paper check, both v5 and v7 correctly routed 3/16. [Crumpled-paper results](recyclables/crushed.csv)

On the separate, previously used 400-photo benchmark, each version received the same 100 photos per category. The 24 new phrases increased the number correctly routed for all three recyclable materials. Plastic remains the least reliable category. The General waste vocabulary stayed fixed, but some photos previously routed to General waste received a recyclable suggestion instead. [Per-photo decisions](recyclables/balanced.csv) · [Scores by category](recyclables/balanced.json)

| Correct single-bin route | Previous (v5) | Expanded (v7) |
| --- | ---: | ---: |
| Paper | 46/100 | 51/100 |
| Can | 67/100 | 71/100 |
| Plastic | 13/100 | 18/100 |
| General waste | 60/100 | 57/100 |
| **Overall** | **186/400 (46.5%)** | **197/400 (49.25%)** |

## Flattened cardboard sensitivity

Release `prompted-yoloe-26s-paper-v5-2026-11-28` gives **flattened cardboard box** a 12-percentage-point ranking discount and a 50% minimum native score. It uses the same 37 waste prompts and checkpoint as v4. On the same 400 images the number of non-Paper items receiving that phrase fell from **9 to 1**. Among items labeled Paper, the number receiving the phrase fell from **9 to 2**. The source ground truth identifies materials and does not establish whether every cardboard box was flattened.

Overall, correct single-bin routes fell from **192/400 (48%) to 186/400 (46.5%)**. Paper fell from 52 to 46 correct out of 100. The totals for Can (67/100), Plastic (13/100) and General waste (60/100) stayed the same. The separate 16-photo crushed-paper check returned three correct routes, down from four. The dashboard’s crushed-paper reference still routed to Paper at 72%. [400-photo results](cardboard-priority/balanced.csv) · [Crumpled-paper results](cardboard-priority/crushed.csv)

## Earlier paper expansion

Release `prompted-yoloe-26s-paper-v4-2026-11-28` uses one neural pass per view to check both the original vocabulary and five new paper phrases. A new phrase can change a competing single-item route when it covers the same object, reaches 0.50 confidence and leads by at least 0.06. The dashboard then applies the user’s minimum confidence for the selected material. Existing multiple-object scenes keep the original vocabulary’s decision. The checkpoint SHA-256 is `8afb4da4684401ab2edb3c69d879d1f56e98f3b82856601ec589b63322692a0e`.

| Correct single-bin routes | Previous 32 prompts | 37 prompts without the comparison | Current release |
| --- | ---: | ---: | ---: |
| Paper | 45/100 | 56/100 | 52/100 |
| Can | 68/100 | 62/100 | 67/100 |
| Plastic | 17/100 | 10/100 | 13/100 |
| General waste | 67/100 | 59/100 | 60/100 |
| **All four bins** | **197/400 (49.25%)** | **187/400 (46.75%)** | **192/400 (48.0%)** |
| Separate crushed and creased paper set | 1/16 | 6/16 | 4/16 |

The comparison rule was chosen on 318 development images, where correct decisions rose from 178 to 180 and all previously correct decisions were retained. On the 400-photo benchmark, the released model correctly routed seven more paper items and twelve fewer items across the other bins. The separate 16-photo set contains deliberately selected tabletop examples. It measures this paper subtype under those conditions. [Current scores by category](paper_expansion/release-balanced.json) · [Per-photo routes](paper_expansion/release-balanced.csv) · [Crumpled-paper examples and results](paper_expansion/README.md)

## Previous 32-prompt release

The earlier checkpoint SHA-256 is `ec7d3eb507060bc8d56773ec6370e01d17ff36994d50bba19a7ba4f5a0a696d8`.

Release `prompted-yoloe-26s-four-v2-2026-11-28` returned **197 correct single-bin routes in 400 photos (49.25%)**, compared with 317/400 (79.25%) for the previous field-trained model on the identical files. It improved metal cans by one correct decision. Plastic was the main weakness. Of 100 plastics, 43 went to Can and only 17 went to Plastic. The detector’s prompt is a prediction about what is visible. Even when the chosen bin is correct, the specific phrase can be wrong. For instance, the newspaper reference went to Paper under the phrase “flattened cardboard box.” [Per-photo results](final/balanced.csv) · [Previous field-trained release](../closedset/RESULTS.md)

| Actual item | Correct route | Wrong bin | No single route | Previous correct |
| --- | ---: | ---: | ---: | ---: |
| Paper | 45 | 40 | 15 | 73 |
| Metal can | 68 | 18 | 14 | 67 |
| Plastic | 17 | 71 | 12 | 87 |
| General waste | 67 | 14 | 19 | 90 |
| **Total** | **197** | **143** | **60** | **317** |

General waste received 42 correct direct identifications and 25 correct fallback routes. A fallback sent 37 recyclables to General waste. Of the 60 frames with no single route, 35 reported multiple objects and 25 were idle. In a separate collection of 128 photos, the model routed 57/128 correctly (44.5%). On a supplemental set, 40/81 material photos received the correct single route, and 15/18 background crops stayed idle. [External set](final/external.csv) · [Supplemental set](final/supplemental.csv)

![Confusion matrix for the 400-photo test](final/confusion.png)

### Packaging, different angles and the camera on the previous release

- **Artwork on packaging.** The model correctly routed 10/21 printed-packaging and real-food photos. Both the front and rear views of the same pear can went to Can. Two of three front-facing pear cans went to Can and one went to Plastic. Across all nine pear-printed packages, three received the correct single route. [Printed-label decisions](final/labels.csv)
- **A real pear beside a can.** On six cropped real tabletop photos, each showing both objects, YOLO-E found and correctly routed the can in 5/6 and the pear in 2/6. It produced exactly two correctly located and routed objects in 2/6 (IoU ≥0.50). One correct pear route came from fallback and one came from the phrase “apple core.” [Paired-scene results](final/pear-can.csv) · [Images and annotations](pear-can-manifest.json)
- **Actual viewing angles.** The model routed 76/144 sortable turntable views correctly, including 22/40 Can, 11/40 Paper, 21/40 Plastic and 22/24 General waste. It produced 33 single routes on 40 views of unsupported objects. In a separate empty-scene check all three uniform frames stayed idle. Two of three human photos stayed idle, while an empty hand over patterned cloth triggered a General waste fallback. [Angle results](final/angles.csv) · [Hand and blank-frame checks](final/empty-and-human-checks.json)
- **Website and physical feed.** The browser showed “Opened food can” and suggested Can for the front pear-can photo. Raising only the Can slider to 100% produced an explicit General waste fallback. After the dashboard switched models, its Wi-Fi camera endpoint processed 42 distinct real ESP32-CAM images over 20 seconds with zero request failures. That live run verified the camera connection and model version. The accuracy figures come from labeled photos. [Browser check](final/dashboard-check.json)

The earlier release kept the same 32 phrases and detector weights for both routing trials. On 318 development examples, requiring stronger evidence for additional boxes raised correct single routes from 116 to 178 and reduced multiple-item pauses from 130 to 31. The selected routing source SHA-256 is `103b04bd7d13a0debc2bb8d0e60c303f5c85eb2016d87b21dcefee45941f1c4a`. The `final/` directory holds results for the 32-prompt release. The CSVs in this directory's root record its first trial.
