"""CodePulse-Py API: sessions and consent over REST, keystroke events over Socket.IO (#20).

See docs/ingest.md for the protocol.
"""

import asyncio
import logging
import os
import uuid
from contextlib import asynccontextmanager
from typing import Annotated

import socketio
from fastapi import Depends, FastAPI, Header, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from redis.exceptions import RedisError

from backend.app import ingest
from backend.app.dashboard import MIN_TOKEN, Dashboard, allowed, dashboard
from backend.app.db import Database
from backend.app.ingest import IngestError
from backend.app.schedule import SPEED, Schedule
from backend.app.schemas import SessionIn, SessionOut
from backend.app.sockets import create_sio

log = logging.getLogger(__name__)
ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",")


@asynccontextmanager
async def lifespan(app: FastAPI):
    url = os.getenv("DATABASE_URL")
    if url:
        db = Database(url)
        await db.create_tables()
        app.state.db = db
    if os.getenv("REDIS_URL"):
        app.state.schedule = Schedule(os.environ["REDIS_URL"])
    sending = asyncio.create_task(delivery.run())
    yield
    sending.cancel()
    if app.state.schedule:
        await app.state.schedule.close()
        app.state.schedule = None
    if url:
        app.state.db = None
        await db.close()


app = FastAPI(title="CodePulse-Py API", version="0.2.0", lifespan=lifespan)
app.state.db = None
app.state.schedule = None
app.add_middleware(
    CORSMiddleware,
    allow_origins=ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
)
sio, delivery = create_sio(lambda: app.state.db, lambda: app.state.schedule, ORIGINS)
app.mount("/socket.io", socketio.ASGIApp(sio, socketio_path="socket.io"))


def get_db() -> Database:
    if app.state.db is None:
        raise HTTPException(503, "no database configured")
    return app.state.db


Db = Annotated[Database, Depends(get_db)]


async def own_session(
    session_id: str, db: Db, authorization: Annotated[str, Header()] = ""
) -> uuid.UUID:
    """The session in the path, if the bearer token is that session's token."""
    scheme, _, token = authorization.partition(" ")
    try:
        if scheme.lower() != "bearer":
            raise IngestError("unauthorized")
        return await ingest.authenticate(db, session_id, token)
    except IngestError as e:
        raise HTTPException(401, e.code) from None


OwnSession = Annotated[uuid.UUID, Depends(own_session)]


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "service": "api",
        "clock_speed": SPEED,
        "deps": {
            "database": bool(os.getenv("DATABASE_URL")),
            "redis": bool(os.getenv("REDIS_URL")),
            "sandbox": bool(os.getenv("SANDBOX_SOCKET")),
            "llm": bool(os.getenv("LLM_URL")),
        },
    }


@app.get("/api/dashboard")
async def instructor_dashboard(
    response: Response, db: Db, authorization: Annotated[str, Header()] = ""
) -> Dashboard:
    """For the instructor. Off unless INSTRUCTOR_TOKEN is set (docs/dashboard.md)."""
    expected = os.getenv("INSTRUCTOR_TOKEN", "")
    if len(expected) < MIN_TOKEN:
        raise HTTPException(403, "dashboard_off")
    if not allowed(expected, authorization):
        raise HTTPException(401, "unauthorized")
    response.headers["Cache-Control"] = "no-store"
    return await dashboard(db)


@app.post("/api/sessions", status_code=201)
async def start_session(req: SessionIn, db: Db) -> SessionOut:
    """Open a session. Consent is part of the request: without it nothing is recorded."""
    session_id, token = await ingest.create_session(db, req)
    return SessionOut(session_id=str(session_id), token=token)


@app.post("/api/sessions/{session_id}/end")
async def end_session(session_id: OwnSession, db: Db) -> dict:
    await ingest.end_session(db, session_id)
    return {"ended": True}


@app.post("/api/sessions/{session_id}/withdraw")
async def withdraw_consent(session_id: OwnSession, db: Db) -> dict:
    """Withdraw consent: everything from the session is deleted and it accepts no more."""
    deleted = await ingest.withdraw(db, session_id)
    if app.state.schedule:
        try:
            await app.state.schedule.forget(session_id)
        except RedisError as e:  # what is left there is deleted within an hour
            log.error("the cache was not cleared: %s", type(e).__name__)
    return {"withdrawn": True, "events_deleted": deleted}
