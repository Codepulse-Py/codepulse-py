import numpy as np
import pandas as pd
import pytest

pytest.importorskip("xgboost")

from evaluation import baseline_xgb as bx  # noqa: E402


def _windows():
    rows = []
    for s in range(10):
        for k in range(12):
            rows.append({
                "cohort": "2021", "subject": f"S{s}", "assignment": "a1",
                "window_end_ms": 10_000 * (k + 1), "focus_file": "t.py",
                "n_edits": k, "run_errors": int(s % 2 == 0 and k > 6),
                "flag_int_division": int(k > 3),
            })  # fmt: skip
    return pd.DataFrame(rows)


def test_item_features_takes_the_window_at_and_30s_after_the_anchor():
    items = pd.DataFrame({"subject": ["S1", "S1", "S9"], "assignment": "a1",
                          "anchor_ms": [25_000, 115_000, 5_000]})  # fmt: skip
    items.loc[2, "subject"] = "missing"
    x = bx.item_features(items, _windows())
    assert x.loc[0, "at_n_edits"] == 2 and x.loc[0, "post_n_edits"] == 5  # ends 30 s, 60 s
    assert x.loc[1, "at_n_edits"] == 11 and np.isnan(x.loc[1, "post_n_edits"])  # past the end
    assert x.loc[2].isna().all()


def test_cross_validation_learns_a_separable_signal_and_reports_baseline_a():
    rng = np.random.default_rng(0)
    n = 200
    fold = np.arange(n) % 5
    signal = rng.integers(0, 2, n)
    df = pd.DataFrame({
        "cohort": "2021", "fold": fold.astype(str), "kind": "candidate",
        "truth": np.where(signal == 1, "int_division", "NONE"),
        "pred": "int_division", "weight": 1.0, "covered": False,
    })  # fmt: skip
    x = pd.DataFrame({"f": signal + rng.normal(0, 0.1, n), "noise": rng.normal(0, 1, n)})
    res = bx.cross_validated(df, x)
    b = res["summary"]["test"]["per_class"]["int_division"]
    a = res["summary"]["baseline_a"]["per_class"]["int_division"]
    assert b["f1"]["mean"] > 0.95 and a["precision"]["mean"] < 0.7
    assert list(res["importance"]["shap_mean_abs_top20"])[0] == "f"
    assert [r["tune_fold"] for r in res["rounds"]] == [1, 2, 3, 4, 0]


def test_balanced_weights_equalise_class_mass():
    y = np.array([0, 0, 0, 5])
    w = bx._balanced(y)
    assert w[:3].sum() == pytest.approx(w[3])
