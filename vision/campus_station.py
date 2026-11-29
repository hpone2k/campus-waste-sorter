"""One autonomous B01 camera loop and one source of gate commands for every browser."""

import base64
import hashlib
import logging
import threading
import time
from collections import OrderedDict, deque

if __package__:
    from .bin_link import BinError
    from .camera_frames import CameraUnavailable, InputError
    from .confidence import DEFAULT_MIN_CONFIDENCE, material_thresholds
    from .live_sorting import LiveScenes
    from .sort_decision import MAX_GAP, SortDecision, preview_report, report
    from .sort_stats import SortStats
else:
    from bin_link import BinError
    from camera_frames import CameraUnavailable, InputError
    from confidence import DEFAULT_MIN_CONFIDENCE, material_thresholds
    from live_sorting import LiveScenes
    from sort_decision import MAX_GAP, SortDecision, preview_report, report
    from sort_stats import SortStats


def frame_identity(jpeg):
    # Older paired cameras still produce independent noisy sensor frames. A
    # replayed identical JPEG cannot advance a four-second vote.
    return getattr(jpeg, "frame_id", None) or hashlib.blake2s(jpeg, digest_size=16).digest()


class CampusStation:
    def __init__(self, link, detector, camera, decode, camera_url, refresh_camera, model_info, stats_path=None):
        self.link, self.detector, self.camera = link, detector, camera
        self.stats = SortStats(stats_path)
        self.frame_times = deque(maxlen=20)
        self.inference_ms = None
        self.decode, self.camera_url = decode, camera_url
        self.refresh_camera, self.model_info = refresh_camera, model_info
        self.condition = threading.Condition()
        self.decision_lock = threading.Lock()
        self.stop_event = threading.Event()
        self.decision = SortDecision()
        self.preview_decision = SortDecision()
        self.scenes = LiveScenes()
        self.source = None
        self.generation = None
        self.reset_count = 0
        self.processed_reset = 0
        self.frame = None
        self.frame_time = 0
        self.number = 0
        self.recent_ids = OrderedDict()
        self.cursors = OrderedDict()
        self.camera_error = None
        self.last_display = None
        self.display_request = None
        self.drop_id = None
        self.require_clear = False
        self.thread = threading.Thread(target=self._run, name="campus-physical-sorter", daemon=True)
        self.poller = threading.Thread(target=self._poll, name="campus-bin-telemetry", daemon=True)

    def start(self):
        self.poller.start()
        self.thread.start()

    def _push_camera_url(self):
        """Tell the controller where the camera is, for its touch-screen live view."""
        controller = self.link.snapshot()
        board = controller.get("status") or {}
        if not controller["online"] or "camera_url" not in board:
            return  # Offline, or firmware without a live camera page.
        try:
            url = self.camera_url()
        except Exception:
            return
        if isinstance(url, str) and url and board.get("camera_url") != url:
            try:
                self.link.action({"op": "set_camera", "url": url})
            except BinError:
                pass  # Retried on the next poll.

    def _poll(self):
        while not self.stop_event.is_set():
            self.link.refresh()
            self._push_camera_url()
            with self.condition:
                display = self.display_request
                self.display_request = None
            if display:
                name, generation = display
                try:
                    self.link.action({"op": "display", "value": name}, generation=generation)
                except BinError:
                    # The camera loop observes connection/mode changes through
                    # telemetry. Losing an LCD update cannot invalidate its JPEG.
                    pass
            self.stop_event.wait(1)

    def close(self):
        self.stop_event.set()
        with self.condition:
            self.condition.notify_all()
        if self.thread.is_alive():
            self.thread.join(15)
        if self.poller.is_alive():
            self.poller.join(4)

    def snapshot(self):
        state = self.link.snapshot()
        with self.condition:
            state["sort"] = (
                self.frame["sorting"]
                if self.frame and not self.camera_error
                else report("ready", self.camera_error or "Waiting for the paired camera.")
            )
            state["camera_error"] = self.camera_error
            times = list(self.frame_times)
            fresh = times and time.monotonic() - times[-1] < 5
            state["camera_fps"] = round((len(times) - 1) / (times[-1] - times[0]), 2) if fresh and len(times) > 2 and times[-1] > times[0] else None
            state["inference_ms"] = self.inference_ms if fresh else None
        state["stats"] = self.stats.snapshot()
        return state

    def reset_background(self):
        # Acknowledging a reset fences earlier decisions, including an in-flight drop.
        with self.decision_lock, self.condition:
            self.reset_count += 1
            self.frame = None
            self.display_request = None
            self.condition.notify_all()
        return {"ok": True}

    def live_frame(self, key):
        # The Wi-Fi snapshot socket tolerates a four-second read. Let a viewer
        # wait through that read while keeping the age limit on delivered frames.
        deadline = time.monotonic() + 5
        with self.condition:
            last = self.cursors.get(key, -1)
            while not (self.frame and self.number != last and time.monotonic() - self.frame_time < 2):
                if self.camera_error or self.stop_event.is_set() or time.monotonic() >= deadline:
                    raise CameraUnavailable(self.camera_error or "Waiting for the next station frame.")
                self.condition.wait(max(0, deadline - time.monotonic()))
            self.cursors[key] = self.number
            self.cursors.move_to_end(key)
            if len(self.cursors) > 64:
                self.cursors.popitem(last=False)
            return self.frame

    def _lcd(self, name, generation):
        if self.last_display != name:
            self.last_display = name
            with self.condition:
                self.display_request = (name, generation)

    def _outcome(self, scene, items, captured, controller, generation):
        board = controller["status"] or {}
        gate_idle = board.get("gate") == "idle"
        if not controller["online"] or board.get("mode") != "auto":
            self.require_clear = True
            self.decision.interrupt()
            reason = "controller_offline"
            if controller["online"]:
                if board.get("gate_test_menu"):
                    reason = "motor_test"
                elif board.get("configuration_source") == "arduino" and not board.get("angle_calibration"):
                    reason = "assignment_setup"
                else:
                    reason = "calibration"
            return preview_report(self.preview_decision.update(scene, items, captured), reason)
        if self.require_clear:
            if scene == "ready" and not items and gate_idle:
                self.require_clear = False
                self.decision = SortDecision()
            else:
                return report("blocked", "Clear the sorting area to resume.")
        if not gate_idle and self.decision.latched is None:
            self.decision.interrupt()
            return report("blocked", "Waiting for the gate to close.")
        already_latched = self.decision.latched is not None
        result = self.decision.update(scene, items, captured, gate_idle=gate_idle)
        if (
            already_latched
            and result["actuated"]
            and gate_idle
            and self.drop_id
            and board.get("last_closed_id") == self.drop_id
        ):
            result = dict(result, message="Gate return cycle complete. Clear the sorting area.")
            self.decision.delivery(result)
        if result["phase"] == "confirmed" and not already_latched:
            material = result["material"]
            with self.condition:
                self.display_request = None
            try:
                command = {"op": "drop", "material": material}
                if board.get("configuration_source") == "arduino":
                    command["routing_revision"] = board["routing_revision"]
                reply = self.link.action(command, generation=generation, deadline=captured + MAX_GAP)
                self.drop_id = reply["id"]
                destination = reply.get("destination")
                if destination not in (material, "General waste"):
                    raise BinError("Gate acknowledgment contained an unknown destination.")
                message = (
                    f"{material} full · Routed to {destination}."
                    if destination != material
                    else f"Routing to {destination}."
                )
                result = report(
                    "confirmed", message, material=material, destination=destination, actuated=True
                )
            except BinError as exc:
                result = report("blocked", str(exc), material=material)
            servos = (board.get("settings") or {}).get("servos") or []
            target = result["destination"] or material
            motor = next((i + 1 for i, s in enumerate(servos) if isinstance(s, dict) and s.get("material") == target), None)
            self.stats.record(material, result["destination"], motor, result["actuated"], result["message"])
            self.last_display = None
            self.decision.delivery(result)
        elif gate_idle and not already_latched:
            display = {
                "ready": "Ready",
                "calibrating": "Ready",
                "multiple": "Review",
                "checking": "Checking",
            }.get(result["phase"])
            if display:
                self._lcd(display, generation)
        return result

    def _tick(self, address, controller):
        generation = controller["generation"]
        with self.condition:
            reset = self.reset_count
        if self.source != address or reset != self.processed_reset:
            self.source, self.processed_reset = address, reset
            self.scenes = LiveScenes()
            self.recent_ids.clear()
            self.preview_decision = SortDecision()
            self.decision.interrupt()
            self.require_clear = True
            self.last_display = None
        if self.generation != generation:
            self.generation = generation
            self.preview_decision = SortDecision()
            self.decision.interrupt()
            self.require_clear = True
            self.last_display = None

        raw = self.camera.take(("wifi", address))
        captured = getattr(raw, "received_at", time.monotonic())
        identity = frame_identity(raw)
        if identity in self.recent_ids:
            if time.monotonic() - self.frame_time > MAX_GAP:
                raise CameraUnavailable("Waiting for a fresh camera image.")
            return
        self.recent_ids[identity] = True
        if len(self.recent_ids) > 128:
            self.recent_ids.popitem(last=False)
        frame = self.decode(raw)
        limits = material_thresholds(category_confidence=controller["vision_settings"])
        items, status, scene = self.scenes.detect("B01", frame, self.detector, DEFAULT_MIN_CONFIDENCE, limits)
        with self.decision_lock:
            if (reset != self.reset_count or self.stop_event.is_set()
                    or self.link.snapshot()["generation"] != generation):
                return
            sorting = self._outcome(scene, items, captured, controller, generation)
            result = dict(
                self.model_info,
                detections=items,
                status=status,
                live_scene=scene,
                sorting=sorting,
                min_confidence=DEFAULT_MIN_CONFIDENCE,
                category_confidence=limits,
                image="data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii"),
                elapsed_ms=round(1000 * (time.monotonic() - captured)),
            )
            with self.condition:
                self.frame = result
                self.number += 1
                self.frame_time = captured
                self.frame_times.append(captured)
                self.inference_ms = result["elapsed_ms"]
                self.camera_error = None
                self.condition.notify_all()

    def _failure(self, text):
        self.decision.interrupt()
        self.preview_decision = SortDecision()
        with self.condition:
            self.camera_error = text
            self.frame = None
            self.condition.notify_all()
        if self.last_display in ("Checking", "Review"):
            self._lcd("Ready", self.generation)

    def _run(self):
        while not self.stop_event.is_set():
            delay = 0.07
            try:
                controller = self.link.snapshot()
                if not controller["paired"]:
                    self.stop_event.wait(0.4)
                    continue
                address = self.camera_url()
                if not address:
                    raise CameraUnavailable("No Wi-Fi camera is paired with the laptop.")
                self._tick(address, controller)
            except (CameraUnavailable, InputError) as exc:
                self._failure(str(exc))
                self.refresh_camera()
                delay = 0.7
            except BinError as exc:
                self._failure(str(exc))
                delay = 0.7
            except Exception:
                logging.exception("Physical bin loop failed")
                self._failure("The station is waiting for a valid frame and controller status.")
                delay = 1
            self.stop_event.wait(delay)
