"""What is known about a student: one line for each misconception (#24).

Read from ``detections`` and ``hints`` each time, so a withdrawn session is never in it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.db import CodingSession, Detection, Hint


@dataclass(frozen=True)
class Misconception:
    label: str
    detections: int  # confident ones, in all sessions
    sessions: int  # with such a detection
    last_seen: datetime
    level: int  # the highest unresolved help; 0 if none is open
    hints: int  # all help given, resolved or not


async def profile(s: AsyncSession, participant: str) -> list[Misconception]:
    """The student's misconceptions, the latest first."""
    found = await s.execute(
        select(
            Detection.label,
            func.count(),
            func.count(Detection.session_id.distinct()),
            func.max(Detection.created_at),
        )
        .join(CodingSession, CodingSession.id == Detection.session_id)
        .where(CodingSession.participant == participant, Detection.flagged)
        .group_by(Detection.label)
    )
    helped = await s.execute(
        select(
            Hint.label,
            func.coalesce(func.max(Hint.level).filter(Hint.resolved_at.is_(None)), 0),
            func.count(),
        )
        .join(CodingSession, CodingSession.id == Hint.session_id)
        .where(CodingSession.participant == participant)
        .group_by(Hint.label)
    )
    levels = {label: (level, n) for label, level, n in helped}
    rows = [Misconception(*row, *levels.get(row[0], (0, 0))) for row in found]
    return sorted(rows, key=lambda m: m.last_seen, reverse=True)
