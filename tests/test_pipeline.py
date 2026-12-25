"""The live analysis pipeline (#23): what it asks, when, and what it stores.

The worker tests need TEST_DATABASE_URL and TEST_REDIS_URL (CI sets both); the tables are dropped
and the Redis database is emptied.
"""

import asyncio
import os
import random
import threading
import uuid
from datetime import UTC, datetime, timedelta
from http.server import ThreadingHTTPServer

import pytest
from sqlalchemy import select, text

from annotation.codebook import LABELS
from backend.app import ingest
from backend.app.convert import to_replay_events
from backend.app.db import Base, CodingSession, Consent, Database, Detection, Hint, StoredEvent
from backend.app.profile import profile
from backend.app.schedule import DUE, Schedule, now_ms
from backend.worker.analysis import MAX_LATE_MS, LiveSession
from backend.worker.ladder import Given, next_help, resolved
from backend.worker.llm import Llm, LlmError, chat_prompt, label_logprob
from backend.worker.main import Worker
from features.windows import session_windows
from mining.episodes import mine_session
from models.serving import vllm_stub

URL, REDIS = os.getenv("TEST_DATABASE_URL"), os.getenv("TEST_REDIS_URL")
needs_services = pytest.mark.skipif(not (URL and REDIS), reason="no test database or Redis")
T0 = 1_000_000
BAD = "xs = [1, 2, 3]\nprint(xs[len(xs) / 2])\n"


class Typist:
    """Builds the stored events of a session."""

    def __init__(self, t=T0):
        self.rows, self.t, self.text = [], t, ""

    def add(self, kind, **data):
        self.rows.append(
            StoredEvent(event_id=len(self.rows) + 1, t_ms=self.t, file="main.py", kind=kind,
                        data=data)
        )  # fmt: skip

    def edit(self, offset, insert="", delete=""):
        assert self.text[offset : offset + len(delete)] == delete
        self.text = self.text[:offset] + insert + self.text[offset + len(delete) :]
        self.add("edit", offset=offset, insert=insert, delete=delete, pasted=False)

    def type(self, text, gap=150):
        for ch in text:
            self.edit(len(self.text), ch)
            self.t += gap
        return self

    def run(self, exit_code=1, error_type="TypeError", took=100):
        self.add("run_start")
        self.t += took
        self.add("run_end", exit_code=exit_code, error_type=error_type)
        return self


def live(rows):
    s = LiveSession()
    s.feed(rows)
    return s


# ---------------------------------------------------------------- when to ask


def test_asks_once_30_seconds_after_the_pattern_appears():
    typist = Typist().type(BAD)
    s = live(typist.rows)
    early = s.step(typist.t)
    assert early.ready == [] and early.next_ms is not None
    start = next(e.start_ms for e in mine_session("", "", s.events))
    assert start + 30_000 <= early.next_ms < start + 40_000
    assert (early.next_ms - T0) % 10_000 == 0  # the end of a window
    assert s.step(early.next_ms - 1).ready == []
    step = s.step(early.next_ms)
    (c,) = step.ready
    assert c.key[:3] == (start, "main.py", "int_division") and c.line == 2 and c.present
    assert s.step(early.next_ms, decided={c.key}).ready == []
    assert s.step(early.next_ms + MAX_LATE_MS + 1).ready == []


def test_a_pattern_fixed_within_seconds_is_not_asked_about():
    typist = Typist().type(BAD)
    typist.t += 2_000
    typist.edit(typist.text.index("/"), "/")
    s = live(typist.rows)
    assert s.step(typist.t + 60_000).ready == []


def test_a_pattern_that_was_run_and_then_fixed_is_asked_about_as_gone():
    typist = Typist().type(BAD).run()
    typist.t += 2_000
    typist.edit(typist.text.index("/"), "/")
    (c,) = live(typist.rows).step(typist.t + 40_000).ready
    assert not c.present
    assert "+print(xs[len(xs) // 2])" in c.messages[1]["content"]


def test_code_without_a_pattern_needs_no_second_look():
    typist = Typist().type("print('hello')\n")
    step = live(typist.rows).step(typist.t + 60_000)
    assert step.ready == [] and step.next_ms is None
    assert LiveSession().step(T0).next_ms is None


# ---------------------------------------------------------------- same as offline


def test_fed_in_pieces_it_finds_the_episodes_the_offline_code_finds():
    rng = random.Random(5)
    typist = Typist()
    for _ in range(25):
        if typist.text and rng.random() < 0.5:  # start over; otherwise it soon never parses again
            typist.edit(0, "", typist.text)
            typist.t += rng.choice([500, 40_000])
        typist.type(rng.choice(["for i in range(len('ab') / 2):\n    pass\n", BAD, "y = (1\n"]), 40)
        for _ in range(rng.randrange(6)):
            at = rng.randrange(len(typist.text))
            typist.edit(at, "", typist.text[at])
            typist.t += rng.choice([0, 100, 900, 20_000])
        if rng.random() < 0.4:
            typist.run(*rng.choice([(0, ""), (1, "TypeError")]))
    s, i = LiveSession(), 0
    while i < len(typist.rows):
        # Batches never split one moment here: an edit command with one timestamp is one batch.
        j = min(len(typist.rows), i + rng.randrange(1, 40))
        while j < len(typist.rows) and typist.rows[j].t_ms == typist.rows[j - 1].t_ms:
            j += 1
        s.feed(typist.rows[i:j])
        i = j
    offline = mine_session("", "", to_replay_events(typist.rows))
    want = {(e.start_ms, e.detector, e.rule, e.end_ms, e.persistent) for e in offline}
    now = s.events[-1].timestamp
    got = {(e.start_ms, e.detector, e.rule, e.end_ms, e.persistent) for e in s._episodes(now)}
    assert len(want) > 3 and got == want


def test_the_prompt_holds_code_change_flag_and_trace():
    typist = Typist().type(BAD).run()
    typist.t += 12_000
    typist.type("# hm")
    (c,) = live(typist.rows).step(typist.t + 40_000).ready
    system, user = (m["content"] for m in c.messages)
    assert "Answer with exactly one line" in system
    for part in ("File: main.py", ">>    2 | print(xs[len(xs) / 2])", "+# hm",
                 "(int_division). Detector: line 2", "ran main.py: error (TypeError)",
                 "typed '# hm' at line 3"):  # fmt: skip
        assert part in user, part
    assert "live" not in user and c.probs is None  # not the cohort; the model answers


LOOP = "for i in range(9):\n    if i == 3:\n        print(i)\n"


def moving_break(t=T0, move=True):
    """A ``break`` that ends the first pass, is run and (with ``move``) tried at another depth."""
    typist = Typist(t).type(LOOP + "    break\n").run(0, "")
    typist.t += 3_000
    if move:
        typist.edit(len(LOOP), "    ")
        typist.t += 2_000
    typist.run(0, "")
    return typist


@pytest.mark.parametrize("move", [True, False])
def test_a_rule_answers_for_the_indentation_detector(move):
    typist = moving_break(move=move)
    found = live(typist.rows).step(typist.t + 40_000).ready
    (c,) = [c for c in found if c.key[2] == "indentation_scope"]
    assert max(c.probs, key=c.probs.get) == ("indentation_scope" if move else "NONE")
    assert sum(c.probs.values()) == pytest.approx(1)


def test_the_pause_the_student_is_in_counts():
    typist = Typist().type("x = 1\n")
    events = live(typist.rows).events
    last = events[-1].timestamp
    end = next(r["window_end_ms"] for r in session_windows("", "", events) if r["n_edits"])
    silent = session_windows("", "", events)[0]
    now = session_windows("", "", events, now=end)[0]
    assert silent["state_pause_s"] == 0
    assert now["state_pause_s"] == pytest.approx((end - last) / 1000)
    assert now["pauses_2_10s"] == 0  # it is not over


# ---------------------------------------------------------------- the model


@pytest.fixture
def stub():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), vllm_stub.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/v1"
    httpd.shutdown()
    httpd.server_close()


def test_label_probabilities_over_http(stub):
    typist = Typist().type(BAD)
    (c,) = live(typist.rows).step(typist.t + 40_000).ready
    probs = Llm(stub, "stub").label_probs(c.messages)
    assert list(probs) == list(LABELS)
    assert probs["int_division"] == pytest.approx(0.9) and sum(probs.values()) == pytest.approx(1)


def test_a_label_of_several_tokens_is_summed_without_the_generated_one():
    tokens = ["label", ":", " int", "_div", "ision", "\n"]
    assert label_logprob("int_division", tokens, [None, -9, -1, -2, -3, -50]) == -6
    with pytest.raises(LlmError):
        label_logprob(
            "int_division", ["label", ":", " in", "t_divisions", "\n"], [None, 0, 0, 0, 0]
        )


def test_the_chat_template():
    assert chat_prompt([{"role": "system", "content": "a"}, {"role": "user", "content": "b"}]) == (
        "<|im_start|>system\na<|im_end|>\n<|im_start|>user\nb<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\nlabel:"
    )


def test_an_unreachable_model_is_an_llm_error():
    with pytest.raises(LlmError):
        Llm("http://127.0.0.1:9/v1", "x", timeout=1).label_probs([])


# ---------------------------------------------------------------- queue and worker


def with_services(test):
    """Run ``test(db, schedule)`` on empty services."""

    async def go():
        db, schedule = Database(URL), Schedule(REDIS)
        async with db.engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await db.create_tables()
        await schedule.redis.flushdb()
        try:
            await test(db, schedule)
        finally:
            await schedule.close()
            await db.close()

    asyncio.run(go())


async def store(db, rows, clock_ahead_ms=0):
    """A session whose last event happened, on the server's clock, when ``typist.t`` says."""
    async with db.session.begin() as s:
        row = CodingSession(participant="P", assignment="A", token_hash="x")
        s.add(row)
        await s.flush()
        s.add(Consent(session_id=row.id, version="t"))
        for r in rows:
            r.session_id = row.id
            r.received_at = datetime.fromtimestamp(r.t_ms / 1000, UTC) + timedelta(milliseconds=20)
            r.t_ms += clock_ahead_ms
        s.add_all(rows)
    return row.id


async def detections(db):
    async with db.session() as s:
        return list(await s.scalars(select(Detection)))


async def hints(db):
    async with db.session() as s:
        return list(await s.scalars(select(Hint).order_by(Hint.id)))


@needs_services
def test_a_session_is_queued_once_and_new_activity_survives_the_job():
    async def test(_, schedule):
        a = uuid.uuid4()
        for _ in range(3):
            await schedule.active(a)
        assert await schedule.redis.zcard(DUE) == 1
        assert await schedule.claim() is None  # due in 10 s
        await schedule.redis.zadd(DUE, {str(a): 1})
        session_id, lease = await schedule.claim()
        assert session_id == a and await schedule.claim() is None
        await schedule.done(a, lease, None)
        assert await schedule.redis.zcard(DUE) == 0

        await schedule.redis.zadd(DUE, {str(a): 1})
        _, lease = await schedule.claim()
        await schedule.active(a)  # while the job is running
        await schedule.done(a, lease, None)
        assert await schedule.redis.zscore(DUE, str(a)) < lease

    with_services(test)


@needs_services
@pytest.mark.parametrize("clock_ahead_ms", [0, 7 * 3_600_000, -90_000])
def test_a_misconception_is_stored_and_helped_with_once(stub, clock_ahead_ms):
    async def test(db, schedule):
        typist = Typist(now_ms() - 60_000).type(BAD)
        sid = await store(db, typist.rows, clock_ahead_ms)
        worker = Worker(db, schedule, Llm(stub, "stub"), 0.75)
        for _ in range(2):  # the second look, and a second worker, add nothing
            await worker.look(sid)
        await Worker(db, schedule, Llm(stub, "stub"), 0.75).look(sid)
        (d,) = await detections(db)
        assert (d.label, d.detector, d.line, d.flagged, d.present) == (
            "int_division", "int_division", 2, True, True)  # fmt: skip
        assert d.confidence == pytest.approx(0.9)
        (h,) = await hints(db)
        assert (h.detection_id, h.level, h.line, h.label) == (d.id, 1, 2, "int_division")
        assert "len(xs) / 2" in h.content["text"]

    with_services(test)


@needs_services
def test_the_rule_flags_without_a_model():
    async def test(db, schedule):
        sid = await store(db, moving_break(now_ms() - 60_000).rows)
        await Worker(db, schedule, Llm("http://127.0.0.1:9/v1", "x", timeout=1), 0.75).look(sid)
        (d,) = await detections(db)
        assert (d.label, d.model, d.flagged) == ("indentation_scope", "indentation-rule", True)

    with_services(test)


@needs_services
def test_below_the_threshold_it_is_stored_without_help(stub):
    async def test(db, schedule):
        sid = await store(db, Typist(now_ms() - 60_000).type(BAD).rows)
        await Worker(db, schedule, Llm(stub, "stub"), 0.95).look(sid)
        assert [d.flagged for d in await detections(db)] == [False]
        assert await hints(db) == []

    with_services(test)


@needs_services
def test_when_the_model_is_down_it_is_asked_again(stub):
    async def test(db, schedule):
        sid = await store(db, Typist(now_ms() - 60_000).type(BAD).rows)
        worker = Worker(db, schedule, Llm("http://127.0.0.1:9/v1", "x", timeout=1), 0.75)
        again = await worker.look(sid)
        assert 0 < again - now_ms() <= 10_000 and await detections(db) == []
        worker.llm = Llm(stub, "stub")
        await worker.look(sid)
        assert len(await detections(db)) == 1

    with_services(test)


@needs_services
def test_withdrawing_deletes_detections_and_stops_the_analysis(stub):
    async def test(db, schedule):
        sid = await store(db, Typist(now_ms() - 60_000).type(BAD).rows)
        worker = Worker(db, schedule, Llm(stub, "stub"), 0.75)
        (c,) = live(Typist(now_ms() - 60_000).type(BAD).rows).step(now_ms()).ready
        await worker.look(sid)
        assert len(await detections(db)) == 1
        await ingest.withdraw(db, sid)
        assert await detections(db) == [] and await hints(db) == []
        await worker.decide(sid, c, 0)  # an answer that comes after the withdrawal
        assert await worker.look(sid) is None and sid not in worker.sessions
        assert await detections(db) == []
        async with db.session() as s:
            assert await s.scalar(text("select count(*) from events")) == 0

    with_services(test)


@needs_services
def test_the_loop_takes_due_sessions_and_stops(stub):
    async def test(db, schedule):
        sid = await store(db, Typist(now_ms() - 60_000).type(BAD).rows)
        await schedule.redis.zadd(DUE, {str(sid): 1})
        worker, stop = Worker(db, schedule, Llm(stub, "stub"), 0.75), asyncio.Event()
        task = asyncio.create_task(worker.run(stop))
        for _ in range(100):
            if await hints(db) and not await schedule.redis.zcard(DUE):
                break
            await asyncio.sleep(0.05)
        stop.set()
        await asyncio.wait_for(task, 5)
        assert len(await hints(db)) == 1 and await schedule.redis.zcard(DUE) == 0

    with_services(test)


# ---------------------------------------------------------------- the ladder (#24)


def work(typist, minutes):
    """Edits elsewhere in the program, one every 10 s."""
    for _ in range(round(minutes * 6)):
        typist.t += 10_000
        typist.edit(0, "#") if typist.text[0] != "#" else typist.edit(0, "", "#")
    return typist


def situation(typist):
    s = live(typist.rows)
    now = typist.t
    keys = {k: k[2] for k in s.present()}
    return s, now, keys


def test_help_goes_up_while_the_pattern_stays_and_the_student_works():
    typist = Typist().type(BAD)
    s, now, keys = situation(typist)
    assert next_help(s, now, [], keys).level == 1
    first = Given("int_division", 1, now)
    assert next_help(s, now, [first], keys) is None
    assert next_help(s, now + 3_600_000, [first], keys) is None  # an hour of thinking or a break
    s, later, keys = situation(work(typist, 1))
    assert next_help(s, later, [first], keys) is None
    s, later, keys = situation(work(typist, 1.2))
    assert next_help(s, later, [first], keys).level == 2
    assert next_help(s, later, [Given("int_division", 5, now)], keys) is None  # nothing after 5


def test_help_goes_on_from_an_earlier_session():
    s, now, keys = situation(Typist().type(BAD))
    earlier = [Given("int_division", 1, None), Given("int_division", 2, None)]
    assert next_help(s, now, earlier, keys).level == 3
    assert next_help(s, now, [Given("aliasing", 4, None)], keys).level == 1


def test_no_help_when_the_pattern_is_gone_unconfirmed_or_another_label():
    typist = Typist().type(BAD)
    s, now, keys = situation(typist)
    assert next_help(s, now, [], {}) is None
    assert next_help(s, now, [], dict.fromkeys(keys, "aliasing")) is None
    typist.edit(typist.text.index("/"), "/")
    assert next_help(live(typist.rows), typist.t, [], keys) is None


def test_resolved_after_five_minutes_of_work_without_the_pattern():
    typist = Typist().type(BAD)
    s, now, keys = situation(typist)
    given = [Given("int_division", 1, now)]
    s, later, _ = situation(work(typist, 6))
    assert resolved(s, later, given, []) == set()  # still there
    assert resolved(s, later, given, keys) == {"int_division"}  # but judged harmless
    typist.edit(typist.text.index("/"), "/")
    s, later, _ = situation(work(typist, 4))
    assert resolved(s, later, given, []) == set()
    assert resolved(s, later + 3_600_000, given, []) == set()  # a break is not work
    s, later, _ = situation(work(typist, 1.2))
    assert resolved(s, later, given, []) == {"int_division"}


def test_help_from_an_earlier_session_is_resolved_by_working_without_the_pattern():
    typist = work(Typist().type("x = 1\n"), 5.5)
    assert resolved(live(typist.rows), typist.t, [Given("aliasing", 3, None)], []) == {"aliasing"}


def test_windows_are_counted_as_in_the_2021_data():
    typist = Typist().type("x = 1\n")
    work(typist, 1)
    typist.t += 300_000
    work(typist, 1)
    s = live(typist.rows)
    ends = [r["window_end_ms"] for r in session_windows("", "", s.events)]
    for since in (T0, T0 + 35_000, T0 + 200_000):
        assert s.windows_since(since, ends[-1]) == sum(e > since for e in ends)


@needs_services
def test_the_ladder_from_the_first_question_to_solved(stub):
    async def test(db, schedule):
        typist = Typist(now_ms() - 20 * 60_000).type(BAD)
        sid = await store(db, typist.rows)
        llm = Llm(stub, "stub")

        async def look_after(at):
            """What a worker that has just started finds, with the clock at ``at``."""
            async with db.session.begin() as s:
                last = await s.scalar(select(CodingSession.last_event_id).where(
                    CodingSession.id == sid))  # fmt: skip
                new = [r for r in typist.rows if r.event_id > last]
                for r in new:
                    r.session_id = sid
                    r.received_at = datetime.fromtimestamp(r.t_ms / 1000, UTC)
                s.add_all(new)
                row = await s.get(CodingSession, sid)
                row.last_event_id = len(typist.rows)
            with pytest.MonkeyPatch.context() as m:
                m.setattr("backend.worker.main.now_ms", lambda: at)
                await Worker(db, schedule, llm, 0.75).look(sid)

        async with db.session.begin() as s:
            (await s.get(CodingSession, sid)).last_event_id = len(typist.rows)
        typist.t += 40_000
        await look_after(typist.t)
        for level in range(2, 8):
            work(typist, 2.2)
            await look_after(typist.t)
            await look_after(typist.t)
            assert [h.level for h in await hints(db)] == list(range(1, min(level, 5) + 1))
        typist.edit(typist.text.index("/"), "/")
        await look_after(work(typist, 5.5).t)
        assert all(h.resolved_at for h in await hints(db))
        # It comes back: from the start.
        typist.edit(typist.text.index("//"), "", "/")
        await look_after(work(typist, 1).t)
        assert [h.level for h in await hints(db)] == [1, 2, 3, 4, 5, 1]

        async with db.session() as s:
            (m,) = await profile(s, "P")
            assert (m.label, m.detections, m.sessions) == ("int_division", 2, 1)
            assert (m.level, m.hints) == (1, 6)
            assert await profile(s, "somebody else") == []
        await ingest.withdraw(db, sid)
        async with db.session() as s:
            assert await profile(s, "P") == []

    with_services(test)


@needs_services
def test_no_help_while_the_code_does_not_parse_or_after_the_end(stub):
    async def test(db, schedule):
        broken = Typist(now_ms() - 60_000).type(BAD + "print(")
        sid = await store(db, broken.rows)
        await Worker(db, schedule, Llm(stub, "stub"), 0.75).look(sid)
        assert len(await detections(db)) == 1 and await hints(db) == []
        sid = await store(db, Typist(now_ms() - 60_000).type(BAD).rows)
        await ingest.end_session(db, sid)
        await Worker(db, schedule, Llm(stub, "stub"), 0.75).look(sid)
        assert await hints(db) == []

    with_services(test)


@needs_services
def test_the_models_question_is_used_cached_and_forgotten(stub):
    question = "What kind of number does `len(xs) / 2` give when `xs` has three items?"
    asked = []

    class Asks(Llm):
        def ask(self, messages, max_tokens=80):
            asked.append(messages)
            return question

    async def test(db, schedule):
        worker = Worker(db, schedule, Asks(stub, "m"), 0.75)
        for _ in range(2):  # two students with the same code
            sid = await store(db, Typist(now_ms() - 60_000).type(BAD).rows)
            async with db.session.begin() as s:
                (await s.get(CodingSession, sid)).participant = str(sid)
            await worker.look(sid)
        assert [(h.content["text"], h.written_by) for h in await hints(db)] == [(question, "m")] * 2
        assert len(asked) == 1
        (first, *_) = await hints(db)
        await schedule.forget(first.session_id)
        assert await schedule.redis.keys("codepulse:question*") == []

    with_services(test)


@needs_services
def test_help_goes_on_without_redis_or_a_usable_answer(stub):
    async def test(db, _):
        away = Schedule("redis://127.0.0.1:9/0")
        sid = await store(db, Typist(now_ms() - 60_000).type(BAD).rows)
        await Worker(db, away, Llm(stub, "stub"), 0.75).look(sid)
        (h,) = await hints(db)
        assert h.written_by == "template"
        await away.close()

    with_services(test)
