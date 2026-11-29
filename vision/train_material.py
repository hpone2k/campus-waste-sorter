"""Train the secondary material model from the TrashNet dataset-resized.zip archive."""

import argparse
from collections import Counter, defaultdict
from io import BytesIO
from pathlib import Path
import random
import re
from zipfile import ZipFile

import cv2
import numpy as np
from PIL import Image, ImageOps
import torch
from torch import nn
from torchvision.models import ResNet18_Weights

from material import ANGLE_HEAD, CHECKPOINT, MATERIALS, PREPROCESS, feature_encoder


def split_archive(archive):
    # Group consecutive ten-photo sequences, linking near-identical photos across
    # sequences and classes before assigning splits. Never fit on demo IDs 1–10 or 41–60.
    parents = {}

    def root(key):
        parents.setdefault(key, key)
        while parents[key] != key:
            parents[key] = parents[parents[key]]
            key = parents[key]
        return key

    entries = []
    hashes = []
    for name in sorted(archive.namelist()):
        match = re.fullmatch(r"dataset-resized/(cardboard|paper|metal|plastic|glass|trash)/\1(\d+)\.jpg", name)
        if not match:
            continue
        source, number = match.group(1), int(match.group(2))
        block = (source, (number - 1) // 10)
        material = "paper" if source == "cardboard" else source
        entries.append((name, MATERIALS.index(material), block))
        with Image.open(BytesIO(archive.read(name))) as img:
            gray = np.asarray(img.convert("L").resize((32, 32)), dtype=np.float32)
        low = cv2.dct(gray)[:8, :8].ravel()
        fingerprint = int.from_bytes(np.packbits(low > np.median(low[1:])).tobytes(), "big")
        for previous, other_block in hashes:
            if (previous ^ fingerprint).bit_count() <= 4:
                parents[root(block)] = root(other_block)
        hashes.append((fingerprint, block))

    groups = defaultdict(list)
    for row in entries:
        groups[root(row[2])].append(row)
    splits = {"train": [], "validation": [], "test": []}
    rng = random.Random(2701)
    for group in sorted(groups):
        rows = groups[group]
        if any(block[1] in (0, 4, 5) for _, _, block in rows):
            part = "test"
        else:
            part = rng.choices(("train", "validation", "test"), (76, 16, 8))[0]
        splits[part].extend((name, index) for name, index, _ in rows)
    return splits


def angle_views(image, rng):
    pixels = np.asarray(image.resize((224, 224)))
    edges = np.concatenate((pixels[0], pixels[-1], pixels[:, 0], pixels[:, -1]))
    background = tuple(float(x) for x in np.median(edges, axis=0))
    corners = np.float32([[0, 0], [223, 0], [223, 223], [0, 223]])
    target = np.float32([[x + rng.uniform(-20, 20), y + rng.uniform(-20, 20)] for x, y in corners])
    perspective = cv2.getPerspectiveTransform(corners, target)
    roll = np.vstack((cv2.getRotationMatrix2D((112, 112), rng.uniform(-35, 35), 0.87), [0, 0, 1]))
    tilted = Image.fromarray(cv2.warpPerspective(pixels, roll @ perspective, (224, 224), borderValue=background))
    for view in (image, tilted):
        yield view
        for turn in (Image.Transpose.ROTATE_90, Image.Transpose.ROTATE_180, Image.Transpose.ROTATE_270):
            yield view.transpose(turn)


@torch.no_grad()
def extract(encoder, archive, rows, device, augment, angle_rng=None):
    features, targets, batch, labels = [], [], [], []

    def flush():
        features.append(encoder(torch.stack(batch).to(device)).cpu())
        targets.extend(labels)
        batch.clear()
        labels.clear()

    for name, target in rows:
        with Image.open(BytesIO(archive.read(name))) as opened:
            rgb = opened.convert("RGB")
        views = angle_views(rgb, angle_rng) if angle_rng else ([rgb, ImageOps.mirror(rgb)] if augment else [rgb])
        for view in views:
            batch.append(PREPROCESS(view))
            labels.append(target)
            if len(batch) >= (64 if angle_rng else 32):
                flush()
    if batch:
        flush()
    return torch.cat(features), torch.tensor(targets)


def fit_head(x, y):
    head = nn.Linear(x.shape[1], len(MATERIALS))
    nn.init.zeros_(head.weight)
    nn.init.zeros_(head.bias)
    optimizer = torch.optim.LBFGS(head.parameters(), max_iter=120, line_search_fn="strong_wolfe")

    def objective():
        optimizer.zero_grad()
        loss = nn.functional.cross_entropy(head(x), y) + 0.02 * head.weight.square().sum()
        loss.backward()
        return loss

    optimizer.step(objective)
    return head.eval()


def calibrate(logits, labels):
    temperatures = torch.linspace(0.45, 2.5, steps=83)
    losses = [nn.functional.cross_entropy(logits / t, labels).item() for t in temperatures]
    temperature = temperatures[np.argmin(losses)].item()
    scores, predicted = (logits / temperature).softmax(1).max(1)
    thresholds = {}
    # Choose the lowest threshold reaching 95% validation precision, requiring
    # support and a conservative floor. An unsupported class abstains completely.
    for i, name in enumerate(MATERIALS):
        thresholds[name] = 1.01
        for threshold in np.arange(0.8, 1., 0.01):
            selected = (predicted == i) & (scores >= threshold)
            if selected.sum() >= 8 and (labels[selected] == i).float().mean() >= 0.95:
                thresholds[name] = round(float(threshold), 2)
                break
    return temperature, thresholds


def evaluate(logits, labels, temperature, thresholds):
    scores, predicted = (logits / temperature).softmax(1).max(1)
    selected = torch.tensor([score >= thresholds[MATERIALS[i]] for i, score in zip(predicted, scores)])
    print(f"Test top-1 {(labels == predicted).sum().item()}/{len(labels)}. Accepted material scores "
          f"{(labels[selected] == predicted[selected]).sum().item()}/{selected.sum().item()}.")
    for i, name in enumerate(MATERIALS):
        mask = (predicted == i) & selected
        print(name, "correct accepted / accepted / total true:", (labels[mask] == i).sum().item(),
              mask.sum().item(), (labels == i).sum().item(), "threshold:", thresholds[name])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--angle-head", action="store_true", help="Train the compact angle-augmented material head.")
    args = parser.parse_args()
    torch.manual_seed(2701)
    torch.set_num_threads(2)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    encoder = feature_encoder(ResNet18_Weights.IMAGENET1K_V1)
    # Round the backbone as it will be stored and deployed.
    encoder.half().float().to(device)
    angle_rng = random.Random(9379) if args.angle_head else None
    output = args.output or (ANGLE_HEAD if args.angle_head else CHECKPOINT)
    with ZipFile(args.dataset) as archive:
        partitions = split_archive(archive)
        tensors = {}
        for part, rows in partitions.items():
            print(part, len(rows), dict(Counter(MATERIALS[i] for _, i in rows)), flush=True)
            tensors[part] = extract(encoder, archive, rows, device, augment=part == "train", angle_rng=angle_rng)

    train_x, train_y = tensors["train"]
    mean, scale = train_x.mean(0), train_x.std(0).clamp_min(0.05)
    head = fit_head((train_x - mean) / scale, train_y)
    val_x, val_y = tensors["validation"]
    with torch.no_grad():
        temperature, thresholds = calibrate(head((val_x - mean) / scale), val_y)
    output.parent.mkdir(exist_ok=True, parents=True)
    artifact = {
        "head": head.state_dict(),
        "feature_mean": mean, "feature_scale": scale, "temperature": temperature, "thresholds": thresholds,
    }
    if not args.angle_head:
        artifact.update(materials=list(MATERIALS), encoder=encoder.cpu().half().state_dict())
    torch.save(artifact, output)
    test_x, test_y = tensors["test"]
    with torch.no_grad():
        evaluate(head((test_x - mean) / scale), test_y, temperature, thresholds)


if __name__ == "__main__":
    main()
