"""Four-way waste routing from localized YOLO-E language prompts."""

from dataclasses import dataclass
from threading import Lock

import numpy as np
import torch
from PIL import Image

from .confidence import DEFAULT_MIN_CONFIDENCE, MATERIAL_CATEGORIES as WASTE_CATEGORIES
from .confidence import material_thresholds as category_thresholds
from .paper_predictor import FLATTENED_BOX, FLATTENED_BOX_DISCOUNT, FLATTENED_BOX_MINIMUM, PaperShapeYOLOE
from .yoloe_prompts import MATERIAL_ADDITIONS, PAPER_SHAPES, PROMPTS, RECYCLABLE_ADDITIONS, WEIGHTS


WASTE_PROMPT_COUNT = sum(group in WASTE_CATEGORIES for group in PROMPTS.values())
MODEL_NAME = f"YOLO-E 26s · {WASTE_PROMPT_COUNT} waste prompts"
MODEL_VERSION = "prompted-yoloe-26s-materials-v11-2026-11-29"
DEFAULT_LIMITS = category_thresholds()
FOOD = "General waste"
FOOD_DETAILS = {"whole pear", "banana peel", "orange peel", "apple core", "leftover rice", "leftover noodles"}
PLASTIC_CONTAINER_BODIES = {"transparent PET beverage can", "clear plastic can with aluminum lid",
                           "cylindrical clear plastic drink container", "opaque plastic canister"}
CLEAR_CONTAINER_BODIES = PLASTIC_CONTAINER_BODIES - {"opaque plastic canister"}
BOTTLES = {"plastic water bottle", "crushed plastic bottle", "clear PET soda bottle", "crushed clear plastic bottle"}
CLEAR_SHEETS = {"clear plastic sheet", "transparent acrylic panel", "transparent plastic screen protector", "clear acetate film"}
PRINTED_MEDIA = {"newspaper", "glossy magazine", "printed office paper", "lined notebook page", "paperboard cereal box"}
METAL_DETAILS = {"metal bottle cap", "metal jar lid"}
PACKAGES = {label for label, group in PROMPTS.items() if group == "Metal"
            and label not in METAL_DETAILS and label != "crumpled aluminum foil"} | PLASTIC_CONTAINER_BODIES | {
    "plastic water bottle", "crushed plastic bottle", "plastic milk jug", "clear plastic drink cup",
    "plastic takeaway box", "plastic clamshell container", "yogurt tub", "cardboard box",
    "flattened cardboard box", "paperboard cereal box", "brown paper bag", "foam takeaway box", "chip packet",
    "cardboard tube", "cardboard egg carton", "paper shopping bag with handles",
    "clear PET soda bottle", "opaque plastic detergent bottle", "plastic shampoo bottle",
    "crushed clear plastic bottle", "clear plastic food tray", "lidded plastic food tub", "thin plastic wrapper",
}


@dataclass(eq=False)
class Observation:
    label: str
    score: float
    box: tuple
    mask: np.ndarray | None = None
    view: int = 0

    @property
    def group(self):
        return PROMPTS[self.label]

    @property
    def ranking_score(self):
        return self.score - FLATTENED_BOX_DISCOUNT if self.label == FLATTENED_BOX else self.score

    @property
    def area(self):
        x1, y1, x2, y2 = self.box
        return (x2 - x1) * (y2 - y1)


def overlap(a, b):
    x1, y1, x2, y2 = a.box
    u1, v1, u2, v2 = b.box
    return max(0, min(x2, u2) - max(x1, u1)) * max(0, min(y2, v2) - max(y1, v1))


def mask_coverage(a, b):
    if a.mask is None or b.mask is None:
        return None
    return np.count_nonzero(a.mask & b.mask) / max(1, np.count_nonzero(a.mask))


def same_item(a, b):
    common = overlap(a, b)
    iou = common / max(1e-9, a.area + b.area - common)
    if iou < 0.36:
        return False
    small, large = (a, b) if a.area <= b.area else (b, a)
    coverage = mask_coverage(small, large)
    if coverage is not None and coverage < 0.23:
        return False
    return iou >= 0.65 or (coverage is not None and coverage >= 0.67 and iou >= 0.45)


def contains(outer, detail):
    return overlap(outer, detail) / max(1e-9, detail.area) >= 0.91


def printed_detail(detail, package):
    if detail.label not in FOOD_DETAILS or package.label not in PACKAGES or package.ranking_score < 0.18:
        return False
    if detail.area >= package.area * 0.65 or not contains(package, detail):
        return False
    coverage = mask_coverage(detail, package)
    # A separate food mask inside an open container can be actual food.
    return coverage is None or coverage >= 0.52


def is_human_region(item, ignored):
    if ignored.score < 0.20 or not overlap(item, ignored):
        return False
    coverage = mask_coverage(item, ignored)
    if item.group == "Foreground" and coverage is not None and coverage >= 0.72 and contains(ignored, item):
        return True
    return same_item(item, ignored) and ignored.score >= item.ranking_score * 0.86


def bounded_object(item):
    return 0.003 <= item.area <= 0.85 and (item.mask is None or np.count_nonzero(item.mask) >= 5)


def is_container_end(body, end):
    """A narrow rim crosses an end of the container, including sideways containers."""
    x1, y1, x2, y2 = body
    u1, v1, u2, v2 = end
    width, height = x2 - x1, y2 - y1
    end_width, end_height = u2 - u1, v2 - v1
    area = end_width * end_height
    common = max(0, min(x2, u2) - max(x1, u1)) * max(0, min(y2, v2) - max(y1, v1))
    if area <= 0 or area > 0.32 * width * height or common < 0.91 * area:
        return False
    return ((end_width >= 0.48 * width and end_height <= 0.33 * height
             and min(abs(v1 - y1), abs(y2 - v2)) <= 0.15 * height)
            or (end_height >= 0.48 * height and end_width <= 0.33 * width
                and min(abs(u1 - x1), abs(x2 - u2)) <= 0.15 * width))


def localized_object(item):
    return item.score >= 0.42 and bounded_object(item)


def cluster_matches(materials):
    # Keep a fixed representative to avoid linking two adjacent objects through
    # a third, loose proposal. A small nested alias needs shared mask evidence.
    groups = []
    for observation in sorted(materials, key=lambda o: (-o.area, -o.ranking_score, o.label)):
        match = None
        for group in groups:
            anchor = group[0]
            if same_item(anchor, observation):
                match = group
                break
            if anchor.group == observation.group and contains(anchor, observation):
                coverage = mask_coverage(observation, anchor)
                repeated_detail = any(
                    o.label == observation.label and overlap(o, observation) >= 0.83 * max(o.area, observation.area)
                    and same_item(o, observation) for o in group
                )
                if (coverage is not None and coverage >= 0.72) or repeated_detail:
                    match = group
                    break
        if match is None:
            groups.append([observation])
        else:
            match.append(observation)
    return groups


def routing(matches, limits):
    best = {}
    extents = {}
    for obs in matches:
        extents[obs.group] = max(obs.area, extents.get(obs.group, 0))
    for obs in matches:
        # An alias on the cap, edge or tip cannot describe the whole item more
        # reliably than a prompt which actually covers its outer extent.
        if obs.area < 0.45 * extents[obs.group]:
            continue
        per_view = best.setdefault(obs.group, {})
        if obs.view not in per_view or obs.ranking_score > per_view[obs.view].ranking_score:
            per_view[obs.view] = obs
    def strength(category):
        # Several views can break a close tie. The score shown to the operator
        # is always the winning prompt's native YOLO-E confidence.
        evidence = best[category].values()
        peak = max(o.ranking_score for o in evidence)
        return peak + 0.025 * min(3, sum(o.ranking_score >= 0.18 for o in evidence) - 1)

    ranking = sorted(best, key=strength, reverse=True)
    raw = ranking[0]
    winner = max(best[raw].values(), key=lambda o: o.ranking_score)
    score = winner.score
    reason = "classified"
    prompt_limited = False
    if len(ranking) > 1 and strength(raw) - strength(ranking[1]) < 0.055:
        reason = "ambiguous"
    elif score < limits[raw]:
        reason = "below_threshold"
    elif winner.label == FLATTENED_BOX and score < FLATTENED_BOX_MINIMUM:
        reason = "ambiguous"
        prompt_limited = True
    category = raw if reason == "classified" else FOOD
    target_score = score if category == raw else max((o.score for o in best.get(category, {}).values()), default=0.0)
    # Prefer the observed whole object when one mask group also contains a
    # high-scoring small region (for instance, the end or cap of a container).
    outline = max((o for o in matches if o.group == raw), key=lambda o: o.area)
    item = dict(label=category, category=category, confidence=target_score,
                model_category=raw, model_confidence=score, routing_reason=reason,
                box=[round(value, 5) for value in outline.box])
    if reason == "classified":
        item["matched_prompt"] = winner.label
    if prompt_limited:
        item.update(candidate_prompt=FLATTENED_BOX, prompt_min_confidence=FLATTENED_BOX_MINIMUM)
    return item


def supported_objects(groups):
    """A secondary detection needs its own outline and a strong or repeated observation."""
    if len(groups) < 2:
        return groups
    # Per-view repetitions support a location; near-identical synonyms in a single
    # view cannot turn one weak proposal into a confirmed independent object.
    def strength(group):
        peak = max(o.ranking_score for o in group)
        views = {o.view for o in group if o.ranking_score >= 0.22}
        return peak, len(views)

    evidence = [strength(group) for group in groups]
    strongest = max(range(len(groups)), key=lambda i: evidence[i][0] + 0.025 * min(3, evidence[i][1]))
    kept = []
    for i, group in enumerate(groups):
        peak, support = evidence[i]
        if i != strongest and peak < 0.46 and not (support >= 2 and peak >= 0.27):
            continue
        inner = group[0]
        # Packaging details, can rims and printed graphics can form extra local
        # masks. Compare them with true outer-mask observations, without suppressing
        # an actual item inside a container hole or beside the outer item.
        fragment = False
        for j, outer_group in enumerate(groups):
            outer = outer_group[0]
            if i == j or outer.area <= inner.area * 1.48 or not contains(outer, inner):
                continue
            outer_peak, outer_support = evidence[j]
            if outer_peak < 0.32 or (outer_peak < 0.50 and outer_support < 2):
                continue
            if outer.area > 0.93 and outer_peak < 0.50:
                continue
            for shell in outer_group:
                if shell.area < 0.70 * outer.area:
                    continue
                covered = mask_coverage(inner, shell)
                if covered is not None and covered >= 0.68:
                    fragment = True
                    break
            if fragment:
                break
        if not fragment:
            kept.append(group)
    return kept


def resolve(observations, limits):
    ignored = [o for o in observations if o.group == "Ignore"]
    visible = [o for o in observations if o.group != "Ignore" and not any(is_human_region(o, h) for h in ignored)]
    foreground = [o for o in visible if o.group == "Foreground" and localized_object(o)]
    matches = [o for o in visible if o.group in WASTE_CATEGORIES and
               (o.ranking_score >= 0.18 or any(same_item(o, f) for f in foreground))]
    # A scene-sized pane or surface offers no bounded sheet to sort.
    matches = [o for o in matches if o.label not in CLEAR_SHEETS or bounded_object(o)]
    bodies = [o for o in matches if o.label in PLASTIC_CONTAINER_BODIES
              and o.score >= DEFAULT_MIN_CONFIDENCE and bounded_object(o)]
    matches = [o for o in matches if o.group != "Metal" or not any(
        is_container_end(body.box, o.box) for body in bodies)]
    # A weak blanket mask is a frequent scene-level texture detection. It cannot
    # establish the material of a smaller, independently bounded item.
    matches = [o for o in matches if not (
        o.area > 0.93 and o.ranking_score < 0.35
        and any(s.area < 0.80 and s.ranking_score >= o.ranking_score for s in matches)
    )]
    # A newly named package covering effectively the entire image can be a
    # background surface. Give a localized, conflicting material its own match.
    bounded = [o for o in matches if o.label not in RECYCLABLE_ADDITIONS
               and o.area <= 0.80 and o.ranking_score >= 0.38]
    matches = [o for o in matches if not (
        o.label in RECYCLABLE_ADDITIONS and o.area >= 0.93
        and any(detail.group != o.group and contains(o, detail) for detail in bounded)
    )]
    packages = [o for o in matches if o.label in PACKAGES]
    matches = [o for o in matches if not any(printed_detail(o, outer) for outer in packages)]
    groups = supported_objects(cluster_matches(matches))
    items = [routing(group, limits) for group in groups]
    unknown = []
    for cue in sorted(foreground, key=lambda o: -o.score):
        if any(same_item(cue, o) or contains(cue, o) or contains(o, cue) for o in matches):
            continue
        if any(same_item(cue, earlier) for earlier in unknown):
            continue
        if items and cue.score < 0.58 and not any(
            other.view != cue.view and same_item(cue, other) for other in foreground
        ):
            continue
        unknown.append(cue)
        items.append(dict(label=FOOD, category=FOOD, confidence=0.0, model_category=None,
                          model_confidence=None, routing_reason="ambiguous",
                          box=[round(value, 5) for value in cue.box]))
    items.sort(key=lambda item: (item["box"][0], item["box"][1]))
    return items, "multiple" if len(items) > 1 else "single" if items else "none"


def original_box(box, turns):
    x1, y1, x2, y2 = box
    for _ in range(turns):
        x1, y1, x2, y2 = 1 - y2, x1, 1 - y1, x2
    return tuple(max(0.0, min(1.0, float(v))) for v in (x1, y1, x2, y2))


def needs_rotations(observations):
    return any(o.group in WASTE_CATEGORIES for o in observations) and not any(
        o.group in WASTE_CATEGORIES and o.ranking_score >= 0.78 for o in observations
    )


def same_region(left, right):
    x1, y1, x2, y2 = left
    u1, v1, u2, v2 = right
    intersection = max(0, min(x2, u2) - max(x1, u1)) * max(0, min(y2, v2) - max(y1, v1))
    area_left = (x2 - x1) * (y2 - y1)
    area_right = (u2 - u1) * (v2 - v1)
    smaller, larger = sorted((area_left, area_right))
    return intersection >= 0.43 * (area_left + area_right - intersection) or (
        intersection >= 0.86 * smaller and smaller >= 0.28 * larger
    )


def prefer_paper_shape(previous, expanded):
    old_items, old_status = previous
    new_items, new_status = expanded
    if new_status != "single" or new_items[0].get("matched_prompt") not in PAPER_SHAPES:
        return False
    paper = new_items[0]
    if paper["model_confidence"] < 0.50:
        return False
    if old_status == "none":
        return True
    if old_status != "single":
        return False
    original = old_items[0]
    incumbent = original.get("matched_prompt") or original.get("candidate_prompt")
    if original["category"] == "Paper" and incumbent != FLATTENED_BOX:
        return False
    incumbent_score = original["model_confidence"] or 0
    if incumbent == FLATTENED_BOX:
        incumbent_score -= FLATTENED_BOX_DISCOUNT
    return same_region(paper["box"], original["box"]) and (
        paper["model_confidence"] >= incumbent_score + 0.06
    )


def route_views(primary, rotations, limits):
    original_primary = [o for o in primary if o.label not in PAPER_SHAPES]
    original = original_primary
    if needs_rotations(original_primary):
        original = original_primary + [o for o in rotations if o.label not in PAPER_SHAPES]
    expanded = primary + rotations if needs_rotations(primary) else primary
    if not any(o.label in PAPER_SHAPES and o.score >= 0.50 for o in expanded):
        return resolve(original, limits)

    # Choose the evidence at fixed thresholds. The user's settings then apply
    # to that choice, so a higher Paper slider cannot restore an unrelated item.
    selected = original
    default_result = resolve(original, DEFAULT_LIMITS)
    old_items, old_status = default_result
    if old_status == "none" or (old_status == "single" and (
        old_items[0]["category"] != "Paper" or old_items[0].get("matched_prompt") == FLATTENED_BOX
    )):
        candidate = resolve(expanded, DEFAULT_LIMITS)
        if prefer_paper_shape(default_result, candidate):
            selected = expanded
            default_result = candidate
    return default_result if limits == DEFAULT_LIMITS else resolve(selected, limits)


def clearly_separate(left, right):
    x1, y1, x2, y2 = left
    u1, v1, u2, v2 = right
    intersection = max(0, min(x2, u2) - max(x1, u1)) * max(0, min(y2, v2) - max(y1, v1))
    smaller = min((x2 - x1) * (y2 - y1), (u2 - u1) * (v2 - v1))
    return intersection <= 0.18 * smaller


def choose_recyclables(previous, expanded, corroborated_materials=()):
    """Return (keep previous items, expanded item indices) using native model evidence."""
    old, old_status = previous
    new, new_status = expanded
    if old_status == "multiple":
        if new_status == "single" and new[0].get("matched_prompt") in PLASTIC_CONTAINER_BODIES:
            body = new[0]["box"]
            rims = [o for o in old if o["model_category"] == "Metal" and is_container_end(body, o["box"])]
            if rims and all(o in rims or o["model_category"] == "Plastic" and same_region(body, o["box"]) for o in old):
                return False, [0]
        return True, []
    if new_status == "multiple" and old_status == "none" and all(
        item.get("matched_prompt") in MATERIAL_ADDITIONS and (item["model_confidence"] >= 0.50 or i in corroborated_materials)
        for i, item in enumerate(new)
    ):
        return False, list(range(len(new)))

    if new_status == "single" and new[0].get("matched_prompt") in RECYCLABLE_ADDITIONS:
        candidate = new[0]
        score = candidate["model_confidence"]
        if old_status == "none":
            return (False, [0]) if score >= 0.50 or 0 in corroborated_materials else (True, [])
        original = old[0]
        colocated = same_region(original["box"], candidate["box"])
        if (original["model_category"] == "Metal" and candidate["matched_prompt"] in PLASTIC_CONTAINER_BODIES
                and is_container_end(candidate["box"], original["box"])):
            return False, [0]
        if original["routing_reason"] != "classified":
            corroborated = colocated and original["model_category"] == candidate["category"]
            if corroborated or score >= 0.50 or 0 in corroborated_materials:
                return False, [0]
        elif original["category"] == candidate["category"]:
            return False, [0]
        elif original["category"] != FOOD and colocated and score >= max(0.50, original["model_confidence"] + 0.08):
            return False, [0]

    if new_status == "multiple" and old_status == "single" and old[0]["routing_reason"] == "classified":
        original = old[0]
        retained = any(item["routing_reason"] == "classified" and item["category"] == original["category"]
                       and same_region(original["box"], item["box"]) for item in new)
        if retained:
            extras = [i for i, item in enumerate(new) if item.get("matched_prompt") in RECYCLABLE_ADDITIONS
                      and item["model_confidence"] >= 0.50 and clearly_separate(item["box"], original["box"])]
            return True, extras
    return True, []


def choose_material_routes(previous, expanded, limits):
    """Elect objects before applying request thresholds to their selected evidence."""
    if not any(o.label in RECYCLABLE_ADDITIONS for view in expanded for o in view):
        return route_views(*previous, limits)
    old_result = route_views(*previous, DEFAULT_LIMITS)
    material_views = expanded[0] + expanded[1] if needs_rotations(expanded[0]) else expanded[0]
    if any(o.label in CLEAR_SHEETS for o in material_views):
        # Two distinct printed-page observations of the same region provide
        # an alternative explanation to a flat transparent-sheet hypothesis.
        print_cues = [o for o in material_views if o.label in PRINTED_MEDIA and o.score >= 0.18]
        printed = [o for o in print_cues if o.score >= DEFAULT_MIN_CONFIDENCE and any(
            other.label != o.label and same_region(o.box, other.box) for other in print_cues)]
        if printed:
            expanded = tuple([o for o in view if o.label not in CLEAR_SHEETS or not any(
                same_region(o.box, page.box) for page in printed)] for view in expanded)
    new_result = route_views(*expanded, DEFAULT_LIMITS)
    # A lowered category limit can reveal two agreeing weak observations. Only
    # reconsider that class on the same object; unrelated slider changes cannot
    # replace a winner.
    if old_result[1] == new_result[1] == "single":
        old, new = old_result[0][0], new_result[0][0]
        category = new["model_category"]
        if (old["routing_reason"] != "classified" and new["routing_reason"] == "below_threshold"
                and old["model_category"] == category and same_region(old["box"], new["box"])
                and limits[category] <= new["model_confidence"] < DEFAULT_LIMITS[category]):
            lowered = route_views(*expanded, limits)
            if lowered[0][0].get("matched_prompt") in RECYCLABLE_ADDITIONS:
                new_result = lowered
    corroborated = set()
    for i, item in enumerate(new_result[0]):
        phrase = item.get("matched_prompt")
        if phrase not in MATERIAL_ADDITIONS:
            continue
        family = {phrase}
        if phrase in CLEAR_SHEETS:
            family = CLEAR_SHEETS
        elif phrase in PLASTIC_CONTAINER_BODIES:
            family = PLASTIC_CONTAINER_BODIES
        angles = {o.view for o in material_views if o.label in family and o.score >= 0.18 and bounded_object(o)
                  and same_region(o.box, item["box"])}
        if len(angles) >= 2:
            corroborated.add(i)
    keep_old, indices = choose_recyclables(old_result, new_result, corroborated)
    if limits != DEFAULT_LIMITS:
        if keep_old:
            old_result = route_views(*previous, limits)
        if indices:
            new_result = route_views(*expanded, limits)
    if not indices:
        return old_result
    items = list(old_result[0]) if keep_old else []
    items.extend(new_result[0][i] for i in indices)
    items.sort(key=lambda item: (item["box"][0], item["box"][1]))
    return items, "multiple" if len(items) > 1 else "single"


def route_materials(previous, expanded, limits):
    chosen = choose_material_routes(previous, expanded, limits)
    if chosen[1] != "none":
        return chosen

    # Material approval can reject a weak new phrase even when the model
    # localized its object. Keep that region without claiming a material ID.
    views = [primary + rotations if needs_rotations(primary) else primary for primary, rotations in (expanded, previous)]
    ignored = [o for observations in views for o in observations if o.group == "Ignore"]
    for observations in views:
        witnesses = [o for o in observations
                     if (o.group == "Foreground" and localized_object(o)
                         or o.group in WASTE_CATEGORIES and o.ranking_score >= DEFAULT_MIN_CONFIDENCE and bounded_object(o))
                     and not any(is_human_region(o, human) for human in ignored)]
        if not witnesses:
            continue
        items, _ = resolve(observations, limits)
        fallback = []
        for item in items:
            x1, y1, x2, y2 = item["box"]
            if not 0.003 <= (x2 - x1) * (y2 - y1) <= 0.85:
                continue
            if not any((o.group == "Foreground" or o.group == item["model_category"])
                       and same_region(o.box, item["box"]) for o in witnesses):
                continue
            item.pop("matched_prompt", None)
            item["confidence"] = item["confidence"] if item["category"] == FOOD else 0.0
            item["category"] = item["label"] = FOOD
            if item["routing_reason"] == "classified":
                item["routing_reason"] = "ambiguous"
            fallback.append(item)
        if fallback:
            return fallback, "single" if len(fallback) == 1 else "multiple"
    return chosen


def established_observations(observations):
    return [o for o in observations if o.label not in MATERIAL_ADDITIONS]


def _route_material_evidence(previous, expanded, limits):
    if not any(o.label in MATERIAL_ADDITIONS for view in expanded for o in view):
        return route_materials(previous, expanded, limits)

    # Both sets retain the native boxes from the same forward pass. Decide
    # between their interpretations before applying the operator's sliders.
    established = tuple(established_observations(view) for view in expanded)
    incumbent = route_materials(previous, established, DEFAULT_LIMITS)
    current = route_materials(previous, expanded, DEFAULT_LIMITS)
    old_items, old_status = incumbent
    additions = [(i, item) for i, item in enumerate(current[0]) if item.get("matched_prompt") in MATERIAL_ADDITIONS]
    conflicting_sheet = any(item["matched_prompt"] in CLEAR_SHEETS and any(
        old["routing_reason"] == "classified" and old["category"] != "Plastic" and same_region(old["box"], item["box"])
        for old in old_items) for _, item in additions)

    if old_status == "none" or (additions and not conflicting_sheet):
        return current if limits == DEFAULT_LIMITS else route_materials(previous, expanded, limits)
    if limits != DEFAULT_LIMITS:
        incumbent = route_materials(previous, established, limits)
    if conflicting_sheet:
        # A competing film label cannot erase a separate item in the same scene.
        separate = [i for i, item in additions if all(clearly_separate(item["box"], old["box"]) for old in old_items)]
        if separate:
            if limits != DEFAULT_LIMITS:
                current = route_materials(previous, expanded, limits)
            items = incumbent[0] + [current[0][i] for i in separate]
            return sorted(items, key=lambda item: (item["box"][0], item["box"][1])), "multiple"
    return incumbent


def capped_bottle(bottles, observations, incumbent):
    """Corroborate a whole bottle from its body and a separately localized cap."""
    items, status = incumbent
    if status != "single" or items[0]["category"] != "Metal" or items[0]["routing_reason"] != "classified":
        return None
    metal = items[0]
    bodies = [o for o in observations if o.label in CLEAR_CONTAINER_BODIES and
              o.score >= max(0.50, metal["model_confidence"])]
    caps = [o for o in observations if o.label == "plastic bottle cap" and o.score >= 0.50]
    metal_caps = [o for o in observations if o.label == "metal bottle cap"]
    for bottle in sorted(bottles, key=lambda o: -o.score):
        if not same_region(bottle.box, metal["box"]):
            continue
        for body in bodies:
            if body.view == bottle.view or not same_region(body.box, bottle.box):
                continue
            for cap in caps:
                if cap.view != body.view or cap.area > 0.30 * body.area or not contains(body, cap):
                    continue
                if not any(o.view == cap.view and o.score >= cap.score and same_region(o.box, cap.box)
                           for o in metal_caps):
                    return bottle
    return None


def route_vocabularies(previous, expanded, limits):
    observations = expanded[0] + expanded[1]
    bottles = [o for o in observations if o.label in BOTTLES and o.score >= DEFAULT_MIN_CONFIDENCE
               and bounded_object(o)]
    if not bottles or not any(o.label == "plastic bottle cap" and o.score >= 0.50 for o in observations):
        return _route_material_evidence(previous, expanded, limits)
    incumbent = _route_material_evidence(previous, expanded, DEFAULT_LIMITS)
    bottle = capped_bottle(bottles, observations, incumbent)
    if bottle is not None:
        # Report the native whole-bottle score; the stronger cap never sets it.
        return [routing([bottle], limits)], "single"
    return incumbent if limits == DEFAULT_LIMITS else _route_material_evidence(previous, expanded, limits)


def rotation_batch_needed(observations):
    return needs_rotations(observations) or needs_rotations([o for o in observations if o.label not in PAPER_SHAPES])


class WasteDetector:
    def __init__(self, device=None, weights=WEIGHTS):
        self.device = device or ("cuda:0" if torch.cuda.is_available() else "cpu")
        self.model = PaperShapeYOLOE(str(weights))
        if [self.model.names[i] for i in range(len(self.model.names))] != list(PROMPTS):
            raise ValueError("The YOLO-E checkpoint and ordered campus waste prompts do not match.")
        self.lock = Lock()

    def _observe(self, image, turns):
        views = [image if t == 0 else image.transpose((
            Image.Transpose.ROTATE_90, Image.Transpose.ROTATE_180, Image.Transpose.ROTATE_270
        )[t - 1]) for t in turns]
        previous, expanded = self.model.predict_vocabularies(
            views, imgsz=640, conf=0.10, iou=0.65, rect=False, device=self.device, max_det=48, verbose=False, save=False
        )
        old_hits, new_hits = [], []
        for old, new, turns_back in zip(previous, expanded, turns):
            hits = self._observations(old, turns_back)
            old_hits.extend(hits)
            new_hits.extend(hits if old is new else self._observations(new, turns_back))
        return old_hits, new_hits

    @staticmethod
    def _observations(result, turns):
        boxes = result.boxes
        masks = None
        if result.masks is not None:
            masks = torch.nn.functional.interpolate(result.masks.data[:, None].float(), (80, 80),
                                                    mode="nearest")[:, 0].bool().cpu().numpy()
        observations = []
        for i, (label_id, score, xyxy) in enumerate(zip(boxes.cls.tolist(), boxes.conf.tolist(), boxes.xyxyn.tolist())):
            box = original_box(xyxy, turns)
            if box[2] <= box[0] or box[3] <= box[1]:
                continue
            mask = np.rot90(masks[i], -turns) if masks is not None else None
            observations.append(Observation(result.names[int(label_id)], score, box, mask, turns))
        return observations

    def detect_scene(self, image, min_confidence=DEFAULT_MIN_CONFIDENCE, category_confidence=None):
        limits = category_thresholds(min_confidence, category_confidence)
        rgb = image.convert("RGB")
        if np.asarray(rgb.resize((32, 32))).std(axis=(0, 1)).max() < 2:
            return [], "none"
        with self.lock:
            old, new = self._observe(rgb, [0])
            old_rotations, new_rotations = [], []
            if any(rotation_batch_needed(view) for view in (old, new, established_observations(new))):
                old_rotations, new_rotations = self._observe(rgb, [1, 2, 3])
        return route_vocabularies((old, old_rotations), (new, new_rotations), limits)

    def detect(self, image, min_confidence=DEFAULT_MIN_CONFIDENCE, category_confidence=None):
        return self.detect_scene(image, min_confidence, category_confidence)[0]
