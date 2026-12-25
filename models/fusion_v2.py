"""Fusion prompt v2: the model sees what the annotators saw.

The v1 prompt (``models.fusion_data``) describes behaviour with about 100 numbers. The labels,
however, were decided on the *order* of edits and runs ("typed / 2, TypeError, wrapped it in
int(), ran again"), which numbers cannot show. v2 replaces them with the edit and run trace.

It holds nothing later than the decision time (30 s after the moment), and not the cohort.
"""

from __future__ import annotations

from annotation.codebook import CODEBOOK, LABELS
from annotation.packet import render

RULES = "\n".join(
    f"- {label} ({name}): {when}. NONE instead: {unless[0].lower()}{unless[1:]}."
    for label, (name, when, unless) in CODEBOOK.items()
)
SYSTEM = (
    "You are an expert Python tutor. A detector found a code pattern in a novice's program. "
    "From the code and the student's edits and runs, 30 s before to 30 s after the moment, decide "
    "whether the student is acting on a misconception.\n\n"
    "Choose a misconception only if the pattern is present AND an edit or a run shows the wrong "
    "model: an error that the pattern causes, or trial and error on it. Choose NONE if the "
    "pattern was only typed, was fixed at once, ran without a reaction, or if the errors have "
    f"another cause.\n\n{RULES}\n\n"
    "Answer with exactly one line: `label: <LABEL>`, where <LABEL> is one of: "
    + ", ".join(LABELS)
    + "."
)


def prompt(item: dict) -> str:
    body = render(item, show_cohort=False).split("\n", 2)[2]  # without the item's id
    return f"{body.strip()}\n\nWhich label applies?"


def example(item: dict, label: str) -> dict:
    if label not in LABELS:
        raise ValueError(label)
    return {
        "id": item["item_id"],
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": prompt(item)},
            {"role": "assistant", "content": f"label: {label}"},
        ],
        "label": label,
    }
