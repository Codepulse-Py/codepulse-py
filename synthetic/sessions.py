"""Simulated student sessions for training the fusion classifier (fine-tune v2).

A simulated student types a CS1 program (``synthetic.scenarios``) key by key, runs it, and reacts.
Everything after that is the project's own code or real Python:

- **runs** are executed, so an error is the one Python really raises;
- the **moment** is where the real detector first sees the pattern, and stays or is run;
- the **trace** is built from the keystrokes by the code that built it for the annotators.

**The label comes from what happened**, not from the intention of the script. ``judge`` applies
the codebook's rule (pattern AND a behavioural or outcome indicator within 30 s) to the actions
in the window. Sessions that are neither clearly one nor the other are dropped.

Training only: a synthetic session is never in a validation or test set of real data.
"""

from __future__ import annotations

import functools
import random
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from string import Template
from types import SimpleNamespace

from annotation.codebook import NONE
from annotation.content import CONTEXT_MS, trace
from detectors import analyse
from replay.engine import Edit
from replay.progsnap import Event
from synthetic.scenarios import PROGRAMS, Program

PERSIST_MS = 10_000
RUN_LIMIT_S = 2.0
FILES = ["task0.py", "task1.py", "task2.py", "Task1.py", "main.py", "lab.py", "program.py"]
# Errors that the pattern itself causes, per class.
OWN_ERRORS = {
    "int_division": {"TypeError"},
    "self_confusion": {"TypeError", "NameError", "AttributeError"},
    "global_local": {"UnboundLocalError", "NameError"},
}
EXTRAS = [
    'def showTitle():\n    print("=" * 20)\n    print("Lab program")\n    print("=" * 20)\n',
    "def average(a, b):\n    return (a + b) / 2\n",
    "def isEven(k):\n    return k % 2 == 0\n",
    'PI = 3.14159\nradius = 4\nprint("Circle:", PI * radius ** 2)\n',
    "import math\nprint(math.sqrt(16))\n",
    'months = ["Jan", "Feb", "Mar"]\nfor m in months:\n    print(m)\n',
    'price = 12.5\ntax = price * 0.07\nprint("With tax:", price + tax)\n',
    'def welcome(user):\n    print("Hello,", user)\n\nwelcome("student")\n',
]
HEADERS = [
    "", "", "# {n}\n# CS1 lab\n\n", "'''\nProgram {k}\nSteps:\n1. read the task\n2. write the "
    "code\n3. test it\n'''\n\n", "# Assignment {k}\n\n", "#{n}\n#Assn {k}\n#Section 2\n\n",
]  # fmt: skip
MORE = [
    "print(\"finished\")\n", "x = 5\ny = 7\nprint(x + y)\n", "name = \"Kim\"\n", "answer = 42\n",
    "for z in range(3):\n    print(z)\n", "def square(a):\n    return a * a\n", "print()\n",
    "limit = 10\nif limit > 5:\n    print(\"big\")\n", "colors = [\"red\", \"green\"]\n",
    "print(\"-\" * 10)\n", "def main():\n    print(\"in main\")\n", "import time\n",
]  # fmt: skip
NOTES = ["# test this", "# TODO", "# works?", "# loop part", "# main part", "#check the output",
         "# print the answer", "# step 2"]  # fmt: skip


@functools.cache
def outcome(code: str) -> tuple[bool, bool, str]:
    """(errored, stopped by the student, exception type) of really running ``code``."""
    with tempfile.TemporaryDirectory() as d:
        try:
            r = subprocess.run(
                [sys.executable, "-I", "-W", "ignore", "-c", code],
                capture_output=True, text=True, timeout=RUN_LIMIT_S, cwd=d,
            )  # fmt: skip
        except subprocess.TimeoutExpired:
            return False, True, ""
    if r.returncode == 0:
        return False, False, ""
    found = re.findall(r"^(\w+(?:Error|Exception))\b", r.stderr, re.M)
    return True, False, found[-1] if found else ""


@dataclass
class Act:
    t: int
    kind: str  # "state" | "run" | "paste"
    state: str
    error: str = ""


class Student:
    """Types into one file. Time is in ms; ``acts`` says what was done, for ``judge``."""

    def __init__(self, program: Program, rng: random.Random):
        self.rng, self.program = rng, program
        self.names = {k: rng.choice(v) for k, v in program.names.items()}
        self.file = rng.choice(FILES)
        self.t, self.text, self.state = 1_600_000_000_000, "", "blank"
        self.events: list[Event] = []
        self.runs: dict[int, SimpleNamespace] = {}
        self.acts: list[Act] = []
        self.key_ms = rng.choice([90, 130, 180, 260])
        header = rng.choice(HEADERS).format(n="@" * rng.randint(6, 14), k=rng.randint(4, 12))
        extras = rng.sample(EXTRAS, rng.choice([0, 0, 1, 1, 2, 3]))
        cut = rng.randint(0, len(extras))
        self.before = header + "".join(e + "\n" for e in extras[:cut])
        self.after = "".join("\n" + e for e in extras[cut:])
        self.tabs = rng.random() < 0.2
        self.note = ""  # a comment line at the end of the file
        self.more = ""  # code that is written after the pattern
        self.bug = ""  # a line at the top that fails for another reason

    def render(self, state: str) -> str:
        s = self.program.source
        for k, v in self.program.states[state].items():
            s = s.replace(f"<{k}>", v)
        s = Template(s).substitute(self.names)
        text = self.bug + self.before + s + self.after + self.more + self.note
        return text.replace("    ", "\t") if self.tabs else text

    def _edit(self, offset: int, insert: str = "", delete: str = "") -> None:
        n = len(self.events) + 1
        self.events.append(Event(n, self.t, self.file, "edit", Edit(n, offset, insert, delete)))
        self.text = self.text[:offset] + insert + self.text[offset + len(delete) :]

    def _tick(self) -> None:
        r = self.rng
        self.t += int(r.gauss(self.key_ms, self.key_ms / 4)) if r.random() < 0.95 else (
            r.randint(400, 1900))  # fmt: skip
        self.t = max(self.t, self.events[-1].timestamp + 15 if self.events else 0)

    def write(self, new: str, paste: bool = False) -> None:
        """Change the file to ``new`` as one edit: delete what differs, type the rest."""
        old = self.text
        a = 0
        while a < min(len(old), len(new)) and old[a] == new[a]:
            a += 1
        b = 0
        while b < min(len(old), len(new)) - a and old[-1 - b] == new[-1 - b]:
            b += 1
        gone, typed = old[a : len(old) - b], new[a : len(new) - b]
        if paste:
            self._tick()
            self._edit(a, typed, gone)
            return
        if len(gone) > 12 or (gone and self.rng.random() < 0.3):  # selected, then deleted
            self._tick()
            self._edit(a, "", gone)
        else:
            for i in range(len(gone) - 1, -1, -1):
                self._tick()
                self._edit(a + i, "", gone[i])
        i = 0
        while i < len(typed):
            if typed[i : i + 4] == "    ":  # the Tab key
                chunk = "    "
            else:
                chunk = typed[i]
                if chunk.isalpha() and self.rng.random() < 0.015:  # a typo, noticed at once
                    self._tick()
                    self._edit(a + i, self.rng.choice("aeiostrn"))
                    self._tick()
                    self._edit(a + i, "", self.text[a + i])
            self._tick()
            self._edit(a + i, chunk)
            i += len(chunk)

    def go(self, state: str, paste: bool = False) -> None:
        self.state = state
        began = self.t
        self.write(self.render(state), paste)
        self.acts.append(Act(max(began, self.t), "paste" if paste else "state", state))

    def think(self, lo: float, hi: float) -> None:
        self.t += int(self.rng.uniform(lo, hi) * 1000)

    def run(self) -> str:
        errored, stopped, error = outcome(self.text.replace("\t", "    "))
        self.events.append(Event(len(self.events) + 1, self.t, self.file, "run"))
        self.runs[self.t] = SimpleNamespace(errored=errored, terminated=stopped, error_type=error)
        # An error on the student's other mistake says nothing about the pattern.
        shown = "stopped" if stopped else f"other {error}" if error and self.bug else error
        self.acts.append(Act(self.t, "run", self.state, shown))
        self.t += self.rng.randint(300, 2500)
        return error

    def elsewhere(self) -> None:
        """Work that has nothing to do with the pattern."""
        r = self.rng
        what = r.random()
        if what < 0.2:
            self.note = f"\n{r.choice(NOTES)}" if not self.note or r.random() < 0.5 else ""
        elif what < 0.75 or not self.names:
            self.more = self.more + "\n" + r.choice(MORE) if len(self.more) < 80 else ""
        elif self.bug and what < 0.85:
            self.bug = r.choice([b for b in BUGS if b != self.bug])
        elif self.after or self.before:  # change a message or a number in the other code
            part = "after" if self.after else "before"
            old = getattr(self, part)
            swaps = [
                ("Lab program", "My program"),
                ("20", "25"),
                ("Circle:", "Area is"),
                ("4", "5"),
                ("With tax:", "Total"),
                ("Hello,", "Hi"),
                ("16", "25"),
                ("lab", "Lab"),
            ]
            for a, b in r.sample(swaps, len(swaps)):
                if a in old:
                    setattr(self, part, old.replace(a, b, 1))
                    break
        self.write(self.render(self.state))


def _pick(s: Student, *prefixes: str) -> str:
    names = [n for n in s.program.states if n.startswith(prefixes) and n != s.state]
    return s.rng.choice(names) if names else s.state


def _trial(s: Student) -> None:
    """Runs and changes things because the result is not what the wrong model says."""
    r = s.rng
    s.think(0.8, 6)
    s.run()
    for _ in range(r.choice([0, 1, 1, 2, 2, 3])):
        s.think(2, 9)
        s.go(_pick(s, "wrong", "look", "bad") if r.random() < 0.75 else _pick(s, "good"))
        if r.random() < 0.9:
            s.think(0.5, 4)
            s.run()
    if r.random() < 0.45:
        s.think(2, 8)
        s.go(_pick(s, "good"))
        if r.random() < 0.6:
            s.think(0.5, 3)
            s.run()


def _slip(s: Student) -> None:
    s.think(8, 20)
    s.go(_pick(s, "good"))
    if s.rng.random() < 0.6:
        s.think(1, 12)
        s.run()


def _draft(s: Student) -> None:
    """The pattern is written, and nothing is run."""
    for _ in range(s.rng.choice([0, 1, 2, 3])):
        s.think(1, 9)
        s.elsewhere()


def _no_reaction(s: Student) -> None:
    """The program runs, and the student goes on with something else."""
    for _ in range(s.rng.choice([1, 1, 2])):
        s.think(1, 8)
        s.run()
        s.think(1, 7)
        s.elsewhere()


def _other_bug(s: Student) -> None:
    """Runs fail for a reason that has nothing to do with the pattern."""
    s.think(0.5, 5)
    s.run()
    for _ in range(s.rng.choice([1, 2])):
        s.think(2, 7)
        s.elsewhere()
        s.think(0.5, 4)
        s.run()


def _presence(s: Student) -> None:
    """Adds, removes and adds the same statement: whether it is there, not where it belongs."""
    for state in s.rng.choice([["blank"], ["blank", "bad"], ["blank", "bad", "blank"]]):
        s.think(1, 6)
        s.run()
        s.think(1, 5)
        s.go(s.first if state == "bad" else state)


def _one_change(s: Student) -> None:
    s.think(1, 6)
    s.go(_pick(s, "good", "wrong"))
    s.think(1, 6)
    s.run()


BUGS = ["pritn(\"start\")\n", "print(\"Start\" + 5)\n", "print(int(\"four\"))\n",
        "print(\"start\"\n", "import maths\n", "print(undefined)\n"]  # fmt: skip


def simulate(detector: str, behaviour: str, rng: random.Random) -> Student:
    program = rng.choice(PROGRAMS[detector])
    s = Student(program, rng)
    if behaviour == "other_bug":
        s.bug = rng.choice(BUGS)
    s.text = s.render("blank")  # there before the window
    s.start = s.text
    s.think(0, 2)
    for _ in range(rng.choice([0, 1, 1, 2])):  # what came before
        if rng.random() < 0.35:
            s.run()
        else:
            s.elsewhere()
        s.think(0.5, 7)
    if behaviour == "trial" and rng.random() < 0.3:  # an earlier attempt
        s.go(_pick(s, "wrong", "good"))
        s.think(0.5, 4)
        s.run()
        s.think(1, 6)
    paste = behaviour in ("draft", "no_reaction", "trial") and rng.random() < 0.12
    s.go(_pick(s, "bad"), paste)
    s.first = s.state
    {"trial": _trial, "slip": _slip, "draft": _draft, "no_reaction": _no_reaction,
     "other_bug": _other_bug, "one_change": _one_change,
     "presence": _presence}[behaviour](s)  # fmt: skip
    s.think(12, 40)
    return s


def judge(detector: str, acts: list[Act], anchor: int, never: bool = False) -> str | None:
    """The codebook's rule on what was done within 30 s of the moment. None if it is not clear."""
    if never:
        return NONE
    near = [a for a in acts if abs(a.t - anchor) <= CONTEXT_MS]
    runs = [a for a in near if a.kind == "run" and a.t >= anchor]
    own = [a for a in runs if a.error in OWN_ERRORS.get(detector, ()) and a.state[:4] != "good"]
    changes = [a for a in near if a.kind == "state" and a.t > anchor]
    first_run = runs[0].t if runs else None
    reacted = [a for a in changes if first_run is not None and a.t > first_run]
    ran_bad = any(a.state.startswith(("bad", "look")) for a in runs)
    if detector in OWN_ERRORS:
        if own:
            return detector
        if detector == "global_local" and ran_bad and reacted:
            return detector if any(not a.state.startswith("good") for a in reacted) else None
        return NONE if len(changes) <= 1 and not (ran_bad and reacted) else None
    if detector == "indentation_scope":
        if {a.state for a in changes} <= {"blank", "bad"} and changes:
            return NONE  # added and removed, never moved
        moved = {a.state for a in near if a.kind == "state" and a.t >= anchor - 1}
        if len(changes) >= 2 and len(moved) >= 2 and len(runs) >= 2:
            return detector
        return NONE if len(changes) <= 1 else None
    if detector == "identity_literal":
        if len(changes) >= 2 and runs:
            return detector
        return NONE if len(changes) <= 1 and not (reacted and len(runs) > 1) else None
    # Mutable default and aliasing: the result is looked at, then the code is changed.
    if ran_bad and reacted:
        return detector
    return NONE if not (ran_bad and len(runs) > 1) else None


def moments(s: Student, detector: str) -> tuple[list[int], dict[int, int]]:
    """When the detector's pattern appears and persists, and each edit's line number."""
    text, seen, start, found, lines = s.start, False, 0, [], {}
    run_times = [t for t in s.runs]
    for e in s.events:
        if e.kind != "edit":
            continue
        lines[id(e)] = text.count("\n", 0, e.edit.offset) + 1
        text = text[: e.edit.offset] + e.edit.insert + text[e.edit.offset + len(e.edit.delete) :]
        now = analyse(text, only=[detector])
        if not now.parsed:
            continue  # the last state that parsed counts, as in mining
        has = bool(now.findings)
        if has and not seen:
            start = e.timestamp
        if seen and not has:
            found.append((start, e.timestamp))
        seen = has
    if seen:
        found.append((start, s.t))
    keep = [a for a, b in found if b - a >= PERSIST_MS or any(a <= t <= b for t in run_times)]
    return keep, lines


def _text_at(s: Student, t: int) -> str:
    text = s.start
    for e in s.events:
        if e.timestamp > t:
            break
        if e.kind == "edit":
            o = e.edit.offset
            text = text[:o] + e.edit.insert + text[o + len(e.edit.delete) :]
    return text


def item(detector: str, behaviour: str, seed: int) -> dict | None:
    """One labelled example in the annotators' item format, or None if it is not usable."""
    rng = random.Random(f"{detector}/{behaviour}/{seed}")
    s = simulate(detector, behaviour, rng)
    at, lines = moments(s, detector)
    if not at:
        return None
    anchor = rng.choice(at)
    label = judge(detector, s.acts, anchor, s.program.never)
    if label is None:
        return None
    code = _text_at(s, anchor)
    flagged = [
        {"line": f.line, "end_line": f.end_line, "message": f.message, "rule": f.rule}
        for f in analyse(code, only=[detector]).findings
    ]
    if not flagged:
        return None
    return {
        "item_id": f"V{seed:05d}", "kind": "candidate", "cohort": "synthetic", "file": s.file,
        "detector": detector, "rule": flagged[0]["rule"], "code": code,
        "code_after_30s": _text_at(s, anchor + CONTEXT_MS), "flagged": flagged,
        "trace": trace(s.events, anchor, s.runs, lines), "label": label, "behaviour": behaviour,
    }  # fmt: skip


BEHAVIOURS = ["trial", "trial", "trial", "slip", "draft", "no_reaction", "other_bug", "one_change"]


def _sessions(detector: str, per_class: int, seed: int) -> list[dict]:
    ways = BEHAVIOURS + (["presence"] if detector == "indentation_scope" else [])
    want, seen, out, n = {detector: per_class, NONE: per_class}, set(), [], 0
    while any(want.values()):
        n += 1
        if n > 60 * per_class:
            raise RuntimeError(f"{detector}: still missing {want}")
        got = item(detector, ways[n % len(ways)], seed * 1000 + n)
        if got is None or not want.get(got["label"]):
            continue
        key = (got["code"], str(got["trace"]))
        if key not in seen:
            seen.add(key)
            want[got["label"]] -= 1
            out.append(got)
    return out


def dataset(per_class: int | dict[str, int], seed: int = 1400, workers: int = 4) -> list[dict]:
    """Positives, and as many NONE, for every misconception, all different.

    ``per_class`` is one number for all, or a number for each class."""
    want = per_class if isinstance(per_class, dict) else dict.fromkeys(PROGRAMS, per_class)
    with ProcessPoolExecutor(workers) as pool:
        jobs = [pool.submit(_sessions, d, n, seed) for d, n in want.items()]
        found = [x for job in jobs for x in job.result()]
    return [{**x, "item_id": f"V{n:05d}"} for n, x in enumerate(found, start=1)]
