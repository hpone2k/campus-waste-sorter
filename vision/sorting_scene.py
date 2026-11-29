"""Fuse one scene embedding with local evidence from actual YOLO proposals."""

import numpy as np
from PIL import Image

if __package__:
    from .archived_openvocab import PROMPTS, _iou, _original_box
    from .viewpoint import close_item
else:
    from archived_openvocab import PROMPTS, _iou, _original_box
    from viewpoint import close_item


def area(box):
    return (box[2] - box[0]) * (box[3] - box[1])


def intersection(left, right):
    return max(0, min(left[2], right[2]) - max(left[0], right[0])) * max(
        0, min(left[3], right[3]) - max(left[1], right[1])
    )


def overlap_smaller(left, right):
    return intersection(left, right) / max(0.00001, min(area(left), area(right)))


def proposal_groups(boxes, names, confidence):
    """Merge nested label/fruit graphics into the containing physical package."""
    ordered = sorted(
        zip(boxes, names, confidence), key=lambda item: item[2], reverse=True
    )
    groups = []
    for raw, label, score in ordered:
        box = [float(np.clip(v, 0, 1)) for v in raw]
        if area(box) < 0.007 or score < 0.105:
            continue
        group = next(
            (g for g in groups if overlap_smaller(box, g["box"]) >= 0.73), None
        )
        if group is not None:
            # Retain a larger enclosing package when its evidence is credible.
            if area(box) > area(group["box"]) and score >= max(
                0.15, 0.42 * group["score"]
            ):
                group["box"] = box
            group["labels"].add(label)
        elif len(groups) < 8:
            groups.append({"box": box, "score": float(score), "labels": {label}})
    return groups


def expanded_crop(image, box):
    w, h = image.size
    mx = (box[2] - box[0]) * 0.105
    my = (box[3] - box[1]) * 0.105
    x1 = max(0, int((box[0] - mx) * w))
    y1 = max(0, int((box[1] - my) * h))
    x2 = min(w, max(x1 + 1, round((box[2] + mx) * w)))
    y2 = min(h, max(y1 + 1, round((box[3] + my) * h)))
    return image.crop((x1, y1, x2, y2))


def public_item(category, score, box):
    return {
        "label": category,
        "category": category,
        # Finite softmax logits have nonzero alternatives even when float32
        # saturates. Preserve that distinction at the 100% slider endpoint.
        "confidence": min(0.9999, round(float(score), 4)),
        "box": [round(float(v), 5) for v in box],
    }


class SortingScene:
    def __init__(self, classifier, detector, device, lock):
        self.classifier = classifier
        self.detector = detector
        self.device = device
        self.lock = lock

    @staticmethod
    def _can_support(result, target, turns=0):
        """A can-shaped detection must cover the same physical extent as the crop."""
        matches = []
        for label, score, box in zip(
            result.boxes.cls.int().tolist(),
            result.boxes.conf.tolist(),
            result.boxes.xyxyn.tolist(),
        ):
            if (
                PROMPTS.get(result.names[label]) == "Can"
                and _iou(_original_box(box, turns), target) >= 0.55
            ):
                matches.append(score)
        return max(matches, default=0.0)

    def _localized_can(self, image, result, eligible, local, scene_category):
        if scene_category == "Can" or len(eligible) != 1:
            return None
        category, material_score, _, _ = local[0]
        if category != "Can" or material_score < 0.80:
            return None
        target = eligible[0]["box"]
        shape_score = self._can_support(result, target)
        if shape_score < 0.50:
            # Check the conflicting region under camera roll. The extra views
            # must locate a can at the same coordinates in the original frame.
            transforms = (
                Image.Transpose.ROTATE_90,
                Image.Transpose.ROTATE_180,
                Image.Transpose.ROTATE_270,
            )
            rotated = [image.transpose(transform) for transform in transforms]
            results = self.detector.predict(
                source=rotated,
                imgsz=640,
                conf=0.45,
                iou=0.55,
                device=self.device,
                max_det=32,
                verbose=False,
                save=False,
            )
            scores = sorted(
                (self._can_support(r, target, k) for k, r in enumerate(results, 1)),
                reverse=True,
            )
            # A single weak alternate-view detection cannot outvote the scene.
            if sum(score >= 0.50 for score in scores) < 2:
                return None
            shape_score = scores[1]
        return public_item("Can", min(shape_score, material_score), target)

    def identify(self, image):
        # Constant and almost completely flat frames have no visible item.
        preview = np.asarray(image.resize((32, 32)), dtype=np.float32)
        if preview.std(axis=(0, 1)).max() < 3:
            return [], "none"
        with self.lock:
            global_category, global_score, global_margin, heat_box = (
                self.classifier.predict([image], localize=True)[0]
            )
            result = self.detector.predict(
                source=image,
                imgsz=640,
                conf=0.10,
                iou=0.55,
                device=self.device,
                max_det=32,
                verbose=False,
                save=False,
            )[0]
            groups = proposal_groups(
                result.boxes.xyxyn.cpu().tolist(),
                [result.names[i] for i in result.boxes.cls.int().tolist()],
                result.boxes.conf.tolist(),
            )
            # Score each physical object independently. An image-level label must
            # never be duplicated across unrelated boxes.
            eligible = [group for group in groups if group["score"] >= 0.18]
            crops = [expanded_crop(image, group["box"]) for group in eligible]
            local = self.classifier.predict(crops) if crops else []
            corroborated = self._localized_can(
                image, result, eligible, local, global_category
            )
            if corroborated is not None:
                return [corroborated], "single"
        min_margin = self.classifier.abstain_margin
        global_target = global_category != "Other" and global_margin >= min_margin
        accepted = []
        for group, (category, score, margin, _) in zip(eligible, local):
            if category == "Other" or margin < min_margin:
                continue
            # A close-up of the printed fruit on a can is weaker evidence than
            # a confident view of the enclosing can or retail carton.
            if (
                global_target
                and global_category in ("Can", "Paper", "Plastic")
                and category == "General waste"
                and global_score >= 0.70
                and area(group["box"]) < 0.45
                and heat_box
                and overlap_smaller(group["box"], heat_box) > 0.72
            ):
                continue
            if global_target and category == global_category:
                score = (
                    (score * 0.62 + global_score * 0.38)
                    if area(group["box"]) >= 0.12
                    else score
                )
            accepted.append(
                (public_item(category, score, group["box"]), group["score"])
            )
        # Require two actual, independently supported objects for multiple.
        separate = [
            item
            for item, proposal in accepted
            if proposal >= 0.26 and item["confidence"] >= 0.58
        ]
        if len(separate) > 1:
            return separate, "multiple"
        if global_target:
            matching = [v for v, _ in accepted if v["category"] == global_category]
            if matching:
                return [
                    max(
                        matching,
                        key=lambda item: (item["confidence"], area(item["box"])),
                    )
                ], "single"
            framing = close_item(image)
            if framing is not None:
                box = framing[0]
            else:
                box = heat_box
            if box and area(box) > 0.025:
                # Prefer the accurate outer detector box if it localizes the
                # same area as the localized text evidence.
                matches = [
                    g
                    for g in groups
                    if overlap_smaller(g["box"], box) > 0.5
                    and 0.28 * area(box) <= area(g["box"]) <= 2.7 * area(box)
                ]
                if matches:
                    box = max(matches, key=lambda g: g["score"])["box"]
                return [public_item(global_category, global_score, box)], "single"
        if accepted:
            item, proposal = max(accepted, key=lambda v: v[0]["confidence"])
            # A person or an office can occupy the rest of a real camera frame;
            # a distinct, localized object may still qualify for sorting.
            if (
                proposal >= 0.26
                and item["confidence"] >= 0.60
                and area(item["box"]) < 0.78
            ):
                return [item], "multiple" if len(separate) > 1 else "single"
        return [], "none" if global_category == "Other" else "uncertain"
