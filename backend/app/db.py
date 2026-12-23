"""PostgreSQL tables for consent, sessions, events (#20), detections (#23) and hints (#24)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, String, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

Timestamp = DateTime(timezone=True)


class Base(DeclarativeBase):
    pass


class CodingSession(Base):
    """One participant working on one assignment."""

    __tablename__ = "sessions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    participant: Mapped[str] = mapped_column(String(64), index=True)
    assignment: Mapped[str] = mapped_column(String(64))
    token_hash: Mapped[str] = mapped_column(String(64))
    last_event_id: Mapped[int] = mapped_column(BigInteger, default=0)
    started_at: Mapped[datetime] = mapped_column(Timestamp, server_default=func.now())
    ended_at: Mapped[datetime | None] = mapped_column(Timestamp)


class Consent(Base):
    """The consent a session was started under. Kept after withdrawal as the record of it."""

    __tablename__ = "consents"

    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sessions.id", ondelete="CASCADE"), primary_key=True
    )
    version: Mapped[str] = mapped_column(String(32))
    accepted_at: Mapped[datetime] = mapped_column(Timestamp, server_default=func.now())
    withdrawn_at: Mapped[datetime | None] = mapped_column(Timestamp)


class StoredEvent(Base):
    __tablename__ = "events"

    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sessions.id", ondelete="CASCADE"), primary_key=True
    )
    event_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    t_ms: Mapped[int] = mapped_column(BigInteger)  # client clock
    received_at: Mapped[datetime] = mapped_column(Timestamp, server_default=func.now())
    file: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(16))
    data: Mapped[dict] = mapped_column(JSONB)  # the fields specific to ``kind``


class Detection(Base):
    """The model's answer about one detector episode; ``flagged`` if it is confident enough."""

    __tablename__ = "detections"
    __table_args__ = (UniqueConstraint("session_id", "start_ms", "file", "detector", "rule"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sessions.id", ondelete="CASCADE"))
    start_ms: Mapped[int] = mapped_column(BigInteger)  # client clock, when the pattern appeared
    file: Mapped[str] = mapped_column(String(255))
    detector: Mapped[str] = mapped_column(String(32))
    rule: Mapped[str] = mapped_column(String(64))
    line: Mapped[int]
    present: Mapped[bool]  # was the pattern still in the code when it was decided?
    label: Mapped[str] = mapped_column(String(32))
    confidence: Mapped[float]
    probs: Mapped[dict] = mapped_column(JSONB)
    threshold: Mapped[float]
    flagged: Mapped[bool]
    model: Mapped[str] = mapped_column(String(100))
    analysis_ms: Mapped[int]
    llm_ms: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(Timestamp, server_default=func.now())

    @property
    def key(self) -> tuple[int, str, str, str]:
        """The episode it is about, as in ``backend.worker.analysis``."""
        return (self.start_ms, self.file, self.detector, self.rule)


class Hint(Base):
    """Help that was given. The unresolved ones of a student are what the next level is from."""

    __tablename__ = "hints"
    __table_args__ = (
        Index("one_hint_per_level", "session_id", "label", "level", unique=True,
              postgresql_where=text("resolved_at IS NULL")),
    )  # fmt: skip

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sessions.id", ondelete="CASCADE"))
    detection_id: Mapped[int] = mapped_column(ForeignKey("detections.id", ondelete="CASCADE"))
    label: Mapped[str] = mapped_column(String(32))
    level: Mapped[int]
    at_ms: Mapped[int] = mapped_column(BigInteger)  # client clock
    line: Mapped[int]
    content: Mapped[dict] = mapped_column(JSONB)
    written_by: Mapped[str] = mapped_column(String(100))  # a model's name, or "template"
    created_at: Mapped[datetime] = mapped_column(Timestamp, server_default=func.now())
    delivered_at: Mapped[datetime | None] = mapped_column(Timestamp)  # the student's page got it
    resolved_at: Mapped[datetime | None] = mapped_column(Timestamp)


class Database:
    def __init__(self, url: str):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
        # hide_parameters: a database error must not write student code to the logs.
        self.engine: AsyncEngine = create_async_engine(
            url, pool_pre_ping=True, hide_parameters=True
        )
        self.session = async_sessionmaker(self.engine, expire_on_commit=False)

    async def create_tables(self) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    async def close(self) -> None:
        await self.engine.dispose()
