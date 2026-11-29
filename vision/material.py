"""Frozen ResNet-18 features and a calibrated, five-material TrashNet head."""

from pathlib import Path

import torch
from torch import nn
from torchvision import transforms
from torchvision.models import resnet18


CHECKPOINT = Path(__file__).with_name("weights") / "trashnet-resnet18.pt"
ANGLE_HEAD = CHECKPOINT.with_name("trashnet-angle-head.pt")
SHAPE_HEAD = CHECKPOINT.with_name("uw-packaging-shapes.pt")
MATERIALS = ("paper", "metal", "plastic", "glass", "trash")
PREPROCESS = transforms.Compose([
    transforms.Resize((224, 224), antialias=True),
    transforms.ToTensor(),
    transforms.Normalize((0.485, 0.456, 0.406), (0.229, 0.224, 0.225)),
])


def feature_encoder(weights=None):
    model = resnet18(weights=weights)
    model.fc = nn.Identity()
    return model.eval()


class MaterialClassifier:
    """Classify one item. Metal includes foil. Food and empty scenes are out of domain."""

    def __init__(self, device="cpu", checkpoint=CHECKPOINT):
        artifact = torch.load(checkpoint, map_location="cpu", weights_only=True)
        if tuple(artifact["materials"]) != MATERIALS:
            raise ValueError("Unexpected material classes in the TrashNet checkpoint.")
        self.device = torch.device(device)
        self.encoder = feature_encoder()
        self.encoder.load_state_dict(artifact["encoder"])
        self.encoder.to(self.device)
        self.head = nn.Linear(512, len(MATERIALS)).to(self.device).eval()
        self.head.load_state_dict(artifact["head"])
        self.mean = artifact["feature_mean"].to(self.device)
        self.scale = artifact["feature_scale"].to(self.device)
        self.temperature = artifact["temperature"]
        self.thresholds = artifact["thresholds"]
        angle = torch.load(ANGLE_HEAD, map_location="cpu", weights_only=True)
        self.angle_head = nn.Linear(512, len(MATERIALS)).to(self.device).eval()
        self.angle_head.load_state_dict(angle["head"])
        self.angle_mean = angle["feature_mean"].to(self.device)
        self.angle_scale = angle["feature_scale"].to(self.device)
        self.angle_temperature = angle["temperature"]
        shape = torch.load(SHAPE_HEAD, map_location="cpu", weights_only=True)
        self.shape_names = shape["classes"]
        self.shape_head = nn.Linear(512, len(self.shape_names)).to(self.device).eval()
        self.shape_head.load_state_dict(shape["head"])
        self.shape_temperature = shape["temperature"]
        self.shape_thresholds = shape["thresholds"]

    @torch.inference_mode()
    def classify(self, image):
        rgb = PREPROCESS(image.convert("RGB")).unsqueeze(0).to(self.device)
        features = (self.encoder(rgb) - self.mean) / self.scale
        probabilities = torch.softmax(self.head(features) / self.temperature, dim=1)
        score, predicted = probabilities[0].max(0)
        return MATERIALS[predicted.item()], score.item()

    @torch.inference_mode()
    def view_scores(self, views):
        batch = torch.stack([PREPROCESS(im) for im in views]).to(self.device)
        features = self.encoder(batch)
        standardized = (features - self.angle_mean) / self.angle_scale
        materials = torch.softmax(self.angle_head(standardized) / self.angle_temperature, dim=1).mean(0)
        descriptor = (features.mean(0) - self.mean) / self.scale
        shapes = torch.softmax(self.shape_head(descriptor) / self.shape_temperature, dim=0)
        return dict(zip(MATERIALS, materials.cpu().tolist())), dict(zip(self.shape_names, shapes.cpu().tolist()))
