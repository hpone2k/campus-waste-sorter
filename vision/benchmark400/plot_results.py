"""Draw the two routing confusion matrices for the headline 400-photo test."""

import csv
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
import numpy as np

from score import CLASSES


def plot(results):
    columns = (*CLASSES, "Review")
    cmap = LinearSegmentedColormap.from_list("counts", ["#f3f6f2", "#b3d6c3", "#457865", "#193c31"])
    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.05), layout="constrained", sharey=True)
    for axis, filename, label in zip(axes, ("baseline-main.csv", "updated-main.csv"), ("Previous detector", "Updated detector")):
        matrix = np.zeros((len(CLASSES), len(columns)), dtype=int)
        with (results / filename).open(encoding="utf-8") as stream:
            for row in csv.DictReader(stream):
                matrix[CLASSES.index(row["category"]), columns.index(row["prediction"] or "Review")] += 1
        if not (matrix.sum(axis=1) == 100).all():
            raise ValueError("Expected 100 photos in every row")
        axis.imshow(matrix, cmap=cmap, vmin=0, vmax=100, aspect="auto")
        axis.set_title(label, fontweight="bold", loc="left", pad=12)
        axis.set_xticks(range(len(columns)), ["Paper", "Can", "Plastic", "General\nwaste", "Review"])
        axis.set_yticks(range(len(CLASSES)), CLASSES)
        axis.set_xlabel("Dashboard decision", labelpad=8)
        axis.set_xticks(np.arange(-.5, len(columns)), minor=True)
        axis.set_yticks(np.arange(-.5, len(CLASSES)), minor=True)
        axis.grid(which="minor", color="white", linewidth=2)
        axis.tick_params(which="both", length=0)
        for spine in axis.spines.values():
            spine.set_visible(False)
        for (y, x), n in np.ndenumerate(matrix):
            axis.text(x, y, str(n), ha="center", va="center",
                      color="white" if n >= 60 else "#182b23", fontsize=13)
    axes[0].set_ylabel("Actual material", labelpad=9)
    fig.suptitle("Sorting results on 100 photos per material", fontsize=16, fontweight="bold")
    fig.savefig(results / "confusion.png", dpi=165, bbox_inches="tight", pad_inches=.2)
    plt.close(fig)


if __name__ == "__main__":
    plot(Path(__file__).resolve().parent / "results")
