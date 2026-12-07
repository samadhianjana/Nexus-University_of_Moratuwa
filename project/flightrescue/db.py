"""Persistent results database (SQLite).

Stores what must survive a server restart: runs and their options, final metrics,
per-passenger assignments, human approval decisions and benchmark results.

The live negotiation itself does not go through this database:
- seat holds use their own transactional store (holds.py), one per run;
- the full protocol message log is the JSONL trace in runs/ (path stored in `runs.trace_path`).

The file location comes from FLIGHTRESCUE_DB (default: project/runs/flightrescue.db).
Schema changes are applied with numbered migrations tracked in PRAGMA user_version.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Iterable

MIGRATIONS: list[str] = [
    # 1: initial schema
    """
    CREATE TABLE runs (
        run_id       TEXT PRIMARY KEY,
        created_at   REAL NOT NULL,
        finished_at  REAL,
        status       TEXT NOT NULL,              -- created | running | finished | failed
        source       TEXT NOT NULL DEFAULT 'api', -- api | cli | benchmark
        seed         INTEGER NOT NULL,
        passengers   INTEGER NOT NULL,
        options      TEXT NOT NULL,              -- JSON: high load, disruptions, failed airline, weights, protocol
        metrics      TEXT,                       -- JSON, set when finished
        trace_path   TEXT,
        error        TEXT
    );
    CREATE INDEX ix_runs_created ON runs(created_at DESC);

    CREATE TABLE assignments (
        run_id         TEXT NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
        pnr            TEXT NOT NULL,
        status         TEXT NOT NULL,            -- rebooked | refund | stranded | pending_approval | waitlisted
        party_size     INTEGER,
        delay_minutes  INTEGER NOT NULL DEFAULT 0,
        flight_ids     TEXT,                     -- JSON list
        carriers       TEXT,                     -- JSON list
        arrival        INTEGER,
        price          REAL,
        note           TEXT NOT NULL DEFAULT '',
        PRIMARY KEY (run_id, pnr)
    );

    CREATE TABLE approvals (
        run_id       TEXT NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
        approval_id  TEXT NOT NULL,
        pnr          TEXT NOT NULL,
        reason       TEXT NOT NULL,
        status       TEXT NOT NULL,              -- pending | approved | rejected
        decided_by   TEXT,
        decided_at   REAL,
        note         TEXT NOT NULL DEFAULT '',
        options      TEXT NOT NULL,              -- JSON
        context      TEXT NOT NULL,              -- JSON
        PRIMARY KEY (run_id, approval_id)
    );

    CREATE TABLE benchmark_results (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        benchmark_id  TEXT NOT NULL,
        created_at    REAL NOT NULL,
        method        TEXT NOT NULL,
        seed          INTEGER NOT NULL,
        passengers    INTEGER NOT NULL,
        scenario      TEXT NOT NULL DEFAULT 'base',
        metrics       TEXT NOT NULL              -- JSON
    );
    CREATE INDEX ix_bench ON benchmark_results(benchmark_id, method);
    """,
]


def _dumps(v: Any) -> str:
    return json.dumps(v, default=str)


def _loads(v: str | None) -> Any:
    return json.loads(v) if v else None


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self._conn.execute("PRAGMA foreign_keys = ON")
        if self.path != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")
        self.migrate()

    # ------------------------------------------------------------------ plumbing

    def migrate(self) -> int:
        with self._lock:
            version = self._conn.execute("PRAGMA user_version").fetchone()[0]
            for i, sql in enumerate(MIGRATIONS[version:], start=version + 1):
                self._conn.executescript(f"BEGIN; {sql}; PRAGMA user_version = {i}; COMMIT;")
            return len(MIGRATIONS)

    def _exec(self, sql: str, params: Iterable = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, tuple(params))

    def _query(self, sql: str, params: Iterable = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, tuple(params)).fetchall()]

    def close(self) -> None:
        self._conn.close()

    # ------------------------------------------------------------------ runs

    def create_run(self, run_id: str, seed: int, passengers: int, options: dict, trace_path: str | None, source: str = "api") -> None:
        self._exec(
            "INSERT INTO runs(run_id, created_at, status, source, seed, passengers, options, trace_path) VALUES (?,?,?,?,?,?,?,?)",
            (run_id, time.time(), "created", source, seed, passengers, _dumps(options), trace_path),
        )

    def set_status(self, run_id: str, status: str, error: str | None = None) -> None:
        finished = time.time() if status in ("finished", "failed") else None
        self._exec(
            "UPDATE runs SET status=?, error=COALESCE(?, error), finished_at=COALESCE(?, finished_at) WHERE run_id=?",
            (status, error, finished, run_id),
        )

    def finish_run(self, run_id: str, metrics: dict, assignments: list[dict], party_sizes: dict[str, int]) -> None:
        rows = []
        for a in assignments:
            it = a.get("itinerary") or {}
            rows.append(
                (
                    run_id,
                    a["pnr"],
                    a["status"],
                    party_sizes.get(a["pnr"]),
                    a.get("delay_minutes", 0),
                    _dumps(it.get("flight_ids")) if it else None,
                    _dumps(it.get("carriers")) if it else None,
                    it.get("arrival"),
                    it.get("price"),
                    a.get("note", ""),
                )
            )
        with self._lock:
            c = self._conn
            c.execute("BEGIN")
            try:
                c.execute("DELETE FROM assignments WHERE run_id=?", (run_id,))
                c.executemany("INSERT INTO assignments VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
                c.execute(
                    "UPDATE runs SET status='finished', finished_at=?, metrics=? WHERE run_id=?",
                    (time.time(), _dumps(metrics), run_id),
                )
                c.execute("COMMIT")
            except Exception:
                c.execute("ROLLBACK")
                raise

    def list_runs(self, limit: int = 50) -> list[dict]:
        rows = self._query(
            "SELECT run_id, created_at, finished_at, status, source, seed, passengers, metrics FROM runs ORDER BY created_at DESC LIMIT ?",
            (limit,),
        )
        for r in rows:
            r["metrics"] = _loads(r["metrics"])
        return rows

    def get_run(self, run_id: str) -> dict | None:
        rows = self._query("SELECT * FROM runs WHERE run_id=?", (run_id,))
        if not rows:
            return None
        r = rows[0]
        r["options"] = _loads(r["options"])
        r["metrics"] = _loads(r["metrics"]) or {}
        return r

    def get_assignments(self, run_id: str) -> list[dict]:
        rows = self._query("SELECT * FROM assignments WHERE run_id=? ORDER BY pnr", (run_id,))
        out = []
        for r in rows:
            itinerary = None
            if r["flight_ids"]:
                itinerary = {
                    "pnr": r["pnr"],
                    "flight_ids": _loads(r["flight_ids"]),
                    "carriers": _loads(r["carriers"]),
                    "arrival": r["arrival"],
                    "price": r["price"],
                }
            out.append(
                {"pnr": r["pnr"], "status": r["status"], "itinerary": itinerary, "delay_minutes": r["delay_minutes"], "note": r["note"]}
            )
        return out

    def delete_run(self, run_id: str) -> None:
        self._exec("DELETE FROM runs WHERE run_id=?", (run_id,))

    # ------------------------------------------------------------------ approvals

    def save_approval(self, run_id: str, req: dict) -> None:
        decided_at = time.time() if req.get("status") in ("approved", "rejected", "modified") else None
        self._exec(
            """INSERT INTO approvals(run_id, approval_id, pnr, reason, status, decided_by, decided_at, note, options, context)
               VALUES (?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(run_id, approval_id) DO UPDATE SET
                 status=excluded.status, decided_by=excluded.decided_by,
                 decided_at=COALESCE(approvals.decided_at, excluded.decided_at), note=excluded.note,
                 options=excluded.options""",
            (
                run_id,
                req["approval_id"],
                req["pnr"],
                req["reason"],
                req["status"],
                req.get("decided_by"),
                decided_at,
                req.get("note", ""),
                _dumps(req.get("options", [])),
                _dumps(req.get("context", {})),
            ),
        )

    def list_approvals(self, run_id: str) -> list[dict]:
        rows = self._query("SELECT * FROM approvals WHERE run_id=? ORDER BY approval_id", (run_id,))
        for r in rows:
            r["options"] = _loads(r["options"]) or []
            r["context"] = _loads(r["context"]) or {}
        return rows

    # ------------------------------------------------------------------ benchmark

    def save_benchmark(self, benchmark_id: str, rows: list[dict], passengers: int, scenario: str = "base") -> None:
        now = time.time()
        data = [
            (
                benchmark_id,
                now,
                r["method"],
                r["seed"],
                r.get("passengers", passengers),
                r.get("scenario", scenario),
                _dumps({k: v for k, v in r.items() if k not in ("method", "seed", "scenario", "passengers")}),
            )
            for r in rows
        ]
        with self._lock:
            self._conn.execute("BEGIN")
            self._conn.executemany(
                "INSERT INTO benchmark_results(benchmark_id, created_at, method, seed, passengers, scenario, metrics) VALUES (?,?,?,?,?,?,?)",
                data,
            )
            self._conn.execute("COMMIT")

    def latest_benchmark(self) -> list[dict]:
        rows = self._query(
            "SELECT * FROM benchmark_results WHERE benchmark_id = "
            "(SELECT benchmark_id FROM benchmark_results ORDER BY created_at DESC, id DESC LIMIT 1) ORDER BY id"
        )
        return [
            {"method": r["method"], "seed": r["seed"], "scenario": r["scenario"], "passengers": r["passengers"], **_loads(r["metrics"])}
            for r in rows
        ]


_db: Database | None = None
_db_lock = threading.Lock()


def get_db() -> Database:
    """Process-wide database at settings.db_path (created and migrated on first use)."""
    global _db
    with _db_lock:
        if _db is None:
            from .config import settings

            _db = Database(settings.db_path)
        return _db
