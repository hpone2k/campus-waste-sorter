"""Serve the same dashboard on loopback and the camera hotspot."""

import errno
import ipaddress
import socket
import threading
import time
from http.server import ThreadingHTTPServer

if __package__:
    from .live_sorting import LiveScenes
else:
    from live_sorting import LiveScenes


def hotspot_address(value):
    address = ipaddress.IPv4Address(value)
    local_networks = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    if not any(address in ipaddress.IPv4Network(net) for net in local_networks):
        raise ValueError("Choose the private IPv4 address of the laptop's camera hotspot.")
    return str(address)


def address_is_assigned(address):
    # Windows can keep a listening socket alive after removing its hotspot IP.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.bind((address, 0))
        except OSError:
            return False
    return True


def serve_dashboard(handler, port, hotspot, detector, wifi_frames, usb_frames, station=None):
    frame_slot = threading.Lock()
    live_scenes = LiveScenes()
    stopping = threading.Event()
    hotspot_online = threading.Event()

    def listener(address):
        app = ThreadingHTTPServer((address, port), handler)
        app.detector = detector
        app.wifi_frames = wifi_frames
        app.usb_frames = usb_frames
        app.frame_slot = frame_slot
        app.live_scenes = live_scenes
        app.station = station
        app.hotspot_address = hotspot
        app.hotspot_online = hotspot_online
        return app

    def serve_hotspot():
        # Windows also removes this IP when the hotspot is switched off.
        while not stopping.is_set():
            try:
                with listener(hotspot) as app:
                    app.timeout = .5
                    hotspot_online.set()
                    print(f"Camera dashboard ready at http://{hotspot}:{port}", flush=True)
                    last_check = time.monotonic()
                    while not stopping.is_set():
                        app.handle_request()
                        if time.monotonic() - last_check >= 2:
                            last_check = time.monotonic()
                            if not address_is_assigned(hotspot):
                                break
            except OSError as exc:
                if exc.errno not in (errno.EADDRNOTAVAIL, 10049):
                    print(f"Could not listen on {hotspot}:{port}: {exc}", flush=True)
            finally:
                hotspot_online.clear()
            stopping.wait(3)

    with listener("127.0.0.1") as local:
        extra = None
        if hotspot:
            extra = threading.Thread(target=serve_hotspot, name="camera-hotspot-http", daemon=True)
            extra.start()
        print(f"Campus vision ready at http://127.0.0.1:{port}", flush=True)
        try:
            local.serve_forever()
        finally:
            stopping.set()
            if extra:
                extra.join()
