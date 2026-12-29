"""Replaying recorded sessions through the live code (docs/live_replay.md)."""

import json

import pytest

from backend.app.db import CodingSession
from backend.worker.main import Worker
from features.windows import RunOutcome
from replay.engine import Edit
from replay.progsnap import Event
from scripts.replay_sessions import Student, live_rows, page, summary
from tests.test_pipeline import (
    BAD,
    Typist,
    detections,
    hints,
    needs_services,
    store,
    with_services,
    work,
)


class FakeLlm:
    model = "fake"

    def __init__(self, sure=0.9, question="What type does this division give you here?"):
        self.sure, self.text = sure, question

    def label_probs(self, messages):
        return {"int_division": self.sure, "NONE": 1 - self.sure}

    def ask(self, messages):
        return self.text


def packed(typist):
    order = ("offset", "insert", "delete")
    return [
        [r.t_ms, r.file, r.kind, [r.data[k] for k in order] if r.kind == "edit" else r.data]
        for r in typist.rows
    ]


def long_session(t=1_000_000):
    """The pattern stays while the student works on: hints of several levels."""
    return work(Typist(t).type(BAD).run(), 5)


def test_a_recorded_session_becomes_live_events():
    edit = Event(1, 10, "a.py", "edit", edit=Edit(1, 0, "x", ""))
    run, other = Event(2, 20, "a.py", "run"), Event(3, 15, "a.py", "other")
    failed = RunOutcome(True, False, "NameError", 21)
    assert live_rows([edit, run, other], {20: failed}) == [
        [10, "a.py", "edit", [0, "x", ""]],
        [20, "a.py", "run_start", {}],
        [21, "a.py", "run_end", {"exit_code": 1, "error_type": "NameError"}],
    ]


def test_decision_and_hints_go_up():
    out = Student(FakeLlm(), 0.75).session("A", packed(long_session()))
    (d,) = out["decisions"]
    assert (d["label"], d["by"], d["flagged"]) == ("int_division", "model", True)
    levels = [h["level"] for h in out["hints"]]
    assert levels == [1, 2, 3]
    first, second = out["hints"][:2]
    assert (first["written_by"], second["written_by"]) == ("model", "template")
    assert first["at_ms"] == d["at_ms"]


def test_unsure_answers_give_no_hint_and_bad_questions_are_replaced():
    out = Student(FakeLlm(sure=0.6), 0.75).session("A", packed(long_session()))
    assert [d["flagged"] for d in out["decisions"]] == [False] and out["hints"] == []
    out = Student(FakeLlm(question="Use // instead."), 0.75).session("A", packed(long_session()))
    assert out["hints"][0]["written_by"] == "template"


def test_hints_of_an_earlier_session_count():
    student = Student(FakeLlm(), 0.75)
    student.session("A", packed(Typist().type(BAD)))
    later = student.session("B", packed(Typist(90_000_000).type(BAD)))
    assert [h["level"] for h in later["hints"]] == [2]


@needs_services
def test_the_worker_gives_the_same_answers(monkeypatch):
    """The replay has its own loop. On the same looks it must do what the worker does."""
    typist = long_session()
    replayed = Student(FakeLlm(), 0.75).session("A", packed(typist))

    async def test(db, schedule):
        sid = await store(db, [])
        worker, i, rows = Worker(db, schedule, FakeLlm(), 0.75), 0, typist.rows
        while i < len(rows):
            j = i
            while j < len(rows) and rows[j].t_ms <= rows[i].t_ms + 10_000:
                j += 1
            now = rows[j - 1].t_ms
            await add(db, sid, rows[i:j])
            again = await look(monkeypatch, worker, sid, now)
            while again is not None and (j == len(rows) or again < rows[j].t_ms):
                again = await look(monkeypatch, worker, sid, again)
            i = j
        got = [(d.start_ms, d.label, d.flagged) for d in await detections(db)]
        assert got == [(d["start_ms"], d["label"], d["flagged"]) for d in replayed["decisions"]]
        got = [(h.at_ms, h.label, h.level, h.written_by) for h in await hints(db)]
        by = {"model": "fake", "template": "template"}
        assert got == [
            (h["at_ms"], h["label"], h["level"], by[h["written_by"]]) for h in replayed["hints"]
        ]
        async with db.session() as s:
            assert await s.get(CodingSession, sid)

    with_services(test)


async def add(db, sid, rows):
    from datetime import UTC, datetime

    async with db.session.begin() as s:
        for r in rows:
            r.session_id, r.received_at = sid, datetime.fromtimestamp(r.t_ms / 1000, UTC)
        s.add_all(rows)


async def look(monkeypatch, worker, sid, now):
    monkeypatch.setattr("backend.worker.main.now_ms", lambda: now)
    return await worker.look(sid)


def test_summary_and_page():
    student = Student(FakeLlm(question="Is <b> a whole number here?"), 0.75)
    out = [{"student": "S1", "sessions": [student.session("A", packed(long_session()))]}]
    out = json.loads(json.dumps(out))  # as read from the file
    s = summary(out)
    assert s["decisions"] == {"model": 1} and s["hints_by_level"] == {1: 1, 2: 1, 3: 1}
    assert (s["questions_asked"], s["questions_by_model"]) == (1, 1)
    text = page(out)
    assert "Is &lt;b&gt; a whole number here?" in text and "<mark>&gt;&gt;" in text
    assert "S1, A: 1 decisions, 3 hints" in text
    assert "<section" not in page([]) and summary([])["model_time"] is None


def test_an_edit_has_three_parts():
    with pytest.raises(ValueError):
        Student(FakeLlm(), 0.75).session("A", [[1, "a.py", "edit", [0, "x"]]])
