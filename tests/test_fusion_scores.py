import pandas as pd
import pytest

from annotation.codebook import LABELS
from evaluation import fusion_scores as fs


def _items():
    return pd.DataFrame(
        {
            "item_id": ["C1", "C2", "C3", "U1"],
            "truth": ["int_division", "NONE", "self_confusion", "NONE"],
            "weight": [1.0, 1.0, 1.0, 50.0],
            "covered": [False, False, False, False],
        }
    )


def _pred(ids, preds):
    rows = []
    for i, p in zip(ids, preds, strict=True):
        row = {"id": i, "label": "", "pred": p}
        row.update({f"p_{lab}": (0.9 if lab == p else 0.1 / 7) for lab in LABELS})
        rows.append(row)
    return pd.DataFrame(rows)


def test_score_uses_population_weights():
    pred = _pred(["C1", "C2", "C3", "U1"], ["int_division", "NONE", "NONE", "int_division"])
    s = fs.score(_items(), pred)
    r = s["per_class"]["int_division"]
    assert r["tp"] == 1 and r["fp"] == 50  # the unflagged window stands for 50
    assert r["precision"] == pytest.approx(1 / 51)
    assert s["per_class"]["self_confusion"]["recall"] == 0
    assert s["predicted_positive"] == 2
    assert s["mean_confidence"] == pytest.approx(0.9)


def test_score_scores_only_predicted_items():
    s = fs.score(_items(), _pred(["C1", "U1"], ["int_division", "NONE"]))
    assert s["items"] == 2
    assert s["macro_f1"] == 1.0


def test_score_rejects_duplicates_and_unknown_ids():
    with pytest.raises(ValueError):
        fs.score(_items(), _pred(["C1", "C1"], ["NONE", "NONE"]))
    with pytest.raises(KeyError):
        fs.score(_items(), _pred(["X9"], ["NONE"]))


def test_read_predictions_checks_columns(tmp_path):
    p = tmp_path / "predictions_test.csv"
    _pred(["C1"], ["NONE"]).to_csv(p, index=False)
    assert len(fs.read_predictions(p)) == 1
    _pred(["C1"], ["NONE"]).drop(columns="p_NONE").to_csv(p, index=False)
    with pytest.raises(ValueError):
        fs.read_predictions(p)


def test_find_runs(tmp_path):
    for name in ["fold0_fusion", "fold3_ast_only_syn", "fold1_behaviour_only", "notes", "fold9x"]:
        (tmp_path / name).mkdir()
    runs = fs.find_runs(tmp_path)
    assert set(runs) == {("fusion", 0), ("ast_only_syn", 3), ("behaviour_only", 1)}


def test_summarise_means_over_rounds():
    def rnd(f1):
        return {"test": {"per_class": {"int_division": {"precision": f1, "recall": f1, "f1": f1}},
                         "macro_f1": f1}}  # fmt: skip

    s = fs.summarise([rnd(0.4), rnd(0.6)])
    assert s["rounds"] == 2
    assert s["macro_f1"]["mean"] == pytest.approx(0.5)
    assert s["per_class"]["int_division"]["f1"]["mean"] == pytest.approx(0.5)


def test_prediction_files_reads_epochs(tmp_path):
    for name in ["predictions_val_e1.csv", "predictions_test_e1.csv", "predictions_val_e2.csv",
                 "predictions_test.csv", "run_config.json"]:  # fmt: skip
        (tmp_path / name).write_text("")
    files = fs.prediction_files(tmp_path)
    assert set(files) == {0, 1, 2}
    assert set(files[1]) == {"val", "test"} and set(files[0]) == {"test"}


def test_choose_epoch_uses_validation_and_prefers_fewer_epochs():
    assert fs.choose_epoch({1: 0.3, 2: 0.5, 3: 0.4}) == 2
    assert fs.choose_epoch({1: 0.5, 2: 0.5, 3: 0.4}) == 1
    assert fs.choose_epoch({1: None, 2: 0.2}) == 2
    assert fs.choose_epoch({1: None}) is None
