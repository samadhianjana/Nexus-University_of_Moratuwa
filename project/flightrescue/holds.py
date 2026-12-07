"""Atomic, expiring seat holds backed by SQLite transactions.

A hold covers every leg of an itinerary at once: either all legs are held or none are,
so two groups can never claim the same last seats.
"""

from __future__ import annotations

import sqlite3
import threading
import time
import uuid
from typing import Callable

Clock = Callable[[], float]


class HoldStore:
    def __init__(self, path: str = ":memory:", clock: Clock = time.monotonic) -> None:
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._lock = threading.Lock()
        self._clock = clock
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS seats (
                flight_id TEXT PRIMARY KEY,
                available INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS holds (
                hold_id TEXT NOT NULL,
                flight_id TEXT NOT NULL,
                pnr TEXT NOT NULL,
                seats INTEGER NOT NULL,
                expires_at REAL NOT NULL,
                state TEXT NOT NULL DEFAULT 'held'   -- held | committed | released
            );
            CREATE INDEX IF NOT EXISTS ix_holds_flight ON holds(flight_id, state);
            """
        )

    def register_flight(self, flight_id: str, available: int) -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO seats(flight_id, available) VALUES (?, ?)", (flight_id, available)
            )

    def set_available(self, flight_id: str, available: int) -> None:
        """Used to simulate seat loss or a cancellation (available=0)."""
        self.register_flight(flight_id, available)

    def _free(self, flight_id: str, now: float) -> int:
        row = self._db.execute("SELECT available FROM seats WHERE flight_id=?", (flight_id,)).fetchone()
        if row is None:
            return 0
        used = self._db.execute(
            """SELECT COALESCE(SUM(seats), 0) FROM holds
               WHERE flight_id=? AND (state='committed' OR (state='held' AND expires_at>?))""",
            (flight_id, now),
        ).fetchone()[0]
        return row[0] - used

    def free_seats(self, flight_id: str) -> int:
        with self._lock:
            return self._free(flight_id, self._clock())

    def try_hold(self, pnr: str, legs: list[tuple[str, int]], ttl: float) -> str | None:
        """Hold seats on every leg atomically. Returns a hold id, or None if any leg is short."""
        with self._lock:
            now = self._clock()
            self._db.execute("BEGIN IMMEDIATE")
            try:
                for flight_id, seats in legs:
                    if self._free(flight_id, now) < seats:
                        self._db.execute("ROLLBACK")
                        return None
                hold_id = uuid.uuid4().hex[:12]
                self._db.executemany(
                    "INSERT INTO holds(hold_id, flight_id, pnr, seats, expires_at) VALUES (?,?,?,?,?)",
                    [(hold_id, f, pnr, s, now + ttl) for f, s in legs],
                )
                self._db.execute("COMMIT")
                return hold_id
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def commit(self, hold_id: str) -> bool:
        """Convert a live hold into a committed booking. Fails if the hold has expired."""
        with self._lock:
            cur = self._db.execute(
                "UPDATE holds SET state='committed' WHERE hold_id=? AND state='held' AND expires_at>?",
                (hold_id, self._clock()),
            )
            return cur.rowcount > 0

    def release(self, hold_id: str) -> None:
        with self._lock:
            self._db.execute("UPDATE holds SET state='released' WHERE hold_id=? AND state='held'", (hold_id,))

    def cancel(self, hold_id: str) -> None:
        """Give back the seats of a hold or a committed booking (the passenger moved to another plan)."""
        with self._lock:
            self._db.execute(
                "UPDATE holds SET state='released' WHERE hold_id=? AND state IN ('held','committed')", (hold_id,)
            )

    def release_flight(self, flight_id: str) -> list[str]:
        """Release committed and held seats on a flight (e.g. after it is cancelled). Returns affected PNRs."""
        with self._lock:
            pnrs = [
                r[0]
                for r in self._db.execute(
                    "SELECT DISTINCT pnr FROM holds WHERE flight_id=? AND state IN ('held','committed')",
                    (flight_id,),
                )
            ]
            self._db.execute(
                "UPDATE holds SET state='released' WHERE hold_id IN "
                "(SELECT hold_id FROM holds WHERE flight_id=? AND state IN ('held','committed'))",
                (flight_id,),
            )
            return pnrs

    def lose_seats(self, flight_id: str, seats: int) -> list[str]:
        """Remove `seats` of inventory from a flight (e.g. an aircraft swap) during negotiation.

        If the flight is then over-subscribed, the most recent holds and bookings are released
        until it fits again (last in, first out). A hold is dropped whole, so every leg of the
        affected itinerary is freed. Returns the PNRs that lost their plan.
        """
        with self._lock:
            row = self._db.execute("SELECT available FROM seats WHERE flight_id=?", (flight_id,)).fetchone()
            if row is None:
                return []
            self._db.execute(
                "UPDATE seats SET available=? WHERE flight_id=?", (max(0, row[0] - max(0, seats)), flight_id)
            )
            bumped: list[str] = []
            now = self._clock()
            while self._free(flight_id, now) < 0:
                victim = self._db.execute(
                    """SELECT hold_id, pnr FROM holds
                       WHERE flight_id=? AND (state='committed' OR (state='held' AND expires_at>?))
                       ORDER BY rowid DESC LIMIT 1""",
                    (flight_id, now),
                ).fetchone()
                if victim is None:
                    break
                self._db.execute("UPDATE holds SET state='released' WHERE hold_id=?", (victim[0],))
                if victim[1] not in bumped:
                    bumped.append(victim[1])
            return bumped
