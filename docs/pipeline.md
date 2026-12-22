# Live analysis pipeline

Looks for misconceptions while the student is working (#23). It runs in its own service, `worker`,
so a slow model never delays keystrokes.

```
editor ─ events ─► API ─► PostgreSQL ◄─ new events ─ worker ─ prompt ─► model (LLM_URL)
                    └─► Redis: "look at this session in 10 s" ─► └─► detections, flags
```

## Every 10 s

1. When a batch with an edit or a run is stored, the API puts the session in a Redis queue, due
   10 s later. A session is in the queue once, however much the student types.
2. The worker takes a session that is due, reads its new events, and runs the offline code on them:
   replay, states and windows (Algorithms 1 and 2), and the AST detectors (Algorithm 3).
3. For each **persistent** detector episode (`mining/episodes.py`: 10 s or longer, or run at least
   once) that has not been judged yet, the model is asked once, at the end of the first window that
   ends at least **30 s after the pattern appeared**.
4. The answer is stored in `detections`. If the most likely label is not `NONE` and its probability
   is at least `CONFIDENCE_THRESHOLD`, it is **flagged**, and its id goes to the Redis stream
   `codepulse:flags` for the intervention engine (#24). Nothing is shown to the student yet.

### Why the model is not asked every 10 s

The features and detectors run every 10 s; the model answers only the question it was trained and
tested on. In the labelled 2021 data, all 400 windows without a detector flag are `NONE`, so asking
about them could only add false alarms, and 30 s after the start of an episode is the moment used in
training. The cost is that a misconception no detector sees is not found live either.

## The same input as in training

`scripts/check_live_prompts.py` feeds the 2021 sessions through the live code, only up to the moment
of each decision, and compares the prompts with the test set of the cross-validation:

| 268 flagged candidates | |
|---|---:|
| Asked about live, with the same code, change and detector flags | 268 |
| Prompt identical | 99 |
| Behaviour numbers differ | 139 |
| The dataset used a later window, after a break; live, nothing has been recorded yet | 30 |

The numbers that differ are mostly times in a state: offline, a pause is labelled by its final length
and a run by its known result, which are not known yet live. To see if this matters, the tested
model (fusion, the round where the student was unseen) scored both prompts for all 35 misconception
items among these 169, and for 35 random `NONE` items:

| | Offline prompt | Live prompt |
|---|---:|---:|
| Correct label, 35 misconceptions | 22 | 22 |
| Correct label, 35 `NONE` | 31 | 31 |
| Flagged at 0.75 | 23 | 23 |

The top label and the flag were the same for all 70. The label probabilities moved by 0.011 or less
for 9 in 10 items, and by 0.33 at most.

## The model

`LLM_URL` is an OpenAI-compatible server. As in the evaluation ([finetune.md](finetune.md)), the
confidence of a label is the probability of its tokens after `label:`, over the 8 labels. The worker
sends the prompt with each label appended to `/v1/completions` with `echo` and `logprobs`.

By default this is the **stub**, which is not a model: it repeats the detector's flag with
probability 0.9, so the whole path can be tested without a GPU. Serving the fine-tuned model is #18.

| Setting | Default | |
|---|---|---|
| `LLM_URL` | `http://vllm:8200/v1` | Model server |
| `LLM_MODEL` | `qwen2.5-coder-7b-stub` | Model name; stored with every detection |
| `LLM_TIMEOUT` | `30` | Seconds to wait for an answer |
| `CONFIDENCE_THRESHOLD` | `0.75` | Provisional; to be calibrated in #17 |

## When something goes wrong

| What | Result |
|---|---|
| Redis is down | Keystrokes are still stored. The API asks for the analysis again every 5 s, for 5 minutes |
| The model is down | Asked again every 10 s, up to 5 minutes after the decision was due |
| A worker stops in the middle | Its session is taken over after 60 s |
| Two workers take the same session | The second answer is dropped (unique constraint) |
| The student's clock is wrong | Times are compared through the fastest recent delivery |

## Privacy

- Withdrawing deletes the session's detections with its events. An answer that arrives afterwards
  is not stored.
- Redis holds only session and detection ids. Logs hold no student code.
- The consent text says that the recording is checked by an AI model run by the project
  (version `2026-12b`).
- The worker sends code only to `LLM_URL`. It must be a server run by the project.

## Speed

- **Analysis:** 10 ms on average for one look at a real 2021 session, 44 ms at p95 and 1.1 s at worst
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
