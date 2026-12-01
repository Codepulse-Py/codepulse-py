"""Agreement between annotators A and B on the shared items, and its resolution (#11).

Following Hoq et al., κ is reported before and after a resolution round:

1. **Before.** A's and B's independent labels on the shared items.
2. **Discussion.** For each disagreement, each annotator sees the item, its own
   label and note, and the other's label and note. It then keeps or changes its
   label (``discussion_<annotator>.csv``). Both annotators are AI models, so the
   "discussion" is this exchange of notes.
3. **After.** κ on the labels after the discussion. Items agreed before keep
   their labels.
4. **Adjudication.** Items still in disagreement after the discussion are
   decided by the author (``adjudication.csv``). The final shared labels
   (``resolved_shared.csv``) are the agreed labels plus these decisions.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from sklearn.metrics import cohen_kappa_score

from annotation.codebook import LABELS
from annotation.packet import render

DISCUSSION_PROMPT = Path(__file__).with_name("ai_prompt_discussion.md")
MAIN_PROMPT = Path(__file__).with_name("ai_prompt.md")


def kappa(a: Sequence[str], b: Sequence[str]) -> float:
    """Cohen's κ; 1.0 when both raters use one identical label throughout."""
    if list(a) == list(b):
        return 1.0
    return float(cohen_kappa_score(list(a), list(b), labels=LABELS))


def per_class(a: Sequence[str], b: Sequence[str]) -> list[dict]:
    """One-vs-rest κ per label used by either rater, with each rater's count."""
    rows = []
    for label in LABELS:
        na, nb = sum(x == label for x in a), sum(x == label for x in b)
        if na == 0 and nb == 0:
            continue
        ya = [x == label for x in a]
        yb = [x == label for x in b]
        k = 1.0 if ya == yb else float(cohen_kappa_score(ya, yb))
        both = sum(x and y for x, y in zip(ya, yb, strict=True))
        rows.append({"label": label, "a": na, "b": nb, "both": both, "kappa": round(k, 3)})
    return rows


def summary(a: Mapping[str, str], b: Mapping[str, str], ids: Sequence[str]) -> dict:
    la, lb = [a[i] for i in ids], [b[i] for i in ids]
    agree = sum(x == y for x, y in zip(la, lb, strict=True))
    return {
        "items": len(ids),
        "agreement": round(agree / len(ids), 3),
        "kappa": round(kappa(la, lb), 3),
        "disagreements": len(ids) - agree,
        "per_class": per_class(la, lb),
    }


def disagreements(a: Mapping[str, str], b: Mapping[str, str], ids: Sequence[str]) -> list[str]:
    return [i for i in ids if a[i] != b[i]]


def after_discussion(before: Mapping[str, str], revised: Mapping[str, str]) -> dict[str, str]:
    """Labels after the discussion: the revised label where one was given."""
    return {i: revised.get(i, label) for i, label in before.items()}


def render_discussion(item: dict, own: tuple[str, str], other: tuple[str, str]) -> str:
    """An item for the discussion round: the item plus both labels and notes."""
    return (
        render(item)
        + "\n### Labels from the first round\n"
        + f"- **Your label:** `{own[0]}`. Your note: {own[1]}\n"
        + f"- **Other annotator's label:** `{other[0]}`. Their note: {other[1]}\n"
    )


def write_discussion_packet(
    items: list[dict],
    own: Mapping[str, tuple[str, str]],
    other: Mapping[str, tuple[str, str]],
    out: Path,
    annotator: str,
) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    ids = ", ".join(i["item_id"] for i in items)
    body = "\n---\n\n".join(
        render_discussion(i, own[i["item_id"]], other[i["item_id"]]) for i in items
    )
    out.write_text(
        f"{DISCUSSION_PROMPT.read_text()}\n\n{MAIN_PROMPT.read_text()}\n\n"
        f"# Items for discussion (annotator {annotator})\n\nItem ids: {ids}\n\n{body}"
    )
    return out


def final_labels(
    after_a: Mapping[str, str], after_b: Mapping[str, str], adjudicated: Mapping[str, str]
) -> dict[str, str]:
    """Agreed labels, plus the author's decision where A and B still differ."""
    out = {}
    for i, label in after_a.items():
        if label == after_b[i]:
            out[i] = label
        elif adjudicated.get(i) in LABELS:
            out[i] = adjudicated[i]
    return out
