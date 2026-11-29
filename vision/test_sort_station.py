"""Short camera decisions and controller delivery without a physical gate."""

import json
import http.client
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

from vision.bin_link import BinError, BinLink, controller_address
from vision.campus_station import CampusStation, frame_identity
from vision.live_sorting import LiveScenes
from vision.sort_decision import WINDOW, SortDecision

WINDOW_MS = round(WINDOW * 1000)


def item(material="Metal", box=(0.3, 0.3, 0.7, 0.8)):
    return {"category": material, "box": box}


class VoteTests(unittest.TestCase):
    def test_time_majority_outweighs_burst_of_frames(self):
        vote = SortDecision()
        scale = WINDOW / 4  # Metal for 57.5% of the window, then a fast burst of Paper frames.
        for stamp in (0, 0.5, 1, 1.5, 2, 2.3):
            self.assertEqual(vote.update("foreground", [item()], stamp * scale)["phase"], "checking")
        for n in range(235, 400):
            vote.update("foreground", [item("Paper")], n / 100 * scale)
        self.assertEqual(vote.update("foreground", [item("Paper")], 4 * scale)["material"], "Metal")

    def test_tie_and_supported_unknown_go_to_general(self):
        # Half the window Paper and half Plastic is a tie; an unknown majority also goes to General waste.
        steps = [n * WINDOW / 8 for n in range(9)]
        for pick in (lambda t: "Paper" if t < WINDOW / 2 else "Plastic", lambda t: "General waste"):
            vote = SortDecision()
            for t in steps:
                result = vote.update("foreground", [item(pick(t))], t)
            self.assertEqual(result["material"], "General waste")

    def test_interrupted_or_moving_target_needs_new_window(self):
        for state, objects in (
            ("ready", []),
            ("foreground", []),
            ("foreground", [item(), item()]),
            ("recalibrating", []),
            ("foreground", [item(box=(0.05, 0.02, 0.1, 0.08))]),
        ):
            with self.subTest(state=state, objects=objects):
                vote = SortDecision()
                for t in range(int(WINDOW)):
                    vote.update("foreground", [item()], t)
                vote.update(state, objects, WINDOW - 0.5)
                result = vote.update("foreground", [item()], WINDOW)
                self.assertEqual((result["phase"], result["remaining_ms"]), ("checking", WINDOW_MS))
        self.assertEqual(vote.update("foreground", [item()], 8)["remaining_ms"], WINDOW_MS)

    def test_held_item_and_busy_gate_do_not_rearm(self):
        vote = SortDecision()
        for t in range(5):
            vote.update("foreground", [item()], t)
        for t in (5, 6, 7):
            self.assertEqual(vote.update("foreground", [item("Paper")], t)["material"], "Metal")
        for t in (8, 9):
            self.assertEqual(vote.update("ready", [], t, gate_idle=False)["phase"], "confirmed")
        self.assertEqual(vote.update("ready", [], 10)["phase"], "confirmed")
        self.assertEqual(vote.update("ready", [], 10.6)["phase"], "ready")

    def test_preview_duplicate_cannot_advance_or_actuate(self):
        sessions = LiveScenes()
        limits = {"Metal": 0.4}
        for stamp in range(8):
            state = sessions.preview_vote("usb", "foreground", [item()], limits, b"same", stamp)
        self.assertEqual((state["phase"], state["remaining_ms"]), ("checking", WINDOW_MS))
        for stamp in range(10, 15):
            state = sessions.preview_vote("usb", "foreground", [item()], limits, stamp, stamp)
        self.assertTrue(state["material"] == "Metal" and not state["actuated"])
        self.assertEqual(
            sessions.preview_vote("usb", "foreground", [item()], {"Metal": 0.5}, 20, 15)["remaining_ms"], WINDOW_MS
        )

    def test_native_frame_id_wins_over_jpeg_fallback(self):
        from vision.server import CameraJPEG

        first, second = CameraJPEG(b"old content"), CameraJPEG(b"new content")
        first.frame_id = second.frame_id = "same-capture"
        self.assertEqual(frame_identity(first), frame_identity(second))
        self.assertNotEqual(frame_identity(bytes(first)), frame_identity(bytes(second)))


class ControllerTests(unittest.TestCase):
    def setUp(self):
        # These sequences step in whole seconds around a 4 s window. VoteTests cover the configured length.
        window = patch("vision.sort_decision.WINDOW", 4.0)
        window.start()
        self.addCleanup(window.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.config = Path(temp.name) / "controller.json"
        self.board = dict(
            device="campus-bin-s3",
            protocol=1,
            boot="abc",
            mode="auto",
            last_seq=500,
            gate="idle",
            last_id=None,
            last_destination=None,
            telemetry={},
            settings={},
        )
        self.calls = []
        self.down = self.lose_ack = False
        self.link = BinLink(self.config, self.exchange)
        self.link.pair("192.168.1.7", "test-key")

    def exchange(self, address, key, path, command=None):
        if self.down:
            raise BinError("Offline", 503)
        self.assertEqual(key, "test-key")
        if path == "/api/status":
            return self.board.copy()
        self.calls.append(command)
        self.assertEqual(command["boot"], self.board["boot"])
        seq = int(command["id"].split("-")[0])
        self.assertGreater(seq, self.board["last_seq"])
        self.board["last_seq"] = seq
        ack = {"ok": True, "id": command["id"]}
        if command["op"] == "drop":
            if (self.board.get("configuration_source") == "arduino" and
                    command.get("routing_revision") != self.board["routing_revision"]):
                raise BinError("The compartment assignments changed.")
            target = "General waste" if command["material"] == "Plastic" else command["material"]
            self.board.update(last_id=command["id"], last_destination=target, gate="open")
            if self.lose_ack:
                raise BinError("Ack lost", 503)
            ack["destination"] = target
        return ack

    def test_dashboard_waits_for_a_fresh_frame_across_a_wifi_delay(self):
        station = CampusStation(self.link, Mock(), Mock(), Mock(), Mock(), Mock(), {})
        station.frame = {"image": "old"}
        station.frame_time = 1
        clock = [10.0]

        def await_camera(timeout):
            clock[0] += min(timeout, 12.6 - clock[0])
            if clock[0] >= 12.6:
                station.frame = {"image": "new"}
                station.frame_time = clock[0]
                station.number += 1

        with patch("vision.campus_station.time.monotonic", side_effect=lambda: clock[0]), \
             patch.object(station.condition, "wait", side_effect=await_camera):
            self.assertEqual(station.live_frame("viewer"), {"image": "new"})

    def test_pair_redacts_credentials_and_persists_confidence(self):
        self.assertNotIn("test-key", json.dumps(self.link.snapshot()))
        self.link.settings(dict(Metal=0.55))
        restarted = BinLink(self.config, self.exchange)
        self.assertEqual(restarted.snapshot()["vision_settings"]["Metal"], 0.55)
        restarted.refresh()
        self.assertTrue(restarted.snapshot()["online"])
        for value in (
            "http://127.0.0.1",
            "https://192.168.1.7",
            "http://1.1.1.1",
            "http://192.168.1.4/action",
        ):
            with self.assertRaises(BinError):
                controller_address(value)

    def test_request_retries_and_conflicting_reuse(self):
        self.board.update(configuration_source="arduino", routing_revision=1)
        self.link.refresh(force=True)
        cmd = {"op": "assign_servo", "channel": 1, "material": "Paper"}
        first = self.link.action(cmd, "browser-id")
        self.assertEqual(self.link.action(cmd, "browser-id"), first)
        restarted = BinLink(self.config, self.exchange)
        self.assertEqual(restarted.action(cmd, "browser-id"), first)
        self.assertEqual(len(self.calls), 1)
        with self.assertRaises(BinError):
            self.link.action(dict(cmd, material="Metal"), "browser-id")

    def test_stale_decision_is_blocked_at_the_command_boundary(self):
        with self.assertRaisesRegex(BinError, "expired"):
            self.link.action({"op": "drop", "material": "Paper"}, deadline=time.monotonic() - 0.01)
        self.assertFalse(self.calls)

    def test_offline_poll_does_not_block_cached_controller_or_camera_status(self):
        entered, release, read = threading.Event(), threading.Event(), threading.Event()

        def timeout(*args):
            entered.set()
            release.wait(3)
            raise BinError("Offline", 503)

        self.link.transport = timeout
        station = CampusStation(self.link, Mock(), Mock(), Mock(), Mock(), Mock(), {})
        poll = threading.Thread(target=lambda: self.link.refresh(force=True))
        poll.start()
        self.assertTrue(entered.wait(1))
        reader = threading.Thread(target=lambda: (station.snapshot(), read.set()))
        reader.start()
        try:
            self.assertTrue(read.wait(0.5), "camera status blocked on the controller socket")
        finally:
            release.set()
            reader.join(2)
            poll.join(2)
        self.assertFalse(self.link.snapshot()["online"])
        self.assertFalse(self.calls)

    def test_camera_only_votes_and_rearm_never_replay_a_held_item(self):
        for offline in (True, False):
            with self.subTest(offline=offline):
                self.board["mode"] = "auto" if offline else "calibration"
                self.board["gate"] = "idle"
                self.down = offline
                self.link.refresh(force=True)
                self.calls.clear()
                station = CampusStation(self.link, Mock(), Mock(), Mock(), Mock(), Mock(), {})
                now = time.monotonic()

                def observe(offset, scene, items):
                    state = self.link.snapshot()
                    return station._outcome(scene, items, now + offset, state, state["generation"])

                self.assertEqual(observe(0, "ready", [])["phase"], "ready")
                for i in range(4):
                    self.assertEqual(observe(i, "foreground", [item()])["phase"], "checking")
                self.assertEqual(observe(3.5, "foreground", [item(), item()])["phase"], "multiple")
                self.assertEqual(observe(4, "foreground", [])["phase"], "ready")
                for i in range(5, 9):
                    self.assertEqual(observe(i, "foreground", [item("General waste")])["phase"], "checking")
                result = observe(9, "foreground", [item("General waste")])
                self.assertEqual((result["phase"], result["material"]), ("confirmed", "General waste"))
                self.assertEqual((result["preview"], result["destination"], result["actuated"]), (True, None, False))
                self.assertEqual(result["preview_reason"], "controller_offline" if offline else "calibration")
                self.assertFalse(self.calls)
                self.assertIsNone(station.display_request)
                self.down = False
                self.board["mode"] = "auto"
                self.link.refresh(force=True)
                for i in range(10, 16):
                    self.assertEqual(observe(i, "foreground", [item()])["phase"], "blocked")
                self.assertFalse(self.calls)
                self.assertEqual(observe(16, "ready", [])["phase"], "ready")
                for i in range(17, 22):
                    result = observe(i, "foreground", [item()])
                self.assertTrue(result["actuated"])
                for i in range(22, 28):
                    observe(i, "foreground", [item()])
                self.assertEqual([c["op"] for c in self.calls], ["drop"])

    def test_camera_failure_interrupts_preview_vote(self):
        self.down = True
        self.link.refresh(force=True)
        state = self.link.snapshot()
        station = CampusStation(self.link, Mock(), Mock(), Mock(), Mock(), Mock(), {})
        for stamp in range(4):
            station._outcome("foreground", [item("Paper")], stamp, state, state["generation"])
        station._failure("Frame missing.")
        result = station._outcome("foreground", [item("Paper")], 4, state, state["generation"])
        self.assertEqual((result["remaining_ms"], result["phase"]), (4000, "checking"))  # Window pinned in setUp.
        self.assertFalse(self.calls)

    def test_browser_assignment_contract(self):
        from vision import server

        station = CampusStation(self.link, Mock(), Mock(), Mock(), Mock(), Mock(), {})
        with ThreadingHTTPServer(("127.0.0.1", 0), server.Handler) as app:
            app.station = station
            host = f"127.0.0.1:{app.server_port}"
            with patch.object(server, "LOCAL_HOSTS", {host}):
                thread = threading.Thread(target=app.serve_forever, daemon=True)
                thread.start()

                def call(path, data=None):
                    conn = http.client.HTTPConnection(host, timeout=3)
                    try:
                        conn.request(
                            "GET" if data is None else "POST",
                            "/api/hardware" + path,
                            None if data is None else json.dumps(data),
                            {"Content-Type": "application/json"},
                        )
                        reply = conn.getresponse()
                        return reply.status, json.load(reply)
                    finally:
                        conn.close()

                try:
                    assignment = dict(op="assign_servo", channel=0, material="Paper")
                    code, reply = call("/action", dict(assignment, request_id="legacy"))
                    self.assertEqual(code, 409)
                    self.assertIn("CampusBinDisplay", reply["error"])
                    self.assertFalse(self.calls)
                    self.board.update(configuration_source="arduino", routing_revision=2)
                    self.link.refresh(force=True)
                    controls = [
                        assignment,
                        dict(op="assign_level", channel=3, material="General waste"),
                        dict(op="assign_level", channel=3, material=None),
                    ]
                    for i, expected in enumerate(controls):
                        body = dict(expected, request_id=f"ui-{i}")
                        self.assertEqual(call("/action", body)[0], 200)
                        self.assertEqual(
                            {k: v for k, v in self.calls[-1].items() if k not in ("id", "boot")}, expected
                        )
                    limits = dict.fromkeys(("Plastic", "Metal", "Paper", "General waste"), 0.52)
                    self.assertEqual(call("/vision-settings", dict(category_confidence=limits))[0], 200)
                    status, snapshot = call("")
                    self.assertTrue(
                        status == 200 and snapshot["online"] and snapshot["vision_settings"] == limits
                    )
                    self.assertNotIn("test-key", json.dumps(snapshot))
                    self.assertEqual(call("/reset-background", {})[0], 200)
                    self.assertEqual(station.reset_count, 1)
                    for op in ("drop", "display", "mode", "preview", "save_home", "save_open", "test",
                               "capture_empty", "capture_full", "gas_baseline", "settings"):
                        self.assertEqual(call("/action", dict(assignment, op=op, request_id="bad"))[0], 400)
                    for extra in (dict(boot="forged"), dict(channel=4), dict(channel=True),
                                  dict(material="Glass"), dict(value=1200)):
                        self.assertEqual(call("/action", dict(assignment, **extra, request_id="bad"))[0], 400)
                    self.assertEqual(len(self.calls), len(controls))
                finally:
                    app.shutdown()
                    thread.join()

    def test_mapping_change_mid_vote_requires_clear_and_new_vote(self):
        def reassign():
            self.board["settings"] = {"servos": [{"material": "Metal"}]}
            self.board["routing_revision"] += 1

        self.assert_new_vote_after_controller_change(reassign)

    def test_local_gate_test_between_polls_requires_clear_and_new_vote(self):
        def serial_test_cycle():
            # The entire local TEST cycle happens between two status polls.
            self.board.update(gate="open", routing_revision=self.board["routing_revision"] + 1)
            self.board["gate"] = "returning"
            self.board["gate"] = "idle"

        self.assert_new_vote_after_controller_change(serial_test_cycle)

    def assert_new_vote_after_controller_change(self, change):
        self.board.update(configuration_source="arduino", routing_revision=4)
        self.link.refresh(force=True)
        station = CampusStation(self.link, Mock(), Mock(), Mock(), Mock(), Mock(), {})
        # Run the normal camera path with timestamped, unique frames and no physical hardware.
        from vision.server import CameraJPEG
        start = time.monotonic() - 14
        with patch("vision.campus_station.LiveScenes") as scenes:
            def tick(t, occupied):
                jpeg = CameraJPEG(bytes([t]))
                jpeg.received_at = start + t
                station.camera.take.return_value = jpeg
                scenes.return_value.detect.return_value = (
                    ([item()], "single", "foreground") if occupied else ([], "none", "ready")
                )
                station._tick("paired-camera", self.link.snapshot())
                return station.frame["sorting"]

            tick(0, False)
            for t in range(1, 4):
                self.assertEqual(tick(t, True)["phase"], "checking")
            change()
            self.link.refresh(force=True)
            for t in range(4, 9):
                self.assertEqual(tick(t, True)["phase"], "blocked")
            self.assertFalse(self.calls)
            tick(9, False)
            for t in range(10, 14):
                self.assertEqual(tick(t, True)["phase"], "checking")
            self.assertTrue(tick(14, True)["actuated"])
            self.assertEqual(self.calls[-1]["routing_revision"], 5)

    def test_direct_board_reassignment_between_poll_and_drop(self):
        self.board.update(configuration_source="arduino", routing_revision=4)
        self.link.refresh(force=True)
        sample = self.link.snapshot()
        station = CampusStation(self.link, Mock(), Mock(), Mock(), Mock(), Mock(), {})
        now = time.monotonic()
        for t in range(4):
            station._outcome("foreground", [item()], now - 4 + t, sample, sample["generation"])
        self.board["routing_revision"] = 5
        decision = station._outcome("foreground", [item()], now, sample, sample["generation"])
        self.assertEqual((decision["phase"], decision["actuated"], self.board["gate"]), ("blocked", False, "idle"))
        self.assertEqual(self.calls[-1]["routing_revision"], 4)

    def test_new_board_incomplete_setup_keeps_detection_in_preview(self):
        self.board.update(configuration_source="arduino", routing_revision=0, mode="calibration")
        self.link.refresh(force=True)
        sample = self.link.snapshot()
        station = CampusStation(self.link, Mock(), Mock(), Mock(), Mock(), Mock(), {})
        for stamp in range(5):
            output = station._outcome("foreground", [item()], stamp, sample, sample["generation"])
        self.assertEqual((output["material"], output["preview_reason"], output["actuated"]),
                         ("Metal", "assignment_setup", False))
        self.board["angle_calibration"] = {"channel": 1, "step": "open"}
        self.link.refresh(force=True)
        sample = self.link.snapshot()
        output = station._outcome("foreground", [item()], 5, sample, sample["generation"])
        self.assertEqual((output["preview_reason"], output["actuated"]), ("calibration", False))
        self.board.update(angle_calibration=None, gate_test_menu=True)
        self.link.refresh(force=True)
        sample = self.link.snapshot()
        output = station._outcome("foreground", [item()], 6, sample, sample["generation"])
        self.assertEqual((output["preview_reason"], output["actuated"]), ("motor_test", False))
        self.assertFalse(self.calls)

    def test_boot_change_invalidates_pending_vote_and_offline_blocks_drop(self):
        generation = self.link.generation
        self.board["boot"] = "new"
        self.link.refresh(force=True)
        with self.assertRaises(BinError):
            self.link.action({"op": "drop", "material": "Plastic"}, generation=generation)
        self.down = True
        self.link.refresh(force=True)
        self.assertFalse(self.link.snapshot()["online"])
        with self.assertRaises(BinError):
            self.link.action({"op": "drop", "material": "Plastic"})
        self.assertFalse(self.calls)

    def test_lost_ack_and_overflow_report_one_drop_and_actual_destination(self):
        self.lose_ack = True
        station = CampusStation(self.link, Mock(), Mock(), Mock(), Mock(), Mock(), {})
        now = time.monotonic()
        for t in range(5):
            result = station._outcome(
                "foreground", [item("Plastic")], now - 4 + t, self.link.snapshot(), self.link.generation
            )
        self.assertEqual(
            (result["material"], result["destination"], result["actuated"]),
            ("Plastic", "General waste", True),
        )
        station._outcome("foreground", [item("Plastic")], now, self.link.snapshot(), self.link.generation)
        self.assertEqual(sum(c["op"] == "drop" for c in self.calls), 1)


if __name__ == "__main__":
    unittest.main()
