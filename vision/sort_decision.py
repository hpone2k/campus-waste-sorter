"""A short, time-weighted decision for one item in a fixed-camera view."""

from collections import Counter
import math

MATERIALS = ("Metal", "Plastic", "Paper", "General waste")
# Seconds of steady camera evidence before the gate opens (about 4 frames at 2 fps).
WINDOW = 2.0
MAX_GAP = 1.25


def report(phase, message, *, remaining_ms=0, material=None, destination=None, actuated=False):
    return dict(
        phase=phase,
        message=message,
        remaining_ms=remaining_ms,
        material=material,
        destination=destination,
        actuated=actuated,
    )


def preview_report(result, reason):
    message = "Camera-only classification." if result["phase"] == "confirmed" else result["message"]
    return dict(result, message=message, destination=None, actuated=False, preview=True, preview_reason=reason)


def overlaps_previous(first, second):
    def area(box):
        return (box[2] - box[0]) * (box[3] - box[1])

    common = max(0, min(first[2], second[2]) - max(first[0], second[0])) * max(
        0, min(first[3], second[3]) - max(first[1], second[1])
    )
    return common / max(1e-9, area(first) + area(second) - common) >= 0.25


class SortDecision:
    def __init__(self):
        self.latched = None
        self.clear_since = None
        self.reset_window()
        self.latest = report("ready", "Ready for an item.")

    def reset_window(self):
        self.start = self.last = None
        self.box = self.vote = None
        self.weights = Counter()

    def interrupt(self):
        """A lost connection cannot complete a vote or rearm a previous drop."""
        self.reset_window()
        self.clear_since = None

    def update(self, scene, items, now, *, gate_idle=True):
        self.latest = self._advance(scene, items, now, gate_idle)
        return self.latest

    def _advance(self, scene, items, now, gate_idle):
        if self.latched is not None:
            if scene == "ready" and gate_idle and not items:
                if self.clear_since is None or self.last is None or now - self.last > MAX_GAP:
                    self.clear_since = now
                self.last = now
                if now - self.clear_since >= 0.5:
                    self.latched = None
                    self.clear_since = None
                    self.reset_window()
            else:
                self.clear_since = None
            if self.latched is not None:
                return self.latched

        if scene in ("calibrating", "recalibrating"):
            self.reset_window()
            return report("calibrating", "Learning the sorting area.")
        if len(items) > 1:
            self.reset_window()
            return report("multiple", "Leave one item in view.")
        if scene != "foreground" or len(items) != 1:
            self.reset_window()
            return report("ready", "Ready for an item.")
        item = items[0]
        box, vote = item["box"], item["category"]
        if vote not in MATERIALS:
            self.reset_window()
            return report("ready", "Waiting for an item.")
        if self.last is None or not 0 <= now - self.last <= MAX_GAP or not overlaps_previous(self.box, box):
            self.reset_window()
            self.start = now
        else:
            # Weight elapsed time, so a burst of high-FPS frames cannot dominate
            # the outcome. Only observations inside the decision window count.
            self.weights[self.vote] += min(now, self.start + WINDOW) - self.last
        self.box, self.vote, self.last = box, vote, now
        remaining = self.start + WINDOW - now
        if remaining > 1e-8:
            return report("checking", "Checking one item.", remaining_ms=math.ceil(remaining * 1000))
        winner, support = self.weights.most_common(1)[0]
        if support <= WINDOW / 2 + 1e-8:
            winner = "General waste"
        self.latched = report(
            "confirmed", "Decision confirmed.", material=winner, destination=winner
        )
        return self.latched

    def delivery(self, result):
        self.latched = self.latest = result
