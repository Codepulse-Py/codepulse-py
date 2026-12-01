import json
import random
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from annotation.app import create_app
from annotation.codebook import LABELS
from annotation.content import session_content, trace
from annotation.sample import interleave, shared_subset
from replay.engine import Edit
from replay.progsnap import Event

SAMPLE = Path(__file__).resolve().parent.parent / "data" / "labels" / "sample.csv"

# ---------------------------------------------------------------- frozen sample (runs in CI)


@pytest.fixture(scope="module")
def sample():
    return pd.read_csv(SAMPLE, keep_default_na=False, dtype={"cohort": str, "fold": str})


def test_sample_holds_every_candidate_and_unflagged_windows(sample):
    assert sample.item_id.is_unique
    cand = sample[sample.kind == "candidate"]
    assert len(cand) == 448  # every persistent candidate, both cohorts (docs/rq1.md)
    unflagged = sample[sample.kind == "unflagged"].groupby("cohort").size().to_dict()
    assert unflagged == {"2019": 50, "2021": 100}


def test_shared_subset_covers_at_least_20_percent_of_every_stratum(sample):
    assert sample.shared.mean() >= 0.20
    for _, g in sample.groupby("stratum"):
        assert g.shared.sum() >= max(1, 0.2 * len(g))


def test_unflagged_2021_spans_every_fold(sample):
    u = sample[(sample.kind == "unflagged") & (sample.cohort == "2021")]
    assert sorted(u.fold.astype(int).unique()) == [0, 1, 2, 3, 4]


# ---------------------------------------------------------------- sampling helpers


def test_interleave_keeps_every_prefix_stratified():
    items = pd.DataFrame({"stratum": ["a"] * 6 + ["b"] * 3 + ["c"] * 3, "x": range(12)})
    out = interleave(items, random.Random(0))
    assert sorted(out.x) == list(range(12))
    assert set(out.stratum[:3]) == {"a", "b", "c"}
    assert set(out.stratum[3:6]) == {"a", "b", "c"}


def test_shared_subset_takes_at_least_one_per_stratum():
    items = pd.DataFrame({"stratum": ["a"] * 10 + ["b"]})
    shared = shared_subset(items, 0.2, random.Random(0))
    assert shared[items.stratum == "a"].sum() == 2 and shared[items.stratum == "b"].sum() == 1


# ---------------------------------------------------------------- content


def edit(eid, ts, offset, insert="", delete="", file="a.py"):
    return Event(eid, ts, file, "edit", edit=Edit(eid, offset, insert, delete))


def test_trace_merges_keystrokes_and_shows_runs():
    from features.windows import RunOutcome

    events = [edit(i, 1_000 + 100 * i, i, ch) for i, ch in enumerate("x = 1")]
    events += [
        Event(9, 5_000, "a.py", "run"),
        edit(10, 6_000, 5, "", "1"),
        edit(11, 50_000, 0, "y"),
    ]
    lines = {id(e): 1 for e in events}
    runs = {5_000: RunOutcome(errored=True, terminated=False, error_type="TypeError")}
    steps = trace(events, anchor=3_000, runs=runs, lines_before=lines)
    assert [s["what"] for s in steps] == [
        "typed 'x = 1' at line 1",
        "ran a.py: error (TypeError)",
        "deleted '1' at line 1",
    ]  # the edit at 50 s is outside the ±30 s trace
    assert steps[0]["t"] == -2.0


def test_session_content_gives_code_now_and_30s_later():
    events = [edit(0, 0, 0, "if x == 3:\n    pass\n"), edit(1, 10_000, 5, "is", "==")]
    events.append(edit(2, 20_000, 5, "==", "is"))
    items = pd.DataFrame(
        {
            "item_id": ["I0001"],
            "kind": ["candidate"],
            "cohort": ["2021"],
            "file": ["a.py"],
            "detector": ["identity_literal"],
            "rule": [""],
            "anchor_ms": [10_000],
        }  # fmt: skip
    )
    (c,) = session_content(items, events, {})
    assert c["code"] == "if x is 3:\n    pass\n"
    assert c["code_after_30s"] == "if x == 3:\n    pass\n"
    assert c["flagged"][0]["line"] == 1


# ---------------------------------------------------------------- web tool


@pytest.fixture
def items_file(tmp_path):
    rows = [
        {
            "item_id": f"I{i:04d}",
            "kind": "candidate",
            "cohort": "2021",
            "file": "a.py",
            "detector": "int_division",
            "rule": "",
            "code": "x = 1\n",
            "code_after_30s": "x = 1\n",
            "flagged": [],
            "trace": [],
            "shared": i % 2 == 0,
        }  # fmt: skip
        for i in range(1, 5)
    ]
    path = tmp_path / "items.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows))
    return path


def test_app_labels_persist_and_resume(items_file, tmp_path):
    labels = tmp_path / "labels"
    client = TestClient(create_app(items_file, labels, "A", shared_only=False))
    meta = client.get("/api/meta").json()
    assert meta["total"] == 4 and meta["labels"] == LABELS and meta["first_open"] == "I0001"
    assert (
        client.post(
            "/api/label", json={"item_id": "I0001", "label": "NONE", "note": "slip"}
        ).json()["done"]
        == 1
    )
    assert client.post("/api/label", json={"item_id": "I0001", "label": "bogus"}).status_code == 422
    saved = pd.read_csv(labels / "annotations_A.csv", keep_default_na=False)
    assert saved[["item_id", "label", "note", "annotator"]].values.tolist() == [
        ["I0001", "NONE", "slip", "A"]
    ]

    resumed = TestClient(create_app(items_file, labels, "A", shared_only=False))
    assert resumed.get("/api/meta").json()["first_open"] == "I0002"
    item = resumed.get("/api/item/I0001").json()
    assert item["saved"]["label"] == "NONE" and item["next_open"] == "I0002"
    assert "no-store" in resumed.get("/").headers["cache-control"]


def test_second_annotator_sees_only_shared_items_and_not_a_labels(items_file, tmp_path):
    labels = tmp_path / "labels"
    TestClient(create_app(items_file, labels, "A", False)).post(
        "/api/label", json={"item_id": "I0002", "label": "NONE"}
    )
    b = TestClient(create_app(items_file, labels, "B", shared_only=True))
    meta = b.get("/api/meta").json()
    assert meta["total"] == 2 and meta["done"] == 0
    item = b.get("/api/item/I0002").json()
    assert item["saved"] is None and "shared" not in item
    assert b.get("/api/item/I0001").status_code == 404


def test_export_reports_verified_counts(tmp_path, monkeypatch, capsys):
    import scripts.annotate as cli

    sample = pd.DataFrame(
        {
            "item_id": ["I1", "I2", "I3"],
            "kind": ["candidate", "candidate", "unflagged"],
            "detector": ["int_division", "int_division", ""],
            "cohort": ["2021"] * 3,
        }  # fmt: skip
    )
    sample.to_csv(tmp_path / "sample.csv", index=False)
    pd.DataFrame({"item_id": ["I1", "I2", "I3"], "label": ["int_division", "NONE", "aliasing"],
                  "note": ""}).to_csv(tmp_path / "annotations_A.csv", index=False)  # fmt: skip
    monkeypatch.setattr(cli, "LABELS", tmp_path)
    monkeypatch.setattr(cli, "SAMPLE", tmp_path / "sample.csv")
    assert cli.export("A") == 0
    out = capsys.readouterr().out
    assert "int_division" in out and "0.50" in out  # 1 of 2 candidates verified
    assert "1 of 1" in out  # the unflagged window was a missed misconception
    assert len(pd.read_csv(tmp_path / "verified.csv")) == 3


def test_extension_is_disjoint_from_the_main_sample_and_uses_u_ids():
    from annotation.sample import build_extension

    windows = pd.DataFrame(
        {
            "subject": [f"S{i % 7}" for i in range(400)],
            "assignment": "a1",
            "window_end_ms": [i * 100_000 for i in range(400)],
            "focus_file": "task0.py",
            "n_edits": 3,
            "flag_int_division": 0,
        }
    )
    episodes = pd.DataFrame({"subject": ["S0"], "assignment": ["a1"], "start_ms": [0]})
    existing = pd.DataFrame(
        {"subject": ["S1"], "assignment": ["a1"], "anchor_ms": [100_000]}
    )  # window 1 is already in the main sample
    ext = build_extension({"2019": episodes}, {"2019": windows}, existing, {"2019": 50})
    assert len(ext) == 50 and ext.item_id.str.match(r"U\d{4}$").all()
    taken = set(zip(existing.subject, existing.anchor_ms, strict=True))
    assert not taken & set(zip(ext.subject, ext.anchor_ms, strict=True))
    assert ext.shared.sum() >= 10  # 20% shared with the second annotator
