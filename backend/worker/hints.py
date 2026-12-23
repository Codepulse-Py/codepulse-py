"""What the five levels of help say (#24, docs/interventions.md).

1 a Socratic question, 2 a diagram, 3 a small worked example, 4 a side-by-side comparison and
5 a direct explanation. Each detector rule has its own text, filled with the names and the line
from the student's code. The examples of level 3 are run by the tests, so their output is real.
"""

from __future__ import annotations

import ast
import copy
import re
from dataclasses import asdict, dataclass, field

from annotation.codebook import CODEBOOK
from detectors.analyzer import parse
from detectors.base import Finding, source_of

LEVELS = 5
TITLES = {
    1: "A question to think about",
    2: "A picture of what happens",
    3: "A small example",
    4: "Side by side",
    5: "What is happening",
}
MAX_NAME = 40  # longer pieces of the student's code are cut


@dataclass(frozen=True)
class Hint:
    title: str
    text: str
    diagram: str = ""
    code: list[dict] = field(default_factory=list)  # {"caption", "code"}

    def content(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Help:
    question: str
    picture: str  # says what the diagram shows
    diagram: str
    example: str  # a program that is not the student's
    output: str
    before: str
    after: str
    why: str  # level 4: what the difference does
    explanation: str
    gives_away: str  # a level 1 question must not match this


HELP = {
    ("mutable_default", ""): Help(
        question="When does Python create the `{default}` in `{fn}`: every time you call it, or "
        "only once? What would the second call start with?",
        picture="Two calls of `{fn}` that do not pass `{arg}`:",
        diagram="1st call  {arg} ─┐\n"
        "2nd call  {arg} ─┴─►  one {kind}\n"
        "\n"
        "It was made once, when def ran.",
        example="def visit(place, seen=[]):\n"
        "    seen.append(place)\n"
        "    return seen\n"
        "\n"
        "print(visit('Kandy'))\n"
        "print(visit('Galle'))\n",
        output="['Kandy']\n['Kandy', 'Galle']\n",
        before="{line}",
        after="{fixed}",
        why="In the first, all calls share one {kind}. In the second, each call makes its own.",
        explanation="Python runs `{default}` once, when it reads the `def` line, and not at each "
        "call. Every call of `{fn}` that does not pass `{arg}` gets that same {kind}, with "
        "whatever earlier calls left in it. Use `{arg}=None` and make the {kind} inside the "
        "function.",
        gives_away=r"\bNone\b|mutable|shared?\b|default argument",
    ),
    ("aliasing", ""): Help(
        question="After `{line}`, how many separate objects are there: one or two? What happens "
        "to `{other}` when you change `{changed}`?",
        picture="After `{line}`:",
        diagram="{original_pad} ──┐\n{gap}   ├──►  one object\n{alias_pad} ──┘",
        example="today = ['rice', 'dhal']\n"
        "tomorrow = today\n"
        "tomorrow.append('fish')\n"
        "print(today)\n",
        output="['rice', 'dhal', 'fish']\n",
        before="{line}",
        after="{alias} = {original}.copy()",
        why="In the first there is one object with two names. In the second there are two objects, "
        "so changing one leaves the other as it was.",
        explanation="`{line}` does not copy anything. It gives the same object a second name, so "
        "a change through `{changed}` also shows in `{other}`. If you want two separate ones, "
        "write `{alias} = {original}.copy()`.",
        gives_away=r"\bcop(y|ies)\b|alias|same object|deepcopy",
    ),
    ("identity_literal", ""): Help(
        question="In `{expr}`, what does `{op}` compare: the two values, or whether both sides "
        "are the very same object in memory?",
        picture="Two different questions about two objects:",
        diagram="  object A        object B\n"
        "┌──────────┐    ┌──────────┐\n"
        "│  'yes'   │    │  'yes'   │\n"
        "└──────────┘    └──────────┘\n"
        "same value?     ==   yes\n"
        "same object?    is   no",
        example="a = [1, 2]\nb = [1, 2]\nprint(a == b)\nprint(a is b)\n",
        output="True\nFalse\n",
        before="{expr}",
        after="{fixed}",
        why="The first asks whether both are one object. The second compares the values.",
        explanation="`{op}` checks whether both sides are the same object, not whether they have "
        "the same value. With numbers and text it can be right by luck, because Python sometimes "
        "reuses objects. Use `{eq}` to compare values. Keep `is` for `None`.",
        gives_away=r"==|!=|identity|equality|double equals",
    ),
    ("indentation_scope", "loop_exits_first_pass"): Help(
        question="Follow the loop `{line}` by hand. How many times does its body run before the "
        "loop is left?",
        picture="The path through the loop `{line}`:",
        diagram="{word}\n  │ 1st time: {exit} ─► loop over\n  │ 2nd time: never reached\n  ▼",
        example="def all_even(numbers):\n"
        "    for n in numbers:\n"
        "        if n % 2 == 0:\n"
        "            return True\n"
        "        else:\n"
        "            return False\n"
        "\n"
        "print(all_even([2, 3, 5]))\n",
        output="True\n",
        before="for n in numbers:\n    if n % 2 != 0:\n        return False\n    return True",
        after="for n in numbers:\n    if n % 2 != 0:\n        return False\nreturn True",
        why="In the first, `return True` belongs to the loop, so the loop ends after one number. "
        "In the second it runs after the loop has seen all numbers.",
        explanation="Every way through the body of `{line}` ends in `{exit}` (line {exit_line}), "
        "so the loop can never run a second time. If all items should be looked at, move the "
        "last statement out of the loop: give it the same indentation as `{word}`.",
        gives_away=r"indent|outside the loop|out of the loop|after the loop",
    ),
    ("indentation_scope", "unreachable_after_exit"): Help(
        question="What does Python do right after `{exit}` on line {exit_line}? Will it ever get "
        "to `{line}`?",
        picture="The two lines are in the same block:",
        diagram="line {exit_line}   {exit}   ──►  leaves here\nline {number}   ✗ never reached",
        example="def total(prices):\n"
        "    amount = 0\n"
        "    for p in prices:\n"
        "        amount += p\n"
        "        continue\n"
        "        print('added', p)\n"
        "    return amount\n"
        "\n"
        "print(total([5, 10]))\n",
        output="15\n",
        before="while tries < 3:\n    if done:\n        break\n        print('Finished')",
        after="while tries < 3:\n    if done:\n        print('Finished')\n        break",
        why="In the first, `print` comes after `break` in the same block and never runs. In the "
        "second it runs first.",
        explanation="`{line}` comes after `{exit}` in the same block. `{exit}` leaves the block at "
        "once, so the line can never run. Put it before `{exit}`, or move it out of the block by "
        "changing its indentation.",
        gives_away=r"indent|unreachable|never (be )?(run|reach|execut)",
    ),
    ("global_local", "unbound_local"): Help(
        question="Inside `{fn}`, is `{name}` the variable from outside the function or a new one? "
        "What value does it have when Python reaches line {number}?",
        picture="`{name}` exists twice:",
        diagram="outside the function\n"
        "   {name}  ──►  has a value\n"
        "inside {fn}()\n"
        "   {name}  ──►  no value yet when read",
        example="points = 10\n"
        "\n"
        "def win():\n"
        "    points = points + 5\n"
        "\n"
        "try:\n"
        "    win()\n"
        "except UnboundLocalError:\n"
        "    print('points has no value inside win')\n",
        output="points has no value inside win\n",
        before="def win():\n    points = points + 5\n\nwin()",
        after="def win(points):\n    return points + 5\n\npoints = win(points)",
        why="In the first, `points` inside the function is a new variable without a value. In the "
        "second the value is passed in and the result is given back.",
        explanation="`{fn}` assigns to `{name}`, so Python treats `{name}` as a new variable that "
        "belongs to the function, on every line of it. It is read before it has a value, which "
        "raises UnboundLocalError. Pass `{name}` in as a parameter and `return` the new value. "
        "Writing `global {name}` at the top of the function also works.",
        gives_away=r"\bglobal\b|\blocal\b|scope",
    ),
    ("global_local", "shadows_global"): Help(
        question="After `{fn}` has run, what is the value of `{name}` outside the function? Try "
        "printing it there.",
        picture="`{name}` exists twice:",
        diagram="outside the function\n"
        "   {name}  ──►  keeps its old value\n"
        "inside {fn}()\n"
        "   {name}  ──►  gets the new value,\n"
        "   {pad}       gone when {fn} ends",
        example="lights = 'off'\n"
        "\n"
        "def switch_on():\n"
        "    lights = 'on'\n"
        "\n"
        "switch_on()\n"
        "print(lights)\n",
        output="off\n",
        before="def switch_on():\n    lights = 'on'\n\nswitch_on()",
        after="def switch_on():\n    return 'on'\n\nlights = switch_on()",
        why="In the first, `lights` inside the function is a different variable. In the second the "
        "function gives the value back and the outside variable is assigned.",
        explanation="Assigning to `{name}` inside `{fn}` makes a new variable that exists only "
        "while the function runs. The `{name}` outside is not changed. `return` the value and "
        "assign it where you call `{fn}`. Writing `global {name}` at the top of the function also "
        "works.",
        gives_away=r"\bglobal\b|\blocal\b|scope",
    ),
    ("self_confusion", "missing_self"): Help(
        question="When you call `{method}` on an object of `{cls}`, what does Python pass to it as "
        "the first argument? Which parameter receives it?",
        picture="What Python does with a call on an object:",
        diagram="obj.{method}(…)\n"
        " │\n"
        " └─►  {cls}.{method}(obj, …)\n"
        "           ▲\n"
        "           the object comes first",
        example="class Lamp:\n"
        "    def turn_on():\n"
        "        print('on')\n"
        "\n"
        "try:\n"
        "    Lamp().turn_on()\n"
        "except TypeError as e:\n"
        "    print(e)\n",
        output="Lamp.turn_on() takes 0 positional arguments but 1 was given\n",
        before="{line}",
        after="{fixed}",
        why="Python passes the object itself as the first argument. The second version has a "
        "parameter for it.",
        explanation="Python always passes the object itself as the first argument of a method. "
        "`{method}` in `{cls}` has no `self` parameter to receive it. Write `self` first: "
        "`{fixed}`. {rename}Inside the method, use `self.` to reach the object's data.",
        gives_away=r"\bself\b",
    ),
    ("self_confusion", "called_on_class"): Help(
        question="Which `{cls}` object should `{method}` work on in `{expr}`?",
        picture="`{cls}` is the plan. An object is one thing made from it:",
        diagram="{cls}         the class, a plan\n"
        " │  {cls}(…)  makes\n"
        " ▼\n"
        "object  ─►  .{method}(…) works on it",
        example="class Dog:\n"
        "    def __init__(self, name):\n"
        "        self.name = name\n"
        "\n"
        "    def speak(self):\n"
        "        print(self.name, 'says woof')\n"
        "\n"
        "rex = Dog('Rex')\n"
        "rex.speak()\n",
        output="Rex says woof\n",
        before="{expr}",
        after="thing = {cls}(…)\nthing.{call}",
        why="In the first there is no object. In the second an object is made first, and the "
        "method is called on it.",
        explanation="`{expr}` calls the method on the class, so there is no object to pass as "
        "`self`, and one argument is missing. Make an object with `{cls}(…)`, keep it in a "
        "variable and call `.{method}` on that variable.",
        gives_away=r"\bself\b|on the class|create an? (object|instance)",
    ),
    ("int_division", ""): Help(
        question="What does `{expr}` give for small numbers, for example 6 and 2? Is the result a "
        "whole number like 3, or 3.0?",
        picture="What happens to the result of `{expr}`:",
        diagram="6 / 2   ──►  3.0  a float\n"
        "              ✗ not for {where}\n"
        "\n"
        "6 // 2  ──►  3    a whole number\n"
        "              ✓ works as {where}",
        example="print(6 / 2)\n"
        "print(6 // 2)\n"
        "letters = ['a', 'b', 'c']\n"
        "try:\n"
        "    print(letters[2 / 2])\n"
        "except TypeError as e:\n"
        "    print(e)\n",
        output="3.0\n3\nlist indices must be integers or slices, not float\n",
        before="{line}",
        after="{fixed}",
        why="`/` always gives a float. `//` divides and rounds down, so whole numbers stay whole.",
        explanation="In Python 3, `/` always gives a float, even when the numbers divide evenly: "
        "`6 / 2` is `3.0`. Here {where} needs a whole number. Use `//` instead: `{fixed_expr}`.",
        gives_away=r"//|\bint\(|floor|integer division",
    ),
}


# ---------------------------------------------------------------- names from the student's code


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= MAX_NAME else text[: MAX_NAME - 1] + "…"


def _at(tree: ast.AST, f: Finding, kind: type | tuple) -> ast.AST:
    """The outermost node of this kind that the detector pointed at."""
    for node in ast.walk(tree):
        if isinstance(node, kind) and (node.lineno, node.col_offset) == (f.line, f.col):
            return node
    raise LookupError(kind)


def _header(source: str, node: ast.AST) -> str:
    return source.splitlines()[node.lineno - 1].strip()


FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _mutable_default(tree, source, f):
    for fn in ast.walk(tree):
        if not isinstance(fn, (*FUNCTIONS, ast.Lambda)):
            continue
        a = fn.args
        with_default = list(
            zip((a.posonlyargs + a.args)[-len(a.defaults) :], a.defaults, strict=True)
            if a.defaults
            else ()
        ) + [(x, d) for x, d in zip(a.kwonlyargs, a.kw_defaults, strict=True) if d]
        for arg, d in with_default:
            if (d.lineno, d.col_offset) == (f.line, f.col):
                default, name = source_of(source, d), getattr(fn, "name", "the lambda")
                kind = {"[": "list", "{": "dict"}.get(default[0], default.split("(")[0])
                if isinstance(d, ast.Set | ast.SetComp):
                    kind = "set"
                if kind not in ("list", "dict", "set"):
                    kind = "object"
                others = "…, " if len(ast.unparse(a).split(", ")) > 1 else ""
                fixed = (
                    f"def {name}({others}{arg.arg}=None):\n"
                    f"    if {arg.arg} is None:\n        {arg.arg} = {_short(default)}"
                )
                line = f"def {name}({others}{arg.arg}={_short(default)}):"
                return {"fn": name, "arg": arg.arg, "kind": kind,
                        "default": _short(default), "line": line, "fixed": fixed}  # fmt: skip
    raise LookupError("default")


def _aliasing(tree, source, f):
    alias, original, changed, other = re.match(
        r"'(\w+) = (\w+)'.*?changing '(\w+)' on line \d+ also changes '(\w+)'", f.message
    ).groups()
    width = max(len(alias), len(original))
    return {"alias": alias, "original": original, "changed": changed, "other": other,
            "line": f"{alias} = {original}", "gap": " " * width,
            "alias_pad": alias.ljust(width), "original_pad": original.ljust(width)}  # fmt: skip


def _identity(tree, source, f):
    node = _at(tree, f, ast.Compare)
    fixed = copy.deepcopy(node)
    swap = {ast.Is: ast.Eq, ast.IsNot: ast.NotEq}
    fixed.ops = [swap.get(type(op), type(op))() for op in node.ops]
    negated = not any(isinstance(op, ast.Is) for op in node.ops)
    return {"expr": _short(source_of(source, node)), "fixed": _short(ast.unparse(fixed)),
            "op": "is not" if negated else "is", "eq": "!=" if negated else "=="}  # fmt: skip


def _exit_in(body: list[ast.stmt]) -> ast.stmt:
    last = body[-1]
    return _exit_in(last.body) if isinstance(last, ast.If) else last


def _loop(tree, source, f):
    node = _at(tree, f, (ast.For, ast.AsyncFor, ast.While))
    leave = _exit_in(node.body)
    return {"line": _short(_header(source, node)),
            "word": "while" if isinstance(node, ast.While) else "for",
            "exit": type(leave).__name__.lower(), "exit_line": leave.lineno}  # fmt: skip


def _unreachable(tree, source, f):
    word, line = re.search(r"follows '(\w+)' on line (\d+)", f.message).groups()
    return {"line": _short(_header(source, _at(tree, f, ast.stmt))), "exit": word,
            "exit_line": line, "number": f.line}  # fmt: skip


def _global(tree, source, f):
    fn, name = re.match(r"(\w+)\(\) assigns '(\w+)'", f.message).groups()
    return {"fn": fn, "name": name, "pad": " " * len(name), "number": f.line}


def _missing_self(tree, source, f):
    fn = _at(tree, f, FUNCTIONS)
    cls = next(c.name for c in ast.walk(tree) if isinstance(c, ast.ClassDef) and fn in c.body)
    args = ast.unparse(fn.args)
    first = args.split(",")[0].split("=")[0].split(":")[0]
    rename = f"If `{first}` was meant to be the object, rename it to `self`. " if args else ""
    return {"rename": rename,
            "cls": cls, "method": fn.name, "line": f"def {fn.name}({_short(args)}):",
            "fixed": f"def {fn.name}({_short('self, ' + args if args else 'self')}):"}  # fmt: skip


def _on_class(tree, source, f):
    node = _at(tree, f, ast.Call)
    expr = _short(source_of(source, node))
    return {"cls": node.func.value.id, "method": node.func.attr, "expr": expr,
            "call": expr.partition(".")[2]}  # fmt: skip


def _division(tree, source, f):
    node = next(
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.BinOp)
        and isinstance(n.op, ast.Div)
        and (n.lineno, n.col_offset, n.end_lineno) == (f.line, f.col, f.end_line)
        and f"'{source_of(source, n)}'" in f.message
    )
    expr = source_of(source, node)
    fixed = f"{source_of(source, node.left)} // {source_of(source, node.right)}"
    line = _header(source, node)
    where = re.search(r"but (.+) needs an int", f.message)[1]
    return {"expr": _short(expr), "fixed_expr": _short(fixed), "where": where,
            "line": line, "fixed": line.replace(expr, fixed, 1)}  # fmt: skip


NAMES = {
    ("mutable_default", ""): _mutable_default,
    ("aliasing", ""): _aliasing,
    ("identity_literal", ""): _identity,
    ("indentation_scope", "loop_exits_first_pass"): _loop,
    ("indentation_scope", "unreachable_after_exit"): _unreachable,
    ("global_local", "unbound_local"): _global,
    ("global_local", "shadows_global"): _global,
    ("self_confusion", "missing_self"): _missing_self,
    ("self_confusion", "called_on_class"): _on_class,
    ("int_division", ""): _division,
}


# ---------------------------------------------------------------- the levels


def build(level: int, source: str, f: Finding) -> Hint:
    """The written help for a pattern that ``f`` found in ``source``."""
    h = HELP[f.detector, f.rule]
    names = NAMES[f.detector, f.rule](parse(source)[0], source, f)

    def fill(text: str) -> str:
        return text.format(**names)

    title = TITLES[level]
    if level == 1:
        return Hint(title, fill(h.question))
    if level == 2:
        return Hint(title, fill(h.picture), diagram=fill(h.diagram))
    if level == 3:
        return Hint(
            title,
            "This is a different program with the same idea. Before you look at the output, guess "
            "what it prints.",
            code=[
                {"caption": "Program", "code": h.example.rstrip()},
                {"caption": "Output", "code": h.output.rstrip()},
            ],
        )
    if level == 4:
        return Hint(
            title,
            fill(h.why),
            code=[
                {"caption": "With the problem", "code": fill(h.before)},
                {"caption": "Without it", "code": fill(h.after)},
            ],
        )
    return Hint(title, fill(h.explanation))


# ---------------------------------------------------------------- a question from the model

ASK = """\
You are a kind tutor for people who are learning Python. Write one short question that helps the \
student find the problem in the marked line by themselves.

Rules:
- Ask about this student's code, using its names.
- Do not say what the problem is and do not give the solution.
- Ask only about things that are true for this code.
- One question, at most 30 words. Answer with the question only."""


def question_prompt(source: str, f: Finding, before: int = 12, after: int = 6) -> list[dict]:
    lines = source.splitlines()
    shown = range(max(0, f.line - 1 - before), min(len(lines), f.line + after))
    code = "\n".join(f"{'>>' if i == f.line - 1 else '  '} {i + 1:3} | {lines[i]}" for i in shown)
    user = (
        f"Code:\n{code}\n\n"
        f"The problem, which you must not tell the student: {f.message}\n\n"
        f"A question that works, for you to improve: {build(1, source, f).text}"
    )
    return [{"role": "system", "content": ASK}, {"role": "user", "content": user}]


def checked_question(text: str, f: Finding) -> str | None:
    """The model's question if it can be shown, else None."""
    text = " ".join(text.split()).strip('"')
    if not (15 <= len(text) <= 250 and text.endswith("?") and "```" not in text):
        return None
    title = re.escape(CODEBOOK[f.detector][0])
    if re.search(f"{HELP[f.detector, f.rule].gives_away}|{title}", text, re.I):
        return None
    return text
