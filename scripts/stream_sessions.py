"""Replay harness (#26): stream recorded sessions into the live service and collect the flags.

    python scripts/replay_sessions.py pack PACK.jsonl.xz --cohort 2021
    python scripts/stream_sessions.py run PACK.jsonl.xz RESULTS.jsonl
    python scripts/stream_sessions.py check PACK.jsonl.xz RESULTS.jsonl

``run`` does what the students' editors do: consent, a WebSocket each, a batch every 100 ms, and
waiting for each acknowledgement. The speed is the one the service was started with (CLOCK_SPEED,
see docker-compose.replay.yml). The results hold decisions and times, but no code. ``check``
compares the decisions with those of the offline replay. See docs/replay_harness.md.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import lzma
import random
import sys
import time
import urllib.request
import uuid
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Iterator
from multiprocessing import Pool
from pathlib import Path
from urllib.parse import urlsplit

import socketio
from sqlalchemy import delete, func, select

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from annotation.codebook import NONE  # noqa: E402
from backend.app.convert import to_replay_events  # noqa: E402
from backend.app.db import CodingSession, Database, Detection, Hint, StoredEvent  # noqa: E402
from backend.app.schedule import DUE, Schedule  # noqa: E402
from backend.app.schemas import BATCH_MS, MAX_BATCH  # noqa: E402
from backend.worker.analysis import decision_ms  # noqa: E402
from features.windows import STRIDE_MS  # noqa: E402
from replay.engine import FileState  # noqa: E402
from scripts.bench_ingest import post  # noqa: E402
from scripts.replay_sessions import EDIT, Student, stored  # noqa: E402

# Breaks are cut to this. A decision is due at most 40 s after the last edit, and at most 10 s later
# the worker looks, so nothing that happens in a break is lost.
BREAK_MS = 60_000
LEAD_MS = 60_000  # an excerpt begins this long before the first pattern
TRIES = 30  # to send one batch, a second apart: enough for a restart of the service
FINISH_S = 120  # to wait for the last decisions of a session
CONSENT = {"accepted": True, "version": "2026-12d"}
DATABASE = "postgresql://codepulse:codepulse@127.0.0.1:5433/codepulse"
REDIS = "redis://127.0.0.1:6380/0"


# ---------------------------------------------------------------- what to send, and when


def working_time(rows: list[list]) -> list[int]:
    """Milliseconds since the start for each row, with the breaks cut."""
    out, clock = [], 0
    for i, row in enumerate(rows):
        clock += min(row[0] - rows[i - 1][0], BREAK_MS) if i else 0
        out.append(clock)
    return out


def excerpt(s: dict, minutes: float) -> dict | None:
    """``minutes`` of work from shortly before the first pattern that the live analysis decides on.
    None if the session has no such pattern.

    It begins with the text that each file had by then, so that the worker does not have to go
    through all the edits before. It begins on the 10 s grid of the session, so that the decisions
    are due at the same moments."""
    rows = s["rows"]
    if s["pattern_ms"] is None:
        return None
    clock = working_time(rows)
    first = next(i for i, row in enumerate(rows) if row[0] >= s["pattern_ms"])
    begin = bisect_left(clock, clock[first] - LEAD_MS)
    end = bisect_right(clock, clock[begin] + minutes * 60_000)
    files: dict[str, FileState] = {}
    for e in to_replay_events(stored(rows[:begin])):
        if e.kind == "edit":
            files.setdefault(e.file, FileState()).apply(e.edit)
    t0 = next(row[0] for row in rows if row[2] != "run_end")
    # After a break, the first row can be close to the pattern. The text must not be in its trace.
    at = min(rows[begin][0], s["pattern_ms"] - LEAD_MS)
    at -= (at - t0) % STRIDE_MS
    before = [[at, file, "edit", [0, f.text, ""]] for file, f in files.items() if f.text]
    return s | {"rows": before + rows[begin:end]}


def batches(rows: list[list]) -> list[tuple[int, list[dict]]]:
    """(when to send it, events): what happened in 100 ms goes out at the end of them."""
    out: list[tuple[int, list[dict]]] = []
    for i, (at, (t, file, kind, data)) in enumerate(zip(working_time(rows), rows, strict=True), 1):
        if not out or at > out[-1][0] or len(out[-1][1]) == MAX_BATCH:
            out.append((at + BATCH_MS, []))
        fields = dict(zip(EDIT, data, strict=True)) if kind == "edit" else data
        out[-1][1].append({"id": i, "t": t, "file": file, "kind": kind} | fields)
    return out


def sessions(packed: Path) -> Iterator[dict]:
    with lzma.open(packed, "rt") as f:
        for line in f:
            student = json.loads(line)
            for s in student["sessions"]:
                yield {"student": student["student"], **s}


def name(s: dict) -> tuple[str, str]:
    return s["student"], s["assignment"]


def length(s: dict) -> int:
    return working_time(s["rows"])[-1] + BREAK_MS


# ---------------------------------------------------------------- run


class Harness:
    def __init__(self, url: str, speed: float, db: Database, schedule: Schedule):
        self.url, self.speed, self.db, self.schedule = url, speed, db, schedule

    async def stream(self, s: dict) -> dict:
        """One session from consent to its decisions. Nothing of it stays in the service."""
        # Its own participant: the sessions of one student are streamed at the same time.
        new = {"participant": uuid.uuid4().hex, "assignment": s["assignment"], "consent": CONSENT}
        opened = await asyncio.to_thread(post, f"{self.url}/api/sessions", new)
        session_id = uuid.UUID(opened["session_id"])
        address = f"{self.url}/api/sessions/{session_id}"
        shown: set[int] = set()
        # Its own handler of Ctrl+C would stop everything before the sessions are deleted.
        sio = socketio.AsyncClient(handle_sigint=False)
        sio.on("hints", lambda hints: shown.update(h["id"] for h in hints))
        try:
            await sio.connect(
                self.url,
                auth={k: opened[k] for k in ("session_id", "token")},
                transports=["websocket"],
            )
            sent = await self.send(sio, batches(s["rows"]))
            await asyncio.sleep(BREAK_MS / 1000 / self.speed)
            finished = await self.finished(session_id)
            await asyncio.to_thread(post, f"{address}/end", None, opened["token"])
            return {
                "student": s["student"],
                "assignment": s["assignment"],
                "speed": self.speed,
                "finished": finished,
                **sent,
                **await self.collect(session_id, s["rows"], shown),
            }
        finally:
            await sio.disconnect()
            await asyncio.to_thread(post, f"{address}/withdraw", None, opened["token"])
            async with self.db.session.begin() as db:  # it is not a real consent
                await db.execute(delete(CodingSession).where(CodingSession.id == session_id))

    async def send(self, sio: socketio.AsyncClient, todo: list[tuple[int, list[dict]]]) -> dict:
        ack_ms, late_ms, resent = [], [], 0
        began = time.perf_counter()
        for at, events in todo:
            due = began + at / 1000 / self.speed
            await asyncio.sleep(max(0, due - time.perf_counter()))
            for n in range(1, TRIES + 1):
                sent = time.perf_counter()
                try:
                    ack = await sio.call("events", {"events": events}, timeout=10)
                    break
                except socketio.exceptions.SocketIOError:
                    if n == TRIES:
                        raise
                    resent += 1  # the client reconnects by itself; the service skips repeats
                    await asyncio.sleep(1)
            if not ack["ok"]:
                raise RuntimeError(f"a batch was refused: {ack['error']}")
            ack_ms.append(round((time.perf_counter() - sent) * 1000, 1))
            late_ms.append(round((sent - due) * 1000, 1))
        return {"ack_ms": ack_ms, "late_ms": late_ms, "resent": resent}

    async def finished(self, session_id: uuid.UUID) -> bool:
        """Wait until the worker has nothing more to do for the session."""
        until = time.perf_counter() + FINISH_S
        while time.perf_counter() < until:
            if await self.schedule.redis.zscore(DUE, str(session_id)) is None:
                return True
            await asyncio.sleep(0.25)
        return False

    async def collect(self, session_id: uuid.UUID, rows: list[list], shown: set[int]) -> dict:
        """What the service concluded. The model's own words quote the student's code: left out."""
        batch = (
            select(StoredEvent.received_at, func.max(StoredEvent.t_ms))
            .where(StoredEvent.session_id == session_id)
            .group_by(StoredEvent.received_at)
            .order_by(StoredEvent.received_at)
        )
        found = select(Detection).where(Detection.session_id == session_id).order_by(Detection.id)
        given = select(Hint).where(Hint.session_id == session_id).order_by(Hint.id)
        async with self.db.session() as db:
            clock = Clock((await db.execute(batch)).all(), self.speed)
            detections, hints = list(await db.scalars(found)), list(await db.scalars(given))
        t0 = next(row[0] for row in rows if row[2] != "run_end")
        return {
            "edits": sum(kind == "edit" for _, _, kind, _ in rows),
            "runs": [
                [t, kind, data.get("exit_code"), data.get("error_type")]
                for t, _, kind, data in rows
                if kind != "edit"
            ],
            "decisions": [
                {"at_ms": clock.when(d.created_at), "due_ms": decision_ms(t0, d.start_ms)}
                | {k: getattr(d, k) for k in DECISION}
                for d in detections
            ],
            "hints": [
                {"at_ms": clock.when(h.created_at), "shown": h.id in shown}
                | {k: getattr(h, k) for k in HINT}
                for h in hints
            ],
        }


DECISION = ("start_ms", "file", "detector", "rule", "line", "present", "label", "confidence",
            "probs", "threshold", "flagged", "model", "analysis_ms", "llm_ms")  # fmt: skip
HINT = ("label", "level", "line", "written_by")


class Clock:
    """From the time of the database to the time of the recording. ``received``: (when a batch was
    stored, time of its last event)."""

    def __init__(self, received: list, speed: float):
        self.stored, self.t_ms = [r[0] for r in received], [r[1] for r in received]
        self.speed = speed

    def when(self, at) -> int:
        i = max(0, bisect_right(self.stored, at) - 1)
        return self.t_ms[i] + round((at - self.stored[i]).total_seconds() * 1000 * self.speed)


def choose(packed: Path, number: int | None, minutes: float | None) -> list[dict]:
    """``number`` sessions at random, always the same ones."""
    chosen = sorted(sessions(packed), key=name)
    if minutes is not None:
        chosen = [e for s in chosen if (e := excerpt(s, minutes))]
    if number is not None and number < len(chosen):
        chosen = sorted(random.Random(26).sample(chosen, number), key=name)
    return chosen


def results(path: Path) -> list[dict]:
    with path.open() as f:
        return [json.loads(line) for line in f]


async def run(todo: list[dict], out: Path, url: str, db_url: str, redis: str, jobs: int) -> bool:
    """Sessions that are in ``out`` already are not repeated. Returns whether all went well."""
    with urllib.request.urlopen(f"{url}/health") as r:
        speed = json.load(r)["clock_speed"]
    before = results(out) if out.exists() else []
    if any(r["speed"] != speed for r in before):
        raise SystemExit(f"{out} has results of another speed than {speed:g}")
    done = {name(r) for r in before}
    # The longest first, so that the last ones do not run alone.
    todo = sorted((s for s in todo if name(s) not in done), key=length, reverse=True)
    hours = [length(s) / 3_600_000 for s in todo]
    at_least = max(max(hours, default=0), sum(hours) / jobs) / speed * 60
    print(f"{len(todo)} sessions, {sum(hours):.1f} h of work at {speed:g}x, {jobs} at a time: "
          f"at least {at_least:.0f} min", flush=True)  # fmt: skip
    db, schedule, free = Database(db_url), Schedule(redis), asyncio.Semaphore(jobs)
    harness, failed, began = Harness(url, speed, db, schedule), Counter(), time.time()
    with out.open("a") as f:

        async def one(s: dict) -> None:
            async with free:
                try:
                    result = await harness.stream(s)
                except Exception as e:  # not its message, which could hold student code
                    failed[type(e).__name__] += 1
                    return
            f.write(json.dumps(result) + "\n")
            f.flush()

        async with asyncio.TaskGroup() as group:
            for i, s in enumerate(todo):
                group.create_task(one(s))
                if i < jobs:
                    await asyncio.sleep(0.02)  # not all at the same moment
    await schedule.close()
    await db.close()
    print(f"{(time.time() - began) / 60:.1f} min", flush=True)
    if failed:
        print("sessions that failed; start again to repeat them:", dict(failed))
    return not failed


def _times(values: list[float]) -> dict | None:
    v = sorted(values)
    if not v:
        return None
    return {"n": len(v)} | {
        k: round(v[int(q * (len(v) - 1))], 2)
        for k, q in (("p50", 0.5), ("p95", 0.95), ("p99", 0.99), ("max", 1))
    }


def summary(done: list[dict]) -> dict:
    """Counts and times. All times are real seconds or milliseconds, not those of the recording."""
    decisions = [d for r in done for d in r["decisions"]]
    hints = [h for r in done for h in r["hints"]]
    by_model = [d for d in decisions if d["threshold"] > 0]
    after = [
        (d["at_ms"] - d["due_ms"]) / 1000 / r["speed"] for r in done for d in r["decisions"]
    ]  # fmt: skip
    return {
        "speed": sorted({r["speed"] for r in done}),
        "sessions": len(done),
        "not_finished": sum(not r["finished"] for r in done),
        "edits": sum(r["edits"] for r in done),
        "runs": sum(x[1] == "run_start" for r in done for x in r["runs"]),
        "decisions": dict(Counter(d["model"] for d in decisions)),
        "flags": dict(Counter(d["label"] for d in decisions if d["flagged"]).most_common()),
        "below_threshold": sum(d["label"] != NONE and not d["flagged"] for d in decisions),
        "hints_by_level": dict(sorted(Counter(h["level"] for h in hints).items())),
        "hints_not_shown": sum(not h["shown"] for h in hints),
        "batches_resent": sum(r["resent"] for r in done),
        "sent_late_ms": _times([x for r in done for x in r["late_ms"]]),
        "acknowledged_ms": _times([x for r in done for x in r["ack_ms"]]),
        "decided_after_due_s": _times(after),
        "analysis_ms": _times([d["analysis_ms"] for d in decisions]),
        "model_ms": _times([d["llm_ms"] for d in by_model]),
    }


# ---------------------------------------------------------------- check


class NoModel:
    """In place of a model: ``check`` compares what is asked, not what a model answers."""

    model = "none"

    def label_probs(self, messages: list[dict]) -> dict[str, float]:
        return {NONE: 1.0}

    def ask(self, messages: list[dict]) -> str:
        return ""


def _key(d: dict) -> tuple:
    return d["start_ms"], d["file"], d["detector"], d["rule"]


def _compare(job: tuple[dict, dict]) -> Counter:
    session, streamed = job
    offline = Student(NoModel(), 0.75).session(session["assignment"], session["rows"])["decisions"]
    here, there = {_key(d): d for d in streamed["decisions"]}, {_key(d): d for d in offline}
    out = Counter({"in both": len(here.keys() & there.keys())})
    out["only streamed"] = len(here.keys() - there.keys())
    out["only offline"] = len(there.keys() - here.keys())
    for k in here.keys() & there.keys():
        if there[k]["by"] == "rule":
            same = here[k]["label"] == there[k]["label"]
            out["rule: same answer" if same else "rule: another answer"] += 1
    return out


def check(todo: list[dict], done: list[dict]) -> Counter:
    """Was the same asked as in the offline replay of the same sessions?"""
    by_name = {name(r): r for r in done}
    with Pool(6) as pool:
        jobs = [(s, by_name[name(s)]) for s in todo if name(s) in by_name]
        return sum(pool.imap_unordered(_compare, jobs), Counter())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["run", "check"])
    ap.add_argument("packed", type=Path)
    ap.add_argument("results", type=Path)
    ap.add_argument("--sessions", type=int, help="a random sample of this many")
    ap.add_argument("--minutes", type=float, help="only an excerpt of each session with a pattern")
    ap.add_argument("--jobs", type=int, default=50, help="sessions at the same time")
    ap.add_argument("--url", default="http://127.0.0.1:8001")
    ap.add_argument("--database", default=DATABASE)
    ap.add_argument("--redis", default=REDIS)
    a = ap.parse_args()
    if any(
        urlsplit(x).hostname not in ("localhost", "127.0.0.1") for x in (a.url, a.database, a.redis)
    ):
        ap.error("recorded sessions are only sent to this computer")
    todo, ok = choose(a.packed, a.sessions, a.minutes), True
    if a.what == "run":
        try:
            ok = asyncio.run(run(todo, a.results, a.url, a.database, a.redis, a.jobs))
        except KeyboardInterrupt:
            print("stopped; start again to stream the rest")
            return 1
        print(json.dumps(summary(results(a.results)), indent=1))
    else:
        print(dict(check(todo, results(a.results))))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
