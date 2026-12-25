"""Moments where a student's behaviour points to a misconception (label round 3).

The detectors (#6, #40) look at the code only, and every persistent candidate they found is
labelled. This miner starts from what the codebook asks for: an error that the wrong model
causes, or trial and error on the same line. It finds moments the detectors do not flag.

A cue is not a label. Each one goes to the annotators like any other candidate.
"""

from __future__ import annotations

import ast
import re
from collections import defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher

from replay.engine import FileState
from replay.progsnap import Event, parses

PAUSE_MS = 1_500  # a code state counts when the student stops typing this long, or runs
NEAR_MS = 60_000  # changes further apart are not one attempt; also one moment per class
TRIED = 2  # depths at which one statement ran
MOVED = 3  # more lines moved at once: a block was wrapped, not a statement placed

ERRORS = [
    ("int_division", "float_as_int", re.compile(
        r"'float' object cannot be interpreted as an integer|integer argument expected, got float"
        r"|non-int of type 'float'|indices must be integers.*not '?float|slice indices must be int"
        r"|non-integer (arg|stop|step)|(start|stop|step) must be a integer"
        r"|can.t multiply sequence by non-int of type .float")),
    ("global_local", "unbound_error", re.compile(
        r"referenced before assignment|cannot access local variable")),
    ("self_confusion", "argument_error", re.compile(
        r"required positional arguments?: 'self'|name 'self' is not defined"
        r"|takes (\d+) positional arguments? but (\d+) (was|were) given|takes no arguments")),
]  # fmt: skip

CODE = re.compile(r"\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|#.*")
SLASH = re.compile(r"(?<!/)/(?![/=])")
FLOOR = re.compile(r"//(?!=)")
IS = re.compile(r"\bis\b(?!\s+(?:not\s+)?(?:None|True|False)\b)")
COPY = re.compile(r"\[\s*:\s*\]|\.copy\(|deepcopy\(|\blist\(\s*\w+\s*\)")
DEFAULT = re.compile(r"\bdef\b.*=\s*(\[|\{|list\(|dict\(|set\()")
GLOBAL = re.compile(r"^\s*global\s+\w")


@dataclass(frozen=True)
class Cue:
    t: int
    file: str
    detector: str
    rule: str
    line: int


def bare(line: str) -> str:
    """The line without strings and comments."""
    return CODE.sub('""', line)


def _without(pattern: str, line: str) -> str:
    return re.sub(pattern, "", line).replace(" ", "")


def _compares(line: str) -> bool:
    """A real comparison with ``is``, not a sentence that contains the word."""
    try:
        ast.parse(line.strip().removeprefix("el").rstrip(":") + ":\n    pass")
    except (SyntaxError, ValueError):
        return False
    return bool(IS.search(line))


def _changed(old: str, new: str) -> str | None:
    """Which misconception's operator changed between two versions of one line."""
    a, b = bare(old), bare(new)
    if not a.strip() or not b.strip() or a.split() == b.split():
        return None
    if SLASH.search(a) or SLASH.search(b):
        floor = a.replace("//", "/") == b.replace("//", "/")
        cast = r"\b(int|round|float)\(|[()]"
        wrapped = _without(cast, a) == _without(cast, b) and (
            a.count("int(") != b.count("int(") or a.count("round(") != b.count("round(")
        )
        if floor or wrapped:
            return "int_division"
    if bool(IS.search(a)) != bool(IS.search(b)) and (_compares(a) or _compares(b)):
        op = r"\bis\s+not\b|\bis\b|==|!="
        if _without(op, a) == _without(op, b) and re.search(r"==|!=", a + b):
            return "identity_literal"
    own = r"\bself\b\s*[.,]?"
    if len(re.findall(own, a)) != len(re.findall(own, b)) and _without(own, a) == _without(own, b):
        return "self_confusion"
    if bool(COPY.search(a)) != bool(COPY.search(b)):
        plain = b if COPY.search(a) else a
        if re.search(r"=\s*[\w.]+\s*$", plain):
            return "aliasing"
    if bool(DEFAULT.search(a)) != bool(DEFAULT.search(b)):
        return "mutable_default"
    return None


def _pairs(old: list[str], new: list[str]) -> list[tuple[str, str, int]]:
    """Lines that were edited: (before, after, line number). "" when added or removed."""
    a = 0
    while a < min(len(old), len(new)) and old[a] == new[a]:
        a += 1
    b = 0
    while b < min(len(old), len(new)) - a and old[-1 - b] == new[-1 - b]:
        b += 1
    gone, came = old[a : len(old) - b], new[a : len(new) - b]
    if len(gone) > 40 or len(came) > 40:
        return []
    if len(gone) == len(came):
        return [(x, y, a + n + 1) for n, (x, y) in enumerate(zip(gone, came, strict=True))]
    out = []
    for op, i, j, k, m in SequenceMatcher(None, gone, came, False).get_opcodes():
        if op == "equal":
            continue
        for n in range(max(j - i, m - k)):
            x = gone[i + n] if i + n < j else ""
            y = came[k + n] if k + n < m else ""
            out.append((x, y, a + min(k + n, len(came)) + 1))
    return out


def _explains(detector: str, found: re.Match, message: str, code: str) -> bool:
    """Whether the code can have the pattern behind this error."""
    if detector == "int_division":
        return bool(SLASH.search(bare(code)))
    if detector == "global_local":  # the name must also be assigned at module level
        name = re.search(r"variable '(\w+)'", message)
        return bool(name and re.search(rf"^{name[1]}\s*(,|[-+*/]?=(?!=))", code, re.M))
    if "class " not in code:
        return False
    takes, given = found.group(1), found.group(2)  # a missing self is one argument too many
    called = re.search(r"(\w+)\(\) (missing|takes)", message)
    if called and not re.search(rf"\bdef\s+{called[1]}\b", code) and called[1] != "__init__":
        return False
    return takes is None or int(given) == int(takes) + 1


def same_file(shown: str, raised: str) -> bool:
    return re.split(r"[/\\]", shown)[-1].lower() == raised.lower()


def _depth(line: str) -> int:
    wide = line.expandtabs(4)
    return len(wide) - len(wide.lstrip())


def session_cues(events: list[Event], errors: dict[int, str]) -> list[Cue]:
    """Every cue of one session. ``errors`` has the error message of each failed run."""
    files: dict[str, FileState] = {}
    last: dict[str, list[str]] = {}
    ran: dict[str, dict[str, list[tuple[int, int, int]]]] = defaultdict(lambda: defaultdict(list))
    touched: dict[str, dict[str, int]] = defaultdict(dict)  # statement -> when it was moved
    found: list[Cue] = []

    def look(name: str, t: int) -> None:
        now = files[name].text.split("\n")
        before = last.get(name)
        last[name] = now
        if before is None or before == now:
            return
        pairs = _pairs(before, now)
        moved = [y for x, y, _ in pairs
                 if x.strip() and x.strip() == y.strip() and _depth(x) != _depth(y)]  # fmt: skip
        if len(moved) <= MOVED:
            touched[name] |= {y.strip(): t for y in moved}
        for x, y, line in pairs:
            which = _changed(x, y) if x.strip() and y.strip() else None
            if which:
                found.append(Cue(t, name, which, "operator_changed", line))
            if bool(GLOBAL.match(x)) != bool(GLOBAL.match(y)):
                found.append(Cue(t, name, "global_local", "global_changed", line))

    for n, e in enumerate(events):
        if e.kind == "edit":
            files.setdefault(e.file, FileState()).apply(e.edit)
            nxt = events[n + 1] if n + 1 < len(events) else None
            if nxt is None or nxt.timestamp - e.timestamp >= PAUSE_MS or nxt.kind != "edit":
                look(e.file, e.timestamp)
        elif e.kind == "checkpoint":
            files.setdefault(e.file, FileState()).checkpoint(e.checkpoint)
            last[e.file] = files[e.file].text.split("\n")
        elif e.kind == "run" and e.file in files:
            code, message = files[e.file].text, errors.get(e.timestamp, "")
            # Code that does not parse cannot raise these: the student ran another file.
            where = re.search(r" of (\S+)$", message)  # 2021 names the file of the error
            here = message and parses(code) and (not where or same_file(e.file, where[1]))
            for detector, rule, pattern in ERRORS if here else []:
                hit = pattern.search(message)
                if hit and _explains(detector, hit, message, code):
                    at = re.search(r"on line (\d+)", message)
                    line = int(at.group(1)) if at else 0
                    found.append(Cue(e.timestamp, e.file, detector, rule, line))
            lines = code.split("\n")
            count = defaultdict(int)
            for x in lines:
                count[x.strip()] += 1
            for i, x in enumerate(lines, start=1):
                text = x.strip()
                if not text or text.startswith("#") or count[text] > 1:
                    continue
                seen = ran[e.file][text]
                moved = touched[e.file].get(text)
                if moved is not None and seen and seen[-1][1] != _depth(x):
                    near = {d for t, d, _ in seen if e.timestamp - t <= NEAR_MS}
                    if len(near | {_depth(x)}) >= TRIED:
                        found.append(Cue(moved, e.file, "indentation_scope", "ran_at_depths", i))
                seen.append((e.timestamp, _depth(x), i))
    return found


def merge(cues: list[Cue]) -> list[tuple[Cue, int]]:
    """One moment per class and file within ``NEAR_MS``: the first cue, and how many it stands for.

    Errors come first: the 30 s after an error show the reaction to it."""
    out: list[tuple[Cue, int]] = []
    groups: dict[tuple[str, str], list[Cue]] = defaultdict(list)
    for c in sorted(cues, key=lambda c: c.t):
        groups[(c.file, c.detector)].append(c)
    for group in groups.values():
        while group:
            head = [c for c in group if c.t - group[0].t <= NEAR_MS]
            group = group[len(head) :]
            best = next((c for c in head if c.rule.endswith("error") or c.rule == "float_as_int"),
                        head[0])  # fmt: skip
            out.append((best, len(head)))
    return sorted(out, key=lambda x: x[0].t)
