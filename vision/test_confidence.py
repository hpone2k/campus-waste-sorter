"""Per-request confidence settings, category conflicts, and scene-status regressions."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from PIL import Image

if __package__:
    from .archived_openvocab import WasteDetector, _angle_consensus, category_thresholds
    from .server import category_confidence_header
else:
    from archived_openvocab import WasteDetector, _angle_consensus, category_thresholds
    from server import category_confidence_header


def candidate(category, confidence, box):
    return {"label": category, "category": category, "confidence": confidence, "box": box}


class ConfidenceTests(unittest.TestCase):
    def setUp(self):
        self.image = Image.new("RGB", (32, 32))
        self.detector = WasteDetector.__new__(WasteDetector)
        self.paper = candidate("Paper", 0.73, [0.05, 0.1, 0.35, 0.5])
        self.can = candidate("Can", 0.82, [0.55, 0.2, 0.93, 0.78])

    def test_partial_settings_inherit_scalar_and_have_no_cross_request_state(self):
        self.detector._candidates = Mock(return_value=[self.can])
        self.assertEqual(self.detector.detect_scene(self.image, 0.90, {"Paper": 0.18}), ([], "uncertain"))
        self.assertEqual(self.detector.detect_scene(self.image, 0.90, {"Can": 0.82}), ([self.can], "single"))
        self.assertEqual(self.detector.detect(self.image, 0.90), [])
        self.assertEqual(self.detector.detect(self.image), [self.can])

    def test_filtering_one_box_keeps_multi_item_scene(self):
        self.detector._candidates = Mock(return_value=[self.paper, self.can])
        self.assertEqual(self.detector.detect_scene(self.image, category_confidence={"Can": 0.83}),
                         ([self.paper], "multiple"))
        self.assertEqual(self.detector.detect_scene(self.image, category_confidence={"Paper": 0.74}),
                         ([self.can], "multiple"))
        self.assertEqual(self.detector.detect_scene(self.image, 1.0), ([], "uncertain"))

    def test_only_requested_material_gets_lower_object_threshold(self):
        boxes = Mock()
        boxes.xyxyn.cpu().tolist.return_value = [self.paper["box"], self.can["box"]]
        boxes.cls.int().cpu().tolist.return_value = [0, 1]
        boxes.conf.cpu().tolist.return_value = [0.27, 0.28]
        result = SimpleNamespace(boxes=boxes, names={0: "newspaper", 1: "tin food can"})
        proposals = self.detector._interpret(self.image, result, category_thresholds(0.38, {"Paper": 0.20}))
        self.assertEqual([item["category"] for item in proposals], ["Review", "Paper"])

    def test_angle_conflict_cannot_be_hidden_by_a_high_category_limit(self):
        # Both classes occupy the same centered object in different orientations.
        box = [0.15, 0.15, 0.85, 0.85]
        views = [(0, [candidate("Can", 0.83, box)]),
                 (1, [candidate("Paper", 0.80, box)]), (2, [candidate("Paper", 0.84, box)])]
        limits = category_thresholds(0.38, {"Can": 0.99, "Paper": 0.18})
        self.assertIsNone(_angle_consensus(views, limits, {"paper": 0.99}, {"other": 0.01}))

    def test_canonical_json_map_and_validation(self):
        self.assertEqual(category_confidence_header('{"Plastic":0.18,"General waste":1}', 0.7),
                         {"Plastic": 0.18, "Paper": 0.7, "Metal": 0.7, "General waste": 1.0})
        self.assertEqual(category_confidence_header(None, 0.51),
                         dict.fromkeys(("Plastic", "Paper", "Metal", "General waste"), 0.51))
        for header in ('{"Can":0.66}', '{"Metal":0.66}', '{"Metal":0.66,"Can":0.44}', '{"Can":0.44,"Metal":0.66}'):
            self.assertEqual(category_confidence_header(header, 0.38),
                             {"Plastic": 0.38, "Paper": 0.38, "Metal": 0.66, "General waste": 0.38})
        for header in ('', 'null', '[]', 'false', '{"metal":0.5}', '{"Can":true}', '{"Can":"0.9"}',
                       '{"Can":null}', '{"Can":NaN}', '{"Paper":0.17}', '{"Plastic":1.1}',
                       '{"Paper":0.4,"Paper":0.5}'):
            with self.subTest(header=header), self.assertRaises(ValueError):
                category_confidence_header(header, 0.38)

    def test_archived_evaluation_preserves_the_can_class(self):
        from vision.closedset.serve_evaluation import PhotoHandler
        limits = category_confidence_header('{"Can":0.80}', 0.38, PhotoHandler.threshold_parser)
        self.assertEqual(limits["Can"], 0.80)
        self.assertNotIn("Metal", limits)


if __name__ == "__main__":
    unittest.main()
