"""Prepare the offline SigLIP 2 vision encoder, train a regularized text-prior adapter,
and calibrate confidence on reserved development photographs.

Use prepare_semantic_data.py first. Download the model card files from the
pinned Google checkpoint into .runtime/siglip2 before running this script.
"""

import argparse
import csv
import gzip
import json
import random
from collections import Counter
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import torch
import torch.nn.functional as F
from PIL import Image
from prepare_semantic_data import RESERVED, openimages_jobs, split
from safetensors import safe_open
from safetensors.torch import save_file
from semantic import BACKBONE, CATEGORIES, HEAD, SemanticEncoder, text_scores
from semantic_prompts import PROMPT_GROUPS
from torch import nn
from train_material import split_archive
from transformers import AutoTokenizer, SiglipModel

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / ".runtime"
DATA = RUNTIME / "semantic-data"
SOURCE = RUNTIME / "siglip2"
REVISION = "75de2d55ec2d0b4efc50b3e9ad70dba96a7b2fa2"


def source_index():
    with (RUNTIME / "openimages/attribution.csv").open(encoding="utf8") as f:
        meta = {r["ImageID"]: r for r in csv.DictReader(f)}
    rows = []
    for identifier, label, _, box in openimages_jobs():
        r = meta[identifier]
        rows.append(
            dict(
                image_id=identifier,
                flickr_url=r["OriginalLandingURL"],
                flickr_id=r["OriginalLandingURL"].rstrip("/").split("/")[-1],
                original_md5=r["OriginalMD5"],
                license=r["License"],
                crop_box=box,
                split=split(identifier),
                author=r["Author"],
                source_label=label,
            )
        )
    (DATA / "openimages-source-ids.json").write_text(json.dumps(rows, indent=1))


def export_encoder(device):
    from restore_semantic import SOURCE_SHA, digest

    checkpoint = SOURCE / "model.safetensors"
    if digest(checkpoint) != SOURCE_SHA:
        raise ValueError(
            "SigLIP 2 source checkpoint checksum differs from the pinned release."
        )
    with safe_open(str(checkpoint), framework="pt") as weights:
        visual = {
            name: weights.get_tensor(name).half().contiguous()
            for name in weights.keys()
            if name.startswith("vision_model.")
        }
    save_file(visual, str(BACKBONE))
    # from_pretrained expects the canonical filename; load directly from the
    # verified checkpoint using an explicitly supplied state dictionary.
    cfg = SiglipModel.config_class.from_pretrained(str(SOURCE), local_files_only=True)
    model = SiglipModel(cfg)
    with safe_open(str(checkpoint), framework="pt") as weights:
        state = {
            name: weights.get_tensor(name)
            for name in weights.keys()
            if not name.startswith("vision_model.")
        }
    model.load_state_dict(state, strict=False)
    del state, visual
    model.text_model.to(
        device, dtype=torch.float16 if device.type == "cuda" else torch.float32
    ).eval()
    tok = AutoTokenizer.from_pretrained(
        str(SOURCE), local_files_only=True, use_fast=True
    )
    prompts = [
        "a photo of " + phrase.removeprefix("a ").removeprefix("an ") + "."
        for phrases in PROMPT_GROUPS.values()
        for phrase in phrases
    ]
    chunks = []
    with torch.inference_mode():
        for p in range(0, len(prompts), 24):
            t = tok(
                prompts[p : p + 24],
                padding="max_length",
                max_length=64,
                truncation=True,
                return_tensors="pt",
            )
            # The original big_vision recipe right-pads all 64 text positions.
            features = model.get_text_features(input_ids=t.input_ids.to(device))
            chunks.append(F.normalize(features.float(), dim=-1).cpu())
    text_bank = dict(
        texts=torch.cat(chunks),
        counts=[len(g) for g in PROMPT_GROUPS.values()],
        text_scale=float(model.logit_scale.detach().exp()),
    )
    torch.save(text_bank, RUNTIME / "semantic-prompts.pt")


def inputs():
    rows = []
    with ZipFile(RUNTIME / "trashnet.zip") as archive:
        splits = split_archive(archive)
        keep = {
            "plastic": "Plastic",
            "paper": "Paper",
            "cardboard": "Paper",
            "glass": "Other",
        }
        for part in ("train", "validation"):
            for filename, _ in splits[part]:
                source = filename.split("/")[1]
                if source in keep:
                    rows.append(
                        dict(
                            file=filename,
                            category=keep[source],
                            source="TrashNet",
                            split=part,
                            group=filename,
                        )
                    )
    for folder, manifest in [
        (RUNTIME / "uw-training-raw", "manifest.json"),
        (DATA, "uw-prefix-manifest.json"),
        (DATA, "openimages-manifest.json"),
    ]:
        documents = [folder / manifest]
        for r in (row for doc in documents for row in json.loads(doc.read_text())):
            row = dict(r)
            row["folder"] = str(folder)
            if folder.name == "uw-training-raw":
                group = row["object"]
                row.update(
                    source="UW",
                    split="validation" if group.endswith("_3") else "train",
                    group=group,
                )
            if row["source"] == "UW":
                assert row["group"] not in RESERVED and not row["group"].endswith("_1")
            if row["category"] == "Review":
                row["category"] = "Other"
            rows.append(row)
    return rows


@torch.inference_mode()
def featurize(rows, device):
    encoder = SemanticEncoder(device)
    rng = random.Random(36942)
    features = []
    meta = []
    batch = []

    def flush():
        features.append(encoder.embed(batch).cpu())
        batch.clear()

    with ZipFile(RUNTIME / "trashnet.zip") as arc:
        for row in rows:
            if row["source"] == "TrashNet":
                img = Image.open(BytesIO(arc.read(row["file"]))).convert("RGB")
            else:
                img = Image.open(Path(row["folder"]) / row["file"]).convert("RGB")
            variants = [img]
            turns = (
                Image.Transpose.ROTATE_90,
                Image.Transpose.ROTATE_180,
                Image.Transpose.ROTATE_270,
            )
            if row["split"] == "train":
                variants.append(img.transpose(rng.choice(turns)))
            else:
                variants.extend(img.transpose(turn) for turn in turns)
            for im in variants:
                batch.append(im)
                meta.append(row)
                if len(batch) == 24:
                    flush()
    if batch:
        flush()
    return torch.cat(features), meta


def train(device):
    manifest = ROOT / "semantic-training-manifest.json.gz"
    if (DATA / "restored-manifest.json").exists():
        rows = json.loads((DATA / "restored-manifest.json").read_text())
    else:
        rows = inputs()
        with gzip.open(manifest, "wt", encoding="utf8") as f:
            original = {
                r["image_id"]: r
                for r in json.loads((DATA / "openimages-source-ids.json").read_text())
            }
            entries = []
            for row in rows:
                entry = {
                    k: row[k] for k in ("file", "category", "source", "split", "group")
                }
                if row["source"] == "Open Images V5":
                    entry.update(original[row["group"]])
                if row["source"] != "TrashNet":
                    entry["sha256"] = sha256(
                        (Path(row["folder"]) / row["file"]).read_bytes()
                    ).hexdigest()
                entries.append(entry)
            json.dump(entries, f, separators=(",", ":"))
    features, meta = featurize(rows, device)
    torch.save((features, meta), RUNTIME / "semantic-dev-features.pt")
    fit(features, meta)


def fit(features, meta):
    torch.set_num_threads(4)
    texts = torch.load(RUNTIME / "semantic-prompts.pt", weights_only=True)
    y = torch.tensor([CATEGORIES.index(r["category"]) for r in meta])
    train = torch.tensor([r["split"] == "train" for r in meta])
    val = ~train
    prior = text_scores(features, texts["texts"], texts["counts"], texts["text_scale"])
    head = nn.Linear(features.shape[-1], len(CATEGORIES))
    nn.init.zeros_(head.weight)
    nn.init.zeros_(head.bias)
    # Balance each source/category cell so that plain backgrounds on turntables
    # or the largest paper category cannot drown out in-the-wild examples.
    cells = Counter((r["source"], r["category"]) for r in meta if r["split"] == "train")
    per_row = torch.tensor(
        [1 / (max(1, cells[r["source"], r["category"]]) ** 0.72) for r in meta]
    )[train]
    per_row = per_row / per_row.mean()
    opt = torch.optim.LBFGS(
        head.parameters(), max_iter=120, line_search_fn="strong_wolfe"
    )
    base_train = prior[train]
    x = features[train]
    target = y[train]

    def closure():
        opt.zero_grad()
        delta = head(x)
        loss = (
            (
                F.cross_entropy(base_train + delta, target, reduction="none") * per_row
            ).mean()
            + 0.00008 * head.weight.square().sum()
            + 0.008 * head.bias.square().sum()
        )
        loss.backward()
        return loss

    opt.step(closure)
    # Bound the adapter's change to out-of-distribution textual evidence.
    # Choose clamp and scalar logit temperature on source/class-balanced
    # development log loss; do not use the official challenge or demo photos.
    val_photos = [r for r in meta if r["split"] == "validation"][::4]
    held_cells = Counter((r["source"], r["category"]) for r in val_photos)
    val_weight = torch.tensor(
        [1 / (held_cells[r["source"], r["category"]] ** 0.75) for r in val_photos]
    )
    val_weight = val_weight / val_weight.mean()
    best = None
    with torch.no_grad():
        adjusted = head(features[val])
        val_targets = y[val][::4]

        def orbit_logits(bound):
            logits = (prior[val] + adjusted.clamp(-bound, bound)).reshape(
                -1, 4, len(CATEGORIES)
            )
            return logits.topk(2, dim=1).values.mean(1)

        for bound in (1.5, 2.5, 3.5, 4.5):
            for temp in (0.75, 1.0, 1.25, 1.5, 2.0):
                pred = orbit_logits(bound) / temp
                nll = (
                    (F.cross_entropy(pred, val_targets, reduction="none") * val_weight)
                    .mean()
                    .item()
                )
                if best is None or nll < best[0]:
                    best = (nll, bound, temp)
        _, bound, temp = best
        prob = (orbit_logits(bound) / temp).softmax(-1)
        top = prob.topk(2, dim=-1)
        good = top.indices[:, 0].eq(val_targets)
        margin = top.values[:, 0] - top.values[:, 1]
        # A small absolute probability gap remains a safety floor even when a
        # user lowers a class slider. Choose the weakest gap attaining 94%
        # precision amongst routed validation items, if available.
        selection = 0.18
        for cutoff in (0.02, 0.05, 0.08, 0.12, 0.18, 0.24, 0.30):
            ok = (
                (top.indices[:, 0] != 4)
                & (margin >= cutoff)
                & (top.values[:, 0] >= 0.38)
            )
            if ok.any() and float(good[ok].float().mean()) >= 0.94:
                selection = cutoff
                break
        accept = (
            (top.indices[:, 0] != 4)
            & (margin >= selection)
            & (top.values[:, 0] >= 0.38)
        )
        details = dict(
            benchmark_accessed=False,
            backbone_revision=REVISION,
            fit_photos=sum(r["split"] == "train" for r in inputs_cached(meta)),
            calibration_photos=len(good),
            train_features=int(train.sum()),
            top1=int(good.sum()),
            accepted=int(accept.sum()),
            accepted_correct=int(good[accept].sum()),
            margin=selection,
            residual_limit=bound,
            temperature=temp,
            cells={str(k): v for k, v in cells.items()},
            validation_cells={str(k): v for k, v in held_cells.items()},
        )
        print(json.dumps(details, indent=2), flush=True)
        (RUNTIME / "semantic-development-report.json").write_text(
            json.dumps(details, indent=2)
        )
        checkpoint = dict(
            **texts,
            delta=head.weight.detach(),
            bias=head.bias.detach(),
            margin=selection,
            residual_limit=bound,
            temperature=temp,
            revision=REVISION,
        )
        tmp = HEAD.with_suffix(".tmp")
        torch.save(checkpoint, tmp)
        tmp.replace(HEAD)


def inputs_cached(meta):
    return {(r["source"], r["file"]): r for r in meta}.values()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["source-index", "export", "train", "refit"])
    stage = parser.parse_args().stage
    torch.manual_seed(36942)
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    if stage == "source-index":
        source_index()
    elif stage == "export":
        export_encoder(dev)
    elif stage == "train":
        train(dev)
    else:
        fit(*torch.load(RUNTIME / "semantic-dev-features.pt", weights_only=True))
