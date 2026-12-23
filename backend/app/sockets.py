"""Socket.IO endpoint: authenticated clients send event batches (#20) run programs (#22) and get
hints (#24)."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Callable

import socketio
from pydantic import ValidationError
from redis.exceptions import RedisError

from backend.app import ingest, sandbox
from backend.app.db import Database
from backend.app.hints import Delivery
from backend.app.ingest import IngestError
from backend.app.schedule import Schedule
from backend.app.schemas import BATCH, RUN, RunIn

log = logging.getLogger(__name__)
MAX_MESSAGE_BYTES = 1_000_000
ASK_AGAIN_S = 5
ASK_TRIES = 60  # 5 minutes, after which an answer would be too late anyway
ACTIVITY = {"edit", "run_start", "run_end"}  # what the analysis reads (#23)


def _problems(e: ValidationError) -> list[dict]:
    """What is wrong and where, without echoing the student's text."""
    errors = e.errors(include_input=False, include_url=False, include_context=False)
    return [{"at": ".".join(map(str, x["loc"])), "problem": x["msg"]} for x in errors[:5]]


_asking: set[uuid.UUID] = set()  # sessions whose request has not reached Redis yet


async def ask_for_analysis(schedule: Schedule, session_id: uuid.UUID) -> None:
    """Keeps trying: the student may have stopped typing when Redis is back."""
    if session_id in _asking:
        return
    _asking.add(session_id)
    try:
        for _ in range(ASK_TRIES):
            try:
                return await schedule.active(session_id)
            except RedisError as e:
                log.error("the analysis could not be scheduled: %s", type(e).__name__)
            await asyncio.sleep(ASK_AGAIN_S)
    finally:
        _asking.discard(session_id)


def create_sio(
    get_db: Callable[[], Database | None],
    get_schedule: Callable[[], Schedule | None],
    origins: list[str],
) -> tuple[socketio.AsyncServer, Delivery]:
    sio = socketio.AsyncServer(
        async_mode="asgi",
        cors_allowed_origins=origins,
        max_http_buffer_size=MAX_MESSAGE_BYTES,
        # Handle one client's batches one at a time. In parallel, batch 2 could reach the
        # database before batch 1 and be refused as a gap.
        async_handlers=False,
    )

    delivery = Delivery(sio, get_db)
    running: set[uuid.UUID] = set()  # sessions with a program running

    @sio.event
    async def connect(sid, environ, auth):
        db = get_db()
        if db is None:
            raise socketio.exceptions.ConnectionRefusedError("unavailable")
        auth = auth if isinstance(auth, dict) else {}
        try:
            session_id = await ingest.authenticate(db, auth.get("session_id"), auth.get("token"))
            last_id = await ingest.resume_point(db, session_id)
        except IngestError as e:
            raise socketio.exceptions.ConnectionRefusedError(e.code) from None
        await sio.save_session(sid, {"session_id": session_id})
        # Where to resume: the client resends everything after last_id.
        await sio.emit("ready", {"last_id": last_id}, to=sid)
        delivery.join(sid, session_id)

    @sio.event
    async def disconnect(sid, *_):
        delivery.leave(sid)

    @sio.event
    async def events(sid, data=None):
        try:
            batch = BATCH.validate_python(data)
        except ValidationError as e:
            return {"ok": False, "error": "invalid", "problems": _problems(e)}
        session_id = (await sio.get_session(sid))["session_id"]
        try:
            stored, last_id = await ingest.store_batch(get_db(), session_id, batch)
        except IngestError as e:
            return {"ok": False, "error": e.code, **e.extra}
        except Exception:
            # Without an answer the client could not tell a failure from a slow network.
            log.exception("storing a batch failed (session %s)", session_id)
            return {"ok": False, "error": "server_error"}
        schedule = get_schedule()
        if schedule and stored and any(e.kind in ACTIVITY for e in batch.events):
            # In the background: the acknowledgement does not wait for Redis.
            sio.start_background_task(ask_for_analysis, schedule, session_id)
        return {"ok": True, "stored": stored, "last_id": last_id}

    @sio.event
    async def run(sid, data=None):
        """Start a program. The result follows as a ``run_end`` event."""
        try:
            request = RUN.validate_python(data)
        except ValidationError as e:
            return {"ok": False, "error": "invalid", "problems": _problems(e)}
        session_id = (await sio.get_session(sid))["session_id"]
        try:
            await ingest.resume_point(get_db(), session_id)  # refuses a closed session
        except IngestError as e:
            return {"ok": False, "error": e.code}
        except Exception:
            log.exception("starting a run failed (session %s)", session_id)
            return {"ok": False, "error": "server_error"}
        if session_id in running:
            return {"ok": False, "error": "already_running"}
        running.add(session_id)
        # In the background: this client's keystroke batches wait for its handlers to return.
        sio.start_background_task(_run, sid, session_id, request)
        return {"ok": True}

    async def _run(sid: str, session_id: uuid.UUID, request: RunIn) -> None:
        try:
            result = {"ok": True, **await sandbox.run(request)}
        except sandbox.SandboxError as e:
            log.error("the sandbox did not run a program: %s", e)
            result = {"ok": False, "error": "sandbox_unavailable"}
        finally:
            running.discard(session_id)
        await sio.emit("run_end", {"id": request.id, **result}, to=sid)

    return sio, delivery
