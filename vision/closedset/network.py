"""Supervised four-material classifier and independent object-presence classifier."""

from pathlib import Path

import numpy as np
import torch
from PIL import Image
from torch import nn
from torchvision.models import (
    EfficientNet_V2_S_Weights,
    ResNet18_Weights,
    efficientnet_v2_s,
    resnet18,
)

CATEGORIES = ("Paper", "Can", "Plastic", "General waste")
IMAGE_SIZE = 224
WEIGHTS = Path(__file__).with_name("weights")
CLASSIFIER = WEIGHTS / "efficientnet-v2s-waste.pt"
VERIFIER = WEIGHTS / "resnet18-waste.pt"
DETECTOR = WEIGHTS / "yolo11s-waste.pt"
MODEL_NAME = "Closed-set EfficientNet V2-S + YOLO11s"


class WasteNet(nn.Module):
    def __init__(self, pretrained=False, architecture="efficientnet_v2_s"):
        super().__init__()
        if architecture == "resnet18":
            backbone = resnet18(
                weights=ResNet18_Weights.DEFAULT if pretrained else None
            )
            self.features = nn.Sequential(*list(backbone.children())[:-2])
            channels = 512
        elif architecture == "efficientnet_v2_s":
            backbone = efficientnet_v2_s(
                weights=EfficientNet_V2_S_Weights.DEFAULT if pretrained else None
            )
            self.features = backbone.features
            channels = 1280
        else:
            raise ValueError("Unknown supervised CNN architecture")
        self.material = nn.Linear(channels, len(CATEGORIES))
        self.presence = nn.Linear(channels, 1)
        self.dropout = nn.Dropout(0.16)

    def forward(self, x, spatial=False):
        features = self.features(x)
        pooled = self.dropout(features.mean(dim=(-2, -1)))
        logits = self.material(pooled)
        present = self.presence(pooled).squeeze(-1)
        if spatial:
            return logits, present, features
        return logits, present


def image_tensor(image):
    array = np.array(
        image.convert("RGB").resize(
            (IMAGE_SIZE, IMAGE_SIZE), Image.Resampling.BILINEAR
        ),
        copy=True,
    )
    return torch.from_numpy(array).permute(2, 0, 1)


def aspect_view(image, fill=(200, 200, 200), fraction=0.90):
    """Preserve object proportions in a fixed camera crop."""
    im = image.convert("RGB").copy()
    side = max(1, round(IMAGE_SIZE * fraction))
    scale = side / max(im.size)
    im = im.resize(
        (max(1, round(im.width * scale)), max(1, round(im.height * scale))),
        Image.Resampling.BILINEAR,
    )
    canvas = Image.new("RGB", (IMAGE_SIZE, IMAGE_SIZE), fill)
    canvas.paste(im, ((IMAGE_SIZE - im.width) // 2, (IMAGE_SIZE - im.height) // 2))
    return canvas


def normalize(batch):
    x = batch.float().div_(255.0)
    mean = x.new_tensor((0.485, 0.456, 0.406))[None, :, None, None]
    std = x.new_tensor((0.229, 0.224, 0.225))[None, :, None, None]
    return x.sub_(mean).div_(std)


def crop_box(image, box, margin=0.10):
    w, h = image.size
    x1, y1, x2, y2 = box
    dx = (x2 - x1) * margin
    dy = (y2 - y1) * margin
    return image.crop(
        (
            max(0, int((x1 - dx) * w)),
            max(0, int((y1 - dy) * h)),
            min(w, max(1, round((x2 + dx) * w))),
            min(h, max(1, round((y2 + dy) * h))),
        )
    )


class FourClassClassifier:
    def __init__(self, device, weights=CLASSIFIER):
        self.device = torch.device(device)
        ckpt = torch.load(weights, map_location="cpu", weights_only=True)
        if tuple(ckpt["classes"]) != CATEGORIES:
            raise ValueError("Unexpected fixed class order")
        self.net = WasteNet(architecture=ckpt.get("architecture", "efficientnet_v2_s"))
        self.net.load_state_dict(ckpt["state"])
        self.net.to(self.device).eval().to(memory_format=torch.channels_last)
        self.temperature = ckpt["temperature"]
        self.presence_floor = ckpt["presence_floor"]
        self.margin_floor = ckpt["margin_floor"]
        self.aspect_preserved = ckpt.get("aspect_preserved", False)

    @torch.inference_mode()
    def predict(self, images, spatial=False):
        # Average the four orientations of the same photograph, then calibrate.
        turns = (
            None,
            Image.Transpose.ROTATE_90,
            Image.Transpose.ROTATE_180,
            Image.Transpose.ROTATE_270,
        )
        if self.aspect_preserved:
            images = [aspect_view(image) for image in images]
        inputs = [
            image_tensor(im if turn is None else im.transpose(turn))
            for im in images
            for turn in turns
        ]
        batch = normalize(torch.stack(inputs).to(self.device)).contiguous(
            memory_format=torch.channels_last
        )
        with torch.autocast(self.device.type, enabled=self.device.type == "cuda"):
            logits, presence, features = self.net(batch, spatial=True)
        n = len(images)
        logits = logits.float().reshape(n, 4, 4).mean(1)
        probs = (logits / self.temperature).softmax(-1)
        presence = presence.float().reshape(n, 4).mean(1).sigmoid()
        heat = None
        if spatial:
            winner = probs.argmax(-1)
            weights = self.net.material.weight[winner].float()
            grids = (
                features.float().reshape(n, 4, features.shape[1], *features.shape[-2:])
                * weights[:, None, :, None, None]
            ).sum(2)
            heat = (
                torch.stack([torch.rot90(grids[:, k], -k, (-2, -1)) for k in range(4)])
                .mean(0)
                .cpu()
                .numpy()
            )
        return probs.cpu().tolist(), presence.cpu().tolist(), heat
