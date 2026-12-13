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

## Results so far: fusion variant

Each round trains 3 epochs. The epoch is chosen on the validation fold, and both the chosen
epoch and the last epoch are scored on the test fold.

| Round | Val macro-F1 (e1 / e2 / e3) | Chosen | Test, chosen | Test, e3 | Baseline A | Baseline B |
|---|---|---|---:|---:|---:|---:|
| 0 | 0.354 / 0.283 / 0.310 | e1 | 0.333 | 0.233 | 0.490 | 0.593 |

Round 0: training took 72.7 min on an L4 (mean loss 0.073), and scoring took about 15 min.

- **Earliest epoch chosen.** Validation picks epoch 1. Later epochs score no better on
  validation and worse on test, which fits the over-fitting seen in the pilot.
- **Epoch 3 differs from the pilot.** It scores 0.233 here against 0.333 in the pilot: one
  `identity_literal` item flips. GPU training is not bit-for-bit reproducible, and with 9 test
  misconceptions, one item moves macro-F1 by about 0.1. This is why only the five-round mean
  ± sd is a result.

## Cost

On an L4 (about 2.7 Colab compute units per hour), each run takes:

- about 70 min of training;
- about 15 min of scoring (3 epochs × 269 items).

Five rounds × three variants is about 21 GPU hours, within the proposal's 80-hour budget.
