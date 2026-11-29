"""Local waste recognition with a SigLIP 2 material head and YOLOE object proposals."""

from pathlib import Path
from threading import Lock

from PIL import Image

if __package__:
    from .viewpoint import close_item, context_image, unpad_box
else:
    from viewpoint import close_item, context_image, unpad_box


WEIGHTS = Path(__file__).with_name("weights") / "waste-yoloe-26s.pt"
REVIEW = "Review"
FOOD = "General waste"
WASTE_CATEGORIES = ("Plastic", "Paper", "Can", FOOD)
MATERIAL_ROUTE = {"paper": "Paper", "plastic": "Plastic", "metal": "Can"}
DEFAULT_MIN_CONFIDENCE = 0.38


def confidence_threshold(value):
    message = "Minimum confidence must be a number from 0.18 to 1.00."
    try:
        minimum = float(value)
    except (ValueError, TypeError, OverflowError):
        raise ValueError(message) from None
    if isinstance(value, bool) or not 0.18 <= minimum <= 1.0:
        raise ValueError(message)
    return minimum


def category_thresholds(min_confidence=DEFAULT_MIN_CONFIDENCE, category_confidence=None):
    """Build a fresh set of per-request limits. Missing categories inherit the scalar."""
    thresholds = dict.fromkeys(WASTE_CATEGORIES, confidence_threshold(min_confidence))
    if category_confidence is None:
        return thresholds
    if not isinstance(category_confidence, dict):
        raise ValueError("Category confidence must be an object keyed by waste category.")
    for category, value in category_confidence.items():
        if category not in thresholds:
            raise ValueError("Unknown confidence category. Use Plastic, Paper, Can or General waste.")
        if isinstance(value, bool) or not isinstance(value, (float, int)):
            raise ValueError(f"{category} confidence must be a number from 0.18 to 1.00.")
        thresholds[category] = confidence_threshold(value)
    return thresholds

# Object names are visual prompts. The categories define this prototype's policy.
PROMPTS = {
    "sheet of paper": "Paper",
    "crumpled paper": "Paper",
    "newspaper": "Paper",
    "cardboard box": "Paper",
    "soda can": "Can",
    "aluminum beverage can": "Can",
    "tin food can": "Can",
    "plastic water bottle": "Plastic",
    "plastic container": "Plastic",
    "plastic bag": "Plastic",
    "banana peel": FOOD,
    "banana": FOOD,
    "apple": FOOD,
    "orange peel": FOOD,
    "bread": FOOD,
    "leftover food": FOOD,
    "glass bottle": REVIEW,
    "cup": REVIEW,
    "mobile phone": REVIEW,
    "hand": REVIEW,
}

# Additional packaging shapes need agreement with the material classifier.
# Foil and glass can look like a crushed can or a plastic wrapper.
PACKAGING_PROMPTS = {
    "brown paper bag": "Paper",
    "cardboard carton": "Paper",
    "paper envelope": "Paper",
    "crushed aluminum beverage can": "Can",
    "crumpled plastic bottle": "Plastic",
    "empty plastic snack wrapper": "Plastic",
    "plastic food tub": "Plastic",
}
SCRAP_PROMPTS = {"apple core", "orange rind", "vegetable scraps", "bread crust"}
PROMPTS.update(PACKAGING_PROMPTS)
PROMPTS.update(dict.fromkeys(sorted(SCRAP_PROMPTS), FOOD))


def _iou(a, b):
    width = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    height = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    intersection = width * height
    union = ((a[2] - a[0]) * (a[3] - a[1])
             + (b[2] - b[0]) * (b[3] - b[1]) - intersection)
    return intersection / union if union else 0


def _inside_item(box, item):
    """Check whether a weak detail sits almost entirely inside the item box."""
    width = max(0, min(box[2], item[2]) - max(box[0], item[0]))
    height = max(0, min(box[3], item[3]) - max(box[1], item[1]))
    area = (box[2] - box[0]) * (box[3] - box[1])
    item_area = (item[2] - item[0]) * (item[3] - item[1])
    return 0 < area < item_area * 0.4 and width * height > area * 0.9


def _original_box(box, turns):
    """Invert PIL's counterclockwise quarter turns, in normalized coordinates."""
    x1, y1, x2, y2 = box
    if turns == 1:
        return [1 - y2, x1, 1 - y1, x2]
    if turns == 2:
        return [1 - x2, 1 - y2, 1 - x1, 1 - y1]
    if turns == 3:
        return [y1, 1 - x2, y2, 1 - x1]
    return box


def _excluded(candidates):
    return any(item.get("conflict") or
               (PROMPTS.get(item["label"]) == REVIEW and item["confidence"] >= 0.5)
               for item in candidates)


def _different_objects(a, b):
    return _iou(a, b) < 0.22 and not _inside_item(a, b) and not _inside_item(b, a)


def _angle_consensus(views, thresholds, material, shape):
    """Find a single localized item supported by at least two orientations."""
    evidence = []
    accepted = []
    for turns, candidates in views:
        if _excluded(candidates):
            return None
        for item in candidates:
            box = _original_box(item["box"], turns)
            score = item["confidence"]
            category = item["category"]
            if category in WASTE_CATEGORIES and score >= DEFAULT_MIN_CONFIDENCE:
                accepted.append((score, category, box))
            if score >= 0.28:
                expected = category if category in WASTE_CATEGORIES else PROMPTS.get(item["label"])
                evidence.append((turns, expected, box, score))
    if not accepted:
        return None
    accepted.sort(key=lambda row: row[0], reverse=True)
    score, category, anchor = accepted[0]
    if any(other != category or _different_objects(anchor, box) for _, other, box in accepted):
        return None
    # Identify the object before selecting score-qualified observations. Tightening one
    # category therefore cannot remove a competing interpretation of a different bin.
    qualified = [entry for entry in accepted if entry[0] >= thresholds[category]]
    if qualified:
        accepted = qualified
    if any(_different_objects(anchor, box) for _, _, box, _ in evidence):
        return None
    # A packaging-vs-food disagreement on the same item needs manual review.
    for _, expected, box, raw_score in evidence:
        if (expected in WASTE_CATEGORIES and (expected == FOOD) != (category == FOOD)
                and raw_score >= 0.38 and _iou(anchor, box) >= 0.3):
            return None
    support = {turns for turns, expected, box, _ in evidence if expected == category and _iou(anchor, box) >= 0.5}
    if len(support) < 2 or (len(support) == 2 and len(accepted) == 1 and score < 0.6):
        return None
    # The angle-trained material head independently checks the localized shape.
    # Its metal class includes foil, so a can still needs a supported can shape.
    if category != FOOD and shape["other"] >= 0.80:
        return None
    if category == "Paper" and material["paper"] < 0.94:
        return None
    if category == "Plastic" and material["plastic"] < 0.80:
        return None
    if category == "Can":
        if material["metal"] < 0.82 and not (score >= 0.80 and material["metal"] >= 0.50):
            return None
    if category == FOOD and (max(material.values()) >= 0.80 or
                             (len(support) < 3 and (len(accepted) < 2 or score < 0.65))):
        return None
    # Use an observed score and box. Multiple predictions do not increase confidence.
    score, category, box = accepted[len(accepted) // 2]
    return {"label": category, "category": category, "confidence": score,
            "box": [round(value, 5) for value in box]}


class WasteDetector:
    # The original route stays callable for paired, reproducible baseline evaluations.
    semantic_scene = None

    def __init__(self, weights=WEIGHTS, device=None, *, legacy=False):
        import torch
        from ultralytics import YOLOE
        if __package__:
            from .material import MaterialClassifier
            from .semantic import SemanticClassifier
            from .sorting_scene import SortingScene
        else:
            from material import MaterialClassifier
            from semantic import SemanticClassifier
            from sorting_scene import SortingScene

        if not Path(weights).is_file():
            raise FileNotFoundError(f"Missing waste detector: {weights}. Run vision/prepare_model.py.")
        self.device = device or ("cuda:0" if torch.cuda.is_available() else "cpu")
        self.model = YOLOE(str(weights))
        if list(self.model.names.values()) != list(PROMPTS):
            raise ValueError("The checkpoint vocabulary differs from the waste prompts. Rebuild the model.")
        self.lock = Lock()
        if legacy:
            self.material = MaterialClassifier(device=self.device)
        else:
            self.semantic_scene = SortingScene(SemanticClassifier(self.device), self.model, self.device, self.lock)

    def detect(self, image: Image.Image, min_confidence=DEFAULT_MIN_CONFIDENCE, category_confidence=None):
        """Return only classified waste, with boxes in normalized image coordinates."""
        return self.detect_scene(image, min_confidence, category_confidence)[0]

    def detect_scene(self, image: Image.Image, min_confidence=DEFAULT_MIN_CONFIDENCE, category_confidence=None):
        """Return localized waste and a single/multiple/uncertain/none scene decision.

        category_confidence may override min_confidence for any of the four public
        categories on this frame. Filtering one object out of a multi-item scene
        does not make its neighbor eligible for single-item sorting.
        """
        thresholds = category_thresholds(min_confidence, category_confidence)
        detections, status = self._identify_scene(image.convert("RGB"), thresholds)
        # Gate the identified category. A withheld can must never be relabeled as plastic.
        visible = [item for item in detections if item["confidence"] >= thresholds[item["category"]]]
        return visible, "uncertain" if detections and not visible else status

    def _identify_scene(self, rgb, thresholds):
        if self.semantic_scene is not None:
            return self.semantic_scene.identify(rgb)
        candidates = self._candidates(rgb, thresholds)
        detections = [
            {"label": item["category"], "category": item["category"],
             "confidence": item["confidence"], "box": item["box"]}
            for item in candidates if item["category"] in WASTE_CATEGORIES
        ]
        if not candidates:
            status = "none"
        elif not detections:
            status = "uncertain"
        elif len(candidates) > 1:
            status = "multiple"
        else:
            status = "single"
        if status == "single" or len({item["category"] for item in detections}) > 1:
            return detections, status
        # Preserve an explicit score-floor rejection and genuinely separate items.
        if any(item["confidence"] < thresholds[item["category"]] for item in detections):
            return detections, status
        boxes = [item["box"] for item in candidates if item["confidence"] >= 0.28
                 and not (item["category"] == REVIEW and any(
                     PROMPTS.get(item["label"]) == PROMPTS.get(other["label"]) and
                     _inside_item(item["box"], other["box"]) for other in candidates))]
        if any(_different_objects(a, b) for i, a in enumerate(boxes) for b in boxes[i + 1:]):
            return detections, status
        framing = close_item(rgb)
        if (not candidates or _excluded(candidates)) and framing is None:
            return detections, status
        sideways = [rgb.transpose(Image.Transpose.ROTATE_90), rgb.transpose(Image.Transpose.ROTATE_270)]
        upside_down = rgb.transpose(Image.Transpose.ROTATE_180)
        with self.lock:
            material, shape = self.material.view_scores([rgb, *sideways, upside_down])
        if material["glass"] >= 0.87 or material["trash"] >= 0.9:
            return detections, status
        candidate_category = detections[0]["category"] if detections else None
        if framing is not None and not any(item.get("conflict") or
                (item["label"] in ("hand", "mobile phone", "glass bottle") and item["confidence"] >= 0.5)
                for item in candidates):
            contextual = self._check_framing(rgb, framing, candidates, shape, material, thresholds)
            if contextual:
                if candidate_category and contextual["category"] != candidate_category:
                    return detections, status
                candidate_category = contextual["category"]
                if contextual["confidence"] >= thresholds[candidate_category]:
                    return [contextual], "single"
                if status == "none":
                    status = "uncertain"
        if _excluded(candidates):
            return detections, status
        views = [(0, candidates), *zip((1, 3), self._batch_candidates(sideways, thresholds))]
        recovered = _angle_consensus(views, thresholds, material, shape)
        if (recovered is None or recovered["confidence"] < thresholds[recovered["category"]]) and not any(
                _excluded(items) for _, items in views):
            views.append((2, self._candidates(upside_down, thresholds)))
            expanded = _angle_consensus(views, thresholds, material, shape)
            if recovered and expanded and recovered["category"] != expanded["category"]:
                return detections, status
            recovered = expanded
        if recovered and (not candidate_category or recovered["category"] == candidate_category):
            return [recovered], "single"
        return detections, status

    def _check_framing(self, rgb, framing, original, shape, material, thresholds):
        """Reframe one tightly cropped object, using the measured border color."""
        category = max(shape, key=shape.get)
        if category == "other" or shape[category] < self.material.shape_thresholds[category]:
            return None
        expected = {"Can": "metal", "Paper": "paper", "Plastic": "plastic"}[category]
        if material[expected] < 0.40 or max(material["glass"], material["trash"]) >= 0.5:
            return None
        foreground, color = framing
        padded, margin = context_image(rgb, color)
        framed = self._candidates(padded, thresholds)
        for item in framed:
            item["box"] = unpad_box(item["box"], rgb, margin)
        if _excluded(framed) or any(_different_objects(foreground, item["box"]) for item in framed):
            return None
        accepted = [item for item in framed if item["category"] in WASTE_CATEGORIES]
        if accepted:
            if len(framed) != 1 or accepted[0]["category"] != category or _iou(foreground, accepted[0]["box"]) < 0.4:
                return None
            score = min(accepted[0]["confidence"], shape[category])
            box = accepted[0]["box"]
        else:
            # The turntable label needs independent material and object-shape evidence.
            agrees = any(PROMPTS.get(item["label"]) == category and _iou(item["box"], foreground) >= 0.45
                         for item in (*original, *framed))
            if shape[category] < 0.92 or material[expected] < 0.65 or not agrees:
                return None
            score, box = min(shape[category], material[expected]), foreground
        return {"category": category, "label": category, "confidence": round(score, 4),
                "box": [round(v, 5) for v in box]}

    def _candidates(self, image, thresholds):
        return self._batch_candidates([image], thresholds)[0]

    def _batch_candidates(self, images, thresholds):
        # Ultralytics predictor state is mutable; serialize calls from HTTP workers.
        with self.lock:
            results = self.model.predict(
                source=images, imgsz=640, conf=0.07, iou=0.55,
                device=self.device, max_det=48, verbose=False, save=False,
            )
        return [self._interpret(rgb, result, thresholds) for rgb, result in zip(images, results)]

    def _interpret(self, rgb, result, thresholds):
        boxes = result.boxes.xyxyn.cpu().tolist()
        labels = result.boxes.cls.int().cpu().tolist()
        scores = result.boxes.conf.cpu().tolist()
        detections = []
        weak = []
        for score, index, box in sorted(zip(scores, labels, boxes), reverse=True):
            label = result.names[index]
            category = PROMPTS[label]
            if score < 0.18:
                weak.append((label, box))
                continue
            if score < 0.38 and (label in PACKAGING_PROMPTS or label in SCRAP_PROMPTS):
                if any(d["category"] != REVIEW and _inside_item(box, d["box"]) for d in detections):
                    continue
            overlap = next((d for d in detections if _iou(d["box"], box) > 0.58), None)
            if overlap is not None:
                # Two near-equal interpretations of the same object need a person.
                if category != PROMPTS[overlap["label"]] and overlap["confidence"] - score < 0.08:
                    overlap["category"] = REVIEW
                    overlap["conflict"] = True
                continue
            detections.append({
                "label": label,
                "category": category if label not in PACKAGING_PROMPTS and score >= (
                    0.65 if label in SCRAP_PROMPTS else min(DEFAULT_MIN_CONFIDENCE, thresholds.get(category, DEFAULT_MIN_CONFIDENCE))
                ) else REVIEW,
                "confidence": round(score, 4),
                "box": [round(max(0.0, min(1.0, x)), 5) for x in box],
            })
        # A whole-frame classifier has no way to separate two objects. It also has
        # no food class and cannot resolve contradictory high-confidence boxes.
        if len(detections) > 1:
            return detections
        if detections:
            item = detections[0]
            expected = PROMPTS[item["label"]]
            packaging = item["label"] in PACKAGING_PROMPTS
            if expected in (FOOD, REVIEW) or item.get("conflict"):
                return detections
        elif not weak:
            return []

        with self.lock:
            material, strength = self.material.classify(rgb)
        if (detections and item["label"] == "crushed aluminum beverage can" and
                item["confidence"] >= 0.8 and material == "metal" and strength >= 0.6):
            item["category"] = "Can"
            return detections
        if strength < self.material.thresholds[material]:
            return detections
        route = MATERIAL_ROUTE.get(material)
        if detections:
            if route != expected:
                item["category"] = REVIEW
            elif packaging and (material != "metal" or item["confidence"] >= 0.5):
                item.update(category=route, confidence=round(strength, 4))
            elif item["confidence"] < DEFAULT_MIN_CONFIDENCE and material != "metal":
                item.update(label=_material_label(material), category=route, confidence=round(strength, 4))
            return detections
        if material not in ("paper", "plastic"):
            return []

        # Weak localizations must agree with independent, confident material
        # evidence and point to one reasonably sized object in the sorting area.
        matches = []
        for label, box in weak:
            if PROMPTS[label] != route:
                continue
            x1, y1, x2, y2 = box
            if not (0.06 <= (x2 - x1) * (y2 - y1) <= 0.95 and
                    0.15 <= (x1 + x2) / 2 <= 0.85 and 0.15 <= (y1 + y2) / 2 <= 0.85):
                continue
            if any(_iou(box, other) > 0.55 for other in matches):
                continue
            matches.append(box)
        if len(matches) == 1:
            detections.append({
                "label": _material_label(material), "category": route,
                "confidence": round(strength, 4),
                "box": [round(max(0.0, min(1.0, x)), 5) for x in matches[0]],
            })
        return detections


def _material_label(material):
    return {"paper": "paper item", "plastic": "plastic item"}[material]
