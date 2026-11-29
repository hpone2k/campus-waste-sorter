"""Refresh the saved DHCP address of an already-paired camera after a failure."""

import os
from pathlib import Path
import subprocess
import threading
import time


class PairingRefresh:
    def __init__(self, script, cooldown=20):
        self.script = script
        self.cooldown = cooldown
        self.lock = threading.Lock()
        self.next_try = 0
        self.running = False

    def request(self):
        if os.name != "nt":
            return
        with self.lock:
            now = time.monotonic()
            if self.running or now < self.next_try:
                return
            self.next_try = now + self.cooldown
            self.running = True
        threading.Thread(target=self._refresh, name="camera-lease", daemon=True).start()

    def _refresh(self):
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        try:
            subprocess.run(
                [str(shell), "-NoProfile", "-NonInteractive", "-File", str(self.script), "-RefreshAddress"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=15, creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
        finally:
            with self.lock:
                self.running = False
