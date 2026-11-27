"""In-process event bus. Every message is kept in memory and written to a JSONL trace."""

from __future__ import annotations

import random
import threading
from pathlib import Path
from typing import Callable

from .messages import Message

Subscriber = Callable[[Message], None]


class NetworkModel:
    """Simulated unreliable network between the coordinator and the agents.

    Seeded, so the same run always loses and delays the same messages. Latency is logical
    time (it advances `EventBus.clock`) and never sleeps.
    """

    def __init__(self, loss_probability: float = 0.0, delay_seconds: float = 0.0, seed: int = 0) -> None:
        self.loss_probability = loss_probability
        self.delay_seconds = delay_seconds
        self._rng = random.Random(seed)

    def transmit(self) -> tuple[bool, float]:
        """Return (delivered, latency_seconds) for one message."""
        lost = self.loss_probability > 0 and self._rng.random() < self.loss_probability
        latency = self.delay_seconds * self._rng.uniform(0.5, 1.5) if self.delay_seconds > 0 else 0.0
        return (not lost, latency)


class EventBus:
    def __init__(self, run_id: str, trace_path: Path | None = None, network: NetworkModel | None = None) -> None:
        self.run_id = run_id
        self.network = network or NetworkModel()
        self.clock = 0.0  # logical seconds spent waiting on the network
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

    def advance(self, seconds: float) -> None:
        self.clock += seconds

    def events_since(self, seq: int) -> list[Message]:
        with self._lock:
            return self._events[seq:]

    def __len__(self) -> int:
        return len(self._events)

    def close(self) -> None:
        if self._trace:
            self._trace.close()
            self._trace = None
