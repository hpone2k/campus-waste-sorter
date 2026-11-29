"""Active YOLO-E sorter with the campus waste vocabulary."""

if not __package__:
    # Direct execution of vision/server.py initially places vision/ on sys.path.
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from vision.prompted_yoloe import MODEL_NAME, MODEL_VERSION, WasteDetector
from vision.confidence import (
    DEFAULT_MIN_CONFIDENCE,
    MATERIAL_CATEGORIES as WASTE_CATEGORIES,
    material_thresholds as category_thresholds,
    confidence_threshold,
)
__all__ = [
    "WasteDetector",
    "MODEL_NAME",
    "MODEL_VERSION",
    "DEFAULT_MIN_CONFIDENCE",
    "WASTE_CATEGORIES",
    "category_thresholds",
    "confidence_threshold",
]
