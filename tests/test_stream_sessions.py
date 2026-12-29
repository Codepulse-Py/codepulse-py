"""The replay harness (docs/replay_harness.md).

The end-to-end test needs TEST_DATABASE_URL and TEST_REDIS_URL, as tests/test_pipeline.py."""

import asyncio
import json
import lzma
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from backend.app import schedule
from backend.app.db import CodingSession, Consent, Database, StoredEvent
from backend.app.schemas import BATCH
from scripts import stream_sessions
from scripts.replay_sessions import Student, pattern_ms
from scripts.stream_sessions import Clock, NoModel, batches, choose, excerpt, results, working_time
from tests.test_pipeline import BAD, REDIS, T0, URL, Typist, needs_services, with_services, work
from tests.test_replay_sessions import packed

GOOD = "total = 0\nfor i in range(3):\n    total += i\nprint(total)\n"


def recorded(typist):
    rows = packed(typist)
    return {"student": "S1", "assignment": "A", "rows": rows, "pattern_ms": pattern_ms(rows)}


def long_session():
    typist = Typist().type(GOOD)
    typist.t += 3_600_000  # a long break
    typist.edit(0, "", typist.text)
    return work(typist.type(GOOD).type(BAD).run(), 5)


def test_breaks_are_cut_and_the_rest_keeps_its_pace():
    rows = [[t, "a.py", "run_start", {}] for t in (1000, 1500, 61_500, 9_000_000, 9_000_010)]
    assert working_time(rows) == [0, 500, 60_500, 120_500, 120_510]


def test_batches_are_what_the_service_accepts():
    rows = long_session().rows
    out = batches(packed(long_session()))
    events = [e for _, batch in out for e in batch]
    assert [e["id"] for e in events] == [r.event_id for r in rows]
    assert [e["t"] for e in events] == [r.t_ms for r in rows]
    assert all(b[0] > a[0] for a, b in zip(out, out[1:], strict=False))
    for _, batch in out:
        BATCH.validate_python({"events": batch})
        assert batch[-1]["t"] - batch[0]["t"] <= 100


def test_an_excerpt_asks_the_same_as_the_whole_session():
    whole = recorded(long_session())
    short = excerpt(whole, 3)
    assert len(short["rows"]) < len(whole["rows"])
    assert short["rows"][0][3][1] == GOOD[: len(short["rows"][0][3][1])]  # the text by then
    assert (short["rows"][0][0] - T0) % 10_000 == 0
    a, b = (Student(NoModel(), 0.75).session("A", s["rows"])["decisions"] for s in (whole, short))
    assert len(a) == 1 and a[0]["start_ms"] == whole["pattern_ms"]
    for k in ("start_ms", "at_ms", "file", "detector", "rule", "line", "prompt"):
        assert a[0][k] == b[0][k]
    assert excerpt(recorded(Typist().type(GOOD)), 3) is None


def test_the_sample_is_always_the_same(tmp_path):
    path = tmp_path / "pack.xz"
    all_of_it = [{"assignment": f"A{i}", "rows": [], "pattern_ms": None} for i in range(20)]
    with lzma.open(path, "wt") as f:
        f.write(json.dumps({"student": "S1", "sessions": all_of_it}) + "\n")
    assert len(choose(path, None, None)) == len(choose(path, 50, None)) == 20
    assert choose(path, 5, None) == choose(path, 5, None) and len(choose(path, 5, None)) == 5
    assert choose(path, 5, 3) == []


def test_times_of_the_database_become_times_of_the_recording():
    began = datetime(2026, 12, 29, tzinfo=UTC)
    clock = Clock([(began, 1000), (began + timedelta(seconds=1), 11_000)], speed=10)
    assert clock.when(began + timedelta(seconds=0.5)) == 6000
    assert clock.when(began + timedelta(seconds=3)) == 31_000


def test_the_clock_can_go_faster(monkeypatch):
    now = datetime.now(UTC)
    assert abs(schedule.now_ms() - schedule.clock_ms(now)) < 5_000
    monkeypatch.setattr(schedule, "SPEED", 10)
    assert schedule.clock_ms(now + timedelta(seconds=1)) - schedule.clock_ms(now) == 10_000
    assert abs(schedule.now_ms() - schedule.clock_ms(now)) < 50_000


@pytest.mark.parametrize("option", ["--url", "--database", "--redis"])
def test_recorded_sessions_stay_on_this_computer(monkeypatch, option):
    args = ["stream_sessions.py", "run", "pack", "out", option, "http://example.com:8001"]
    monkeypatch.setattr(sys, "argv", args)
    with pytest.raises(SystemExit):
        stream_sessions.main()


# ---------------------------------------------------------------- end to end


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def service():
    """The API, the worker and the model stub as they run in Docker, 50 times as fast."""

    async def empty(db, _):
        pass

    with_services(empty)
    api, llm = free_port(), free_port()
    env = os.environ | {
        "DATABASE_URL": URL,
        "REDIS_URL": REDIS,
        "LLM_URL": f"http://127.0.0.1:{llm}/v1",
        "CLOCK_SPEED": "50",
    }
    python = [sys.executable, "-m"]
    commands = [
        [*python, "models.serving.vllm_stub"],
        [*python, "uvicorn", "backend.app.main:app", "--port", str(api), "--log-level", "warning"],
        [*python, "backend.worker.main"],
    ]
    running = [subprocess.Popen(c, env=env | {"PORT": str(llm)}) for c in commands]
    try:
        for _ in range(150):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{api}/health")
                break
            except urllib.error.URLError:
                time.sleep(0.1)
        yield f"http://127.0.0.1:{api}"
    finally:
        for p in running:
            p.terminate()
        for p in running:
            p.wait(10)


@needs_services
def test_streamed_sessions_get_the_same_decisions(service, tmp_path):
    todo = [recorded(long_session()), recorded(Typist().type(GOOD)) | {"assignment": "B"}]
    out = tmp_path / "out.jsonl"
    stream = lambda: asyncio.run(stream_sessions.run(todo, out, service, URL, REDIS, 2))  # noqa: E731
    assert stream()
    by_name = {r["assignment"]: r for r in results(out)}
    assert by_name["B"]["decisions"] == [] and by_name["B"]["finished"]
    r = by_name["A"]
    (d,) = r["decisions"]
    assert r["finished"] and r["speed"] == 50
    assert (d["label"], d["flagged"], d["start_ms"]) == (
        "int_division",
        True,
        todo[0]["pattern_ms"],
    )
    assert 0 <= d["at_ms"] - d["due_ms"] < 60_000
    assert [h["level"] for h in r["hints"]][:2] == [1, 2] and r["hints"][0]["shown"]
    assert r["edits"] == sum(x[2] == "edit" for x in todo[0]["rows"])
    assert [x[1:] for x in r["runs"]] == [["run_start", None, None], ["run_end", 1, "TypeError"]]
    assert "len(xs)" not in out.read_text()  # no code in the results
    assert stream_sessions.check(todo, results(out)) == {"in both": 1}
    summary = stream_sessions.summary(results(out))
    assert summary["flags"] == {"int_division": 1} and summary["sessions"] == 2

    assert stream() and len(results(out)) == 2  # nothing is repeated
    assert stored() == [0, 0, 0]


@needs_services
def test_ctrl_c_deletes_what_was_sent(service, tmp_path):
    pack, out = tmp_path / "pack.xz", tmp_path / "out.jsonl"
    with lzma.open(pack, "wt") as f:
        f.write(json.dumps({"student": "S1", "sessions": [recorded(long_session())]}) + "\n")
    script = [sys.executable, "scripts/stream_sessions.py", "run", str(pack), str(out)]
    where = ["--url", service, "--database", URL, "--redis", REDIS]
    running = subprocess.Popen(
        [*script, *where],
        stdout=subprocess.PIPE,
        text=True,
        # A program inherits that Ctrl+C is ignored, which is so when pytest runs in the background.
        preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL),
    )
    for _ in range(100):
        if stored()[2]:
            break
        time.sleep(0.05)
    assert stored()[:2] == [1, 1]
    running.send_signal(signal.SIGINT)
    assert "stopped" in running.communicate(timeout=20)[0] and running.returncode == 1
    assert stored() == [0, 0, 0] and results(out) == []


def stored():
    """Sessions, consents and events in the database."""

    async def count():
        db = Database(URL)
        async with db.session() as s:
            tables = (CodingSession, Consent, StoredEvent)
            n = [await s.scalar(select(func.count()).select_from(t)) for t in tables]
        await db.close()
        return n

    return asyncio.run(count())
