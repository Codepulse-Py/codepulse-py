"""The live analysis worker: every 10 s of activity in a session, look for misconceptions (#23).

python -m backend.worker.main
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import time
import traceback
import uuid
from collections import OrderedDict

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from annotation.codebook import NONE
from backend.app.db import CodingSession, Consent, Database, Detection, StoredEvent
from backend.app.schedule import EVERY_MS, Schedule, now_ms
from backend.worker.analysis import Candidate, LiveSession
from backend.worker.llm import Llm, LlmError

log = logging.getLogger("worker")
CLOCK_ROWS = 50  # recent events used to compare the clocks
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
            withdrawn = await s.scalar(
                select(Consent.withdrawn_at).where(Consent.session_id == session_id)
            )
            if withdrawn is not None:
                return None  # and `live` is forgotten
            rows = list(
                await s.scalars(
                    select(StoredEvent)
                    .where(StoredEvent.session_id == session_id)
                    .where(StoredEvent.event_id > live.last_id)
                    .order_by(StoredEvent.event_id)
                )
            )
            known = await s.execute(
                select(Detection.start_ms, Detection.file, Detection.detector, Detection.rule)
                .where(Detection.session_id == session_id)
            )  # fmt: skip
            decided = {tuple(k) for k in known}
        began = time.perf_counter()
        await asyncio.to_thread(live.feed, rows)
        # The events carry the student's clock. The quickest delivery shows how far it is off.
        if rows:
            live.behind_ms = min(
                int(r.received_at.timestamp() * 1000) - r.t_ms for r in rows[-CLOCK_ROWS:]
            )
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
        return next_ms

    async def decide(self, session_id: uuid.UUID, c: Candidate, analysed_ms: int) -> None:
        began = time.perf_counter()
        probs = await asyncio.to_thread(self.llm.label_probs, c.messages)
        llm_ms = round((time.perf_counter() - began) * 1000)
        label = max(probs, key=probs.get)
        flagged = label != NONE and probs[label] >= self.threshold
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
            "threshold": self.threshold,
            "flagged": flagged,
            "model": self.llm.model,
            "analysis_ms": analysed_ms,
            "llm_ms": llm_ms,
        }
        async with self.db.session.begin() as s:
            # The lock orders this with a withdrawal, after which nothing may be stored.
            open_consent = await s.scalar(
                select(Consent.session_id)
                .join(CodingSession, CodingSession.id == Consent.session_id)
                .where(Consent.session_id == session_id, Consent.withdrawn_at.is_(None))
                .with_for_update(of=CodingSession)
            )
            if open_consent is None:
                return
            detection_id = await s.scalar(
                insert(Detection).values(row).on_conflict_do_nothing().returning(Detection.id)
            )
        if detection_id is None:
            return  # another worker was faster
        log.info(
            "session %s: %s %.2f (detector %s, line %d)%s; analysis %d ms, model %d ms",
            session_id, label, probs[label], detector, c.line, " FLAG" if flagged else "",
            analysed_ms, llm_ms,
        )  # fmt: skip
        if flagged:
            await self.schedule.publish(detection_id, session_id)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    db = Database(os.environ["DATABASE_URL"])
    await db.create_tables()
    schedule = Schedule(os.environ["REDIS_URL"])
    llm = Llm(
        os.environ["LLM_URL"],
        os.getenv("LLM_MODEL", "codepulse-fusion"),
        float(os.getenv("LLM_TIMEOUT", "30")),
    )
    threshold = float(os.getenv("CONFIDENCE_THRESHOLD", "0.75"))
    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    log.info("worker ready: model %s, threshold %.2f", llm.model, threshold)
    await Worker(db, schedule, llm, threshold).run(stop)
    await schedule.close()
    await db.close()


if __name__ == "__main__":
    asyncio.run(main())
