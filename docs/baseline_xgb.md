# Baseline B: XGBoost on window features (#13)

Final proposal §6.3 (b). Baseline B is a gradient-boosted tree classifier (XGBoost
3.4.1) on the Algorithm 2 window features. It uses the same items, labels,
folds and metrics as Baseline A (`docs/baseline_rules.md`), so the two can be compared item for
item.

```bash
python scripts/baseline_xgb.py        # about 10 s
```

The results here were produced with XGBoost 3.4.1 (Python ≥ 3.12). CI on Python 3.11 uses
3.2.0 for the unit tests only. On macOS, XGBoost needs the OpenMP runtime: `brew install libomp`.

This writes `eval/results/baseline_xgb.json`. The code is `evaluation/baseline_xgb.py`.

## Setup

- **Items and truth** are Baseline A's:
  - labelled candidates and unflagged windows (main sample plus extension);
  - the resolved shared labels, with annotator A's labels elsewhere;
  - **real data only**.
- **Features** (118). Each item gets two windows' worth of the 52 window features
  and 7 detector flags:
  - `at_`: the window containing the moment (the flag onset, or the unflagged window);
  - `post_`: the first window ending 30 s or more later.

  Together they cover the ±30 s the annotators saw. Missing windows (no events) are left
  missing.
- **Model.** Multi-class `multi:softprob` over the 8 labels, with class-balanced sample
  weights. The tree method is `hist`, run with seed 1400 and one thread, so the results are
  deterministic (checked by re-running).
- **Tuning.** Round *k* trains on the three folds other than *k* and *k* + 1. It picks
  hyper-parameters by macro-F1 on tune fold *k* + 1, over this grid:
  - depth 2 or 4;
  - 100 or 300 rounds;
  - η 0.05 or 0.1.

  It then refits on the training folds and scores test fold *k*. The unflagged windows'
  population weights are used for evaluation only, exactly as for Baseline A.
- **No synthetic data.** The #9 synthetic windows failed validation (#75). The #88 synthetic
  gate items are code snippets without window features, so they cannot train this model. A
  with-and-without-synthetic comparison belongs to the fusion model, whose input is code and
  traces.

## Results: 2021, five-fold CV (test folds, mean ± sd)

| Misconception | B precision | B recall | B F1 | A precision | A F1 |
|---|---:|---:|---:|---:|---:|
| Identity vs equality | 0.67 ± 0.58 | 1.00 ± 0.00 | 0.67 ± 0.58 | 0.67 ± 0.58 | 0.67 ± 0.58 |
| Indentation scope | 0.57 ± 0.43 | 0.44 ± 0.38 | 0.40 ± 0.25 | 0.08 ± 0.06 | 0.14 ± 0.10 |
| Global vs local | 0.17 ± 0.29 | 0.10 ± 0.14 | 0.07 ± 0.14 | 0.12 ± 0.19 | 0.18 ± 0.27 |
| `self` confusion | 0.58 ± 0.14 | 0.81 ± 0.18 | 0.66 ± 0.09 | 0.59 ± 0.27 | 0.71 ± 0.20 |
| Int vs float division | 0.58 ± 0.17 | 0.73 ± 0.18 | 0.64 ± 0.16 | 0.42 ± 0.12 | 0.58 ± 0.12 |
| **Macro-F1** | | | **0.48 ± 0.10** | | **0.43 ± 0.09** |

**B − A macro-F1, paired by fold: +0.05 ± 0.10.**

| Test fold | Tune fold | Chosen parameters | B macro-F1 | A macro-F1 |
|---:|---:|---|---:|---:|
| 0 | 1 | depth 2, 100 rounds, η 0.1 | 0.59 | 0.49 |
| 1 | 2 | depth 2, 100 rounds, η 0.05 | 0.36 | 0.48 |
| 2 | 3 | depth 2, 300 rounds, η 0.1 | 0.58 | 0.51 |
| 3 | 4 | depth 4, 100 rounds, η 0.1 | 0.43 | 0.31 |
| 4 | 0 | depth 2, 100 rounds, η 0.1 | 0.45 | 0.36 |

- **Better than A where behaviour separates the cases:**
  - **indentation scope:** precision 0.08 → 0.57, F1 0.14 → 0.40;
  - **int vs float division:** precision 0.42 → 0.58, F1 0.58 → 0.64.

  It does this by declining flags that the behaviour does not support.
- **Worse than A elsewhere:**
  - **global vs local:** F1 0.07 vs 0.18. With 7 positives in 2021 and a few per training split, the trees barely learn it.
  - **`self` confusion:** F1 0.66 vs 0.71, because B misses some cases (recall 0.81).
- **Overall, a small gain that is not reliable.** Macro-F1 improves by +0.05, with a fold-to-fold spread of 0.10. With 1–5 positives per class per fold, the CV cannot establish the difference.
- **B's recall is a real number; A's is not.** B's recall is measured against labelled positives that it can miss. Baseline A's recall of 1.00 is an artefact (`docs/baseline_rules.md`). Compare precision first.

## Held out: 2019 (trained on all labelled 2021 items)

The parameters are those chosen most often across the CV rounds.

| Misconception | B precision | B recall | A precision | A recall |
|---|---:|---:|---:|---:|
| Mutable default | – | – | 0.00 | – |
| Identity vs equality | 0.00 | – | 0.00 | – |
| Indentation scope | 0.27 | 0.00 | 0.21 | 0.00 |
| Global vs local | 0.60 | 0.75 | 0.36 | 1.00 |
| Int vs float division | 0.49 | 0.76 | 0.42 | 1.00 |
| **Macro-F1** | | **0.32** | | **0.23** |

On the other cohort, B is more precise than A for every class where either finds a true case. It pays for this in
recall: it drops some true global vs local and int vs float division cases. Like A, it finds
almost none of the indentation-scope misses that the unflagged sample implies.

## What drives the predictions (mean |SHAP|, misconception classes, test folds)

| Rank | Feature | Mean \|SHAP\| |
|---:|---|---:|
| 1 | `at_flag_identity_literal` | 2.00 |
| 2 | `at_flag_int_division` | 1.78 |
| 3 | `at_flag_global_local` | 1.38 |
| 4 | `post_n_classes` | 1.29 |
| 5 | `at_flag_indentation_scope` | 0.88 |
| 6 | `at_flag_self_confusion` | 0.82 |
| 7 | `at_secs_since_last_run` | 0.61 |
| 8 | `post_iei_median_s` | 0.58 |
| 9 | `at_jump_max` | 0.57 |
| 10 | `post_secs_since_last_run` | 0.54 |

The detector flags at the moment dominate. B is mostly deciding *which flags to trust*.
Behavioural features follow: time since the last run, typing rhythm, edit jumps, and class
structure. This is the signal the fusion model is meant to use more fully. Gain importance is
in the JSON.

## Limitations

- **Very few positives** (2021: 2–18 per class). Per-fold estimates are unstable, and some
  classes have no positives in some folds.
- **Exploratory classes cannot be assessed.** Mutable default and aliasing have no real 2021
  cases, so neither baseline can be evaluated on them.
- **AI-model labels** (`docs/annotation.md`). The labels are model labels, not
  human-verified.
