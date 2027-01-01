"""SQLite persistence layer (pure Python, WAL mode)."""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Iterable, List, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS elders (
    elder_id  TEXT PRIMARY KEY,
    name      TEXT,
    room      TEXT,
    device_id TEXT,
    mobility  TEXT,
    notes     TEXT
);
CREATE TABLE IF NOT EXISTS vitals (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ts         REAL,
    elder_id   TEXT,
    device_id  TEXT,
    heart_rate REAL,
    spo2       REAL,
    battery    REAL,
    online     INTEGER
);
CREATE TABLE IF NOT EXISTS events (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts       REAL,
    kind     TEXT,
    elder_id TEXT,
    level    TEXT,
    message  TEXT,
    payload  TEXT
);
CREATE TABLE IF NOT EXISTS patrol_logs (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        REAL,
    patrol_id TEXT,
    waypoint  TEXT,
    index_no  INTEGER,
    total     INTEGER,
    state     TEXT
);
CREATE TABLE IF NOT EXISTS med_logs (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        REAL,
    task_id   TEXT,
    elder_id  TEXT,
    med_name  TEXT,
    state     TEXT,
    message   TEXT
);
CREATE TABLE IF NOT EXISTS patrol_reports (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          REAL,
    patrol_id   TEXT,
    outcome     TEXT,
    visited     INTEGER,
    skipped     INTEGER,
    total       INTEGER,
    duration_s  REAL,
    payload     TEXT
);
CREATE INDEX IF NOT EXISTS idx_vitals_ts ON vitals(ts);
CREATE INDEX IF NOT EXISTS idx_vitals_elder_ts ON vitals(elder_id, ts);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
CREATE INDEX IF NOT EXISTS idx_events_kind ON events(kind);
CREATE INDEX IF NOT EXISTS idx_med_elder ON med_logs(elder_id);
"""


class Storage:
    """SQLite persistence helper.

    One connection per instance, shared with ``check_same_thread=False`` for
    convenience; every statement goes through ``_locked`` so concurrent
    callers (timer threads, HTTP handlers) cannot interleave on the same
    sqlite3 connection.
    """

    def __init__(self, path: str | Path):
        self.path = str(path)
        parent = Path(self.path).parent
        if str(parent) not in ("", "."):
            parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, timeout=15.0, check_same_thread=False)
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    def close(self) -> None:
        try:
            with self._lock:
                self._conn.close()
        except Exception:  # pragma: no cover - best effort
            pass

    # --------------------------------------------------------------- internal
    def _exec(self, sql: str, params=()) -> None:
        with self._lock:
            self._conn.execute(sql, params)
            self._conn.commit()

    def _exec_many(self, sql: str, rows) -> None:
        with self._lock:
            self._conn.executemany(sql, rows)
            self._conn.commit()

    def _query(self, sql: str, params=()):
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    # ---------------------------------------------------------------- elders
    def upsert_elders(self, elders: Iterable[dict]) -> None:
        rows = [
            (
                e["id"],
                e.get("name", ""),
                e.get("room", ""),
                e.get("device_id", ""),
                e.get("mobility", ""),
                e.get("notes", ""),
            )
            for e in elders
        ]
        self._exec_many(
            "INSERT OR REPLACE INTO elders "
            "(elder_id, name, room, device_id, mobility, notes) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            rows,
        )

    # ---------------------------------------------------------------- writes
    def record_vital(self, sample: dict) -> None:
        self._exec(
            "INSERT INTO vitals "
            "(ts, elder_id, device_id, heart_rate, spo2, battery, online) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                sample.get("ts"),
                sample.get("elder_id"),
                sample.get("device_id"),
                sample.get("heart_rate"),
                sample.get("spo2"),
                sample.get("battery"),
                1 if sample.get("online") else 0,
            ),
        )

    def record_event(self, event: dict) -> None:
        payload = event.get("alert") if "alert" in event else None
        self._exec(
            "INSERT INTO events (ts, kind, elder_id, level, message, payload) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                event.get("timestamp"),
                event.get("kind"),
                event.get("elder_id"),
                event.get("level"),
                event.get("message"),
                json.dumps(payload, ensure_ascii=False) if payload else None,
            ),
        )

    def record_patrol(self, progress: dict) -> None:
        self._exec(
            "INSERT INTO patrol_logs "
            "(ts, patrol_id, waypoint, index_no, total, state) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                progress.get("timestamp"),
                progress.get("patrol_id"),
                progress.get("waypoint"),
                progress.get("index"),
                progress.get("total"),
                progress.get("state", "arrived"),
            ),
        )

    def record_med(self, task: dict) -> None:
        self._exec(
            "INSERT INTO med_logs (ts, task_id, elder_id, med_name, state, message) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                task.get("updated_at", task.get("created_at")),
                task.get("task_id"),
                task.get("elder_id"),
                task.get("med_name"),
                task.get("state"),
                task.get("message"),
            ),
        )

    def record_patrol_report(self, report: dict) -> None:
        """Persist one finished patrol round (outcome + full JSON payload)."""
        visited = report.get("visited") or []
        skipped = report.get("skipped") or []
        self._exec(
            "INSERT INTO patrol_reports "
            "(ts, patrol_id, outcome, visited, skipped, total, duration_s, payload) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                report.get("finished_at"),
                report.get("patrol_id"),
                report.get("outcome", "completed" if report.get("success") else "failed"),
                len(visited),
                len(skipped),
                report.get("total"),
                report.get("duration_s"),
                json.dumps(report, ensure_ascii=False),
            ),
        )

    # ---------------------------------------------------------------- reads
    def count(self, table: str) -> int:
        if table not in (
            "elders", "vitals", "events", "patrol_logs", "med_logs", "patrol_reports"
        ):
            raise ValueError(f"unknown table {table!r}")
        rows = self._query(f"SELECT COUNT(*) FROM {table}")
        return int(rows[0][0])

    def recent_events(self, limit: int = 20) -> List[dict]:
        rows = self._query(
            "SELECT ts, kind, elder_id, message FROM events ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [
            {"ts": r[0], "kind": r[1], "elder_id": r[2], "message": r[3]}
            for r in rows
        ]

    def recent_patrol(self, limit: int = 20) -> List[dict]:
        rows = self._query(
            "SELECT ts, patrol_id, waypoint, index_no, total, state "
            "FROM patrol_logs ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [
            {
                "ts": r[0],
                "patrol_id": r[1],
                "waypoint": r[2],
                "index": r[3],
                "total": r[4],
                "state": r[5],
            }
            for r in rows
        ]

    def recent_med(self, limit: int = 20) -> List[dict]:
        rows = self._query(
            "SELECT ts, task_id, elder_id, med_name, state, message "
            "FROM med_logs ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [
            {
                "ts": r[0],
                "task_id": r[1],
                "elder_id": r[2],
                "med_name": r[3],
                "state": r[4],
                "message": r[5],
            }
            for r in rows
        ]

    def recent_patrol_reports(self, limit: int = 20) -> List[dict]:
        rows = self._query(
            "SELECT ts, patrol_id, outcome, visited, skipped, total, duration_s "
            "FROM patrol_reports ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [
            {
                "ts": r[0],
                "patrol_id": r[1],
                "outcome": r[2],
                "visited": r[3],
                "skipped": r[4],
                "total": r[5],
                "duration_s": r[6],
            }
            for r in rows
        ]

    def alert_history(self, elder_id: Optional[str] = None, limit: int = 20) -> List[dict]:
        """Health alert state changes (alert_created / escalated / acknowledged / resolved)."""
        if elder_id:
            rows = self._query(
                "SELECT ts, kind, elder_id, message FROM events "
                "WHERE kind LIKE 'alert_%' AND elder_id = ? ORDER BY id DESC LIMIT ?",
                (elder_id, limit),
            )
        else:
            rows = self._query(
                "SELECT ts, kind, elder_id, message FROM events "
                "WHERE kind LIKE 'alert_%' ORDER BY id DESC LIMIT ?",
                (limit,),
            )
        return [
            {"ts": r[0], "kind": r[1], "elder_id": r[2], "message": r[3]}
            for r in rows
        ]

    def vitals_since(
        self, elder_id: str, since_ts: float, limit: int = 100
    ) -> List[dict]:
        """Recent vitals samples for one elder (for trend display / export)."""
        rows = self._query(
            "SELECT ts, heart_rate, spo2, battery, online FROM vitals "
            "WHERE elder_id = ? AND ts >= ? ORDER BY ts DESC LIMIT ?",
            (elder_id, since_ts, limit),
        )
        return [
            {
                "ts": r[0],
                "heart_rate": r[1],
                "spo2": r[2],
                "battery": r[3],
                "online": bool(r[4]),
            }
            for r in rows
        ]

    def prune_vitals(self, older_than_ts: float) -> int:
        """Delete vitals older than a timestamp (retention); returns row count."""
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM vitals WHERE ts < ?", (older_than_ts,)
            )
            self._conn.commit()
            return int(cur.rowcount)
