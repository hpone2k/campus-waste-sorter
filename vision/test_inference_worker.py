"""Verify that fresh HTTP threads share one detector thread and preserve request settings."""
from concurrent.futures import ThreadPoolExecutor
import threading
import unittest

if __package__:
    from .inference_worker import InferenceWorker
else:
    from inference_worker import InferenceWorker


class InferenceWorkerTests(unittest.TestCase):
    def test_initialization_and_all_requests_share_the_worker(self):
        thread_ids = []

        class Detector:
            device = "cpu"

            def __init__(self):
                thread_ids.append(threading.get_ident())

            def detect_scene(self, image, *, min_confidence, category_confidence):
                thread_ids.append(threading.get_ident())
                if image is None:
                    raise ValueError("bad image")
                return image, min_confidence, category_confidence

        with InferenceWorker(Detector) as worker, ThreadPoolExecutor(max_workers=3) as callers:
            self.assertEqual(worker.device, "cpu")
            with self.assertRaisesRegex(ValueError, "bad image"):
                worker.detect_scene(None, min_confidence=.38, category_confidence={})
            futures = [
                callers.submit(worker.detect_scene, index, min_confidence=.38, category_confidence={"Can": index / 10})
                for index in range(2, 9)
            ]
            self.assertEqual(
                [future.result() for future in futures],
                [(index, .38, {"Can": index / 10}) for index in range(2, 9)],
            )
        self.assertEqual(len(set(thread_ids)), 1)
        self.assertNotEqual(thread_ids[0], threading.get_ident())
