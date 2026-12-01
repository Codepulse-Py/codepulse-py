import pytest

from annotation.agreement import (
    after_discussion,
    disagreements,
    final_labels,
    kappa,
    per_class,
    render_discussion,
    summary,
)


def test_kappa_perfect_and_chance():
    assert kappa(["NONE", "aliasing"], ["NONE", "aliasing"]) == 1.0
    assert kappa(["NONE"] * 4, ["NONE"] * 4) == 1.0
    a = ["NONE", "NONE", "aliasing", "aliasing"]
    b = ["NONE", "aliasing", "NONE", "aliasing"]
    assert kappa(a, b) == pytest.approx(0.0)


def test_per_class_is_one_vs_rest_and_skips_unused_labels():
    a = ["NONE", "int_division", "int_division", "NONE"]
    b = ["NONE", "int_division", "NONE", "NONE"]
    rows = {r["label"]: r for r in per_class(a, b)}
    assert set(rows) == {"NONE", "int_division"}
    assert rows["int_division"] == {
        "label": "int_division",
        "a": 2,
        "b": 1,
        "both": 1,
        "kappa": 0.5,
    }


def test_summary_counts_disagreements():
    a = {"I1": "NONE", "I2": "aliasing", "I3": "NONE"}
    b = {"I1": "NONE", "I2": "NONE", "I3": "NONE"}
    s = summary(a, b, ["I1", "I2", "I3"])
    assert s["disagreements"] == 1 and s["agreement"] == pytest.approx(0.667, abs=1e-3)
    assert disagreements(a, b, ["I1", "I2", "I3"]) == ["I2"]


def test_resolution_keeps_agreed_labels_and_uses_adjudication():
    before_a = {"I1": "NONE", "I2": "aliasing", "I3": "int_division"}
    before_b = {"I1": "NONE", "I2": "NONE", "I3": "NONE"}
    after_a = after_discussion(before_a, {"I2": "NONE", "I3": "int_division"})
    after_b = after_discussion(before_b, {"I2": "NONE", "I3": "NONE"})
    assert after_a == {"I1": "NONE", "I2": "NONE", "I3": "int_division"}
    assert final_labels(after_a, after_b, {}) == {"I1": "NONE", "I2": "NONE"}
    assert final_labels(after_a, after_b, {"I3": "int_division"})["I3"] == "int_division"
    assert "I3" not in final_labels(after_a, after_b, {"I3": "bogus"})


def test_discussion_item_shows_both_labels_and_notes():
    item = {
        "item_id": "I0001", "kind": "unflagged", "detector": "", "cohort": "2021",
        "file": "t.py", "code": "x = 1", "code_after_30s": "x = 1", "flagged": [], "trace": [],
    }  # fmt: skip
    text = render_discussion(item, ("NONE", "no run"), ("aliasing", "mutates b"))
    assert "**Your label:** `NONE`. Your note: no run" in text
    assert "**Other annotator's label:** `aliasing`. Their note: mutates b" in text
