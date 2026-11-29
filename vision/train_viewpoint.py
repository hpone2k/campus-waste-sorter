"""Fit a packaging-shape head on labeled physical turntable specimens."""

import argparse
import json
from pathlib import Path

from PIL import Image
import torch
from torch import nn

from material import CHECKPOINT, PREPROCESS, feature_encoder


SHAPES = ("Can", "Paper", "Plastic", "other")
VALIDATION_OBJECTS = {"soda_can_3", "cereal_box_3", "water_bottle_3", "coffee_mug_3", "apple_2", "cell_phone_2"}


def fit(x, y):
    head = nn.Linear(512, len(SHAPES))
    nn.init.zeros_(head.weight)
    nn.init.zeros_(head.bias)
    optimizer = torch.optim.LBFGS(head.parameters(), max_iter=100, line_search_fn="strong_wolfe")

    def loss():
        optimizer.zero_grad()
        value = nn.functional.cross_entropy(head(x), y) + 0.045 * head.weight.square().sum()
        value.backward()
        return value

    optimizer.step(loss)
    return head.eval()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    rows = json.loads(args.manifest.read_text(encoding="utf-8-sig"))
    torch.set_num_threads(2)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    artifact = torch.load(CHECKPOINT, map_location="cpu", weights_only=True)
    encoder = feature_encoder()
    encoder.load_state_dict(artifact["encoder"])
    encoder.to(device)
    mean, scale = artifact["feature_mean"], artifact["feature_scale"]
    features, labels, validation = [], [], []
    with torch.no_grad():
        for offset in range(0, len(rows), 8):
            batch = []
            for row in rows[offset:offset + 8]:
                with Image.open(args.manifest.parent / row["file"]) as photo:
                    rgb = photo.convert("RGB")
                views = [rgb, rgb.transpose(Image.Transpose.ROTATE_90), rgb.transpose(Image.Transpose.ROTATE_180),
                         rgb.transpose(Image.Transpose.ROTATE_270)]
                batch.extend(PREPROCESS(v) for v in views)
                labels.append(SHAPES.index(row["category"]) if row["category"] in SHAPES else 3)
                validation.append(row["object"] in VALIDATION_OBJECTS)
            features.append(encoder(torch.stack(batch).to(device)).cpu().view(-1, 4, 512).mean(1))
    x = (torch.cat(features) - mean) / scale
    y = torch.tensor(labels)
    val = torch.tensor(validation)
    head = fit(x[~val], y[~val])
    with torch.no_grad():
        logits = head(x[val])
        temps = torch.linspace(0.55, 2.5, 79)
        temp = min(temps.tolist(), key=lambda t: nn.functional.cross_entropy(logits / t, y[val]).item())
        scores, classes = (logits / temp).softmax(1).max(1)
        thresholds = {}
        for i, name in enumerate(SHAPES[:3]):
            thresholds[name] = 1.01
            for percentage in range(80, 100):
                selected = (classes == i) & (scores >= percentage / 100)
                if selected.sum() >= 8 and (y[val][selected] == i).float().mean().item() >= 0.95:
                    thresholds[name] = percentage / 100
                    break
            print(name, thresholds[name], int(((classes == i) & (scores >= thresholds[name])).sum()))
    torch.save({"head": head.state_dict(), "classes": list(SHAPES), "temperature": temp,
                "thresholds": thresholds, "train_objects": sorted({r["object"] for r in rows if r["object"] not in VALIDATION_OBJECTS}),
                "validation_objects": sorted({r["object"] for r in rows if r["object"] in VALIDATION_OBJECTS})}, args.output)
    print("Training and validation frames:", int((~val).sum()), int(val.sum()))


if __name__ == "__main__":
    main()
