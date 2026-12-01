import json

import pytest

from annotation.packet import PROMPT, _windowed, ingest, prompt_sha256, render, write_packets


def _item(item_id="I0001", kind="candidate"):
    code = "\n".join(f"line{n}" for n in range(1, 41))
    return {
        "item_id": item_id,
        "kind": kind,
        "detector": "int_division",
        "cohort": "2021",
        "file": "task1.py",
        "flagged": [{"line": 20, "end_line": 20, "message": "'n / 2' uses '/'"}]
        if kind == "candidate"
        else [],
        "code": code,
        "code_after_30s": code.replace("line20", "line20 fixed"),
        "trace": [
            {"t": -3.0, "what": "typed ' / 2' at line 20", "line": 20, "file": "task1.py"},
            {"t": 2.0, "what": "ran task1.py: error (TypeError)", "line": None, "file": "task1.py"},
            {"t": 5.0, "what": "typed 'x' at line 3", "line": 3, "file": "other.py"},
        ],
    }


def test_windowed_marks_only_flagged_lines_and_elides_gaps():
    code = "\n".join(f"l{n}" for n in range(1, 61))
    out = _windowed(code, focus={30}, marked={30})
    lines = out.split("\n")
    assert lines[0] == "        ..." and lines[-1] == "        ..."
    assert ">>   30 | l30" in lines
    assert "     18 | l18" in lines and "     42 | l42" in lines
    assert not any("l17" in x or "l43" in x for x in lines)
    assert sum(x.startswith(">>") for x in lines) == 1


def test_render_candidate_shows_detector_diff_and_trace():
    text = render(_item())
    assert text.startswith("## Item I0001")
    assert "Candidate: Integer vs float division (int_division)" in text
    assert "line 20: 'n / 2' uses '/'" in text
    assert ">>   20 | line20" in text
    assert "+line20 fixed" in text
    assert "ran task1.py: error (TypeError)" in text
    assert "[other.py]" in text  # edits in another file are labelled with that file


def test_render_random_item_marks_nothing():
    text = render(_item(kind="unflagged"))
    assert "Random moment (no detector flag)." in text
    assert ">>" not in text.split("### Code")[1].split("### What")[0].replace("(>> =", "")


def test_write_packets_batches_items_under_the_shared_instructions(tmp_path):
    items = [_item(f"I{n:04d}") for n in range(1, 6)]
    paths = write_packets(items, tmp_path, "B", batch_size=2)
    assert [p.name for p in paths] == ["batch_01.md", "batch_02.md", "batch_03.md"]
    first = paths[0].read_text()
    assert first.startswith(PROMPT.read_text())
    assert "Item ids: I0001, I0002" in first and "## Item I0003" not in first
    assert "annotator B" in first


def test_prompt_hash_is_stable():
    assert prompt_sha256() == prompt_sha256() and len(prompt_sha256()) == 64


@pytest.fixture
def jsonl(tmp_path):
    def write(name, rows):
        p = tmp_path / name
        p.write_text("\n".join(r if isinstance(r, str) else json.dumps(r) for r in rows) + "\n")
        return p

    return write


def test_ingest_writes_every_expected_item(jsonl, tmp_path):
    p = jsonl("out.jsonl", [
        {"item_id": "I0002", "label": "NONE", "note": "no run"},
        {"item_id": "I0001", "label": "int_division", "note": "TypeError then //"},
    ])  # fmt: skip
    out = tmp_path / "annotations_B.csv"
    result = ingest([p], ["I0001", "I0002"], "B", out)
    assert result == {"labelled": 2, "missing": [], "problems": []}
    rows = out.read_text().splitlines()
    assert rows[0] == "item_id,label,note,annotator,labelled_at"
    assert rows[1].startswith("I0001,int_division,TypeError then //,B,")


def test_ingest_reports_bad_labels_unknown_ids_duplicates_and_missing(jsonl, tmp_path):
    p = jsonl("out.jsonl", [
        {"item_id": "I0001", "label": "int_division"},
        {"item_id": "I0001", "label": "NONE"},
        {"item_id": "I0009", "label": "NONE"},
        {"item_id": "I0002", "label": "float_division"},
        "not json",
    ])  # fmt: skip
    result = ingest([p], ["I0001", "I0002", "I0003"], "B", tmp_path / "a.csv")
    assert result["labelled"] == 1
    assert result["missing"] == ["I0002", "I0003"]
    assert len(result["problems"]) == 4
    assert any("duplicate I0001" in x for x in result["problems"])
    assert any("unexpected item 'I0009'" in x for x in result["problems"])
    assert any("bad label 'float_division'" in x for x in result["problems"])
    assert any("not JSON" in x for x in result["problems"])
