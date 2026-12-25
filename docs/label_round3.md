# Label round 3: more cases from behaviour

All 448 lasting detector flags in both cohorts were already labelled, with 119 real misconceptions.
More labels therefore had to come from moments that the detectors do not flag.

## How moments were found

`mining/cues.py` starts from what the codebook asks for, in both cohorts:

- **errors that a wrong model causes**: a float where Python needs an integer, `UnboundLocalError`
  on a module-level name, a missing or extra `self`;
- **trial and error**: `/`, `//` or `int()` swapped on one line, `is` and `==` swapped, `self` or
  `global` added and removed, a copy added or removed, one statement run at different depths.

It found 2,019 moments. 1,859 were not labelled yet. A cue is not a label.

**An error counts only when the open file can explain it.** The file must parse and contain the
pattern. In 2021 the traceback also names the file, and it must be the one shown. The 2019 messages
do not name it, so a few 2019 items may show an error from another file; they are labelled NONE.

`annotation/round3.py` takes 445 of them: every cue of the classes with few cases and every error
cue, operator changes on a division with at least two cues, and 80 moved statements per cohort with
at least three. **This sample is chosen to hold many cases.** Its share of misconceptions says
nothing about how common they are.

## Labels

An AI model read every item with the unchanged codebook and instructions (`annotation/ai_prompt.md`).
The item's fold or test set was not shown.

| Label | 2021 | 2019 training | 2019 test | Round 3 | Before | Real cases now |
|---|---:|---:|---:|---:|---:|---:|
| `indentation_scope` | 26 | 17 | 23 | 66 | 34 | 100 |
| `int_division` | 20 | 8 | 15 | 43 | 43 | 86 |
| `self_confusion` | 34 | 0 | 0 | 34 | 17 | 51 |
| `global_local` | 3 | 8 | 10 | 21 | 23 | 44 |
| `identity_literal` | 0 | 0 | 1 | 1 | 2 | 3 |
| `mutable_default` | 0 | 0 | 0 | 0 | 0 | 0 |
| `aliasing` | 0 | 0 | 0 | 0 | 0 | 0 |
| **Misconceptions** | 83 | 33 | 49 | **165** | 119 | **284** |
| NONE | 181 | 46 | 53 | 280 | | |

How the rule was applied:

- `indentation_scope`: the same lines ran at two or more depths and were moved again, or the changed
  depth caused the error. Lines moved once, or as a block under a new loop, are NONE.
- `int_division`: the division caused the error, or the operator or `int()` was swapped back and
  forth between runs. One quick correction is NONE.
- `self_confusion`, `global_local`: the pattern caused the error shown, or was added and removed by
  trial. Using `global` correctly at once is NONE.

## Simulated sessions

Neither cohort shows mutable defaults or aliasing, and only three identity cases exist. These classes
can only be trained on simulated sessions. `synthetic/scenarios_rare.py` adds 14 programs for them,
written from the codebook, not from students' code. The set grows from 700 to **1,700**:

| | Misconception | NONE |
|---|---:|---:|
| mutable default, aliasing, identity (each) | 150 | 150 |
| the other four (each) | 100 | 100 |

The label follows from what happened in the session, and the runs are really executed. Simulated
sessions are **for training only**. The earlier set failed the check against real sessions
(`docs/finetune_v2.md`), and nothing here changes that.

The simulator's programs changed, so `scripts/build_fusion_v2.py` no longer gives the simulated file
whose hash is in `data/fusion_v2_manifest.json`. The version before this round does.

## Training files

`scripts/build_fusion_v3.py` writes them, with counts and hashes in `data/fusion_v3_manifest.json`.

- The v2 validation and test folds are unchanged. Round 3 items of a fold are in separate files.
- **New test set:** the 102 items of locked 2019 students (49 misconceptions) are in no training
  file. The same students' earlier items were scored before, but no model was trained on them.
- The final training file has 735 real examples, 200 of them misconceptions.

## Limits

- **One annotator so far.** The 89 shared items wait for annotator B, and agreement is not known.
  Until then these labels are weaker than those of the first rounds.
- The test items were read to label them, by the same kind of model that wrote the simulated
  programs. The programs were written after that reading.
- Scores for mutable default, aliasing and identity cannot be measured on real students.
- The live system asks the model only about detector flags. It does not look at these cues yet.

## Reproduce

```bash
python scripts/mine_cues.py
python scripts/round3.py prepare
python scripts/round3.py report
python scripts/build_fusion_v3.py
```
