# Live analysis pipeline

Looks for misconceptions while the student is working (#23). It runs in its own service, `worker`,
so a slow model never delays keystrokes.

```
editor ─ events ─► API ─► PostgreSQL ◄─ new events ─ worker ─ prompt ─► model (LLM_URL)
                    └─► Redis: "look at this session in 10 s" ─► └─► detections, hints
```

## Every 10 s

1. When a batch with an edit or a run is stored, the API puts the session in a Redis queue, due
   10 s later. A session is in the queue once, however much the student types.
2. The worker takes a session that is due, reads its new events, and runs the offline code on them:
   replay and the AST detectors (Algorithm 3).
3. For each **persistent** detector episode (`mining/episodes.py`: 10 s or longer, or run at least
   once) that has not been judged yet, there is one answer, at the end of the first window that
   ends at least **30 s after the pattern appeared**:
   - the episodes of the indentation detector are answered by a **rule** (below);
   - for all others the **model** is asked.
4. The answer is stored in `detections`. If the most likely label is not `NONE` and its probability
   is at least `CONFIDENCE_THRESHOLD`, it is **flagged**, and the student may get a hint
   ([interventions.md](interventions.md)). The threshold does not apply to the rule.

### The indentation rule

If one statement ran at two depths or more within 30 s of the moment, the answer is
`indentation_scope`, otherwise `NONE` (`annotation/moves.py`; results in
[finetune_v2.md](finetune_v2.md)). It is stored with the model name `indentation-rule` and
threshold 0. Its confidence is how often it was right on the 183 labelled candidates of 2021 and the
2019 training half: 0.61 (17 of 28) for `indentation_scope` and 0.98 (152 of 155) for `NONE`. **So about 4
in 10 indentation flags are wrong**; the first help is only a question. It works without a model
server.

### Why the model is not asked every 10 s

The detectors run every 10 s; the model answers only the question it was trained and
tested on. In the labelled 2021 data, all 400 windows without a detector flag are `NONE`, so asking
about them could only add false alarms, and 30 s after the start of an episode is the moment used in
training. The cost is that a misconception no detector sees is not found live either.

## The same input as in training

The prompt is that of fine-tune v2 (`models/fusion_v2.py`): code, change, and the trace of edits and
runs. `scripts/check_live_prompts.py` feeds the 2021 sessions through the live code, only up to the
moment of each decision, and compares the prompts with the test set of the cross-validation:

| 268 flagged candidates | |
|---|---:|
| Asked about live, with the same code, change and detector flags | 268 |
| Prompt identical | 225 |
| Trace differs | 43 |
| Answer of the indentation rule the same | 147 of 147 |

Where the trace differs, it is the result of a run: live it says "outcome not logged" while the
program is still running or if its end was not recorded. Whether this changes the model's answers has
not been measured.

## The model

`LLM_URL` is an OpenAI-compatible server. As in the evaluation ([finetune_v2.md](finetune_v2.md)), the
confidence of a label is the probability of its tokens after `label:`, over the 8 labels. The worker
sends the prompt with each label appended to `/v1/completions` with `echo` and `logprobs`.

The chat format is that of Qwen3.5 with thinking off, as in training; it was compared with the model's
own template on the 268 prompts. **A v1 adapter (Qwen2.5-Coder) must not be served to this worker**:
the prompt and the chat format are different.

By default this is the **stub**, which is not a model: it repeats the detector's flag with
probability 0.9, so the whole path can be tested without a GPU. Serving the
fine-tuned model (Qwen3.5-9B with the final v2 adapter) is #18 ([serving.md](serving.md)).

| Setting | Default | |
|---|---|---|
| `LLM_URL` | `http://vllm:8200/v1` | Model server |
| `LLM_API_KEY` | empty | Sent to the model server if set |
| `LLM_MODEL` | `qwen3.5-9b-stub` | Model name; stored with every detection |
| `LLM_TIMEOUT` | `30` | Seconds to wait for an answer |
| `CONFIDENCE_THRESHOLD` | `0.75` | Provisional; to be calibrated in #17 |
| `CLOCK_SPEED` | `1` | Only for recorded sessions ([replay_harness.md](replay_harness.md)). The API needs the same value |

## When something goes wrong

| What | Result |
|---|---|
| Redis is down | Keystrokes are still stored. The API asks for the analysis again every 5 s, for 5 minutes |
| The model is down | Asked again every 10 s, up to 5 minutes after the decision was due. The indentation rule goes on |
| A worker stops in the middle | Its session is taken over after 60 s |
| Two workers take the same session | The second answer is dropped (unique constraint) |
| The student's clock is wrong | Times are compared through the fastest recent delivery |

## Privacy

- Withdrawing deletes the session's detections and hints with its events. An answer that arrives
  afterwards is not stored.
- Redis holds session ids and, for one hour, the questions the model wrote. Logs hold no student code.
- The consent text says that the recording is checked by an AI model run by the project
  (version `2026-12d`).
- The worker sends code only to `LLM_URL`. It must be a server run by the project.

## Speed

- **Analysis:** 8 ms on average for one look at a real 2021 session, 39 ms at p95 and 0.4 s at worst
  (31,976 looks; Apple M5 Pro). The worker reads only the new events of a session it knows.
- **50 students** typing at once used about a quarter of a CPU core in the worker. Batches were
  acknowledged as fast as before: p50 4.4 ms, p95 5.9 ms, p99 30.3 ms.
- **Model:** not measured yet; the latency on the serving GPU is part of #18.
- **From the pattern to the answer:** 30 to 40 s by design, plus the model's time.

## Looking at the results

```bash
docker compose logs -f worker
docker compose exec postgres psql -U codepulse -c "select created_at, label, confidence, flagged, detector, line from detections order by id desc limit 10"
```

## Limits

- A detector's blind spots are the pipeline's. For example `int_division` sees `xs[len(xs) / 2]` but
  not `mid = len(xs) / 2; xs[mid]`.
- The `detections` table is created at start-up; there are no migrations yet.
- The labels come from recordings, not from students being helped. Whether a flag is useful to a
  student is for the study to show.
