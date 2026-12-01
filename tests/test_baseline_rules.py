import pandas as pd
import pytest

from evaluation.baseline_rules import cross_validated, evaluation_frame, truth_labels
from evaluation.metrics import macro_f1, mean_sd, per_class, rate_ci, zero_event_upper


def test_per_class_counts_weights_and_rates():
    truth = ["int_division", "NONE", "NONE", "int_division"]
    pred = ["int_division", "int_division", "NONE", "NONE"]
    r = per_class(truth, pred, [1, 1, 10, 1])["int_division"]
    assert (r["tp"], r["fp"], r["fn"]) == (1, 1, 1)
    assert r["precision"] == r["recall"] == r["f1"] == pytest.approx(0.5)
    assert r["fp_rate"] == pytest.approx(1 / 11)  # the weighted NONE counts as 10 negatives


def test_covered_items_are_not_misses_but_still_false_positives():
    truth = ["indentation_scope", "indentation_scope"]
    pred = ["global_local", "indentation_scope"]
    rows = per_class(truth, pred, covered=[True, False])
    assert rows["indentation_scope"]["fn"] == 0 and rows["indentation_scope"]["recall"] == 1
    assert rows["global_local"]["fp"] == 1 and rows["global_local"]["precision"] == 0


def test_absent_classes_are_skipped_and_macro_ignores_them():
    rows = per_class(["NONE", "aliasing"], ["NONE", "aliasing"])
    assert set(rows) == {"aliasing"}
    assert macro_f1(rows) == 1.0


def test_mean_sd_and_zero_event_bound():
    assert mean_sd([0.5, None, 0.7]) == {
        "mean": pytest.approx(0.6),
        "sd": pytest.approx(0.1414, abs=1e-4),
        "folds": 2,
    }
    assert zero_event_upper(100) == pytest.approx(0.0295, abs=1e-4)


def _row(item_id, kind, detector, anchor_ms, stratum, k):
    return {
        "item_id": item_id,
        "kind": kind,
        "cohort": "2021",
        "subject": f"S{k}",
        "assignment": "a1",
        "detector": detector,
        "anchor_ms": anchor_ms,
        "stratum": stratum,
        "fold": str(k),
    }


def _sample():
    rows = []
    for k in range(5):
        rows += [
            _row(f"C{k}a", "candidate", "int_division", 1000, "2021/int_division", k),
            _row(f"C{k}b", "candidate", "global_local", 5000, "2021/global_local", k),
            _row(f"U{k}", "unflagged", "", 900000, f"2021/fold{k}", k),
        ]
    return pd.DataFrame(rows)


def test_truth_prefers_resolved_labels():
    s = pd.DataFrame({"item_id": ["I1", "I2"]})
    a = pd.DataFrame({"item_id": ["I1", "I2"], "label": ["NONE", "NONE"]})
    r = pd.DataFrame({"item_id": ["I2"], "label": ["aliasing"]})
    assert list(truth_labels(s, a, r)) == ["NONE", "aliasing"]


def test_frame_weights_unflagged_and_marks_cover():
    s = _sample()
    truth = pd.Series(
        ["int_division", "int_division", "NONE"] * 5
    )  # C?b relabelled, same moment as C?a
    eligible = {f"2021/fold{k}": 50 for k in range(5)}
    df = evaluation_frame(s, truth, eligible)
    assert list(df[df.kind == "unflagged"].weight.unique()) == [50.0]
    assert list(df.pred[:3]) == ["int_division", "global_local", "NONE"]
    assert bool(df.covered[1]) is True  # int_division also flagged within 30 s by C0a
    res = cross_validated(df)
    s_test = res["summary"]["test"]["per_class"]
    assert s_test["int_division"]["precision"]["mean"] == 1.0
    assert s_test["global_local"]["precision"]["mean"] == 0.0
    assert res["rounds"][0]["tune_fold"] == 1


def test_rate_ci_is_exact_and_brackets_the_rate():
    lo, hi = rate_ci(2, 350)
    assert lo == pytest.approx(0.000693, abs=1e-5) and hi == pytest.approx(0.02049, abs=1e-4)
    assert rate_ci(0, 400)[0] == 0.0 and rate_ci(0, 0) == (0.0, 1.0)
