"""Background polling/debounced watcher for live incremental scanning."""

from __future__ import annotations

import threading
import time
from typing import Callable, Optional

from scanner.adapters.base import DiscoveryContext, ScanOptions
from scanner.adapters.registry import scan_all
from scanner.schemas import ScanProgress
from scanner.storage.sqlite_store import SQLiteStore


class LiveMonitor:
    def __init__(
        self,
        store: SQLiteStore,
        ctx_factory: Callable[[], DiscoveryContext],
        poll_interval_sec: float = 5.0,
        on_scan: Optional[Callable[[ScanProgress], None]] = None,
    ):
        self.store = store
        self.ctx_factory = ctx_factory
        self.poll_interval_sec = poll_interval_sec
        self.on_scan = on_scan
        self._paused = False
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self.last_progress: Optional[ScanProgress] = None

    @property
    def paused(self) -> bool:
        return self._paused

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._paused

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                self._paused = False
                return
            self._stop_event.clear()
            self._paused = False
            self._thread = threading.Thread(target=self._loop, name="agentscope-watcher", daemon=True)
            self._thread.start()

    def pause(self) -> None:
        self._paused = True

    def resume(self) -> None:
        self._paused = False
        if self._thread is None or not self._thread.is_alive():
            self.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            if not self._paused:
                try:
                    opt_in = bool(self.store.get_setting("optInContentInspection", False))
                    prog = scan_all(
                        self.store,
                        ctx=self.ctx_factory(),
                        options=ScanOptions(opt_in_content=opt_in),
                    )
                    self.last_progress = prog
                    if self.on_scan:
                        self.on_scan(prog)
                except Exception:
                    pass
            time.sleep(self.poll_interval_sec)
