"""Compare the two campus vocabularies on the same YOLO-E boxes and masks."""

from contextvars import ContextVar

import torch
from ultralytics import YOLOE
from ultralytics.models.yolo.segment.predict import SegmentationPredictor
from ultralytics.utils import nms, ops

from .yoloe_prompts import MATERIAL_ADDITIONS, PAPER_SHAPES, PROMPTS, RECYCLABLE_ADDITIONS


FLATTENED_BOX = "flattened cardboard box"
FLATTENED_BOX_MINIMUM = 0.50
FLATTENED_BOX_DISCOUNT = 0.12
FLATTENED_BOX_INDEX = tuple(PROMPTS).index(FLATTENED_BOX)
ORDINARY_IDS = tuple(i for i, label in enumerate(PROMPTS) if label not in PAPER_SHAPES)
ESTABLISHED_IDS = tuple(i for i, label in enumerate(PROMPTS) if label not in PAPER_SHAPES and label not in MATERIAL_ADDITIONS)
MATERIAL_IDS = tuple(i for i, label in enumerate(PROMPTS) if label in MATERIAL_ADDITIONS)
PAPER_SHAPE_IDS = tuple(i for i, label in enumerate(PROMPTS) if label in PAPER_SHAPES)
LEGACY_ORDINARY_IDS = tuple(
    i for i, label in enumerate(PROMPTS) if label not in PAPER_SHAPES and label not in RECYCLABLE_ADDITIONS
)
# A comparison request collects results across all batches in a single predict()
# call. Ordinary predict() calls in other threads keep their usual fast path.
_legacy_results = ContextVar("campus_legacy_results", default=None)


class PaperShapePredictor(SegmentationPredictor):
    def postprocess(self, preds, img, orig_imgs):
        decoded, prototypes = preds[0] if isinstance(preds[0], tuple) else preds
        class_count = len(PROMPTS)
        mask_start = 4 + class_count
        if self.model.end2end or decoded.ndim != 3 or decoded.shape[1] != mask_start + prototypes.shape[1]:
            raise ValueError("Expected unfiltered YOLO-E boxes, class scores and segmentation coefficients.")

        # Regular NMS keeps only the strongest class on each anchor. Filtering
        # the two groups separately retains each group's native score and mask.
        def select(class_ids):
            # The checkpoint retains the five protected phrases at their original
            # indices. Later ordinary material labels therefore form a disjoint range.
            checkpoint_ids = torch.tensor(class_ids, device=decoded.device)
            scores = decoded[:, 4:mask_start].index_select(1, checkpoint_ids)
            predictions = torch.cat((decoded[:, :4], scores, decoded[:, mask_start:]), dim=1)
            has_flattened_box = FLATTENED_BOX_INDEX in class_ids
            if has_flattened_box:
                predictions[:, 4 + class_ids.index(FLATTENED_BOX_INDEX)] -= FLATTENED_BOX_DISCOUNT
            result = nms.non_max_suppression(
                predictions, self.args.conf, self.args.iou,
                agnostic=self.args.agnostic_nms, nc=len(class_ids), max_det=self.args.max_det,
                return_idxs=has_flattened_box,
            )
            if has_flattened_box:
                detections, anchors = result
            else:
                detections = result
            for batch, rows in enumerate(detections):
                if not len(rows):
                    continue
                classes = checkpoint_ids[rows[:, 5].long()]
                rows[:, 5] = classes
                if has_flattened_box:
                    # NMS ranks with the discount. Publish each winning class's
                    # unmodified model probability from its original anchor.
                    rows[:, 4] = decoded[batch, 4 + classes, anchors[batch].long().view(-1)]
            return detections

        # The material-specific labels compete with the established evidence
        # during routing. Preserve both native hypotheses at the same anchor.
        ordinary = select(ESTABLISHED_IDS)
        material = select(MATERIAL_IDS)
        shapes = select(PAPER_SHAPE_IDS)
        merged = [torch.cat(group) for group in zip(ordinary, shapes, material)]
        if not isinstance(orig_imgs, list):
            orig_imgs = ops.convert_torch2numpy_batch(orig_imgs)[..., ::-1]
        expanded = self.construct_results(merged, img, orig_imgs, prototypes)
        previous = _legacy_results.get()
        if previous is not None:
            legacy = select(LEGACY_ORDINARY_IDS)
            for i, rows in enumerate(legacy):
                if not len(material[i]) and torch.equal(rows, ordinary[i]):
                    previous.append(expanded[i])
                else:
                    previous.append(self.construct_result(
                        torch.cat((rows, shapes[i])), img, orig_imgs[i], self.batch[0][i], prototypes[i]
                    ))
        return expanded


class PaperShapeYOLOE(YOLOE):
    def predict_vocabularies(self, source, **kwargs):
        """Return (legacy, expanded) segmentation Results from the same neural predictions."""
        if kwargs.get("stream"):
            raise ValueError("Vocabulary comparison requires a finite batch of images.")
        legacy = []
        token = _legacy_results.set(legacy)
        try:
            expanded = self.predict(source, **kwargs)
        finally:
            _legacy_results.reset(token)
        if len(legacy) != len(expanded):
            raise RuntimeError("YOLO-E did not return both vocabularies for every image.")
        return legacy, expanded

    @property
    def task_map(self):
        tasks = super().task_map
        tasks["segment"]["predictor"] = PaperShapePredictor
        return tasks
