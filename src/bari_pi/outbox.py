"""Durable SQLite outbox for intermittently connected BARI PI edge gateways.

The outbox is transport-agnostic. A broker callback can enqueue validated
Observation instances, while a separately scheduled flusher delivers them to
an injected sink with bounded exponential retry and dead-letter handling.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import math
import os
import sqlite3
import threading
from typing import Callable

from .core import Domain, Observation


class OutboxConflictError(ValueError):
    """An event ID already exists locally with different content."""


class OutboxFullError(RuntimeError):
    """The configured local outbox capacity has been reached."""


@dataclass(frozen=True)
class OutboxFlushReport:
    attempted: int
    delivered: int
    retried: int
    dead_lettered: int
    pending: int
    dead_letter_count: int


class DurableObservationOutbox:
    """File-backed SQLite event queue with at-least-once delivery semantics."""

    def __init__(self, database_path: str, *, max_events: int = 100_000):
        if not isinstance(database_path, str) or not database_path.strip():
            raise ValueError("database_path must be a non-empty path")
        if isinstance(max_events, bool) or not isinstance(max_events, int) or not 1 <= max_events <= 1_000_000:
            raise ValueError("max_events must be an integer between 1 and 1000000")
        self.max_events = max_events
        self.database_path = database_path
        if database_path != ":memory:" and not database_path.startswith("file:"):
            parent = os.path.dirname(os.path.abspath(database_path))
            os.makedirs(parent, mode=0o700, exist_ok=True)
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(
            database_path, timeout=5.0, check_same_thread=False
        )
        self._connection.row_factory = sqlite3.Row
        with self._lock:
            self._connection.execute("PRAGMA busy_timeout=5000")
            self._connection.execute("PRAGMA synchronous=FULL")
            if database_path != ":memory:":
                self._connection.execute("PRAGMA journal_mode=WAL")
            self._connection.execute(
                """
                CREATE TABLE IF NOT EXISTS observation_outbox (
                    event_id TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    next_retry_at TEXT NOT NULL,
                    last_attempt_at TEXT,
                    last_error_type TEXT,
                    status TEXT NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending', 'dead_letter'))
                )
                """
            )
            self._connection.execute(
                "CREATE INDEX IF NOT EXISTS ix_observation_outbox_due "
                "ON observation_outbox(status, next_retry_at, created_at)"
            )
            self._connection.commit()

    @staticmethod
    def _now(value: datetime | None = None) -> datetime:
        current = value or datetime.now(timezone.utc)
        if current.tzinfo is None or current.utcoffset() is None:
            raise ValueError("outbox time must be timezone-aware")
        return current.astimezone(timezone.utc)

    @staticmethod
    def _serialize(observation: Observation) -> str:
        observation.validate()
        payload = {
            "event_id": observation.event_id,
            "domain": observation.domain.value,
            "source_id": observation.source_id,
            "metric": observation.metric,
            "value": float(observation.value),
            "unit": observation.unit,
            "observed_at": observation.observed_at.astimezone(timezone.utc).isoformat(),
            "quality": float(observation.quality),
        }
        if observation.asset_id is not None:
            payload["asset_id"] = observation.asset_id
        return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)

    @staticmethod
    def _deserialize(payload: str) -> Observation:
        data = json.loads(payload)
        event = Observation(
            event_id=data["event_id"],
            domain=Domain(data["domain"]),
            source_id=data["source_id"],
            metric=data["metric"],
            value=float(data["value"]),
            unit=data["unit"],
            observed_at=datetime.fromisoformat(data["observed_at"]),
            quality=float(data["quality"]),
            asset_id=data.get("asset_id"),
        )
        event.validate()
        return event

    def enqueue(self, observation: Observation) -> bool:
        """Persist an event; return False for an identical already-queued event."""
        payload_json = self._serialize(observation)
        now = self._now().isoformat()
        with self._lock:
            existing = self._connection.execute(
                "SELECT payload_json FROM observation_outbox WHERE event_id = ?",
                (observation.event_id,),
            ).fetchone()
            if existing is not None:
                if existing["payload_json"] == payload_json:
                    return False
                raise OutboxConflictError(
                    "event_id already exists in the local outbox with different content"
                )
            total = self._connection.execute(
                "SELECT COUNT(*) FROM observation_outbox"
            ).fetchone()[0]
            if int(total) >= self.max_events:
                raise OutboxFullError(
                    "outbox capacity reached; flush pending events or review/archive dead letters"
                )
            self._connection.execute(
                """
                INSERT INTO observation_outbox (
                    event_id, payload_json, created_at, attempts, next_retry_at, status
                ) VALUES (?, ?, ?, 0, ?, 'pending')
                """,
                (observation.event_id, payload_json, now, now),
            )
            self._connection.commit()
            return True

    def flush(
        self,
        sink: Callable[[Observation], object],
        *,
        batch_size: int = 50,
        max_attempts: int = 8,
        base_backoff_seconds: float = 5.0,
        max_backoff_seconds: float = 300.0,
        now: datetime | None = None,
    ) -> OutboxFlushReport:
        """Attempt one bounded delivery pass; no internal sleep or background loop."""
        if not callable(sink):
            raise ValueError("sink must be callable")
        if not 1 <= batch_size <= 250:
            raise ValueError("batch_size must be between 1 and 250")
        if not 1 <= max_attempts <= 20:
            raise ValueError("max_attempts must be between 1 and 20")
        if (
            not math.isfinite(base_backoff_seconds)
            or not math.isfinite(max_backoff_seconds)
            or base_backoff_seconds <= 0
            or max_backoff_seconds < base_backoff_seconds
            or max_backoff_seconds > 86_400
        ):
            raise ValueError("backoff values must be finite and bounded")

        current = self._now(now)
        with self._lock:
            records = self._connection.execute(
                """
                SELECT event_id, payload_json, attempts
                FROM observation_outbox
                WHERE status = 'pending' AND next_retry_at <= ?
                ORDER BY created_at, event_id
                LIMIT ?
                """,
                (current.isoformat(), batch_size),
            ).fetchall()

        delivered = retried = dead_lettered = 0
        for record in records:
            attempts = int(record["attempts"]) + 1
            with self._lock:
                self._connection.execute(
                    """
                    UPDATE observation_outbox
                    SET attempts = ?, last_attempt_at = ?
                    WHERE event_id = ? AND status = 'pending'
                    """,
                    (attempts, current.isoformat(), record["event_id"]),
                )
                self._connection.commit()

            try:
                event = self._deserialize(record["payload_json"])
                sink(event)
            except Exception as exc:
                error_type = type(exc).__name__
                with self._lock:
                    if attempts >= max_attempts:
                        self._connection.execute(
                            """
                            UPDATE observation_outbox
                            SET status = 'dead_letter', last_error_type = ?
                            WHERE event_id = ?
                            """,
                            (error_type, record["event_id"]),
                        )
                        dead_lettered += 1
                    else:
                        delay = min(
                            base_backoff_seconds * (2 ** (attempts - 1)),
                            max_backoff_seconds,
                        )
                        retry_at = (current + timedelta(seconds=delay)).isoformat()
                        self._connection.execute(
                            """
                            UPDATE observation_outbox
                            SET next_retry_at = ?, last_error_type = ?
                            WHERE event_id = ?
                            """,
                            (retry_at, error_type, record["event_id"]),
                        )
                        retried += 1
                    self._connection.commit()
            else:
                with self._lock:
                    self._connection.execute(
                        "DELETE FROM observation_outbox WHERE event_id = ?",
                        (record["event_id"],),
                    )
                    self._connection.commit()
                    delivered += 1

        with self._lock:
            pending = self._connection.execute(
                "SELECT COUNT(*) FROM observation_outbox WHERE status = 'pending'"
            ).fetchone()[0]
            dead_count = self._connection.execute(
                "SELECT COUNT(*) FROM observation_outbox WHERE status = 'dead_letter'"
            ).fetchone()[0]

        return OutboxFlushReport(
            attempted=len(records),
            delivered=delivered,
            retried=retried,
            dead_lettered=dead_lettered,
            pending=int(pending),
            dead_letter_count=int(dead_count),
        )

    def status(self) -> dict[str, int | str | bool | None]:
        with self._lock:
            pending = self._connection.execute(
                "SELECT COUNT(*) FROM observation_outbox WHERE status = 'pending'"
            ).fetchone()[0]
            dead = self._connection.execute(
                "SELECT COUNT(*) FROM observation_outbox WHERE status = 'dead_letter'"
            ).fetchone()[0]
            oldest = self._connection.execute(
                "SELECT MIN(created_at) FROM observation_outbox WHERE status = 'pending'"
            ).fetchone()[0]
        total = int(pending) + int(dead)
        return {
            "pending_count": int(pending),
            "dead_letter_count": int(dead),
            "total_count": total,
            "max_events": self.max_events,
            "capacity_reached": total >= self.max_events,
            "oldest_pending_at": oldest,
        }

    def prometheus_metrics(self, *, now: datetime | None = None) -> str:
        """Return bounded Prometheus gauges for embedding in a local edge exporter."""
        current = self._now(now)
        status = self.status()
        oldest = status["oldest_pending_at"]
        age_seconds = 0.0
        if oldest:
            oldest_time = self._now(datetime.fromisoformat(str(oldest)))
            age_seconds = max(0.0, (current - oldest_time).total_seconds())
        lines = [
            "# HELP bari_pi_edge_outbox_pending_events Pending durable edge observations.",
            "# TYPE bari_pi_edge_outbox_pending_events gauge",
            f"bari_pi_edge_outbox_pending_events {status['pending_count']}",
            "# HELP bari_pi_edge_outbox_dead_letter_events Dead-lettered edge observations.",
            "# TYPE bari_pi_edge_outbox_dead_letter_events gauge",
            f"bari_pi_edge_outbox_dead_letter_events {status['dead_letter_count']}",
            "# HELP bari_pi_edge_outbox_oldest_pending_age_seconds Age of the oldest pending observation.",
            "# TYPE bari_pi_edge_outbox_oldest_pending_age_seconds gauge",
            f"bari_pi_edge_outbox_oldest_pending_age_seconds {age_seconds:.6f}",
            "# HELP bari_pi_edge_outbox_capacity_events Configured total row capacity.",
            "# TYPE bari_pi_edge_outbox_capacity_events gauge",
            f"bari_pi_edge_outbox_capacity_events {self.max_events}",
        ]
        return "\n".join(lines) + "\n"
    def discard_dead_letter(self, event_id: str) -> bool:
        """Permanently discard a reviewed dead letter after external evidence retention."""
        if not isinstance(event_id, str) or not event_id.strip():
            raise ValueError("event_id is required")
        with self._lock:
            result = self._connection.execute(
                "DELETE FROM observation_outbox WHERE event_id = ? AND status = 'dead_letter'",
                (event_id,),
            )
            self._connection.commit()
            return result.rowcount == 1

    def list_dead_letters(self, limit: int = 100) -> list[dict[str, str | int | None]]:
        if not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT event_id, created_at, attempts, last_attempt_at, last_error_type
                FROM observation_outbox
                WHERE status = 'dead_letter'
                ORDER BY created_at, event_id
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def retry_dead_letter(self, event_id: str) -> bool:
        if not isinstance(event_id, str) or not event_id.strip():
            raise ValueError("event_id is required")
        now = self._now().isoformat()
        with self._lock:
            result = self._connection.execute(
                """
                UPDATE observation_outbox
                SET status = 'pending', attempts = 0, next_retry_at = ?,
                    last_error_type = NULL, last_attempt_at = NULL
                WHERE event_id = ? AND status = 'dead_letter'
                """,
                (now, event_id),
            )
            self._connection.commit()
            return result.rowcount == 1

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()
