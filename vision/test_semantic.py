"""Material confidence and spatial fusion regressions for the production semantic route."""

import unittest
from threading import Lock
from types import SimpleNamespace
from unittest.mock import Mock

import torch
from PIL import Image, ImageDraw

if __package__:
    from .archived_openvocab import WasteDetector
    from .sorting_scene import SortingScene, proposal_groups
else:
    from archived_openvocab import WasteDetector
    from sorting_scene import SortingScene, proposal_groups


def scene(global_decision, proposals, local):
    classifier = Mock()
    classifier.abstain_margin = 0.02
    classifier.predict.side_effect = (
        [[global_decision], local] if proposals else [[global_decision]]
    )
    boxes = SimpleNamespace(
        xyxyn=torch.tensor([p[0] for p in proposals]),
        cls=torch.arange(len(proposals)),
        conf=torch.tensor([p[2] for p in proposals]),
    )
    detector = Mock()
    detector.predict.return_value = [
        SimpleNamespace(boxes=boxes, names={i: p[1] for i, p in enumerate(proposals)})
    ]
    model = WasteDetector.__new__(WasteDetector)
    model.semantic_scene = SortingScene(classifier, detector, "cpu", Lock())
    return model


class SemanticTests(unittest.TestCase):
    def setUp(self):
        self.image = Image.new("RGB", (120, 100), "white")
        ImageDraw.Draw(self.image).rectangle((32, 20, 76, 82), fill="navy")

    def test_low_can_confidence_only_restored_by_its_own_slider(self):
        def detect(limits):
            rect = [0.25, 0.18, 0.69, 0.85]
            model = scene(
                ("Can", 0.32, 0.07, rect),
                [(rect, "tin food can", 0.55)],
                [("Can", 0.32, 0.07, None)],
            )
            return model.detect_scene(self.image, category_confidence=limits)

        self.assertEqual(detect({"Plastic": 0.18}), ([], "uncertain"))
        items, status = detect({"Can": 0.25})
        self.assertEqual(status, "single")
        self.assertEqual(
            [(i["category"], i["confidence"]) for i in items], [("Can", 0.32)]
        )

    def test_separate_items_preserve_multiple_when_filtered(self):
        regions = [
            ([0.02, 0.12, 0.38, 0.63], "newspaper", 0.82),
            ([0.55, 0.15, 0.94, 0.82], "soda can", 0.62),
        ]
        model = scene(
            ("Paper", 0.80, 0.70, regions[0][0]),
            regions,
            [("Paper", 0.80, 0.70, None), ("Can", 0.79, 0.61, None)],
        )
        items, status = model.detect_scene(
            self.image, category_confidence={"Can": 0.90}
        )
        self.assertEqual(status, "multiple")
        self.assertEqual([item["category"] for item in items], ["Paper"])

    def test_fruit_artwork_is_one_region_inside_a_can(self):
        outer = [0.15, 0.1, 0.87, 0.9]
        inner = [0.35, 0.4, 0.54, 0.63]
        merged = proposal_groups(
            [inner, outer], ["apple", "tin food can"], [0.77, 0.65]
        )
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["box"], outer)

    def test_uniform_frame_skips_both_models(self):
        model = scene(("Can", 0.99, 0.94, [0, 0, 1, 1]), [], [])
        self.assertEqual(
            model.detect_scene(Image.new("RGB", (80, 70), "white")), ([], "none")
        )
        model.semantic_scene.classifier.predict.assert_not_called()

    def test_local_material_and_shape_outweigh_packaging_background(self):
        box = [0.24, 0.16, 0.71, 0.89]

        def detect(limits=None):
            model = scene(
                ("Plastic", 0.89, 0.79, [0, 0, 1, 1]),
                [(box, "crushed aluminum beverage can", 0.76)],
                [("Can", 0.94, 0.90, None)],
            )
            return model.detect_scene(self.image, category_confidence=limits)

        items, status = detect()
        self.assertEqual(
            (status, items[0]["category"], items[0]["confidence"]),
            ("single", "Can", 0.76),
        )
        self.assertEqual(detect({"Can": 0.81, "Plastic": 0.18}), ([], "uncertain"))

    def test_missing_can_shape_and_unrelated_can_box_do_not_confirm_metal(self):
        target = [0.05, 0.05, 0.35, 0.42]
        model = scene(
            ("Paper", 0.92, 0.82, [0, 0, 1, 1]),
            [(target, "cardboard carton", 0.75)],
            [("Can", 0.94, 0.88, None)],
        )
        first = model.semantic_scene.detector.predict.return_value[0]
        # The box near the center, mapped back from any turn, is unrelated
        # to the discarded item near the top left.
        other = SimpleNamespace(
            boxes=SimpleNamespace(
                xyxyn=torch.tensor([[0.45, 0.45, 0.55, 0.55]]),
                cls=torch.tensor([0]),
                conf=torch.tensor([0.96]),
            ),
            names={0: "tin food can"},
        )
        model.semantic_scene.detector.predict.side_effect = (
            [first],
            [other, other, other],
        )
        items, _ = model.detect_scene(self.image)
        self.assertNotIn("Can", [item["category"] for item in items])


if __name__ == "__main__":
    unittest.main()
