"""A source/subtype-balanced four-way CNN retaining the aspect ratio of localized objects."""

from collections import Counter
from hashlib import sha256
import json
import random
import time

import numpy as np
from PIL import Image, ImageEnhance, ImageOps
import torch
from torch.nn import functional as F
from torch.utils.data import Dataset, DataLoader

from .detector import foreground
from .network import (
    CATEGORIES,
    VERIFIER,
    WasteNet,
    aspect_view,
    crop_box,
    image_tensor,
    normalize,
)
from .train_classifier import (
    HERE,
    RUNTIME,
    read_rows,
    original,
    boxes_for,
    augment,
    audit,
    validate,
)


class ObjectViews(Dataset):
    def __init__(self, rows, fit):
        self.rows = rows
        self.fit = fit
        counts = Counter((r["category"], r["source"], r.get("subtype")) for r in rows)
        self.importance = [
            min(
                4.0,
                (180.0 / counts[r["category"], r["source"], r.get("subtype")]) ** 0.5,
            )
            for r in rows
        ]

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, idx):
        r = self.rows[idx]
        im = original(r)
        boxes = boxes_for(r)
        label = CATEGORIES.index(r["category"]) if r["category"] in CATEGORIES else -1
        if boxes:
            box = (
                random.choice(boxes)
                if self.fit
                else max(boxes, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
            )
            im = crop_box(im, box, random.uniform(0.02, 0.13) if self.fit else 0.10)
        elif label >= 0:
            box = foreground(im)
            if box:
                im = crop_box(im, box, 0.1)
        if self.fit:
            gray = random.randint(130, 240)
            im = aspect_view(im, (gray, gray, gray), random.uniform(0.66, 0.99))
            if random.random() < 0.55:
                im = ImageEnhance.Color(im).enhance(random.uniform(0.05, 0.7))
            return augment(im), label, self.importance[idx]
        im = aspect_view(im)
        turns = (
            None,
            Image.Transpose.ROTATE_90,
            Image.Transpose.ROTATE_180,
            Image.Transpose.ROTATE_270,
        )
        return torch.stack(
            [image_tensor(im if t is None else im.transpose(t)) for t in turns]
        ), label


def run():
    seed = 78291
    torch.manual_seed(seed)
    random.seed(seed)
    np.random.seed(seed)
    torch.set_num_threads(3)
    tpath = HERE / "train.json"
    vpath = HERE / "val.json"
    train = read_rows(tpath)
    val = read_rows(vpath)
    counts = audit(train, val)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    net = WasteNet(pretrained=True, architecture="resnet18").to(
        device, memory_format=torch.channels_last
    )
    for stage in net.features[:5]:
        stage.requires_grad_(False)
    optimizer = torch.optim.AdamW(
        [
            {"params": net.features[5:].parameters(), "lr": 2e-4},
            {
                "params": list(net.material.parameters())
                + list(net.presence.parameters()),
                "lr": 0.001,
            },
        ],
        weight_decay=0.012,
    )
    dlopts = dict(
        num_workers=2, persistent_workers=True, pin_memory=device.type == "cuda"
    )
    training = DataLoader(
        ObjectViews(train, True), batch_size=32, shuffle=True, **dlopts
    )
    validation = DataLoader(
        ObjectViews(val, False), batch_size=8, shuffle=False, **dlopts
    )
    epochs = 5
    schedule = torch.optim.lr_scheduler.OneCycleLR(
        optimizer,
        max_lr=[3e-4, 0.0015],
        epochs=epochs,
        steps_per_epoch=len(training),
        pct_start=0.18,
    )
    scaler = torch.amp.GradScaler("cuda", enabled=device.type == "cuda")
    best = -1.0
    history = []
    for epoch in range(epochs):
        start = time.monotonic()
        net.train()
        for stage in net.features[:5]:
            stage.eval()
        for i, (batch, y, source_weights) in enumerate(training):
            x = normalize(batch.to(device, non_blocking=True)).contiguous(
                memory_format=torch.channels_last
            )
            y = y.to(device)
            valid = y >= 0
            sw = source_weights.float().to(device)
            optimizer.zero_grad(set_to_none=True)
            with torch.autocast(device.type, enabled=device.type == "cuda"):
                logits, presence = net(x)
                cls = F.cross_entropy(
                    logits[valid], y[valid], reduction="none", label_smoothing=0.035
                )
                weights = torch.where(valid, 1.0, 7.0)
                pres = F.binary_cross_entropy_with_logits(
                    presence, valid.float(), reduction="none"
                )
                loss = (cls * sw[valid]).sum() / sw[valid].sum() + 0.35 * (
                    pres * weights
                ).sum() / weights.sum()
            scaler.scale(loss).backward()
            scaler.step(optimizer)
            scaler.update()
            schedule.step()
            if i % 55 == 0:
                print(epoch + 1, i, len(training), float(loss), flush=True)
        report = validate(net, validation, device)
        report.update(epoch=epoch + 1, seconds=round(time.monotonic() - start, 1))
        print("VALIDATION", json.dumps(report), flush=True)
        history.append(report)
        if report["selection"] > best:
            best = report["selection"]
            ckpt = dict(
                architecture="resnet18",
                aspect_preserved=True,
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
                train_manifest_sha=sha256(tpath.read_bytes()).hexdigest(),
                val_manifest_sha=sha256(vpath.read_bytes()).hexdigest(),
            )
            path = RUNTIME / "candidate-verifier.pt"
            tmp = path.with_suffix(".tmp")
            torch.save(ckpt, tmp)
            tmp.replace(path)
        (RUNTIME / "verifier-history.json").write_text(json.dumps(history, indent=2))


if __name__ == "__main__":
    run()
