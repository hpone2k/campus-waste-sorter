"""The four-state sorting rule and visible-item geometry do not need hardware."""

import unittest
from unittest.mock import Mock

import numpy as np
from PIL import Image, ImageDraw

if __package__:
    from .closedset.detector import (
        WasteDetector,
        connected_material,
        consensus_boxes,
        foreground,
        groups,
        original_box,
        route,
    )
    from .confidence import category_thresholds
else:
    from closedset.detector import (
        WasteDetector,
        connected_material,
        consensus_boxes,
        foreground,
        groups,
        original_box,
        route,
    )
    from confidence import category_thresholds


class FixedSortingTests(unittest.TestCase):
    box = [0.15, 0.12, 0.67, 0.87]

    def test_consensus_reuses_same_physical_extent_and_rejects_one_weak_view(self):
        box = [0.2, 0.1, 0.55, 0.73]
        rotated = [0.1, 0.45, 0.73, 0.8]
        self.assertTrue(np.allclose(original_box(rotated, 1), box))
        observations = [
            (0, box, 1, 0.87),
            (1, original_box(rotated, 1), 1, 0.75),
            (2, [0.72, 0.4, 0.96, 0.8], 2, 0.30),
        ]
        result = consensus_boxes(observations)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0][1], 1)
        self.assertTrue(np.allclose(result[0][0], box))

    def test_adjacent_same_colored_parts_require_a_visible_connection(self):
        image = Image.new("RGB", (180, 100), "white")
        draw = ImageDraw.Draw(image)
        draw.rectangle((14, 22, 76, 78), fill="orange")
        draw.rectangle((83, 22, 157, 78), fill="orange")
        boxes = ([0.07, 0.20, 0.43, 0.80], [0.46, 0.20, 0.88, 0.80])
        self.assertFalse(connected_material(image, *boxes))
        draw.rectangle((74, 42, 85, 56), fill="orange")
        self.assertTrue(connected_material(image, *boxes))

    def test_isolated_below_threshold_routes_to_general_with_actual_model_scores(self):
        limits = category_thresholds(0.38, {"Can": 0.87, "General waste": 1.0})
        item = route([0.03, 0.84, 0.10, 0.03], self.box, limits, 0.08)
        self.assertEqual(
            (item["category"], item["routing_reason"]),
            ("General waste", "below_threshold"),
        )
        self.assertEqual(
            (item["confidence"], item["model_category"], item["model_confidence"]),
            (0.03, "Can", 0.84),
        )
        other = route(
            [0.03, 0.84, 0.10, 0.03],
            self.box,
            category_thresholds(0.38, {"Can": 0.80}),
            0.08,
        )
        self.assertEqual(
            (other["category"], other["routing_reason"]), ("Can", "classified")
        )

    def test_ambiguous_visible_item_never_exposes_fifth_class(self):
        item = route(
            [0.41, 0.42, 0.14, 0.03], self.box, category_thresholds(0.18), 0.08
        )
        self.assertEqual(
            (item["category"], item["routing_reason"], item["confidence"]),
            ("General waste", "ambiguous", 0.03),
        )

    def test_zero_sized_and_nested_proposals_cannot_create_additional_items(self):
        left = [0.05, 0.15, 0.4, 0.85]
        right = [0.6, 0.2, 0.9, 0.8]
        boxes = groups(
            [
                (left, 1, 0.7),
                ([0.15, 0.3, 0.25, 0.5], 3, 0.6),
                (right, 0, 0.8),
                ([0.1, 0.1, 0.1, 0.1], 2, 0.5),
            ]
        )
        self.assertEqual(len(boxes), 2)

    def test_uniform_camera_frame_stays_idle_even_at_low_threshold(self):
        d = WasteDetector.__new__(WasteDetector)
        d.detector = Mock()
        self.assertEqual(
            d.detect_scene(Image.new("RGB", (640, 480), "gray"), 0.18), ([], "none")
        )
        d.detector.predict.assert_not_called()

    def test_foreground_box_tracks_pixels_in_wide_frame(self):
        im = Image.new("RGB", (640, 360), (230, 225, 220))
        ImageDraw.Draw(im).ellipse((155, 75, 400, 300), fill="navy")
        expected = np.array([155 / 640, 75 / 360, 400 / 640, 300 / 360])
        self.assertTrue(np.allclose(foreground(im), expected, atol=0.025))


if __name__ == "__main__":
    unittest.main()
