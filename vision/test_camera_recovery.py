"""Check camera timeouts, reconnects and serial framing without opening hardware."""

import io
import json
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PIL import Image, ImageDraw

from vision import server, usb_camera
from vision.camera_frames import CameraFrames, CameraUnavailable, InputError
from vision.live_sorting import LiveScenes


class CaptureQueueTests(unittest.TestCase):
    def test_timeout_and_idle_keep_one_running_capture_claimable(self):
        release = threading.Event()
        entered = threading.Event()
        calls = []
        def capture(kind, source):
            calls.append(source)
            entered.set()
            release.wait(3)
            return source.encode()

        frames = CameraFrames(capture, max_wait=0.08, idle_after=0.02)
        try:
            with self.assertRaises(CameraUnavailable):
                frames.take(("wifi", "first"))
            self.assertTrue(entered.is_set())
            time.sleep(0.05)
            with self.assertRaises(CameraUnavailable):
                frames.take(("wifi", "first"))
            with self.assertRaises(CameraUnavailable):
                frames.take(("wifi", "second"))
            self.assertEqual(calls, ["first"])
            release.set()
            self.assertEqual(frames.take(("wifi", "second")), b"second")
        finally:
            release.set()
            frames.close()

    def test_completed_prefetch_error_is_retried_on_new_request(self):
        attempts = iter((b"first", CameraUnavailable("temporary"), b"third", b"fourth"))
        def capture(*source):
            value = next(attempts)
            if isinstance(value, Exception):
                raise value
            return value

        frames = CameraFrames(capture)
        try:
            self.assertEqual(frames.take(("usb", "COM9")), b"first")
            with self.assertRaises(CameraUnavailable):
                frames.pending[1].result(timeout=1)
            self.assertEqual(frames.take(("usb", "COM9")), b"third")
        finally:
            frames.close()


class ReaderTests(unittest.TestCase):
    @staticmethod
    def response(size):
        resp = Mock(status=200, length=size, will_close=False)
        resp.getheader.return_value = "image/jpeg"
        return resp

    def test_slow_trickle_known_length_has_wall_clock_deadline(self):
        resp = self.response(1024)
        resp.read1.return_value = b"00"
        with patch.object(server.time, "monotonic", side_effect=(0, 1, 5, 9)):
            with self.assertRaisesRegex(CameraUnavailable, "finish"):
                server.read_camera_response(resp)
        resp.read.assert_not_called()
        self.assertEqual(resp.read1.call_count, 2)

    def test_content_length_handles_split_markers_and_embedded_thumbnail(self):
        chunks = [b"\xff", b"\xd8inner\xff\xd9body", b"\xff\xd9"]
        picture = b"".join(chunks)
        resp = self.response(len(picture))
        resp.read1.side_effect = chunks
        self.assertEqual(server.read_camera_response(resp), (picture, True))

    def test_usb_recovers_a_single_empty_serial_read(self):
        picture = b"\xff\xd8ab\xff\xd9"
        device = Mock(baudrate=usb_camera.CONTROL_BAUD)
        device.read_until.return_value = b"JPEG 6\n"
        device.read.side_effect = [b"", picture]
        self.assertEqual(usb_camera._frame(device), picture)
        self.assertEqual(device.read.call_count, 2)

    def test_adapter_disconnect_during_close_clears_the_handle(self):
        device = Mock(baudrate=usb_camera.CONTROL_BAUD)
        device.close.side_effect = OSError("unplugged")
        with patch.object(usb_camera, "_connection", device):
            usb_camera.close()
            self.assertIsNone(usb_camera._connection)

    def test_transient_usb_failure_and_bad_port_have_distinct_status(self):
        with patch.object(usb_camera, "read_jpeg", side_effect=RuntimeError("No JPEG available.")):
            with self.assertRaises(CameraUnavailable):
                server.capture("usb", "COM9")
        with patch.object(usb_camera, "read_jpeg", side_effect=ValueError("Invalid COM port")):
            with self.assertRaises(InputError) as problem:
                server.capture("usb", "wrong")
            self.assertNotIsInstance(problem.exception, CameraUnavailable)

    def test_corrupt_camera_frame_is_retryable_and_corrupt_upload_is_invalid(self):
        with self.assertRaises(CameraUnavailable):
            server.load_camera_frame(b"unexpected")
        with self.assertRaises(InputError) as problem:
            server.load_frame(b"unexpected")
        self.assertNotIsInstance(problem.exception, CameraUnavailable)


class CameraHttpTests(unittest.TestCase):
    def setUp(self):
        encoded = io.BytesIO()
        Image.new("RGB", (24, 32)).save(encoded, "JPEG")
        self.photo = encoded.getvalue()
        self.app = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.addCleanup(self.app.server_close)
        self.app.frame_slot = threading.Lock()
        self.app.live_scenes = LiveScenes()
        self.app.detector = Mock(device="cpu")
        self.app.wifi_frames = Mock()
        self.app.usb_frames = Mock()
        self.app.wifi_frames.take.return_value = self.app.usb_frames.take.return_value = self.photo
        host = f"127.0.0.1:{self.app.server_port}"
        self.base_url = f"http://{host}/api/"
        allowed_hosts = patch.object(server, "LOCAL_HOSTS", {host})
        allowed_hosts.start()
        self.addCleanup(allowed_hosts.stop)
        thread = threading.Thread(target=self.app.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(self.app.shutdown)
        self.inputs = {"detect": self.photo, "usb": b'{"port":"COM7"}',
                       "camera": b'{"url":"http://192.168.4.2/capture"}'}

    def post(self, path, data):
        with urlopen(Request(self.base_url + path, data), timeout=2) as response:
            return json.load(response)

    def test_bin_suggestions_belong_to_detected_objects(self):
        can = {"category": "Metal", "routing_reason": "classified", "confidence": 0.88, "box": [0, 0, 0.4, 0.4]}
        paper = {"category": "Paper", "routing_reason": "classified", "confidence": 0.72, "box": [0.5, 0, 1, 0.4]}
        unknown = {"category": "General waste", "routing_reason": "ambiguous", "confidence": 0.0,
                   "model_category": None, "model_confidence": None, "box": [0.12, 0.2, 0.65, 0.7]}
        for detections, status in (([], "none"), ([unknown], "single"), ([can], "single"), ([can, paper], "multiple")):
            with self.subTest(status=status):
                self.app.detector.detect_scene.return_value = (detections, status)
                result = self.post("detect", self.photo)
                self.assertEqual((result["detections"], result["status"]), (detections, status))
                self.assertNotIn("live_scene", result)
                self.assertNotIn("frame_fallback", result)
                self.assertNotIn("category", result)

    def test_paired_station_serves_readers_while_another_input_owns_inference(self):
        self.app.station = Mock()
        self.app.station.link.snapshot.return_value = {"paired": True}
        self.app.station.live_frame.return_value = {"image": "frame from the current camera"}
        with patch.object(server, "paired_camera_url", return_value="http://192.168.4.2/capture"):
            with self.app.frame_slot:
                result = self.post("camera", self.inputs["camera"])
        self.assertEqual(result, self.app.station.live_frame.return_value)
        self.app.wifi_frames.take.assert_not_called()

    def test_a_station_frame_wait_does_not_trigger_a_second_camera_discovery(self):
        self.app.station = Mock()
        self.app.station.link.snapshot.return_value = {"paired": True}
        self.app.station.live_frame.side_effect = CameraUnavailable("Waiting for a new frame.")
        with patch.object(server, "paired_camera_url", return_value="http://192.168.4.2/capture"), \
                patch.object(server.LEASE_REFRESH, "request") as discover:
            with self.assertRaises(HTTPError) as failure:
                self.post("camera", self.inputs["camera"])
            self.assertEqual(failure.exception.code, 503)
            failure.exception.close()
            discover.assert_not_called()

    def test_camera_only_reports_new_items_and_preserves_full_frame_coordinates(self):
        background = Image.new("RGB", (240, 160), "#4c5263")
        ImageDraw.Draw(background).rectangle((14, 28, 48, 84), fill="#c6bc68")
        arrival = background.copy()
        ImageDraw.Draw(arrival).rectangle((132, 54, 179, 101), fill="#ed3430")

        def encoded(image):
            out = io.BytesIO()
            image.save(out, "JPEG", quality=95)
            return out.getvalue()

        for path, frames in (("camera", self.app.wifi_frames), ("usb", self.app.usb_frames)):
            with self.subTest(path=path):
                self.app.detector.reset_mock()
                payload = self.inputs[path]
                frames.take.return_value = encoded(background)
                for _ in range(5):
                    result = self.post(path, payload)
                    self.assertEqual((result["status"], result["detections"]), ("none", []))
                self.assertEqual(result["live_scene"], "ready")
                self.app.detector.detect_scene.assert_not_called()
                frames.take.return_value = encoded(arrival)
                # Unknown material still needs a detected object in the new region.
                self.app.detector.detect_scene.return_value = ([], "none")
                result = self.post(path, payload)
                self.assertEqual(result["detections"], [])
                self.assertEqual(result["live_scene"], "foreground")

                def locate(image, **_):
                    mask = image.getchannel("R").point(lambda value: 255 if value > 218 else 0)
                    x1, y1, x2, y2 = mask.getbbox()
                    return [{"category": "General waste", "routing_reason": "ambiguous",
                             "box": [x1/image.width, y1/image.height, x2/image.width, y2/image.height]}], "single"
                self.app.detector.detect_scene.side_effect = locate
                for _ in range(3):
                    found = self.post(path, payload)
                    self.assertEqual((found["live_scene"], found["status"]), ("foreground", "single"))
                    self.assertEqual(found["detections"][0]["category"], "General waste")
                    for value, expected in zip(found["detections"][0]["box"], (.55,.3375,.75,.6375)):
                        self.assertAlmostEqual(value, expected, delta=.015)
                fresh_session = json.dumps({**json.loads(payload), "scene_session": "second-view"}).encode()
                self.assertEqual(self.post(path, fresh_session)["live_scene"], "calibrating")
                frames.take.return_value = encoded(background)
                result = self.post(path, payload)
                self.assertEqual((result["live_scene"], result["detections"]), ("ready", []))
                self.app.detector.detect_scene.side_effect = None

    def test_camera_recovers_after_503_and_upload_error_remains_400(self):
        self.app.detector.detect_scene.return_value = ([], "none")
        self.app.wifi_frames.take.side_effect = [b"bad camera bytes", self.photo]
        self.app.usb_frames.take.side_effect = [CameraUnavailable("Adapter disconnected"), self.photo]
        for path in ("usb", "camera"):
            with self.assertRaises(HTTPError) as failure:
                self.post(path, self.inputs[path])
            with failure.exception as error:
                self.assertEqual(error.code, 503)
                self.assertNotIn("frame_fallback", json.load(error))
            self.assertEqual(self.post(path, self.inputs[path])["status"], "none")
        with self.assertRaises(HTTPError) as invalid:
            self.post("detect", b"bad upload")
        with invalid.exception as error:
            self.assertEqual(error.code, 400)
            self.assertNotIn("frame_fallback", json.load(error))
        self.app.detector.detect_scene.assert_not_called()


class SceneSessionTests(unittest.TestCase):
    def test_idle_eviction_and_capacity_give_a_returning_camera_a_fresh_baseline(self):
        scenes = LiveScenes(max_sessions=2, idle_seconds=10)
        frame = Image.new("RGB", (160, 120), "gray")
        with patch("vision.live_sorting.time.monotonic", return_value=0) as clock:
            for _ in range(4):
                scenes.observe("earliest", frame)
                _, state = scenes.observe("active", frame)
            self.assertEqual(state, "ready")
            clock.return_value = 3
            scenes.observe("new", frame)
            self.assertEqual(scenes.observe("active", frame)[1], "ready")
            self.assertEqual(scenes.observe("earliest", frame)[1], "calibrating")
            clock.return_value = 15
            self.assertEqual(scenes.observe("active", frame)[1], "calibrating")


if __name__ == "__main__":
    unittest.main()
