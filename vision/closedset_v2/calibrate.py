"""Fit the final can gate on the selected checkpoint, without any optimizer updates."""

import argparse
import json
from pathlib import Path
import torch
from torch.utils.data import DataLoader

from vision.closedset.network import CATEGORIES, CLASSIFIER
from .candidate import CONFIG, MODEL_VERSION, WEIGHTS
from vision.closedset.train_classifier import ROOT, audit, read_rows
from .train import CalibrationPhotos, RUNTIME, calibrated, development, digest, load_net, logits_for


def main(panel):
    fit, rows = development()
    if panel:
        ground = read_rows(panel)
        known = {r["sha256"] for r in fit + rows}
        if any(r["sha256"] in known or digest(ROOT / r["path"]) != r["sha256"] for r in ground):
            raise ValueError("Invalid or previously used ground calibration photo")
        if len({r["sha256"] for r in ground}) != len(ground):
            raise ValueError("Repeated ground calibration photo")
        rows.extend({**r, "field_addition": True} for r in ground)
        audit(fit, rows)
    torch.set_num_threads(3)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    base, ckpt = load_net(CLASSIFIER, "efficientnet_v2_s", device)
    tensor = logits_for(base, DataLoader(CalibrationPhotos(rows, False), batch_size=10), device)
    orig = (tensor / ckpt["temperature"]).softmax(-1)
    del base, ckpt
    aux, ckpt = load_net(WEIGHTS, "resnet18", device)
    z = logits_for(aux, DataLoader(CalibrationPhotos(rows, True), batch_size=10), device)
    _, best = calibrated(z, orig, rows, corroboration_tiebreak=True)
    config = dict(model_version=MODEL_VERSION, epoch=ckpt["epoch"], **best)
    if panel:
        config["ground_panel"] = str(panel.resolve().relative_to(ROOT)).replace("\\", "/")
        config["ground_panel_sha256"] = digest(panel)
    CONFIG.write_text(json.dumps(config, indent=2))
    expert = (z / best["temperature"]).softmax(-1)
    field = []
    for i, row in enumerate(rows):
        if row.get("field_addition"):
            field.append(dict(
                source=row["source"], source_id=row["source_id"], expected=row["category"],
                old=CATEGORIES[int(orig[i].argmax())], expert=CATEGORIES[int(expert[i].argmax())],
                expert_can_probability=float(expert[i, CATEGORIES.index("Can")]),
            ))
    (RUNTIME / "gate-replay.json").write_text(json.dumps(dict(summary=config, field=field), indent=2))
    print(json.dumps(config), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--can-panel", type=Path)
    main(parser.parse_args().can_panel)
