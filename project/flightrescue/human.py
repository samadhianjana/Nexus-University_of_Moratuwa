"""Human OCC Controller approval queue. Every decision is logged on the bus."""

from __future__ import annotations

import itertools
import threading
from dataclasses import asdict, dataclass, field

_ids = itertools.count(1)


@dataclass
class ApprovalRequest:
    approval_id: str
    pnr: str
    reason: str
    options: list[dict]
    hold_id: str | None = None
    status: str = "pending"  # pending | approved | rejected | modified
    decided_by: str | None = None
    note: str = ""
    context: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


class ApprovalQueue:
    def __init__(self) -> None:
        self._items: dict[str, ApprovalRequest] = {}
        self._lock = threading.Lock()

    def add(self, pnr: str, reason: str, options: list[dict], hold_id: str | None, context: dict | None = None) -> ApprovalRequest:
        req = ApprovalRequest(f"AP{next(_ids):05d}", pnr, reason, options, hold_id, context=context or {})
        with self._lock:
            self._items[req.approval_id] = req
        return req

    def get(self, approval_id: str) -> ApprovalRequest | None:
        return self._items.get(approval_id)

    def list(self, status: str | None = None) -> list[ApprovalRequest]:
        with self._lock:
            return [r for r in self._items.values() if status is None or r.status == status]
