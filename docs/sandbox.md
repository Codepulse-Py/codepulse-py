# Code sandbox

Runs student programs on CPython 3.11, away from everything else (#22).

## Running a program

Over the same Socket.IO connection as the keystrokes ([ingest.md](ingest.md)):

1. The editor records a `run_start` event and sends
   `run {"id": 12, "entry": "main.py", "files": {"main.py": "…"}, "stdin": ""}`, where `id` is the
   id of that `run_start`.
2. The server acknowledges with `{ok: true}`, or `{ok: false, error}` with `invalid`,
   `already_running` (one program at a time per session), `session_ended`, `consent_withdrawn` or
   `server_error`.
3. When the program ends the server emits `run_end`, and the editor records its own `run_end` event
   with the `exit_code` and `error_type` from it. The editor writes both events, so event ids and
   timestamps keep a single source.

Keystroke batches are still accepted while a program runs.

| `run_end` field | Meaning |
|---|---|
| `id`, `ok` | The run; `ok: false, error: "sandbox_unavailable"` if it could not be run (record no `run_end`) |
| `status` | `ok`, `error` (non-zero exit), `timeout`, `output_limit`, or `killed` (for example, out of memory) |
| `exit_code` | As in the 2021 logs: 1 is an uncaught exception; a stopped program has a negative code |
| `stdout`, `stderr` | First 64 KB and last 64 KB; `truncated` says if something was cut |
| `error_type`, `error_message`, `error_line` | The uncaught exception, and its last line in `entry` |
| `duration_ms` | Wall time, including starting Python |

Input is given before the run starts: `input()` reads from `stdin`, and raises `EOFError` when it is
used up. Only the standard library is installed.

## Limits

| What | Limit |
|---|---|
| Wall time | 10 s per run |
| Memory | 256 MB per process (`MemoryError`), 2 GB for all runs together |
| CPU | 2 cores for all runs together |
| Processes and threads | 16 per run |
| Files | 8 MB each, 16 MB per run |
| Output | Stopped after 1 MB |
| Request | 50 files, 200,000 characters |
| Runs at the same time | 8; more wait their turn, up to 60 s |

## Isolation

- **No network.** The container has `network_mode: none`. The API reaches it through a Unix socket on
  a shared volume, which only root can open.
- **One user per slot.** Each of the 8 slots has its own unprivileged user and private in-memory
  folder, so programs that run together cannot see or signal each other.
- **Nothing to gain.** Programs have no capabilities, `no-new-privileges` and Docker's default
  seccomp filter. The root file system is read-only.
- **Nothing left behind.** After a run every process of the slot's user is killed and the folder is
  emptied. If that fails, the container restarts instead of reusing the slot.
- The API does **not** get the Docker socket, which would amount to root on the host.

**What it does not protect against:** a bug in the Linux kernel, which containers share with the
host. If the server is opened to the public, run this container under gVisor (`runtime: runsc`).

## Speed

From pressing Run to `run_end`, on the Compose stack (Apple M5 Pro):

| Students pressing Run together | p50 | p95 | max |
|---|---:|---:|---:|
| 1 | 32 ms | 39 ms | 39 ms |
| 50 | 1.0 s | 1.1 s | 1.3 s |
| 50, of which 5 have an infinite loop | 2.8 s | 3.5 s | 6.6 s |

An infinite loop holds one of the 8 slots for 10 s, so 8 at once make everyone else wait.

## Tests

```bash
docker compose up -d --build --wait
SANDBOX_LIVE=1 pytest tests/test_sandbox.py
```
