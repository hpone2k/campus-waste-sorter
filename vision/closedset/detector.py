"""Route a single presented object using fixed visual labels and supervised boxes."""

from threading import Lock

import cv2
import numpy as np
import torch
from PIL import Image
from ultralytics import YOLO

from .network import CATEGORIES, CLASSIFIER, DETECTOR, FourClassClassifier, crop_box

try:
    from ..confidence import DEFAULT_MIN_CONFIDENCE, category_thresholds
except ImportError:
    from confidence import DEFAULT_MIN_CONFIDENCE, category_thresholds


def area(box):
    return (box[2] - box[0]) * (box[3] - box[1])


def intersection(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(
        0, min(a[3], b[3]) - max(a[1], b[1])
    )


def separated_items(items):
    for i, left in enumerate(items):
        for right in items[i + 1 :]:
            if min(left["model_confidence"], right["model_confidence"]) < 0.70:
                continue
            a, b = left["box"], right["box"]
            if max(a[0] - b[2], b[0] - a[2], a[1] - b[3], b[1] - a[3]) > 0.08:
                return True
    return False


def connected_material(image, first, second):
    """Verify a colored foreground physically spans two adjacent weak proposals."""
    if (
        max(
            first[0] - second[2],
            second[0] - first[2],
            first[1] - second[3],
            second[1] - first[3],
        )
        > 0.045
    ):
        return False
    rgb = image.copy()
    rgb.thumbnail((192, 192))
    hsv = cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2HSV)
    h, w = hsv.shape[:2]
    parts = []
    for x1, y1, x2, y2 in (first, second):
        dx = (x2 - x1) * 0.16
        dy = (y2 - y1) * 0.16
        parts.append(
            (
                slice(int((y1 + dy) * h), max(1, round((y2 - dy) * h))),
                slice(int((x1 + dx) * w), max(1, round((x2 - dx) * w))),
            )
        )
    hist = []
    for region in parts:
        tile = hsv[region]
        valid = (tile[..., 1] > 78) & (tile[..., 2] > 40)
        if not valid.size or valid.mean() < 0.24:
            return False
        hist.append(np.bincount(tile[..., 0][valid] // 10, minlength=18) / valid.size)
    shared = np.minimum(hist[0], hist[1])
    if shared.max() < 0.15:
        return False
    hue = int(shared.argmax()) * 10 + 5
    diff = np.abs(hsv[..., 0].astype(np.int16) - hue)
    mask = (
        (np.minimum(diff, 180 - diff) < 13) & (hsv[..., 1] > 65) & (hsv[..., 2] > 32)
    ).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    count, components = cv2.connectedComponents(mask)
    if count < 2:
        return False
    coverage = [
        np.bincount(components[r].ravel(), minlength=count) / components[r].size
        for r in parts
    ]
    return bool(np.max(np.minimum(coverage[0][1:], coverage[1][1:])) > 0.22)


def groups(raw):
    output = []
    for box, category, score in sorted(raw, key=lambda v: -v[2]):
        box = [float(np.clip(x, 0.0, 1.0)) for x in box]
        if area(box) < 0.004:
            continue
        # Count a printed graphic or a second class for one box only once.
        nested = next(
            (
                i
                for i, other in enumerate(output)
                if intersection(box, other[0]) > 0.72 * min(area(box), area(other[0]))
            ),
            None,
        )
        if nested is None:
            output.append((box, category, float(score)))
        else:
            outer, _, prior = output[nested]
            if area(box) > 1.6 * area(outer) and score >= max(0.26, 0.55 * prior):
                output[nested] = (box, category, float(score))
    return output[:8]


def original_box(box, quarter):
    x1, y1, x2, y2 = box
    if quarter == 1:
        return [1 - y2, x1, 1 - y1, x2]
    if quarter == 2:
        return [1 - x2, 1 - y2, 1 - x1, 1 - y1]
    if quarter == 3:
        return [y1, 1 - x2, y2, 1 - x1]
    return list(box)


def consensus_boxes(observations):
    """Match independent roll views and retain a physical object's median extent."""
    clusters = []
    for quarter, box, category, score in sorted(observations, key=lambda r: -r[3]):
        match = None
        best = 0.34
        for cluster in clusters:
            if any(item[0] == quarter for item in cluster):
                continue
            representative = cluster[0][1]
            intersect = intersection(box, representative)
            iou = intersect / max(0.0001, area(box) + area(representative) - intersect)
            if iou > best:
                best = iou
                match = cluster
        if match is None:
            clusters.append([(quarter, box, category, score)])
        else:
            match.append((quarter, box, category, score))
    output = []
    for cluster in clusters:
        if len(cluster) == 1 and cluster[0][3] < 0.48:
            continue
        box = np.median([row[1] for row in cluster], axis=0).tolist()
        votes = np.zeros(len(CATEGORIES), dtype=float)
        for _, _, category, score in cluster:
            votes[category] += score
        category = int(votes.argmax())
        output.append((box, category, float(votes[category] / len(cluster))))
    return groups(output)


def foreground(image):
    thumb = image.copy()
    thumb.thumbnail((144, 144))
    a = np.asarray(thumb, dtype=np.float32)
    h, w = a.shape[:2]
    if min(h, w) < 12:
        return None
    s = max(2, round(min(h, w) * 0.06))
    samples = np.concatenate(
        [p.reshape(-1, 3) for p in (a[:s, :s], a[:s, -s:], a[-s:, :s], a[-s:, -s:])]
    )
    bg = np.median(samples, axis=0)
    noise = float(np.percentile(abs(samples - bg).max(1), 75))
    if noise > 37:
        return None
    mask = np.uint8(abs(a - bg).max(2) > max(21, noise * 1.7))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    if count < 2:
        return None
    items = sorted(stats[1:], key=lambda s: s[4], reverse=True)
    x, y, bw, bh, size = items[0]
    if not 0.035 <= size / (h * w) <= 0.9 or (
        len(items) > 1 and items[1][4] > 0.36 * size
    ):
        return None
    if size / max(1, bw * bh) < 0.28:
        return None
    if not 0.12 < (x + bw / 2) / w < 0.88 or not 0.12 < (y + bh / 2) / h < 0.88:
        return None
    return [float(x / w), float(y / h), float((x + bw) / w), float((y + bh) / h)]


def activated_region(heat):
    h, w = heat.shape
    lo, hi = np.percentile(heat, [12, 95])
    if hi - lo < 0.04:
        return None
    mask = np.uint8(heat > lo + 0.40 * (hi - lo))
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    if count < 2:
        return None
    x, y, bw, bh, n = max(stats[1:], key=lambda v: v[4])
    if n < 3 or n / (w * h) > 0.93:
        return None
    return [
        max(0.0, (x - 0.45) / w),
        max(0.0, (y - 0.45) / h),
        min(1.0, (x + bw + 0.45) / w),
        min(1.0, (y + bh + 0.45) / h),
    ]


def route(probs, box, limits, margin_floor, ambiguous_presence=False):
    top = int(np.argmax(probs))
    raw = CATEGORIES[top]
    top_score = float(probs[top])
    margin = top_score - float(sorted(probs)[-2])
    reason = "classified"
    if ambiguous_presence or margin < margin_floor:
        reason = "ambiguous"
    elif min(0.9999, round(top_score, 4)) < limits[raw]:
        reason = "below_threshold"
    dest = "General waste" if reason != "classified" else raw
    prob = float(probs[CATEGORIES.index(dest)])
    return dict(
        label=dest,
        category=dest,
        confidence=min(0.9999, round(prob, 4)),
        model_category=raw,
        model_confidence=min(0.9999, round(top_score, 4)),
        routing_reason=reason,
        box=[round(float(x), 5) for x in box],
    )


class WasteDetector:
    def __init__(
        self,
        device=None,
        classifier_weights=CLASSIFIER,
        detector_weights=DETECTOR,
        *,
        rotation_consensus=True,
    ):
        self.device = device or ("cuda:0" if torch.cuda.is_available() else "cpu")
        self.classifier = FourClassClassifier(self.device, classifier_weights)
        self.detector = YOLO(str(detector_weights))
        if list(self.detector.names.values()) != list(CATEGORIES):
            raise ValueError("Unexpected localization class names")
        self.lock = Lock()
        self.rotation_consensus = rotation_consensus

    def _locate(self, rgb, rotated):
        images = [rgb]
        if rotated:
            images.extend(
                rgb.transpose(t)
                for t in (
                    Image.Transpose.ROTATE_90,
                    Image.Transpose.ROTATE_180,
                    Image.Transpose.ROTATE_270,
                )
            )
        results = self.detector.predict(
            source=images,
            imgsz=416,
            conf=0.16,
            iou=0.5,
            device=self.device,
            max_det=16,
            verbose=False,
            save=False,
            rect=not rotated,
        )
        observations = []
        for quarter, result in enumerate(results):
            view = groups(
                zip(
                    result.boxes.xyxyn.cpu().tolist(),
                    result.boxes.cls.int().tolist(),
                    result.boxes.conf.tolist(),
                )
            )
            if not rotated:
                return view
            observations.extend(
                (quarter, original_box(box, quarter), category, score)
                for box, category, score in view
            )
        return consensus_boxes(observations)

    def detect(
        self, image, min_confidence=DEFAULT_MIN_CONFIDENCE, category_confidence=None
    ):
        return self.detect_scene(image, min_confidence, category_confidence)[0]

    def detect_scene(
        self, image, min_confidence=DEFAULT_MIN_CONFIDENCE, category_confidence=None
    ):
        limits = category_thresholds(min_confidence, category_confidence)
        rgb = image.convert("RGB")
        if np.max(np.asarray(rgb.resize((40, 40)), dtype=np.float32).std((0, 1))) < 3:
            return [], "none"
        with self.lock:
            scene = self.classifier.predict([rgb], spatial=True)
            initial = self._decision(rgb, self._locate(rgb, False), scene, limits)
            items, status = initial
            # Avoid disturbing a distinct, confident material estimate or
            # repeatedly searching a confident empty frame. This decision uses
            # the raw visual estimate so slider choices cannot change identity.
            if (
                not self.rotation_consensus
                or status == "none"
                or separated_items(items)
                or (status == "single" and items[0]["model_confidence"] >= 0.80)
            ):
                return initial
            alternative = self._decision(rgb, self._locate(rgb, True), scene, limits)
            return alternative if alternative[1] != "none" else initial

    def _decision(self, rgb, boxes, scene, limits):
        scene_probs, scene_presence, heat = scene
        if boxes:
            images = [crop_box(rgb, b) for b, _, _ in boxes]
            probs, objects, _ = self.classifier.predict(images)
            items = []
            for (box, cls, score), local, objectness in zip(boxes, probs, objects):
                if objectness < self.classifier.presence_floor and score < 0.5:
                    continue
                p = np.asarray(local, dtype=np.float64)
                # The material CNN was calibrated on object crops. Preserve a
                # well-separated material estimate if the surrounding scene or
                # the localizer's auxiliary class disagrees with it.
                strengths = np.sort(p)
                if strengths[-1] < 0.55 or strengths[-1] - strengths[-2] < 0.15:
                    if len(boxes) == 1 and area(box) > 0.30:
                        p = np.exp(
                            0.82 * np.log(p + 1e-8)
                            + 0.18 * np.log(np.asarray(scene_probs[0]) + 1e-8)
                        )
                    p[cls] *= 1 + score
                p /= p.sum()
                items.append(route(p, box, limits, self.classifier.margin_floor))
            if items:
                # Contiguous waste can have distinguishable lobes or folds. A
                # shared color name alone cannot merge physically separate items.
                if (
                    len(items) == len(boxes) == 2
                    and max(b[2] for b in boxes) < 0.55
                    and items[0]["model_category"] == items[1]["model_category"]
                    and min(i["model_confidence"] for i in items) > 0.80
                    and connected_material(rgb, items[0]["box"], items[1]["box"])
                ):
                    a, b = items[0]["box"], items[1]["box"]
                    joined = [
                        min(a[0], b[0]),
                        min(a[1], b[1]),
                        max(a[2], b[2]),
                        max(a[3], b[3]),
                    ]
                    together, _, _ = self.classifier.predict([crop_box(rgb, joined)])
                    return [
                        route(together[0], joined, limits, self.classifier.margin_floor)
                    ], "single"
                return items, ("multiple" if len(items) > 1 else "single")
        measured = foreground(rgb)
        if measured is None and scene_presence[0] < self.classifier.presence_floor:
            return [], "none"
        box = measured if measured is not None else activated_region(heat[0])
        if box is None:
            return [], "none"
        # Reinspect an independently segmented object when it is small relative
        # to the scene. A printed logo or a desk should not set its material.
        selected_probs = scene_probs[0]
        observed = scene_presence[0]
        if measured is not None and area(measured) < 0.70:
            local, presence, _ = self.classifier.predict([crop_box(rgb, measured)])
            if presence[0] >= self.classifier.presence_floor:
                selected_probs = local[0]
                observed = max(observed, presence[0])
        item = route(
            selected_probs,
            box,
            limits,
            self.classifier.margin_floor,
            ambiguous_presence=observed < self.classifier.presence_floor,
        )
        return [item], "single"
