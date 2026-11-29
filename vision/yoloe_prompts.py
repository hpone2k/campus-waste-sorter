"""Ordered language prompts stored in the campus YOLOE checkpoint."""
from pathlib import Path

WEIGHTS = Path(__file__).resolve().with_name("weights") / "campus-waste-yoloe-26s-v4.pt"

PROMPTS = {
    "plastic water bottle": "Plastic",
    "crushed plastic bottle": "Plastic",
    "plastic milk jug": "Plastic",
    "clear plastic drink cup": "Plastic",
    "plastic takeaway box": "Plastic",
    "plastic clamshell container": "Plastic",
    "yogurt tub": "Plastic",
    "plastic carrier bag": "Plastic",
    "aluminum drink can": "Metal",
    "crushed drink can": "Metal",
    "steel food can": "Metal",
    "opened food can": "Metal",
    "rectangular sardine tin": "Metal",
    "metal biscuit tin": "Metal",
    "sheet of paper": "Paper",
    "crumpled sheet of paper": "Paper",
    "newspaper": "Paper",
    "cardboard box": "Paper",
    "flattened cardboard box": "Paper",
    "paperboard cereal box": "Paper",
    "brown paper bag": "Paper",
    "paper envelope": "Paper",
    "banana peel": "General waste",
    "orange peel": "General waste",
    "apple core": "General waste",
    "whole pear": "General waste",
    "leftover rice": "General waste",
    "leftover noodles": "General waste",
    "used tissue": "General waste",
    "greasy paper napkin": "General waste",
    "foam takeaway box": "General waste",
    "chip packet": "General waste",
    "hand": "Ignore",
    "person": "Ignore",
    "object": "Foreground",
}

# The original checkpoint ends at “object”. Keep its class IDs stable when
# encoding new phrases and when comparing detections from the two vocabularies.
PAPER_SHAPES = (
    "crushed paper",
    "crumpled paper ball",
    "creased sheet of paper",
    "torn piece of paper",
    "folded sheet of paper",
)
PROMPTS.update(dict.fromkeys(PAPER_SHAPES, "Paper"))

# The first 40 prompts are also used by the v2 checkpoint.
RECYCLABLE_ADDITIONS = {
    "printed office paper": "Paper",
    "lined notebook page": "Paper",
    "glossy magazine": "Paper",
    "stack of paper sheets": "Paper",
    "torn corrugated cardboard": "Paper",
    "cardboard tube": "Paper",
    "cardboard egg carton": "Paper",
    "paper shopping bag with handles": "Paper",
    "aluminum soda can with pull tab": "Metal",
    "dented aluminum beverage can": "Metal",
    "tall slim energy drink can": "Metal",
    "ribbed metal soup can": "Metal",
    "short round tuna tin": "Metal",
    "empty metal food tin": "Metal",
    "round metal tea tin": "Metal",
    "unopened metal fruit can": "Metal",
    "clear PET soda bottle": "Plastic",
    "opaque plastic detergent bottle": "Plastic",
    "plastic shampoo bottle": "Plastic",
    "crushed clear plastic bottle": "Plastic",
    "clear plastic food tray": "Plastic",
    "lidded plastic food tub": "Plastic",
    "plastic bottle cap": "Plastic",
    "thin plastic wrapper": "Plastic",
}

# These labels extend v3; keep their order for shared-forward comparisons.
_MATERIAL_GROUPS = {
    "clear plastic sheet": "Plastic",
    "transparent acrylic panel": "Plastic",
    "transparent plastic screen protector": "Plastic",
    "clear acetate film": "Plastic",
    "transparent PET beverage can": "Plastic",
    "clear plastic can with aluminum lid": "Plastic",
    "cylindrical clear plastic drink container": "Plastic",
    "opaque plastic canister": "Plastic",
    "crumpled aluminum foil": "Metal",
    "aluminum foil tray": "Metal",
    "metal bottle cap": "Metal",
    "metal jar lid": "Metal",
}
MATERIAL_ADDITIONS = tuple(_MATERIAL_GROUPS)
RECYCLABLE_ADDITIONS.update(_MATERIAL_GROUPS)
PROMPTS.update(RECYCLABLE_ADDITIONS)
