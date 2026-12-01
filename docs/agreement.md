# Inter-annotator agreement and resolution (#11)

Annotator A (`claude-opus-5-5`, all 598 items) and annotator B (Gemini Neon, the 123 shared
items) labelled independently, under the same frozen instructions (`docs/annotation.md`). Both
are AI models. The κ below is **agreement between two models**: it measures how consistently
the codebook can be applied, not whether the labels are correct.

Following Hoq et al., κ is reported **before and after** a resolution round.

```bash
python scripts/agreement.py report
```

The report is written to `data/labels/agreement.json`. The code is `annotation/agreement.py`.

## Before resolution (shared items, n = 123)

| | Value |
|---|---:|
| Raw agreement | 90.2% |
| **Cohen's κ** | **0.749** (target ≥ 0.80: **not met**) |
| Disagreements | 12 |

Per class (one-vs-rest κ; A's count / B's count / both):

| Label | A | B | Both | κ |
|---|---:|---:|---:|---:|
| Int vs float division | 8 | 7 | 7 | 0.929 |
| Global vs local | 8 | 8 | 7 | 0.866 |
| `self` confusion | 3 | 2 | 2 | 0.796 |
| Indentation scope | 12 | 8 | 6 | 0.566 |
| NONE | 92 | 98 | 89 | 0.723 |

Mutable default, aliasing and identity vs equality do not occur in the shared items.

Most disagreements involve **indentation scope**: 8 of the 12. Two patterns account for them:

- **Re-indenting at module level.** A function or loop body sits at module level and is
  re-indented with tabs across failing runs. A read this as a block-membership trial; B read it
  as whitespace repair.
- **Moving `break` / `continue`.** A single change of level, then a run.

**Supplementary.** The synthetic-gate task (#88) mixed in 90 real, non-shared items. On those,
A and B agree on 94.4% (κ = 0.827). B did not know which items were real. This adds evidence,
but it is not the pre-registered shared subset.

## Resolution round

1. **Discussion.** For each of the 12 disagreements, each annotator gets:
   - the item;
   - its own first-round label and note;
   - the other's first-round label and note;
   - the instructions in `annotation/ai_prompt_discussion.md` (keep or change; change only for
     evidence missed or misread, not to agree).

   Both see the *first-round* labels, so neither sees the other's revision.
2. **κ after** is computed on the labels after the discussion. Items agreed in the first round
   keep their labels.
3. **Adjudication.** Items still disputed are written to `data/labels/adjudication.csv`. **The
   author** decides each one (`final_label`, `reason`). This step is the author's, not a model's.
4. **Final labels.** `data/labels/resolved_shared.csv` holds every shared item with its final
   label and whether it was agreed or adjudicated.

### Annotator A's discussion (done)

`data/labels/discussion_A.csv`: A changed 8 of its 12 labels and kept 4.

| Change | Items |
|---|---|
| To NONE | I0048, I0060, I0084, I0089, I0166, I0363 |
| To the other annotator's misconception | I0117 (indentation scope), I0266 (global vs local) |
| Kept | I0301 (`self`), I0426 (indentation), I0431 (NONE), I0477 (indentation) |

A's main point is that whitespace repair (I0166, I0363) and a single `break` placement
(I0048, I0089) do not meet the rule.

### Annotator B's discussion (done)

`data/labels/discussion_B.csv`: B changed 3 of its 12 labels and kept 9.

| Change | Items |
|---|---|
| To the other annotator's misconception | I0301 (`self`), I0426 (indentation), I0477 (indentation) |

To repeat it:

```bash
python scripts/agreement.py packet --annotator B
python scripts/agreement.py ingest --annotator B --model "Gemini Neon <version>" \
    data/interim/annotation/packets/discussion/B/out.jsonl
```

### After the discussion (shared items, n = 123)

| | Before | After |
|---|---:|---:|
| Raw agreement | 90.2% | 99.2% |
| **Cohen's κ** | **0.749** | **0.979** |
| Disagreements | 12 | 1 |

Per-class κ after the discussion:

| Label | κ |
|---|---:|
| Int vs float division | 1.000 |
| Global vs local | 1.000 |
| `self` confusion | 1.000 |
| Indentation scope | 0.943 |
| NONE | 0.977 |

Of the 11 resolved disagreements, A moved on 8 and B on 3. The rise in κ is therefore mostly A
conceding, after seeing B's reasoning. It is not independent agreement. **Report κ before
resolution (0.749) as the reliability estimate**, and the after value as the outcome of the
resolution process.

### Adjudication (author, done)

One item, **I0431**, was still disputed after the discussion. Both annotators kept their labels:

| Annotator | Label | Reading |
|---|---|---|
| A | NONE | The rewritten `break` is unreachable, but the one run shows no reaction |
| B | indentation scope | Writing the `break` inside the `if` after `continue` and running it shows an expectation that the block belongs one level out |

**The author decided indentation scope** (`data/labels/adjudication.csv`).

### Final shared labels

`data/labels/resolved_shared.csv`: 123 items, of which 122 were agreed and 1 adjudicated.

| Label | Items |
|---|---:|
| NONE | 95 |
| Indentation scope | 10 |
| Global vs local | 8 |
| Int vs float division | 7 |
| `self` confusion | 3 |

## Consistency note for the gate (author's decision: keep)

The resolution read one pattern differently from A's first round. On the shared items, a
**module-level body re-indented with tabs across failing runs** was resolved as whitespace
repair (NONE): I0166 and I0363. A's non-shared labels for the same pattern were labelled
indentation scope:

| Group | Items |
|---|---|
| Same moment in three items | I0302, I0393, I0420 |
| Same moment in three items | I0398, I0428, I0459 |
| Single items | I0127, I0356 |

**The author decided to keep all eight as indentation scope.** Re-labelling non-shared items
after seeing B's reasoning would itself be a post-hoc change. The resolution therefore applies
only to the shared items it covered.

Disclose that the same pattern carries different labels inside and outside the shared subset:
NONE for 2 shared items, indentation scope for 8 non-shared items. Without these 8, real
indentation cases would be about 26 rather than 34.

## How to report

- κ before (0.749) and after (0.979), overall and per class, on the 123 shared items. Say that both
  annotators are AI models and that the resolution's adjudication is the author's.
- κ on the 90 real decoys (0.827) as supplementary evidence.
- The target κ ≥ 0.80 was **not met before resolution**. Any after-resolution value is
  inflated by design, because both models see each other's reasoning.
