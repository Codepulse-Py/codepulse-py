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
  - `adapter/`: the LoRA adapter;
  - `train_log.json`: training minutes and loss;
  - `predictions_{val,test}.csv`: the 8 label probabilities per item;
  - `run_config.json`: hyper-parameters, git commit, data SHA-256, GPU;
  - `metrics.json`: unweighted counts, for a quick look only.
- **Resuming.** If a run's adapter is already in Drive, the training cell loads it instead
  of training again, so a disconnect after training costs no GPU time.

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
- **Memory.** The 8 continuations are left-padded so they end together. Logits are
  computed only for the last few positions (`logits_to_keep`): full-vocabulary logits for
  8 × 2048 tokens do not fit in an L4.

Predictions are scored locally:

```bash
python scripts/score_fusion.py        # reads data/interim/runs/fold{k}_{variant}/
```

This copies Baseline A's evaluation: weighted precision, recall and F1, with the duplicate
cover rule (`evaluation/fusion_scores.py`). It pairs each round with Baselines A and B on the
same test fold, and writes `eval/results/fusion_cv.json`.

## Pilot: round 0, fusion variant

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

## Cost

Each run takes about 70 min of training and about 50 min of scoring, on an L4 at about
2.7 Colab compute units per hour. Five rounds × three variants is about 30 GPU hours. This
is within the proposal's 80-hour budget.
