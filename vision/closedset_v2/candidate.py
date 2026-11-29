"""Keep the established four-way sorter and supplement its can evidence on measured object regions."""

import json
from pathlib import Path

from vision.closedset.detector import WasteDetector as BaseDetector
from vision.closedset.network import CATEGORIES, FourClassClassifier


HERE = Path(__file__).resolve().parent
WEIGHTS = HERE / "weights" / "field-resnet18.pt"
CONFIG = HERE / "weights" / "calibration.json"
CAN = CATEGORIES.index("Can")
MODEL_NAME = "Closed-set EfficientNet V2-S, field ResNet18 and YOLO11s"
MODEL_VERSION = "closedset-four-field-v2-2026-11-28"


def combine(original, expert, minimum):
    """A calibrated auxiliary can decision keeps the original odds among all other classes."""
    p = expert[CAN]
    if p < minimum or original.index(max(original)) == CAN:
        return original
    ratio = (1.0 - p) / max(1e-12, 1.0 - original[CAN])
    return [p if i == CAN else q * ratio for i, q in enumerate(original)]


class CanEvidence:
    def __init__(self, original, expert, minimum):
        self.original = original
        self.expert = expert
        self.minimum = minimum
        self.presence_floor = original.presence_floor
        self.margin_floor = original.margin_floor

    def predict(self, images, spatial=False):
        probs, present, heat = self.original.predict(images, spatial=spatial)
        # Presence and coordinates come from the same frozen localizer and presence model.
        # The auxiliary classifier supplies only a material estimate for the same image.
        compare = [i for i, row in enumerate(probs) if row.index(max(row)) != CAN]
        if compare:
            alternatives, _, _ = self.expert.predict([images[i] for i in compare])
            for i, alt in zip(compare, alternatives):
                probs[i] = combine(probs[i], alt, self.minimum)
        return probs, present, heat


class WasteDetector(BaseDetector):
    def __init__(self, device=None):
        super().__init__(device=device)
        config = json.loads(CONFIG.read_text(encoding="utf-8"))
        if config["model_version"] != MODEL_VERSION:
            raise ValueError("Field expert calibration/version mismatch")
        expert = FourClassClassifier(self.device, WEIGHTS)
        expert.temperature = config["temperature"]
        self.classifier = CanEvidence(self.classifier, expert, config["can_probability_min"])
