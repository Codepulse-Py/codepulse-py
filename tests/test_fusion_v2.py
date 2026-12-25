"""Simulated sessions, the v2 prompt and the 2019 split (docs/finetune_v2.md)."""

import json
import random
from pathlib import Path

import pytest

from annotation.codebook import LABELS, NONE
from detectors import analyse
from models import fusion_v2
from synthetic.scenarios import PROGRAMS
from synthetic.sessions import Act, _sessions, _text_at, item, judge, outcome, simulate

ROOT = Path(__file__).resolve().parent.parent
D = "int_division"


def acts(*rows):
    return [Act(t * 1000, kind, state, error) for t, kind, state, error in rows]


def test_an_error_that_the_pattern_causes_makes_it_a_misconception():
    typed = (0, "state", "bad", "")
    assert judge(D, acts(typed, (3, "run", "bad", "TypeError")), 0) == D
    assert judge(D, acts(typed, (3, "run", "bad", "other TypeError")), 0) == NONE
    assert judge(D, acts(typed), 0) == NONE
    assert judge(D, acts(typed, (45, "run", "bad", "TypeError")), 0) == NONE  # after the 30 s


def test_moving_a_line_across_runs_is_a_trial_and_adding_it_is_not():
    d = "indentation_scope"
    run = "run"
    moved = [(0, "state", "bad", ""), (2, run, "bad", ""), (5, "state", "wrong", ""),
             (7, run, "wrong", ""), (9, "state", "good", "")]  # fmt: skip
    assert judge(d, acts(*moved), 0) == d
    again = [(0, "state", "bad", ""), (2, run, "bad", ""), (5, "state", "blank", ""),
             (7, run, "blank", ""), (9, "state", "bad", "")]  # fmt: skip
    assert judge(d, acts(*again), 0) == NONE


def test_a_detector_mistake_is_never_a_misconception():
    trial = acts((0, "state", "bad", ""), (3, "run", "bad", "NameError"), (6, "state", "good", ""))
    assert judge("identity_literal", trial, 0, never=True) == NONE


@pytest.mark.parametrize("detector", PROGRAMS)
def test_every_program_has_the_pattern_and_a_version_without_it(detector):
    for n, program in enumerate(PROGRAMS[detector]):
        assert any(s.startswith("bad") for s in program.states), n
        s = simulate(detector, "draft", random.Random(n))
        assert _text_at(s, s.t) == s.text  # replaying the keystrokes gives the file


def test_runs_are_real():
    assert outcome("print([1, 2][2 / 2])") == (True, False, "TypeError")
    assert outcome("print(1)") == (False, False, "")


@pytest.mark.parametrize("detector", [D, "indentation_scope", "aliasing"])
def test_simulated_sessions(detector):
    made = _sessions(detector, 3, 7)
    assert sorted(x["label"] for x in made) == sorted([detector] * 3 + [NONE] * 3)
    for x in made:
        assert analyse(x["code"], only=[detector]).findings and x["flagged"]
        assert x["trace"] and all(-30 <= s["t"] <= 30 for s in x["trace"])
    assert item(detector, "trial", 7001) == item(detector, "trial", 7001)


def test_the_prompt_shows_the_trace_and_not_the_label_or_cohort():
    (x, *_) = _sessions(D, 1, 3)
    e = fusion_v2.example({**x, "cohort": "2019"}, x["label"])
    user = e["messages"][1]["content"]
    assert x["trace"][0]["what"] in user
    assert "2019" not in user and "cohort" not in user and x["item_id"] not in user
    assert e["messages"][2]["content"] == f"label: {x['label']}"
    assert all(label in fusion_v2.SYSTEM for label in LABELS)


def test_no_2019_student_is_in_both_halves():
    half = json.loads((ROOT / "data" / "split_2019_v2.json").read_text())
    assert half["train"] and half["locked_test"]
    assert not set(half["train"]) & set(half["locked_test"])
