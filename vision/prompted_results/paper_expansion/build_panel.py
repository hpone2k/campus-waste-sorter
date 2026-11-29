"""Restore the 16 paper test photos specified in the frozen TrashNet manifest."""

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile

import requests


def main():
    manifest = Path(__file__).with_name("manifest.json").resolve()
    root = manifest.parents[3]
    photos = json.loads(manifest.read_bytes())
    archive = root / "vision/.runtime/trashnet.zip"
    archive.parent.mkdir(parents=True, exist_ok=True)
    if not archive.exists():
        response = requests.get(photos[0]["archive_url"], timeout=90)
        response.raise_for_status()
        source = BytesIO(response.content)
    else:
        source = archive

    with ZipFile(source) as dataset:
        for photo in photos:
            data = dataset.read(photo["source_id"])
            if sha256(data).hexdigest() != photo["sha256"]:
                raise ValueError(f"Source photo differs from the manifest: {photo['source_id']}")
            target = root / photo["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    if isinstance(source, BytesIO):
        archive.write_bytes(source.getvalue())
    print(f"Verified {len(photos)} paper photos against {manifest.name}.")


if __name__ == "__main__":
    main()
