"""Per-device streaming logcat collector using adbutils socket protocol (PRD 4.4 / 6.3.1)."""

from __future__ import annotations

import logging
import threading
from collections import deque

import adbutils

logger = logging.getLogger(__name__)


class LogcatCollector:
    """Streams Android logcat via adbutils socket without spawning adb.exe subprocess."""

    def __init__(self, serial: str, max_lines: int = 1000) -> None:
        self.serial = serial
        self._buf: deque[str] = deque(maxlen=max_lines)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name=f"logcat-{self.serial}", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def tail(self, lines: int = 200) -> list[str]:
        with self._lock:
            return list(self._buf)[-lines:]

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                dev = adbutils.adb.device(serial=self.serial)
                # Get device clock start point (PRD 6.3.1)
                dev_ts = dev.shell("date '+%m-%d %H:%M:%S.000'").strip()
                cmd = f"logcat -b main -b system -b crash -v threadtime -T '{dev_ts}'"
                conn = dev.shell(cmd, stream=True)
                try:
                    raw_buf = b""
                    while not self._stop.is_set():
                        chunk = conn.conn.recv(4096)
                        if not chunk:
                            break
                        raw_buf += chunk
                        while b"\n" in raw_buf:
                            line_b, raw_buf = raw_buf.split(b"\n", 1)
                            line = line_b.decode("utf-8", errors="replace").rstrip("\r")
                            if line:
                                with self._lock:
                                    self._buf.append(line)
                finally:
                    conn.close()
            except Exception as exc:
                logger.debug("Logcat stream interrupted on %s: %s", self.serial, exc)
                if self._stop.wait(2.0):
                    break
