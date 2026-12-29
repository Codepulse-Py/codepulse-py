# Replay of recorded sessions with the real model

`scripts/replay_sessions.py` plays recorded sessions through the code of the live app: the analysis
every 10 s, the indentation rule, the fine-tuned model ([serving.md](serving.md)) and the hint ladder
([interventions.md](interventions.md)). It is the end-to-end demo as long as the live app has no GPU
machine. [replay_harness.md](replay_harness.md) sends the sessions through the real service instead.

**Which sessions:** the 128 students of 2019 whose sessions no model was trained on
(`locked_test` in `data/split_2019_v2.json`).

**How it differs from the live app:** the clock is that of the recording, and lists take the place of
the database and the queue. A test runs one session through both this script and the worker, and the
decisions and hints are the same. 2019 does not record when a run ended, so a run ends at once.

## Result

Colab L4, 25 December 2026:

| | |
|---|---:|
| Students, sessions | 128, 467 |
| Edits, runs | 1,713,552, 28,641 |
| Decisions | 96: 60 by the model, 36 by the rule |
| `NONE` | 74 |
| A misconception, but below the threshold of 0.75 | 5 |
| **Flagged** | **17, in 8 sessions**: indentation scope 7, global vs local 6, integer vs float division 4 |
| Sessions with hints | 4 |
| Hints, levels 1 to 5 | 11: 6, 2, 1, 1, 1 |

- 6 of the 17 flags led to no hint: the student had already removed the pattern.
- **The model's own question was usable in 2 of 6 cases.** The other 4 did not pass the check
  (`checked_question`), so the student would have seen the template question.
- One session has 8 of the 11 hints. These students never saw a hint, so they could not react to it.
- **This is not a measure of quality.** The labels were not looked at here. The scores are in
  [finetune_v2.md](finetune_v2.md), and this half of 2019 has already been used twice for scoring.

| Time | median | p95 | longest |
|---|---:|---:|---:|
| Analysis of one look (117,415) | 1 ms | 62 ms | 1.0 s |
| Decision of the model (60) | 0.81 s | 1.06 s | 1.32 s |
| Question for a hint (6) | 3.8 s | 3.9 s | 4.2 s |

## Running it

```bash
python scripts/replay_sessions.py pack data/interim/sessions.jsonl.xz
```

Start the model with `notebooks/serve_v2.ipynb`, upload the file to `/content` and run cell 7. It takes
about 5 minutes and shows a page with the 12 sessions that have the most to see: code, answer,
probabilities and hints on a timeline.

**The file, the results and the page hold student code.** Keep them out of git and do not publish them.
