"""What the instructor sees: how common each misconception is, and who may need help (#25).

Counted from ``detections`` and ``hints`` on each request, so a withdrawn session is never in it.
No code, keystrokes or hint texts leave this module: only counts, participant codes and labels.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import datetime

from pydantic import BaseModel
from sqlalchemy import func, select

from backend.app.db import CodingSession, Consent, Database, Detection, Hint

MIN_TOKEN = 16  # characters; a shorter access code is as good as none
# A starting point, not a validated prediction of who will fail (docs/dashboard.md).
RISK_LEVEL = 3  # the question and the diagram were not enough
RISK_LABELS = 2  # different misconceptions open at the same time


class Assignment(BaseModel):
    name: str
    students: int  # who wrote something in it


class Cell(BaseModel):
    assignment: str | None  # None: in the whole course
    label: str
    students: int  # with at least one confident detection


class Open(BaseModel):
    label: str
    level: int  # of the last help, 1 to 5
    since: datetime  # the first help of this ladder


class Student(BaseModel):
    participant: str
    open: list[Open]  # the highest level first
    last_active: datetime  # when the last session began or the last hint was given


class Dashboard(BaseModel):
    students: int
    assignments: list[Assignment]  # in the order in which the course reached them
    cells: list[Cell]  # only those above zero
    at_risk: list[Student]  # the most help first
    models: list[str]  # which gave the answers that are counted


def allowed(expected: str, authorization: str) -> bool:
    scheme, _, token = authorization.partition(" ")
    # Hashed first: compare_digest does not accept every string.
    a, b = (hashlib.sha256(x.encode("utf-8", "replace")).digest() for x in (expected, token))
    return scheme.lower() == "bearer" and hmac.compare_digest(a, b)


def is_at_risk(levels: list[int]) -> bool:
    """``levels``: the open help of each misconception of one student."""
    return len(levels) >= RISK_LABELS or max(levels, default=0) >= RISK_LEVEL


async def dashboard(db: Database) -> Dashboard:
    who, name = CodingSession.participant, CodingSession.assignment
    people = func.count(who.distinct())
    # Opening the page and leaving is not taking part. A withdrawn session counts nowhere.
    counted = (
        select(CodingSession.id)
        .join(Consent, Consent.session_id == CodingSession.id)
        .where(Consent.withdrawn_at.is_(None), CodingSession.last_event_id > 0)
    )
    flagged = (
        select(Detection.label, people)
        .join(CodingSession, CodingSession.id == Detection.session_id)
        .where(Detection.flagged, CodingSession.id.in_(counted))
    )
    async with db.session() as s:
        # One snapshot for all the queries, so that no cell exceeds its column's total.
        await s.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        total = await s.scalar(select(people).where(CodingSession.id.in_(counted)))
        assignments = await s.execute(
            select(name, people)
            .where(CodingSession.id.in_(counted))
            .group_by(name)
            .order_by(func.min(CodingSession.started_at), name)
        )
        course = await s.execute(flagged.group_by(Detection.label))
        each = await s.execute(flagged.add_columns(name).group_by(Detection.label, name))
        ladders = await s.execute(
            select(who, Hint.label, func.max(Hint.level), func.min(Hint.created_at),
                   func.max(Hint.created_at))
            .join(CodingSession, CodingSession.id == Hint.session_id)
            .where(Hint.resolved_at.is_(None), CodingSession.id.in_(counted))
            .group_by(who, Hint.label)
        )  # fmt: skip
        started = await s.execute(
            select(who, func.max(CodingSession.started_at))
            .where(CodingSession.id.in_(counted))
            .group_by(who)
        )
        models = await s.scalars(
            select(Detection.model)
            .distinct()
            .where(Detection.flagged, Detection.session_id.in_(counted))
            .order_by(Detection.model)
        )
        last = {p: t for p, t in started}
        opened: dict[str, list[Open]] = {}
        for p, label, level, since, latest in ladders:
            opened.setdefault(p, []).append(Open(label=label, level=level, since=since))
            last[p] = max(last[p], latest)
        at_risk = [
            Student(
                participant=p,
                open=sorted(found, key=lambda o: (-o.level, o.label)),
                last_active=last[p],
            )
            for p, found in opened.items()
            if is_at_risk([o.level for o in found])
        ]
        at_risk.sort(key=lambda x: ([-o.level for o in x.open], x.participant))
        return Dashboard(
            students=total,
            assignments=[Assignment(name=a, students=n) for a, n in assignments],
            cells=[Cell(assignment=None, label=la, students=n) for la, n in course]
            + [Cell(assignment=a, label=la, students=n) for la, n, a in each],
            at_risk=at_risk,
            models=list(models),
        )
