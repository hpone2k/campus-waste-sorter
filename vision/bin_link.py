"""Local HTTP bridge for the S3. Credentials stay on the laptop."""

from contextlib import closing
import http.client
import ipaddress
import json
import math
import os
from pathlib import Path
import secrets
import sqlite3
import threading
import time
from urllib.parse import urlsplit


class BinError(Exception):
    def __init__(self, message, status=409):
        super().__init__(message)
        self.status = status


def controller_address(value):
    if not isinstance(value, str):
        raise BinError("Enter the controller's local IPv4 address.", 400)
    value = value.strip()
    try:
        url = urlsplit(value if "://" in value else "http://" + value)
        host = ipaddress.IPv4Address(url.hostname or "")
        port = url.port if url.port is not None else 80
    except ValueError:
        raise BinError("Enter a private IPv4 address and valid port.", 400) from None
    if (
        url.scheme != "http"
        or not port
        or url.username is not None
        or url.password is not None
        or url.path not in ("", "/")
        or url.query
        or url.fragment
        or not any(host in ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
    ):
        raise BinError("Use the controller's private HTTP address.", 400)
    return f"http://{host}" + (f":{port}" if port != 80 else "")


def exchange(address, token, path, body=None):
    target = urlsplit(address)
    conn = http.client.HTTPConnection(target.hostname, target.port or 80, timeout=2)
    try:
        headers = {"X-Bin-Key": token, "Content-Type": "application/json", "Accept": "application/json"}
        conn.request(
            "POST" if body is not None else "GET",
            path,
            json.dumps(body, allow_nan=False).encode() if body is not None else None,
            headers,
        )
        response = conn.getresponse()
        raw = response.read(32769)
        if len(raw) > 32768:
            raise BinError("Unexpected controller response.", 502)
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeError):
            raise BinError("The device did not return smart-bin data.", 502) from None
        if not isinstance(data, dict):
            raise BinError("The controller returned an invalid response.", 502)
        if not 200 <= response.status < 300:
            raise BinError(
                str(data.get("error", "Controller rejected the request."))[:200],
                response.status if response.status in (400, 401, 403, 409, 422, 503) else 502,
            )
        return data
    except (OSError, http.client.HTTPException):
        raise BinError("Controller connection lost. Check its power and Wi-Fi.", 503) from None
    finally:
        conn.close()


class BinLink:
    def __init__(self, config, transport=exchange):
        self.path = Path(config)
        self.transport = transport
        # Serialize commands and poll traffic, but never put camera/status
        # readers behind a controller socket timeout.
        self.lock = threading.RLock()
        self.state_lock = threading.RLock()
        try:
            self.config = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(self.config, dict):
                self.config = {}
            if "address" in self.config:
                self.config["address"] = controller_address(self.config["address"])
                if not isinstance(self.config.get("token"), str) or not self.config["token"]:
                    raise ValueError("Missing controller key")
        except (OSError, ValueError, BinError):
            self.config = {}
        self.status = None
        self.error = None
        self.seen = self.attempt = -math.inf
        self.sequence = 0
        self.generation = 0

    def _save(self, changes):
        config = {**self.config, **changes}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            with tmp.open("w", encoding="utf-8") as f:
                json.dump(config, f, allow_nan=False)
                f.flush()
                os.fsync(f.fileno())
            tmp.replace(self.path)
        except OSError:
            raise BinError("The laptop could not save the controller configuration.", 503) from None
        self.config = config

    def _read(self, address, token):
        d = self.transport(address, token, "/api/status")
        if (
            d.get("device") != "campus-bin-s3"
            or d.get("protocol") != 1
            or not isinstance(d.get("boot"), str)
            or not d["boot"]
            or d.get("mode") not in ("auto", "calibration")
            or (d.get("configuration_source") == "arduino" and
                (type(d.get("routing_revision")) is not int or d["routing_revision"] < 0))
            or not isinstance(d.get("last_seq", 0), int)
            or not isinstance(d.get("telemetry"), dict)
            or not isinstance(d.get("settings"), dict)
        ):
            raise BinError("This device did not identify as the campus bin controller.", 502)
        return d

    def _record(self, status):
        with self.state_lock:
            if self.status and any(
                self.status.get(k) != status.get(k)
                for k in ("boot", "mode", "configuration_source", "routing_revision")
            ):
                self.generation += 1
            self.status = status
            self.seen = self.attempt = time.monotonic()
            self.error = None
            self.sequence = max(self.sequence, int(status.get("last_seq", 0)))

    def _offline(self, exc):
        with self.state_lock:
            if self.error is None and self.status is not None:
                self.generation += 1
            self.error = str(exc)

    def pair(self, address, token):
        address = controller_address(address)
        if (
            not isinstance(token, str)
            or not 1 <= len(token) <= 128
            or not token.isascii()
            or not all(c.isalnum() or c in "-_" for c in token)
        ):
            raise BinError("Enter the pairing key shown by the controller.", 400)
        with self.lock:
            status = self._read(address, token)
            with self.state_lock:
                self._save(dict(address=address, token=token))
                self.generation += 1
                self._record(status)
            return {"ok": True}

    def settings(self, values):
        with self.lock, self.state_lock:
            if self.config.get("vision_settings") != values:
                self._save({"vision_settings": values})
                self.generation += 1
        return {"ok": True}

    def refresh(self, *, force=False):
        with self.lock:
            if not self.config.get("address"):
                return
            if not force and time.monotonic() - self.attempt < 4:
                return
            self.attempt = time.monotonic()
            try:
                self._record(self._read(self.config["address"], self.config["token"]))
            except BinError as exc:
                self._offline(exc)

    def snapshot(self):
        with self.state_lock:
            age = time.monotonic() - self.seen
            return dict(
                paired=bool(self.config.get("address")),
                address=self.config.get("address"),
                online=self.error is None and age <= 10,
                age_s=round(age, 2) if math.isfinite(age) else None,
                status=self.status,
                error=self.error,
                vision_settings=self.config.get("vision_settings"),
                generation=self.generation,
            )

    def _receipt(self, request_id, command, outcome=None):
        """Persist a manual action before sending, including across laptop restarts."""
        try:
            with closing(sqlite3.connect(self.path.with_suffix(".actions.sqlite3"))) as db, db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS actions (id TEXT PRIMARY KEY, cmd TEXT, reply TEXT, status INTEGER)"
                )
                if outcome is not None:
                    error = isinstance(outcome, BinError)
                    db.execute(
                        "UPDATE actions SET reply=?,status=? WHERE id=?",
                        (
                            json.dumps(str(outcome) if error else outcome),
                            outcome.status if error else 200,
                            request_id,
                        ),
                    )
                    return
                payload = json.dumps(command, sort_keys=True, allow_nan=False)
                inserted = db.execute(
                    "INSERT OR IGNORE INTO actions (id,cmd) VALUES (?,?)", (request_id, payload)
                )
                if inserted.rowcount == 1:
                    return None
                previous, raw, code = db.execute(
                    "SELECT cmd,reply,status FROM actions WHERE id=?", (request_id,)
                ).fetchone()
                if previous != payload:
                    raise BinError("This request ID belongs to another action.")
                if code is None:
                    raise BinError("A previous attempt may have reached the controller. Check its status.")
                if code != 200:
                    raise BinError(json.loads(raw), code)
                return json.loads(raw)
        except sqlite3.Error:
            raise BinError("The laptop could not record or verify the controller action.", 503) from None

    def action(self, command, request_id=None, *, generation=None, deadline=None):
        """Serialize ID assignment and transmission; never replay an ambiguous motor request."""
        with self.lock:
            if request_id is not None:
                if not isinstance(request_id, str) or not 1 <= len(request_id) <= 96:
                    raise BinError("Invalid request ID.", 400)
            if not self.config.get("address"):
                raise BinError("Pair the ESP32-S3 controller first.", 503)
            self.refresh()
            if generation is not None and self.generation != generation:
                raise BinError("Controller settings or connection changed. Clear the sorting area.")
            if not self.snapshot()["online"]:
                raise BinError(self.error or "Controller offline.", 503)
            if command["op"] in ("assign_servo", "assign_level") and self.status.get("configuration_source") != "arduino":
                raise BinError("Upload the updated CampusBinDisplay sketch before assigning compartments.")
            if command["op"] == "display" and self.status.get("gate") != "idle":
                raise BinError("The active gate controls the display.")
            if request_id is not None:
                previous = self._receipt(request_id, command)
                if previous is not None:
                    return previous
            self.sequence = max(time.time_ns() // 1000, self.sequence + 1)
            cid = f"{self.sequence}-{secrets.token_hex(5)}"
            try:
                if deadline is not None and time.monotonic() > deadline:
                    raise BinError("Camera frame expired. Present the item again.")
                data = self.transport(
                    self.config["address"],
                    self.config["token"],
                    "/api/action",
                    {**command, "id": cid, "boot": self.status["boot"]},
                )
                if data.get("ok") is not True or data.get("id") != cid:
                    raise BinError("Controller acknowledgment did not match the command.", 502)
                outcome = data
            except BinError as exc:
                outcome = exc
                if exc.status >= 500:
                    self._offline(exc)
            # Slider previews arrive several times a second; the regular poll reports them.
            if command["op"] not in ("display", "calibrate_preview"):
                self.refresh(force=True)
            if isinstance(outcome, BinError):
                # A response can be lost after the gate started. Consult the board's
                # last accepted drop, but never send a second movement.
                if (
                    command["op"] == "drop"
                    and self.snapshot()["online"]
                    and self.status.get("last_id") == cid
                ):
                    outcome = {"ok": True, "id": cid, "destination": self.status["last_destination"]}
            if request_id is not None:
                self._receipt(request_id, command, outcome)
            if isinstance(outcome, BinError):
                raise outcome
            return outcome
