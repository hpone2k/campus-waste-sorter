"""Replay the unchanged detector and material-crop routing to calibrate a single experimental Can gate."""

import argparse
from collections import Counter, defaultdict
from hashlib import blake2b
import json
from pathlib import Path
from statistics import mean

from vision.closedset.network import CATEGORIES
from .candidate import CAN, CONFIG, WasteDetector, combine
from .evaluate_development import examples
from .train import RUNTIME


GATES = (0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.825, 0.85, 0.875, 0.90,
         0.925, 0.95, 0.975, 0.99, 0.995, 1.01)


class ReplayEvidence:
    def __init__(self, classifier):
        self.base = classifier.original
        self.expert = classifier.expert
        self.presence_floor = classifier.presence_floor
        self.margin_floor = classifier.margin_floor
        self.cache = {}
        self.minimum = 1.01
        self.max_support = 0.0
        self.next_change = 0.0

    def predict(self, images, spatial=False):
        key = spatial, tuple((im.size, blake2b(im.tobytes(), digest_size=12).digest()) for im in images)
        if key not in self.cache:
            base, present, heat = self.base.predict(images, spatial=spatial)
            aux, _, _ = self.expert.predict(images)
            self.cache[key] = base, present, heat, aux
        base, present, heat, aux = self.cache[key]
        self.max_support = max(self.max_support, max(p[CAN] for p in aux))
        for p, q in zip(base, aux):
            if p.index(max(p)) != CAN and q[CAN] < self.minimum:
                self.next_change = max(self.next_change, q[CAN])
        return [combine(p, q, self.minimum) for p, q in zip(base, aux)], present, heat


def calibrate(panel, interim=False):
    config = json.loads(CONFIG.read_text())
    model = WasteDetector()
    evidence = ReplayEvidence(model.classifier)
    model.classifier = evidence
    locate = model._locate
    views = {}

    def locate_cached(image, rotated):
        if rotated not in views:
            views[rotated] = locate(image, rotated)
        return views[rotated]

    model._locate = locate_cached
    rows = []
    partitions = ("field", "ground", "legacy") if panel else ("field", "legacy")
    for partition in partitions:
        for source, source_id, label, image in examples(partition, panel):
            evidence.cache.clear()
            views.clear()
            outcomes = {}
            previous = None
            for gate in reversed(GATES):
                # If no auxiliary decision on the previous path can change,
                # the detector visits the identical regions and returns the identical route.
                if previous is not None and gate > evidence.next_change:
                    outcomes[gate] = previous
                    continue
                evidence.minimum = gate
                evidence.max_support = 0.0
                evidence.next_change = 0.0
                items, status = model.detect_scene(image)
                answer = items[0]["category"] if status == "single" else status
                previous = outcomes[gate] = answer, evidence.max_support
            rows.append(dict(partition=partition, source=source, source_id=source_id,
                             target=label if label in CATEGORIES else "none", outcomes=outcomes))
        print("routing calibration replayed", partition, flush=True)
    select(rows, config, interim)


def select(rows, config, interim=False):
    # Persisted JSON observations have string keys. The evidence and outcomes
    # are independent of the utility function used to choose an operating point.
    for row in rows:
        row["outcomes"] = {float(g): pair for g, pair in row["outcomes"].items()}
    grid = []
    for gate in GATES:
        success, expert_support = defaultdict(list), defaultdict(list)
        counts = Counter()
        for row in rows:
            target = row["target"]
            field = row["partition"] != "legacy"
            base = row["outcomes"][1.01][0]
            result, max_prob = row["outcomes"][gate]
            scope = "field" if field else "legacy"
            counts[scope + "_total"] += 1
            counts[scope + "_correct"] += result == target
            if base == target and result != target:
                counts[scope + "_regressions"] += 1
            if target != "Can":
                counts[scope + "_noncan"] += 1
                counts[scope + "_new_false_can"] += (base != "Can" and result == "Can")
            elif field:
                success[row["source"]].append(result == target)
                expert_support[row["source"]].append(max_prob >= gate)
        source_recall = mean(mean(v) for v in success.values())
        corroboration = mean(mean(v) for v in expert_support.values())
        counts.update({k: 0 for k in ("field_new_false_can", "legacy_new_false_can", "field_regressions", "legacy_regressions")})
        allowed = (
            counts["field_new_false_can"] <= int(0.02 * counts["field_noncan"])
            and counts["legacy_new_false_can"] <= 1
            and counts["field_regressions"] == 0
            and counts["legacy_regressions"] <= 1
        )
        grid.append(dict(gate=gate, strict_guard=allowed, can_source_macro=source_recall,
                         corroboration=corroboration, **counts))
    conservative = max([g for g in grid if g["strict_guard"]], key=lambda g: (
        g["can_source_macro"], -g["legacy_regressions"], g["corroboration"], g["gate"],
    ))
    chosen = max(grid, key=lambda g: (
        g["field_correct"] + g["legacy_correct"],
        -g["field_new_false_can"] - g["legacy_new_false_can"],
        -g["legacy_regressions"], g["can_source_macro"], g["gate"],
    ))
    name = "routing-interim.json" if interim else "routing-calibration.json"
    (RUNTIME / name).write_text(json.dumps(dict(grid=grid, chosen=chosen, conservative=conservative, rows=rows), indent=1))
    final = {key: config[key] for key in (
        "model_version", "epoch", "temperature", "ground_panel", "ground_panel_sha256"
    ) if key in config}
    final["can_probability_min"] = chosen["gate"]
    final["annotated_crop_calibration"] = config.get("annotated_crop_calibration", dict(config))
    final["routed_development"] = chosen
    final["strict_alternative"] = conservative
    if not interim:
        CONFIG.write_text(json.dumps(final, indent=2))
    print("selected", json.dumps(chosen), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--can-panel", type=Path)
    parser.add_argument("--interim", action="store_true")
    args = parser.parse_args()
    calibrate(args.can_panel, args.interim)
