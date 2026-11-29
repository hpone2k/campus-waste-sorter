"""Routing and grounding checks independent of hardware or weight downloads."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import torch
from PIL import Image

from vision.confidence import material_thresholds as category_thresholds
from vision.paper_predictor import ESTABLISHED_IDS, FLATTENED_BOX, MATERIAL_IDS, ORDINARY_IDS, PAPER_SHAPE_IDS, PaperShapePredictor
from vision.prompted_yoloe import (
    MODEL_NAME, WASTE_PROMPT_COUNT, Observation as Hit, WasteDetector, capped_bottle, original_box, resolve, route_views,
    route_vocabularies,
)
from vision.yoloe_prompts import PAPER_SHAPES, PROMPTS, RECYCLABLE_ADDITIONS


def decision(*hits, thresholds=None):
    return resolve(hits, category_thresholds(category_confidence=thresholds))


PKG = (0.11, 0.08, 0.82, 0.94)
GRAPHIC = (0.32, 0.31, 0.56, 0.61)


class PromptRoutingTests(unittest.TestCase):
    def test_capped_bottle_reports_whole_bottle_score_and_obeys_plastic_threshold(self):
        can = Hit("opened food can", 0.66, PKG)
        body = Hit("cylindrical clear plastic drink container", 0.68, PKG)
        cap = Hit("plastic bottle cap", 0.81, (0.13, 0.34, 0.32, 0.59))
        bottle = Hit("clear PET soda bottle", 0.55, PKG, view=1)
        old, new = ([can], []), ([can, body, cap], [bottle])
        result, status = route_vocabularies(old, new, category_thresholds())
        self.assertEqual((status, result[0]["matched_prompt"], result[0]["confidence"], result[0]["box"]),
                         ("single", bottle.label, bottle.score, list(bottle.box)))
        result, _ = route_vocabularies(old, new, category_thresholds(category_confidence={"Plastic": 0.90}))
        self.assertEqual((result[0]["category"], result[0]["model_category"], result[0]["model_confidence"],
                          result[0]["routing_reason"]), ("General waste", "Plastic", bottle.score, "below_threshold"))

    def test_cap_alone_separate_objects_and_a_metal_closure_cannot_change_the_body_material(self):
        can = Hit("steel food can", 0.64, PKG)
        incumbent = decision(can)
        body = Hit("transparent PET beverage can", 0.66, PKG)
        bottle = Hit("plastic water bottle", 0.52, PKG, view=1)
        cap = Hit("plastic bottle cap", 0.72, (0.14, 0.12, 0.28, 0.23))
        metal_cap = Hit("metal bottle cap", 0.73, cap.box)
        for observations in ([cap], [body, cap, metal_cap], [body, Hit(cap.label, cap.score, (0.83, 0.3, 0.95, 0.5))],
                             [Hit(body.label, 0.61, body.box), cap], [Hit(body.label, body.score, body.box, view=1), cap]):
            self.assertIsNone(capped_bottle([bottle], observations, incumbent))
        self.assertIsNone(capped_bottle([bottle], [body, cap], (incumbent[0] * 2, "multiple")))

    def test_established_crushed_paper_region_wins_over_generic_film_before_sliders(self):
        paper = Hit("crushed paper", 0.72, PKG)
        film = Hit("clear acetate film", 0.86, PKG)
        prior, expanded = ([paper], []), ([paper, film], [])
        items, status = route_vocabularies(prior, expanded, category_thresholds())
        self.assertEqual((status, items[0]["category"], items[0]["matched_prompt"], items[0]["confidence"]),
                         ("single", "Paper", "crushed paper", 0.72))
        items, _ = route_vocabularies(prior, expanded, category_thresholds(category_confidence={"Paper": 1.0, "Plastic": 0.18}))
        self.assertEqual((items[0]["category"], items[0]["model_category"], items[0]["routing_reason"]),
                         ("General waste", "Paper", "below_threshold"))

    def test_separate_foil_and_uncertain_materials_keep_their_own_boxes(self):
        left, right = (0.03, 0.1, 0.43, 0.8), (0.57, 0.2, 0.91, 0.69)
        old = Hit("sheet of paper", 0.76, left)
        foil = Hit("crumpled aluminum foil", 0.72, right)
        items, status = route_vocabularies(([old], []), ([old, foil], []), category_thresholds())
        self.assertEqual((status, [(o["category"], o["box"]) for o in items]),
                         ("multiple", [("Paper", list(left)), ("Metal", list(right))]))
        for value in (0.18, 0.38, 0.85):
            limits = category_thresholds(category_confidence={"Metal": value})
            uncertain, status = route_vocabularies(([], []), ([Hit("crumpled aluminum foil", 0.45, right)], []), limits)
            self.assertEqual((status, uncertain[0]["category"], uncertain[0]["box"], uncertain[0]["model_confidence"]),
                             ("single", "General waste", list(right), 0.45))

    def test_film_conflict_preserves_separate_foil_at_high_and_low_thresholds(self):
        left, right = (0.02, 0.12, 0.38, 0.78), (0.55, 0.1, 0.93, 0.81)
        for page_box, foil_box in ((left, right), (right, left)):
            hits = [Hit("printed office paper", 0.58, page_box), Hit("clear acetate film", 0.87, page_box),
                    Hit("crumpled aluminum foil", 0.77, foil_box)]
            for value, route in ((0.18, "Metal"), (1.00, "General waste")):
                limits = category_thresholds(category_confidence={"Metal": value})
                items, status = route_vocabularies(([], []), (hits, []), limits)
                actual = {tuple(o["box"]): (o["category"], o["model_category"]) for o in items}
                self.assertEqual((status, actual), ("multiple", {page_box: ("Paper", "Paper"), foil_box: (route, "Metal")}))
    def test_plastic_body_owns_a_narrow_metal_rim_in_either_orientation(self):
        body = (0.13, 0.1, 0.7, 0.91)
        for rim in ((0.18, 0.105, 0.67, 0.24), (0.135, 0.12, 0.23, 0.86)):
            metal = Hit("opened food can", 0.85, rim)
            plastic = Hit("clear plastic can with aluminum lid", 0.57, body)
            result, status = route_vocabularies(([metal], []), ([metal, plastic], []), category_thresholds())
            self.assertEqual((status, result[0]["category"], result[0]["model_confidence"], result[0]["box"]),
                             ("single", "Plastic", 0.57, list(body)))
            blocked, _ = route_vocabularies(([metal], []), ([metal, plastic], []),
                                             category_thresholds(category_confidence={"Plastic": 0.8}))
            self.assertEqual((blocked[0]["category"], blocked[0]["model_category"], blocked[0]["routing_reason"]),
                             ("General waste", "Plastic", "below_threshold"))
        left = (0.02, 0.3, 0.10, 0.47)
        items, status = decision(Hit("metal jar lid", 0.78, left), plastic)
        self.assertEqual((status, [o["category"] for o in items]), ("multiple", ["Metal", "Plastic"]))
        original = Hit("steel food can", 0.82, body)
        items, _ = route_vocabularies(([original], []), ([plastic], []), category_thresholds())
        self.assertEqual(items[0]["category"], "Metal")

    def test_a_clear_material_requires_its_own_localized_evidence(self):
        for label in ("clear plastic sheet", "transparent acrylic panel", "transparent plastic screen protector", "clear acetate film"):
            self.assertEqual(decision(Hit(label, 0.66, (0, 0, 1, 1))), ([], "none"))
            actual, _ = decision(Hit(label, 0.61, GRAPHIC))
            self.assertEqual((actual[0]["category"], actual[0]["matched_prompt"]), ("Plastic", label))
        generic, _ = decision(Hit("object", 0.80, GRAPHIC))
        self.assertEqual((generic[0]["category"], generic[0]["routing_reason"]), ("General waste", "ambiguous"))

    def test_two_recognized_printed_page_cues_survive_a_competing_film_match(self):
        news = Hit("newspaper", 0.32, PKG)
        page = Hit("printed office paper", 0.46, PKG, view=1)
        clear = Hit("clear acetate film", 0.61, PKG, view=1)
        items, _ = route_vocabularies(([news], []), ([news], [page, clear]), category_thresholds())
        self.assertEqual((items[0]["matched_prompt"], items[0]["model_confidence"]), ("printed office paper", 0.46))

    def test_confident_and_repeated_distinct_materials_keep_their_locations(self):
        left = Hit("transparent acrylic panel", 0.71, (0.02, 0.1, 0.50, 0.9))
        right = Hit("clear plastic sheet", 0.46, (0.62, 0.12, 0.89, 0.5))
        repeat = Hit("clear acetate film", 0.31, right.box, view=2)
        items, status = route_vocabularies(([], []), ([left, right], [repeat]), category_thresholds())
        self.assertEqual((status, [i["category"] for i in items]), ("multiple", ["Plastic", "Plastic"]))

    def test_corroborated_added_phrase_uses_native_score_and_independent_slider(self):
        old = ([Hit("newspaper", 0.34, PKG)], [])
        new = ([Hit("printed office paper", 0.46, PKG)], [])
        result, _ = route_vocabularies(old, new, category_thresholds())
        self.assertEqual((result[0]["matched_prompt"], result[0]["confidence"]), ("printed office paper", 0.46))
        blocked, _ = route_vocabularies(old, new, category_thresholds(category_confidence={"Paper": 1.0}))
        self.assertEqual((blocked[0]["routing_reason"], blocked[0]["category"], blocked[0]["model_category"],
                          blocked[0]["model_confidence"]), ("below_threshold", "General waste", "Paper", 0.46))
        weak = ([Hit("printed office paper", 0.29, PKG)], [])
        low, _ = route_vocabularies(old, weak, category_thresholds(category_confidence={"Paper": 0.25}))
        self.assertEqual((low[0]["matched_prompt"], low[0]["confidence"]), ("printed office paper", 0.29))
        unrelated, _ = route_vocabularies(old, weak, category_thresholds(category_confidence={"Metal": 0.18}))
        self.assertEqual(unrelated[0]["routing_reason"], "below_threshold")

    def test_recyclable_challenge_preserves_food_and_requires_margin_for_prior_material(self):
        cand = ([Hit("lidded plastic food tub", 0.63, PKG)], [])
        for label, score, expected in (("orange peel", 0.40, "orange peel"),
                                       ("opened food can", 0.57, "opened food can"),
                                       ("opened food can", 0.54, "lidded plastic food tub")):
            old = ([Hit(label, score, PKG)], [])
            items, status = route_vocabularies(old, cand, category_thresholds())
            self.assertEqual((status, items[0]["matched_prompt"]), ("single", expected))
        blocked, _ = route_vocabularies(([Hit("opened food can", 0.54, PKG)], []), cand,
                                        category_thresholds(category_confidence={"Plastic": 1.0}))
        self.assertEqual((blocked[0]["model_category"], blocked[0]["model_confidence"]), ("Plastic", 0.63))

    def test_added_full_frame_surface_yields_to_localized_food(self):
        peel = Hit("orange peel", 0.40, GRAPHIC)
        tray = Hit("clear plastic food tray", 0.58, (0, 0, 1, 1))
        items, status = route_views([tray, peel], [], category_thresholds())
        self.assertEqual((status, items[0]["matched_prompt"]), ("single", "orange peel"))

    def test_distinct_recyclable_can_join_an_incumbent_and_preserves_multiple(self):
        left, right = (0.10, 0.10, 0.40, 0.80), (0.55, 0.10, 0.90, 0.80)
        existing = Hit("whole pear", 0.70, left)
        extra = Hit("plastic bottle cap", 0.55, right)
        items, status = route_vocabularies(([existing], []), ([existing, extra], []), category_thresholds())
        self.assertEqual((status, [i["matched_prompt"] for i in items]), ("multiple", ["whole pear", "plastic bottle cap"]))
        cases = [
            (([existing, Hit("opened food can", 0.68, right)], []), ([extra], []), "multiple"),
            (([], []), ([Hit("plastic bottle cap", 0.49, right)], []), "single"),
            (([], []), ([extra], []), "single"),
        ]
        for old, new, expected in cases:
            self.assertEqual(route_vocabularies(old, new, category_thresholds())[1], expected)

    def test_localized_objects_survive_rejected_material_choices(self):
        bounds = (0.1, 0.2, 0.4, 0.6)
        empty = ([], [])
        for phrase, score, category in (("crumpled paper ball", 0.46, "Paper"),
                                        ("plastic bottle cap", 0.49, "Plastic"),
                                        ("object", 0.68, None)):
            views = ([Hit(phrase, score, bounds)], [])
            old = views if phrase in PAPER_SHAPES else empty
            items, status = route_vocabularies(old, views, category_thresholds())
            item, = items
            self.assertEqual((status, item["category"], item["routing_reason"], item["box"]),
                             ("single", "General waste", "ambiguous", list(bounds)))
            self.assertEqual((item["confidence"], item["model_category"], item["model_confidence"]),
                             (0.0, category, score if category else None))
            self.assertNotIn("matched_prompt", item)
        weak_material = ([Hit("printed office paper", 0.29, bounds), Hit("object", 0.71, bounds)], [])
        item, = route_vocabularies(empty, weak_material, category_thresholds())[0]
        self.assertEqual((item["category"], item["model_category"], item["routing_reason"], item["box"]),
                         ("General waste", "Paper", "below_threshold", list(bounds)))
        for observation in (Hit("clear plastic food tray", 0.45, (0.0, 0.0, 0.99, 0.99)),
                            Hit("object", 0.20, bounds), Hit("hand", 0.90, bounds)):
            self.assertEqual(route_vocabularies(empty, ([observation], []), category_thresholds()), ([], "none"))
        hand = ([Hit("hand", 0.93, bounds)], [])
        self.assertEqual(route_vocabularies(hand, ([Hit("object", 0.71, bounds)], []), category_thresholds()), ([], "none"))

    def test_flattened_floor_is_distinct_from_the_paper_slider(self):
        items, _ = decision(Hit(FLATTENED_BOX, 0.49, PKG), thresholds={"Paper": 0.18})
        item = items[0]
        self.assertEqual((item["routing_reason"], item["model_category"], item["model_confidence"]),
                         ("ambiguous", "Paper", 0.49))
        self.assertEqual((item["candidate_prompt"], item["prompt_min_confidence"]), (FLATTENED_BOX, 0.50))
        self.assertNotIn("matched_prompt", item)
        items, _ = decision(Hit(FLATTENED_BOX, 0.49, PKG), thresholds={"Paper": 0.85})
        self.assertEqual(items[0]["routing_reason"], "below_threshold")
        self.assertNotIn("prompt_min_confidence", items[0])
        self.assertEqual(decision(Hit(FLATTENED_BOX, 0.50, PKG))[0][0]["matched_prompt"], FLATTENED_BOX)
        strong, _ = decision(Hit(FLATTENED_BOX, 0.88, PKG), thresholds={"Paper": 0.85})
        self.assertEqual((strong[0]["confidence"], strong[0]["matched_prompt"]), (0.88, FLATTENED_BOX))

    def test_flattened_discount_preserves_the_winning_native_paper_score(self):
        items, _ = decision(Hit(FLATTENED_BOX, 0.53, PKG), Hit("newspaper", 0.44, PKG, view=1))
        self.assertEqual((items[0]["matched_prompt"], items[0]["confidence"], items[0]["model_confidence"]),
                         ("newspaper", 0.44, 0.44))
        for label in ("cardboard box", "crumpled sheet of paper", "paperboard cereal box"):
            item = decision(Hit(label, 0.38, PKG))[0][0]
            self.assertEqual((item["matched_prompt"], item["confidence"]), (label, 0.38))
        hits = [Hit(FLATTENED_BOX, 0.65, PKG), Hit("crushed paper", 0.61, PKG)]
        self.assertEqual(route_views(hits, [], category_thresholds())[0][0]["matched_prompt"], "crushed paper")

    def test_prompt_ranking_keeps_native_score_and_mask_for_duplicate_coordinates(self):
        predictor = PaperShapePredictor.__new__(PaperShapePredictor)
        predictor.model = SimpleNamespace(end2end=False)
        predictor.args = SimpleNamespace(conf=0.10, iou=0.50, agnostic_nms=True, max_det=48)
        predictor.construct_results = lambda detections, *args: detections
        flat, news, crushed = [list(PROMPTS).index(s) for s in (FLATTENED_BOX, "newspaper", "crushed paper")]
        raw = torch.zeros(1, 4 + len(PROMPTS) + 2, 3)
        raw[0, :4] = torch.tensor([[20,20,70], [20,20,65], [10,10,12], [10,10,8]])
        raw[0, 4 + flat] = torch.tensor([0.54, 0.57, 0.83])
        raw[0, 4 + news] = torch.tensor([0.39, 0.47, 0])
        raw[0, 4 + crushed, 0] = 0.61
        raw[0, -2:] = torch.tensor([[0.1,0.8,0.4], [0.2,0.9,0.5]])
        proto = torch.zeros(1, 2, 8, 8)
        detections, = predictor.postprocess((raw, proto), None, [np.zeros((100, 100, 3))])
        actual = {int(row[5]): row for row in detections}
        self.assertEqual(set(actual), {flat, news, crushed})
        # Anchors 0 and 1 have identical geometry and different masks.
        for cls, anchor in ((flat, 2), (news, 1), (crushed, 0)):
            row = actual[cls]
            self.assertEqual(row[4].item(), raw[0, 4 + cls, anchor].item())
            torch.testing.assert_close(row[6:], raw[0, -2:, anchor])
            cx, cy, w, h = raw[0, :4, anchor]
            torch.testing.assert_close(row[:4], torch.stack((cx-w/2, cy-h/2, cx+w/2, cy+h/2)))

    def test_exact_public_vocabulary(self):
        self.assertEqual([sum(v == c for v in PROMPTS.values()) for c in
                          ("Plastic", "Metal", "Paper", "General waste", "Ignore", "Foreground")],
                         [24, 18, 21, 10, 2, 1])
        self.assertEqual(WASTE_PROMPT_COUNT, 73)
        self.assertIn("73 waste prompts", MODEL_NAME)
        self.assertEqual(tuple(PROMPTS)[35:40], PAPER_SHAPES)
        self.assertEqual(tuple(PROMPTS)[40:], tuple(RECYCLABLE_ADDITIONS))
        self.assertEqual(PAPER_SHAPE_IDS, tuple(range(35, 40)))
        self.assertEqual(ESTABLISHED_IDS, tuple(range(35)) + tuple(range(40, 64)))
        self.assertEqual(MATERIAL_IDS, tuple(range(64, 76)))
        self.assertEqual(ORDINARY_IDS, tuple(range(35)) + tuple(range(40, 76)))
        self.assertEqual(list(RECYCLABLE_ADDITIONS.values()), ["Paper"] * 8 + ["Metal"] * 8 + ["Plastic"] * 16 + ["Metal"] * 4)

    def test_all_checkpoint_indices_keep_native_scores_and_masks(self):
        predictor = PaperShapePredictor.__new__(PaperShapePredictor)
        predictor.model = SimpleNamespace(end2end=False)
        predictor.args = SimpleNamespace(conf=0.1, iou=0.5, agnostic_nms=True, max_det=100)
        predictor.construct_results = lambda detections, *args: detections
        count = len(PROMPTS)
        raw = torch.zeros(2, 4 + count + 2, count)
        for batch in range(2):
            for label in range(count):
                anchor = label if batch == 0 else count - label - 1
                raw[batch, :4, anchor] = torch.tensor([20 + 10 * anchor, 50, 5, 5])
                raw[batch, 4 + label, anchor] = 0.6 + 0.001 * label
                raw[batch, -2:, anchor] = torch.tensor([anchor, batch])
        proto = torch.zeros(2, 2, 8, 8)
        results = predictor.postprocess((raw, proto), None, [np.zeros((100, 700, 3))] * 2)
        for batch, rows in enumerate(results):
            self.assertEqual({int(row[5]) for row in rows}, set(range(count)))
            for row in rows:
                label = int(row[5])
                anchor = label if batch == 0 else count - label - 1
                self.assertEqual(row[4].item(), raw[batch, 4 + label, anchor].item())
                torch.testing.assert_close(row[6:], raw[batch, -2:, anchor])

    def test_all_new_recyclables_route_with_ordinary_native_thresholds(self):
        for phrase, category in RECYCLABLE_ADDITIONS.items():
            with self.subTest(phrase=phrase):
                observations = [Hit(phrase, 0.40, PKG)]
                items, status = route_views(observations, [], category_thresholds())
                self.assertEqual(status, "single")
                self.assertEqual((items[0]["matched_prompt"], items[0]["category"], items[0]["confidence"]),
                                 (phrase, category, 0.40))
                blocked, _ = route_views(observations, [], category_thresholds(category_confidence={category: 0.80}))
                self.assertEqual((blocked[0]["category"], blocked[0]["model_category"], blocked[0]["routing_reason"]),
                                 ("General waste", category, "below_threshold"))

    def test_new_package_forms_can_own_a_printed_food_detail(self):
        for phrase in ("cardboard egg carton", "unopened metal fruit can", "lidded plastic food tub"):
            with self.subTest(phrase=phrase):
                hits = [Hit(phrase, 0.69, PKG), Hit("whole pear", 0.93, GRAPHIC)]
                items, status = route_views(hits, [], category_thresholds())
                self.assertEqual(status, "single")
                self.assertEqual(items[0]["matched_prompt"], phrase)
        for phrase in ("lined notebook page", "plastic bottle cap"):
            hits = [Hit(phrase, 0.69, PKG), Hit("whole pear", 0.93, GRAPHIC)]
            items, status = route_views(hits, [], category_thresholds())
            self.assertEqual(status, "multiple")
            self.assertEqual({item["matched_prompt"] for item in items}, {phrase, "whole pear"})

    def test_paper_conditions_and_hygiene_prompts_keep_their_own_routes(self):
        paper = ("crushed paper", "crumpled paper ball", "creased sheet of paper",
                 "torn piece of paper", "folded sheet of paper")
        for category, phrases in (("Paper", paper), ("General waste", ("used tissue", "greasy paper napkin"))):
            for phrase in phrases:
                with self.subTest(phrase=phrase):
                    self.assertEqual(PROMPTS[phrase], category)
                    items, status = decision(Hit(phrase, 0.71, GRAPHIC))
                    self.assertEqual(status, "single")
                    self.assertEqual((items[0]["category"], items[0]["matched_prompt"]), (category, phrase))

    def test_overlapping_paper_conditions_are_one_native_score(self):
        items, status = decision(Hit("crushed paper", 0.61, PKG), Hit("crumpled paper ball", 0.74, PKG),
                                 Hit("crumpled sheet of paper", 0.49, PKG, view=1))
        self.assertEqual(status, "single")
        self.assertEqual(len(items), 1)
        self.assertEqual((items[0]["category"], items[0]["matched_prompt"], items[0]["confidence"]),
                         ("Paper", "crumpled paper ball", 0.74))

    def test_new_paper_wins_same_item_then_slider_applies_to_paper(self):
        hits = [Hit("greasy paper napkin", 0.57, PKG), Hit("crushed paper", 0.66, PKG)]
        items, status = route_views(hits, [], category_thresholds())
        self.assertEqual(status, "single")
        self.assertEqual((items[0]["category"], items[0]["matched_prompt"], items[0]["model_confidence"]),
                         ("Paper", "crushed paper", 0.66))
        blocked, _ = route_views(hits, [], category_thresholds(category_confidence={"Paper": 1.0}))
        self.assertEqual((blocked[0]["category"], blocked[0]["model_category"], blocked[0]["routing_reason"]),
                         ("General waste", "Paper", "below_threshold"))
        self.assertNotIn("matched_prompt", blocked[0])

    def test_new_paper_cannot_displace_stronger_or_separate_items(self):
        existing = Hit("aluminum drink can", 0.85, PKG)
        result, _ = route_views([existing, Hit("crushed paper", 0.66, PKG)], [], category_thresholds())
        self.assertEqual(result[0]["matched_prompt"], "aluminum drink can")
        left = (0.02, 0.12, 0.38, 0.79)
        right = (0.55, 0.13, 0.95, 0.82)
        separate = [Hit("aluminum drink can", 0.76, left), Hit("yogurt tub", 0.72, right),
                    Hit("creased sheet of paper", 0.91, left)]
        items, status = route_views(separate, [], category_thresholds())
        self.assertEqual((status, [o["category"] for o in items]), ("multiple", ["Metal", "Plastic"]))

    def test_printed_pear_does_not_outvote_or_rescue_below_threshold_package(self):
        pear = Hit("whole pear", 0.95, GRAPHIC)
        for label, category in (("steel food can", "Metal"), ("paperboard cereal box", "Paper"), ("yogurt tub", "Plastic")):
            package = Hit(label, 0.44, PKG)
            items, status = decision(pear, package)
            self.assertEqual(status, "single")
            self.assertEqual((items[0]["category"], items[0]["matched_prompt"]), (category, label))
            fallback, status = decision(pear, package, thresholds={category: 0.75})
            self.assertEqual(status, "single")
            result = fallback[0]
            self.assertEqual((result["category"], result["model_category"], result["model_confidence"],
                              result["routing_reason"]), ("General waste", category, 0.44, "below_threshold"))
            self.assertNotIn("matched_prompt", result)
            self.assertEqual(result["confidence"], 0)

    def test_adjacent_pear_and_tin_remain_separate(self):
        items, status = decision(Hit("whole pear", 0.9, (0.04, 0.25, 0.38, 0.65)),
                                 Hit("rectangular sardine tin", 0.72, (0.43, 0.18, 0.78, 0.72)),
                                 Hit("object", 0.80, (0.03, 0.17, 0.79, 0.73)))
        self.assertEqual(status, "multiple")
        self.assertEqual([i["category"] for i in items], ["General waste", "Metal"])

    def test_separately_segmented_food_inside_open_container_is_preserved(self):
        shell = np.ones((16, 16), dtype=bool)
        shell[4:12, 4:12] = False
        fruit = ~shell
        items, status = decision(Hit("plastic takeaway box", 0.82, PKG, shell), Hit("whole pear", 0.69, GRAPHIC, fruit))
        self.assertEqual(status, "multiple")
        self.assertEqual({i["category"] for i in items}, {"General waste", "Plastic"})

    def test_distinct_soiled_or_foam_items_are_not_suppressed_as_printed_food(self):
        for phrase in ("used tissue", "greasy paper napkin", "foam takeaway box", "chip packet"):
            items, status = decision(Hit("cardboard box", 0.77, PKG), Hit(phrase, 0.79, GRAPHIC))
            self.assertEqual(status, "multiple")
            self.assertEqual({o.get("matched_prompt") for o in items}, {phrase, "cardboard box"})

    def test_duplicate_labels_merge_but_adjacent_same_material_remains_multiple(self):
        a = (0.1, 0.12, 0.39, 0.77)
        b = (0.42, 0.14, 0.77, 0.72)
        items, status = decision(Hit("crushed drink can", 0.77, a), Hit("aluminum drink can", 0.51, a),
                                 Hit("opened food can", 0.83, b))
        self.assertEqual(status, "multiple")
        self.assertEqual([i["matched_prompt"] for i in items], ["crushed drink can", "opened food can"])

    def test_repeated_nested_fragment_does_not_split_or_name_a_whole_peel(self):
        outline = np.ones((20, 20), dtype=bool)
        outline[3, 8:] = False
        fragment_a = np.zeros_like(outline)
        fragment_a[3, :10] = True
        fragment_b = np.zeros_like(outline)
        fragment_b[3, 1:11] = True
        items, status = decision(
            Hit("orange peel", 0.41, PKG, outline),
            Hit("apple core", 0.47, GRAPHIC, fragment_a, view=1),
            Hit("apple core", 0.27, GRAPHIC, fragment_b, view=2),
        )
        self.assertEqual(status, "single")
        self.assertEqual((items[0]["matched_prompt"], items[0]["confidence"]), ("orange peel", 0.41))

    def test_competing_materials_on_one_item_fall_back_before_sliders(self):
        items, status = decision(Hit("plastic takeaway box", 0.74, PKG), Hit("cardboard box", 0.72, PKG),
                                 thresholds={"Paper": 1.00})
        self.assertEqual(status, "single")
        self.assertEqual((items[0]["category"], items[0]["routing_reason"]), ("General waste", "ambiguous"))
        self.assertNotIn("matched_prompt", items[0])

    def test_real_object_generic_cue_without_material_has_no_material_confidence(self):
        items, status = decision(Hit("object", 0.74, GRAPHIC))
        self.assertEqual(status, "single")
        self.assertEqual(items[0]["category"], "General waste")
        self.assertIsNone(items[0]["model_category"])
        self.assertIsNone(items[0]["model_confidence"])
        self.assertNotIn("matched_prompt", items[0])
        self.assertEqual(decision(Hit("object", 0.20, GRAPHIC)), ([], "none"))

    def test_hand_person_and_static_empty_while_held_item_remains_visible(self):
        hand = Hit("hand", 0.90, GRAPHIC)
        person = Hit("person", 0.98, (0.02, 0.02, 0.98, 0.98))
        self.assertEqual(decision(hand, person, Hit("object", 0.60, GRAPHIC)), ([], "none"))
        self.assertEqual(decision(hand, person, Hit("object", 0.55, person.box)), ([], "none"))
        held = Hit("whole pear", 0.74, (0.51, 0.38, 0.73, 0.65))
        self.assertEqual(decision(person, hand, held)[0][0]["matched_prompt"], "whole pear")
        m = WasteDetector.__new__(WasteDetector)
        m._observe = Mock(side_effect=AssertionError("uniform frame should remain idle"))
        self.assertEqual(m.detect_scene(Image.new("RGB", (640, 480), "gray")), ([], "none"))
        self.assertEqual(decision(), ([], "none"))

    def test_native_unrounded_confidence_and_independent_request_thresholds(self):
        paper = Hit("newspaper", 0.37999, GRAPHIC)
        self.assertEqual(decision(paper)[0][0]["routing_reason"], "below_threshold")
        self.assertEqual(decision(paper, thresholds={"Paper": 0.18})[0][0]["matched_prompt"], "newspaper")
        self.assertEqual(decision(paper)[0][0]["routing_reason"], "below_threshold")

    def test_quarter_turn_boxes_round_trip(self):
        box = (0.15, 0.23, 0.65, 0.84)
        rotated = box
        for turns in range(4):
            np.testing.assert_allclose(original_box(rotated, turns), box)
            x1, y1, x2, y2 = rotated
            rotated = y1, 1 - x2, y2, 1 - x1


if __name__ == "__main__":
    unittest.main()
