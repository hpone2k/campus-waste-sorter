"""Fixed-camera change gating with repeatable textured, noisy and low-light scenes."""

import io
import unittest

import cv2
import numpy as np
from PIL import Image

from vision.live_background import LiveBackground


def frame(data):
    return Image.fromarray(data.astype(np.uint8))


def detected(box, category="Plastic"):
    return {"category": category, "confidence": 0.72, "box": list(box)}


class LiveBackgroundTests(unittest.TestCase):
    def setUp(self):
        self.gate = LiveBackground()
        self.rng = np.random.default_rng(125)
        texture = self.rng.integers(30, 220, (40, 56, 3), dtype=np.uint8)
        self.scene = cv2.resize(texture, (320, 240), interpolation=cv2.INTER_LINEAR)

    def calibrate(self, image):
        states = [self.gate.update(frame(image)).state for _ in range(3)]
        self.assertEqual(states, ["calibrating", "calibrating", "idle"])

    def test_held_object_persists_and_removal_clears_without_recalibration(self):
        self.calibrate(self.scene)
        item = self.scene.copy()
        item[75:165, 115:205] = [15, 180, 60]
        prediction = detected((0.34, 0.30, 0.66, 0.70))
        static_object = detected((0.02, 0.05, 0.25, 0.33), "Paper")
        background_box = detected((0.003, 0, 0.996, 1))
        for _ in range(12):
            result = self.gate.update(frame(item))
            self.assertTrue(result.active)
            self.assertEqual(result.filter([static_object, background_box, prediction]), [prediction])
            self.assertIs(result.filter([prediction])[0], prediction)
            self.assertEqual(result.filter([]), [])
        clear = self.gate.update(frame(self.scene))
        self.assertEqual((clear.state, clear.regions, clear.mask.any(), clear.filter([prediction])),
                         ("idle", [], False, []))

    def test_a_large_foreground_covering_most_of_the_view_remains_foreground(self):
        self.calibrate(self.scene)
        held = self.scene.copy()
        held[10:-10, 12:-12] = [60, 75, 130]
        for _ in range(7):
            result = self.gate.update(frame(held))
            self.assertEqual(result.state, "foreground")
            self.assertTrue(result.filter([detected((0.04, 0.04, 0.96, 0.96))]))
        self.assertEqual(self.gate.update(frame(self.scene)).state, "idle")

    def test_camera_pan_recalibrates_only_after_the_new_view_settles(self):
        self.calibrate(self.scene)
        pan = np.roll(self.scene, (26, 44), axis=(0, 1))
        self.assertEqual(self.gate.update(frame(pan)).state, "calibrating")
        self.assertEqual(self.gate.update(frame(self.scene)).state, "idle")
        for step in (12, 24, 42):
            shifted = np.roll(self.scene, (19, step), axis=(0, 1))
            self.assertEqual(self.gate.update(frame(shifted)).state, "calibrating")
        self.assertEqual(self.gate.update(frame(shifted)).state, "calibrating")
        self.assertEqual(self.gate.update(frame(shifted)).state, "idle")
        self.assertFalse(self.gate.update(frame(shifted)).active)

    def test_sparse_background_translation_does_not_relabel_static_clutter(self):
        sparse = np.full_like(self.scene, 175)
        for x, y in ((0, 20), (210, 35), (90, 150)):
            sparse[y:y+48, x:x+66] = self.scene[y:y+48, x:x+66]
        for dx, dy in ((36, 6), (4, 2)):
            with self.subTest(shift=(dx, dy)):
                self.gate.reset()
                self.calibrate(sparse)
                shifted = cv2.warpAffine(sparse, np.float32([[1, 0, dx], [0, 1, dy]]), (320, 240),
                                         borderMode=cv2.BORDER_REFLECT)
                result = [self.gate.update(frame(shifted)) for _ in range(5)]
                self.assertEqual([r.state for r in result], ["calibrating", "calibrating", "idle", "idle", "idle"])
                self.assertTrue(all(r.filter([detected((0, 0.1, 0.5, 0.8))]) == [] for r in result))

    def test_dark_and_thin_objects_and_two_disjoint_bins(self):
        dark = np.full((240, 320, 3), 35, dtype=np.uint8)
        self.calibrate(dark)
        changed = dark.copy()
        changed[80:160, 40:110] = 9
        changed[35:185, 240:244] = 110
        result = self.gate.update(frame(changed))
        p, q = detected((0.12, 0.32, 0.35, 0.68)), detected((0.741, 0.14, 0.77, 0.78), "Metal")
        self.assertEqual(len(result.regions), 2)
        self.assertEqual(result.filter([p, q]), [p, q])

    def test_sensor_noise_jpeg_and_global_exposure_do_not_create_waste(self):
        self.calibrate(self.scene)
        for offset in (4, 12, 32, 12, -20, 0):
            noise = self.rng.integers(-5, 6, self.scene.shape, dtype=np.int16)
            image = frame(np.clip(self.scene.astype(np.int16) + offset + noise, 0, 255))
            jpeg = io.BytesIO()
            image.save(jpeg, format="JPEG", quality=78)
            jpeg.seek(0)
            with Image.open(jpeg) as source:
                self.assertEqual(self.gate.update(source).state, "idle")
        for gain in (1.12, 0.83):
            adjusted = frame(np.clip(gain * self.scene, 0, 255))
            self.assertEqual(self.gate.update(adjusted).state, "idle")

    def test_unstable_start_and_explicit_or_resolution_reset(self):
        self.gate.update(frame(self.scene))
        alternative = np.flipud(self.scene)
        self.assertEqual(self.gate.update(frame(alternative)).state, "calibrating")
        self.assertEqual(self.gate.update(frame(alternative)).state, "calibrating")
        self.assertEqual(self.gate.update(frame(alternative)).state, "idle")
        self.assertEqual(self.gate.update(frame(alternative[::2, ::2])).state, "calibrating")
        self.gate.reset()
        self.calibrate(self.scene)


if __name__ == "__main__":
    unittest.main()
