"""Limit live sorting to new foreground in each fixed camera session."""

from collections import OrderedDict
from math import ceil, floor
import time

if __package__:
    from .live_background import LiveBackground
    from .sort_decision import SortDecision, preview_report
else:
    from live_background import LiveBackground
    from sort_decision import SortDecision, preview_report


class LiveScenes:
    """The dashboard's shared frame lock serializes access from both listeners."""

    def __init__(self, max_sessions=24, idle_seconds=120):
        self.sessions = OrderedDict()
        self.votes = OrderedDict()
        self.max_sessions = max_sessions
        self.idle_seconds = idle_seconds

    def preview_vote(self, key, state, items, limits, identity, captured, reason="preview_input"):
        previous = self.votes.pop(key, None)
        if previous is None or previous[0] != limits or state in ("calibrating", "recalibrating"):
            decision, seen = SortDecision(), OrderedDict()
        else:
            _, decision, seen = previous
        if identity not in seen:
            seen[identity] = True
            if len(seen) > 128:
                seen.popitem(last=False)
            decision.update(state, items, captured)
        self.votes[key] = (limits.copy(), decision, seen)
        if len(self.votes) > self.max_sessions:
            self.votes.popitem(last=False)
        return preview_report(decision.latest, reason)

    def observe(self, key, frame):
        now = time.monotonic()
        while self.sessions and now - next(iter(self.sessions.values()))[0] > self.idle_seconds:
            self.sessions.popitem(last=False)
        entry = self.sessions.pop(key, None)
        if entry is None:
            background, was_ready = LiveBackground(), False
        else:
            _, background, was_ready = entry
        observation = background.update(frame)
        state = observation.state
        if state == "idle":
            state = "ready"
        elif state == "calibrating" and was_ready:
            state = "recalibrating"
        self.sessions[key] = (now, background, was_ready or state in ("ready", "foreground"))
        if len(self.sessions) > self.max_sessions:
            self.sessions.popitem(last=False)
        return observation, state

    def detect(self, key, frame, detector, minimum, thresholds):
        observation, state = self.observe(key, frame)
        if not observation.active or not observation.regions:
            return [], "none", state

        # One crop includes every changed region so two arrivals can still yield
        # two boxes. Context around the change helps the model see the whole item.
        width, height = frame.size
        left = min(r[0] for r in observation.regions) * width
        top = min(r[1] for r in observation.regions) * height
        right = max(r[2] for r in observation.regions) * width
        bottom = max(r[3] for r in observation.regions) * height
        pad = max(0.23 * max(right - left, bottom - top), 0.04 * min(width, height))
        x1, y1 = max(0, floor(left - pad)), max(0, floor(top - pad))
        x2, y2 = min(width, ceil(right + pad)), min(height, ceil(bottom + pad))
        crop = frame.crop((x1, y1, x2, y2))
        items, _ = detector.detect_scene(crop, min_confidence=minimum, category_confidence=thresholds)
        full_frame_items = []
        for item in items:
            left, top, right, bottom = item["box"]
            full_frame_items.append({**item, "box": [
                (x1 + left * crop.width) / width, (y1 + top * crop.height) / height,
                (x1 + right * crop.width) / width, (y1 + bottom * crop.height) / height,
            ]})
        visible = observation.filter(full_frame_items)
        status = "multiple" if len(visible) > 1 else "single" if visible else "none"
        return visible, status, state
