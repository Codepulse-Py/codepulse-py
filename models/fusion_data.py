"""Fusion prompt format and JSONL instruction dataset (#14, §6.5).

Every labelled real item (#10–#12) becomes one chat example in three variants:

- ``fusion``: the code, the detector (AST) flags and the behaviour features;
- ``ast_only``: the code and flags, with no behaviour (§7.4 Stage B iii);
- ``behaviour_only``: the behaviour features alone (Stage B iv).

**What the model sees.** The prediction is made 30 s after the moment: at the
flag onset for candidates, at the window end for unflagged windows. That is the
horizon the annotators used. The prompt holds only information available by
then:

- the code at the moment, cut to the region around the flagged and recently
  edited lines;
- the change over the next 30 s, as a diff;
- the flags with their messages;
- two windows of behaviour features, written as labelled numbers:
  - the window containing the moment;
  - the window ending about 30 s later.

**No raw timestamps.** Durations appear as seconds since an event, never as
clock times. The edit/run trace text the annotators read is **not** included;
the model gets numbers, as §6.5 specifies.

**Target.** One line, ``label: <LABEL>``, where ``<LABEL>`` is one of the eight
codebook labels. Confidence is not trained as text. At inference it is the
softmax over the eight label continuations (``label_confidence``), which gives a
calibratable score instead of a generated number.

**Splits.** These follow the student-grouped five-fold CV (#74). Round *k* has:

- train: 2021, the folds other than *k* and *k* + 1;
- val: fold *k* + 1;
- test: fold *k*.

2019 is a separate held-out test (Stage C). Synthetic data never enters val or
test. The AI-written gate items (#88) have code but no recorded behaviour, so
they are offered only as an optional extra training file for ``ast_only``.
"""

from __future__ import annotations

import difflib
import json
import math

import pandas as pd

from annotation.codebook import CODEBOOK, LABELS

VARIANTS = ("fusion", "ast_only", "behaviour_only")
K = 5
CODE_CONTEXT = 15
MAX_CODE_LINES = 60
MAX_DIFF_LINES = 30

SYSTEM = (
    "You are an expert Python tutor. You watch a novice programmer in an introductory "
    "course and decide whether they are acting on one of seven Python misconceptions "
    "right now. Label a misconception only when the code pattern is present AND the "
    "student's behaviour shows they are reasoning with the wrong model; otherwise answer "
    "NONE. Answer with exactly one line: `label: <LABEL>`, where <LABEL> is one of: "
    + ", ".join(LABELS)
    + "."
)

# Behaviour features shown to the model, with readable names. Detector flags
# (flag_*, n_flags, flags_changed) belong to the AST block, never to behaviour.
BEHAVIOUR = {
    "n_edits": "edits",
    "n_inserts": "insertions",
    "n_deletes": "deletions",
    "n_replaces": "replacements",
    "chars_inserted": "characters inserted",
    "chars_deleted": "characters deleted",
    "deletion_ratio": "deletion ratio",
    "net_chars": "net characters",
    "edit_churn": "edit churn",
    "paste_count": "pastes",
    "paste_chars": "characters pasted",
    "reversal_cycles": "delete-retype reversals",
    "iei_mean_s": "mean gap between edits (s)",
    "iei_median_s": "median gap between edits (s)",
    "iei_std_s": "std of gaps between edits (s)",
    "longest_gap_s": "longest gap (s)",
    "pauses_2_10s": "pauses of 2-10 s",
    "pauses_over_10s": "pauses over 10 s",
    "secs_since_last_edit": "seconds since last edit",
    "jump_mean": "mean cursor jump (lines)",
    "jump_max": "largest cursor jump (lines)",
    "large_jumps": "large jumps",
    "lines_touched": "lines touched",
    "files_touched": "files touched",
    "state_burst_typing_s": "burst typing (s)",
    "state_typing_s": "typing (s)",
    "state_pause_s": "pausing (s)",
    "state_deep_thinking_s": "deep thinking (s)",
    "state_flailing_s": "flailing (s)",
    "state_pasting_s": "pasting (s)",
    "state_running_s": "running (s)",
    "n_runs": "runs",
    "secs_since_last_run": "seconds since last run",
    "run_errors": "runs that raised an error",
    "runs_terminated": "runs stopped by the student",
    "err_syntax": "SyntaxError/IndentationError",
    "err_name": "NameError",
    "err_unbound_local": "UnboundLocalError",
    "err_type": "TypeError",
    "err_attribute": "AttributeError",
    "err_index_key": "IndexError/KeyError",
    "err_value": "ValueError",
    "err_other": "other errors",
    "parses": "code parses (1/0)",
    "unparseable_share": "share of time unparseable",
    "ast_nodes": "AST nodes",
    "n_functions": "functions",
    "n_classes": "classes",
    "n_loops": "loops",
    "n_branches": "branches",
}


def _num(v) -> str | None:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    v = float(v)
    return str(int(v)) if v.is_integer() else f"{v:.2f}"


def behaviour_block(at: dict, post: dict) -> str:
    """Labelled numbers for the two windows; windows with no events are stated as such."""
    lines = []
    for title, w in (("Window at the moment (30 s)", at),
                     ("Window ending 30 s later (30 s)", post)):  # fmt: skip
        vals = [(name, _num(w.get(col))) for col, name in BEHAVIOUR.items()]
        vals = [(n, v) for n, v in vals if v is not None]
        lines.append(f"{title}:")
        lines += [f"- {n}: {v}" for n, v in vals] if vals else ["- no activity recorded"]
    return "\n".join(lines)


def code_block(code: str, flagged: list[dict]) -> str:
    """The code near the flagged lines (whole file if short), numbered; flagged lines ``>>``."""
    lines = code.split("\n")
    marked = {ln for f in flagged for ln in range(f["line"], f["end_line"] + 1)}
    if len(lines) <= MAX_CODE_LINES or not marked:
        keep = set(range(1, min(len(lines), MAX_CODE_LINES) + 1)) if not marked else set()
        if not keep:
            keep = set(range(1, len(lines) + 1))
    else:
        keep = set()
        for m in marked:
            keep.update(range(max(1, m - CODE_CONTEXT), min(len(lines), m + CODE_CONTEXT) + 1))
    out, last = [], 0
    for n in sorted(keep):
        if n > last + 1:
            out.append("...")
        out.append(f"{'>>' if n in marked else '  '}{n:4} | {lines[n - 1]}")
        last = n
    if last < len(lines):
        out.append("...")
    return "\n".join(out)


def diff_block(before: str, after: str) -> str:
    d = list(difflib.unified_diff(before.split("\n"), after.split("\n"), n=1, lineterm=""))[2:]
    if not d:
        return "(no change)"
    return "\n".join(d[:MAX_DIFF_LINES] + (["..."] if len(d) > MAX_DIFF_LINES else []))


def flags_block(item: dict) -> str:
    if not item["flagged"]:
        return "No detector flag."
    name = CODEBOOK[item["detector"]][0]
    return "\n".join(
        f"- {name} ({item['detector']}), line {f['line']}: {f['message']}" for f in item["flagged"]
    )


def prompt(item: dict, at: dict, post: dict, variant: str) -> str:
    parts = []
    if variant in ("fusion", "ast_only"):
        parts += [
            f"File: {item['file']}",
            "Code at the moment (>> = flagged line):\n" + code_block(item["code"], item["flagged"]),
            "Change over the next 30 s:\n" + diff_block(item["code"], item["code_after_30s"]),
            "Detector flags:\n" + flags_block(item),
        ]
    if variant in ("fusion", "behaviour_only"):
        parts.append("Behaviour:\n" + behaviour_block(at, post))
    parts.append("Which label applies?")
    return "\n\n".join(parts)


def example(item: dict, at: dict, post: dict, label: str, variant: str) -> dict:
    return {
        "id": item["item_id"],
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": prompt(item, at, post, variant)},
            {"role": "assistant", "content": f"label: {label}"},
        ],
        "label": label,
    }


def splits(fold: pd.Series, cohort: pd.Series, k: int) -> dict[str, pd.Series]:
    """Boolean masks for round k: train / val / test (2021) and heldout_2019."""
    f = pd.to_numeric(fold, errors="coerce")
    is21 = cohort.astype(str) == "2021"
    tune = (k + 1) % K
    return {
        "train": is21 & ~f.isin([k, tune]),
        "val": is21 & (f == tune),
        "test": is21 & (f == k),
        "heldout_2019": cohort.astype(str) == "2019",
    }


def write_jsonl(path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
