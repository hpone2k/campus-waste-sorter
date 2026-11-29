"""One supervised domain transfer fit. Only the original train/val and field development manifests are read."""

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
import random
import time

import cv2
import numpy as np
from PIL import Image, ImageEnhance
import torch
from torch.nn import functional as F
from torch.utils.data import DataLoader, Dataset, Subset

from vision.closedset.detector import foreground
from vision.closedset.network import (
    CATEGORIES, CLASSIFIER, WasteNet, aspect_view, crop_box, image_tensor, normalize,
)
from vision.closedset.train_classifier import (
    HERE as ORIGINAL, ROOT, RUNTIME as ORIGINAL_RUN, audit, augment, boxes_for,
    original, read_rows, region,
)
from .candidate import CAN, CONFIG, MODEL_VERSION, WEIGHTS, combine


RUNTIME = ROOT / "vision/.runtime/fourclass-v2"
START = ORIGINAL_RUN / "candidate-verifier.pt"
SEED = 7862
TURNS = (None, Image.Transpose.ROTATE_90, Image.Transpose.ROTATE_180, Image.Transpose.ROTATE_270)
FIELD_CANS = ORIGINAL / "data-field-cans.json"
FIELD_CONTROLS = ORIGINAL / "field-jl-plastic-controls.json"
FIELD_PACK_FIT = ORIGINAL / "field-packaging-fit.json"
FIELD_PACK_CALIB = ORIGINAL / "field-packaging-calib.json"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def development():
    base_fit = read_rows(ORIGINAL / "train.json")
    base_val = read_rows(ORIGINAL / "val.json")
    cans = read_rows(FIELD_CANS) + read_rows(FIELD_CONTROLS)
    if set(r["split"] for r in cans) != {"train", "val"}:
        raise ValueError("Expected separate field can fit and calibration groups")
    fit = [r for r in cans if r["split"] == "train"] + read_rows(FIELD_PACK_FIT)
    val = [r for r in cans if r["split"] == "val"] + read_rows(FIELD_PACK_CALIB)
    fit = [{**r, "field_addition": True} for r in fit]
    val = [{**r, "field_addition": True} for r in val]
    for rows in (fit, val):
        for row in rows:
            if row["category"] not in CATEGORIES or digest(ROOT / row["path"]) != row["sha256"]:
                raise ValueError(f"Invalid field photo metadata: {row['source_id']}")
    train = base_fit + fit
    validation = base_val + val
    keys = [(r["source"], str(r["source_id"])) for r in train + validation]
    if len(set(keys)) != len(keys) or len(set(r["sha256"] for r in train + validation)) != len(keys):
        raise ValueError("Repeated source ID or photo within or across development partitions")
    audit(train, validation)
    return train, validation


class TrainingPhotos(Dataset):
    def __init__(self, rows):
        self.rows = rows

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, idx):
        row = self.rows[idx]
        target = row["category"]
        image = original(row)
        boxes = boxes_for(row)
        if boxes:
            image = crop_box(image, random.choice(boxes), random.uniform(0.03, 0.26))
        elif target in CATEGORIES and random.random() < 0.44:
            bounds = foreground(image)
            if bounds:
                image = crop_box(image, bounds, random.uniform(0.05, 0.23))
        gray = random.randint(120, 235)
        image = aspect_view(image, (gray,) * 3, random.uniform(0.72, 0.99))
        if random.random() < 0.40:
            image = ImageEnhance.Color(image).enhance(random.uniform(0.05, 0.78))
        return augment(image), CATEGORIES.index(target) if target in CATEGORIES else -1


def balanced_replay(rows):
    # See every real fit photo. Oversample small field groups alongside the
    # original four-way task, capping repetitions to limit single-image leverage.
    rng = np.random.default_rng(SEED)
    groups = defaultdict(list)
    idx = list(range(len(rows)))
    for i, row in enumerate(rows):
        if row.get("field_addition"):
            groups[(row["category"], row["source"])].append(i)
    for (category, source), members in groups.items():
        cap = 270 if category == "Can" else 200
        want = min(cap, len(members) * 8)
        if len(members) < want:
            idx.extend(rng.choice(members, want - len(members), replace=True).tolist())
    return idx


class CalibrationPhotos(Dataset):
    def __init__(self, rows, aspect):
        self.rows, self.aspect = rows, aspect

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, idx):
        row = self.rows[idx]
        image = region(original(row), row, False)
        if self.aspect:
            image = aspect_view(image)
        return torch.stack([image_tensor(image if turn is None else image.transpose(turn)) for turn in TURNS])


@torch.inference_mode()
def logits_for(net, loader, device):
    net.eval()
    parts = []
    for x in loader:
        n = len(x)
        x = normalize(x.flatten(0, 1).to(device)).contiguous(memory_format=torch.channels_last)
        with torch.autocast(device.type, enabled=device.type == "cuda"):
            logits, _ = net(x)
        parts.append(logits.float().view(n, 4, 4).mean(1).cpu())
    return torch.cat(parts)


def calibrated(logits, original_probs, rows, *, corroboration_tiebreak=False):
    labels = torch.tensor([CATEGORIES.index(r["category"]) if r["category"] in CATEGORIES else -1 for r in rows])
    # Give new field material/source groups and legacy material groups equal influence
    # within their partition; otherwise large legacy classes dominate calibration.
    strata = defaultdict(list)
    for i, row in enumerate(rows):
        if labels[i] >= 0:
            strata[(bool(row.get("field_addition")), row["category"], row["source"])].append(i)
    temperatures = (0.55, 0.70, 0.85, 1.0, 1.2, 1.5, 1.8, 2.2)
    def loss(t):
        nll = F.cross_entropy(logits / t, labels, ignore_index=-1, reduction="none")
        return np.mean([float(nll[ids].mean()) for ids in strata.values()])
    temp = min(temperatures, key=loss)
    expert = (logits / temp).softmax(-1).tolist()
    orig = original_probs.argmax(-1)
    base = original_probs.tolist()
    field = torch.tensor([bool(r.get("field_addition")) for r in rows])
    field_can = [ids for (f, c, s), ids in strata.items() if f and c == "Can"]
    if not field_can or not (field & (labels >= 0) & (labels != CAN)).any():
        raise ValueError("Field calibration needs can and non-can examples")
    results = []
    for gate in (0.55, 0.65, 0.75, 0.85, 0.90, 0.95, 0.975, 0.99, 1.01):
        pred = torch.tensor([combine(p, q, gate) for p, q in zip(base, expert)]).argmax(-1)
        false_corrections = (labels >= 0) & (labels != CAN) & (orig != CAN) & (pred == CAN)
        legacy_fp = int((false_corrections & ~field).sum())
        field_fp = int((false_corrections & field).sum())
        field_other = int((field & (labels >= 0) & (labels != CAN)).sum())
        if legacy_fp > 1 or field_fp > int(field_other * 0.02):
            continue
        expert_support = torch.tensor([row[CAN] >= gate for row in expert])
        standalone_fp = int((field & (labels >= 0) & (labels != CAN) & expert_support).sum())
        supported_recall = float(np.mean([float(expert_support[ids].float().mean()) for ids in field_can]))
        if corroboration_tiebreak and standalone_fp > int(field_other * 0.02):
            continue
        can_recall = float(np.mean([float((pred[ids] == CAN).float().mean()) for ids in field_can]))
        # Prefer useful field recall, then fewer errors, then the most conservative tied gate.
        score = can_recall - 2 * field_fp / field_other - 0.01 * legacy_fp
        results.append((score, gate, dict(
            field_source_macro_can_recall=can_recall, field_new_false_can=field_fp,
            field_noncan=field_other, legacy_new_false_can=legacy_fp,
            legacy_correct=int(((labels >= 0) & ~field & (pred == labels)).sum()),
            field_correct=int((field & (pred == labels)).sum()),
            calibration_nll=float(loss(temp)), temperature=temp, can_probability_min=gate,
            field_expert_can=int((expert_support & field & (labels == CAN)).sum()),
            field_expert_noncan=standalone_fp, field_expert_source_macro_recall=supported_recall,
        )))
    score, gate, stats = max(results, key=lambda v: (
        v[0], v[2]["field_expert_source_macro_recall"] if corroboration_tiebreak else 0, v[1],
    ))
    return (score, -stats["calibration_nll"]), stats


def load_net(path, arch, device):
    ckpt = torch.load(path, map_location="cpu", weights_only=True)
    net = WasteNet(architecture=arch)
    net.load_state_dict(ckpt["state"])
    return net.to(device, memory_format=torch.channels_last), ckpt


def run(args):
    torch.manual_seed(SEED)
    random.seed(SEED)
    np.random.seed(SEED)
    torch.set_num_threads(3)
    cv2.setNumThreads(0)
    rows, val = development()
    RUNTIME.mkdir(parents=True, exist_ok=True)
    WEIGHTS.parent.mkdir(parents=True, exist_ok=True)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    opts = dict(num_workers=args.workers, persistent_workers=args.workers > 0, pin_memory=device.type == "cuda")
    seeds = torch.Generator().manual_seed(SEED)
    idx = balanced_replay(rows)
    training = DataLoader(Subset(TrainingPhotos(rows), idx), batch_size=40, generator=seeds, shuffle=True, **opts)
    old, c = load_net(CLASSIFIER, "efficientnet_v2_s", device)
    original_probs = (logits_for(old, DataLoader(CalibrationPhotos(val, False), batch_size=10, **opts), device) / c["temperature"]).softmax(-1)
    del old, c
    net, c = load_net(START, "resnet18", device)
    if c["train_manifest_sha"] != digest(ORIGINAL / "train.json") or c["val_manifest_sha"] != digest(ORIGINAL / "val.json"):
        raise ValueError("Independent verifier did not use the frozen original development partitions")
    del c
    for stage in net.features[:5]:
        stage.requires_grad_(False)
    optimizer = torch.optim.AdamW([
        {"params": net.features[5:].parameters(), "lr": 0.00011},
        {"params": list(net.material.parameters()) + list(net.presence.parameters()), "lr": 0.00049},
    ], weight_decay=0.01)
    schedule = torch.optim.lr_scheduler.OneCycleLR(
        optimizer, max_lr=[0.00016, 0.00065], epochs=args.epochs,
        steps_per_epoch=len(training), pct_start=0.2,
    )
    scaler = torch.amp.GradScaler("cuda", enabled=device.type == "cuda")
    validation = DataLoader(CalibrationPhotos(val, True), batch_size=10, **opts)
    audit_hashes = {str(p.relative_to(ROOT)).replace("\\", "/"): digest(p) for p in (
        ORIGINAL / "train.json", ORIGINAL / "val.json", FIELD_CANS, FIELD_CONTROLS, FIELD_PACK_FIT, FIELD_PACK_CALIB, START,
    )}
    provenance = dict(
        hashes=audit_hashes,
        fit_counts=dict(Counter(r["category"] for r in rows)),
        field_fit=dict(Counter(r["category"] for r in rows if r.get("field_addition"))),
        field_val=dict(Counter(r["category"] for r in val if r.get("field_addition"))),
        replay_counts=dict(Counter(rows[i]["category"] for i in idx)),
    )
    print("FIT", json.dumps(provenance), flush=True)
    history, best = [], None
    for epoch in range(1, args.epochs + 1):
        start = time.monotonic()
        net.train()
        for stage in net.features[:5]:
            stage.eval()
        for i, (batch, y) in enumerate(training):
            x = normalize(batch.to(device)).contiguous(memory_format=torch.channels_last)
            y = y.to(device)
            valid = y >= 0
            optimizer.zero_grad(set_to_none=True)
            with torch.autocast(device.type, enabled=device.type == "cuda"):
                material, presence = net(x)
                ce = F.cross_entropy(material[valid], y[valid], label_smoothing=0.04)
                weights = torch.where(valid, 1.0, 6.0)
                obj = F.binary_cross_entropy_with_logits(presence, valid.float(), reduction="none")
                total = ce + 0.27 * (obj * weights).sum() / weights.sum()
            scaler.scale(total).backward()
            scaler.step(optimizer)
            scaler.update()
            schedule.step()
            if i % 60 == 0:
                print("epoch", epoch, "batch", i + 1, "/", len(training), "loss", round(total.item(), 3), flush=True)
        score, metrics = calibrated(logits_for(net, validation, device), original_probs, val)
        history.append(dict(epoch=epoch, seconds=round(time.monotonic() - start, 1), **metrics))
        print("CALIBRATION", json.dumps(history[-1]), flush=True)
        if best is None or score > best:
            best = score
            ckpt = dict(
                state={k: v.detach().cpu().half() if v.is_floating_point() else v.detach().cpu() for k, v in net.state_dict().items()},
                classes=list(CATEGORIES), architecture="resnet18", aspect_preserved=True,
                temperature=metrics["temperature"], presence_floor=0.5, margin_floor=0.08,
                model_version=MODEL_VERSION, epoch=epoch, train_counts=provenance["fit_counts"],
            )
            tmp = WEIGHTS.with_suffix(".tmp")
            torch.save(ckpt, tmp)
            tmp.replace(WEIGHTS)
            CONFIG.write_text(json.dumps(dict(model_version=MODEL_VERSION, epoch=epoch, **metrics), indent=2))
        (RUNTIME / "training.json").write_text(json.dumps(dict(provenance=provenance, epochs=history), indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--epochs", type=int, default=4)
    parser.add_argument("--workers", type=int, default=2)
    run(parser.parse_args())
