"""Text packets of items for AI annotators, and ingestion of their labels.

Every AI annotator gets the same instructions (``annotation/ai_prompt.md``) and the
same rendering of each item, so their agreement measures how consistently the
codebook is applied, not differences in what they were shown. A packet never
contains another annotator's labels.

An item is rendered compactly: the code lines around the flagged lines and the
lines edited within ±30 s (12 lines of context, gaps elided), a diff of what
changed in the next 30 s, and the trace of edits and runs.
"""

from __future__ import annotations

import csv
import difflib
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from annotation.codebook import CODEBOOK, LABELS

PROMPT = Path(__file__).with_name("ai_prompt.md")
CONTEXT = 12


def prompt_sha256(prompt: Path = PROMPT) -> str:
    return hashlib.sha256(prompt.read_bytes()).hexdigest()


def _windowed(code: str, focus: set[int], marked: set[int]) -> str:
    """Lines within CONTEXT of ``focus`` (gaps elided); ``marked`` lines get ``>>``."""
    lines = code.split("\n")
    if not focus:
        focus = {len(lines)}
    keep = set()
    for f in focus:
        keep.update(range(max(1, f - CONTEXT), min(len(lines), f + CONTEXT) + 1))
    out, last = [], 0
    for n in sorted(keep):
        if n > last + 1:
            out.append("        ...")
        mark = ">>" if n in marked else "  "
        out.append(f"{mark}{n:5} | {lines[n - 1]}")
        last = n
    if last < len(lines):
        out.append("        ...")
    return "\n".join(out)


def render(item: dict, show_cohort: bool = True) -> str:
    flagged = {ln for f in item["flagged"] for ln in range(f["line"], f["end_line"] + 1)}
    edited = {s["line"] for s in item["trace"] if s["line"] and s["file"] == item["file"]}
    head = (
        f"Candidate: {CODEBOOK[item['detector']][0]} ({item['detector']}). Detector: "
        + (
            "; ".join(f"line {f['line']}: {f['message']}" for f in item["flagged"])
            or "flag not visible in this exact state"
        )
        if item["kind"] == "candidate"
        else "Random moment (no detector flag)."
    )
    code = item["code"]
    marked = _windowed(code, flagged | edited, flagged) if code else "(file empty)"
    diff = "\n".join(
        difflib.unified_diff(
            code.split("\n"), item["code_after_30s"].split("\n"),
            "at this moment", "30 s later", n=2, lineterm="",
        )
    ) or "(no change)"  # fmt: skip
    trace = "\n".join(
        f"{s['t']:+7.1f} s  {s['what']}" + (f"  [{s['file']}]" if s["file"] != item["file"] else "")
        for s in item["trace"]
    ) or "(no edits or runs)"  # fmt: skip
    return (
        f"## Item {item['item_id']}\n\n{head}\nFile: {item['file']}"
        + (f" ({item['cohort']} cohort)" if show_cohort else "")
        + "\n\n"
        f"### Code at this moment (>> = flagged line)\n```\n{marked}\n```\n\n"
        f"### What changed in the next 30 s\n```diff\n{diff}\n```\n\n"
        f"### Edits and runs (0 s = this moment)\n```\n{trace}\n```\n"
    )


def write_packets(
    items: list[dict],
    out_dir: Path,
    annotator: str,
    batch_size: int,
    show_cohort: bool = True,
    prompt: Path = PROMPT,
) -> list[Path]:
    """Batches of rendered items, each headed by the shared instructions."""
    out_dir.mkdir(parents=True, exist_ok=True)
    instructions = prompt.read_text()
    paths = []
    for b, start in enumerate(range(0, len(items), batch_size), start=1):
        chunk = items[start : start + batch_size]
        ids = ", ".join(i["item_id"] for i in chunk)
        body = "\n---\n\n".join(render(i, show_cohort) for i in chunk)
        path = out_dir / f"batch_{b:02d}.md"
        header = f"# Items (batch {b}, annotator {annotator})\n\nItem ids: {ids}"
        path.write_text(f"{instructions}\n\n{header}\n\n{body}")
        paths.append(path)
    return paths


FIELDS = ["item_id", "label", "note", "annotator", "labelled_at"]


def ingest(jsonl_paths: list[Path], expected_ids: list[str], annotator: str, out_csv: Path) -> dict:
    """Validate AI annotator output (JSON Lines) and write annotations_<annotator>.csv."""
    rows, problems = {}, []
    for path in jsonl_paths:
        for n, line in enumerate(path.read_text().splitlines(), start=1):
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                problems.append(f"{path.name}:{n}: not JSON")
                continue
            if r.get("item_id") not in expected_ids:
                problems.append(f"{path.name}:{n}: unexpected item {r.get('item_id')!r}")
            elif r.get("label") not in LABELS:
                problems.append(f"{path.name}:{n}: bad label {r.get('label')!r}")
            elif r["item_id"] in rows:
                problems.append(f"{path.name}:{n}: duplicate {r['item_id']}")
            else:
                rows[r["item_id"]] = r
    missing = [i for i in expected_ids if i not in rows]
    stamp = datetime.now(UTC).isoformat(timespec="seconds")
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", newline="") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        for i in expected_ids:
            if i in rows:
                note = rows[i].get("note", "")
                w.writerow({"item_id": i, "label": rows[i]["label"], "note": note,
                            "annotator": annotator, "labelled_at": stamp})  # fmt: skip
    return {"labelled": len(rows), "missing": missing, "problems": problems}
