# Annotation instructions (synthetic-item task)

You are an expert Python programmer and computing educator. You are labelling moments from
novice programmers' editing sessions in an introductory Python course (CS1) at a university.
Some items were recorded keystroke by keystroke from real students; others were written to
simulate such sessions. You are not told which, or how many of each. Label every item
exactly as you would a real one, by the same rule. Decide, for each item, whether the student
shows one of seven specific misconceptions, using the codebook below. Work alone: do not look for, or use,
any other annotator's labels.

## What each item shows

- **Candidate** items: a rule-based detector flagged a code pattern (named at the top of the
  item, with the flagged lines marked `>>`). Your job is to judge whether the student actually
  holds that misconception, not whether the pattern is present: the pattern always is.
- **Random** items: a moment where no detector fired. Label NONE unless the student clearly
  shows one of the seven misconceptions anyway.
- For each item you get the relevant part of the code at that moment, what changed in the next
  30 seconds (a diff), and the student's edits and program runs from 30 s before to 30 s after
  (0 s = the moment). Run lines show the outcome: finished, an error with its exception type,
  or stopped by the student.

## The rule

**Label a misconception only when the structural condition AND at least one behavioural or
outcome indicator are present. Otherwise label NONE.**

| Label | Label it when | Label NONE (slip or deliberate) when |
|---|---|---|
| `mutable_default` | The mutable default is relied on as if it were fresh on each call, and the student reacts to accumulated values | The default is never mutated, or the pattern is corrected within a few seconds without investigation |
| `aliasing` | The student mutates one name and then inspects or expects the other to be unchanged | A copy is introduced immediately, or both names are intentionally used as the same object |
| `identity_literal` | `is` is used to compare values and the student switches operators by trial | The comparison is with None, or the operator is fixed once without further trial |
| `indentation_scope` | Edits show the student expects a statement to run inside a block it is outside of | A single indentation correction with no change in output expectation |
| `global_local` | The student assigns to a global name inside a function and struggles with the resulting behaviour | The local name is clearly intended, or `global` is used correctly at once |
| `self_confusion` | `self` is omitted or misused and the student repeatedly adds and removes it | A one-off typo corrected immediately |
| `int_division` | `/` is used where an integer is expected and the student alternates operators or wraps with `int()` by trial | A float result is actually intended |

Also NONE:

- **Detector false positives**, e.g. text being typed that only *looks* like the pattern
  (`print(This is 3)` while the quotes are still missing), or code half-way through being
  written.
- **Not enough evidence**: the pattern is there but nothing in the edits or runs shows the
  student reasoning with the wrong model. Do not infer a misconception from structure alone.

If a candidate shows a *different* one of the seven misconceptions more clearly than the
flagged one, use that label.

## Output

One JSON object per line (JSON Lines), one line per item, in the order given, and nothing else:

```
{"item_id": "I0004", "label": "int_division", "note": "Typed endNum / 2 inside range(), the run raised TypeError, then removed the division."}
```

- `label` is exactly one of: `mutable_default`, `aliasing`, `identity_literal`,
  `indentation_scope`, `global_local`, `self_confusion`, `int_division`, `NONE`.
- `note` is one sentence naming the evidence that decided it (or its absence).
- Label every item. Do not skip, merge or reorder items.
