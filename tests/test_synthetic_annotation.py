from annotation.packet import render
from annotation.synthetic import (
    GATE,
    SCENARIOS,
    build_task,
    gate,
    generate,
    needed,
    real_counts,
    task_items,
)
from detectors.analyzer import analyse

REAL = {"int_division": 44, "global_local": 23, "aliasing": 0}


def _real_items(n=200):
    return [
        {
            "item_id": f"I{k:04d}",
            "shared": k % 5 == 0,
            "kind": "unflagged",
            "detector": "",
            "file": "task1.py",
            "code": "x = 1\n",
            "code_after_30s": "x = 1\n",
            "flagged": [],
            "trace": [],
            "cohort": "2021",
        }
        for k in range(1, n + 1)
    ]


def test_needed_is_the_gap_to_the_gate_plus_margin():
    n = needed(REAL)
    assert n["int_division"] == 8  # (50 - 44) * 1.25 = 7.5 -> 8
    assert n["aliasing"] == 63
    assert needed({c: GATE for c in SCENARIOS}) == {c: 0 for c in SCENARIOS}


def test_every_item_has_the_pattern_and_slips_are_none():
    items = generate({c: 5 for c in SCENARIOS})
    assert len({i["synthetic_id"] for i in items}) == len(items)
    for i in items:
        assert analyse(i["code"], only=[i["detector"]]).findings, i["synthetic_id"]
        assert i["flagged"] and i["intended"] in (i["detector"], "NONE")
        assert any("ran " in s["what"] for s in i["trace"])
    for c in SCENARIOS:
        assert sum(i["detector"] == c and i["intended"] == c for i in items) == 5
        assert sum(i["detector"] == c and i["intended"] == "NONE" for i in items) >= 1


def test_generation_is_deterministic():
    assert generate({"aliasing": 4}) == generate({"aliasing": 4})


def test_task_mixes_decoys_hides_source_and_skips_shared_items():
    synthetic = generate({"mutable_default": 4})
    real = _real_items()
    task = build_task(synthetic, real)
    assert sum(r["source"] == "synthetic" for r in task) == len(synthetic)
    decoys = [r for r in task if r["source"] == "real"]
    shared = {r["item_id"] for r in real if r["shared"]}
    assert len(decoys) == 90 and not {d["source_id"] for d in decoys} & shared
    text = "".join(render(i, show_cohort=False) for i in task_items(task, synthetic, real))
    for leak in ("synthetic", "intended", "S0001", "cohort"):
        assert leak not in text


def test_gate_counts_only_confirmed_synthetic_cases():
    synthetic = generate({"aliasing": 4})
    task = build_task(synthetic, _real_items())
    tid = {r["source_id"]: r["task_id"] for r in task}
    pos = [s for s in synthetic if s["intended"] == "aliasing"]
    slips = [s for s in synthetic if s["intended"] == "NONE"]
    b = {tid[s["synthetic_id"]]: "aliasing" for s in pos[:3]}  # B rejects one positive
    b |= {tid[s["synthetic_id"]]: "NONE" for s in slips}
    row = next(
        r for r in gate({"aliasing": 48}, synthetic, task, b) if r["misconception"] == "aliasing"
    )
    assert row["synthetic_confirmed"] == 3 and row["real_plus_synthetic"] == 51
    assert row["gate"] == "met" and row["slips_labelled_none"] == len(slips)


def test_real_counts_ignore_none():
    assert real_counts({"a": "NONE", "b": "aliasing", "c": "aliasing"})["aliasing"] == 2
