from __future__ import annotations

import asyncio
import atexit
import json
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import count
from pathlib import Path
from threading import Lock
from typing import Any

from rtls.models import Position


@dataclass(frozen=True, slots=True)
class EventSubscription:
    id: int
    queue: asyncio.Queue[dict[str, Any]]


class LiveEventHub:
    def __init__(
        self,
        queue_size: int = 32,
        persistence_path: Path | None = None,
        persistence_interval_seconds: float = 10.0,
    ) -> None:
        self._queue_size = queue_size
        self._ids = count(1)
        self._subscribers: dict[int, tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]] = {}
        self._latest_positions: dict[tuple[str, str], dict[str, Any]] = {}
        self._latest_lock = Lock()
        self._persistence_path = persistence_path
        self._persistence_interval_seconds = persistence_interval_seconds
        self._last_persisted_at = 0.0
        self._dirty = False
        self._load_persisted_positions()
        atexit.register(self.flush)

    def subscribe(self) -> EventSubscription:
        subscription_id = next(self._ids)
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(self._queue_size)
        self._subscribers[subscription_id] = (asyncio.get_running_loop(), queue)
        return EventSubscription(subscription_id, queue)

    def unsubscribe(self, subscription: EventSubscription) -> None:
        self._subscribers.pop(subscription.id, None)

    def publish_position(self, stream: str, tag_id: str, position: Position) -> None:
        if stream not in {"raw", "smooth"}:
            raise ValueError("position stream must be raw or smooth")
        event = {
            "type": "position",
            "stream": stream,
            "position": {
                "tag_id": tag_id,
                "x": position.x,
                "y": position.y,
                "z": position.z,
                "localized_at": datetime.now(timezone.utc).isoformat(),
            },
        }
        with self._latest_lock:
            is_first_seen = (stream, tag_id) not in self._latest_positions
            self._latest_positions[(stream, tag_id)] = event
            self._dirty = True
        self._persist_if_due(force=is_first_seen)
        for loop, queue in tuple(self._subscribers.values()):
            loop.call_soon_threadsafe(self._offer, queue, event)

    def latest_positions(self) -> list[dict[str, Any]]:
        with self._latest_lock:
            return list(self._latest_positions.values())

    def clear_latest_positions(self) -> None:
        event = {
            "type": "positions_cleared",
            "at": datetime.now(timezone.utc).isoformat(),
        }
        with self._latest_lock:
            self._latest_positions.clear()
            self._dirty = True
        self._persist_if_due(force=True)
        for loop, queue in tuple(self._subscribers.values()):
            loop.call_soon_threadsafe(self._offer, queue, event)

    def flush(self) -> None:
        self._persist_if_due(force=True)

    def _load_persisted_positions(self) -> None:
        if self._persistence_path is None or not self._persistence_path.exists():
            return
        try:
            document = json.loads(self._persistence_path.read_text(encoding="utf-8"))
            latest = document.get("latest_positions", [])
            if not isinstance(latest, list):
                return
            with self._latest_lock:
                for event in latest:
                    if not isinstance(event, dict) or event.get("type") != "position":
                        continue
                    stream = event.get("stream")
                    position = event.get("position")
                    if stream not in {"raw", "smooth"} or not isinstance(position, dict):
                        continue
                    tag_id = str(position.get("tag_id", "")).strip()
                    if tag_id:
                        self._latest_positions[(stream, tag_id)] = event
        except (OSError, json.JSONDecodeError, TypeError):
            return

    def _persist_if_due(self, force: bool = False) -> None:
        if self._persistence_path is None:
            return
        now = time.monotonic()
        with self._latest_lock:
            if not self._dirty:
                return
            if not force and now - self._last_persisted_at < self._persistence_interval_seconds:
                return
            document = {"latest_positions": list(self._latest_positions.values())}
            self._dirty = False
            self._last_persisted_at = now
        try:
            self._persistence_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self._persistence_path.with_name(f".{self._persistence_path.name}.tmp")
            encoded = json.dumps(document, indent=2, allow_nan=False) + "\n"
            with temporary.open("w", encoding="utf-8") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self._persistence_path)
        except OSError:
            with self._latest_lock:
                self._dirty = True

    @staticmethod
    def _offer(queue: asyncio.Queue[dict[str, Any]], event: dict[str, Any]) -> None:
        if queue.full():
            queue.get_nowait()
        queue.put_nowait(event)
