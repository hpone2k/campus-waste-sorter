"""Fine-tune a conventional ImageNet CNN using four fixed supervision labels."""

import argparse
import json
import random
import time
from hashlib import sha256
from pathlib import Path

import cv2
import numpy as np
import torch
from PIL import Image, ImageOps
from torch.nn import functional as F
from torch.utils.data import DataLoader, Dataset

if __package__:
    from .network import (
        CATEGORIES,
        CLASSIFIER,
        IMAGE_SIZE,
        WasteNet,
        crop_box,
        image_tensor,
        normalize,
    )
else:
    from network import (
        CATEGORIES,
        CLASSIFIER,
        IMAGE_SIZE,
        WasteNet,
        crop_box,
        image_tensor,
        normalize,
    )

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
RUNTIME = ROOT / "vision/.runtime/fourclass-training"
SEED = 94731


def read_rows(path):
    if path.suffix == ".jsonl":
        rows = [
            json.loads(s)
            for s in path.read_text(encoding="utf-8-sig").splitlines()
            if s.strip()
        ]
    else:
        rows = json.loads(path.read_text(encoding="utf-8-sig"))
    return rows


def boxes_for(row):
    result = []
    boxes = row.get("boxes") or []
    for value in boxes:
        coords = (
            value.get("box", value.get("xyxy")) if isinstance(value, dict) else value
        )
        if coords and len(coords) == 4:
            x1, y1, x2, y2 = map(float, coords)
            if 0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1:
                result.append((x1, y1, x2, y2))
    return result


def physical_group(row):
    return str(row.get("physical_group") or row.get("group") or row["source_id"])


def audit(train, val, minimum=501):
    train_keys = {r["sha256"] for r in train}
    val_keys = {r["sha256"] for r in val}
    if train_keys & val_keys:
        raise ValueError("A source photo occurs in both splits")
    tg = {(r["source"], physical_group(r)) for r in train}
    vg = {(r["source"], physical_group(r)) for r in val}
    if tg & vg:
        raise ValueError("A physical group occurs in both splits")
    counts = {
        c: len({r["sha256"] for r in train if r["category"] == c}) for c in CATEGORIES
    }
    if min(counts.values()) < minimum:
        raise ValueError(
            f"Need at least {minimum} real distinct fit photos per category: {counts}"
        )
    if not any(r["category"] not in CATEGORIES for r in train):
        raise ValueError(
            "Include real background negatives for supervised object presence."
        )
    return counts


def original(row):
    with Image.open(ROOT / row["path"]) as source:
        return ImageOps.exif_transpose(source).convert("RGB")


def region(image, row, training):
    boxes = boxes_for(row)
    if not boxes:
        return image
    chosen = (
        random.choice(boxes)
        if training
        else max(boxes, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
    )
    size = (chosen[2] - chosen[0]) * (chosen[3] - chosen[1])
    if training and size > 0.23 and random.random() < 0.22:
        return image
    return crop_box(image, chosen, random.uniform(0.06, 0.30) if training else 0.12)


def augment(image):
    a = np.asarray(image.resize((IMAGE_SIZE, IMAGE_SIZE), Image.Resampling.BILINEAR))
    a = np.rot90(a, random.randrange(4)).copy()
    if random.random() < 0.45:
        a = cv2.flip(a, 1)
    if random.random() < 0.8:
        m = cv2.getRotationMatrix2D(
            (111.5, 111.5), random.uniform(-22, 22), random.uniform(0.87, 1.07)
        )
        m[0, 2] += random.uniform(-10, 10)
        m[1, 2] += random.uniform(-10, 10)
        bg = tuple(
            float(c)
            for c in np.median(np.concatenate((a[0], a[-1], a[:, 0], a[:, -1])), axis=0)
        )
        corners = np.float32([[0, 0], [223, 0], [223, 223], [0, 223]])
        target = corners + np.float32(
            [[random.uniform(-12, 12), random.uniform(-12, 12)] for _ in corners]
        )
        tilt = cv2.getPerspectiveTransform(corners, target)
        transform = tilt @ np.vstack((m, [0, 0, 1]))
        a = cv2.warpPerspective(a, transform, (IMAGE_SIZE, IMAGE_SIZE), borderValue=bg)
    rgb = a.astype(np.float32)
    rgb = rgb * np.asarray(
        [random.uniform(0.90, 1.10) for _ in range(3)], np.float32
    ) * random.uniform(0.79, 1.20) + random.uniform(-9, 9)
    a = np.clip(rgb, 0, 255).astype(np.uint8)
    if random.random() < 0.08:
        a = cv2.GaussianBlur(a, (3, 3), 0)
    return torch.from_numpy(a.copy()).permute(2, 0, 1)


class Photos(Dataset):
    def __init__(self, rows, training):
        self.rows = rows
        self.training = training

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, i):
        row = self.rows[i]
        im = region(original(row), row, self.training)
        label = (
            CATEGORIES.index(row["category"]) if row["category"] in CATEGORIES else -1
        )
        if self.training:
            return augment(im), label
        turns = (
            None,
            Image.Transpose.ROTATE_90,
            Image.Transpose.ROTATE_180,
            Image.Transpose.ROTATE_270,
        )
        return torch.stack(
            [image_tensor(im if t is None else im.transpose(t)) for t in turns]
        ), label


@torch.inference_mode()
def validate(model, loader, dev):
    model.eval()
    groups = []
    present = []
    targets = []
    for x, y in loader:
        n = len(y)
        x = normalize(x.flatten(0, 1).to(dev, non_blocking=True)).contiguous(
            memory_format=torch.channels_last
        )
        with torch.autocast(dev.type, enabled=dev.type == "cuda"):
            logit, objectness = model(x)
        groups.append(logit.float().view(n, 4, 4).mean(1).cpu())
        present.append(objectness.float().view(n, 4).mean(1).sigmoid().cpu())
        targets.append(y)
    logits = torch.cat(groups)
    p = torch.cat(present)
    y = torch.cat(targets)
    valid = y >= 0
    temperatures = (0.55, 0.70, 0.85, 1.0, 1.2, 1.5, 1.8, 2.2, 2.6)
    temp = min(
        temperatures, key=lambda t: F.cross_entropy(logits[valid] / t, y[valid]).item()
    )
    probs = (logits / temp).softmax(-1)
    pred = probs.argmax(-1)
    accuracy = {
        c: float((pred[y == i] == i).float().mean()) for i, c in enumerate(CATEGORIES)
    }
    if (~valid).any():
        grid = np.linspace(0.08, 0.96, 45)
        feasible = [v for v in grid if float((p[valid] >= v).float().mean()) >= 0.96]
        floor = max(
            feasible or [0.08],
            key=lambda v: float(
                ((p[~valid] < v).float().mean() + (p[valid] >= v).float().mean()) / 2
            ),
        )
    else:
        floor = 0.5
    spec = float((p[~valid] < floor).float().mean()) if (~valid).any() else 0
    recall = float((p[valid] >= floor).float().mean())
    macro = sum(accuracy.values()) / len(accuracy)
    return dict(
        macro=macro,
        per_class=accuracy,
        correct=int((pred[valid] == y[valid]).sum()),
        positive_count=int(valid.sum()),
        presence_floor=float(floor),
        presence_recall=recall,
        background_recall=spec,
        temperature=float(temp),
        selection=macro + 0.06 * (spec + recall) / 2,
    )


def run(args):
    torch.manual_seed(SEED)
    np.random.seed(SEED)
    random.seed(SEED)
    cv2.setNumThreads(0)
    torch.set_num_threads(4)
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    train, val = read_rows(args.train), read_rows(args.val)
    counts = audit(train, val)
    print(
        "FIT",
        counts,
        "background",
        sum(r["category"] not in CATEGORIES for r in train),
        "device",
        dev,
        flush=True,
    )
    RUNTIME.mkdir(parents=True, exist_ok=True)
    CLASSIFIER.parent.mkdir(exist_ok=True)
    gen = torch.Generator().manual_seed(SEED)
    dlopts = dict(
        num_workers=args.workers,
        pin_memory=dev.type == "cuda",
        persistent_workers=args.workers > 0,
    )
    train_dl = DataLoader(
        Photos(train, True),
        batch_size=args.batch,
        shuffle=True,
        generator=gen,
        **dlopts,
    )
    val_dl = DataLoader(
        Photos(val, False), batch_size=max(1, args.batch // 4), shuffle=False, **dlopts
    )
    net = WasteNet(pretrained=True).to(dev, memory_format=torch.channels_last)
    # Keep early ImageNet filters; adapt the last two high-level stages and both heads.
    for part in net.features[:5]:
        part.requires_grad_(False)
    optimizer = torch.optim.AdamW(
        [
            {"params": net.features[5:].parameters(), "lr": 1.2e-4},
            {
                "params": list(net.material.parameters())
                + list(net.presence.parameters()),
                "lr": 9e-4,
            },
        ],
        weight_decay=0.015,
    )
    scheduler = torch.optim.lr_scheduler.OneCycleLR(
        optimizer,
        max_lr=[2e-4, 1.5e-3],
        epochs=args.epochs,
        steps_per_epoch=len(train_dl),
        pct_start=0.18,
        div_factor=5,
    )
    scaler = torch.amp.GradScaler("cuda", enabled=dev.type == "cuda")
    weights = torch.tensor(
        [1 / max(1, counts[c]) ** 0.55 for c in CATEGORIES], device=dev
    )
    weights = weights / weights.mean()
    nneg = sum(r["category"] not in CATEGORIES for r in train)
    neg_boost = min(8.0, (len(train) - nneg) / max(1, nneg))
    best = -1.0
    history = []
    for epoch in range(args.epochs):
        start = time.monotonic()
        net.train()
        for part in net.features[:5]:
            part.eval()
        losses = []
        for batch, (x, y) in enumerate(train_dl):
            x = normalize(x.to(dev, non_blocking=True)).contiguous(
                memory_format=torch.channels_last
            )
            y = y.to(dev)
            valid = y >= 0
            optimizer.zero_grad(set_to_none=True)
            with torch.autocast(dev.type, enabled=dev.type == "cuda"):
                logits, present = net(x)
                material_loss = (
                    F.cross_entropy(
                        logits[valid], y[valid], weight=weights, label_smoothing=0.04
                    )
                    if valid.any()
                    else logits.sum() * 0.0
                )
                obj_loss = F.binary_cross_entropy_with_logits(
                    present, valid.float(), reduction="none"
                )
                factor = torch.where(valid, 1.0, neg_boost)
                loss = material_loss + 0.43 * (obj_loss * factor).sum() / factor.sum()
            scaler.scale(loss).backward()
            scaler.step(optimizer)
            scaler.update()
            scheduler.step()
            losses.append(loss.item())
            if batch % 50 == 0:
                print(
                    f"epoch {epoch + 1}/{args.epochs} batch {batch + 1}/{len(train_dl)} loss {sum(losses[-50:]) / len(losses[-50:]):.3f}",
                    flush=True,
                )
        report = validate(net, val_dl, dev)
        report.update(epoch=epoch + 1, seconds=round(time.monotonic() - start, 1))
        print("VALIDATION", json.dumps(report), flush=True)
        history.append(report)
        if report["selection"] > best:
            best = report["selection"]
            payload = dict(
                state={
                    k: v.detach().cpu().half()
                    if v.is_floating_point()
                    else v.detach().cpu()
                    for k, v in net.state_dict().items()
                },
                classes=list(CATEGORIES),
                temperature=report["temperature"],
                presence_floor=report["presence_floor"],
                margin_floor=0.08,
                train_counts=counts,
                epoch=epoch + 1,
                train_manifest_sha=sha256(args.train.read_bytes()).hexdigest(),
                val_manifest_sha=sha256(args.val.read_bytes()).hexdigest(),
            )
            tmp = CLASSIFIER.with_suffix(".tmp")
            torch.save(payload, tmp)
            tmp.replace(CLASSIFIER)
        (RUNTIME / "classifier-history.json").write_text(json.dumps(history, indent=2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--train", type=Path, default=HERE / "train.json")
    ap.add_argument("--val", type=Path, default=HERE / "val.json")
    ap.add_argument("--epochs", type=int, default=7)
    ap.add_argument("--batch", type=int, default=28)
    ap.add_argument("--workers", type=int, default=2)
    run(ap.parse_args())
