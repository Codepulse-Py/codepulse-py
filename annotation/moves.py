"""Did the student try one statement at several depths? (indentation scope)

The trace says "typed '\\t' at line 38". Whether a student tries the same ``break`` in one block
after another only shows when the code at each run is compared. A statement keeps its identity
while its text stays the same, also if it is deleted and typed again.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher

TAB = 4  # as wide as the editor shows it
TRIED = 2  # depths at which a statement ran before it counts as trial and error


@dataclass
class Statement:
    text: str
    depths: list[int | None] = field(default_factory=list)  # one for each state, None: absent


def _lines(code: str) -> list[tuple[int, str]]:
    """(width of the indentation, text) of every line with code."""
    out = []
    for raw in code.split("\n"):
        text = raw.strip()
        if text and not text.startswith("#"):
            line = raw.expandtabs(TAB)
            out.append((len(line) - len(line.lstrip()), text))
    return out


def statements(codes: list[str]) -> list[Statement]:
    """Every statement of the states, followed from one state to the next."""
    every: list[Statement] = []
    now: list[Statement] = []
    gone: dict[str, Statement] = {}
    for n, code in enumerate(codes):
        lines = _lines(code)
        match = SequenceMatcher(None, [s.text for s in now], [t for _, t in lines], False)
        here: list[Statement | None] = [None] * len(lines)
        for i, j, size in match.get_matching_blocks():
            here[j : j + size] = now[i : i + size]
        kept = {id(s) for s in here if s}
        gone |= {s.text: s for s in now if id(s) not in kept}
        for j, (_, text) in enumerate(lines):
            if here[j] is None:
                here[j] = gone.pop(text, None)
            if here[j] is None:
                here[j] = Statement(text, [None] * n)
                every.append(here[j])
        for s, (width, _) in zip(here, lines, strict=True):
            s.depths.append(width)
        now = here
        for s in every:
            s.depths += [None] * (n + 1 - len(s.depths))
    return every


def depths_tried(states: list[dict]) -> int:
    """At how many depths one statement stood when the program ran (``session_content`` states)."""
    ran = [n for n, s in enumerate(states) if s["what"].startswith("ran")]
    found = statements([s["code"] for s in states])
    return max((len({s.depths[n] for n in ran} - {None}) for s in found), default=0)
