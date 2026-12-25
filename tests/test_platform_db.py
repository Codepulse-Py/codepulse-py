"""The rules of the hosted platform's database (supabase/migrations), tried as each kind of user.

Needs TEST_DATABASE_URL (CI sets it); works in a database of its own beside it.
"""

import asyncio
import hashlib
import json
import os
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import asyncpg
import pytest

URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL is not set")
ROOT = Path(__file__).parents[1]
NAME = "platform_test"
CONSENT = "platform-2026-12a"

ADA, BOB, EVE, TESS, TOM, ROOT_ = (uuid.uuid4() for _ in range(6))
PEOPLE = {ADA: "Ada", BOB: "Bob", EVE: "Eve", TESS: "Tess", TOM: "Tom", ROOT_: "Root"}


class World:
    """One course of Tess with Ada and Bob in it; Eve is in no course; Tom teaches another one."""

    db: asyncpg.Connection
    course: uuid.UUID
    lab: uuid.UUID
    hidden: uuid.UUID

    @asynccontextmanager
    async def be(self, person, role="authenticated"):
        async with self.db.transaction():
            claims = json.dumps({"sub": str(person)}) if person else ""
            await self.db.execute("select set_config('request.jwt.claims', $1, true)", claims)
            await self.db.execute(f"set local role {role}")
            yield self.db

    async def ask(self, person, sql, *args):
        async with self.be(person) as db:
            return await db.fetchval(sql, *args)

    async def rows(self, person, sql, *args):
        async with self.be(person) as db:
            return [dict(r) for r in await db.fetch(sql, *args)]

    async def server(self, sql, *args):
        async with self.be(None, "service_role") as db:
            value = await db.fetchval(sql, *args)
        return json.loads(value) if isinstance(value, str) else value

    async def refused(self, person, sql, *args, code=None):
        with pytest.raises(asyncpg.PostgresError) as e:
            await self.ask(person, sql, *args)
        if code:
            assert e.value.message == code
        else:
            assert isinstance(e.value, asyncpg.InsufficientPrivilegeError), repr(e.value)

    async def recording(self, person, n=3):
        """A session with ``n`` events. The student must have agreed."""
        session = await self.ask(person, "select start_session($1)", self.lab)
        await self.ask(person, "select store_events($1, 1, 'main.py', $2)", session, events(n))
        return session

    async def found(self, person, session, label="aliasing", flagged=True, start=1):
        """An answered detection."""
        await self.server("select gateway_open($1, $2, $3)", person, session,
                          json.dumps([candidate(label, start)]))  # fmt: skip
        found = await self.server("select gateway_detections($1)", session)
        d = next(d for d in found if (d["detector"], d["start_ms"]) == (label, start))
        rules = await self.db.fetchval("select id from models where kind = 'rules'")
        probs = json.dumps({label if flagged else "NONE": 1})
        await self.server("select gateway_answer($1, $2, $3, null, 5)", d["id"], rules, probs)
        return d["id"]

    async def hint(self, person, session, detection):
        return await self.ask(person, "select give_hint($1, $2, 1, 2, '{}', false)",
                              session, detection)  # fmt: skip


def events(n):
    return json.dumps([{"t": 1000 + i, "kind": "key", "key": "a"} for i in range(n)])


def candidate(detector="aliasing", start=1, **more):
    prompt = {"classify": [{"role": "user", "content": "SECRET CODE"}], "question": None}
    return {"start_ms": start, "file": "main.py", "detector": detector, "rule": "", "line": 2,
            "present": True, "prompt": prompt} | more  # fmt: skip


async def build() -> World:
    w = World()
    w.db = await asyncpg.connect(URL.rpartition("/")[0] + f"/{NAME}")
    for person, name in PEOPLE.items():
        # Everybody claims to be an administrator; nobody becomes one.
        meta = json.dumps({"full_name": name, "role": "admin", "wants_instructor": name == "Tom"})
        await w.db.execute("insert into auth.users values ($1, $2, $3)", person, f"{name}@x", meta)
    await w.db.execute("update profiles set role = 'admin' where id = $1", ROOT_)
    for teacher in (TESS, TOM):
        await w.ask(ROOT_, "select admin_set_role($1, 'instructor')", teacher)
    new = "insert into courses (name) values ($1) returning id"
    w.course = await w.ask(TESS, new, "Python 1")
    await w.ask(TOM, new, "Another")
    lab = "insert into assignments (course_id, title, published) values ($1, $2, $3) returning id"
    w.lab = await w.ask(TESS, lab, w.course, "Lab 1", True)
    w.hidden = await w.ask(TESS, lab, w.course, "Exam", False)
    code = await w.ask(TESS, "select join_code from courses where id = $1", w.course)
    for student in (ADA, BOB):
        assert await w.ask(student, "select join_course($1)", f" {code[:4]}-{code[4:].lower()} ")
        await w.ask(student, "select give_consent($1)", CONSENT)
    return w


def world(test):
    """Run an async test with a fresh database."""

    def run():
        async def go():
            admin = await asyncpg.connect(URL)
            await admin.execute(f"drop database if exists {NAME} with (force)")
            await admin.execute(f"create database {NAME}")
            await admin.close()
            db = await asyncpg.connect(URL.rpartition("/")[0] + f"/{NAME}")
            await db.execute((ROOT / "tests" / "platform_stub.sql").read_text())
            for migration in sorted((ROOT / "supabase" / "migrations").glob("*.sql")):
                await db.execute(migration.read_text())
            await db.close()
            w = await build()
            try:
                await test(w)
            finally:
                await w.db.close()

        asyncio.run(go())

    run.__name__ = test.__name__
    return run


@world
async def test_nobody_chooses_their_own_role(w):
    roles = {r["full_name"]: r["role"] for r in await w.db.fetch("select * from profiles")}
    assert roles == {"Ada": "student", "Bob": "student", "Eve": "student", "Tess": "instructor",
                     "Tom": "instructor", "Root": "admin"}  # fmt: skip
    await w.refused(ADA, "update profiles set role = 'admin' where id = $1", ADA)
    await w.refused(ADA, "select admin_set_role($1, 'admin')", ADA, code="unauthorized")
    await w.refused(TESS, "select * from admin_people()", code="unauthorized")
    await w.refused(ROOT_, "select admin_set_role($1, 'student')", ROOT_, code="own_role")
    await w.refused(ADA, "insert into courses (name) values ('Mine')")


@world
async def test_a_visitor_without_an_account_gets_nothing(w):
    tables = await w.db.fetch("select tablename from pg_tables where schemaname = 'public'")
    functions = await w.db.fetch(
        "select p.oid::regprocedure::text f from pg_proc p "
        "where pronamespace in ('public'::regnamespace, 'private'::regnamespace)"
    )
    assert len(tables) == 13 and len(functions) > 40
    for t in tables:
        assert not await w.db.fetchval(
            "select has_table_privilege('anon', $1, 'select, insert, update, delete')",
            f"public.{t['tablename']}",
        )
        assert await w.db.fetchval(
            "select relrowsecurity from pg_class where oid = $1::regclass",
            f"public.{t['tablename']}",
        )
    for f in functions:
        allowed = "select has_function_privilege($1, $2, 'execute')"
        assert not await w.db.fetchval(allowed, "anon", f["f"]), f["f"]
        if f["f"].startswith(("gateway_", "queue_", "private.record", "private.queue")):
            assert not await w.db.fetchval(allowed, "authenticated", f["f"]), f["f"]


@world
async def test_people_see_only_who_they_share_a_course_with(w):
    async def names(person):
        rows = await w.rows(person, "select full_name from profiles order by 1")
        return [r["full_name"] for r in rows]

    assert await names(ADA) == ["Ada", "Tess"]
    assert await names(TESS) == ["Ada", "Bob", "Tess"]
    assert await names(EVE) == ["Eve"]
    assert await names(TOM) == ["Tom"]


@world
async def test_courses_and_assignments(w):
    titles = "select title from assignments order by 1"
    assert [r["title"] for r in await w.rows(ADA, titles)] == ["Lab 1"]  # not the hidden one
    assert len(await w.rows(TESS, titles)) == 2
    assert await w.rows(EVE, titles) == await w.rows(TOM, titles) == []
    await w.refused(EVE, "select join_course('00000000')", code="no_such_course")
    await w.refused(TOM, "insert into assignments (course_id, title) values ($1, 'x')", w.course)
    await w.ask(TOM, "update assignments set title = 'x' where id = $1", w.lab)
    await w.ask(ADA, "update assignments set title = 'x' where id = $1", w.lab)
    assert await w.db.fetchval("select title from assignments where id = $1", w.lab) == "Lab 1"
    # A course that is over takes no more work.
    await w.ask(TESS, "update courses set archived = true where id = $1", w.course)
    await w.refused(ADA, "select submit_work($1, 'x')", w.lab, code="not_open")


@world
async def test_a_draft_is_private_and_a_submission_goes_to_the_instructor(w):
    save = "insert into drafts (assignment_id, code) values ($1, $2)"
    await w.ask(ADA, save, w.lab, "draft")
    await w.refused(ADA, save, w.hidden, "draft")
    await w.refused(EVE, save, w.lab, "draft")
    await w.ask(ADA, "select submit_work($1, 'one')", w.lab)
    await w.ask(ADA, "select submit_work($1, 'two')", w.lab)
    for person, drafts, submissions in [(ADA, 1, ["two"]), (BOB, 0, []), (TOM, 0, []),
                                        (TESS, 0, ["two"])]:  # fmt: skip
        assert len(await w.rows(person, "select * from drafts")) == drafts
        got = await w.rows(person, "select code from submissions")
        assert [r["code"] for r in got] == submissions
    await w.refused(ADA, "update submissions set submitted_at = '2020-01-01'")
    with pytest.raises(asyncpg.ForeignKeyViolationError):
        await w.ask(TESS, "delete from assignments where id = $1", w.lab)


@world
async def test_nothing_is_recorded_without_consent(w):
    await w.refused(EVE, "select start_session($1)", w.lab, code="not_open")
    await w.ask(ADA, "select withdraw_consent()")
    await w.refused(ADA, "select start_session($1)", w.lab, code="no_consent")
    await w.refused(ADA, "select give_consent('old')", code="old_consent_text")
    await w.refused(ADA, "insert into sessions (assignment_id) values ($1)", w.lab)


@world
async def test_events_are_stored_once_and_without_holes(w):
    session = await w.recording(ADA, 3)

    async def store(first, n, person=ADA):
        sql = "select store_events($1, $2, 'main.py', $3)"
        return json.loads(await w.ask(person, sql, session, first, events(n)))

    assert await store(2, 4) == {"ok": True, "stored": 2, "last_id": 5}  # 2 and 3 again
    assert await store(1, 5) == {"ok": True, "stored": 0, "last_id": 5}
    assert await store(7, 1) == {"ok": False, "error": "gap", "expected": 6}
    batches = await w.db.fetch("select * from event_batches order by first_id")
    assert [(b["first_id"], b["last_id"]) for b in batches] == [(1, 3), (4, 5)]
    assert [e["t"] for e in json.loads(batches[1]["events"])] == [1002, 1003]
    for bad in (
        '{"a": 1}',
        "[]",
        "[1]",
        '[{"kind": "key"}]',
        '[{"t": 1}]',
        '[{"t": 1, "kind": 1}]',
    ):
        await w.refused(ADA, "select store_events($1, 6, 'main.py', $2)", session, bad,
                        code="invalid")  # fmt: skip
    await w.refused(
        BOB, "select store_events($1, 6, 'main.py', '[]')", session, code="unauthorized"
    )
    await w.ask(ADA, "select end_session($1)", session)
    await w.refused(ADA, "select store_events($1, 6, 'main.py', $2)", session, events(1),
                    code="session_ended")  # fmt: skip


@world
async def test_the_instructor_sees_results_and_not_the_recording(w):
    session = await w.recording(ADA)
    d = await w.found(ADA, session)
    assert await w.hint(ADA, session, d)
    count = "select count(*) from {}"
    for person, recording, results in [(ADA, 1, 1), (TESS, 0, 1), (BOB, 0, 0), (TOM, 0, 0)]:
        assert await w.ask(person, count.format("event_batches")) == recording
        for table in ("sessions", "hints", "detections"):
            sql = f"select count(id) from {table}"
            assert await w.ask(person, sql) == results, (PEOPLE[person], table)
    await w.refused(TESS, "select prompt from detections")
    await w.refused(ADA, "select prompt from detections")
    await w.refused(ADA, "update detections set flagged = false")
    await w.refused(ADA, "select gateway_answer($1, null, '{}', '', 1)", d)


@world
async def test_the_gateway_asks_once_and_forgets_the_code(w):
    session = await w.recording(ADA)
    ask = "select gateway_open($1, $2, $3)"
    one = json.dumps([candidate()])
    first = await w.server(ask, ADA, session, one)
    assert [x["detector"] for x in first["waiting"]] == ["aliasing"]
    assert first["model"]["kind"] == "rules" and "secret_id" not in first["model"]
    assert (await w.server(ask, ADA, session, one))["waiting"] == []  # it is being answered
    with pytest.raises(asyncpg.RaiseError, match="unauthorized"):
        await w.server(ask, BOB, session, one)
    d, rules = first["waiting"][0]["id"], uuid.UUID(first["model"]["id"])
    answer = "select gateway_answer($1, $2, $3, null, 1)"
    for bad in ({}, {"x": 1}, {"NONE": 0.5}, {"NONE": 2}, {"NONE": "1"}, [1]):
        with pytest.raises(asyncpg.RaiseError, match="invalid"):
            await w.server(answer, d, rules, json.dumps(bad))
    await w.server(answer, d, rules, '{"aliasing": 0.8, "NONE": 0.2}')
    await w.server(answer, d, rules, '{"NONE": 1}')  # too late
    (got,) = await w.server("select gateway_detections($1)", session)
    assert (got["label"], got["confidence"], got["flagged"]) == ("aliasing", 0.8, True)
    assert "prompt" not in got
    assert await w.db.fetchval("select prompt from detections") is None


@world
async def test_the_indentation_rule_answers_without_a_model(w):
    session = await w.recording(ADA)
    probs = {"indentation_scope": 0.6, "NONE": 0.4}
    both = [candidate("indentation_scope", probs=probs), candidate("aliasing", probs={"NONE": 1})]
    opened = await w.server("select gateway_open($1, $2, $3)", ADA, session, json.dumps(both))
    assert [x["detector"] for x in opened["waiting"]] == ["aliasing"]  # not the page's to answer
    found = await w.server("select gateway_detections($1)", session)
    assert [(d["model"], d["flagged"]) for d in found] == [
        ("indentation-rule", True),
        (None, False),
    ]


@world
async def test_the_ladder_goes_on_in_the_next_session_and_starts_again_when_resolved(w):
    one, two = await w.recording(ADA), await w.recording(ADA)
    a, b = await w.found(ADA, one), await w.found(ADA, two)
    assert await w.hint(ADA, one, a) and await w.hint(ADA, two, b)
    levels = "select level from hints order by id"
    assert [r["level"] for r in await w.db.fetch(levels)] == [1, 2]
    await w.refused(ADA, "select give_hint($1, $2, 1, 2, '{}', false)", one, b, code="invalid")
    await w.refused(BOB, "select give_hint($1, $2, 1, 2, '{}', false)", one, a, code="unauthorized")
    await w.ask(BOB, "select resolve_hints('{aliasing}')")
    assert len(await w.rows(ADA, "select * from open_hints()")) == 2
    await w.ask(ADA, "select resolve_hints('{aliasing}')")
    assert await w.hint(ADA, two, b)
    assert [r["level"] for r in await w.db.fetch(levels)] == [1, 2, 1]
    none = await w.found(ADA, two, "int_division", flagged=False)
    await w.refused(ADA, "select give_hint($1, $2, 1, 2, '{}', false)", two, none, code="invalid")


@world
async def test_withdrawing_deletes_the_recording_and_keeps_the_work(w):
    session = await w.recording(ADA)
    await w.hint(ADA, session, await w.found(ADA, session))
    await w.ask(ADA, "select submit_work($1, 'x')", w.lab)
    assert await w.ask(ADA, "select withdraw_consent()") == 1
    for table, left in [("sessions", 0), ("event_batches", 0), ("detections", 0), ("hints", 0),
                        ("submissions", 1), ("consents", 2)]:  # fmt: skip
        assert await w.db.fetchval(f"select count(*) from {table}") == left, table
    assert await w.db.fetchval("select withdrawn_at from consents where student_id = $1", ADA)


@world
async def test_the_dashboard_counts_students(w):
    for _ in range(2):
        s = await w.recording(ADA)
        d = await w.found(ADA, s)
        await w.hint(ADA, s, d)
    s = await w.recording(BOB)
    await w.hint(BOB, s, await w.found(BOB, s, "int_division"))
    await w.hint(BOB, s, await w.found(BOB, s, "global_local"))
    await w.found(BOB, s, "aliasing", flagged=False)
    d = json.loads(await w.ask(TESS, "select course_dashboard($1)", w.course))
    assert (d["enrolled"], d["students"], d["submissions"]) == (2, 2, 0)
    assert [(a["title"], a["students"]) for a in d["assignments"]] == [("Lab 1", 2)]
    cells = {(c["assignment"], c["label"]): c["students"] for c in d["cells"]}
    assert cells[None, "aliasing"] == cells[str(w.lab), "aliasing"] == 1
    assert [r["participant"] for r in d["at_risk"]] == ["Bob"]  # two open; Ada has one at level 2
    assert d["models"] == ["Rule checks"]
    students = await w.rows(TESS, "select * from course_students($1)", w.course)
    assert [(x["full_name"], x["open"], x["at_risk"]) for x in students] == [
        ("Ada", 1, False), ("Bob", 2, True)]  # fmt: skip
    for person in (ADA, TOM, ROOT_):
        await w.refused(person, "select course_dashboard($1)", w.course, code="unauthorized")
        await w.refused(person, "select * from course_students($1)", w.course, code="unauthorized")
    progress = "select label, level, detections, sessions from student_progress($1)"
    mine = [{"label": "aliasing", "level": 2, "detections": 2, "sessions": 2}]
    assert await w.rows(ADA, progress, ADA) == await w.rows(TESS, progress, ADA) == mine
    assert await w.rows(BOB, progress, ADA) == await w.rows(TOM, progress, ADA) == []


@world
async def test_a_model_that_collects_its_questions(w):
    save = "select admin_save_model(null, $1, $2, $3, $4, 0.75, $5)"
    args = ("Colab", "queue", "", "", None)
    await w.refused(TESS, save, *args, code="unauthorized")
    model = await w.ask(ROOT_, save, *args)
    key = await w.ask(ROOT_, "select admin_create_key($1, 'notebook')", model)
    digest = hashlib.sha256(key.encode()).hexdigest()
    stored = await w.db.fetchrow("select * from model_keys")
    assert stored["key_hash"] == digest and key not in str(dict(stored))
    session = await w.recording(ADA)
    claim, answer = "select queue_claim($1, 8)", "select queue_answer($1, $2, $3, $4, 9)"
    assert await w.server(claim, digest) == []  # not the active model
    await w.ask(ROOT_, "select admin_activate_model($1)", model)
    open_ = "select gateway_open($1, $2, $3)"
    opened = await w.server(open_, ADA, session, json.dumps([candidate()]))
    assert opened["waiting"] == []
    (job,) = await w.server(claim, digest)
    assert job["messages"][0]["content"] == "SECRET CODE" and await w.server(claim, digest) == []
    probs = '{"aliasing": 0.7, "NONE": 0.3}'
    result = await w.server(answer, digest, job["id"], probs, "Why?")
    assert result == {"stored": True, "label": "aliasing", "confidence": 0.7, "flagged": False}
    assert (await w.server(answer, digest, job["id"], probs, None))["stored"] is False
    with pytest.raises(asyncpg.RaiseError, match="unauthorized"):
        await w.server(claim, "0" * 64)
    await w.ask(ROOT_, "select admin_revoke_key($1)", stored["id"])
    with pytest.raises(asyncpg.RaiseError, match="unauthorized"):
        await w.server(claim, digest)


@world
async def test_a_models_secret_stays_on_the_server(w):
    save = "select admin_save_model($1, 'GPU', 'vllm', $2, 'qwen', 0.75, $3)"
    for url in ("http://example.com/v1", "https:/x", "ftp://x", "http://localhost.evil.com/v1"):
        with pytest.raises(asyncpg.CheckViolationError):
            await w.ask(ROOT_, save, None, url, "k")
    model = await w.ask(ROOT_, save, None, "https://a.example/v1", "KEY1")
    shown = await w.ask(ROOT_, "select admin_models()")
    assert "KEY1" not in shown and '"has_secret": true' in shown
    get = "select gateway_model($1, $2)"
    assert (await w.server(get, ROOT_, model))["secret"] == "KEY1"
    assert await w.server(get, TESS, model) is None
    await w.ask(ROOT_, save, model, "https://a.example/v1", None)
    assert (await w.server(get, ROOT_, model))["secret"] == "KEY1"
    await w.ask(ROOT_, save, model, "https://b.example/v1", None)
    assert (await w.server(get, ROOT_, model))["secret"] is None
    assert await w.db.fetchval("select count(*) from vault.secrets") == 0
