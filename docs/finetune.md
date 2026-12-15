# LoRA fine-tune of the fusion classifier (#15)

Final proposal §6.5. **Qwen/Qwen2.5-Coder-7B-Instruct** is fine-tuned with LoRA on the
fusion instruction dataset (#14, `docs/fusion_dataset.md`). It is trained once per
cross-validation round and variant, and scored on the same items, labels and population
weights as Baselines A and B.

## Where it runs

Training runs on Google Colab, from `notebooks/finetune_fusion.ipynb`:

- **GPU.** Use an L4 (24 GB, bf16). The notebook also runs on the free T4 (fp16), about 2–3×
  slower. Precision is picked from the GPU.
- **Model.** Loaded from the Hugging Face Hub; no token is needed.
- **Inputs.** `fusion_data.zip`, a zip of `data/interim/fusion` built by
  `python scripts/build_fusion_dataset.py`. Upload it to session storage (Files panel), or
  put it at `MyDrive/codepulse/fusion_data.zip`.
- **Outputs**, in Google Drive under `MyDrive/codepulse/runs/fold{k}_{variant}/`:
  - `adapter_e{1,2,3}/`: the LoRA adapter after each epoch;
  - `train_log.json`: training minutes, loss and loss history;
  - `predictions_{val,test}_e{n}.csv`: the 8 label probabilities per item, for each epoch;
  - `run_config.json`: hyper-parameters, git commit, data SHA-256, GPU;
  - `metrics.json`: unweighted counts, for a quick look only.
- **Resuming.** If a run's last adapter is already in Drive, the run is not trained again,
  so a disconnect after training costs no GPU time.

**Data.** Nothing is pushed to the Hugging Face Hub: the prompts contain student code from
the research datasets. The adapters and predictions stay in the user's Google Drive.

## Recipe

The issue's hyper-parameters, with the issue's QLoRA fallback:

| Setting | Value |
|---|---|
| Base model | 4-bit NF4, double quantisation (QLoRA) |
| LoRA | r = 64, α = 128, dropout 0.05, all linear layers |
| Optimiser | paged AdamW 8-bit, lr 2e-4, cosine schedule, 3% warm-up |
| Batch | 1 × 4 gradient accumulation (effective 4) |
| Epochs | 3 |
| Max length | 2048 tokens (long prompts keep their end) |
| Seed | 1400 |

- **Loss.** Only the assistant line (`label: <LABEL>`) is trained.
- **Imbalance.** About 93% of training items are NONE. Each misconception example is
  repeated 4 times (round 0: 399 items become 489).

## Scoring

The confidence for each label is the model's probability of that label's tokens after
`label:`, renormalised over the 8 labels.

- **Same tokens as training.** The prompt and the answer are tokenised separately, as in
  training. Each label keeps its leading space (`" int_division"`). An assert checks the
  split.
- **Prompt read once.** The prompt is run once, and its key/value cache is shared by the 8
  label continuations. Logits are computed only where they are needed (`logits_to_keep`).
  Full-vocabulary logits for 8 × 2048 tokens do not fit in an L4.
  - Checked against reading the prompt 8 times, on 30 round 0 validation items: the same
    top label for 30 of 30, and probabilities within 0.003.
  - About 1.1 s per item, against about 11 s.

## Choosing the number of epochs

The recipe trains for 3 epochs, and the adapter is saved after each one. Each epoch's
adapter scores the validation fold (*k* + 1) and the test fold (*k*).

- **Choice.** For each round, the epoch with the best validation macro-F1 is used; ties go
  to fewer epochs. The test fold never takes part in the choice. Baseline B chooses its
  hyper-parameters the same way.
- **Reporting.** Both are reported:
  - the validation-chosen epoch (the main result);
  - the last epoch, the issue's fixed recipe.

This answers the pilot's sign of over-fitting (next section) without tuning on test.

Predictions are scored locally:

```bash
python scripts/score_fusion.py        # reads data/interim/runs/fold{k}_{variant}/
```

This copies Baseline A's evaluation: weighted precision, recall and F1, with the duplicate
cover rule (`evaluation/fusion_scores.py`). It pairs each round with Baselines A and B on the
same test fold, and writes `eval/results/fusion_cv.json`.

## Pilot: round 0, fusion variant (3 epochs, before per-epoch saving)

| | |
|---|---|
| GPU | NVIDIA L4 |
| Training | 369 steps, 70.7 min, mean loss 0.072 |
| Scoring | 269 items (val 128, test 141), about 11 s per item |

Test fold 0, on the same 141 items:

| Model | Macro-F1 |
|---|---:|
| Baseline A (rules) | 0.490 |
| Baseline B (XGBoost) | 0.593 |
| Fine-tuned fusion | 0.333 |

Test fold 0 has only 9 misconceptions, so one item moves a class's F1 a lot:

| Class | Support | Fusion TP / FP / FN | Baseline B TP / FP / FN |
|---|---:|---|---|
| identity_literal | 1 | 1 / 0 / 0 | 1 / 0 / 0 |
| self_confusion | 2 | 2 / 2 / 0 | 2 / 1 / 0 |
| int_division | 2 | 0 / 1 / 2 | 1 / 1 / 1 |
| indentation_scope | 2 | 0 / 0 / 2 | 1 / 0 / 1 |
| global_local | 2 | 0 / 0 / 2 | 0 / 0 / 2 |

What the pilot shows:

- **It is conservative.** It predicted a misconception for 6 of 141 items. Baseline A
  flagged far more, at the cost of many false positives.
- **It cannot predict global_local.** The class has no training example in round 0.
- **It is over-confident.** For 92% of test items the top label has probability above 0.99,
  and the training loss falls below 0.01 by the third epoch. This points to over-fitting a
  small training set.

One round is not a result. The full comparison needs the five rounds (mean ± sd), as for
Baselines A and B.

The pilot's outputs are kept in Drive as `pilot_fold0_fusion`. Round 0 is then retrained
with per-epoch adapters, so all five rounds use the same procedure. GPU training is not
bit-for-bit reproducible, so its epoch-3 numbers may differ slightly from the pilot's.

## Results: fusion variant

Each round trains 3 epochs. The epoch is chosen on the validation fold, and both the chosen
epoch and the last epoch are scored on the test fold.

| Round | Val macro-F1 (e1 / e2 / e3) | Chosen | Test, chosen | Test, e3 | Baseline A | Baseline B |
|---|---|---|---:|---:|---:|---:|
| 0 | 0.354 / 0.283 / 0.310 | e1 | 0.333 | 0.233 | 0.490 | 0.593 |
| 1 | 0.583 / 0.464 / 0.464 | e1 | 0.133 | 0.200 | 0.480 | 0.357 |
| 2 | 0.372 / 0.376 / 0.238 | e2 | 0.512 | 0.310 | 0.512 | 0.583 |
| 3 | 0.282 / 0.303 / 0.259 | e2 | 0.347 | 0.350 | 0.312 | 0.435 |
| 4 | 0.470 / 0.229 / 0.200 | e1 | 0.618 | 0.330 | 0.358 | 0.450 |
| **Mean ± sd (5 rounds)** | | | **0.389 ± 0.186** | 0.285 ± 0.065 | 0.430 | 0.484 |

Training took 72–76 min per round on an L4 (mean loss 0.07–0.11).

Paired over the five rounds, the fine-tuned model (epoch chosen on validation) is
0.041 ± 0.226 below Baseline A and 0.095 ± 0.169 below Baseline B. Neither gap is
distinguishable from zero with five rounds (paired t ≈ −0.4 and −1.3).

- **Epoch choice.** Validation picks epoch 1 or 2, never epoch 3. Across rounds the chosen
  epoch scores better on test than the last epoch (0.389 against 0.285), which fits the
  over-fitting seen in the pilot.
- **Against the baselines.** The model beats both baselines in round 4 (0.618), beats
  Baseline A in round 3 and ties it in round 2. It is below both in rounds 0 and 1.
- **Per class (chosen epochs, five rounds summed, TP / FP / FN).** `int_division` 14 / 13 / 4,
  `self_confusion` 12 / 11 / 5, `indentation_scope` 4 / 9 / 7, `identity_literal` 2 / 2 / 0,
  `global_local` 0 / 4 / 7. `global_local` is never found, and in later rounds most errors
  are false alarms rather than misses.
- **Round 0, epoch 3 differs from the pilot.** It scores 0.233 here against 0.333 in the pilot: one
  `identity_literal` item flips. GPU training is not bit-for-bit reproducible, and with 9 test
  misconceptions, one item moves macro-F1 by about 0.1. This is why only the five-round mean
  ± sd is a result.

## Results: AST-only variant (ablation)

Same recipe, folds and scoring as the fusion variant. Only the prompt changes: it holds the
code features and no keystroke behaviour. The test items are the same as for fusion in every
round, so the two variants are compared round by round.

| Round | Val macro-F1 (e1 / e2 / e3) | Chosen | Test, chosen | Test, e3 | Baseline A | Baseline B |
|---|---|---|---:|---:|---:|---:|
| 0 | 0.417 / 0.333 / 0.283 | e1 | 0.248 | 0.314 | 0.490 | 0.593 |
| 1 | 0.790 / 0.394 / 0.394 | e1 | 0.283 | 0.354 | 0.480 | 0.357 |
| 2 | 0.372 / 0.542 / 0.479 | e2 | 0.431 | 0.544 | 0.512 | 0.583 |
| 3 | 0.282 / 0.376 / 0.381 | e3 | 0.367 | 0.367 | 0.312 | 0.435 |
| 4 | 0.203 / 0.548 / 0.348 | e2 | 0.282 | 0.413 | 0.358 | 0.450 |
| **Mean ± sd (5 rounds)** | | | **0.322 ± 0.075** | 0.398 ± 0.089 | 0.430 | 0.484 |

Training took 33–36 min per round on an L4 (mean loss 0.08–0.11). The prompts are about
half as long as the fusion prompts.

- **Against the baselines.** With the epoch chosen on validation, AST-only is 0.108 ± 0.116
  below Baseline A (paired t ≈ −2.1) and 0.162 ± 0.112 below Baseline B (t ≈ −3.2). It beats
  Baseline A only in round 3.
- **Against fusion.** With the chosen epoch, fusion is 0.067 ± 0.179 above AST-only (t ≈ 0.8).
  Fusion is ahead in rounds 0, 2 and 4, and behind in rounds 1 and 3. Five rounds cannot
  separate them.
- **Epoch choice runs the other way.** For AST-only the last epoch beats the chosen epoch on
  test (0.398 against 0.322), the reverse of fusion. At the last epoch AST-only is ahead of
  fusion in every round (by 0.114 ± 0.083, t ≈ −3.1). Validation macro-F1 rests on 7–16
  positives per round, so it is a noisy guide to the epoch. Both numbers are reported, and the
  rule (choose on validation) is the one fixed before the runs.
- **Per class (chosen epochs, five rounds summed, TP / FP / FN).** `self_confusion` 15 / 9 / 2,
  `int_division` 12 / 10 / 6, `indentation_scope` 1 / 5 / 10, `identity_literal` 0 / 2 / 2,
  `global_local` 0 / 3 / 7. Against fusion, AST-only misses more `indentation_scope` (10
  against 7 FN) and both `identity_literal` items. `global_local` is not found by either.

## Results: behaviour-only variant (ablation)

Same recipe, folds, items and scoring. The prompt holds the keystroke-behaviour features and
no code features.

| Round | Val macro-F1 (e1 / e2 / e3) | Chosen | Test, chosen | Test, e3 | Baseline A | Baseline B |
|---|---|---|---:|---:|---:|---:|
| 0 | 0.000 / 0.003 / 0.271 | e3 | 0.000 | 0.000 | 0.490 | 0.593 |
| 1 | 0.000 / 0.000 / 0.000 | e1 | 0.000 | 0.000 | 0.480 | 0.357 |
| 2 | 0.001 / 0.143 / 0.111 | e2 | 0.002 | 0.003 | 0.512 | 0.583 |
| 3 | 0.000 / 0.000 / 0.000 | e1 | 0.000 | 0.133 | 0.312 | 0.435 |
| 4 | 0.000 / 0.000 / 0.000 | e2 | 0.002 | 0.133 | 0.358 | 0.450 |
| **Mean ± sd (5 rounds)** | | | **0.001 ± 0.001** | 0.054 ± 0.072 | 0.430 | 0.484 |

Training took 49–52 min per round on an L4. The final training loss (0.18–0.26) is about
twice that of the other variants: the model cannot fit the labels from behaviour alone.

- **No usable signal.** With the chosen epoch, behaviour-only is 0.429 ± 0.089 below
  Baseline A (paired t ≈ −10.8) and 0.483 ± 0.101 below Baseline B (t ≈ −10.6).
- **What the model does.** Over the five chosen epochs it flags 82 of 668 test items, and 11 of
  the 82 are the right misconception. 66 of the flags fall on NONE items, which stand for many
  students in the population weights, so macro-F1 stays near 0. In rounds 1 and 3 it flags
  nothing. The epoch-3 scores of 0.133 in rounds 3 and 4 each come from one or two correct items.
- **Round 0** has no `global_local` item in its training split for this variant.

## Variant comparison

Test macro-F1, epoch chosen on validation, mean ± sd over the same five rounds and items:

| Variant | Prompt | Test macro-F1 | − Baseline A | − Baseline B |
|---|---|---:|---:|---:|
| Fusion | code + behaviour | 0.389 ± 0.186 | −0.041 ± 0.226 | −0.095 ± 0.169 |
| AST-only | code | 0.322 ± 0.075 | −0.108 ± 0.116 | −0.162 ± 0.112 |
| Behaviour-only | behaviour | 0.001 ± 0.001 | −0.429 ± 0.089 | −0.483 ± 0.101 |
| Baseline A (rules) | | 0.430 | | |
| Baseline B (XGBoost) | | 0.484 | | |

- The code features carry the signal. Behaviour alone does not separate the classes.
- Adding behaviour to code (fusion against AST-only) gains 0.067 ± 0.179 with the chosen epoch.
  That is not distinguishable with five rounds, and at the last epoch the order reverses.
- Fusion is the only fine-tuned variant whose gap to the baselines is not distinguishable
  from zero.

## Cost

On an L4 (about 2.7 Colab compute units per hour), each run takes:

- about 70–75 min of training for fusion, about 35 min for AST-only, about 50 min for
  behaviour-only;
- about 7–10 min of scoring (3 epochs × about 270 items; the prompt is read once per item).

The 15 runs and the pilot took about 17 GPU hours, within the proposal's 80-hour budget.
