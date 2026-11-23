"""Base class for lightweight agents that communicate only through typed bus messages."""

from __future__ import annotations

from typing import Any

from ..bus import EventBus
from ..messages import Message, MessageType


class Agent:
    def __init__(self, agent_id: str, bus: EventBus) -> None:
        self.agent_id = agent_id
        self.bus = bus
        self.failed = False  # set True to simulate a failed partner system

    def send(self, type_: MessageType, payload: dict[str, Any] | None = None, recipient: str = "*") -> Message:
        return self.bus.publish(Message(type=type_, sender=self.agent_id, recipient=recipient, payload=payload or {}))
