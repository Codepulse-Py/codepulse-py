import re

import pandas as pd

from models import fusion_data as fd

ITEM = {
    "item_id": "I0001", "file": "task1.py", "detector": "int_division",
    "code": "n = 7\nfor i in range(1, n / 2):\n    print(i)",
    "code_after_30s": "n = 7\nfor i in range(1, n // 2):\n    print(i)",
    "flagged": [{"line": 2, "end_line": 2, "message": "'n / 2' uses '/'", "rule": ""}],
}  # fmt: skip
AT = {"n_edits": 4, "err_type": 1, "secs_since_last_run": 3.25, "flag_int_division": 1,
      "n_flags": 1, "window_end_ms": 1636696844375}  # fmt: skip
POST = {"n_edits": float("nan")}


def _user(variant):
    return fd.example(ITEM, AT, POST, "int_division", variant)["messages"][1]["content"]


def test_variants_include_only_their_blocks():
    fusion, ast, beh = _user("fusion"), _user("ast_only"), _user("behaviour_only")
    assert all(s in fusion for s in ("Code at the moment", "Detector flags", "Behaviour:"))
    assert "Behaviour:" not in ast and "Detector flags" in ast and ">>   2 |" in ast
    assert "Code at the moment" not in beh and "Detector flags" not in beh and "edits: 4" in beh


def test_behaviour_is_labelled_numbers_without_flags_or_timestamps():
    beh = _user("behaviour_only")
    assert "TypeError: 1" in beh and "seconds since last run: 3.25" in beh
    assert "flag" not in beh.lower() and not re.search(r"\d{10,}", beh)
    assert "Window ending 30 s later (30 s):\n- no activity recorded" in beh


def test_target_is_one_label_line_and_system_lists_all_labels():
    ex = fd.example(ITEM, AT, POST, "NONE", "fusion")
    assert ex["messages"][2] == {"role": "assistant", "content": "label: NONE"}
    assert all(label in fd.SYSTEM for label in fd.LABELS)


def test_diff_shows_the_next_30_seconds():
    assert "+for i in range(1, n // 2):" in _user("ast_only")


def test_code_is_cut_around_flagged_lines_in_long_files():
    code = "\n".join(f"x{i} = {i}" for i in range(1, 201))
    block = fd.code_block(code, [{"line": 100, "end_line": 100}])
    assert ">> 100 | x100 = 100" in block and "x60 = 60" not in block and block.startswith("...")


def test_splits_are_disjoint_and_follow_the_cv_rounds():
    fold = pd.Series(["0", "1", "2", "3", "4", ""])
    cohort = pd.Series(["2021"] * 5 + ["2019"])
    m = fd.splits(fold, cohort, 4)
    assert list(m["test"]) == [False] * 4 + [True, False]
    assert list(m["val"]) == [True] + [False] * 5  # tune fold (4 + 1) mod 5 = 0
    assert list(m["train"]) == [False, True, True, True, False, False]
    assert list(m["heldout_2019"]) == [False] * 5 + [True]
