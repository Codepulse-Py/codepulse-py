# Hints: the five-level ladder

When the [live pipeline](pipeline.md) is confident that a student holds a misconception, the worker
gives a hint, and gives more help if the misconception stays (#24, proposal §3.1.2, eq. 3.3).

| Level | Help | Written by |
|---:|---|---|
| 1 | A Socratic question about the student's own line | The fine-tuned model, or the template if the model's question fails the check |
| 2 | A diagram | Template with the student's names |
| 3 | A small worked example, with its real output | Template |
| 4 | Side by side: with the problem and without it | Template, with the student's line where the fix is certain |
| 5 | A direct explanation, with what to do | Template with the student's names |

The texts are in `backend/worker/hints.py`, one set for each of the 10 detector rules. The tests run
every example and compare the output.

## Which level, and when

The level is **min(5, n)**, with *n* the unresolved detections of that misconception by that student,
also from earlier sessions with the same participant code. It is worked out in
`backend/worker/ladder.py`:

- **A detection counts** when the model (`CONFIDENCE_THRESHOLD`) or the indentation rule
  ([pipeline.md](pipeline.md)) has confirmed the pattern and the pattern is in the code. It counts again if it is still there, or there again, at least **12 active
  windows** (2 minutes of work) after the last hint.
- **Resolved** after **30 active windows** (5 minutes of work) without the pattern. If it comes back
  after that, the help starts at level 1.
- Only windows in which the student types or runs count. Thinking or a break changes nothing.
- One hint at a time. None if the student has already removed the pattern, while the code does not
  parse, or after level 5.

The proposal leaves both numbers open. They come from the persistent detector episodes of 2021:

| | |
|---|---|
| Patterns that come back after they were gone | half of them within 30 windows |
| Patterns that are still there after 12 windows | 23 % |

A detection in every 10 s window, read literally, would go through all five levels in 50 seconds,
before a student could read the first hint.

**Dry run on 2021.** With the recorded sessions and the v1 model's cross-validated answers,
12 of the 107 sessions with a detector episode would have had hints: 41 in all, at most 7 in one
session (levels 1 to 5: 14, 9, 7, 6, 5). These students never saw a hint, so real students should
need fewer of the later levels. The help could be built for all 250 patterns in these sessions.

## The model's question

The model gets the lines around the pattern, what the detector found, and the template question to
improve. The answer is shown only if it is one question of reasonable length and does not give the
solution away (a list of words for each rule). Otherwise the template question is used.

On 20 cases (10 test programs, 10 misconceptions from 2021) all 20 questions passed, and so did those
of the base model without fine-tuning. **The check cannot tell whether a question is good or true.**
A few were vague. That is what the blind expert rating (#30) is for.

## Storage and delivery

- Table `hints`: session, detection, misconception, level, text, who wrote it, and when it was
  created, delivered and resolved.
- The student's **profile** (`backend/app/profile.py`) is read from `detections` and `hints`: for each
  misconception how often and when it was detected, the open level, and the hints given. It is not
  stored separately, so a withdrawn session is never in it. The [dashboard](dashboard.md) reads the same tables.
- The API looks once a second for new or newly resolved hints of the connected sessions and sends
  `hints [...]`, always the session's whole list. The page confirms; without that it is sent again.
  A reload or a lost connection needs nothing else. The page is not told the misconception's name.
- Redis keeps the model's questions for one hour, so the same code is not asked about twice.
- **Withdrawing** deletes the session's hints, detections and cached questions. If Redis cannot be
  reached at that moment, its questions expire within the hour.

## Limits

- With the default stub model, every lasting detector pattern gets a hint. That is the rule baseline,
  not the project's model.
- A participant code is not a login: whoever enters the same code continues that student's ladder.
- A hint counts for the level even if the student closed the page before it arrived.
- The diagrams are drawn with text characters.
- Nobody has tested yet whether the hints help. The two numbers above are a start for the study.
