"""Offline SigLIP 2 scene and region recognition for the four physical waste routes."""

from pathlib import Path

import cv2
import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image
from transformers import SiglipVisionConfig, SiglipVisionModel

WEIGHTS = Path(__file__).with_name("weights")
BACKBONE = WEIGHTS / "siglip2-b16-vision.safetensors"
HEAD = WEIGHTS / "waste-semantic-head.pt"
CATEGORIES = ("Plastic", "Paper", "Can", "General waste", "Other")


def pixels(images):
    arrays = [
        np.asarray(im.convert("RGB").resize((224, 224), Image.Resampling.BILINEAR))
        for im in images
    ]
    return torch.from_numpy(np.stack(arrays)).permute(0, 3, 1, 2)


def text_scores(features, texts, counts, scale):
    """Top two visual descriptions per category reduce single-word coincidences."""
    similarities = (features @ texts.T) * scale
    return torch.stack(
        [
            group.topk(2, dim=-1).values.mean(dim=-1)
            for group in similarities.split(counts, dim=-1)
        ],
        dim=-1,
    )


class SemanticEncoder:
    def __init__(self, device):
        from safetensors.torch import load_file

        self.device = torch.device(device)
        self.dtype = torch.float16 if self.device.type == "cuda" else torch.float32
        self.network = SiglipVisionModel(SiglipVisionConfig()).eval()
        self.network.load_state_dict(load_file(str(BACKBONE)))
        self.network.to(self.device, dtype=self.dtype)

    @torch.inference_mode()
    def embed(self, images, localize=False):
        x = pixels(images).to(self.device, dtype=self.dtype).div_(127.5).sub_(1)
        output = self.network(x)
        image = F.normalize(output.pooler_output.float(), dim=-1)
        if not localize:
            return image
        # Apply the learned attention-pool value/output projections and residual
        # MLP independently to each spatial token. This preserves the patch grid
        # and gives one coarse text-aligned relevance score per patch.
        head = self.network.vision_model.head
        hidden = output.last_hidden_state
        length = hidden.shape[-1]
        values = F.linear(
            hidden,
            head.attention.in_proj_weight[-length:],
            head.attention.in_proj_bias[-length:],
        )
        values = head.attention.out_proj(values)
        projected = values + head.mlp(head.layernorm(values))
        return image, F.normalize(projected.float(), dim=-1)


def region_box(heat):
    """Bounding extent of a connected activation region in original-image coordinates."""
    heat = cv2.GaussianBlur(np.asarray(heat, dtype=np.float32), (3, 3), 0.65)
    low, high = np.percentile(heat, (12, 96))
    if high - low < 0.25:
        return None
    mask = np.asarray(heat >= low + 0.44 * (high - low), np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    if count < 2:
        return None
    x, y, w, h, area = max(stats[1:], key=lambda row: row[4])
    if area < 4:
        return None
    size = heat.shape[0]
    return [
        max(0.0, (x - 0.45) / size),
        max(0.0, (y - 0.45) / size),
        min(1.0, (x + w + 0.45) / size),
        min(1.0, (y + h + 0.45) / size),
    ]


class SemanticClassifier(SemanticEncoder):
    def __init__(self, device):
        super().__init__(device)
        head = torch.load(HEAD, map_location=self.device, weights_only=True)
        self.texts = head["texts"].float()
        self.counts = head["counts"]
        self.text_scale = head["text_scale"]
        self.delta = head["delta"].float()
        self.bias = head["bias"].float()
        self.temperature = head["temperature"]
        self.limit = head["residual_limit"]
        self.abstain_margin = head["margin"]

    def logits(self, features):
        base = text_scores(features, self.texts, self.counts, self.text_scale)
        adjustment = (features @ self.delta.T + self.bias).clamp(
            -self.limit, self.limit
        )
        return (base + adjustment) / self.temperature

    @torch.inference_mode()
    def predict(self, images, localize=False):
        # Compare every right-angle orientation of the full camera frame. The
        # unordered highest-two class logits give the same answer after a
        # quarter turn, including when text can be read in only one orientation.
        # Crops reuse the same rule, in bounded batches when the scene is busy.
        if len(images) > 3:
            return [
                item
                for start in range(0, len(images), 3)
                for item in self.predict(images[start : start + 3], localize)
            ]
        turns = (
            None,
            Image.Transpose.ROTATE_90,
            Image.Transpose.ROTATE_180,
            Image.Transpose.ROTATE_270,
        )
        views = [
            im if turn is None else im.transpose(turn)
            for im in images
            for turn in turns
        ]
        if localize:
            features, patch_features = self.embed(views, localize=True)
        else:
            features = self.embed(views)
        orbit = self.logits(features).reshape(len(images), 4, len(CATEGORIES))
        probs = orbit.topk(2, dim=1).values.mean(dim=1).softmax(dim=-1)
        best = probs.topk(2, dim=-1)
        patch_scores = (
            text_scores(patch_features, self.texts, self.counts, self.text_scale)
            if localize
            else None
        )
        predictions = []
        for i, (indices, values) in enumerate(
            zip(best.indices.tolist(), best.values.tolist())
        ):
            winner = indices[0]
            margin = values[0] - values[1]
            box = None
            if localize and winner != 4:
                scores = patch_scores[4 * i : 4 * i + 4]
                other = torch.cat(
                    (scores[..., :winner], scores[..., winner + 1 :]), dim=-1
                ).amax(dim=-1)
                grids = (scores[..., winner] - other).reshape(4, 14, 14)
                heat = (
                    torch.stack(
                        [
                            torch.rot90(grid, -turn, (0, 1))
                            for turn, grid in enumerate(grids)
                        ]
                    )
                    .mean(0)
                    .cpu()
                    .numpy()
                )
                box = region_box(heat)
            predictions.append(
                (CATEGORIES[winner], float(values[0]), float(margin), box)
            )
        return predictions
