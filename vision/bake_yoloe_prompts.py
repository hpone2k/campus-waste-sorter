"""Bake the campus material vocabulary into a local YOLOE-26s checkpoint."""
import argparse
from contextlib import chdir
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from ultralytics import YOLOE
from yoloe_prompts import PROMPTS, WEIGHTS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Folder with the BusGuard YOLOE-26s and MobileCLIP2 B weights")
    args = parser.parse_args()
    source = args.source.resolve()
    for file in ("yoloe-26s-seg.pt", "mobileclip2_b.ts"):
        if not (source / file).is_file():
            parser.error(f"Missing local source {source / file}")
    names = list(PROMPTS)
    # Ultralytics resolves its MobileCLIP2 model file against the working directory.
    with chdir(source):
        model = YOLOE(str(source / "yoloe-26s-seg.pt"))
        model.set_classes(names)
    WEIGHTS.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=WEIGHTS.parent) as temporary:
        checkpoint = Path(temporary) / WEIGHTS.name
        model.save(str(checkpoint))
        reloaded = YOLOE(str(checkpoint))
        if reloaded.names != dict(enumerate(names)):
            raise ValueError("Saved checkpoint cannot reproduce the ordered vocabulary.")
        checkpoint.replace(WEIGHTS)
    print(f"{len(names)} prompts · SHA-256 {sha256(WEIGHTS.read_bytes()).hexdigest()} · {WEIGHTS}")


if __name__ == "__main__":
    main()
