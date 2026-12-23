"""Send each student's hints to their page (#24).

The worker writes hints to the database. This looks there once a second for the sessions that are
connected and sends a session's whole list when it has changed, so a reload, a lost connection or a
restart needs no special case.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Callable

import socketio
from sqlalchemy import func, select, update

from backend.app.db import Database, Hint

log = logging.getLogger(__name__)
EVERY_S = 1.0
ACK_S = 5


async def state(db: Database, sessions: set[uuid.UUID]) -> dict[uuid.UUID, tuple[int, int]]:
    """(hints, resolved hints) of each session that has any."""
    query = (
        select(Hint.session_id, func.count(), func.count(Hint.resolved_at))
        .where(Hint.session_id.in_(sessions))
        .group_by(Hint.session_id)
    )
    async with db.session() as s:
        return {sid: (n, done) for sid, n, done in await s.execute(query)}


async def hints_of(db: Database, session_id: uuid.UUID) -> list[dict]:
    """What the page shows. The label stays out: it would answer the question of level 1."""
    query = select(Hint).where(Hint.session_id == session_id).order_by(Hint.id)
    async with db.session() as s:
        return [
            {"id": h.id, "level": h.level, "line": h.line, "resolved": h.resolved_at is not None}
            | h.content
            for h in await s.scalars(query)
        ]


async def delivered(db: Database, ids: list[int]) -> None:
    async with db.session.begin() as s:
        await s.execute(
            update(Hint)
            .where(Hint.id.in_(ids), Hint.delivered_at.is_(None))
            .values(delivered_at=func.now())
        )


class Delivery:
    def __init__(self, sio: socketio.AsyncServer, get_db: Callable[[], Database | None]):
        self.sio, self.get_db = sio, get_db
        self.connected: dict[str, uuid.UUID] = {}  # socket id -> session
        self._sent: dict[str, tuple[int, int]] = {}
        self._tasks: set[asyncio.Task] = set()

    def join(self, sid: str, session_id: uuid.UUID) -> None:
        self.connected[sid] = session_id

    def leave(self, sid: str) -> None:
        self.connected.pop(sid, None)
        self._sent.pop(sid, None)

    async def run(self) -> None:
        while True:
            try:
                await self.look()
            except Exception as e:  # the database is away, for example; the next look tries again
                log.error("hints could not be read: %s", type(e).__name__)
            await asyncio.sleep(EVERY_S)

    async def look(self) -> None:
        db = self.get_db()
        if db is None or not self.connected:
            return
        now = await state(db, set(self.connected.values()))
        for sid, session_id in list(self.connected.items()):
            if session_id in now and self._sent.get(sid) != now[session_id]:
                self._sent[sid] = now[session_id]
                task = asyncio.create_task(self._send(db, sid, session_id))
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)

    async def _send(self, db: Database, sid: str, session_id: uuid.UUID) -> None:
        try:
            hints = await hints_of(db, session_id)
            # ``sio.call`` is not allowed with ``async_handlers=False``.
            received = asyncio.Event()
            await self.sio.emit("hints", hints, to=sid, callback=lambda *_: received.set())
            await asyncio.wait_for(received.wait(), ACK_S)
            await delivered(db, [h["id"] for h in hints])
        except Exception as e:
            self._sent.pop(sid, None)  # send it again
            log.warning("hints were not delivered: %s", type(e).__name__)
