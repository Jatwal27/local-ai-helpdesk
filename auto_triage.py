import os
import threading
import time
from typing import Callable, Optional

import database


def _now_ms() -> int:
    return int(time.time() * 1000)


class AutoTriageWorker:
    """Single-worker background scheduler that auto-triages UNPROCESSED tickets after a per-ticket grace delay."""

    def __init__(self, triage_fn: Callable[[str], dict], delay_sec: Optional[int] = None):
        self._triage_fn = triage_fn
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        default_delay = int(os.getenv("AUTO_TRIAGE_DELAY_SEC", "30"))
        self.enabled: bool = False
        self.delay_sec: int = max(5, min(300, delay_sec if delay_sec is not None else default_delay))
        self.schedules: dict[str, int] = {}
        self.active_ticket_id: Optional[str] = None
        self.started_at_ms: Optional[int] = None
        self.backoff_until_ms: int = 0
        self.last_completed_at_ms: int = 0
        self.last_message: str = ""

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="auto-triage-worker", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def configure(self, enabled: Optional[bool] = None, delay_sec: Optional[int] = None) -> dict:
        with self._lock:
            if delay_sec is not None:
                self.delay_sec = max(5, min(300, int(delay_sec)))
            if enabled is not None:
                was_enabled = self.enabled
                self.enabled = bool(enabled)
                if self.enabled and not was_enabled:
                    # Reset backoff and seed a fresh grace window for existing unprocessed tickets.
                    self.backoff_until_ms = 0
                    self._sync_schedules_locked(_now_ms())
                elif not self.enabled:
                    self.schedules.clear()
                    self.backoff_until_ms = 0
        return self.status()

    def _sync_schedules_locked(self, now_ms: int):
        state = database.fetch_kanban_state()
        unprocessed_ids = [t["ticket_id"] for t in state.get("unprocessed", [])]
        unprocessed_set = set(unprocessed_ids)

        for tid in list(self.schedules.keys()):
            if tid not in unprocessed_set:
                del self.schedules[tid]

        due_ms = now_ms + self.delay_sec * 1000
        for tid in unprocessed_ids:
            if tid not in self.schedules:
                self.schedules[tid] = due_ms

    def step_once(self) -> Optional[dict]:
        now_ms = _now_ms()
        candidate_id: Optional[str] = None

        with self._lock:
            if not self.enabled:
                return None
            self._sync_schedules_locked(now_ms)
            if now_ms < self.backoff_until_ms:
                return None

            due_items = sorted(
                ((due, tid) for tid, due in self.schedules.items() if due <= now_ms),
                key=lambda pair: pair[0],
            )
            if not due_items:
                return None

            candidate_id = due_items[0][1]
            self.active_ticket_id = candidate_id
            self.started_at_ms = now_ms

        result: Optional[dict] = None
        try:
            result = self._triage_fn(candidate_id)
        except Exception:
            # Ticket may already be triaged manually or lock held by a manual click; skip cleanly.
            result = None
        finally:
            finished_ms = _now_ms()
            with self._lock:
                self.active_ticket_id = None
                self.started_at_ms = None
                if result is not None:
                    self.last_completed_at_ms = finished_ms
                    via = result.get("processed_via")
                    if via == "offline_fallback":
                        # Back off 60s when local LM Studio is unreachable.
                        self.backoff_until_ms = finished_ms + 60_000
                        self.schedules[candidate_id] = self.backoff_until_ms
                        self.last_message = f"{candidate_id}: AI offline — auto-triage paused 60s."
                    else:
                        self.schedules.pop(candidate_id, None)
                        self.backoff_until_ms = 0
                        if (result.get("result") or {}).get("injection_flag"):
                            self.last_message = f"{candidate_id}: Flagged for prompt injection."
                        else:
                            self.last_message = f"{candidate_id}: Auto-triaged."
                else:
                    self.schedules.pop(candidate_id, None)

        return result

    def _loop(self):
        while not self._stop_event.wait(1.0):
            self.step_once()

    def status(self) -> dict:
        now_ms = _now_ms()
        with self._lock:
            if self.enabled:
                self._sync_schedules_locked(now_ms)
            paused_sec = max(0, (self.backoff_until_ms - now_ms) // 1000) if self.backoff_until_ms > now_ms else 0
            return {
                "enabled": self.enabled,
                "delay_sec": self.delay_sec,
                "active_ticket_id": self.active_ticket_id,
                "started_at_ms": self.started_at_ms,
                "paused_offline": paused_sec > 0,
                "paused_remaining_sec": paused_sec,
                "schedules": dict(self.schedules),
                "server_now_ms": now_ms,
                "last_completed_at_ms": self.last_completed_at_ms,
                "last_message": self.last_message,
            }
