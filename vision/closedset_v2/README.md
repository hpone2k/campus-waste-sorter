# Field-can candidate

This experiment adds a supervised ResNet18 material estimate to the four-category sorter. It reuses the released EfficientNet V2-S object-presence model, the YOLO11s localizer, rotation voting and per-category confidence settings. The existing Can decision takes precedence. On another material prediction, a sufficiently confident auxiliary Can prediction can raise the Can probability. The relative probabilities of the three other materials are preserved. The auxiliary network supplies no coordinates and has no authority over object presence.

## Frozen candidate

The expert was fitted on 955 Paper, 867 Can, 1,023 Plastic, 1,231 General waste and 155 background photos. This includes 58 newly vetted cans, 58 paper packaging images and 116 plastic packaging images. The 42-image ground-litter panel was used exclusively for development calibration. The selected epoch was 3 of 4, with temperature 1.0 and an auxiliary Can threshold of 0.60. The operator's separate per-category acceptance thresholds still apply to its output.

| Development measure | Original | Field candidate |
| --- | ---: | ---: |
| Original grouped development images | 313/318 | 311/318 |
| First field calibration panel | 25/37 | 25/37 |
| Ground-litter calibration panel | 18/42 | 25/42 |
| Ground-litter cans | 12/34 | 19/34 |
| Dashboard references at four orientations | 16/16 | 16/16 |

The candidate recovered seven ground-litter cans. Two previously correct original-development plastic items were assigned Can. One submerged plastic item that previously went to General waste also went to Can. For photos with an annotated target, development replay uses the target crop with 12% context and runs the complete localization and sorting pipeline on that input. The dashboard references use the complete, uncropped picture.

## Reproduction

From the repository root, use the project's Python environment.

```powershell
python -m vision.closedset_v2.train
python -m vision.closedset_v2.calibrate --can-panel vision/closedset/field-ground-development.json
python -m vision.closedset_v2.calibrate_routing --can-panel vision/closedset/field-ground-development.json
python -m vision.closedset_v2.evaluate_development v1 legacy field ground references --can-panel vision/closedset/field-ground-development.json
python -m vision.closedset_v2.evaluate_development v2 legacy field ground references --can-panel vision/closedset/field-ground-development.json
python -m unittest vision.closedset_v2.test_candidate
python -m vision.closedset_v2.serve --port 8773
```

Training reads the original frozen `vision/closedset/train.json` and `val.json`, `data-field-cans.json`, `field-jl-plastic-controls.json`, `field-packaging-fit.json`, and `field-packaging-calib.json` in the same directory. Every file referenced by these manifests is required. The initial ResNet18 is the independent four-way supervised verifier produced by `python -m vision.closedset.train_verifier` from the original training split. Every original training photo is replayed in each epoch, together with the new photos. Smaller field source/material groups receive additional random geometric and color augmentations. Repeated views count once in the unique training photo totals.

Four epochs comprise a single transfer fit. Epoch selection uses the original and first field development partitions. A second ground-litter development panel contributes to the final temperature and threshold calibration after the weights are frozen. Temperature minimizes source/material-balanced negative log likelihood on the annotated object regions.

The final threshold search replays the complete detector, with its own crops, at every operating point. The selected candidate maximizes the number of correctly routed development images across the original and field partitions. Ties favor fewer newly introduced Can errors, then fewer regressions on the original development images. A separate conservative operating point limits original regressions to one, permits zero newly incorrect field routes and at most 2% newly introduced false Can among field controls. That alternative matched the original correct counts. The stored comparison makes the tradeoff visible before the blind assessment.

Fit counts, source hashes, per-epoch results, and matched per-image routing audits are recorded under `vision/.runtime/fourclass-v2/`. These selection results measure development performance. The training manifests include image-specific source attribution, original URLs and reuse terms. RealWaste and JAMSTEC material in this educational experiment carries CC BY-NC-SA terms. TACO licensing depends on the source photograph.

The candidate server uses the same `POST /api/detect` request, confidence headers and response schema as the dashboard. It binds to loopback and also provides `GET /api/health`. Launching it has no effect on the deployed dashboard.
