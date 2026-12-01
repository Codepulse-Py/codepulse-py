# Verification of candidates (#10)

Detector candidates (#8) are structural patterns. Whether a student actually *holds* the
misconception is a judgement. These labels are the ground truth for every result: the 50-case
gate, the detectors' precision and recall, and the training and test labels of every model.

## Method change: two AI annotators

Final proposal §3.2.1 planned two human annotators:

- the author labels the full verification sample;
- a second annotator labels a shared subset of at least 20%;
- agreement is Cohen's κ ≥ 0.80, reported before and after resolution.

Because of time constraints, both annotators are now **AI models**, used with the same
written instructions:

| Annotator | Model | Items | Instructions |
|---|---|---|---|
| A | `claude-opus-5-5` | all 598 | `annotation/ai_prompt.md` |
| B | Gemini Neon (exact version recorded at ingest) | the 123 shared items | the same file |

`data/labels/annotators.json` records, for each label file:

- the model;
- the SHA-256 of the instructions;
- how many items it labelled.

**How this must be reported.**

- Label counts, precision and the 50-case gate are **model labels**, not human-verified labels.
- κ between A and B is **agreement between two models**. It shows how consistently the
  codebook can be applied. It does **not** show that the labels are correct: two models can
  share the same errors, and agreement between them may be higher than between two people.
- The thesis must say this wherever "verified" or κ appears. The AI-use disclosure (Appendix C)
  must describe both models' role as annotators.
- Supervisor approval of this deviation from §3.2.1 should be obtained and recorded.

**Recommended safeguard.** The author labels a random 50 of the 123 shared items blind in the
labelling tool (`serve --annotator H --shared`, below). Comparing those labels with A and B
estimates model accuracy against a person. Report that comparison next to the model-model κ.

**Controls in the pipeline.**

- **Same input.** Both models get the same instructions and the same rendering of each item:
  - code around the flagged and edited lines;
  - the diff of the next 30 s;
  - the edit and run trace.
- **Blind.** Neither packet contains the other's labels.
- **Validated.** Ingest rejects missing, duplicate or invalid labels.

## The sample (`data/labels/sample.csv`)

| Kind | Items | Why |
|---|---:|---|
| Candidate, 2021 | 268 | Every persistent candidate episode: the gate needs *verified* counts, so every candidate of a class near 50 must be checked |
| Candidate, 2019 | 180 | The same, for the cross-cohort test (Stage C) |
| Unflagged, 2021 | 100 | Random windows with no detector flag and no candidate within 60 s, 20 per CV fold. They estimate what the detectors miss |
| Unflagged, 2019 | 50 | The same, for 2019 |
| **Total** | **598** | **123 shared** with the second annotator: 20% of every stratum, at least one each |

- **Strata.** Candidates are stratified by cohort × misconception; unflagged windows by cohort ×
  fold.
- **Order.** Items are dealt round-robin across strata, in random order within each. If you stop
  partway, the labelled items are still a stratified sample.
- **NONE.** The NONE class comes from both sources the proposal names: candidates judged a slip
  or a deliberate choice, and unflagged windows judged NONE.

Rebuild with `python scripts/annotate.py prepare`. The sample is deterministic (seed 1400). It
also writes the item content (code and traces, copied from the dataset) to
`data/interim/annotation/items.jsonl`, which is not committed.

## Labelling

### AI annotators

```bash
python scripts/annotate.py packet --annotator A                              # 24 batches of 25 items
python scripts/annotate.py packet --annotator B --shared --batch-size 41     # 3 batches of 41
python scripts/annotate.py ingest --annotator A --model claude-opus-5-5 data/interim/annotation/packets/A/out_*.jsonl
```

- **Packets.** Each packet is the instructions followed by the items (`annotation/packet.py`).
  Packets are written to `data/interim/annotation/packets/<annotator>/`, which is not committed
  because it holds dataset excerpts.
- **Output.** The model returns JSON Lines: `item_id`, `label`, and a one-sentence `note`.
- **Ingest.** `ingest` validates the output and writes `data/labels/annotations_<annotator>.csv`.
- **Annotator B** follows `docs/annotator_b_task.md`.

### Human labelling tool

The browser tool is used for the human spot-check, and for any future human annotator:

```bash
python scripts/annotate.py serve --annotator H --shared   # spot-check on the shared items
```

Open `http://127.0.0.1:8765`. For each item the page shows:

- **Code at this moment**, with the flagged lines highlighted and scrolled into view, and **code
  30 s later**, to see whether the pattern was corrected;
- **what the detector found**, for candidates; random windows say so instead;
- **the student's edits and runs, ±30 s**: keystrokes merged into "typed '…'", pastes summarised,
  and runs with their outcome (finished, error with its exception type, or stopped);
- **the codebook** (Appendix A).

Press a label (keys `1`–`8`). It is saved straight away to `data/labels/annotations_<id>.csv`,
and the next unlabelled item opens. The tool resumes where you stopped. In `--shared` mode it
never shows other annotators' labels.

### The rule (Appendix A)

**Label a misconception only when the structural condition *and* at least one behavioural or
outcome indicator are present. Otherwise label NONE.**

| Misconception | Label it when | Label NONE (slip or deliberate) when |
|---|---|---|
| Mutable default | The default is relied on as if fresh on each call, and the student reacts to accumulated values | The default is never mutated, or is corrected within a few seconds without investigation |
| Variable aliasing | One name is mutated, then the other is inspected or expected unchanged | A copy is introduced immediately, or both names are meant as one object |
| Identity vs equality | `is` compares values and the student switches operators by trial | The comparison is with None, or the operator is fixed once |
| Indentation scope | Edits show the student expects a statement to run inside a block it is outside of | A single indentation fix, with no change in what output they expect |
| Global vs local | A global is assigned inside a function and the student struggles with the result | The local is clearly intended, or `global` is used correctly at once |
| `self` confusion | `self` is omitted or misused and repeatedly added and removed | A one-off typo, corrected immediately |
| Int vs float division | `/` is used where an int is needed and the student alternates operators or wraps with `int()` by trial | A float result is intended |

Practical points:

- **Candidates.** Judge the misconception the detector points to. If the window instead shows a
  *different* misconception, use that label.
- **Unflagged windows.** Label NONE unless the student clearly shows one of the seven
  misconceptions. Any such label counts as a **miss** by the detectors.
- **Detector false positives** are NONE. Examples: `print(This is 3)` (a string still being
  typed, matched as `is`); code the student is half-way through writing.

## Unflagged extension (misses)

The main sample has only 150 unflagged windows. That was too few to estimate how often the
detectors miss a misconception: one 2019 window (I0117) stood for about 10,500 missed moments.
The extension adds **600 more random unflagged windows**:

- 300 for 2021, 60 per fold;
- 300 for 2019.

They have the same eligibility rule as the main sample, a different seed (1401), and no overlap
with it. Their ids are U0001… and 120 of them (20%) are shared.

```bash
python scripts/annotate.py prepare-ext
python scripts/annotate.py packet --set ext --annotator A
python scripts/annotate.py packet --set ext --annotator B --shared --batch-size 40
python scripts/annotate.py ingest --set ext --annotator A --model claude-opus-5-5 \
    data/interim/annotation/packets/ext_A/out_*.jsonl
```

These write `data/labels/sample_ext.csv` and `data/labels/annotations_ext_<annotator>.csv`.

**Annotator A labelled all 600** under the same instructions. One window is a misconception:
U0545, 2019, indentation scope. The other 599 are NONE.

How A labelled them: batches 1–5 were read item by item. For the rest, every item whose trace
had any of the following was read in full:

- a run error;
- an edit touching `/`, `//`, `int(`, `is`, `==`, `self`, `global`, `break`, `return` or
  `continue`;
- a mutable default, `.append`, `.sort` or `.copy`;
- two or more indentation edits.

Items with none of these were labelled NONE. They cannot meet the codebook rule, which needs a
behavioural indicator. This screening is part of the method and should be disclosed.

**Annotator B (Gemini Neon)** labelled the 120 shared extension items blind
(`docs/annotator_b_task.md`). B agreed with A on all 120 (100%); every one is NONE.

- **κ is not reported here.** Both raters used a single label, so κ is undefined: chance
  agreement is already 100%. Report the raw agreement (120/120) instead. U0545, the one
  extension miss, is not in the shared subset.
- **No adjudication was needed.** `data/labels/resolved_ext_shared.csv` holds the agreed labels.
  Baseline A uses it automatically, and its results are unchanged.

## Agreement (#11, #41)

Results and the resolution round: `docs/agreement.md`. Before resolution, κ = 0.749 on the 123
shared items (target 0.80 not met).

1. **Independent labelling.** B labels the 123 shared items from its own packets
   (`docs/annotator_b_task.md`), without A's labels.
2. **Agreement before resolution.** κ overall and per class on the shared items.
3. **Resolution.** For each disagreement, the author reads both models' notes and the item, and
   records a resolved label with a reason. κ after resolution is reported next to the value
   before it, following Hoq et al., and the resolution is described as the author's.
4. **Spot-check.** The author's own blind labels on 50 shared items, compared with A and B
   (see above).

The calibration round planned for two people (20 non-shared items labelled together) does not
apply: both models get identical written instructions, and changing them after seeing B's
labels would bias κ. The instructions are frozen. Their SHA-256 is recorded at each ingest.

## Results

```bash
python scripts/annotate.py export
```

This writes `data/labels/verified.csv`: the sample with annotator A's labels. It replaces the
`test_verified.csv` named in #10, because the five-fold CV (#74) needs labels for every fold, not
one test split. Under the method change, "verified" means *labelled by annotator A*. It also
prints, per misconception:

- candidates;
- candidates labelled so far;
- **verified** (labelled as that misconception);
- precision;
- the **real 50-case gate** (across both cohorts).

For unflagged windows it prints how many were labelled as a misconception: the detectors' miss
rate.

### Annotator A (`claude-opus-5-5`, all 598 items)

| Misconception | Candidates | Labelled as the misconception | Precision | Gate (≥ 50) |
|---|---:|---:|---:|---|
| Mutable default | 4 | 0 | 0.00 | below |
| Variable aliasing | 0 | 0 | – | below |
| Identity vs equality | 5 | 2 | 0.40 | below |
| Indentation scope | 219 | 27 | 0.12 | below |
| Global vs local | 89 | 23 | 0.26 | below |
| `self` confusion | 29 | 17 | 0.59 | below |
| Int vs float division | 102 | 44 | 0.43 | below |

Overall, 122 of 598 items carry a misconception label. Nine candidates were relabelled as
indentation scope: 7 global vs local candidates and 2 int vs float division candidates. In
these, function or loop bodies were left at module level and re-indented across failing runs.
This brings the indentation scope total to 36. No unflagged window was labelled as a
misconception (0 of 150).

Caveats:

- **Single annotator.** These are one model's labels. B and the resolution round may change them.
- **The gate fails for every class under A.** The rule needs behavioural evidence *inside the
  ±30 s window*. Many candidates show the pattern with no run or reaction in that window, and
  are therefore NONE. The closest class is int vs float division, at 44 of 50.
- **What this means for the claims.** This affects which claims RQ1–RQ3 can make. Options:
  - widen the window;
  - accept a lower gate for exploratory classes;
  - report detector-level (structural) results alongside.

  These are decisions for the author and supervisor, not for the annotators.
- **A sanity check, not agreement.** An earlier exploratory run of the same model, under an
  earlier draft of the instructions, agreed with A on 90.8% of items (κ = 0.75). Because the
  instructions differed, this is not part of the reported agreement.
