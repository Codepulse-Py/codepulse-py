"""The annotation codebook (final proposal, Appendix A, Table A.1).

A window is labelled with a misconception only when the structural condition
**and** at least one behavioural or outcome indicator are present; otherwise
it is labelled NONE.
"""

from __future__ import annotations

NONE = "NONE"

CODEBOOK = {
    "mutable_default": (
        "Mutable default argument",
        "The mutable default is relied on as if it were fresh on each call, and the student "
        "reacts to accumulated values",
        "The default is never mutated, or the pattern is corrected within a few seconds without "
        "investigation",
    ),
    "aliasing": (
        "Variable aliasing",
        "The student mutates one name and then inspects or expects the other to be unchanged",
        "A copy is introduced immediately, or both names are intentionally used as the same object",
    ),
    "identity_literal": (
        "Identity vs equality",
        "`is` is used to compare values and the student switches operators by trial",
        "The comparison is with None, or the operator is fixed once without further trial",
    ),
    "indentation_scope": (
        "Indentation scope",
        "Edits show the student expects a statement to run inside a block it is outside of",
        "A single indentation correction with no change in output expectation",
    ),
    "global_local": (
        "Global vs local scope",
        "The student assigns to a global name inside a function and struggles with the resulting "
        "behaviour",
        "The local name is clearly intended, or `global` is used correctly at once",
    ),
    "self_confusion": (
        "self confusion",
        "`self` is omitted or misused and the student repeatedly adds and removes it",
        "A one-off typo corrected immediately",
    ),
    "int_division": (
        "Integer vs float division",
        "`/` is used where an integer is expected and the student alternates operators or wraps "
        "with int() by trial",
        "A float result is actually intended",
    ),
}
LABELS = [*CODEBOOK, NONE]
