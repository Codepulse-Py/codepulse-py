# Replay harness

`scripts/stream_sessions.py` plays recorded sessions into the live service and collects the flags
(#26, proposal §7.2). For the service they are students: each session gives consent, opens a
WebSocket, sends a batch every 100 ms and waits for its acknowledgement. The flags then come from the
real path: API, PostgreSQL, Redis, worker, model.

It is the tool for Stage A (#27). The two replays:

| | `replay_sessions.py` ([live_replay.md](live_replay.md)) | `stream_sessions.py` |
|---|---|---|
| Runs | The analysis code, without a service | The service itself |
| Clock | That of the recording, as fast as the computer can | Real time, 1× or faster |
| For | Many sessions on a GPU, a page to look at | End-to-end times and flags |

## Running it

```bash
python scripts/replay_sessions.py pack data/interim/replay/2021.jsonl.xz --cohort 2021
CLOCK_SPEED=10 docker compose -f docker-compose.yml -f docker-compose.replay.yml up -d --build --wait
python scripts/stream_sessions.py run data/interim/replay/2021.jsonl.xz data/interim/replay/x10.jsonl
python scripts/stream_sessions.py check data/interim/replay/2021.jsonl.xz data/interim/replay/x10.jsonl
docker compose -f docker-compose.yml -f docker-compose.replay.yml down -v
```

- **`pack`** takes 3 to 4 minutes. `--fold 1` packs only the test students of one fold, for the
  model that was trained without them. Without `--cohort`, it is the 128 students of 2019 that no model has seen.
- **The stack** is a second one next to the normal one, with its own ports (API 8001) and a database in
  memory. `CLOCK_SPEED` is the speed; the harness reads it from the service.
- **`run`** streams 50 sessions at a time (`--jobs`). `--sessions 20` takes a random sample, always the
  same. After a stop, start it again: it streams only the sessions that were not done.
- **`--minutes 5`** streams an excerpt: 5 minutes of work, from 1 minute before the first pattern that
  the pipeline decides on. Sessions without one are left out. It begins with the text that the files had by then.
- **`check`** compares the decisions with the offline replay. Give it the same options as `run`.

All 261 sessions of 2021 have 614 hours of work and the longest has 10.7 hours. In full, 10× needs
at least 74 minutes with 50 at a time, and 1× is only practical with excerpts.

## Is it right?

29 December 2026, 2021 sessions, Docker on an Apple M5 Pro, **with the model stub**: it always agrees with
the detector, so the flags say nothing about the quality of the model.

| | 1× | 10× |
|---|---:|---:|
| Sessions (5-minute excerpts), at the same time | 107, 107 | 107, 60 |
| Decisions, flagged | 135, 73 | 135, 73 |
| Same decisions as the offline replay | 135 | 135 |
| Batch acknowledged, p50 / p95 | 3.2 / 7.1 ms | 2.5 / 4.0 ms |
| Batch sent late by the harness, p95 | 2.1 ms | 1.1 ms |
| Decided after it was due, p50 / p95 / longest | 0.1 / 0.3 / 9.5 s | 0.1 / 0.2 / 1.1 s |

- **1× and 10× agree** in all 135 labels, flags and confidences.
- **Hints can differ by one**: 32 first hints at 1×, 31 at 10×. A hint needs code that parses when the worker
  looks. In that session the student was in the middle of a line, and the looks were at other moments.
- **The longest 9.5 s is by design**: the worker looks at a session up to 10 s after the student did something.
- **Excerpts stand for whole sessions**: all 135 prompts are the same as in the replay of the
  whole session, and each excerpt has the first pattern of its session.
- **Whole sessions**: all 16 with a pattern and up to 90 minutes of work, at 60×. All 30 decisions are the
  same, with hints up to level 5.
- **When the API is restarted** in the middle of a run, the batches are sent again and no decision is missing.

## Speed

At 10×, 10 seconds of the recording pass in 1 second, for the service too: with `CLOCK_SPEED=10` the
worker looks every second instead of every 10 seconds, and the 30 seconds before a decision take 3.
So the same things are asked at the same moments of the recording.

**The model and the computer do not get faster.** An answer that takes 0.8 s costs 8 s of the recording at 10×.
Use 1× to measure times.

Breaks longer than 1 minute are cut to 1 minute. Every decision is due within 40 s of the last edit,
so none is lost. The timestamps that are sent are the original ones.

## The results

One line for each session, without any code:

| | |
|---|---|
| `decisions` | Every row of the `detections` table: pattern, label, probabilities, flagged or not, times |
| `at_ms`, `due_ms` | When it was decided, and when it was due, in the time of the recording |
| `runs` | Start and end of each run. With `at_ms` this gives the earliness of #27 |
| `hints` | Level, label, line, and whether it reached the student's page |
| `ack_ms`, `late_ms` | For each batch: time to the acknowledgement, and how late the harness sent it |

When a session is done, it is deleted from the service, with its consent record: nobody gave that consent.
The harness only connects to this computer. A pack does hold student code, so keep it in `data/interim`.

## Limits

- **The fine-tuned model has not been used here yet.** Set `LLM_URL`, `LLM_MODEL` and `LLM_API_KEY`
  ([pipeline.md](pipeline.md)) when the stack starts; the server must be one of the project.
- The sessions of one student are streamed at the same time, as different participants. So hints do not
  carry over from one session to the next, as they do for a real student.
