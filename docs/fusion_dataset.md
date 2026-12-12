# Fusion prompt format and instruction dataset (#14)

Final proposal §6.5. Each labelled real item becomes one chat example (system, user and
assistant), in three variants:

| Variant | The model sees | Used for |
|---|---|---|
| `fusion` | code + detector flags + behaviour features | the fusion model (#15) |
| `ast_only` | code + detector flags | ablation, Stage B (iii) (#16) |
| `behaviour_only` | behaviour features only | ablation, Stage B (iv) (#16) |

```bash
python scripts/build_fusion_dataset.py     # about 8 s
```

This writes `data/interim/fusion/fold{k}/{variant}/{train,val,test,heldout_2019}.jsonl` and
`data/interim/fusion/synthetic_ast_only_train.jsonl`. These files are git-ignored because they hold
dataset excerpts. `data/fusion_manifest.json` (committed) records:

- every file's example and label counts;
- every file's SHA-256;
- the system prompt's SHA-256;
- prompt lengths.

The code is in `models/fusion_data.py`.

## Prompt

**Decision time.** The prediction is made **30 s after the moment**: the flag onset for
candidates, or the window end for unflagged windows. This is the horizon the annotators judged,
and the prompt holds only information available by then.

- **System:** the task, the codebook rule ("pattern AND behaviour, else NONE") and the eight
  labels.
- **User**, in order:
  1. **File** name.
  2. **Code at the moment.** Numbered lines, flagged lines marked `>>`. Long files are cut to
     ±15 lines around the flags; unflagged files are cut to their first 60 lines.
  3. **Change over the next 30 s,** as a unified diff of at most 30 lines.
  4. **Detector flags:** each flag's misconception, line and message, or "No detector flag."
  5. **Behaviour.** 50 labelled numbers for each of two
     windows: the one containing the moment and the one ending 30 s later. A window with no
     events says "no activity recorded".
- **Assistant (target):** one line, `label: <LABEL>`.

**What is excluded on purpose:**

- **No raw timestamps.** Times are durations (seconds since the last edit or run, pause
  lengths), never clock values.
- **No trace text.** The edit/run trace the annotators read is not shown. The model gets the
  behaviour only as numbers, as §6.5 specifies.
- **No flags in the behaviour block.** The detector flags, `n_flags` and `flags_changed` appear
  only in the flags block, so `behaviour_only` truly lacks AST information.

**Confidence.** Confidence is not generated as text. At inference it is the softmax over the
eight label continuations after `label: `. That gives a score per label that can be calibrated
and thresholded (#17).

**Example** (`ast_only`, from an AI-written synthetic item, so no student code appears here):

```text
File: task0.py

Code at the moment (>> = flagged line):
     1 | # @@@@@@@@@@@@@@
     2 | # CS1400 - XL
     3 | # Assignment 12
     4 | 
     5 | for num in range(2, 10000):
     6 |     sumOfFactors = 0
>>   7 |     for k in range(1, num / 2 + 1):
     8 |         if num % k == 0:
     9 |             sumOfFactors += k
    10 |     if sumOfFactors == num:
    11 |         print(num, "is a perfect number")
    12 | 

Change over the next 30 s:
@@ -6,3 +6,3 @@
     sumOfFactors = 0
-    for k in range(1, num / 2 + 1):
+    for k in range(1, num // 2 + 1):
         if num % k == 0:

Detector flags:
- Integer vs float division (int_division), line 7: 'num / 2' uses '/', which always gives a float (7 / 2 == 3.5), but range() needs an int; use '//' or int()

Which label applies?
```

Target: `label: int_division`.

In `fusion` and `behaviour_only`, a behaviour block follows the flags, like this:

```text
Behaviour:
Window at the moment (30 s):
- edits: 12
- delete-retype reversals: 2
- seconds since last run: 6.65
- runs that raised an error: 1
- TypeError: 1
...
Window ending 30 s later (30 s):
- ...
```

**Prompt length (fold 0, characters):**

| Variant | Median | p95 | Max |
|---|---:|---:|---:|
| `fusion` | 3871 | 5024 | 6002 |
| `ast_only` | 1606 | 2748 | 3717 |
| `behaviour_only` | 2311 | 2328 | 2347 |

That is at most about 2,000 tokens, so a 2,048-token context covers every example.

## Splits and labels

The splits follow the student-grouped five-fold CV (#74), with the same items and labels as
Baselines A and B:

- the resolved shared labels;
- annotator A's labels elsewhere;
- candidates plus unflagged windows, including the extension.

Round *k* uses:

- **train:** 2021 folds other than *k* and *k* + 1;
- **val:** fold *k* + 1;
- **test:** fold *k*.

**heldout_2019** is the same in every round (Stage C).

Label counts (identical for the three variants):

| Round | Split | Examples | mutable_default | aliasing | identity_literal | indentation_scope | global_local | self_confusion | int_division | NONE |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | train | 399 | 0 | 0 | 1 | 8 | 0 | 10 | 11 | 369 |
| 0 | val | 128 | 0 | 0 | 0 | 1 | 5 | 5 | 5 | 112 |
| 0 | test | 141 | 0 | 0 | 1 | 2 | 2 | 2 | 2 | 132 |
| 1 | train | 404 | 0 | 0 | 1 | 9 | 2 | 7 | 9 | 376 |
| 1 | val | 136 | 0 | 0 | 1 | 1 | 0 | 5 | 4 | 125 |
| 1 | test | 128 | 0 | 0 | 0 | 1 | 5 | 5 | 5 | 112 |
| 2 | train | 400 | 0 | 0 | 1 | 8 | 7 | 10 | 10 | 364 |
| 2 | val | 132 | 0 | 0 | 0 | 2 | 0 | 2 | 4 | 124 |
| 2 | test | 136 | 0 | 0 | 1 | 1 | 0 | 5 | 4 | 125 |
| 3 | train | 405 | 0 | 0 | 2 | 4 | 7 | 12 | 11 | 369 |
| 3 | val | 131 | 0 | 0 | 0 | 5 | 0 | 3 | 3 | 120 |
| 3 | test | 132 | 0 | 0 | 0 | 2 | 0 | 2 | 4 | 124 |
| 4 | train | 396 | 0 | 0 | 1 | 4 | 5 | 12 | 13 | 361 |
| 4 | val | 141 | 0 | 0 | 1 | 2 | 2 | 2 | 2 | 132 |
| 4 | test | 131 | 0 | 0 | 0 | 5 | 0 | 3 | 3 | 120 |
| – | heldout_2019 | 530 | 0 | 0 | 0 | 24 | 16 | 0 | 25 | 465 |

**The data is very imbalanced and very small.** About 93% of the examples are NONE, and some
classes have 0–2 training examples in a round. For example, global vs local has no example in
round 0's training folds. Mutable default and aliasing have no real examples at all. #15 must
handle this, for example with class-weighted loss or by oversampling positives. The numbers
for those classes will be unstable either way.

## Synthetic data

- **Never in val or test.**
- **One optional extra training file:** `synthetic_ast_only_train.jsonl`. It holds the
  359 AI-written gate items (#88) whose intended label annotator B confirmed blind:
  int_division 8, NONE 71, indentation_scope 18, global_local 34, self_confusion 42, identity_literal 60, mutable_default 63, aliasing 63.
- **`ast_only` only.** These items have code but no recorded behaviour. Mixing them into
  `fusion` would teach the model that "no behaviour" means "synthetic positive".
- **Reporting.** Train with and without this file and report both, so its effect is visible
  (the #75 ablation rule).
