"""The analysis as the hosted platform runs it in the browser (frontend/platform/python)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
PYTHON = ROOT / "frontend" / "platform" / "python"
sys.path.insert(0, str(PYTHON))

from page import Page  # noqa: E402

T0 = 1_000_000
BAD = "xs = [1, 2, 3]\nprint(xs[len(xs) / 2])\n"


def typed(text, t=T0, gap=100):
    return [
        {"id": i + 1, "t": t + i * gap, "file": "main.py", "kind": "edit", "offset": i,
         "insert": ch, "delete": "", "pasted": False}
        for i, ch in enumerate(text)
    ]  # fmt: skip


def answered(c, flagged=True, question=None):
    return c | {"id": 7, "status": "answered", "label": c["detector"], "flagged": flagged,
                "question": question}  # fmt: skip


@pytest.fixture
def page():
    p = Page()
    events = typed(BAD)
    p.feed(json.dumps(events))
    return p, events[-1]["t"]


def ready(p, now, detections=()):
    return json.loads(p.look(now, json.dumps(list(detections))))


def test_it_needs_nothing_that_the_browser_does_not_have():
    code = (
        "import sys\n"
        "for name in ('pandas', 'numpy', 'sqlalchemy', 'pydantic', 'redis', 'fastapi'):\n"
        "    sys.modules[name] = None\n"
        f"sys.path[:0] = [{str(PYTHON)!r}, {str(ROOT)!r}]\n"
        "import page\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


def test_a_lasting_pattern_is_asked_about_once_after_30_seconds(page):
    p, end = page
    early = ready(p, end)
    assert early["ready"] == [] and early["next_ms"] > end
    (c,) = ready(p, early["next_ms"])["ready"]
    assert (c["detector"], c["line"], c["present"], c["probs"]) == ("int_division", 2, True, None)
    assert [m["role"] for m in c["prompt"]["classify"]] == ["system", "user"]
    assert "len(xs) / 2" in c["prompt"]["question"][1]["content"]
    waiting = c | {"id": 7, "status": "waiting"}
    assert ready(p, early["next_ms"], [waiting])["ready"] == []


def test_the_hint_follows_the_answer(page):
    p, end = page
    now = end + 40_000
    (c,) = ready(p, now)["ready"]

    def help_(detection, given=()):
        return json.loads(p.help(now, json.dumps([detection]), json.dumps(list(given))))["hint"]

    assert help_(c | {"id": 7, "status": "waiting"}) is None
    assert help_(answered(c, flagged=False)) is None
    first = help_(answered(c))
    assert (first["detection"], first["level"], first["by_model"]) == (7, 1, False)
    earlier = {"label": "int_division", "level": 3, "at_ms": None}  # in another session
    assert help_(answered(c), [earlier])["level"] == 4
    assert help_(answered(c), [earlier | {"at_ms": now}]) is None  # too soon


def test_the_models_question_is_used_only_if_it_gives_nothing_away(page):
    p, end = page
    now = end + 40_000
    (c,) = ready(p, now)["ready"]
    good = "What type of number does `len(xs) / 2` give you here?"
    for question, by_model in [(good, True), ("Why not use // here instead of that?", False)]:
        d = json.dumps([answered(c, question=question)])
        hint = json.loads(p.help(now, d, "[]"))["hint"]
        assert hint["by_model"] is by_model and (hint["content"]["text"] == good) is by_model


@pytest.mark.parametrize(
    ("source", "code", "error", "shown"),
    [
        ("print('hi')", 0, "", ""),
        ("import sys\nsys.exit(3)", 3, "", ""),
        ("raise SystemExit('bye')", 1, "", "bye"),
        ("def f():\n    return 1 / 0\nf()", 1, "ZeroDivisionError", 'File "main.py", line 3'),
        ("x = (", 1, "SyntaxError", 'File "main.py", line 1'),
    ],
)
def test_a_program_ends_as_with_python(tmp_path, source, code, error, shown):
    (tmp_path / "main.py").write_text(source)
    call = f"import sys; sys.path.insert(0, {str(PYTHON)!r}); from run import run"
    r = subprocess.run(
        [sys.executable, "-c", f"{call}; print(run('main.py'))"],
        cwd=tmp_path, capture_output=True, text=True, check=True,
    )  # fmt: skip
    assert r.stdout.endswith(f"{(code, error)}\n")
    assert shown in r.stderr and "run.py" not in r.stderr
