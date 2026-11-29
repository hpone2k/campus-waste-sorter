# Second model comparison

The first frozen sorter scored 62/100 on discarded cans in the 400-photo test. These aggregate results motivated a second supervised fit. The first release and its predictions are preserved.

Before scoring the candidate, the deployment comparison uses the following checks.

- Replay identical files, confidence settings, full-frame preprocessing and single-route scoring for both releases.
- Prefer the candidate if it improves the Can score and overall correct routes on the original 400-photo set and maintains or improves the mean of the four class accuracies on the newly reserved external set.
- Require the built-in four website examples to retain their correct routes and low-confidence handling. Report actual physical angle performance and wide-scene localization separately.
- Keep the first supervised release if this comparison fails. Retain both sets of predictions, including mistakes, multiple-item pauses and empty responses.

The original 400-photo set is a regression benchmark for this comparison. The independent external photos are reserved before candidate scoring. No photos in either set are used to fit weights or set confidence thresholds.
