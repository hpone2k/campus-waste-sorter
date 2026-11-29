"""Keep the model and its CUDA execution on one long-lived thread."""

from concurrent.futures import ThreadPoolExecutor


class InferenceWorker:
    def __init__(self, detector_factory):
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="campus-inference")
        try:
            self._detector = self._pool.submit(detector_factory).result()
            self.device = self._detector.device
        except BaseException:
            self._pool.shutdown(wait=True, cancel_futures=True)
            raise

    def detect_scene(self, image, *, min_confidence, category_confidence):
        return self._pool.submit(
            self._detector.detect_scene,
            image,
            min_confidence=min_confidence,
            category_confidence=category_confidence,
        ).result()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self._pool.shutdown(wait=True, cancel_futures=True)
