"""Fetch independently captured RGB views with measured pose from the UW RGB-D Object Dataset."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
from pathlib import Path
import re
import tarfile
import time
from urllib.request import urlopen


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DEST = ROOT / "vision/.runtime/waste400/angles"
SOURCE = "https://rgbd-dataset.cs.washington.edu/dataset/"
OBJECTS = {
    "food_box_9": "Paper", "food_box_10": "Paper",
    "food_can_9": "Can", "food_can_10": "Can",
    "water_bottle_4": "Plastic", "water_bottle_5": "Plastic",
    "pear_1": "General waste", "bell_pepper_4": "General waste",
    "coffee_mug_6": "unsupported", "cell_phone_4": "unsupported",
}


def download(url):
    for attempt in range(3):
        try:
            with urlopen(url, timeout=90) as response:
                if response.status != 200:
                    raise OSError(f"Incomplete HTTP response {response.status}")
                return response.read()
        except OSError:
            if attempt == 2:
                raise
            time.sleep(1 + attempt)


def capture_views(item):
    name, category = item
    archive_url = SOURCE + "rgbd-dataset/" + name + ".tar"
    pose_url = SOURCE + "rgbd-dataset_poses/" + name + ".tar"
    angle_by_sequence = {seq: {} for seq in (1, 2, 4)}
    with tarfile.open(fileobj=io.BytesIO(download(pose_url)), mode="r:*") as archive:
        for member in archive:
            match = re.fullmatch(re.escape(name) + r"_(\d+)_(\d+)_pose\.txt", Path(member.name).name)
            if match:
                seq, frame = map(int, match.groups())
                angle_by_sequence.setdefault(seq, {})[frame] = float(archive.extractfile(member).read())
    sequences = {seq: poses for seq, poses in angle_by_sequence.items() if poses}
    if len(sequences) != 3:
        raise ValueError(f"{name} has {len(sequences)} elevation sequences")
    selected = {}
    for seq, poses in sorted(sequences.items()):
        for target in (0, 90, 180, 270):
            nearest = min(poses, key=lambda frame: (abs((poses[frame] - target + 180) % 360 - 180), frame))
            filename = f"{name}_{seq}_{nearest}_crop.png"
            selected[filename] = (seq, target, poses[nearest])
    rows = []
    with tarfile.open(fileobj=io.BytesIO(download(archive_url)), mode="r:*") as archive:
        for member in archive:
            filename = Path(member.name).name
            if filename not in selected:
                continue
            data = archive.extractfile(member).read()
            path = DEST / filename
            path.write_bytes(data)
            seq, target, angle = selected[filename]
            rows.append({"path": path.relative_to(ROOT).as_posix(), "category": category,
                         "source": "UW RGB-D", "source_id": filename, "object": name, "elevation_sequence": seq,
                         "azimuth_degrees": angle, "target_degrees": target, "url": archive_url,
                         "archive_member": member.name, "pose_url": pose_url,
                         "sha256": hashlib.sha256(data).hexdigest()})
    if len(rows) != 12:
        raise ValueError(f"Expected 12 individual captures of {name}, found {len(rows)}")
    print(f"{name}: {len(rows)} photographed views", flush=True)
    return sorted(rows, key=lambda r: (r["elevation_sequence"], r["target_degrees"]))


if __name__ == "__main__":
    DEST.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = [row for group in pool.map(capture_views, OBJECTS.items()) for row in group]
    (HERE / "angles.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
