# Synthetic cases towards the 50-case gate

**Supervisor-approved method change (December 2026).** Final proposal §3.2.1 counts only
verified *real* cases towards the 50-case gate. Under annotator A's labels, no misconception
reaches 50 (`docs/annotation.md`). The supervisor asked for AI-generated synthetic data to be
used to reach the threshold. The gate is therefore now:

> **real cases + blind-confirmed synthetic cases ≥ 50**, always reported as two separate
> numbers (e.g. "44 real + 8 synthetic").

## What must be disclosed

- **Validation result.** The synthetic data from #9 failed the panel-requested validation in
  #75: a discriminator separated synthetic from real windows with AUROC ≥ 0.99, against a limit
  of 0.70. The new items here are not windows from that generator, but they are not shown to be
  realistic either. State this as a limitation.
- **How synthetic each class is.** Classes with no or few real cases would pass the gate almost
  entirely on synthetic data:
  - mutable default: 0 real;
  - aliasing: 0 real;
  - identity vs equality: 2 real.

  Report each class's synthetic share (`synthetic_share` in the gate report). Results for those
  classes describe the detectors' and model's behaviour on simulated sessions, not on students.
- **Not independent cases.** The items come from two scenario templates per class, varied in
  names, numbers and timing. Fifty such items are fewer than fifty independent cases. Each
  item's `scenario` field records its template.
- **Generator.** The items were written by an AI model (`claude-opus-5-5`). That model is also
  annotator A, so A does not label them. Their blind check is by annotator B.
- **Test sets.** Synthetic items must not enter validation or test folds. This is the same rule
  as in #9: evaluation stays on real data.

## How the synthetic items are made (`annotation/synthetic.py`)

- **Gap to the gate.** For each class, the gap is computed from annotator A's real labels.
  Positives are generated to cover the gap plus 25%, so that blind rejections can be absorbed.

  | Class | Real | Positives generated |
  |---|---:|---:|
  | Int vs float division | 44 | 8 |
  | Indentation scope | 36 | 18 |
  | Global vs local | 23 | 34 |
  | `self` confusion | 17 | 42 |
  | Identity vs equality | 2 | 60 |
  | Mutable default | 0 | 63 |
  | Variable aliasing | 0 | 63 |

- **What an item contains.** Each item is a short CS1-style program with the ±30 s edit and run
  trace, in the same format as real items:
  - **positives** show the pattern *and* a behavioural or outcome indicator (a relevant error,
    trial alternation, or a fix that embodies the misconception), written to meet the codebook
    rule;
  - **slips** show the same pattern corrected within seconds without a run, so their intended
    label is NONE. 20% of the items are slips.
- **Detector check.** Every item is passed through the real detector for its class. Items whose
  pattern is not found are dropped.
- **Totals.** 359 items: 288 positives and 71 slips.

## The blind task for annotator B

```bash
python scripts/synthetic_annotation.py prepare
```

- **Decoys.** The 359 synthetic items are mixed with **90 real decoys**: random sample items
  outside the shared subset, which B has not seen. The decoys stop B treating everything as
  synthetic. They also give 90 more real items on which A and B can be compared.
- **Shuffling.** Everything is shuffled under new ids (`X0001`…). Packets show no cohort, no
  source and no intended label. The mapping is in `data/labels/synthetic_task.csv`, which B
  never sees.
- **Instructions.** B gets `annotation/ai_prompt_synthetic.md`. It is identical to the main
  instructions except that it says some items were simulated, without saying which or how many.
  Its SHA-256 is recorded at ingest.
- **Packets.** There are 11 packets of up to 41 items, in
  `data/interim/annotation/packets/S/`. They contain real decoys, so they are not committed.

### Steps for the operator

1. Start a **new conversation** with Neon, with the same model as for the shared items. Record
   its exact version.
2. Paste the message below, then `batch_01.md`. Send each next batch with "Here is the next
   batch.". Save each reply unedited as `out_01.jsonl` … `out_11.jsonl`, in
   `data/interim/annotation/packets/S/`.
3. Ingest and check:
   ```bash
   python scripts/synthetic_annotation.py ingest --model "Gemini Neon <version>" \
       data/interim/annotation/packets/S/out_*.jsonl
   ```
   Expect 449 labelled, 0 missing and 0 problems. If an item is missing, ask Neon to label only
   that item and re-run.
4. Report:
   ```bash
   python scripts/synthetic_annotation.py gate
   ```
   This writes `data/labels/synthetic_gate.csv`. Commit it with `data/labels/annotations_S_B.csv`
   and `data/labels/annotators.json`.

### Message to paste into Neon

> You are an annotator in a research study on how novice programmers learn Python. You will
> label 449 items in 11 batches of up to 41. The instructions at the top of each batch contain
> the codebook and the decision rule; follow them exactly. Some items come from real students
> and some were written to simulate student sessions. You are not told which, so label every
> item by the same rule.
>
> The key rule: **label a misconception only when the code pattern is present AND the student's
> edits or runs show them reasoning with the wrong model.** Examples of that evidence are a
> relevant error followed by trial-and-error, alternating between operators, or a "fix" that
> embodies the misconception. If the pattern is corrected within seconds without a run, or
> nothing shows the wrong model, label NONE.
>
> Reply with JSON Lines only: one line per item, in the order given, and no other text. Each
> line has the form
> `{"item_id": "X0001", "label": "NONE", "note": "one sentence naming the deciding evidence"}`.
> `label` must be exactly one of: `mutable_default`, `aliasing`, `identity_literal`,
> `indentation_scope`, `global_local`, `self_confusion`, `int_division`, `NONE`. Label every item
> in the batch. Do not skip, merge or reorder items. Here is the first batch.

## Reading the gate report

Columns of `synthetic_gate.csv`:

- `real`: real cases under the final labels: the resolved shared labels (#11) over annotator
  A's labels.
- `synthetic_confirmed`: synthetic positives that B labelled with the intended class.
- `real_plus_synthetic` and `gate`: the new gate.
- `synthetic_share`: the synthetic fraction of the total.
- `slips_labelled_none`: slips that B labelled NONE. If this is low, B is labelling by pattern
  rather than evidence, and its confirmations are weaker.

The command also prints how often B agrees with A on the 90 real decoys.

After the resolution round (#11), the gate uses the final labels:

| Misconception | Real | Synthetic | Total |
|---|---:|---:|---:|
| Int vs float division | 43 | 8 | 51 |
| Indentation scope | 34 | 18 | 52 |
| Global vs local | 23 | 34 | 57 |
| `self` confusion | 17 | 42 | 59 |
| Identity vs equality | 2 | 60 | 62 |
| Mutable default | 0 | 63 | 63 |
| Variable aliasing | 0 | 63 | 63 |

All seven classes still meet the gate. Int vs float division (51) and indentation scope (52)
have the least margin: one or two real labels changing would put them below 50. If a class
falls below 50, it needs more synthetic items and another blind round.
