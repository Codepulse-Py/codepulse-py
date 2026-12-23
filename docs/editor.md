# Student editor

The page where students write Python (#21): React, TypeScript and Monaco. It records how the code is
written and sends it to the API ([ingest.md](ingest.md)), and runs programs in the
[sandbox](sandbox.md).

## Using it

```bash
docker compose up -d --build --wait
```

Open <http://localhost:5173>. A link such as `http://localhost:5173/?assignment=Lab1` fills in the
assignment.

1. **Consent.** Nothing is recorded before the student enters a participant code and agrees.
2. **Editor.** One file, `main.py`. Run with the button or Ctrl/⌘ + Enter.
3. **Finish** ends the session. **Withdraw and delete** removes its events from the database.

> **The consent text is a draft.** It needs approval before use with real participants. When the text
> changes, change the version in `frontend/src/session.ts` and `backend/app/schemas.py`.

## What is recorded

| Event | When |
|---|---|
| `edit` | Every change of the text; `pasted` marks a paste. With several cursors, one event each |
| `key` | Every key pressed in the editor |
| `cursor` | The student moves the cursor. Movement caused by typing is left out |
| `run_start`, `run_end` | A program starts and ends. Its input and output are not stored |

- **No autocompletion, and no automatic closing of brackets and quotes**, so the recording holds what
  the student wrote. New lines are still indented automatically.
- **Offsets** are converted from JavaScript's UTF-16 units to characters, and line endings are always
  `\n`. `frontend/src/recorder.ts` keeps its own copy of the text and compares it with the editor
  after every change.

## When something goes wrong

| What | Result |
|---|---|
| Connection lost | Typing continues; events wait in the page and are sent on reconnect |
| Page reloaded, even offline | Text and unsent events are restored from the tab's session storage |
| Tab closed | The session cannot be reopened; at most the last 0.1 s, or what was typed offline, is lost |
| Tab duplicated | The copy starts at the consent page, so two editors never write to one session |
| Connection lost during a run | The student is asked to run again; no `run_end` is recorded |

## Hints

The panel shows the newest open hint, with earlier ones folded below it ([interventions.md](interventions.md)).
Hints are always shown as text, never as HTML, because they quote the student's program.

## Development

```bash
cd frontend
npm ci
npm test         # recorder and outbox, on Node's own test runner
npm run dev      # http://localhost:5173, using the API on port 8000
```

Stop the Compose `frontend` service first: both use port 5173.
