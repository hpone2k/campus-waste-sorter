"""Serve the campus dashboard, photo detector and live foreground sorter."""

import base64
import http.client
import io
import ipaddress
import json
import os
import re
import sys
import time
from http.server import SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, ImageOps, UnidentifiedImageError

if __package__:
    from .bin_link import BinError, BinLink
    from .sort_decision import WINDOW as DECISION_WINDOW
    from .confidence import MATERIAL_CATEGORIES
    from .campus_station import CampusStation, frame_identity
    from .wifi_pairing import PairingRefresh
    from .camera_frames import CameraFrames, CameraUnavailable, InputError
    from .inference_worker import InferenceWorker
    from .model import DEFAULT_MIN_CONFIDENCE, MODEL_NAME, MODEL_VERSION, category_thresholds, confidence_threshold
else:
    from bin_link import BinError, BinLink
    from sort_decision import WINDOW as DECISION_WINDOW
    from confidence import MATERIAL_CATEGORIES
    from campus_station import CampusStation, frame_identity
    from wifi_pairing import PairingRefresh
    from camera_frames import CameraFrames, CameraUnavailable, InputError
    from inference_worker import InferenceWorker
    from model import DEFAULT_MIN_CONFIDENCE, MODEL_NAME, MODEL_VERSION, category_thresholds, confidence_threshold

HERE = Path(__file__).resolve().parent
WEB = HERE.parent / "design-preview"
LEASE_REFRESH = PairingRefresh(HERE.parent / "Start-CameraWiFi.ps1")
sys.path.insert(0, str(HERE / ".runtime"))
MAX_IMAGE = 12 * 1024 * 1024
PORT = 8765
CAMERA_CONFIG = HERE / ".runtime" / "wifi-camera.json"
# Fields accepted for each dashboard gate-calibration step.
CALIBRATION_FIELDS = {
    "calibrate_start": {"op", "channel"},
    "calibrate_preview": {"op", "degrees"},
    "calibrate_save": {"op", "home", "open"},
    "calibrate_cancel": {"op"},
    "test_gate": {"op", "channel"},
}

LOCAL_HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
LAN_NETWORKS = tuple(ipaddress.ip_network(block) for block in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"
))


def camera_endpoint(address):
    if not isinstance(address, str):
        raise InputError("Enter the camera's local HTTP address.")
    try:
        url = urlsplit(address.strip())
        ip = ipaddress.IPv4Address(url.hostname or "")
        port = 80 if url.port is None else url.port
    except ValueError:
        raise InputError("Use the camera's numeric Wi-Fi IP address.") from None
    if (url.scheme != "http" or not port or url.username is not None or url.password is not None
            or not any(ip in net for net in LAN_NETWORKS)):
        raise InputError("Use the camera's local Wi-Fi HTTP address.")
    path = url.path if url.path not in ("", "/") else "/capture"
    if url.query:
        path += "?" + url.query
    return str(ip), port, path


def paired_camera_url():
    # The setup helper records the camera address after a successful capture.
    try:
        config = json.loads(CAMERA_CONFIG.read_text(encoding="utf-8-sig"))
        host, port, path = camera_endpoint(config["url"])
    except (OSError, ValueError, InputError, TypeError, KeyError):
        return None
    authority = host if port == 80 else f"{host}:{port}"
    return f"http://{authority}{path}"


def read_camera_response(response):
    """Return the JPEG and whether the whole HTTP response was safely consumed."""
    if response.status in (408, 429, 502, 503, 504):
        raise CameraUnavailable("The Wi-Fi camera is busy or starting up. Try again in a moment.")
    if response.status != 200:
        raise InputError(f"The camera returned HTTP {response.status}. Check its capture or stream address.")
    kind = response.getheader("Content-Type", "").lower()
    if "text/html" in kind:
        raise InputError("This address opens a web page. Use /capture or the MJPEG stream endpoint.")
    if kind.split(";")[0].strip() == "image/jpeg" and response.length is not None:
        # A known length includes the complete snapshot even when an EXIF thumbnail
        # contains a second JPEG end marker.
        if not 4 <= response.length <= MAX_IMAGE:
            raise InputError("The camera advertised an invalid JPEG size.")
        expected = response.length
        data = bytearray()
        deadline = time.monotonic() + 8
        while len(data) < expected and time.monotonic() < deadline:
            chunk = response.read1(min(32 * 1024, expected - len(data)))
            if not chunk:
                break
            data.extend(chunk)
        if len(data) != expected:
            raise CameraUnavailable("The Wi-Fi camera did not finish its JPEG in time.")
        picture = bytes(data)
        if picture.startswith(b"\xff\xd8") and picture.endswith(b"\xff\xd9"):
            return picture, not response.will_close
        raise CameraUnavailable("The Wi-Fi camera sent an incomplete frame.")
    data = bytearray()
    start = -1
    deadline = time.monotonic() + 8
    while len(data) < MAX_IMAGE and time.monotonic() < deadline:
        chunk = response.read1(min(32 * 1024, MAX_IMAGE - len(data)))
        if not chunk:
            break
        prev = len(data)
        data.extend(chunk)
        if start < 0:
            start = data.find(b"\xff\xd8", max(0, prev - 1))
        if start >= 0:
            end = data.find(b"\xff\xd9", max(start + 2, prev - 1))
            if end >= 0:
                return bytes(data[start:end + 2]), False
    raise CameraUnavailable("The Wi-Fi camera did not send a complete frame.")


class CameraJPEG(bytes):
    """A JPEG with the capture identifier supplied by the camera."""


class WifiSnapshots:
    """One connection used and retired by the same sequential capture worker."""

    def __init__(self):
        self.conn = None
        self.endpoint = None

    def close(self):
        if self.conn is not None:
            self.conn.close()
        self.conn = self.endpoint = None

    def read(self, address):
        try:
            endpoint = camera_endpoint(address)
        except InputError:
            self.close()
            raise
        reused = self.conn is not None and endpoint == self.endpoint
        if not reused:
            self.close()
        host, port, path = endpoint
        while True:
            if self.conn is None:
                self.conn = http.client.HTTPConnection(host, port, timeout=4)
                self.endpoint = endpoint
            try:
                self.conn.request("GET", path, headers={"Accept": "image/jpeg, multipart/x-mixed-replace"})
                with self.conn.getresponse() as response:
                    picture, keep = read_camera_response(response)
                    picture = CameraJPEG(picture)
                    picture.received_at = time.monotonic()
                    frame_id = response.getheader("X-Frame-Id")
                    if isinstance(frame_id, str) and re.fullmatch(r"[a-zA-Z0-9:_-]{1,96}", frame_id):
                        picture.frame_id = frame_id
                if not keep:
                    self.close()
                return picture
            except (OSError, http.client.HTTPException) as exc:
                self.close()
                if reused:
                    # The board may have silently retired a previously good socket.
                    reused = False
                    continue
                raise CameraUnavailable("Camera unavailable. Check power, address and the laptop's Wi-Fi connection.") from exc
            except Exception:
                self.close()
                raise


def camera_frame(address):
    """Fetch one frame for callers that do not own a continuing capture session."""
    snapshots = WifiSnapshots()
    try:
        return snapshots.read(address)
    finally:
        snapshots.close()


def load_frame(raw):
    try:
        with Image.open(io.BytesIO(raw), formats=("JPEG", "PNG", "WEBP", "BMP")) as image:
            if image.width * image.height > 24_000_000:
                raise InputError("Choose a photo under 24 megapixels.")
            image.thumbnail((1280, 1280))
            return ImageOps.exif_transpose(image).convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise InputError("Choose a readable JPEG, PNG, BMP or WebP image.") from exc


def load_camera_frame(raw):
    try:
        return load_frame(raw)
    except InputError as exc:
        raise CameraUnavailable("The camera supplied an unreadable frame. Retrying will request a fresh image.") from exc


def capture(kind, address):
    if kind == "wifi":
        return camera_frame(address)
    if __package__:
        from .usb_camera import read_jpeg
    else:
        from usb_camera import read_jpeg
    try:
        return read_jpeg(address)
    except (RuntimeError, OSError) as exc:
        raise CameraUnavailable(str(exc)) from exc
    except ValueError as exc:
        raise InputError(str(exc)) from exc


def category_confidence_header(raw, fallback, parse_settings=category_thresholds):
    """Decode X-Category-Confidence for this frame; missing keys inherit X-Min-Confidence."""
    if raw is None:
        return parse_settings(fallback)

    def unique_categories(pairs):
        values = dict(pairs)
        if len(values) != len(pairs):
            raise ValueError("Specify each confidence category once.")
        return values

    try:
        settings = json.loads(raw, object_pairs_hook=unique_categories)
    except (json.JSONDecodeError, RecursionError):
        raise ValueError("X-Category-Confidence must be a JSON object of numeric settings.") from None
    if not isinstance(settings, dict):
        raise ValueError("X-Category-Confidence must be a JSON object of numeric settings.")
    return parse_settings(fallback, settings)


class Handler(SimpleHTTPRequestHandler):
    threshold_parser = staticmethod(category_thresholds)
    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".webp": "image/webp",
        ".woff2": "font/woff2",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB), **kwargs)

    def log_request(self, code="-", size="-"):
        # Keep camera connection errors in the log without writing a line per frame.
        if code == 200 and self.path in ("/api/usb", "/api/camera"):
            return
        super().log_request(code, size)

    def reply(self, status, value):
        body = json.dumps(value, allow_nan=False).encode()
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass  # The browser cancelled this response (also possible on an error reply).

    def hardware_post(self):
        station = getattr(self.server, "station", None)
        if station is None:
            return self.reply(503, {"error": "Controller service unavailable."})
        try:
            if self.headers.get_content_type() != "application/json":
                return self.reply(415, {"error": "Send a JSON object."})
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8192:
                return self.reply(413, {"error": "Missing or oversized controller request."})
            def invalid_constant(value):
                raise ValueError("Invalid JSON number.")
            data = json.loads(self.rfile.read(length), parse_constant=invalid_constant)
            if not isinstance(data, dict):
                raise ValueError("Send a JSON object.")
            request_id = data.pop("request_id", None)
            if self.path == "/api/hardware/pair":
                reply = station.link.pair(data.get("address"), data.get("token"))
            elif self.path == "/api/hardware/action" and data.get("op") == "set_service":
                # Take a gate out of service (it never moves) or return it. Saved on the controller.
                if set(data) != {"op", "channel", "in_service"}:
                    raise ValueError("Send a channel and in_service.")
                if type(data["channel"]) is not int or not 0 <= data["channel"] <= 3:
                    raise ValueError("Select one of the four gates.")
                if type(data["in_service"]) is not bool:
                    raise ValueError("in_service must be true or false.")
                if not request_id:
                    raise ValueError("Include the unique request ID for this change.")
                reply = station.link.action(data, request_id)
            elif self.path == "/api/hardware/action" and data.get("op") in CALIBRATION_FIELDS:
                # Dashboard gate calibrator. The controller enforces travel limits and
                # pauses sorting while a calibration session is open.
                op = data["op"]
                if set(data) != CALIBRATION_FIELDS[op]:
                    raise ValueError("Send only the fields for this calibration step.")
                for field in CALIBRATION_FIELDS[op] - {"op"}:
                    limit = 3 if field == "channel" else 180
                    if type(data[field]) is not int or not 0 <= data[field] <= limit:
                        raise ValueError("Use a channel 0-3 and whole angles 0-180.")
                # Live previews are idempotent; motion-ending steps keep a replay receipt.
                needs_receipt = op in ("calibrate_save", "test_gate")
                if needs_receipt and not request_id:
                    raise ValueError("Include the unique request ID for this step.")
                reply = station.link.action(data, request_id if needs_receipt else None)
            elif self.path == "/api/hardware/action":
                if data.get("op") not in ("assign_servo", "assign_level"):
                    raise ValueError("Only gate and ultrasonic material assignments can be changed here.")
                if set(data) != {"op", "channel", "material"}:
                    raise ValueError("Send an assignment with a channel and material.")
                if type(data["channel"]) is not int or not 0 <= data["channel"] <= 3:
                    raise ValueError("Select one of the four channels.")
                if data["material"] is not None and data["material"] not in MATERIAL_CATEGORIES:
                    raise ValueError("Select Metal, Plastic, Paper, General waste, or Unassigned.")
                if not request_id:
                    raise ValueError("Include the unique request ID for this assignment.")
                reply = station.link.action(data, request_id)
            elif self.path == "/api/hardware/vision-settings":
                limits = data.get("category_confidence")
                if not isinstance(limits, dict) or set(limits) != set(MATERIAL_CATEGORIES):
                    raise ValueError("Send a confidence setting for each of the four materials.")
                reply = station.link.settings(category_thresholds(DEFAULT_MIN_CONFIDENCE, limits))
            elif self.path == "/api/hardware/reset-background":
                reply = station.reset_background()
            elif self.path == "/api/hardware/reset-stats":
                reply = station.stats.reset()
                try:
                    # The bin's LCD statistics page keeps its own counts on the controller.
                    station.link.action({"op": "reset_counts"})
                except BinError as exc:
                    reply = dict(reply, controller_error=f"Bin display counts not reset: {exc}")
            else:
                return self.reply(404, {"error": "Unknown controller endpoint."})
            return self.reply(200, reply)
        except BinError as exc:
            return self.reply(exc.status, {"error": str(exc)})
        except (ValueError, TypeError, RecursionError) as exc:
            return self.reply(400, {"error": str(exc)})

    def do_GET(self):
        if self.path == "/api/hardware":
            if self.headers.get("Host") not in LOCAL_HOSTS:
                return self.reply(403, {"error": "Open the local dashboard."})
            station = getattr(self.server, "station", None)
            if not station:
                return self.reply(503, {"error": "Controller service unavailable."})
            return self.reply(200, station.snapshot())
        if self.path == "/api/wifi-camera":
            if self.headers.get("Host") not in LOCAL_HOSTS:
                return self.reply(403, {"error": "Open the local dashboard to use the paired camera."})
            return self.reply(200, {"url": paired_camera_url()})
        if self.path == "/api/health":
            urls = [f"http://127.0.0.1:{self.server.server_port}"]
            online = getattr(self.server, "hotspot_online", None)
            if online is not None and online.is_set():
                urls.append(f"http://{self.server.hotspot_address}:{self.server.server_port}")
            return self.reply(200, {"service": "campus-waste-vision", "model": MODEL_NAME, "model_version": MODEL_VERSION,
                                   "live_background": hasattr(self.server, "live_scenes"),
                                   "sort_protocol": 1 if getattr(self.server, "station", None) else None,
                                   "confirmation_ms": round(DECISION_WINDOW * 1000),
                                   "device": str(self.server.detector.device), "dashboard_urls": urls})
        return super().do_GET()

    def do_POST(self):
        host = self.headers.get("Host", "")
        if host not in LOCAL_HOSTS or self.headers.get("Origin") not in (None, "http://" + host):
            return self.reply(403, {"error": "Open the dashboard at its laptop or camera hotspot address."})
        if self.path.startswith("/api/hardware/"):
            return self.hardware_post()
        if self.path not in ("/api/detect", "/api/camera", "/api/usb"):
            return self.reply(404, {"error": "Unknown endpoint."})
        slot_held = False
        station_frame = False
        try:
            minimum = confidence_threshold(self.headers.get("X-Min-Confidence", DEFAULT_MIN_CONFIDENCE))
            if len(self.headers.get_all("X-Category-Confidence", ())) > 1:
                raise InputError("Send one X-Category-Confidence header per frame.")
            thresholds = category_confidence_header(self.headers.get("X-Category-Confidence"), minimum,
                                                   self.threshold_parser)
            length = int(self.headers.get("Content-Length", "0"))
            limit = MAX_IMAGE if self.path == "/api/detect" else 2048
            if length < 1 or length > limit:
                return self.reply(413, {"error": "Empty or oversized input. Maximum image size is 12 MB."})
            if self.path == "/api/detect":
                # Bound concurrent large uploads. Cached camera readers need no inference slot.
                slot_held = self.server.frame_slot.acquire(timeout=2)
                if not slot_held:
                    return self.reply(429, {"error": "An image is already processing. Try again shortly."})
            raw = self.rfile.read(length)
            live_key = None
            live_fields = {}
            preview_reason = "preview_input"
            if self.path != "/api/detect":
                payload = json.loads(raw)
                if not isinstance(payload, dict):
                    raise InputError("Invalid camera settings.")
                session = payload.get("scene_session", "")
                if not isinstance(session, str) or not re.fullmatch(r"[A-Za-z0-9_-]{0,80}", session):
                    raise InputError("Invalid camera session. Restart the live camera.")
                if self.path == "/api/camera":
                    address = payload.get("url")
                    if not isinstance(address, str):
                        raise InputError("Enter the camera's local HTTP address.")
                    endpoint = camera_endpoint(address)
                    peer = self.client_address[0]
                    if not ipaddress.ip_address(peer).is_loopback and peer != self.connection.getsockname()[0]:
                        paired = paired_camera_url()
                        if not paired or camera_endpoint(paired) != endpoint:
                            return self.reply(403, {"error": "Use the camera address paired on the laptop."})
                    live_key = ("wifi", endpoint, peer, session)
                    station = getattr(self.server, "station", None)
                    paired = paired_camera_url() if station else None
                    if paired and endpoint == camera_endpoint(paired):
                        if station.link.snapshot()["paired"]:
                            station_frame = True
                            return self.reply(200, station.live_frame(live_key))
                        preview_reason = "controller_unpaired"
                    raw = self.server.wifi_frames.take(("wifi", address.strip()))
                else:
                    port = payload.get("port", "")
                    if not isinstance(port, str) or not re.fullmatch(r"COM[1-9]\d{0,2}", port):
                        raise InputError("Enter the camera's serial port, such as COM5.")
                    live_key = ("usb", port, self.client_address[0], session)
                    raw = self.server.usb_frames.take(("usb", port))
            captured = getattr(raw, "received_at", time.monotonic())
            if live_key is not None:
                slot_held = self.server.frame_slot.acquire(timeout=2)
                if not slot_held:
                    return self.reply(429, {"error": "An image is already processing. Try again shortly."})
            frame = load_frame(raw) if self.path == "/api/detect" else load_camera_frame(raw)
            # Keep browser decoders and JPEG re-encoding out of the angle comparison.
            if self.path == "/api/detect":
                turns = self.headers.get("X-Photo-Quarter-Turns", "0")
                if turns not in ("0", "1", "2", "3"):
                    raise InputError("Photo rotation must be 0, 1, 2 or 3 clockwise quarter turns.")
                if turns != "0":
                    rotations = (Image.Transpose.ROTATE_270, Image.Transpose.ROTATE_180, Image.Transpose.ROTATE_90)
                    frame = frame.transpose(rotations[int(turns) - 1])
            start = time.monotonic()
            if live_key is None:
                detections, status = self.server.detector.detect_scene(frame, min_confidence=minimum,
                                                                       category_confidence=thresholds)
            else:
                detections, status, state = self.server.live_scenes.detect(
                    live_key, frame, self.server.detector, minimum, thresholds)
                live_fields["live_scene"] = state
                live_fields["sorting"] = self.server.live_scenes.preview_vote(
                    live_key, state, detections, thresholds, frame_identity(raw), captured, preview_reason)
            elapsed = round((time.monotonic() - start) * 1000)
            # USB firmware sends native, upright VGA/QVGA JPEGs. Return exactly
            # the frame analyzed, without encoding it a second time.
            if self.path == "/api/usb":
                jpeg = raw
            else:
                encoded = io.BytesIO()
                frame.save(encoded, "JPEG", quality=90)
                jpeg = encoded.getvalue()
            self.server.frame_slot.release()
            slot_held = False
            self.reply(200, {
                "image": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode(),
                "detections": detections, "status": status, "min_confidence": minimum, "category_confidence": thresholds,
                "elapsed_ms": elapsed, "model": MODEL_NAME, "model_version": MODEL_VERSION,
                **live_fields,
            })
        except CameraUnavailable as exc:
            if self.path == "/api/camera" and not station_frame and paired_camera_url() == address.strip():
                LEASE_REFRESH.request()
            self.reply(503, {"error": str(exc)})
        except (InputError, ValueError) as exc:
            self.reply(400, {"error": str(exc)})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception:
            import traceback
            traceback.print_exc()
            self.reply(500, {"error": "Vision test failed. Check the local server log."})
        finally:
            if slot_held:
                self.server.frame_slot.release()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--controller-config", type=Path, default=Path(os.environ.get(
        "LOCALAPPDATA", str(HERE / ".runtime"))) / "CampusWasteVision" / "controller.json")
    parser.add_argument("--camera-config", type=Path, default=CAMERA_CONFIG)
    if __package__:
        from .dashboard_network import hotspot_address, serve_dashboard
        from .model import WasteDetector
    else:
        from dashboard_network import hotspot_address, serve_dashboard
        from model import WasteDetector
    parser.add_argument("--hotspot-address", type=hotspot_address, help="Laptop IPv4 address on the camera hotspot")
    args = parser.parse_args()
    default_camera_config = args.camera_config == CAMERA_CONFIG
    CAMERA_CONFIG = args.camera_config
    LOCAL_HOSTS = {f"127.0.0.1:{args.port}", f"localhost:{args.port}"}
    if args.hotspot_address:
        LOCAL_HOSTS.add(f"{args.hotspot_address}:{args.port}")
    with InferenceWorker(WasteDetector) as detector:
        snapshots = WifiSnapshots()
        wifi = CameraFrames(lambda _kind, address: snapshots.read(address), on_idle=snapshots.close)
        usb = CameraFrames(capture)
        station = CampusStation(BinLink(args.controller_config), detector, wifi, load_camera_frame,
                                paired_camera_url, LEASE_REFRESH.request if default_camera_config else lambda: None,
                                dict(model=MODEL_NAME, model_version=MODEL_VERSION),
                                stats_path=HERE / ".runtime" / "sort-stats.json")
        station.start()
        try:
            serve_dashboard(Handler, args.port, args.hotspot_address, detector, wifi, usb, station)
        finally:
            station.close()
            wifi.close()
            usb.close()
