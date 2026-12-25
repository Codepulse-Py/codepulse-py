"""Event ingestion against a real PostgreSQL and a real Socket.IO server (#20).

The database tests need TEST_DATABASE_URL (CI sets it); its tables are dropped and recreated.
"""

import asyncio
import os
import socket
import threading
import time
import uuid
from uuid import UUID

import httpx2 as httpx
import pytest
import socketio
import uvicorn
from pydantic import ValidationError
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import select

from backend.app import ingest, sandbox, sockets
from backend.app.convert import to_replay_events
from backend.app.dashboard import is_at_risk
from backend.app.db import Base, Database, Detection, Hint, StoredEvent
from backend.app.main import app
from backend.app.schemas import BATCH, MAX_BATCH
from detectors import analyse
from features.states import label
from replay.progsnap import replay_session

URL = os.getenv("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL is not set")
CONSENT = {"accepted": True, "version": "2026-12d"}
NEW = {"participant": "P01", "assignment": "Lab1", "consent": CONSENT}


def edit(i, offset, insert="", delete="", t=None):
    return {"id": i, "t": t if t is not None else 1000 + i * 150, "file": "main.py",
            "kind": "edit", "offset": offset, "insert": insert, "delete": delete}  # fmt: skip


def typed(text, first=1):
    return [edit(first + k, k, ch) for k, ch in enumerate(text)]


# ---------------------------------------------------------------- schema (no database)


@pytest.mark.parametrize(
    "bad",
    [
        {"offset": -1},
        {"insert": ""},  # changes nothing
        {"insert": "a\x00b"},
        {"insert": "\ud800"},
        {"insert": "x" * 100_001},
        {"t": "1000"},
        {"id": 0},
        {"file": ""},
        {"kind": "mouse"},
        {"screen": "x"},
    ],
)
def test_bad_events_are_rejected(bad):
    with pytest.raises(ValidationError):
        BATCH.validate_python({"events": [edit(1, 0, "x") | bad]})


@pytest.mark.parametrize("ids", [[], [1, 3], [2, 1], [1, 1], list(range(1, MAX_BATCH + 2))])
def test_bad_batches_are_rejected(ids):
    with pytest.raises(ValidationError):
        BATCH.validate_python({"events": [edit(i, 0, "x") for i in ids]})


def test_every_event_kind_is_accepted():
    base = {"t": 1, "file": "main.py"}
    events = [
        edit(1, 0, "x"),
        base | {"id": 2, "kind": "key", "key": "Backspace"},
        base | {"id": 3, "kind": "cursor", "offset": 0},
        base | {"id": 4, "kind": "run_start"},
        base | {"id": 5, "kind": "run_end", "exit_code": 1, "error_type": "TypeError"},
    ]
    assert len(BATCH.validate_python({"events": events}).events) == 5


def test_clock_stepping_back_keeps_the_event_order():
    rows = [
        StoredEvent(event_id=i, t_ms=t, file="main.py", kind="edit",
                    data={"offset": i - 1, "insert": ch, "delete": ""})
        for i, t, ch in [(1, 5000, "a"), (2, 1000, "b"), (3, 6000, "c")]
    ]  # fmt: skip
    events = to_replay_events(rows)
    assert [e.timestamp for e in events] == [5000, 5000, 6000]
    assert replay_session("P", "A", events).files["main.py"].text == "abc"


# ---------------------------------------------------------------- live server


@pytest.fixture(scope="module")
def server():
    async def reset():
        db = Database(URL)
        async with db.engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await db.close()

    asyncio.run(reset())
    before = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = URL
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    config = uvicorn.Config(
        app, host="127.0.0.1", port=port, log_level="warning", timeout_graceful_shutdown=1
    )
    srv = uvicorn.Server(config)
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not srv.started and thread.is_alive() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert srv.started
    yield f"http://127.0.0.1:{port}"
    srv.should_exit = True
    thread.join(10)
    assert not thread.is_alive(), "the server did not shut down"
    if before is None:
        del os.environ["DATABASE_URL"]
    else:
        os.environ["DATABASE_URL"] = before


def start(server, **changes):
    r = httpx.post(f"{server}/api/sessions", json=NEW | changes)
    assert r.status_code == 201, r.text
    return r.json()


def post(server, s, action, token=None):
    return httpx.post(
        f"{server}/api/sessions/{s['session_id']}/{action}",
        headers={"Authorization": f"Bearer {token or s['token']}"},
    )


class Client:
    """A Socket.IO client that remembers where the server said to resume."""

    def __init__(self, server, s, transports=("websocket",), **auth):
        self.server, self.transports = server, list(transports)
        self.auth = {"session_id": s["session_id"], "token": s["token"]} | auth
        self.sio = socketio.AsyncClient(reconnection=False)
        self.ready = asyncio.Event()
        self.last_id = None

        @self.sio.on("ready")
        def on_ready(data):
            self.last_id = data["last_id"]
            self.ready.set()

    async def __aenter__(self):
        await self.sio.connect(self.server, auth=self.auth, transports=self.transports)
        await asyncio.wait_for(self.ready.wait(), 5)
        return self

    async def __aexit__(self, *exc):
        if self.transports == ["polling"]:
            # A normal disconnect waits about 30 s for the pending long poll to time out.
            await self.sio.eio.disconnect(abort=True)
        else:
            await self.sio.disconnect()

    async def send(self, events):
        return await self.sio.call("events", {"events": events}, timeout=5)


def stored(s):
    async def load():
        db = Database(URL)
        try:
            return await ingest.load_events(db, UUID(s["session_id"]))
        finally:
            await db.close()

    return asyncio.run(load())


@needs_db
@pytest.mark.parametrize(
    "bad",
    [
        {"consent": None},
        {"consent": {"accepted": False, "version": "2026-12d"}},
        {"consent": {"accepted": True, "version": "old"}},
        {"participant": "student@example.com"},
        {"participant": "First Last"},
    ],
)
def test_no_session_without_consent_or_with_identifying_names(server, bad):
    assert httpx.post(f"{server}/api/sessions", json=NEW | bad).status_code == 422


@needs_db
@pytest.mark.parametrize("transport", ["websocket", "polling"])
def test_live_events_drive_the_offline_algorithms(server, transport):
    s = start(server)
    code = "xs = [1, 2, 3]\nprint(xs[len(xs) / 2])\n"
    events = typed(code)
    n = len(events)
    events += [
        {"id": n + 1, "t": 20_000, "file": "main.py", "kind": "run_start"},
        {"id": n + 2, "t": 20_500, "file": "main.py", "kind": "run_end", "exit_code": 1,
         "error_type": "TypeError"},
    ]  # fmt: skip

    async def go():
        async with Client(server, s, transports=[transport]) as c:
            assert c.last_id == 0
            for i in range(0, len(events), 7):
                assert (await c.send(events[i : i + 7]))["ok"]

    asyncio.run(go())
    rows = stored(s)
    assert rows[-1].data == {"exit_code": 1, "error_type": "TypeError"}
    replayed = to_replay_events(rows)
    result = replay_session("P01", "Lab1", replayed)
    assert result.consistent
    assert result.files["main.py"].text == code
    assert [x.kind for x in result.snapshots] == ["run", "final"]
    assert [f.detector for f in analyse(code).findings] == ["int_division"]
    assert {i.state for i in label(replayed, {20_000: 20_500})} >= {"TYPING", "DEEP_THINKING"}


@needs_db
def test_resending_stores_nothing_twice_and_gaps_are_refused(server):
    s = start(server)
    events = typed("abcdef")

    async def go():
        async with Client(server, s) as c:
            assert await c.send(events[:3]) == {"ok": True, "stored": 3, "last_id": 3}
            assert await c.send(events[:3]) == {"ok": True, "stored": 0, "last_id": 3}
            assert await c.send(events[4:]) == {"ok": False, "error": "gap", "expected": 4}
        async with Client(server, s) as c:  # reconnect, then resend with an overlap
            assert c.last_id == 3
            assert await c.send(events[1:]) == {"ok": True, "stored": 3, "last_id": 6}

    asyncio.run(go())
    assert [r.event_id for r in stored(s)] == [1, 2, 3, 4, 5, 6]


@needs_db
def test_batches_sent_without_waiting_stay_in_order(server):
    s = start(server)
    events = typed("x" * 60)

    async def go():
        async with Client(server, s) as c:
            acks = await asyncio.gather(*(c.send(events[i : i + 2]) for i in range(0, 60, 2)))
        assert all(a["ok"] for a in acks)

    asyncio.run(go())
    assert len(stored(s)) == 60


@needs_db
def test_two_connections_cannot_duplicate_events(server):
    s = start(server)
    events = typed("y" * 40)

    async def go():
        async with Client(server, s) as a, Client(server, s) as b:
            acks = await asyncio.gather(*(c.send(events) for c in (a, b)))
        assert sorted(x["stored"] for x in acks) == [0, 40]

    asyncio.run(go())
    assert len(stored(s)) == 40


@needs_db
def test_invalid_batch_is_refused_whole_without_echoing_code(server):
    s = start(server)

    async def go():
        async with Client(server, s) as c:
            ack = await c.send([edit(1, 0, "secret_name"), edit(2, -5, "secret_name")])
            assert ack["ok"] is False and ack["error"] == "invalid"
            assert "offset" in ack["problems"][0]["at"]
            assert "secret_name" not in str(ack)
            assert (await c.sio.call("events", "junk", timeout=5))["error"] == "invalid"
            assert (await c.sio.call("events", timeout=5))["error"] == "invalid"

    asyncio.run(go())
    assert stored(s) == []


@needs_db
@pytest.mark.parametrize("auth", [{"token": "wrong"}, {"token": None}, {"session_id": "junk"}])
def test_socket_needs_the_sessions_own_token(server, auth):
    async def go():
        with pytest.raises(socketio.exceptions.ConnectionError):
            async with Client(server, start(server), **auth):
                pass

    asyncio.run(go())


@needs_db
def test_rest_actions_need_the_sessions_own_token(server):
    a, b = start(server), start(server)
    assert post(server, a, "withdraw", token=b["token"]).status_code == 401
    assert httpx.post(f"{server}/api/sessions/{a['session_id']}/end").status_code == 401
    assert post(server, a, "end").status_code == 200


@needs_db
@pytest.mark.parametrize(
    ("action", "error", "left"), [("end", "session_ended", 3), ("withdraw", "consent_withdrawn", 0)]
)
def test_ended_and_withdrawn_sessions_accept_nothing(server, action, error, left):
    s = start(server)
    other = start(server)

    async def go():
        async with Client(server, other) as c:
            await c.send(typed("zz"))
        async with Client(server, s) as c:
            await c.send(typed("abc"))
            r = await asyncio.to_thread(post, server, s, action)
            assert r.status_code == 200
            assert await c.send([edit(4, 3, "d")]) == {"ok": False, "error": error}
        with pytest.raises(socketio.exceptions.ConnectionError):
            async with Client(server, s):
                pass

    asyncio.run(go())
    assert len(stored(s)) == left
    assert len(stored(other)) == 2  # another session is untouched
    assert post(server, s, action).status_code == 200  # repeating it is harmless


# ---------------------------------------------------------------- runs (#22), sandbox faked

RUN = {"id": 1, "entry": "main.py", "files": {"main.py": "print(1)"}}


@needs_db
def test_one_program_at_a_time_and_keystrokes_go_on(server, monkeypatch):
    release = threading.Event()

    async def fake(request):
        await asyncio.to_thread(release.wait, 5)
        return {"status": "ok", "exit_code": 0}

    monkeypatch.setattr(sandbox, "run", fake)
    s = start(server)

    async def go():
        async with Client(server, s) as c:
            ends = asyncio.Queue()
            c.sio.on("run_end", ends.put_nowait)
            assert await c.sio.call("run", RUN, timeout=5) == {"ok": True}
            again = await c.sio.call("run", RUN | {"id": 2}, timeout=5)
            assert again == {"ok": False, "error": "already_running"}
            assert (await c.send(typed("abc")))["ok"]
            assert ends.empty()
            release.set()
            end = await asyncio.wait_for(ends.get(), 5)
            assert end == {"id": 1, "ok": True, "status": "ok", "exit_code": 0}
            assert await c.sio.call("run", RUN | {"id": 3}, timeout=5) == {"ok": True}
            assert (await asyncio.wait_for(ends.get(), 5))["id"] == 3

    asyncio.run(go())


@needs_db
@pytest.mark.parametrize("path", [None, "/nonexistent/sandbox.sock"])
def test_an_unreachable_sandbox_is_reported(server, monkeypatch, path):
    if path:
        monkeypatch.setenv("SANDBOX_SOCKET", path)
    else:
        monkeypatch.delenv("SANDBOX_SOCKET", raising=False)
    s = start(server)

    async def go():
        async with Client(server, s) as c:
            ends = asyncio.Queue()
            c.sio.on("run_end", ends.put_nowait)
            for _ in range(2):  # the first failure does not block the second run
                assert await c.sio.call("run", RUN, timeout=5) == {"ok": True}
                end = await asyncio.wait_for(ends.get(), 5)
                assert end == {"id": 1, "ok": False, "error": "sandbox_unavailable"}

    asyncio.run(go())


@needs_db
def test_runs_need_a_valid_request_and_an_open_session(server):
    s = start(server)

    async def go():
        async with Client(server, s) as c:
            ack = await c.sio.call("run", RUN | {"entry": "../secret.py"}, timeout=5)
            assert ack["error"] == "invalid" and "secret" not in str(ack)
            assert (await asyncio.to_thread(post, server, s, "withdraw")).status_code == 200
            ack = await c.sio.call("run", RUN, timeout=5)
            assert ack == {"ok": False, "error": "consent_withdrawn"}

    asyncio.run(go())


@needs_db
def test_only_activity_asks_for_an_analysis(server, monkeypatch):
    asked = []

    class Queue:
        async def active(self, session_id):
            asked.append(str(session_id))

    monkeypatch.setattr(app.state, "schedule", Queue())
    s = start(server)
    move = {"id": 1, "t": 1000, "file": "main.py", "kind": "cursor", "offset": 0}

    async def go():
        async with Client(server, s) as c:
            assert (await c.send([move]))["ok"]
            assert asked == []
            assert (await c.send(typed("x = 1", first=2)))["ok"]
            assert (await c.send(typed("x = 1", first=2)))["stored"] == 0  # a resend
            await asyncio.sleep(0.1)

    asyncio.run(go())
    assert asked == [s["session_id"]]


@needs_db
@pytest.mark.parametrize("hangs", [True, False])
def test_keystrokes_do_not_wait_for_redis(server, monkeypatch, hangs):
    class Broken:
        async def active(self, session_id):
            if hangs:
                await asyncio.sleep(3)
            raise RedisConnectionError("down")

    monkeypatch.setattr(app.state, "schedule", Broken())
    s = start(server)

    async def go():
        async with Client(server, s) as c:
            began = time.perf_counter()
            assert (await c.send(typed("x = 1")))["last_id"] == 5
            assert time.perf_counter() - began < 1

    asyncio.run(go())


@needs_db
def test_an_analysis_is_asked_for_after_redis_is_back_without_more_typing(server, monkeypatch):
    calls = []

    class Recovering:
        async def active(self, session_id):
            calls.append(session_id)
            if len(calls) < 3:
                raise RedisConnectionError("down")

    monkeypatch.setattr(app.state, "schedule", Recovering())
    monkeypatch.setattr(sockets, "ASK_AGAIN_S", 0.05)
    s = start(server)

    async def go():
        async with Client(server, s) as c:
            assert (await c.send(typed("x")))["ok"]
            await asyncio.sleep(0.5)

    asyncio.run(go())
    assert len(calls) == 3


# ---------------------------------------------------------------- hints (#24)


async def give(session_id, **changes):
    """What the worker does: a detection and a hint about it."""
    db = Database(URL)
    sid = uuid.UUID(session_id)
    async with db.session.begin() as s:
        d = Detection(session_id=sid, start_ms=changes.get("level", 1), file="main.py",
                      detector="aliasing", rule="", line=2, present=True, label="aliasing",
                      confidence=0.9, probs={}, threshold=0.75, flagged=True, model="m",
                      analysis_ms=1, llm_ms=1)  # fmt: skip
        s.add(d)
        await s.flush()
        content = {"title": "T", "text": "Why `b`?", "diagram": "", "code": []}
        s.add(Hint(session_id=sid, detection_id=d.id, label="aliasing", at_ms=1, line=2,
                   content=content, written_by="template", **{"level": 1} | changes))  # fmt: skip
    await db.close()


async def delivered(session_id):
    db = Database(URL)
    async with db.session() as s:
        rows = list(await s.scalars(select(Hint).where(Hint.session_id == uuid.UUID(session_id))))
    await db.close()
    return [h.delivered_at is not None for h in rows]


@needs_db
def test_hints_reach_only_their_student_and_again_after_a_reload(server):
    mine, other = start(server), start(server)

    async def go():
        got = []

        def listen(c, name):
            @c.sio.on("hints")
            async def on_hints(hints):
                got.append((name, [(h["level"], h["text"], h["resolved"]) for h in hints]))
                assert "aliasing" not in str(hints)  # the page does not name the misconception

        first = Client(server, mine)
        listen(first, "mine")
        neighbour = Client(server, other)
        listen(neighbour, "other")
        async with first, neighbour:
            await asyncio.sleep(1.2)
            assert got == []
            await give(mine["session_id"])
            await asyncio.sleep(1.5)
            assert got == [("mine", [(1, "Why `b`?", False)])]
            assert await delivered(mine["session_id"]) == [True]
            await give(mine["session_id"], level=2)
            await asyncio.sleep(1.5)
            assert [level for level, *_ in got[-1][1]] == [1, 2] and len(got) == 2
        got.clear()
        again = Client(server, mine)
        listen(again, "again")
        async with again:
            await asyncio.sleep(1.5)
        assert [name for name, _ in got] == ["again"] and len(got[0][1]) == 2
        assert post(server, mine, "withdraw").status_code == 200
        assert await delivered(mine["session_id"]) == []

    asyncio.run(go())


@needs_db
def test_a_hint_the_page_did_not_confirm_is_sent_again(server, monkeypatch):
    monkeypatch.setattr("backend.app.hints.ACK_S", 0.2)
    s = start(server)

    async def go():
        tries = []
        c = Client(server, s)

        @c.sio.on("hints")
        async def on_hints(hints):
            tries.append(len(hints))
            if len(tries) == 1:
                await asyncio.sleep(0.6)  # too slow

        async with c:
            await give(s["session_id"])
            await asyncio.sleep(2.8)
        assert len(tries) == 2 and await delivered(s["session_id"]) == [True]

    asyncio.run(go())


# ---------------------------------------------------------------- instructor dashboard (#25)

CODE = "a-test-code-for-the-instructor"


def ask(server, authorization=f"Bearer {CODE}"):
    return httpx.get(f"{server}/api/dashboard", headers={"Authorization": authorization})


async def found(session, label, *levels, flagged=True, resolved=False, model="m"):
    """A detection in the session, and the help that was given for it."""
    db, sid = Database(URL), uuid.UUID(session["session_id"])
    async with db.session.begin() as s:
        d = Detection(session_id=sid, start_ms=1, file="main.py", detector=label, rule="", line=2,
                      present=True, label=label, confidence=0.9, probs={}, threshold=0.75,
                      flagged=flagged, model=model, analysis_ms=1, llm_ms=1)  # fmt: skip
        s.add(d)
        await s.flush()
        for level in levels:
            s.add(Hint(session_id=sid, detection_id=d.id, label=label, level=level, at_ms=1, line=2,
                       content={"text": "SECRET"}, written_by="template",
                       resolved_at=d.created_at if resolved else None))  # fmt: skip
    await db.close()


def test_who_counts_as_at_risk():
    assert [is_at_risk(x) for x in ([], [1], [2], [3], [1, 1])] == [False, False, False, True, True]


@needs_db
def test_the_dashboard_is_closed_without_the_access_code(server, monkeypatch):
    monkeypatch.delenv("INSTRUCTOR_TOKEN", raising=False)
    assert ask(server).status_code == 403
    monkeypatch.setenv("INSTRUCTOR_TOKEN", "short")
    assert ask(server, "Bearer short").status_code == 403
    monkeypatch.setenv("INSTRUCTOR_TOKEN", CODE)
    for wrong in ("", CODE, "Bearer", f"Bearer {CODE}x", f"Basic {CODE}"):
        assert ask(server, wrong).status_code == 401
    assert ask(server, f"Bearer {start(server)['token']}").status_code == 401  # a student's token
    r = ask(server)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"


@needs_db
def test_the_dashboard_counts_students_and_not_sessions(server, monkeypatch):
    monkeypatch.setenv("INSTRUCTOR_TOKEN", CODE)
    names = [f"d-{uuid.uuid4().hex[:8]}" for _ in range(4)]
    first, second = f"A{uuid.uuid4().hex[:8]}", f"B{uuid.uuid4().hex[:8]}"

    async def opened(who, assignment):
        s = start(server, participant=who, assignment=assignment)
        async with Client(server, s) as c:
            await c.send(typed("x"))
        return s

    async def go():
        before = ask(server).json()["students"]
        ada, again = await opened(names[0], first), await opened(names[0], first)
        await found(ada, "aliasing", 1, 2)
        await found(again, "aliasing", 3)  # the same ladder goes on in the next session
        bob = await opened(names[1], first)
        await found(bob, "aliasing", 1, 2, 3, 4, resolved=True)
        await found(bob, "int_division", flagged=False)
        cat = await opened(names[2], second)
        await found(cat, "int_division", 1)
        await found(cat, "global_local", 1, model="other")
        gone = await opened(names[3], second)
        await found(gone, "aliasing", 5)
        assert post(server, gone, "withdraw").status_code == 200
        start(server, participant="only-looked", assignment=second)
        return before

    before = asyncio.run(go())
    r = ask(server)
    d = r.json()
    assert d["students"] == before + 3
    mine = [a for a in d["assignments"] if a["name"] in (first, second)]
    assert mine == [{"name": first, "students": 2}, {"name": second, "students": 1}]
    cells = {(c["assignment"], c["label"]): c["students"] for c in d["cells"]}
    assert cells[first, "aliasing"] == 2 and (first, "int_division") not in cells
    assert cells[second, "int_division"] == cells[second, "global_local"] == 1
    assert (second, "aliasing") not in cells  # withdrawn
    assert cells[None, "aliasing"] >= 2
    risk = [s for s in d["at_risk"] if s["participant"] in names]
    assert [s["participant"] for s in risk] == [names[0], names[2]]  # the most help first
    assert [(o["label"], o["level"]) for o in risk[0]["open"]] == [("aliasing", 3)]
    assert len(risk[1]["open"]) == 2 and "other" in d["models"]
    assert "SECRET" not in r.text and "main.py" not in r.text
