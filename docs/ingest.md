# Live event ingestion

How the editor (#21) sends keystrokes to the API (#20), and how they are stored.

## Flow

1. **Consent and session.** `POST /api/sessions` returns `{session_id, token, batch_ms, max_batch}`.
   Without `accepted: true` and the current consent version it answers 422 and stores nothing.

   ```json
   {"participant": "P01", "assignment": "Lab1", "consent": {"accepted": true, "version": "2026-12c"}}
   ```

   `participant` is a pseudonymous code (`A-Z a-z 0-9 _ -`), so e-mail addresses and names with
   spaces are refused.
2. **Connect** with Socket.IO, passing `auth: {session_id, token}`. The server emits
   `ready {last_id}`: resend everything after `last_id`.
3. **Send** `events {"events": [...]}` every 100 ms and wait for the acknowledgement.
4. **Finish** with `POST /api/sessions/{id}/end`, or `/withdraw`, with `Authorization: Bearer <token>`.

## Events

Every event has `id` (1, 2, 3, … within the session), `t` (client clock, ms since the epoch),
`file` and `kind`:

| `kind` | Other fields |
|---|---|
| `edit` | `offset`, `insert`, `delete`, `pasted`: delete at the offset, then insert there |
| `key` | `key`, for example `Backspace` |
| `cursor` | `offset` |
| `run_start` | |
| `run_end` | `exit_code`, `error_type` |

Running the program itself is described in [sandbox.md](sandbox.md).

- **Offsets** are 0-based character offsets with `\n` line endings, as in the 2021 dataset.
  JavaScript counts UTF-16 units, so the editor must convert them when the text has emoji.
- **Limits:** 500 events per batch, 100,000 characters per insert or delete, 1 MB per message.
- Unknown fields and kinds are refused.

## Acknowledgements

| Reply | What the client does |
|---|---|
| `{ok: true, stored, last_id}` | Drop events up to `last_id` from its buffer |
| `{ok: false, error: "gap", expected}` | Resend from `expected` |
| `{ok: false, error: "invalid", problems}` | A client bug: the whole batch was refused |
| `{ok: false, error: "session_ended"}` or `"consent_withdrawn"` | Stop recording |
| `{ok: false, error: "server_error"}` | Keep the events and retry |

- **Each event is stored once, in order.** A resent batch stores only what is new. A batch that
  would leave a hole is refused, because one missing edit makes every later code state wrong.
- An acknowledgement is sent after PostgreSQL has committed.

## Storage and privacy

- PostgreSQL tables: `sessions`, `consents`, `events` (`backend/app/db.py`). They are created at
  start-up. There are no migrations yet, so changing a column needs one, or a fresh database.
- Only a hash of the token is stored.
- **Withdrawing** deletes the session's events, detections and hints, and keeps the consent record with its withdrawal time.
- Error replies and logs leave out the student's code.

## Using the events

`backend/app/convert.py` turns stored events into the replay events that the states, features and
detectors read, so the live pipeline ([pipeline.md](pipeline.md)) runs the same code as the offline one. If a student's
clock steps back, the event order is kept and the timestamp is raised to the previous one.

## Latency

Time from sending a batch to its acknowledgement, 50 clients, 2 events every 100 ms for 15 s, on
the Compose stack (Apple M5 Pro, client on the same machine):

| Batches | p50 | p95 | p99 | max |
|---:|---:|---:|---:|---:|
| 7,500 (500/s) | 4.2 ms | 5.6 ms | 27.0 ms | 57.0 ms |

```bash
docker compose up -d --build --wait
python scripts/bench_ingest.py --clients 50 --seconds 15
```

## Limits

- Run **one API process**. Several would need sticky sessions and a shared Socket.IO queue.
- A long-polling client that has just left can delay shutdown, so the container stops waiting
  after 5 s. WebSocket clients do not have this delay.
- Redis is used only to ask for the analysis ([pipeline.md](pipeline.md)); events do not go through it.
