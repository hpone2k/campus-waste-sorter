"""Read a JPEG from CampusWasteCam firmware over its USB serial adapter."""

import atexit
import re
import threading
import time
import zlib

import serial


_lock = threading.Lock()
_connection = None
_idle_timer = None
CONTROL_BAUD = 460800
FAST_BAUD = 1500000
BACKUP_BAUD = 921600


def _request_slow(device):
    if device.baudrate != CONTROL_BAUD:
        try:
            device.write(b"\nSLOW\n")
        except (OSError, ValueError):
            pass  # The board also returns to control speed after 3.5 idle seconds.


def _close():
    global _connection, _idle_timer
    if _idle_timer:
        _idle_timer.cancel()
        _idle_timer = None
    device, _connection = _connection, None
    if device is not None:
        _request_slow(device)
        try:
            device.close()
        except (OSError, ValueError):
            pass  # A disconnected adapter may already have invalidated its handle.


def close():
    with _lock:
        _close()


atexit.register(close)


def _release_if_idle(timer):
    with _lock:
        if _idle_timer is timer:
            _close()


def _ready(device, seconds, *, identify=False):
    deadline = time.monotonic() + seconds
    supports_fast = False
    while time.monotonic() < deadline:
        device.write(b"\nINFO\nPING\n" if identify else b"\nPING\n")
        while time.monotonic() < deadline:
            line = device.read_until(b"\n", 128).strip()
            if not line:
                break
            if line.startswith(b"CampusWasteCam/") and b"fast=1500000" in line.split():
                supports_fast = True
            if line == b"CW1 READY":
                return supports_fast
            if line == b"CW1 CAMERA_FAILED":
                raise RuntimeError("Camera initialization failed. Check the ribbon connector and board pinout.")
    raise RuntimeError(f"{device.port} did not answer as CampusWasteCam. Check the port and camera firmware.")


def _restore_control(device):
    _request_slow(device)
    device.baudrate = CONTROL_BAUD
    device.reset_input_buffer()
    _ready(device, 5)


def _negotiate(device, rate):
    try:
        device.write(b"FAST\n" if rate == FAST_BAUD else b"FAST921\n")
        response = device.read_until(b"\n", 64).strip()
        if response != f"CW1 BAUD {rate}".encode():
            raise RuntimeError("Speed negotiation timed out.")
        device.baudrate = rate
        _ready(device, 1.2)
        return True
    except (OSError, ValueError, RuntimeError):
        _restore_control(device)
        return False


def _open(port):
    global _connection
    # Set control-line state before opening so repeated frames do not reboot the board.
    device = serial.Serial(baudrate=CONTROL_BAUD, timeout=0.6, write_timeout=1)
    device.dtr = False
    device.rts = False
    device.port = port
    device.open()
    _connection = device
    # Allow a whole VGA JPEG to arrive during a Windows scheduling pause.
    device.set_buffer_size(rx_size=128 * 1024, tx_size=4096)
    device.reset_input_buffer()
    if _ready(device, 5, identify=True) and not _negotiate(device, FAST_BAUD):
        _negotiate(device, BACKUP_BAUD)


def _frame_header(device):
    # A slow boot can leave a second handshake response ahead of the first JPEG.
    deadline = time.monotonic() + 2.5
    while time.monotonic() < deadline:
        header = device.read_until(b"\n", 96).strip()
        if not header or header == b"CW1 READY" or header.startswith(b"CampusWasteCam/"):
            continue
        match = re.fullmatch(rb"JPEG ([0-9]{1,6})(?: ([0-9a-fA-F]{8}))?", header)
        if match and 4 <= int(match[1]) <= 512000:
            if device.baudrate == CONTROL_BAUD or match[2]:
                return int(match[1]), int(match[2], 16) if match[2] else None
        break
    raise RuntimeError("No JPEG available. Check the camera and try again.")


def _frame(device):
    device.write(b"SNAP\n")
    size, checksum = _frame_header(device)
    deadline = time.monotonic() + 1.5 + size * 12 / device.baudrate
    frame = bytearray()
    while len(frame) < size and time.monotonic() < deadline:
        chunk = device.read(min(size - len(frame), 16384))
        frame.extend(chunk)
    if len(frame) != size or frame[:2] != b"\xff\xd8" or frame[-2:] != b"\xff\xd9":
        raise RuntimeError("Incomplete JPEG from the USB camera. Try again.")
    if checksum is not None and zlib.crc32(frame) != checksum:
        raise RuntimeError("USB camera frame failed its checksum.")
    return bytes(frame)


def _verified_frame(device):
    while True:
        try:
            return _frame(device)
        except (RuntimeError, serial.SerialException):
            rate = device.baudrate
            if rate == CONTROL_BAUD:
                raise
            _restore_control(device)
            if rate == FAST_BAUD:
                _negotiate(device, BACKUP_BAUD)


def read_jpeg(port: str) -> bytes:
    """Return one length-checked, framed JPEG, or raise a readable camera error."""
    global _idle_timer
    port = port.upper().strip()
    if not re.fullmatch(r"COM[1-9][0-9]{0,2}", port):
        raise ValueError("Select a Windows serial port such as COM5.")

    with _lock:
        try:
            if _connection is None or _connection.port != port:
                _close()
                _open(port)
            frame = _verified_frame(_connection)

            if _idle_timer:
                _idle_timer.cancel()
            idle_seconds = 8 if _connection.baudrate == CONTROL_BAUD else 2
            timer = threading.Timer(idle_seconds, lambda: _release_if_idle(timer))
            timer.daemon = True
            _idle_timer = timer
            timer.start()
            return frame
        except serial.SerialException as exc:
            _close()
            raise RuntimeError(f"Cannot read {port}. Check USB, then close any open Serial Monitor.") from exc
        except Exception:
            _close()
            raise
