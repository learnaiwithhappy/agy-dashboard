#!/usr/bin/env python3
"""
AGY Dashboard v4.3 — Real-Time Local SSE HUD Watcher.
Zero external dependencies (Python 3 stdlib only).

Watches `~/.gemini/antigravity-cli/brain/*` transcripts and `~/.agy-dashboard/`
state files with debounced mtime/size polling (1.0s) and broadcasts sanitized
`event: update` messages to connected loopback EventSource subscribers.
"""

from __future__ import annotations

import datetime
import json
import queue
import threading
from pathlib import Path
from typing import Any


def format_sse_event(event_name: str, data: dict[str, Any]) -> bytes:
    """Serialize an SSE event frame as UTF-8 bytes."""
    body = json.dumps(data, ensure_ascii=False)
    lines = [f"event: {event_name}", f"data: {body}", "", ""]
    return "\n".join(lines).encode("utf-8")


class TranscriptSseHub:
    """Debounced file-change watcher & SSE fan-out hub for loopback clients."""

    def __init__(
        self,
        brain_dir: Path,
        state_dir: Path,
        poll_interval_sec: float = 1.0,
        keepalive_sec: float = 15.0,
        max_subscribers: int = 16,
    ) -> None:
        self.brain_dir = Path(brain_dir)
        self.state_dir = Path(state_dir)
        self.poll_interval_sec = max(0.1, float(poll_interval_sec))
        self.keepalive_sec = max(1.0, float(keepalive_sec))
        self.max_subscribers = max(1, int(max_subscribers))

        self._lock = threading.Lock()
        self._subscribers: list[queue.Queue[dict[str, Any] | None]] = []
        self._last_fp: dict[str, tuple[int, int]] | None = None
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def _scan_fingerprint(self) -> dict[str, tuple[int, int]]:
        """Collect sanitized `(mtime_ns, size)` fingerprints without exposing OS paths."""
        fp: dict[str, tuple[int, int]] = {}

        if self.brain_dir.is_dir():
            subdirs: list[tuple[float, Path]] = []
            try:
                for entry in self.brain_dir.iterdir():
                    if entry.is_dir():
                        try:
                            subdirs.append((entry.stat().st_mtime, entry))
                        except OSError:
                            continue
            except OSError:
                subdirs = []
            subdirs.sort(key=lambda item: item[0], reverse=True)
            for _mt, cdir in subdirs[:12]:
                for cand in (
                    cdir / ".system_generated" / "logs" / "transcript.jsonl",
                    cdir / ".system_generated" / "logs" / "transcript_full.jsonl",
                    cdir / "transcript.jsonl",
                ):
                    try:
                        if cand.is_file():
                            st = cand.stat()
                            fp[f"transcript:{cdir.name[:8]}"] = (st.st_mtime_ns, st.st_size)
                            break
                    except OSError:
                        continue

        if self.state_dir.is_dir():
            try:
                for cand in self.state_dir.iterdir():
                    if not cand.is_file():
                        continue
                    if cand.suffix.lower() == ".json" or cand.name == "actions.jsonl":
                        try:
                            st = cand.stat()
                            fp[f"state:{cand.name}"] = (st.st_mtime_ns, st.st_size)
                        except OSError:
                            continue
            except OSError:
                pass

        return fp

    def _push_to_subscribers(self, event: dict[str, Any] | None) -> None:
        with self._lock:
            subs = list(self._subscribers)
        for q in subs:
            try:
                q.put_nowait(event)
            except queue.Full:
                try:
                    q.get_nowait()
                except queue.Empty:
                    pass
                try:
                    q.put_nowait(event)
                except queue.Full:
                    pass

    def broadcast(self, reason: str, changed: list[str] | None = None) -> dict[str, Any]:
        """Broadcast a sanitized SSE update event to all active subscribers."""
        evt = {
            "reason": str(reason or "update"),
            "ts": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "changed": [str(c) for c in (changed or [])[:10]],
        }
        self._push_to_subscribers(evt)
        return evt

    def poll_once(self) -> dict[str, Any] | None:
        """Poll files once; seed baseline on first call, broadcast on subsequent changes."""
        cur_fp = self._scan_fingerprint()
        with self._lock:
            prev_fp = self._last_fp
            self._last_fp = cur_fp
        if prev_fp is None:
            return None

        changed = sorted(
            key
            for key in (set(prev_fp.keys()) | set(cur_fp.keys()))
            if prev_fp.get(key) != cur_fp.get(key)
        )
        if not changed:
            return None

        reason = "transcript" if any(k.startswith("transcript:") for k in changed) else "state"
        return self.broadcast(reason, changed)

    def _run_loop(self) -> None:
        while not self._stop_event.wait(self.poll_interval_sec):
            try:
                self.poll_once()
            except Exception:
                continue

    def _ensure_started_locked(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        if self._stop_event.is_set():
            return
        if self._last_fp is None:
            self._last_fp = self._scan_fingerprint()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="agy-sse-watcher",
            daemon=True,
        )
        self._thread.start()

    def subscribe(self) -> queue.Queue[dict[str, Any] | None]:
        """Register an EventSource client queue and start the poller lazily."""
        q: queue.Queue[dict[str, Any] | None] = queue.Queue(maxsize=32)
        evicted: queue.Queue[dict[str, Any] | None] | None = None
        with self._lock:
            if len(self._subscribers) >= self.max_subscribers:
                evicted = self._subscribers.pop(0)
            self._subscribers.append(q)
            self._ensure_started_locked()
        if evicted is not None:
            try:
                evicted.put_nowait(None)
            except queue.Full:
                pass
        return q

    def unsubscribe(self, q: queue.Queue[dict[str, Any] | None]) -> None:
        with self._lock:
            try:
                self._subscribers.remove(q)
            except ValueError:
                pass

    def shutdown(self) -> None:
        """Stop background polling and wake all open SSE streams cleanly."""
        self._stop_event.set()
        self._push_to_subscribers(None)
        th = self._thread
        if th is not None and th.is_alive():
            th.join(timeout=2.0)
