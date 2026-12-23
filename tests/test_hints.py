"""The help of the five levels (#24)."""

import ast
import contextlib
import io

import pytest

from backend.worker.hints import HELP, LEVELS, NAMES, build, checked_question, question_prompt
from detectors import REGISTRY, analyse

# (detector, rule): student code, and the piece that level 4 must propose
CASES = {
    ("mutable_default", ""): ("def add(item, basket=[]):\n    basket.append(item)\n    return 1\n",
                              "basket=None"),
    ("aliasing", ""): ("a = [1]\nbackup = a\na.append(2)\nprint(backup)\n", "backup = a.copy()"),
    ("identity_literal", ""): ("name = input()\nif name is not 'x' and name:\n    print(1)\n",
                               "name != 'x'"),
    ("indentation_scope", "loop_exits_first_pass"): (
        "def f(xs):\n    for x in xs:\n        if x:\n            return 1\n        else:\n"
        "            return 2\n", "\nreturn True"),
    ("indentation_scope", "unreachable_after_exit"): (
        "def f(xs):\n    return xs\n    print('{done}')\n", "print('Finished')"),
    ("global_local", "unbound_local"): ("n = 0\ndef up():\n    n += 1\nup()\n", "return points"),
    ("global_local", "shadows_global"): (
        "done = False\ndef stop():\n    done = True\nwhile not done:\n    stop()\n", "return 'on'"),
    ("self_confusion", "missing_self"): (
        "class Dog:\n    def bark(times):\n        print('woof' * times)\n",
        "def bark(self, times):"),
    ("self_confusion", "called_on_class"): (
        "class Dog:\n    def bark(self, n):\n        print(n)\nDog.bark(3)\n", "thing.bark(3)"),
    ("int_division", ""): ("xs = [1, 2, 3]\nprint(xs[len(xs) / 2])\n", "print(xs[len(xs) // 2])"),
}  # fmt: skip


def found(key):
    source = CASES[key][0]
    return source, next(f for f in analyse(source).findings if (f.detector, f.rule) == key)


def test_every_detector_has_help():
    assert set(HELP) == set(NAMES) == set(CASES)
    assert {k[0] for k in HELP} == set(REGISTRY)


@pytest.mark.parametrize("key", CASES, ids="/".join)
def test_the_levels_use_the_students_code(key):
    source, f = found(key)
    hints = [build(level, source, f) for level in range(1, LEVELS + 1)]
    q, picture, example, compare, explain = hints
    assert q.text.endswith(("?", "printing it there.")) and not q.code and not q.diagram
    assert picture.diagram and max(map(len, picture.diagram.splitlines())) <= 36  # the panel
    assert [c["caption"] for c in example.code] == ["Program", "Output"]
    assert CASES[key][1] in compare.code[1]["code"]
    assert compare.code[0] != compare.code[1]
    assert explain.text and not explain.code
    assert len({h.title for h in hints}) == LEVELS


@pytest.mark.parametrize("key", CASES, ids="/".join)
def test_the_example_really_prints_its_output(key):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        exec(compile(HELP[key].example, "example", "exec"), {"__name__": "x"})
    assert out.getvalue() == HELP[key].output


@pytest.mark.parametrize("key", CASES, ids="/".join)
def test_the_written_question_does_not_give_the_answer_away(key):
    source, f = found(key)
    text = build(1, source, f).text.replace(CASES[key][0].splitlines()[1], "")
    assert checked_question(text if text.endswith("?") else text + "?", f)


@pytest.mark.parametrize("key", CASES, ids="/".join)
def test_the_comparison_is_python(key):
    source, f = found(key)
    for part in build(4, source, f).code:
        code = part["code"].replace("(…, ", "(x, ").replace("(…)", "()")
        code += "\n    pass" if code.endswith(":") else ""
        body = "\n".join("    " + line for line in code.splitlines())
        ast.parse(f"def _():\n  while True:\n{body}\n")


def test_no_fix_is_shown_that_the_detector_would_flag_again():
    for key in [("int_division", ""), ("identity_literal", "")]:
        source, f = found(key)
        before, after = (c["code"] for c in build(4, source, f).code)
        assert before in source and analyse(source.replace(before, after)).findings == []


def test_the_question_of_the_model_is_checked():
    source, f = found(("int_division", ""))
    good = "What type of number does `len(xs) / 2` give you when `xs` has three items?"
    assert checked_question(f'"{good}"\n', f) == good
    for bad in [
        '{"label": "none"}',
        "label: int_division",
        "Use the other operator.",
        "What happens if you use // here?",
        "Do you know about integer division, and why it matters here?",
        "Why?",
        "What does this print? " * 20,
    ]:
        assert checked_question(bad, f) is None, bad


def test_the_model_sees_the_line_the_problem_and_not_the_whole_file():
    source, _ = found(("int_division", ""))
    source = "x = 1\n" * 40 + source
    f = analyse(source).findings[0]
    system, user = (m["content"] for m in question_prompt(source, f))
    assert ">>  42 | print(xs[len(xs) / 2])" in user and "always gives a float" in user
    assert "  1 |" not in user.replace(" 41 |", "")
    assert "Do not say what the problem is" in system


def test_long_code_is_cut():
    source = "xs = [1]\nprint(xs[(" + " + ".join(["len(xs)"] * 30) + ") / 2])\n"
    assert len(build(1, source, analyse(source).findings[0]).text) < 200
