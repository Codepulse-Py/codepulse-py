"""One statement at several depths across runs (docs/finetune_v2.md, indentation rule)."""

import pandas as pd

from annotation.content import session_content
from annotation.moves import depths_tried
from replay.engine import Edit
from replay.progsnap import Event
from scripts.score_v2 import with_rule

LOOP = "for i in x:\n    if i:\n        y = 1\n"


def ran(*codes):
    return [{"what": "ran: finished without error", "code": c} for c in codes]


def test_a_break_that_runs_at_two_depths():
    assert depths_tried(ran(LOOP + "    break\n", LOOP + "        break\n")) == 2
    assert depths_tried(ran(LOOP + "    break\n", LOOP, LOOP + "break\n")) == 2  # typed again
    assert depths_tried(ran(LOOP + "    break\n", LOOP + "\tbreak\n")) == 1  # tab for spaces


def test_only_the_depths_at_a_run_count():
    states = ran(LOOP + "    break\n", LOOP + "        break\n")
    states[1]["what"] = "30 s later"
    assert depths_tried(states) == 1
    assert depths_tried([]) == 0


def test_two_statements_with_the_same_text_are_not_one_that_moved():
    code = "a = 1\nbreak\nb = 2\n    break\n"
    assert depths_tried(ran(code, code + "c = 3\n")) == 1


def test_the_states_are_the_code_at_each_run():
    events = [
        Event(1, 0, "a.py", "edit", Edit(1, 0, "x = 1\n", "")),
        Event(2, 40_000, "a.py", "run"),
        Event(3, 45_000, "a.py", "edit", Edit(3, 4, "2", "1")),
        Event(4, 60_000, "a.py", "run"),
        Event(5, 90_000, "a.py", "run"),  # later than 30 s after the moment
    ]
    items = pd.DataFrame({"item_id": ["I1"], "kind": ["candidate"], "cohort": ["2021"],
                          "file": ["a.py"], "detector": [""], "rule": [""],
                          "anchor_ms": [50_000]})  # fmt: skip
    (c,) = session_content(items, events, {})
    assert [(s["t"], s["code"]) for s in c["states"]] == [
        (-30.0, "x = 1\n"), (-10.0, "x = 1\n"), (10.0, "x = 2\n"), (30.0, "x = 2\n"),
    ]  # fmt: skip
    assert [s["what"][:3] for s in c["states"]] == ["30 ", "ran", "ran", "30 "]


def test_the_rule_answers_only_the_indentation_candidates():
    p = pd.DataFrame({"id": ["a", "b", "c"], "pred": ["NONE", "indentation_scope", "aliasing"]})
    got = with_rule(p, {"a": 2, "b": 1})
    assert list(got.pred) == ["indentation_scope", "NONE", "aliasing"]
    assert list(with_rule(p, {}).pred) == list(p.pred)
