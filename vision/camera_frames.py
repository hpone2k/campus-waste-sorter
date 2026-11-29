"""Overlap one bounded camera acquisition with inference; retire unused captures."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout


class InputError(Exception):
    """An operator-facing camera or request error."""


class CameraUnavailable(InputError):
    """The camera capture may succeed again after a short pause."""


class CameraFrames:
    def __init__(self, capture, on_idle=None, *, max_wait=9, idle_after=2, fresh_for=1):
        self.capture = capture
        self.on_idle = on_idle
        self.max_wait = max_wait
        self.idle_after = idle_after
        self.fresh_for = fresh_for
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="campus-camera")
        self.consumer = threading.Lock()
        self.lock = threading.Lock()
        self.pending = None
        self.expiry = None
        self.closed = False

    def _capture(self, source):
        return self.capture(*source), time.monotonic()

    def _start(self, source):
        future = self.worker.submit(self._capture, source)
        self.pending = source, future
        return future

    def _expire(self, future, timer):
        with self.lock:
            if self.expiry is not timer:
                return
            if future.done() or future.cancel():
                self.pending = self.expiry = None
                if self.on_idle:
                    self.worker.submit(self.on_idle)
                return
        # A slow capture remains claimable. The identity check protects a consumer
        # that claims it before completion, including the callback-registration race.
        future.add_done_callback(lambda done: self._expire(done, timer))

    def _arm_expiry(self):
        future = self.pending[1]
        timer = threading.Timer(self.idle_after, lambda: self._expire(future, timer))
        timer.daemon = True
        self.expiry = timer
        timer.start()

    def _wait(self, future, deadline):
        try:
            return future.result(timeout=max(0, deadline - time.monotonic()))
        except FutureTimeout as exc:
            raise CameraUnavailable("The camera has not supplied a frame yet. Retrying can resume this capture.") from exc

    def close(self):
        with self.consumer, self.lock:
            if self.closed:
                return
            self.closed = True
            if self.expiry:
                self.expiry.cancel()
            if self.pending:
                self.pending[1].cancel()
            self.expiry = self.pending = None
            if self.on_idle:
                self.worker.submit(self.on_idle)
        self.worker.shutdown(wait=True)

    def take(self, source):
        deadline = time.monotonic() + self.max_wait
        if not self.consumer.acquire(timeout=self.max_wait):
            raise CameraUnavailable("The camera is already capturing a frame. Try again in a moment.")
        try:
            with self.lock:
                if self.closed:
                    raise CameraUnavailable("Camera capture has stopped.")
                if self.expiry:
                    self.expiry.cancel()
                    self.expiry = None
                pending = self.pending
            if pending and pending[0] != source:
                previous = pending[1]
                if not previous.cancel() and not previous.done():
                    # A serial device or HTTP connection is owned by one worker.
                    # A source switch cannot open another one behind a stalled read.
                    try:
                        self._wait(previous, deadline)
                    except Exception:
                        if not previous.done():
                            raise
                pending = None
            if pending and pending[1].done() and pending[1].exception() is not None:
                # A speculative capture already failed while the browser was analyzing
                # its previous frame. Make one fresh attempt for this new request.
                pending = None
            with self.lock:
                future = pending[1] if pending else self._start(source)
            frame, captured = self._wait(future, deadline)
            if time.monotonic() - captured > self.fresh_for:
                with self.lock:
                    fresh = self._start(source)
                frame, _ = self._wait(fresh, deadline)
            with self.lock:
                self._start(source)
            return frame
        finally:
            with self.lock:
                if self.pending:
                    self._arm_expiry()
            self.consumer.release()
