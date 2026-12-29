"""The live analysis worker: every 10 s of activity in a session, look for misconceptions (#23)
and decide which help the student gets (#24).

python -m backend.worker.main
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import signal
import time
import traceback
import uuid
from collections import OrderedDict
from dataclasses import replace

from redis.exceptions import RedisError
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from annotation.codebook import NONE
from backend.app.db import CodingSession, Consent, Database, Detection, Hint, StoredEvent
from backend.app.schedule import EVERY_MS, SPEED, Schedule, clock_ms, now_ms
from backend.worker.analysis import Candidate, LiveSession
from backend.worker.hints import build, checked_question, question_prompt
from backend.worker.ladder import Given, next_help, resolved
from backend.worker.llm import Llm, LlmError
from detectors.base import Finding

log = logging.getLogger("worker")
CLOCK_ROWS = 50  # recent events used to compare the clocks
RULE = "indentation-rule"  # stored as the model of the answers that the rule gives
KEEP_SESSIONS = 200  # in memory; another one is read again from the database


class Worker:
    def __init__(self, db: Database, schedule: Schedule, llm: Llm, threshold: float):
        self.db, self.schedule, self.llm, self.threshold = db, schedule, llm, threshold
        self.sessions: OrderedDict[uuid.UUID, LiveSession] = OrderedDict()
        self.busy: set[uuid.UUID] = set()

    async def run(self, stop: asyncio.Event, jobs: int = 4) -> None:
        await asyncio.gather(*(self._loop(stop) for _ in range(jobs)))

    async def _loop(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                worked = await self.work_once()
            except Exception as e:  # the job is due again when its lease ends
                # Not the message, which could hold student code.
                at = traceback.extract_tb(e.__traceback__)[-1]
                log.error("a job failed: %s at %s:%d", type(e).__name__, at.filename, at.lineno)
                worked = False
            if not worked:
                await asyncio.sleep(0.25)

    async def work_once(self) -> bool:
        """Do one job that is due. False if there is none."""
        job = await self.schedule.claim()
        if job is None:
            return False
        session_id, lease = job
        if session_id in self.busy:
            return False  # still at it in this worker; the lease brings it back
        self.busy.add(session_id)
        try:
            next_ms = await self.look(session_id)
        finally:
            self.busy.discard(session_id)
        await self.schedule.done(session_id, lease, next_ms)
        return True

    async def look(self, session_id: uuid.UUID) -> int | None:
        """Analyse one session. Returns when to look again without new activity (server clock)."""
        live = self.sessions.pop(session_id, None) or LiveSession()
        async with self.db.session() as s:
            if not await consented(s, session_id):
                return None  # and `live` is forgotten
            rows = list(
                await s.scalars(
                    select(StoredEvent)
                    .where(StoredEvent.session_id == session_id)
                    .where(StoredEvent.event_id > live.last_id)
                    .order_by(StoredEvent.event_id)
                )
            )
            decided = {d.key for d in await detections(s, session_id)}
        began = time.perf_counter()
        await asyncio.to_thread(live.feed, rows)
        # The events carry the student's clock. The quickest delivery shows how far it is off.
        if rows:
            live.behind_ms = min(clock_ms(r.received_at) - r.t_ms for r in rows[-CLOCK_ROWS:])
        step = await asyncio.to_thread(live.step, now_ms() - live.behind_ms, decided)
        analysed_ms = round((time.perf_counter() - began) * 1000)

        self.sessions[session_id] = live
        while len(self.sessions) > KEEP_SESSIONS:
            self.sessions.popitem(last=False)

        next_ms = None if step.next_ms is None else step.next_ms + live.behind_ms
        for c in step.ready:
            try:
                await self.decide(session_id, c, analysed_ms)
            except LlmError as e:
                log.warning("the model did not answer (%s); trying again", e)
                next_ms = now_ms() + EVERY_MS
                break
        await self.help(session_id, live)
        return next_ms

    async def decide(self, session_id: uuid.UUID, c: Candidate, analysed_ms: int) -> None:
        began = time.perf_counter()
        # The threshold is about the model's probabilities. The rule's answer is yes or no.
        model, threshold, probs = RULE, 0.0, c.probs
        if probs is None:
            model, threshold = self.llm.model, self.threshold
            probs = await asyncio.to_thread(self.llm.label_probs, c.messages)
        llm_ms = round((time.perf_counter() - began) * 1000)
        label = max(probs, key=probs.get)
        flagged = label != NONE and probs[label] >= threshold
        start_ms, file, detector, rule = c.key
        row = {
            "session_id": session_id,
            "start_ms": start_ms,
            "file": file,
            "detector": detector,
            "rule": rule,
            "line": c.line,
            "present": c.present,
            "label": label,
            "confidence": probs[label],
            "probs": probs,
            "threshold": threshold,
            "flagged": flagged,
            "model": model,
            "analysis_ms": analysed_ms,
            "llm_ms": llm_ms,
        }
        async with self.db.session.begin() as s:
            if not await consented(s, session_id, lock=True):
                return
            detection_id = await s.scalar(
                insert(Detection).values(row).on_conflict_do_nothing().returning(Detection.id)
            )
        if detection_id is None:
            return  # another worker was faster
        log.info(
            "session %s: %s %.2f by %s (detector %s, line %d)%s; analysis %d ms, model %d ms",
            session_id, label, probs[label], model, detector, c.line, " FLAG" if flagged else "",
            analysed_ms, llm_ms,
        )  # fmt: skip

    async def help(self, session_id: uuid.UUID, live: LiveSession) -> None:
        """Close what is resolved, then give the next level of help if it is time."""
        now = now_ms() - live.behind_ms
        async with self.db.session.begin() as s:
            judged = await detections(s, session_id)
            student = (
                select(CodingSession.participant)
                .where(CodingSession.id == session_id)
                .scalar_subquery()
            )
            hints = list(
                await s.scalars(
                    select(Hint)
                    .join(CodingSession, CodingSession.id == Hint.session_id)
                    .where(CodingSession.participant == student, Hint.resolved_at.is_(None))
                )
            )
            given = [
                Given(h.label, h.level, h.at_ms if h.session_id == session_id else None)
                for h in hints
            ]
            rejected = {d.key for d in judged if not d.flagged}
            over = resolved(live, now, given, rejected)
            if over:
                ids = [h.id for h in hints if h.label in over]
                await s.execute(update(Hint).where(Hint.id.in_(ids)).values(resolved_at=func.now()))
                log.info("session %s: resolved %s", session_id, ", ".join(sorted(over)))
        given = [g for g in given if g.label not in over]
        chosen = next_help(live, now, given, {d.key: d.label for d in judged if d.flagged})
        found = live.finding(chosen.key) if chosen else None
        if found is None:
            return  # nothing to help with, or the code does not parse at the moment
        source, f = found
        try:
            hint = build(chosen.level, source, f)
        except Exception as e:  # no help is better than a broken analysis
            log.error("no help for %s/%s: %s", f.detector, f.rule, type(e).__name__)
            return
        written_by = "template"
        if chosen.level == 1 and (question := await self.question(session_id, source, f)):
            hint, written_by = replace(hint, text=question), self.llm.model
        async with self.db.session.begin() as s:
            if not await consented(s, session_id, lock=True) or await s.scalar(
                select(CodingSession.ended_at).where(CodingSession.id == session_id)
            ):
                return
            hint_id = await s.scalar(
                insert(Hint)
                .values(
                    session_id=session_id,
                    detection_id=next(d.id for d in judged if d.key == chosen.key),
                    label=chosen.label,
                    level=chosen.level,
                    at_ms=now,
                    line=f.line,
                    content=hint.content(),
                    written_by=written_by,
                )
                .on_conflict_do_nothing()
                .returning(Hint.id)
            )
        if hint_id is not None:
            log.info(
                "session %s: help level %d for %s, by %s",
                session_id, chosen.level, chosen.label, written_by,
            )  # fmt: skip

    async def question(self, session_id: uuid.UUID, source: str, f: Finding) -> str | None:
        """The model's own question about this code. None if it has no good one."""
        messages = question_prompt(source, f)
        key = hashlib.sha256(json.dumps([self.llm.model, messages]).encode()).hexdigest()
        try:
            if known := await self.schedule.cached(key):
                return known
        except RedisError:
            pass
        try:
            text = await asyncio.to_thread(self.llm.ask, messages)
        except LlmError as e:
            log.warning("the model wrote no question (%s)", e)
            return None
        question = checked_question(text, f)
        if question is None:
            log.info("the model's question was not usable")
            return None
        with contextlib.suppress(RedisError):
            await self.schedule.cache(session_id, key, question)
        return question


async def detections(s: AsyncSession, session_id: uuid.UUID) -> list[Detection]:
    return list(await s.scalars(select(Detection).where(Detection.session_id == session_id)))


async def consented(s: AsyncSession, session_id: uuid.UUID, lock: bool = False) -> bool:
    """Has the student not withdrawn? With ``lock``, a withdrawal waits until this transaction is
    over, and then deletes what it stored."""
    query = (
        select(Consent.session_id)
        .join(CodingSession, CodingSession.id == Consent.session_id)
        .where(Consent.session_id == session_id, Consent.withdrawn_at.is_(None))
    )
    if lock:
        query = query.with_for_update(of=CodingSession)
    return await s.scalar(query) is not None


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    db = Database(os.environ["DATABASE_URL"])
    await db.create_tables()
    schedule = Schedule(os.environ["REDIS_URL"])
    llm = Llm(
        os.environ["LLM_URL"],
        os.getenv("LLM_MODEL", "codepulse-fusion"),
        float(os.getenv("LLM_TIMEOUT", "30")),
        os.getenv("LLM_API_KEY", ""),
    )
    threshold = float(os.getenv("CONFIDENCE_THRESHOLD", "0.75"))
    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    log.info("worker ready: model %s, threshold %.2f", llm.model, threshold)
    if SPEED != 1:
        log.warning("the clock goes %g times as fast: for recorded sessions only", SPEED)
    await Worker(db, schedule, llm, threshold).run(stop)
    await schedule.close()
    await db.close()


if __name__ == "__main__":
    asyncio.run(main())
