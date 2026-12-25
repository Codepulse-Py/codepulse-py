# Fine-tune v2: a better classifier

The v1 model (`docs/finetune.md`) reached macro-F1 0.389 ± 0.186 on the 2021 folds, below the rules
(0.430) and XGBoost (0.484).

## Why v1 failed

- **All 62 errors are on detector candidates** (39 false alarms, 23 misses). It never erred on a
  window without a flag. The task it fails is: *is this pattern a misconception or a slip?*
- **It could not see the evidence.** The labels were decided on the order of edits and runs. The
  v1 prompt gives behaviour as about 100 numbers.
- **About 30 real positives per round**, and none for `global_local` in round 0.

**How high can a score go?** Before their discussion, the two annotators agreed with each other at
macro-F1 0.80 (213 items). A model cannot be expected to do much better than that on these labels.

## What changes

1. **Prompt** (`models/fusion_v2.py`): the edit and run trace that the annotators read replaces the
   numbers, and the codebook's rules are stated. This departs from proposal §6.5, which gives
   behaviour as features.
2. **2019 data.** Half of the 2019 students (`data/split_2019_v2.json`) are now used for training.
   This changes Stage C (#29): only the other half is still an unseen cohort test.
3. **Simulated sessions** (`synthetic/scenarios.py`, `synthetic/sessions.py`): 700, half of them
   NONE. An AI model wrote the programs and the simulator. Runs are really executed, the detector
   and trace code is the project's own, and the label follows from what happened in the session.
4. **Base models** are compared, not only Qwen2.5-Coder-7B.

The model is asked only about detector candidates, as in the live system. Without a flag the
answer is NONE.

## Rules fixed before training

- **2021 test folds** are the v1 folds, so v1, the baselines and v2 are scored on the same items.
  In round *k* the model and the epoch are chosen on validation fold *k* + 1 only (macro-F1, ties to
  the lower log loss).
- **The final model** is the configuration and epoch with the best validation macro-F1, pooled over
  the five rounds. It is trained on all of 2021 and the 2019 training half.
- **The 2019 locked half** is scored once, with the final model. No case in it was read while the
  prompt and the simulator were written.
- **Simulated sessions are in training only**, and a run without them is reported next to it.
- **2021 cases were not read** to write the simulator. The 2019 training half was.

## Training

`notebooks/finetune_v2.py` (Colab, started by `notebooks/finetune_v2.ipynb`): QLoRA, 4-bit nf4,
LoRA r 32, α 64, dropout 0.1 on all linear layers, learning rate 1e-4, 2 epochs, batch 8 by
gradient accumulation, at most 4,096 tokens, seed 1400. Real positives are repeated three times;
real NONE and simulated sessions are used once.

The 7B runs used an L4 GPU, the larger models an A100. The number of examples processed at a time
follows the GPU's memory and does not change the gradients, except for the dropout draws.

## Checks and departures

- **Simulated sessions can be told apart from real ones.** A classifier separates them with AUROC
  0.988 on shape features and 0.999 on text. The project's limit is 0.70, so this check **fails**.
  They are therefore used for training only and never count as evidence of performance.
- **The 27B model was stopped** after one epoch of round 0, to save compute. On that validation
  fold it had 42 of 48 right, the same as the 9B model, at three times the cost. This is not a full
  comparison.
- **Averaging the models' probabilities** was tried on the validation folds only, after the runs.
  Three combinations scored at most 0.653, below the best single model, and were dropped.
- **Two 2019 positives have no detector flag** (one in each half), so the system answers NONE and
  misses them.

## The choice, made on the validation folds

Macro-F1 on the five validation folds pooled (268 candidates, 55 positives). Written down before
the final model was trained and before the locked half was scored.

| Model | Data | Epoch 1 | Epoch 2 |
|---|---|---|---|
| Qwen2.5-Coder-7B | real | 0.361 | 0.541 |
| Qwen2.5-Coder-7B | real + simulated | 0.507 | 0.430 |
| Qwen3.5-9B | real | 0.470 | 0.630 |
| **Qwen3.5-9B** | **real + simulated** | **0.683** | 0.653 |

The rules reach 0.481 on the same items. The final model is Qwen3.5-9B with simulated sessions,
stopped after epoch 1 of the two-epoch schedule. `identity_literal` has two positives and counts
for a fifth of the score, so small differences between rows are not meaningful.

## Results: 2021 test folds

`python scripts/score_v2.py --locked` writes `eval/results/fusion_v2.json`. Same folds, items and
scoring as v1 and the baselines.

| | Rounds, mean ± sd | Folds pooled |
|---|---:|---:|
| **v2, configuration and epoch chosen per round** | **0.476 ± 0.083** | **0.482** |
| v1 fusion | 0.389 ± 0.186 | 0.444 |
| Baseline A (rules) | 0.430 | 0.481 |
| Baseline B (XGBoost) | 0.484 | |

- **By the rule fixed before training, v2 does not beat the baselines.** The gap is 0.045 ± 0.158
  to the rules and −0.008 ± 0.180 to XGBoost. The 95% interval of the pooled score is 0.34 to 0.68.
- **The choice per round is noisy.** It rests on 8 to 16 positives and picked four different
  configurations in five rounds.

Every configuration on the test folds, for information only:

| Model | Data | Epoch | Rounds | Pooled |
|---|---|---|---:|---:|
| Qwen2.5-Coder-7B | real | 1 | 0.495 ± 0.133 | 0.553 |
| Qwen2.5-Coder-7B | real | 2 | 0.394 ± 0.150 | 0.398 |
| Qwen2.5-Coder-7B | real + simulated | 1 | 0.431 ± 0.069 | 0.488 |
| Qwen2.5-Coder-7B | real + simulated | 2 | 0.506 ± 0.125 | 0.439 |
| Qwen3.5-9B | real | 1 | 0.450 ± 0.083 | 0.568 |
| Qwen3.5-9B | real | 2 | 0.542 ± 0.128 | 0.622 |
| Qwen3.5-9B (final configuration) | real + simulated | 1 | 0.543 ± 0.194 | 0.630 |
| Qwen3.5-9B | real + simulated | 2 | 0.638 ± 0.172 | 0.719 |

- **The final configuration** scores 0.543, which is 0.112 ± 0.184 above the rules and
  0.059 ± 0.112 above XGBoost. Neither gap is distinguishable from zero with five rounds. It was
  chosen on the pooled validation folds, which are the same students as the pooled test folds, so
  this figure is optimistic.
- **The last row is the highest, but it was not the choice.** Picking it now would be choosing on
  the test folds. It may only be used as a hypothesis for new data.

## Results: 2019 locked half, scored once

96 candidates of 128 students kept out of training, the prompt and the simulator. Final model.

| | Final model | Rules |
|---|---:|---:|
| Right | 76 of 96 | 28 of 96 |
| `int_division` F1 (13 cases) | 0.82 | 0.52 |
| `global_local` F1 (9 cases) | 0.80 | 0.60 |
| `indentation_scope` F1 (7 cases) | 0.00 | 0.28 |
| **Macro-F1** | **0.539** (95% 0.27 to 0.60) | 0.280 |

- **The 0.8 target is not reached.** Two of the three classes are at 0.8; no `indentation_scope`
  case is found.
- The rules' 0.280 also averages two classes for which they only raise false alarms. Over the three
  classes above they score 0.47.
- 15 of the model's 16 flags are right, and it misses 19 of 34 positive candidates. Five of the
  `indentation_scope` candidates are second views of a moment already counted, which is why the
  table has 7 cases and not 12.
- This half has no `self_confusion` or `identity_literal` positive, so it says nothing on them.
- It has now been used and cannot serve as an unseen test again.

## What this means

- The larger model helped more than the simulated sessions: on validation, 0.541 to 0.630 with real
  data only, then 0.683 with simulated sessions.
- `indentation_scope` was the class to work on. See the next section.
- The live pipeline still builds the v1 prompt. It needs the v2 prompt before this model can be
  served (#18).

## Follow-up: a rule for `indentation_scope`

**Why the model missed it.** In 8 of the 9 `indentation_scope` positives of that detector in the
2019 training half, the student runs the same statement (mostly `break`) at one depth after another.
The trace shows this only as `typed '\t' at line 38`, so the model has to work out the blocks.

**The rule** (`annotation/moves.py`). Follow each statement through the code at every run within
30 s of the moment. If one statement ran at two depths or more, the answer is `indentation_scope`,
otherwise NONE. It answers the candidates of the indentation detector; the model answers the others.
No model was trained again.

The rule and its limit of two were set on the 2019 training half, then scored on 2021:

| `indentation_scope`, candidates of its detector | Found | False alarms | Missed | F1 |
|---|---:|---:|---:|---:|
| 2019 training half (rule set here) | 8 | 6 | 1 | 0.70 |
| 2021 | 9 | 5 | 2 | 0.72 |

Macro-F1 of the whole system (`python scripts/score_v2.py --locked --indentation-rule`,
`eval/results/fusion_v2_rule.json`):

| | Model only | Model and rule | Rules | XGBoost |
|---|---:|---:|---:|---:|
| 2021, choice per round | 0.476 ± 0.083 | **0.563 ± 0.089** | 0.430 | 0.484 |
| 2021, folds pooled | 0.482 | **0.647** (95% 0.44 to 0.76) | 0.481 | |
| 2019 locked half, **second use** | 0.539 | 0.777 (95% 0.46 to 0.88) | 0.280 | |

- **Gaps on 2021:** +0.133 ± 0.133 to the rules and +0.080 ± 0.128 to XGBoost over five rounds.
- **The 0.777 is not a clean test.** The rule was written because the first score on this half showed
  that no `indentation_scope` case was found. No case in it was read, but the official result on
  unseen data stays 0.539. A clean figure needs newly labelled sessions.
- **Not all of the 2021 gain is the rule.** With the rule the validation folds pick another epoch in
  round 0, which also finds one `identity_literal` case.
- The final model stays the same: Qwen3.5-9B, real and simulated, epoch 1 (validation 0.732 with the
  rule, still the highest).
- **Label limit.** Whole blocks that are indented again are `indentation_scope` in 8 items and NONE
  in 2 (`docs/agreement.md`). Two of the 7 counted cases in the locked half are of this kind.
- The live pipeline does not use the rule yet. `session_content`, which it calls, already returns
  the states that the rule needs.
