"""Persisted execution events.

Every event is written to the database before it is published, so reconnecting
clients can replay what they missed by sequence number. Payloads are redacted
before they are stored.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.config import ExecutionEvent
from app.security.redaction import redact_value
from app.websocket.manager import hub


def _iso(ts: datetime) -> str:
    # SQLite returns naive datetimes; they were stored in UTC.
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc).isoformat()


def event_to_dict(row: ExecutionEvent, session_id: str) -> Dict[str, Any]:
    return {
        "event_id": row.event_id,
        "session_id": session_id,
        "sequence_number": row.sequence_number,
        "event_type": row.event_type,
        "timestamp": _iso(row.timestamp),
        "payload": json.loads(row.payload) if row.payload else {},
    }


class EventWriter:
    """Writes events for one session. Not thread-safe: use from one run at a time."""

    def __init__(self, db: Session, session_pk: int, session_id: str, start_sequence: int = 0) -> None:
        self._db = db
        self._session_pk = session_pk
        self._session_id = session_id
        self._seq = start_sequence

    @property
    def sequence(self) -> int:
        return self._seq

    def emit(self, event_type: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Persist one event with the next sequence number, then publish it.

        The number is read from the database each time, because the runner and the
        API (chat, manual actions) both write events for the same session. A
        conflicting insert is retried with the next free number.
        """
        clean = redact_value(payload or {})
        event_id = f"evt-{uuid.uuid4().hex}"
        now = datetime.now(timezone.utc)
        for attempt in range(5):
            last = self._db.scalar(
                select(func.max(ExecutionEvent.sequence_number)).where(
                    ExecutionEvent.test_session_id == self._session_pk
                )
            ) or 0
            sequence = last + 1
            row = ExecutionEvent(
                event_id=event_id,
                test_session_id=self._session_pk,
                sequence_number=sequence,
                event_type=event_type,
                timestamp=now,
                payload=json.dumps(clean, default=str),
            )
            self._db.add(row)
            try:
                self._db.commit()
                break
            except IntegrityError:
                self._db.rollback()
                if attempt == 4:
                    raise
        self._seq = sequence
        message = {
            "event_id": event_id,
            "session_id": self._session_id,
            "sequence_number": sequence,
            "event_type": event_type,
            "timestamp": _iso(now),
            "payload": json.loads(row.payload),
        }
        hub.publish(self._session_id, message)
        return message


def writer_for(db: Session, session_pk: int, session_id: str) -> EventWriter:
    """An EventWriter that continues the session's existing sequence numbers."""
    from sqlalchemy import func, select

    last = db.scalar(
        select(func.max(ExecutionEvent.sequence_number)).where(ExecutionEvent.test_session_id == session_pk)
    ) or 0
    return EventWriter(db, session_pk, session_id, start_sequence=last)


def load_events(db: Session, session_pk: int, session_id: str, after: int = 0, limit: int = 500):
    from sqlalchemy import select

    rows = db.scalars(
        select(ExecutionEvent)
        .where(ExecutionEvent.test_session_id == session_pk, ExecutionEvent.sequence_number > after)
        .order_by(ExecutionEvent.sequence_number)
        .limit(limit)
    ).all()
    return [event_to_dict(r, session_id) for r in rows]
