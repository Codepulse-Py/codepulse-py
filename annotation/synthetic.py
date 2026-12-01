"""AI-generated synthetic annotation items, for classes below the 50-case gate.

Method change approved by the supervisor (see ``docs/synthetic_annotation.md``):
a misconception may reach the gate with **real + synthetic** cases. The two are
always reported separately.

Each synthetic item is a short CS1-style program with a ±30 s edit and run
trace, in the same format as real items. Two kinds of scenario are generated:

- **positive**: the misconception's structural pattern plus a behavioural or
  outcome indicator, written to meet the codebook rule. The intended label is
  the misconception.
- **slip**: the same pattern, corrected within seconds without a run. The
  intended label is NONE. Slips stop an annotator from assuming that every
  synthetic-looking item is positive.

The items were written by an AI model (``GENERATOR``). That model is therefore
not a blind annotator for them, so annotator B (Gemini Neon) labels them, mixed
with real decoys. A synthetic case counts towards the gate only when B's blind
label equals the intended label.

Every item is checked with the real detectors. An item whose pattern the
detector does not find is dropped, so the structural condition is guaranteed.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from detectors.analyzer import analyse

GENERATOR = "claude-opus-5-5"
PROMPT_SYNTHETIC = Path(__file__).with_name("ai_prompt_synthetic.md")
SEED = 1400

HEADER = "# {name}\n# CS1400 - {sec}\n# Assignment {n}\n\n"
NAMES = ["@@@@@@@@@@", "@@@@@@@@@@@@", "@@@@@@@@@@@@@@"]
SECTIONS = ["MW1", "001", "14 Week", "MW2", "XL"]


@dataclass
class Scenario:
    """A program at the moment, 30 s later, and the trace around it."""

    file: str
    code: str
    after: str
    trace: list[tuple[float, str]]  # (seconds from the moment, description)


def _line(code: str, needle: str) -> int:
    for n, text in enumerate(code.split("\n"), start=1):
        if needle in text:
            return n
    raise ValueError(needle)


def _header(rng: random.Random) -> str:
    return HEADER.format(name=rng.choice(NAMES), sec=rng.choice(SECTIONS), n=rng.randint(6, 13))


def _ran(file: str, outcome: str) -> str:
    return f"ran {file}: {outcome}"


# --------------------------------------------------------------------------- int_division


def _int_range(rng: random.Random, slip: bool) -> Scenario:
    n, i, lim = rng.choice(["number", "num", "candidate", "value"]), rng.choice("ijkd"), 10000
    acc = rng.choice(["total", "factorSum", "sumOfFactors", "divisorSum"])
    f = rng.choice(["task0.py", "task1.py"])
    body = (
        f"for {n} in range(2, {lim}):\n    {acc} = 0\n    for {i} in range(1, {n} / 2 + 1):\n"
        f"        if {n} % {i} == 0:\n            {acc} += {i}\n    if {acc} == {n}:\n"
        f'        print({n}, "is a perfect number")\n'
    )
    code = _header(rng) + body
    ln = _line(code, f"range(1, {n} / 2")
    if slip:
        after = code.replace(f"{n} / 2", f"{n} // 2")
        trace = [
            (-6.2, f"typed 'for {i} in range(1, {n}' at line {ln}"),
            (-1.1, f"typed ' / 2 + 1):' at line {ln}"),
            (1.4, f"deleted '/' at line {ln}"),
            (1.7, f"typed '//' at line {ln}"),
            (14.0, _ran(f, "finished without error")),
        ]
        return Scenario(f, code, after, trace)
    fix = rng.choice(["int", "floor"])
    after = (
        code.replace(f"range(1, {n} / 2 + 1)", f"range(1, int({n} / 2) + 1)")
        if fix == "int"
        else code.replace(f"{n} / 2", f"{n} // 2")
    )
    trace = [
        (-4.8, f"typed ' / 2 + 1' at line {ln}"),
        (2.1, _ran(f, "error (TypeError)")),
        (7.6, f"typed 'int(' at line {ln}"),
        (9.3, f"typed ')' at line {ln}"),
        (11.0, _ran(f, "error (SyntaxError)")),
        (15.2, f"deleted 'int(' at line {ln}"),
        (17.9, f"typed 'int(' at line {ln}" if fix == "int" else f"typed '/' at line {ln}"),
        (24.4, _ran(f, "finished without error")),
    ]
    return Scenario(f, code, after, trace)


def _int_index(rng: random.Random, slip: bool) -> Scenario:
    lst = rng.choice(["scores", "names", "numList", "hand"])
    f = rng.choice(["task2.py", "task3.py"])
    body = (
        f"def middle({lst}):\n    {lst}.sort()\n    return {lst}[len({lst}) / 2]\n\n\n"
        f"print(middle([4, 8, 15, 16, 23, 42, 7]))\n"
    )
    code = _header(rng) + body
    ln = _line(code, f"return {lst}[len(")
    if slip:
        after = code.replace(f"len({lst}) / 2", f"len({lst}) // 2")
        trace = [
            (-3.0, f"typed 'return {lst}[len({lst}) /' at line {ln}"),
            (-0.4, f"typed ' 2' at line {ln}"),
            (2.2, f"typed '/' at line {ln}"),
            (12.5, _ran(f, "finished without error")),
        ]
        return Scenario(f, code, after, trace)
    after = code.replace(f"len({lst}) / 2", f"int(len({lst}) / 2)")
    trace = [
        (-2.6, f"typed ' / 2' at line {ln}"),
        (3.4, _ran(f, "error (TypeError)")),
        (9.0, f"deleted '/' at line {ln}"),
        (9.4, f"typed '//' at line {ln}"),
        (12.1, _ran(f, "finished without error")),
        (18.7, f"deleted '//' at line {ln}"),
        (19.0, f"typed '/' at line {ln}"),
        (22.5, f"typed 'int(' at line {ln}"),
        (25.3, f"typed ')' at line {ln}"),
        (27.8, _ran(f, "finished without error")),
    ]
    return Scenario(f, code, after, trace)


# ----------------------------------------------------------------------- indentation_scope


def _ind_return(rng: random.Random, slip: bool) -> Scenario:
    fn = rng.choice(["sumFactors", "factorTotal", "addDivisors"])
    f = rng.choice(["task0.py", "task1.py"])
    body = (
        f"def {fn}(n):\n    total = 0\n    for i in range(1, n):\n        if n % i == 0:\n"
        f"            total += i\n        return total\n\n\nfor number in range(2, 10000):\n"
        f"    if {fn}(number) == number:\n        print(number)\n"
    )
    code = _header(rng) + body
    ln = _line(code, "        return total")
    after = code.replace("        return total", "    return total")
    if slip:
        trace = [
            (-2.0, f"typed '\\n        return total' at line {ln - 1}"),
            (1.3, f"deleted '    ' at line {ln}"),
            (16.0, _ran(f, "finished without error")),
        ]
        return Scenario(f, code, after, trace)
    trace = [
        (-1.5, f"typed 'return total' at line {ln}"),
        (2.9, _ran(f, "finished without error")),
        (8.4, f"typed '    ' at line {ln}"),
        (10.6, _ran(f, "error (IndentationError)")),
        (13.1, f"deleted '        ' at line {ln}"),
        (15.0, f"typed '        ' at line {ln}"),
        (17.7, _ran(f, "finished without error")),
        (23.9, f"deleted '    ' at line {ln}"),
        (27.2, _ran(f, "finished without error")),
    ]
    return Scenario(f, code, after, trace)


def _ind_break(rng: random.Random, slip: bool) -> Scenario:
    cnt = rng.choice(["count", "found", "flukyCount"])
    f = rng.choice(["task1.py", "Task1.py"])
    body = (
        f"from random import seed, randint\n\n{cnt} = 0\nnumber = 1\nwhile number < 10000:\n"
        f"    seed(number)\n    if randint(0, number) == number:\n        print(number)\n"
        f"        break\n        {cnt} += 1\n    number += 1\nprint({cnt})\n"
    )
    code = _header(rng) + body
    ln = _line(code, f"        {cnt} += 1")
    after = code.replace(f"        break\n        {cnt} += 1", f"        {cnt} += 1\n        break")
    if slip:
        trace = [
            (-2.4, f"typed '\\n        {cnt} += 1' at line {ln - 1}"),
            (0.9, f"deleted '        {cnt} += 1' at line {ln}"),
            (1.8, f"typed '        {cnt} += 1\\n' at line {ln - 1}"),
            (15.4, _ran(f, "finished without error")),
        ]
        return Scenario(f, code, after, trace)
    trace = [
        (-3.1, f"typed '{cnt} += 1' at line {ln}"),
        (2.0, _ran(f, "finished without error")),
        (7.5, f"deleted '    ' at line {ln}"),
        (9.2, _ran(f, "stopped by the student")),
        (12.8, f"typed '    ' at line {ln}"),
        (14.6, _ran(f, "finished without error")),
        (21.0, f"deleted '        {cnt} += 1' at line {ln}"),
        (23.3, f"typed '        {cnt} += 1\\n' at line {ln - 1}"),
        (26.9, _ran(f, "finished without error")),
    ]
    return Scenario(f, code, after, trace)


# --------------------------------------------------------------------------- global_local


def _glob_counter(rng: random.Random, slip: bool) -> Scenario:
    var = rng.choice(["iterations", "loopCount", "calls", "count"])
    fn = rng.choice(["isPerfect", "binarySearch", "checkNumber"])
    f = rng.choice(["task0.py", "task2.py"])
    body = (
        f"{var} = 0\n\n\ndef {fn}(n):\n    total = 0\n    for i in range(1, n):\n"
        f"        {var} += 1\n        if n % i == 0:\n            total += i\n"
        "    return total == n\n\n\n"
        f'for x in range(2, 1000):\n    if {fn}(x):\n        print(x)\nprint("Loops:", {var})\n'
    )
    code = _header(rng) + body
    ln = _line(code, f"        {var} += 1")
    if slip:
        after = code.replace("    total = 0\n", f"    global {var}\n    total = 0\n", 1)
        trace = [
            (-2.2, f"typed '{var} += 1' at line {ln}"),
            (3.0, f"typed '\\n    global {var}' at line {ln - 3}"),
            (13.5, _ran(f, "finished without error")),
        ]
        return Scenario(f, code, after, trace)
    after = code.replace("    total = 0\n", f"    total = 0\n    {var} = 0\n", 1)
    trace = [
        (-1.9, f"typed ' += 1' at line {ln}"),
        (2.7, _ran(f, "error (UnboundLocalError)")),
        (9.8, f"typed '\\n    {var} = 0' at line {ln - 2}"),
        (12.4, _ran(f, "finished without error")),
        (19.6, f"typed '\\nprint({var})' at line {ln + 4}"),
        (23.0, _ran(f, "finished without error")),
        (27.5, f"deleted 'print({var})' at line {ln + 5}"),
    ]
    return Scenario(f, code, after, trace)


def _glob_shadow(rng: random.Random, slip: bool) -> Scenario:
    var = rng.choice(["wins", "score", "total", "balance"])
    f = rng.choice(["task1.py", "task2.py"])
    body = (
        f"import random\n\n{var} = 0\n\n\ndef playRound():\n    if random.randint(1, 3) == 1:\n"
        f"        {var} = {var} + 1\n\n\nfor game in range(1000):\n    playRound()\n"
        f'print("Result:", {var})\n'
    )
    code = _header(rng) + body
    ln = _line(code, f"        {var} = {var} + 1")
    if slip:
        after = code.replace("def playRound():\n", f"def playRound():\n    global {var}\n")
        trace = [
            (-3.4, f"typed '{var} = {var} + 1' at line {ln}"),
            (2.5, f"typed '\\n    global {var}' at line {ln - 2}"),
            (12.0, _ran(f, "finished without error")),
        ]
        return Scenario(f, code, after, trace)
    after = code.replace(
        f"        {var} = {var} + 1", f"        {var} = 0\n        {var} = {var} + 1"
    )
    trace = [
        (-2.8, f"typed ' + 1' at line {ln}"),
        (1.9, _ran(f, "error (UnboundLocalError)")),
        (8.2, f"typed '\\n        {var} = 0' at line {ln - 1}"),
        (10.7, _ran(f, "finished without error")),
        (17.3, f"deleted '{var} = 0' at line {ln}"),
        (19.1, _ran(f, "error (UnboundLocalError)")),
        (25.6, f"typed '{var} = 0' at line {ln}"),
        (28.4, _ran(f, "finished without error")),
    ]
    return Scenario(f, code, after, trace)


# ------------------------------------------------------------------------- self_confusion


def _self_missing(rng: random.Random, slip: bool) -> Scenario:
    cls = rng.choice(["Blobber", "Orbian", "Wordinator", "Face"])
    attr = rng.choice(["name", "color", "word", "size"])
    f = rng.choice([f"{cls.lower()}.py", "task2.py"])
    body = (
        f"class {cls}:\n    def __init__(self, {attr}):\n        self.__{attr} = {attr}\n\n"
        f"    def get{attr.capitalize()}():\n        return self.__{attr}\n\n\n"
        f'thing = {cls}("blue")\nprint(thing.get{attr.capitalize()}())\n'
    )
    code = _header(rng) + body
    ln = _line(code, f"def get{attr.capitalize()}():")
    after = code.replace(f"def get{attr.capitalize()}():", f"def get{attr.capitalize()}(self):")
    if slip:
        trace = [
            (-2.6, f"typed 'def get{attr.capitalize()}(' at line {ln}"),
            (-0.3, f"typed '):' at line {ln}"),
            (1.6, f"typed 'self' at line {ln}"),
            (14.8, _ran(f, "finished without error")),
        ]
        return Scenario(f, code, after, trace)
    trace = [
        (-1.2, f"typed '):' at line {ln}"),
        (3.5, _ran(f, "error (TypeError)")),
        (8.9, f"typed 'self' at line {ln + 5}"),
        (11.6, _ran(f, "error (TypeError)")),
        (16.0, f"deleted 'self' at line {ln + 5}"),
        (19.4, f"typed 'self' at line {ln}"),
        (23.1, _ran(f, "finished without error")),
    ]
    return Scenario(f, code, after, trace)


def _self_classcall(rng: random.Random, slip: bool) -> Scenario:
    cls = rng.choice(["Blobber", "Face", "Orbian"])
    meth = rng.choice(["speak", "drawFace", "getVolume"])
    f = rng.choice(["task1.py", "task2.py"])
    body = (
        f"class {cls}:\n    def __init__(self, size):\n        self.__size = size\n\n"
        f'    def {meth}(self):\n        return "Size " + str(self.__size)\n\n\n'
        f"def main():\n    pet = {cls}(5)\n    print({cls}.{meth}())\n\n\nmain()\n"
    )
    code = _header(rng) + body
    ln = _line(code, f"print({cls}.{meth}())")
    after = code.replace(f"print({cls}.{meth}())", f"print(pet.{meth}())")
    if slip:
        trace = [
            (-2.0, f"typed 'print({cls}.{meth}())' at line {ln}"),
            (1.5, f"deleted '{cls}' at line {ln}"),
            (2.1, f"typed 'pet' at line {ln}"),
            (12.9, _ran(f, "finished without error")),
        ]
        return Scenario(f, code, after, trace)
    trace = [
        (-1.7, f"typed '{meth}()' at line {ln}"),
        (2.4, _ran(f, "error (TypeError)")),
        (7.1, f"typed 'self' at line {ln}"),
        (9.0, _ran(f, "error (NameError)")),
        (13.6, f"deleted 'self' at line {ln}"),
        (15.2, f"typed 'pet' at line {ln}"),
        (17.4, _ran(f, "error (TypeError)")),
        (22.8, f"deleted '{cls}.' at line {ln}"),
        (23.1, f"deleted 'pet' at line {ln}"),
        (24.0, f"typed 'pet.' at line {ln}"),
        (26.5, _ran(f, "finished without error")),
    ]
    return Scenario(f, code, after, trace)


# ------------------------------------------------------------------------ identity_literal


def _ident_str(rng: random.Random, slip: bool) -> Scenario:
    var, word = rng.choice(
        [("again", "yes"), ("choice", "switch"), ("answer", "y"), ("mode", "quit")]
    )
    f = rng.choice(["task1.py", "task2.py"])
    body = (
        f'playing = True\nwhile playing:\n    print("Playing a round...")\n'
        f'    {var} = input("Play again? ").lower()\n    if {var} is "{word}":\n'
        f'        playing = True\n    else:\n        playing = False\nprint("Thanks for playing")\n'
    )
    code = _header(rng) + body
    ln = _line(code, f"if {var} is")
    after = code.replace(f'{var} is "{word}"', f'{var} == "{word}"')
    if slip:
        trace = [
            (-1.8, f"typed 'if {var} is' at line {ln}"),
            (0.6, f"deleted 'is' at line {ln}"),
            (0.9, f"typed '==' at line {ln}"),
            (13.3, _ran(f, "finished without error")),
        ]
        return Scenario(f, code, after, trace)
    trace = [
        (-2.5, f"typed ' is \"{word}\":' at line {ln}"),
        (3.0, _ran(f, "finished without error")),
        (9.2, f"deleted 'is' at line {ln}"),
        (9.6, f"typed '==' at line {ln}"),
        (12.4, _ran(f, "finished without error")),
        (17.0, f"deleted '==' at line {ln}"),
        (17.5, f"typed 'is' at line {ln}"),
        (20.1, _ran(f, "finished without error")),
        (25.8, f"deleted 'is' at line {ln}"),
        (26.2, f"typed '==' at line {ln}"),
        (28.9, _ran(f, "finished without error")),
    ]
    return Scenario(f, code, after, trace)


def _ident_int(rng: random.Random, slip: bool) -> Scenario:
    var, target = rng.choice(["count", "found", "total"]), rng.choice([7, 500, 1000])
    f = rng.choice(["task0.py", "task1.py"])
    body = (
        f"{var} = 0\nnumber = 1\nwhile True:\n    number += 1\n    if number % 3 == 0:\n"
        f"        {var} += 1\n    if {var} is {target}:\n        break\nprint(number)\n"
    )
    code = _header(rng) + body
    ln = _line(code, f"if {var} is")
    after = code.replace(f"{var} is {target}", f"{var} == {target}")
    if slip:
        trace = [
            (-1.5, f"typed 'if {var} is' at line {ln}"),
            (0.8, f"deleted 'is' at line {ln}"),
            (1.1, f"typed '==' at line {ln}"),
            (14.2, _ran(f, "finished without error")),
        ]
        return Scenario(f, code, after, trace)
    trace = [
        (-2.2, f"typed ' is {target}:' at line {ln}"),
        (2.6, _ran(f, "stopped by the student")),
        (8.0, f"deleted 'is' at line {ln}"),
        (8.4, f"typed 'is not' at line {ln}"),
        (10.9, _ran(f, "finished without error")),
        (16.5, f"deleted 'is not' at line {ln}"),
        (16.9, f"typed '==' at line {ln}"),
        (19.7, _ran(f, "finished without error")),
    ]
    return Scenario(f, code, after, trace)


# ------------------------------------------------------------------------- mutable_default


def _mut_list(rng: random.Random, slip: bool) -> Scenario:
    fn, arg, lst = rng.choice(
        [("addItem", "item", "cart"), ("addScore", "score", "scores"), ("addCard", "card", "hand")]
    )
    f = rng.choice(["task2.py", "task3.py"])
    body = (
        f"def {fn}({arg}, {lst}=[]):\n    {lst}.append({arg})\n    return {lst}\n\n\n"
        f'first = {fn}("a")\nsecond = {fn}("b")\nprint(first)\nprint(second)\n'
    )
    code = _header(rng) + body
    ln = _line(code, f"def {fn}(")
    after = code.replace(
        f"{lst}=[]):\n", f"{lst}=None):\n    if {lst} is None:\n        {lst} = []\n"
    )
    if slip:
        trace = [
            (-2.3, f"typed '{lst}=[]):' at line {ln}"),
            (1.2, f"deleted '[]' at line {ln}"),
            (1.6, f"typed 'None' at line {ln}"),
            (6.4, f"typed '\\n    if {lst} is None:\\n        {lst} = []' at line {ln}"),
            (15.0, _ran(f, "finished without error")),
        ]
        return Scenario(f, code, after, trace)
    trace = [
        (-1.4, f"typed 'print(second)' at line {ln + 8}"),
        (2.2, _ran(f, "finished without error")),
        (6.9, f"typed '\\nprint({fn}(\"c\"))' at line {ln + 8}"),
        (9.3, _ran(f, "finished without error")),
        (14.0, f"typed '\\n    {lst} = []' at line {ln}"),
        (16.2, _ran(f, "finished without error")),
        (20.5, f"deleted '    {lst} = []' at line {ln + 1}"),
        (22.8, f"deleted '[]' at line {ln}"),
        (23.1, f"typed 'None' at line {ln}"),
        (27.6, f"typed '\\n    if {lst} is None:\\n        {lst} = []' at line {ln}"),
    ]
    return Scenario(f, code, after, trace)


def _mut_dict(rng: random.Random, slip: bool) -> Scenario:
    f = rng.choice(["task1.py", "task2.py"])
    word = rng.choice(["apple", "banana", "pear"])
    body = (
        "def countLetters(word, counts={}):\n    for letter in word:\n"
        "        counts[letter] = counts.get(letter, 0) + 1\n    return counts\n\n\n"
        f'print(countLetters("{word}"))\nprint(countLetters("{word}"))\n'
    )
    code = _header(rng) + body
    ln = _line(code, "def countLetters(")
    after = code.replace("counts={}):\n", "counts=None):\n    counts = {}\n")
    if slip:
        trace = [
            (-1.9, f"typed 'counts={{}}):' at line {ln}"),
            (1.0, f"deleted '{{}}' at line {ln}"),
            (1.4, f"typed 'None' at line {ln}"),
            (5.8, f"typed '\\n    counts = {{}}' at line {ln}"),
            (14.6, _ran(f, "finished without error")),
        ]
        return Scenario(f, code, after, trace)
    trace = [
        (-2.0, f"typed 'print(countLetters(\"{word}\"))' at line {ln + 7}"),
        (2.5, _ran(f, "finished without error")),
        (7.8, f"typed '\\nprint(countLetters(\"kiwi\"))' at line {ln + 7}"),
        (10.1, _ran(f, "finished without error")),
        (15.3, f"deleted 'print(countLetters(\"kiwi\"))' at line {ln + 8}"),
        (19.9, f"deleted '{{}}' at line {ln}"),
        (20.2, f"typed 'None' at line {ln}"),
        (24.6, f"typed '\\n    counts = {{}}' at line {ln}"),
        (27.7, _ran(f, "finished without error")),
    ]
    return Scenario(f, code, after, trace)


# ------------------------------------------------------------------------------- aliasing


def _alias_sort(rng: random.Random, slip: bool) -> Scenario:
    a, b = rng.choice([("scores", "original"), ("numList", "backup"), ("hand", "oldHand")])
    f = rng.choice(["task2.py", "task3.py"])
    body = (
        f"{a} = [72, 95, 64, 88, 91]\n{b} = {a}\n{a}.sort()\n"
        f'print("Sorted:", {a})\nprint("Original order:", {b})\n'
    )
    code = _header(rng) + body
    ln = _line(code, f"{b} = {a}")
    after = code.replace(f"{b} = {a}\n", f"{b} = {a}.copy()\n")
    if slip:
        trace = [
            (-2.4, f"typed '{b} = {a}' at line {ln}"),
            (1.1, f"typed '.copy()' at line {ln}"),
            (13.7, _ran(f, "finished without error")),
        ]
        return Scenario(f, code, after, trace)
    trace = [
        (-1.6, f"typed 'print(\"Original order:\", {b})' at line {ln + 3}"),
        (2.3, _ran(f, "finished without error")),
        (7.5, f"deleted '{a}.sort()' at line {ln + 1}"),
        (8.0, f"typed 'sorted({a})' at line {ln + 1}"),
        (10.4, _ran(f, "finished without error")),
        (15.9, f"deleted 'sorted({a})' at line {ln + 1}"),
        (16.4, f"typed '{a}.sort()' at line {ln + 1}"),
        (18.2, _ran(f, "finished without error")),
        (24.0, f"typed '.copy()' at line {ln}"),
        (27.1, _ran(f, "finished without error")),
    ]
    return Scenario(f, code, after, trace)


def _alias_append(rng: random.Random, slip: bool) -> Scenario:
    a, b = rng.choice([("famList", "newFamily"), ("deck", "playerHand"), ("userList", "copyList")])
    f = rng.choice(["task1.py", "task2.py"])
    body = f'{a} = ["Zed", "Ana", "Bo"]\n{b} = {a}\n{b}.append("Cy")\nprint(len({a}), len({b}))\n'
    code = _header(rng) + body
    ln = _line(code, f"{b} = {a}")
    after = code.replace(f"{b} = {a}\n", f"{b} = list({a})\n")
    if slip:
        trace = [
            (-2.1, f"typed '{b} = {a}' at line {ln}"),
            (1.0, f"deleted '{a}' at line {ln}"),
            (1.5, f"typed 'list({a})' at line {ln}"),
            (12.8, _ran(f, "finished without error")),
        ]
        return Scenario(f, code, after, trace)
    trace = [
        (-1.3, f"typed 'print(len({a}), len({b}))' at line {ln + 2}"),
        (2.8, _ran(f, "finished without error")),
        (7.2, f"typed '\\nprint({a})' at line {ln + 2}"),
        (9.6, _ran(f, "finished without error")),
        (14.4, f'typed \'\\n{a} = ["Zed", "Ana", "Bo"]\' at line {ln + 1}'),
        (17.0, _ran(f, "finished without error")),
        (22.3, f'deleted \'{a} = ["Zed", "Ana", "Bo"]\' at line {ln + 2}'),
        (24.5, f"deleted '{a}' at line {ln}"),
        (25.0, f"typed 'list({a})' at line {ln}"),
        (28.2, _ran(f, "finished without error")),
    ]
    return Scenario(f, code, after, trace)


SCENARIOS: dict[str, list[Callable[[random.Random, bool], Scenario]]] = {
    "int_division": [_int_range, _int_index],
    "indentation_scope": [_ind_return, _ind_break],
    "global_local": [_glob_counter, _glob_shadow],
    "self_confusion": [_self_missing, _self_classcall],
    "identity_literal": [_ident_str, _ident_int],
    "mutable_default": [_mut_list, _mut_dict],
    "aliasing": [_alias_sort, _alias_append],
}

GATE = 50
MARGIN = 1.25  # positives generated per case needed, so blind rejections can be absorbed
SLIP_SHARE = 0.2  # share of a class's items that are slips (intended NONE)


def needed(real_counts: dict[str, int]) -> dict[str, int]:
    """Positive items to generate per class: the gap to the gate, plus a margin."""
    return {c: int(-(-max(0, GATE - real_counts.get(c, 0)) * MARGIN // 1)) for c in SCENARIOS}


def _trace(s: Scenario, rng: random.Random) -> list[dict]:
    out = []
    for t, what in sorted(s.trace):
        t = round(t + rng.uniform(-0.4, 0.4), 1) if t != 0 else t
        line = int(what.rsplit("at line ", 1)[1]) if "at line " in what else None
        out.append({"t": t, "what": what, "line": line, "file": s.file})
    return out


def generate(counts: dict[str, int], seed: int = SEED) -> list[dict]:
    """Positive and slip items per class, each confirmed by the class's detector."""
    rng = random.Random(seed)
    items = []
    for cls, n_pos in counts.items():
        if n_pos == 0:
            continue
        n_slip = round(n_pos * SLIP_SHARE / (1 - SLIP_SHARE))
        plan = [False] * n_pos + [True] * n_slip
        made = 0
        for k, slip in enumerate(plan):
            for _ in range(20):  # retry if the detector does not find the pattern
                s = SCENARIOS[cls][k % len(SCENARIOS[cls])](rng, slip)
                found = [f for f in analyse(s.code, only=[cls]).findings]
                if found:
                    break
            else:
                continue
            made += 1
            items.append(
                {
                    "synthetic_id": f"S{len(items) + 1:04d}",
                    "intended": "NONE" if slip else cls,
                    "scenario": SCENARIOS[cls][k % len(SCENARIOS[cls])].__name__.lstrip("_"),
                    "kind": "candidate",
                    "detector": cls,
                    "file": s.file,
                    "code": s.code,
                    "code_after_30s": s.after,
                    "flagged": [
                        {
                            "line": f.line,
                            "end_line": f.end_line,
                            "message": f.message,
                            "rule": f.rule,
                        }
                        for f in found
                    ],
                    "trace": _trace(s, rng),
                }
            )
    return items


# ------------------------------------------------------------------------ the blind task

DECOYS = 90  # real, non-shared items mixed in so B cannot tell which items are synthetic


def real_counts(labels: dict[str, str]) -> dict[str, int]:
    """Real cases per misconception from one annotator's labels (item_id -> label)."""
    counts = {c: 0 for c in SCENARIOS}
    for label in labels.values():
        if label in counts:
            counts[label] += 1
    return counts


def build_task(synthetic: list[dict], real_items: list[dict], seed: int = SEED) -> list[dict]:
    """Synthetic items plus real decoys, shuffled, under new opaque ids (X0001...).

    Returns the rows of the task map: task_id, source ("synthetic" or "real"),
    source_id. The rendered packet shows only the item content, never the
    source or the intended label.
    """
    rng = random.Random(seed)
    pool = [r for r in real_items if not r["shared"]]
    decoys = rng.sample(pool, min(DECOYS, len(pool)))
    rows = [("synthetic", s["synthetic_id"]) for s in synthetic]
    rows += [("real", r["item_id"]) for r in decoys]
    rng.shuffle(rows)
    return [
        {"task_id": f"X{n:04d}", "source": src, "source_id": sid}
        for n, (src, sid) in enumerate(rows, start=1)
    ]


def task_items(task: list[dict], synthetic: list[dict], real_items: list[dict]) -> list[dict]:
    """The renderable items of the task, in task order, under their task ids."""
    syn = {s["synthetic_id"]: s for s in synthetic}
    real = {r["item_id"]: r for r in real_items}
    out = []
    for row in task:
        src = syn[row["source_id"]] if row["source"] == "synthetic" else real[row["source_id"]]
        keep = ("kind", "detector", "file", "code", "code_after_30s", "flagged", "trace")
        out.append({"item_id": row["task_id"], "cohort": "", **{k: src[k] for k in keep}})
    return out


def gate(
    real: dict[str, int], synthetic: list[dict], task: list[dict], b_labels: dict
) -> list[dict]:
    """Per class: real cases, synthetic cases confirmed by B's blind label, and the gate."""
    by_syn = {r["source_id"]: r["task_id"] for r in task if r["source"] == "synthetic"}
    rows = []
    for cls in SCENARIOS:
        pos = [s for s in synthetic if s["detector"] == cls and s["intended"] == cls]
        slips = [s for s in synthetic if s["detector"] == cls and s["intended"] == "NONE"]
        confirmed = sum(b_labels.get(by_syn[s["synthetic_id"]]) == cls for s in pos)
        slips_ok = sum(b_labels.get(by_syn[s["synthetic_id"]]) == "NONE" for s in slips)
        total = real.get(cls, 0) + confirmed
        rows.append(
            {
                "misconception": cls,
                "real": real.get(cls, 0),
                "synthetic_generated": len(pos),
                "synthetic_confirmed": confirmed,
                "slips_generated": len(slips),
                "slips_labelled_none": slips_ok,
                "real_plus_synthetic": total,
                "gate": "met" if total >= GATE else "below",
                "synthetic_share": round(confirmed / total, 2) if total else 0.0,
            }
        )
    return rows
