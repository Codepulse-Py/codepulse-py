"""Create sessions under consent and store their event batches in order, exactly once (#20)."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid

from sqlalchemy import delete, func, insert, select

from backend.app.db import CodingSession, Consent, Database, Detection, Hint, StoredEvent
from backend.app.schemas import Batch, SessionIn

COMMON = {"id", "t", "file", "kind"}


class IngestError(Exception):
    """A refused request. ``code`` is part of the API; ``extra`` goes to the client."""

    def __init__(self, code: str, **extra):
        super().__init__(code)
        self.code = code
        self.extra = extra


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def create_session(db: Database, req: SessionIn) -> tuple[uuid.UUID, str]:
    """Record the consent and open a session; returns its id and secret token."""
    token = secrets.token_urlsafe(32)
    async with db.session.begin() as s:
        row = CodingSession(
            participant=req.participant, assignment=req.assignment, token_hash=_hash(token)
        )
        s.add(row)
        await s.flush()
        s.add(Consent(session_id=row.id, version=req.consent.version))
    return row.id, token


async def _load(s, session_id: uuid.UUID, lock: bool = False) -> tuple[CodingSession, Consent]:
    query = (
        select(CodingSession, Consent)
        .join(Consent, Consent.session_id == CodingSession.id)
        .where(CodingSession.id == session_id)
    )
    if lock:
        query = query.with_for_update()
    found = (await s.execute(query)).one_or_none()
    if found is None:
        raise IngestError("unauthorized")
    return found[0], found[1]


def _check_open(row: CodingSession, consent: Consent) -> None:
    if consent.withdrawn_at is not None:
        raise IngestError("consent_withdrawn")
    if row.ended_at is not None:
        raise IngestError("session_ended")


async def authenticate(db: Database, session_id: str, token: str) -> uuid.UUID:
    """The session's id if the token is its own. Unknown ids and wrong tokens look the same."""
    try:
        sid = uuid.UUID(session_id)
    except (ValueError, AttributeError, TypeError):
        raise IngestError("unauthorized") from None
    async with db.session() as s:
        row, _ = await _load(s, sid)
    if not isinstance(token, str) or not hmac.compare_digest(_hash(token), row.token_hash):
        raise IngestError("unauthorized")
    return sid


async def resume_point(db: Database, session_id: uuid.UUID) -> int:
    """Last stored event id of an open session."""
    async with db.session() as s:
        row, consent = await _load(s, session_id)
        _check_open(row, consent)
        return row.last_event_id


async def store_batch(db: Database, session_id: uuid.UUID, batch: Batch) -> tuple[int, int]:
    """Store the batch's new events; returns (events stored, last stored event id).

    Events already stored are skipped, so a client can safely resend a batch whose
    acknowledgement it never got. A batch that would leave a hole is refused: one missing edit
    would make every later code state wrong. The row lock keeps this true with two connections.
    """
    async with db.session.begin() as s:
        row, consent = await _load(s, session_id, lock=True)
        _check_open(row, consent)
        if batch.events[0].id > row.last_event_id + 1:
            raise IngestError("gap", expected=row.last_event_id + 1)
        new = [e for e in batch.events if e.id > row.last_event_id]
        if new:
            await s.execute(
                insert(StoredEvent),
                [
                    {
                        "session_id": session_id,
                        "event_id": e.id,
                        "t_ms": e.t,
                        "file": e.file,
                        "kind": e.kind,
                        "data": e.model_dump(exclude=COMMON),
                    }
                    for e in new
                ],
            )
            row.last_event_id = new[-1].id
        return len(new), row.last_event_id


async def end_session(db: Database, session_id: uuid.UUID) -> None:
    async with db.session.begin() as s:
        row, _ = await _load(s, session_id, lock=True)
        if row.ended_at is None:
            row.ended_at = func.now()


async def withdraw(db: Database, session_id: uuid.UUID) -> int:
    """Withdraw consent: delete the session's events and what was concluded from them, and close it.
    Returns events deleted."""
    async with db.session.begin() as s:
        row, consent = await _load(s, session_id, lock=True)
        gone = await s.execute(delete(StoredEvent).where(StoredEvent.session_id == session_id))
        await s.execute(delete(Hint).where(Hint.session_id == session_id))
        await s.execute(delete(Detection).where(Detection.session_id == session_id))
        if consent.withdrawn_at is None:
            consent.withdrawn_at = func.now()
        if row.ended_at is None:
            row.ended_at = func.now()
        return gone.rowcount


async def load_events(db: Database, session_id: uuid.UUID) -> list[StoredEvent]:
    """A session's events in the order they happened."""
    query = (
        select(StoredEvent)
        .where(StoredEvent.session_id == session_id)
        .order_by(StoredEvent.event_id)
    )
    async with db.session() as s:
        return list((await s.scalars(query)).all())
