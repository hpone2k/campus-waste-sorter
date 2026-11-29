"""Foreground gating for a stationary ESP32 camera. Coordinates are normalized xyxy."""

from dataclasses import dataclass
from math import ceil, floor

import cv2
import numpy as np
from PIL import Image


@dataclass
class BackgroundResult:
    state: str
    mask: np.ndarray
    regions: list
    _labels: np.ndarray | None = None
    _components: tuple = ()

    @property
    def active(self):
        return self.state == "foreground"

    def filter(self, detections):
        """Keep original detector outputs supported by changed pixels at their location."""
        if not self.active:
            return []
        height, width = self.mask.shape
        kept = []
        for item in detections:
            box = item.get("box")
            if box is None or len(box) != 4 or not np.isfinite(box).all():
                continue
            x1, y1, x2, y2 = np.clip(box, 0, 1) * [width, height, width, height]
            if x2 <= x1 or y2 <= y1:
                continue
            x1, y1, x2, y2 = floor(x1), floor(y1), ceil(x2), ceil(y2)
            area = (x2 - x1) * (y2 - y1)
            counts = np.bincount(self._labels[y1:y2, x1:x2].ravel())
            for label, x, y, w, h, pixels in self._components:
                hit = counts[label] if label < len(counts) else 0
                if not hit:
                    continue
                # A desk-sized prediction can enclose a small new item while
                # describing only the pre-existing desk. Compare their extents.
                if area > 3.5 * w * h or (area > 0.85 * width * height and w * h < 0.55 * area):
                    continue
                intersection = max(0, min(x2, x+w) - max(x1, x)) * max(0, min(y2, y+h) - max(y1, y))
                iou = intersection / (area + w*h - intersection)
                if hit >= 0.22 * area or (hit >= 0.45 * pixels and iou >= 0.23):
                    kept.append(item)
                    break
        return kept


class LiveBackground:
    """Three stable frames establish a reference which stays fixed while an item is present."""

    def __init__(self):
        self.reset()

    def reset(self):
        self._reference = None
        self._candidate = None
        self._stable = 0
        self._size = None

    @staticmethod
    def _sample(frame):
        scale = min(1.0, 160 / max(frame.size))
        size = tuple(max(1, round(n * scale)) for n in frame.size)
        rgb = frame.convert("RGB").resize(size, Image.Resampling.BOX)
        return cv2.GaussianBlur(np.asarray(rgb), (3, 3), 0).astype(np.float32)

    @staticmethod
    def _change(reference, current):
        delta = current - reference
        # Estimate exposure and white-balance drift at all four margins. A
        # large object touching one edge must not become the lighting reference.
        edge_samples = (delta[0, ::2], delta[-1, ::2], delta[::2, 0], delta[::2, -1])
        offsets = np.array([np.median(edge, axis=0) for edge in edge_samples])
        offset = np.median(offsets, axis=0)
        if np.max(np.abs(offsets - offset)) > 14:
            offset = offsets[np.argmin(np.max(np.abs(offsets), axis=1))]
        predicted = np.clip(reference + offset, 0, 255)
        # Auto-exposure can scale intensity rather than add a uniform offset.
        # Fit that alternative on unsaturated corresponding samples, accepting
        # it only when it explains more of the image than the offset model.
        ref = reference[::4, ::4]
        now = current[::4, ::4]
        gains = np.ones(3, dtype=np.float32)
        for channel in range(3):
            a, b = ref[:, :, channel], now[:, :, channel]
            valid = (a > 15) & (a < 246) & (b > 6) & (b < 248)
            if valid.sum() >= 12:
                gains[channel] = np.clip(np.median(b[valid] / a[valid]), 0.55, 1.8)
        gain_sample = np.clip(ref * gains, 0, 255)
        previous_error = np.minimum(np.abs(now - predicted[::4, ::4]), 20)
        gain_error = np.minimum(np.abs(now - gain_sample), 20)
        if gain_error.mean() + 0.6 < previous_error.mean():
            difference = gain_error - previous_error
            edge_errors = (difference[0], difference[-1], difference[:, 0], difference[:, -1])
            if sum(edge.mean() <= 2.0 for edge in edge_errors) >= 3:
                predicted = np.clip(reference * gains, 0, 255)
        residual = np.max(np.abs(current - predicted), axis=2)
        threshold = 11 + 0.025 * reference.mean(axis=2)
        return residual > threshold

    @staticmethod
    def _broad_change(changed):
        height, width = changed.shape
        h, w = max(1, height // 6), max(1, width // 6)
        corners = (changed[:h, :w], changed[:h, -w:], changed[-h:, :w], changed[-h:, -w:])
        boundary = (changed[0].mean() + changed[-1].mean() + changed[:, 0].mean() + changed[:, -1].mean()) / 4
        return changed.mean() >= 0.38 and boundary >= 0.40 and all(c.mean() >= 0.32 for c in corners)

    @staticmethod
    def _translated_view(reference, sample):
        """Require the same nonzero translation to align widely separated scene features."""
        height, width = sample.shape[:2]
        if min(height, width) < 24:
            return False
        def texture(image):
            gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
            return gray - cv2.GaussianBlur(gray, (0, 0), 2.0)

        before, after = texture(reference), texture(sample)
        (dx, dy), strength = cv2.phaseCorrelate(before, after)
        if strength < 0.20 or np.hypot(dx, dy) < 0.70 or abs(dx) > width/3 or abs(dy) > height/3:
            return False
        aligned = cv2.warpAffine(before, np.float32([[1, 0, dx], [0, 1, dy]]), (width, height))
        error = np.abs(after - before)
        aligned_error = np.abs(after - aligned)
        cells = []
        for y in range(3):
            for x in range(4):
                area = np.s_[y*height//3:(y+1)*height//3, x*width//4:(x+1)*width//4]
                original_error = error[area].mean()
                if original_error >= 1.2 and aligned_error[area].mean() < 0.60 * original_error:
                    cells.append((x, y))
        return any(abs(x-u) + abs(y-v) >= 2 for x, y in cells for u, v in cells)

    def _calibrate(self, sample):
        if self._candidate is None or self._change(self._candidate, sample).mean() > 0.007:
            self._candidate = sample
            self._stable = 1
        else:
            self._stable += 1
            self._candidate += (sample - self._candidate) / self._stable
        state = "calibrating"
        if self._stable >= 3:
            self._reference = self._candidate
            self._candidate = None
            self._stable = 0
            state = "idle"
        return BackgroundResult(state, np.zeros(sample.shape[:2], dtype=bool), [])

    def update(self, frame):
        if frame.size != self._size:
            self.reset()
            self._size = frame.size
        sample = self._sample(frame)
        if self._reference is None:
            return self._calibrate(sample)
        changed = self._change(self._reference, sample)
        if self._broad_change(changed) or (changed.mean() > 0.003 and self._translated_view(self._reference, sample)):
            # Keep the old reference during a transient camera bump. Commit a
            # new view only if that view itself settles for three frames.
            return self._calibrate(sample)
        self._candidate = None
        self._stable = 0
        closed = cv2.morphologyEx(changed.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        _, labels, stats, _ = cv2.connectedComponentsWithStats(closed, connectivity=8)
        height, width = changed.shape
        minimum = max(6, round(height * width * 0.001))
        components = tuple((i, *map(int, stats[i])) for i in range(1, len(stats)) if stats[i, 4] >= minimum)
        if not components:
            cv2.accumulateWeighted(sample, self._reference, 0.10)
            return BackgroundResult("idle", np.zeros_like(changed), [])
        keep = np.zeros(len(stats), dtype=bool)
        regions = []
        for label, x, y, w, h, _ in components:
            keep[label] = True
            regions.append((x / width, y / height, (x+w) / width, (y+h) / height))
        return BackgroundResult("foreground", keep[labels], regions, labels, components)
