"""Running counts of physical sorting decisions for the station dashboard."""

from collections import deque
import json
import os
from pathlib import Path
import threading
import time

MATERIALS = ("Paper", "Plastic", "Metal", "General waste")


class SortStats:
    """Counts sorted and held items per material and keeps the latest events.

    Saved to a small JSON file when a path is given, so counts survive a restart.
    """

    def __init__(self, path=None, keep=50):
        self.path = Path(path) if path else None
        self.lock = threading.Lock()
        self.keep = keep
        self._clear()
        if self.path:
            try:
                saved = json.loads(self.path.read_text(encoding="utf-8"))
                for material in MATERIALS:
                    for kind in ("sorted", "held"):
                        value = saved.get("counts", {}).get(material, {}).get(kind, 0)
                        if type(value) is int and value >= 0:
                            self.counts[material][kind] = value
                if isinstance(saved.get("since"), (int, float)):
                    self.since = saved["since"]
                for event in saved.get("events", [])[-keep:]:
                    if isinstance(event, dict):
                        self.events.append(event)
            except (OSError, ValueError, AttributeError):
                pass

    def _clear(self):
        self.counts = {material: {"sorted": 0, "held": 0} for material in MATERIALS}
        self.events = deque(maxlen=self.keep)
        self.since = time.time()

    def _save(self):
        if not self.path:
            return
        data = {"since": self.since, "counts": self.counts, "events": list(self.events)}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            pass  # Statistics are informational; sorting never waits on them.

    def record(self, material, destination, motor, sorted_ok, message):
        if material not in MATERIALS:
            return
        with self.lock:
            self.counts[material]["sorted" if sorted_ok else "held"] += 1
            self.events.append(dict(
                time=round(time.time(), 1), material=material, destination=destination,
                motor=motor, outcome="sorted" if sorted_ok else "held", message=str(message)[:160],
            ))
            self._save()

    def reset(self):
        with self.lock:
            self._clear()
            self._save()
        return {"ok": True}

    def snapshot(self):
        with self.lock:
            return dict(
                since=self.since,
                counts={m: dict(c) for m, c in self.counts.items()},
                sorted=sum(c["sorted"] for c in self.counts.values()),
                held=sum(c["held"] for c in self.counts.values()),
                events=list(self.events)[-20:][::-1],
            )
