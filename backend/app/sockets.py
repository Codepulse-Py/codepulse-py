"""Socket.IO endpoint: authenticated clients send event batches and get an acknowledgement (#20)."""

from __future__ import annotations

import logging
from collections.abc import Callable

import socketio
from pydantic import ValidationError

from backend.app import ingest
from backend.app.db import Database
from backend.app.ingest import IngestError
from backend.app.schemas import BATCH

log = logging.getLogger(__name__)
MAX_MESSAGE_BYTES = 1_000_000


def _problems(e: ValidationError) -> list[dict]:
    """What is wrong and where, without echoing the student's text."""
    errors = e.errors(include_input=False, include_url=False, include_context=False)
    return [{"at": ".".join(map(str, x["loc"])), "problem": x["msg"]} for x in errors[:5]]


def create_sio(get_db: Callable[[], Database | None], origins: list[str]) -> socketio.AsyncServer:
    sio = socketio.AsyncServer(
        async_mode="asgi",
        cors_allowed_origins=origins,
        max_http_buffer_size=MAX_MESSAGE_BYTES,
        # Handle one client's batches one at a time. In parallel, batch 2 could reach the
        # database before batch 1 and be refused as a gap.
        async_handlers=False,
    )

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
        return {"ok": True, "stored": stored, "last_id": last_id}

    return sio
