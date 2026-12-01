# Baseline A: rule-only AST detectors (#12)

Final proposal §6.3 (a). Baseline A is the seven AST detectors exactly as they run, with
**nothing learned**. When a detector's flag persists (a persistent candidate episode, #8),
Baseline A predicts that detector's misconception; otherwise it predicts NONE. Every later model
(Baseline B, the fusion model and its ablations) is compared with it on the same items and folds.

```bash
python scripts/baseline_rules.py
```

This writes `eval/results/baseline_rules.json`, which holds per-fold, pooled and 2019 results.
The code is in `evaluation/`.

## What is evaluated

- **Items.** The labelled verification sample (#10) plus the unflagged extension:
  - every persistent candidate episode;
  - random unflagged windows: 150 in the main sample plus 600 in the extension. That gives
    400 for 2021 (80 per fold) and 350 for 2019. The extension (`docs/annotation.md`) was added
    to measure the detectors' misses.

  **Real data only**: synthetic items (#88) are never evaluated.
- **Ground truth.** The resolved labels for the 123 shared items (#11), and annotator A's labels
  for the rest. Both annotators are AI models (`docs/annotation.md`).
- **Folds.** The 2021 cohort under student-grouped five-fold CV (#74). Round *k* tests on fold
  *k* and validates on fold *k* + 1. Baseline A has no parameters, so its validation figures
  equal its test figures across rounds; both are in the JSON. 2019 belongs to no fold and is
  reported separately as held out (Stage C uses it).
- **Weights.** Candidates have weight 1 (all are labelled). Each unflagged window is weighted by
  eligible ÷ sampled windows in its fold:
  - 2021: about 27,000 per fold, 136,872 in total;
  - 2019: 523,208.

  The false-positive rate is therefore per eligible window, not per sampled item.
- **Same moment, several detectors.** One moment can be flagged by more than one detector. If an
  item's true class was flagged at the same moment (same session, ±30 s) by another item, it is
  not counted as a miss. It still counts as a false positive for its own detector.

## Results: 2021, five-fold CV (test folds, mean ± sd)

| Misconception | Precision | Recall | F1 | FP rate (per eligible window) |
|---|---:|---:|---:|---:|
| Identity vs equality | 0.67 ± 0.58 | 1.00 ± 0.00 | 0.67 ± 0.58 | 0.0000 |
| Indentation scope | 0.08 ± 0.06 | 1.00 ± 0.00 | 0.14 ± 0.10 | 0.0010 |
| Global vs local | 0.12 ± 0.19 | 1.00 ± 0.00 | 0.18 ± 0.27 | 0.0003 |
| `self` confusion | 0.59 ± 0.27 | 1.00 ± 0.00 | 0.71 ± 0.20 | 0.0001 |
| Int vs float division | 0.42 ± 0.12 | 1.00 ± 0.00 | 0.58 ± 0.12 | 0.0002 |
| **Macro-F1** | | | **0.43 ± 0.09** | |

Mutable default and aliasing have no 2021 candidates and no 2021 positives, so they are absent.

**Pooled over the five 2021 test folds:**

| Misconception | Labelled positive | Flagged | Hits | Precision |
|---|---:|---:|---:|---:|
| Identity vs equality | 2 | 4 | 2 | 0.50 |
| Indentation scope | 11 | 147 | 11 | 0.07 |
| Global vs local | 7 | 45 | 7 | 0.16 |
| `self` confusion | 17 | 29 | 17 | 0.59 |
| Int vs float division | 18 | 43 | 18 | 0.42 |

## Held out: 2019 (not in any fold)

| Misconception | Flagged | Hits | Precision |
|---|---:|---:|---:|
| Mutable default | 4 | 0 | 0.00 |
| Identity vs equality | 1 | 0 | 0.00 |
| Indentation scope | 72 | 15 | 0.21 |
| Global vs local | 44 | 16 | 0.36 |
| Int vs float division | 59 | 25 | 0.42 |

**Misses in 2019.** 2 of 350 sampled 2019 unflagged windows
were labelled a misconception, both indentation scope: I0117 (main sample) and U0545
(extension). Scaled to the 523,208 eligible windows, the miss rate is
0.57% (exact 95% CI 0.07–2.05%). That is about
362–10,720 missed windows, so 2019 indentation recall is very low
(0.005). The windows overlap (30 s windows every 10 s), so missed *moments* are
fewer than missed windows.

## How to read this

- **Precision is the informative number.** Most persistent flags are not misconceptions under
  the codebook rule. Indentation scope is the clearest case: about 1 in 13 flags is a
  misconception. `self` confusion is the most precise, at about 0.59. This is what the
  behavioural features and the fusion model have to improve on.
- **Recall of 1.00 in 2021 is an artefact, not a result.** Misses can only appear in unflagged
  windows. None of the 400 sampled 2021 windows was labelled a misconception, so the
  point estimate is 0. The exact 95% upper bound on the miss rate is 0.92%, up to about
  1,256 of 136,872 eligible windows. That is much tighter than with
  the original 100 windows (3.0%), but it still allows more missed windows than there are
  verified positives. State this wherever Baseline A's recall or F1 is quoted.
- **The FP rate is tiny because the denominator is every eligible window.** It mixes episodes
  (the flags) with windows (the population). Quote it as "false flags per eligible 30 s window".
- **Small folds.** Each fold has 1–5 positives per class, hence the large standard deviations.
  The pooled table is the more stable view; the CV summary is what the proposal asks for.
- **Gate status.** Under real data alone, no class reaches 50 verified cases. With the
  supervisor-approved synthetic top-up, all seven do (`docs/synthetic_annotation.md`). The
  rule-only baseline is evaluated on real data only, so mutable default, aliasing and identity
  vs equality have almost no real evaluation items: 0, 0 and 2 positives in 2021.
- **Indentation consistency.** The author kept eight non-shared items, whose pattern was
  resolved to NONE on the shared items, as indentation scope (`docs/agreement.md`). They are
  all 2019, so they affect only the held-out 2019 figures, not the 2021 CV.
