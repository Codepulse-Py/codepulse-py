"""The code sandbox (#22).

Most tests run programs in the real stack. Start it with ``docker compose up -d --build --wait``
and set SANDBOX_LIVE=1 (CI does); without it those tests are skipped.
"""

import asyncio
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor

import pytest
from pydantic import ValidationError

from backend.app.schemas import RUN
from sandbox import result
from tests.test_ingest import Client, edit, start

live = pytest.mark.skipif(not os.getenv("SANDBOX_LIVE"), reason="SANDBOX_LIVE is not set")

# ---------------------------------------------------------------- request (no container)

GOOD = {"id": 1, "entry": "main.py", "files": {"main.py": "print(1)"}}


def test_a_program_with_modules_is_accepted():
    files = {"main.py": "", "modules/my mod.py": "", "data.txt": "x"}
    assert RUN.validate_python(GOOD | {"files": files}).stdin == ""


@pytest.mark.parametrize(
    "bad",
    [
        {"entry": "other.py"},
        {"files": {}},
        {"files": {"main.py": "", "../x.py": ""}},
        {"files": {"main.py": "", "/etc/x": ""}},
        {"files": {"main.py": "", "a/../../x": ""}},
        {"files": {"-c": ""}, "entry": "-c"},
        {"files": {"main.py": "", "a": "", "a/b.py": ""}},
        {"files": {"main.py": "x" * 100_000, "b.py": "x" * 100_000, "c.py": "x"}},
        {"stdin": "a\x00"},
        {"timeout": 999},
    ],
)
def test_bad_run_requests_are_rejected(bad):
    with pytest.raises(ValidationError):
        RUN.validate_python(GOOD | bad)


# ---------------------------------------------------------------- traceback parsing


@pytest.mark.parametrize(
    ("stderr", "expected"),
    [
        ("", ("", "", None)),
        ("just a message\n", ("", "", None)),
        (
            'Traceback (most recent call last):\n  File "main.py", line 4, in <module>\n    f()\n'
            '  File "util.py", line 9, in f\n    x\nmypkg.errors.Bad: first\nsecond: line\n',
            ("Bad", "first", 4),
        ),
        (
            "  File \"main.py\", line 2\n    if x\n        ^\nSyntaxError: expected ':'\n",
            ("SyntaxError", "expected ':'", 2),
        ),
        (
            'Traceback (most recent call last):\n  File "main.py", line 2, in <module>\n'
            "KeyError: 1\n\nDuring handling of the above exception, another exception occurred:\n\n"
            'Traceback (most recent call last):\n  File "main.py", line 5, in <module>\n'
            "ValueError\n",
            ("ValueError", "", 5),
        ),
    ],
)
def test_parse_error(stderr, expected):
    found = result.parse_error(stderr, "main.py")
    assert tuple(found[k] for k in ("error_type", "error_message", "error_line")) == expected


# ---------------------------------------------------------------- the real container


def execute(*command, stdin=b""):
    return subprocess.run(
        ["docker", "compose", "exec", "-T", "sandbox", *command],
        input=stdin, capture_output=True, timeout=60,
    )  # fmt: skip


def run(code, stdin="", **files):
    files = {name.replace("__", "/") + ".py": text for name, text in files.items()}
    request = {"entry": "main.py", "files": {"main.py": code} | files, "stdin": stdin}
    p = execute("python", "-m", "sandbox.client", stdin=json.dumps(request).encode())
    assert p.returncode == 0, p.stderr.decode()
    return json.loads(p.stdout)


TRY = """
def attempt(name, f):
    try:
        print(name, "ALLOWED", f())
    except BaseException as e:
        print(name, "refused", type(e).__name__)
"""
PROGRAMS = {
    "normal": dict(
        code="from pkg.util import twice\nname = input()\nopen('out.txt', 'w').write(name)\n"
        "print(twice(open('out.txt').read()), 'é😀')\n",
        stdin="ab\n",
        pkg__util="def twice(x):\n    return x * 2\n",
    ),
    "int_division": dict(code="xs = [1, 2, 3]\nprint('before')\nprint(xs[len(xs) / 2])\n"),
    "syntax": dict(code="x = 1\nif x\n    pass\n"),
    "no_input": dict(code="input('Name: ')"),
    "exit_code": dict(code="import sys\nsys.exit(3)"),
    "loop": dict(code="print('started')\nwhile True:\n    pass"),
    "sleep": dict(code="import time\ntime.sleep(60)"),
    "ignores_signals": dict(
        code="import signal, time\nfor s in range(1, 32):\n"
        "    try: signal.signal(s, signal.SIG_IGN)\n"
        "    except (OSError, ValueError): pass\ntime.sleep(60)"
    ),
    "flood": dict(code="while True:\n    print('x' * 100)"),
    "memory": dict(code="x = 'x' * 10**9"),
    "fork_bomb": dict(code="import os\nwhile True:\n    try: os.fork()\n    except OSError: pass"),
    "disk": dict(
        code="for i in range(100):\n    open(f'{i}', 'w').write('x' * 4_000_000)",
    ),
    "network": dict(
        code="import socket\nprint(sorted(n for _, n in socket.if_nameindex()))\n"
        + TRY
        + "attempt('ip', lambda: socket.create_connection(('1.1.1.1', 53), 3))\n"
        "attempt('dns', lambda: socket.gethostbyname('api'))\n"
    ),
    "escape": dict(
        code="import ctypes, os, signal\n"
        + TRY
        + """
me = os.getuid()
for path in ("/x", "/tmp/x", "/srv/sandbox/x.py", "/dev/shm/x", "/run/sandbox/x", "/var/tmp/x"):
    attempt("write " + path, lambda: open(path, "w"))
for n in range(8):
    if 20000 + n != me:
        attempt(f"list {n}", lambda: os.listdir(f"/work/{n}"))
def connect():
    import socket
    socket.socket(socket.AF_UNIX).connect("/run/sandbox/sandbox.sock")
attempt("socket", connect)
attempt("root", lambda: os.setuid(0))
attempt("other user", lambda: os.setuid(20000 + (me + 1) % 8))
for pid in filter(str.isdigit, os.listdir("/proc")):
    try:
        owner = os.stat(f"/proc/{pid}").st_uid
    except FileNotFoundError:
        continue  # it ended after the listing
    if owner == 0:
        attempt("kill", lambda: os.kill(int(pid), signal.SIGKILL))
        attempt("memory", lambda: open(f"/proc/{pid}/mem", "rb"))
        attempt("environ", lambda: open(f"/proc/{pid}/environ").read())
libc = ctypes.CDLL(None, use_errno=True)
def shmget():
    if libc.shmget(1234, 4096, 0o1600) < 0:
        raise OSError(ctypes.get_errno(), "shmget")
attempt("shared memory", shmget)
def unshare():
    if libc.unshare(0x10000000) < 0:
        raise OSError(ctypes.get_errno(), "unshare")
attempt("namespace", unshare)
status = dict(x.split(":", 1) for x in open("/proc/self/status"))
print("caps", status["CapEff"].strip(), status["CapPrm"].strip(), status["NoNewPrivs"].strip())
print("env", sorted(os.environ))
"""
    ),
    "leftovers": dict(
        code="""
import os, subprocess, sys
os.makedirs("a/b"); open("a/b/f", "w").write("secret"); os.symlink("/srv", "link")
os.chmod("a/b", 0); os.chmod("a", 0)
subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"], start_new_session=True)
if os.fork() == 0:
    os.setsid()
    while True: pass
os.chmod(".", 0)
print("done")
"""
    ),
}


@pytest.fixture(scope="module")
def results():
    """Every program at once: this also shows that they do not disturb each other."""
    with ThreadPoolExecutor(len(PROGRAMS)) as pool:
        jobs = {name: pool.submit(run, **p) for name, p in PROGRAMS.items()}
        return {name: job.result() for name, job in jobs.items()}


def outcome(r):
    return r["status"], r["exit_code"], r["error_type"], r["error_line"]


@live
def test_a_program_runs_with_its_modules_files_and_input(results):
    r = results["normal"]
    assert outcome(r) == ("ok", 0, "", None)
    assert r["stdout"] == "abab é😀\n"
    assert r["stderr"] == "" and not r["truncated"]


@live
@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("int_division", ("error", 1, "TypeError", 3)),
        ("syntax", ("error", 1, "SyntaxError", 2)),
        ("no_input", ("error", 1, "EOFError", 1)),
        ("exit_code", ("error", 3, "", None)),
        ("memory", ("error", 1, "MemoryError", 1)),
        ("disk", ("error", 1, "OSError", 2)),
    ],
)
def test_errors_are_reported(results, name, expected):
    assert outcome(results[name]) == expected


@live
def test_the_traceback_looks_as_it_does_on_the_students_computer(results):
    r = results["int_division"]
    assert r["stdout"] == "before\n"
    assert 'File "main.py", line 3' in r["stderr"] and "/work" not in r["stderr"]


@live
@pytest.mark.parametrize("name", ["loop", "sleep", "ignores_signals", "fork_bomb"])
def test_endless_programs_are_stopped(results, name):
    r = results[name]
    assert (r["status"], r["exit_code"]) == ("timeout", -9)
    assert 9_900 <= r["duration_ms"] < 13_000


@live
def test_output_before_a_timeout_is_kept_and_a_flood_is_cut(results):
    assert results["loop"]["stdout"] == "started\n"
    flood = results["flood"]
    assert flood["status"] == "output_limit" and flood["truncated"]
    assert len(flood["stdout"]) == 64 * 1024


@live
def test_there_is_no_network(results):
    lines = results["network"]["stdout"].splitlines()
    assert "eth0" not in lines[0] and "'lo'" in lines[0]
    assert [x.split()[1] for x in lines[1:]] == ["refused", "refused"]


@live
def test_nothing_outside_the_programs_folder_can_be_reached(results):
    r = results["escape"]
    assert r["status"] == "ok", r["stderr"]
    assert "ALLOWED" not in r["stdout"]
    assert r["stdout"].count("refused") >= 20
    assert "caps 0000000000000000 0000000000000000 1" in r["stdout"]
    assert "env ['HOME', 'LANG', 'PATH']" in r["stdout"]


CHECK = """
import os, time
from sandbox import FIRST_UID, SLOTS
from sandbox.cleanup import alive
deadline = time.monotonic() + 15
while any(alive(FIRST_UID + n) for n in range(SLOTS)) and time.monotonic() < deadline:
    time.sleep(0.1)
time.sleep(0.5)
print([n for n in range(SLOTS) if alive(FIRST_UID + n)])
"""


@live
def test_nothing_is_left_behind(results):
    assert results["leftovers"]["stdout"] == "done\n"
    assert execute("python", "-c", CHECK).stdout.strip() == b"[]"
    # Enough runs at once to reach every slot; each prints what it finds in its folder.
    code = "import os, time\nprint(os.getuid(), os.listdir())\ntime.sleep(1)"
    with ThreadPoolExecutor(8) as pool:
        seen = [r["stdout"].split(" ", 1) for r in pool.map(run, [code] * 8)]
    assert {found for _, found in seen} == {"['main.py']\n"}
    assert len({uid for uid, _ in seen}) == 8


@live
def test_the_server_survives_when_the_container_runs_out_of_memory(results):
    hog = (
        "import os, time\nfor _ in range(14):\n    if os.fork() == 0: break\n"
        "x = bytearray(200_000_000)\ntime.sleep(3)"
    )
    before = execute("cat", "/proc/7/stat").stdout.split()[21:22]
    assert run(hog)["status"] in {"ok", "killed", "error"}
    assert run("print('fine')")["stdout"] == "fine\n"
    assert execute("cat", "/proc/7/stat").stdout.split()[21:22] == before


@live
def test_a_run_through_the_api_does_not_hold_up_keystrokes():
    api = "http://localhost:8000"
    s = start(api)
    code = "import time\ntime.sleep(1.5)\nprint([1, 2][2 / 2])\n"

    async def go():
        async with Client(api, s) as c:
            done = asyncio.get_running_loop().create_future()
            c.sio.on("run_end", done.set_result)
            request = {"id": 1, "entry": "main.py", "files": {"main.py": code}}
            assert await c.sio.call("run", request, timeout=5) == {"ok": True}
            assert (await c.send([edit(1, 0, "x")]))["ok"]
            assert not done.done()  # stored while the program was still running
            return await asyncio.wait_for(done, 15)

    end = asyncio.run(go())
    assert end["ok"] and end["id"] == 1
    assert outcome(end) == ("error", 1, "TypeError", 3)
