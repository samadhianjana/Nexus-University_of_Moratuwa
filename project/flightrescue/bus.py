"""In-process event bus. Every message is kept in memory and written to a JSONL trace."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable

from .messages import Message

Subscriber = Callable[[Message], None]


class EventBus:
    def __init__(self, run_id: str, trace_path: Path | None = None) -> None:
        self.run_id = run_id
        self._events: list[Message] = []
        self._subscribers: list[Subscriber] = []
        self._lock = threading.Lock()
        self._trace = None
        if trace_path is not None:
            trace_path.parent.mkdir(parents=True, exist_ok=True)
            self._trace = trace_path.open("a", encoding="utf-8")

    def subscribe(self, fn: Subscriber) -> None:
        self._subscribers.append(fn)

    def publish(self, msg: Message) -> Message:
        with self._lock:
            msg.seq = len(self._events)
            msg.run_id = self.run_id
            self._events.append(msg)
            if self._trace:
                self._trace.write(msg.model_dump_json() + "\n")
                self._trace.flush()
        for fn in list(self._subscribers):
            fn(msg)
        return msg

    def events_since(self, seq: int) -> list[Message]:
        with self._lock:
            return self._events[seq:]

    def __len__(self) -> int:
        return len(self._events)

    def close(self) -> None:
        if self._trace:
            self._trace.close()
            self._trace = None
