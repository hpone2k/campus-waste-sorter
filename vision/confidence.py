"""Request-scoped confidence limits shared by the API and fixed-material sorter."""

DEFAULT_MIN_CONFIDENCE = 0.38
WASTE_CATEGORIES = ("Plastic", "Paper", "Can", "General waste")
MATERIAL_CATEGORIES = ("Plastic", "Paper", "Metal", "General waste")


def confidence_threshold(value):
    message = "Minimum confidence must be a number from 0.18 to 1.00."
    try:
        minimum = float(value)
    except (ValueError, TypeError, OverflowError):
        raise ValueError(message) from None
    if isinstance(value, bool) or not 0.18 <= minimum <= 1.0:
        raise ValueError(message)
    return minimum


def category_thresholds(
    min_confidence=DEFAULT_MIN_CONFIDENCE, category_confidence=None
):
    """Confidence settings for historical detectors trained on the Can class."""
    return _thresholds(WASTE_CATEGORIES, min_confidence, category_confidence)


def material_thresholds(min_confidence=DEFAULT_MIN_CONFIDENCE, category_confidence=None):
    """Return current material keys, migrating settings sent by older clients."""
    if isinstance(category_confidence, dict) and "Can" in category_confidence:
        category_confidence = category_confidence.copy()
        legacy = category_confidence.pop("Can")
        category_confidence.setdefault("Metal", legacy)
    return _thresholds(MATERIAL_CATEGORIES, min_confidence, category_confidence)


def _thresholds(categories, min_confidence, category_confidence):
    values = dict.fromkeys(categories, confidence_threshold(min_confidence))
    if category_confidence is None:
        return values
    if not isinstance(category_confidence, dict):
        raise ValueError(
            "Category confidence must be an object keyed by waste category."
        )
    for name, value in category_confidence.items():
        if name not in values:
            raise ValueError("Unknown confidence category. Choose one of " + ", ".join(categories) + ".")
        if isinstance(value, bool) or not isinstance(value, (float, int)):
            raise ValueError(f"{name} confidence must be a number from 0.18 to 1.00.")
        values[name] = confidence_threshold(value)
    return values
