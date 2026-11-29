"""Regression checks for the experimental material expert's limited authority."""

import unittest
from vision.closedset.detector import route
from vision.closedset.network import CATEGORIES
from unittest.mock import Mock
from .candidate import CAN, CanEvidence, combine


class CanEvidenceTest(unittest.TestCase):
    def test_auxiliary_cannot_supply_presence_or_localization(self):
        raw = Mock(presence_floor=0.61, margin_floor=0.08)
        aux = Mock()
        heat = object()
        raw.predict.return_value = ([[0.01, 0.03, 0.93, 0.03]], [0.04], heat)
        aux.predict.return_value = ([[0.01, 0.96, 0.01, 0.02]], [0.99], object())
        probabilities, presence, locations = CanEvidence(raw, aux, 0.80).predict(["frame"], spatial=True)
        self.assertEqual(probabilities[0][CAN], 0.96)
        self.assertEqual(presence, [0.04])
        self.assertIs(locations, heat)

    def test_below_gate_and_existing_winner(self):
        base = [0.09, 0.03, 0.84, 0.04]
        self.assertEqual(combine(base, [0.03, 0.74, 0.19, 0.04], 0.75), base)
        can = [0.04, 0.82, 0.10, 0.04]
        self.assertEqual(combine(can, [0.01, 0.97, 0.01, 0.01], 0.75), can)

    def test_calibrated_can_only(self):
        base = [0.15, 0.02, 0.8, 0.03]
        corrected = combine(base, [0.01, 0.91, 0.06, 0.02], 0.82)
        self.assertEqual(corrected[CAN], 0.91)
        self.assertAlmostEqual(sum(corrected), 1)
        self.assertAlmostEqual(corrected[0] / corrected[2], base[0] / base[2])

    def test_category_slider_still_controls_corrected_can(self):
        corrected = combine([0.05, 0.05, 0.85, 0.05], [0.02, 0.89, 0.07, 0.02], 0.80)
        floors = dict.fromkeys(CATEGORIES, 0.38)
        match = route(corrected, [0.1, 0.2, 0.8, 0.9], floors, 0.08)
        self.assertEqual((match["category"], match["routing_reason"]), ("Can", "classified"))
        floors["Can"] = 0.95
        fallback = route(corrected, match["box"], floors, 0.08)
        self.assertEqual((fallback["category"], fallback["routing_reason"]), ("General waste", "below_threshold"))
        self.assertEqual(fallback["model_category"], "Can")
        self.assertLess(fallback["confidence"], 0.1)


if __name__ == "__main__":
    unittest.main()
