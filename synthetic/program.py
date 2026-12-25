"""A CS1 program with a place where a misconception can sit. See ``synthetic.scenarios``."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Program:
    detector: str
    source: str
    states: dict[str, dict[str, str]]
    names: dict[str, list[str]]
    never: bool = False  # the detector is wrong here: always NONE


def P(detector, source, states, never=False, **names):  # noqa: N802
    keys = [k for k in ("X", "Y", "Z") if f"<{k}>" in source]
    full = {
        s: dict(zip(keys, (v if isinstance(v, tuple) else (v,)) + ("",) * 3, strict=False))
        for s, v in states.items()
    }
    return Program(detector, source.strip("\n") + "\n", full, names, never)


N = ["n", "num", "number", "value", "x"]
ACC = ["total", "summ", "factorSum", "s", "running", "divisors"]
I = ["i", "j", "k", "d", "factor"]  # noqa: E741
LST = ["nums", "scores", "data", "items", "temps", "grades"]
