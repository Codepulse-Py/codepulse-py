# Annotator B task: Gemini Neon

Annotator B labels the **123 shared items** of the verification sample. B works independently
of annotator A. This page has two parts:

1. the steps for the person running the task;
2. the message to paste into Gemini Neon.

Neon must not see annotator A's labels, notes or summary statistics. It also must not see this
repository's `data/labels/` folder or any earlier model's output. Give it only the message in
Part 2 and the three packet files.

## Part 1: steps for the operator

1. **Build the packets** (they hold dataset excerpts, so they are not committed):
   ```bash
   python scripts/annotate.py prepare        # only if data/interim/annotation/items.jsonl is missing
   python scripts/annotate.py packet --annotator B --shared --batch-size 41
   ```
   This writes `data/interim/annotation/packets/B/batch_01.md`, `batch_02.md` and `batch_03.md`.
   Each batch has 41 items and starts with the shared instructions (`annotation/ai_prompt.md`).
2. **Record the model.** Note Neon's exact model name and version, and the date. Use one model
   and one setting for all three batches.
3. **Start a new conversation** with no earlier context. Paste the message from Part 2, then
   attach or paste `batch_01.md`.
4. **Save the reply** exactly as returned, as
   `data/interim/annotation/packets/B/out_01.jsonl`. Do not edit labels. If the reply has extra
   text around the JSON lines, delete only that text.
5. **Repeat for batches 2 and 3**, in the same conversation, with "Here is the next batch.".
   Save the replies as `out_02.jsonl` and `out_03.jsonl`.
6. **Check and record** (replace the model name):
   ```bash
   python scripts/annotate.py ingest --annotator B --shared --model "Gemini Neon <version>" \
       data/interim/annotation/packets/B/out_*.jsonl
   ```
   This checks that:
   - every one of the 123 items is labelled exactly once;
   - every label is valid;
   - there are no unknown item ids.

   It writes `data/labels/annotations_B.csv` and records the model in
   `data/labels/annotators.json`. If items are missing or invalid, ask Neon to label only those
   items again in the same conversation. Then re-run ingest with all the output files.
7. **Commit** `data/labels/annotations_B.csv` and `data/labels/annotators.json`. Agreement (κ) is
   computed in #11.

## Part 2: message to paste into Gemini Neon

> You are annotator B in a research study on how novice programmers learn Python. Another
> annotator has labelled the same items independently. You will not see their labels, and you
> must not try to guess them. Your labels are compared with theirs to measure how consistently
> a written codebook can be applied.
>
> **The data.** Each item is a 60-second moment from a real student's editing session in a
> university introductory programming course (CS1), recorded keystroke by keystroke. For each
> item you get:
> - the relevant part of the student's code at that moment;
> - what changed in the next 30 seconds;
> - the student's edits and program runs from 30 seconds before to 30 seconds after, including
>   each run's outcome and exception type.
>
> Most items were flagged by a simple rule-based detector. The detector only checks the code
> pattern, so many flags are false alarms. Some items are random moments with no flag.
>
> **Your task.** For each item, decide whether the student is acting on one of seven specific
> Python misconceptions, or none of them. Follow the instructions at the top of each batch
> exactly. They contain the codebook and the decision rule.
>
> The key rule: **label a misconception only when the code pattern is present AND the student's
> edits or runs show them reasoning with the wrong model.** Examples of that evidence are a
> relevant error followed by trial-and-error, alternating between operators, or a "fix" that
> embodies the misconception. Otherwise, label NONE. The pattern alone is not enough.
>
> Further guidance:
> - Half-written code, typos fixed at once, and pasted code are NONE.
> - Judge only from what the item shows. Do not assume facts about the student outside the
>   item.
>
> **Output.** Reply with JSON Lines only: one line per item, in the order given, and no other
> text. Each line has the form
> `{"item_id": "I0001", "label": "NONE", "note": "one sentence naming the deciding evidence"}`.
>
> Rules for the output:
> - `label` must be exactly one of: `mutable_default`, `aliasing`, `identity_literal`,
>   `indentation_scope`, `global_local`, `self_confusion`, `int_division`, `NONE`.
> - Label every item in the batch.
> - Do not skip, merge or reorder items.
> - If you are unsure, choose the label the rule supports and say why in the note.
>
> There are three batches of 41 items. I will send them one at a time. Here is the first batch.

## Why this design

- **Same instructions, same view.** A and B receive the same instructions (same SHA-256 in
  `annotators.json`) and the same rendering of every item. Their agreement therefore measures
  how consistently the codebook is applied, not differences in what they saw.
- **Blind.** B's packets contain no labels. `scripts/annotate.py packet` never reads
  `data/labels/`.
- **Recorded.** Each label file is tagged with the model that produced it. This is disclosed as
  agreement between two AI models, not between people (see `docs/annotation.md`).

## Unflagged extension (120 shared items)

The same task and the same message, for the shared items of the unflagged extension. These
are random moments with no detector flag, so most should be NONE. Neon is not told this.

1. Build the packets:
   ```bash
   python scripts/annotate.py packet --set ext --annotator B --shared --batch-size 40
   ```
   This writes `data/interim/annotation/packets/ext_B/batch_01.md` … `batch_03.md`.
2. Start a new Neon conversation. Paste the Part 2 message, but change "three batches of 41
   items" to "three batches of 40 items". Send the batches one at a time.
3. Save the replies unedited as `out_01.jsonl` … `out_03.jsonl` in
   `data/interim/annotation/packets/ext_B/`.
4. Ingest:
   ```bash
   python scripts/annotate.py ingest --set ext --annotator B --shared \
       --model "Gemini Neon <version>" data/interim/annotation/packets/ext_B/out_*.jsonl
   ```
   Expect 120 labelled, 0 missing and 0 problems.
5. Commit `data/labels/annotations_ext_B.csv` and `data/labels/annotators.json`.

## Round 3 (89 shared items)

The same task and message, for moments found by behaviour (`docs/label_round3.md`).

1. Build the packets:
   ```bash
   python scripts/round3.py packet
   ```
   This writes `data/interim/annotation/packets/round3_B/batch_01.md` … `batch_03.md`.
2. Start a new Neon conversation. Paste the Part 2 message, but change "three batches of 41 items"
   to "two batches of 40 items and one of 9". Send the batches one at a time.
3. Save the replies unedited as `out_01.jsonl` … `out_03.jsonl` in the same folder.
4. Ingest and compare:
   ```bash
   python scripts/round3.py ingest --annotator B --model "Gemini Neon <version>" \
       data/interim/annotation/packets/round3_B/out_*.jsonl
   python scripts/round3.py report
   ```
   Expect 89 labelled and none missing.
5. Commit `data/labels/annotations_round3_B.csv` and `data/labels/annotators.json`.

### Round 3 discussion (17 disputed items)

1. `python scripts/round3.py discuss --annotator B` writes
   `data/interim/annotation/packets/round3_discussion/B/discussion.md`.
2. Paste the whole file into the same Neon conversation. It starts with its own instructions.
3. Save the reply unedited as `out.jsonl` in the same folder, then:
   ```bash
   python scripts/round3.py ingest --discussion --annotator B --model "Gemini Neon <version>" \
       data/interim/annotation/packets/round3_discussion/B/out.jsonl
   python scripts/round3.py report
   ```
4. The author decides the items that are still disputed.
