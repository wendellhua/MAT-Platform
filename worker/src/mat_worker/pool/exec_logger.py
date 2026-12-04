"""Non-blocking Worker -> Server structured execution log reporter (POST /internal/logs)."""

from __future__ import annotations

import logging
import queue
import threading
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class WorkerExecLogger:
    """Queues structured Worker logs and flushes batches to Server /internal/logs on a daemon thread."""

    def __init__(self, server_url: str, worker_token: str) -> None:
        self._url = f"{server_url.rstrip('/')}/internal/logs"
        self._headers = {"X-Worker-Token": worker_token}
        self._q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=2000)
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._flush_loop, name="worker-exec-log", daemon=True
        )
        self._started = False

    def start(self) -> None:
        if not self._started:
            self._started = True
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def log(
        self,
        *,
        module: str,
        event_code: str,
        message: str,
        level: str = "INFO",
        detail: dict[str, Any] | None = None,
        project_id: str | None = None,
        task_id: str | None = None,
        task_run_id: str | None = None,
        case_run_id: str | None = None,
        exploration_id: str | None = None,
        device_id: str | None = None,
        device_serial: str | None = None,
    ) -> None:
        if not self._started:
            self.start()
        item: dict[str, Any] = {
            "module": module,
            "event_code": event_code,
            "message": message[:1500],
            "level": level,
            "detail": detail or {},
            "project_id": project_id,
            "task_id": task_id,
            "task_run_id": task_run_id,
            "case_run_id": case_run_id,
            "exploration_id": exploration_id,
            "device_id": device_id,
            "device_serial": device_serial,
        }
        try:
            self._q.put_nowait(item)
        except queue.Full:
            pass

    def _flush_loop(self) -> None:
        while not self._stop.is_set():
            batch: list[dict[str, Any]] = []
            try:
                first = self._q.get(timeout=0.5)
                batch.append(first)
                while len(batch) < 25:
                    try:
                        batch.append(self._q.get_nowait())
                    except queue.Empty:
                        break
            except queue.Empty:
                continue

            try:
                with httpx.Client(timeout=8.0) as client:
                    client.post(self._url, headers=self._headers, json={"items": batch})
            except Exception as exc:
                logger.debug("WorkerExecLogger flush skipped (%d items): %s", len(batch), exc)
