"""Fetch and verify the held-out fruit-label photos.

From the repository root, run python vision/benchmark400/build_printed_labels.py.
Add --verify-only to check the local files without making network requests.
"""

import argparse
import json
import os
import tempfile
import time
from pathlib import Path

from build import HERE, ROOT, digest, download


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    records = json.loads((HERE / "printed-labels.json").read_text(encoding="utf-8"))
    directory = (ROOT / "vision/.runtime/label-challenge/images").resolve()
    for record in records:
        destination = (ROOT / record["path"]).resolve()
        if destination.parent != directory:
            raise ValueError(f"Unexpected image destination {destination}")
        expected = record["sha256"]
        if destination.exists() and digest(destination.read_bytes()) == expected:
            continue
        if args.verify_only:
            raise ValueError(f"Missing or changed photo {record['source_id']}")
        payload = download(record["image_url"])
        if digest(payload) != expected:
            raise ValueError(f"Upstream photo changed: {record['source_id']}")
        directory.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.NamedTemporaryFile(dir=directory, suffix=".part", delete=False)
        temporary = Path(tmp.name)
        try:
            with tmp:
                tmp.write(payload)
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
        time.sleep(1.2)
    print(f"Verified {len(records)} printed-label challenge photos.")


if __name__ == "__main__":
    main()
