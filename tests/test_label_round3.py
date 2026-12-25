"""Label round 3: moments found by behaviour, the sample, and the training files."""

import json
import random
from pathlib import Path

import pandas as pd
import pytest

from annotation.codebook import LABELS, NONE
from detectors import analyse
from mining.cues import Cue, merge, session_cues
from replay.engine import Edit
from replay.progsnap import Event
from scripts.build_fusion_v3 import round3_parts
from synthetic.scenarios import PROGRAMS
from synthetic.sessions import Student, outcome

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = pd.read_csv(ROOT / "data" / "labels" / "sample_round3.csv")


def session(*steps):
    """Steps are the whole file's new text, or None for a run. 5 s apart."""
    events, text = [], ""
    for n, step in enumerate(steps, start=1):
        t = n * 5_000
        if step is None:
            events.append(Event(n, t, "a.py", "run"))
        else:
            events.append(Event(n, t, "a.py", "edit", Edit(n, 0, step, text)))
            text = step
    return events


def found(events, message=""):
    errors = {e.timestamp: message for e in events if e.kind == "run"}
    return {(c.detector, c.rule) for c in session_cues(events, errors)}


def test_an_error_is_a_cue_only_when_the_code_explains_it():
    message = "TypeError: 'float' object cannot be interpreted as an integer on line 1"
    cue = ("int_division", "float_as_int")
    assert cue in found(session("for i in range(4 / 2):\n    pass\n", None), message)
    assert cue not in found(session("for i in range(4):\n    pass\n", None), message)
    assert cue not in found(session("for i in range(4 / 2:\n", None), message)  # does not parse
    code = session("for i in range(4 / 2):\n    pass\n", None)
    assert cue in found(code, message + " of a.py")
    assert cue not in found(code, message + " of other.py")


def test_unbound_error_needs_a_module_level_name():
    message = "UnboundLocalError: local variable 'c' referenced before assignment"
    body = "def f():\n    c += 1\n"
    assert ("global_local", "unbound_error") in found(session("c = 0\n" + body, None), message)
    assert ("global_local", "unbound_error") not in found(session(body, None), message)


def test_changed_operators_and_depths():
    assert ("int_division", "operator_changed") in found(session("x = 5 / 2\n", "x = 5 // 2\n"))
    assert not found(session("# 5 / 2\n", "# 5 // 2\n"))
    a = "for i in range(3):\n    x = i\n    print(x)\n"
    b = "for i in range(3):\n    x = i\nprint(x)\n"
    assert ("indentation_scope", "ran_at_depths") in found(session(a, None, b, None))
    assert ("indentation_scope", "ran_at_depths") not in found(session(a, b, None))


def test_cues_close_together_are_one_moment_and_an_error_leads():
    cues = [Cue(0, "a.py", "int_division", "operator_changed", 1),
            Cue(9_000, "a.py", "int_division", "float_as_int", 1),
            Cue(90_000, "a.py", "int_division", "operator_changed", 1)]  # fmt: skip
    assert [(c.rule, n) for c, n in merge(cues)] == [("float_as_int", 2), ("operator_changed", 1)]


def test_locked_students_are_only_in_the_test_set():
    half = json.loads((ROOT / "data" / "split_2019_v2.json").read_text())
    old = SAMPLE[SAMPLE.cohort == 2019]
    assert set(old[old.split == "test"].subject) <= set(half["locked_test"])
    assert not set(old[old.split == "train"].subject) & set(half["locked_test"])
    for k in range(5):
        parts = round3_parts(SAMPLE, k)
        used = {n: set(SAMPLE[m].subject) for n, m in parts.items()}
        assert "test" not in set(SAMPLE[parts["train"]].split)
        assert not used["train"] & used["val"] and not used["train"] & used["test"]
        assert not used["val"] & used["test"]


def test_every_item_has_one_valid_label():
    a = pd.read_csv(ROOT / "data" / "labels" / "annotations_round3_A.csv", keep_default_na=False)
    assert sorted(a.item_id) == sorted(SAMPLE.item_id)
    both = SAMPLE.merge(a, on="item_id")
    assert set(both.label) <= set(LABELS)
    assert ((both.label == NONE) | (both.label == both.detector)).all()


@pytest.mark.parametrize("detector", ["mutable_default", "aliasing", "identity_literal"])
def test_the_programs_of_rare_classes(detector):
    for n, program in enumerate(PROGRAMS[detector]):
        s = Student(program, random.Random(n))
        s.before = s.after = ""
        for state in program.states:
            code = s.render(state).replace("\t", "    ")
            flagged = bool(analyse(code, only=[detector]).findings)
            if state.startswith(("bad", "good")):
                assert flagged == state.startswith("bad"), (n, state)
                assert program.never or not outcome(code)[0], (n, state)
