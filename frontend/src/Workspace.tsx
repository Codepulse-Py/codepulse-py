import { useRef, useState, useSyncExternalStore } from "react";
import { CodeEditor } from "./CodeEditor.tsx";
import type { Hint, RunResult, Session, State } from "./session.ts";

const LINK = { saved: "Saved", saving: "Saving…", offline: "Offline. Your work is kept here." };

const STATUS: Record<RunResult["status"], string> = {
  ok: "Finished",
  error: "Stopped with an error",
  timeout: "Stopped: it ran for more than 10 seconds. Is there an endless loop?",
  output_limit: "Stopped: it printed too much. Is there an endless loop?",
  killed: "Stopped: it used too much memory or was ended by the system.",
};

function Output({ state }: { state: State }) {
  const { running, problem, result } = state;
  return (
    <section className="output" aria-label="Output" aria-live="polite">
      <h2>Output</h2>
      {running && <p className="muted">Running…</p>}
      {problem && <p className="error">{problem}</p>}
      {result && (
        <>
          <p className={result.status === "ok" ? "muted" : "error"}>
            {STATUS[result.status]} ({(result.duration_ms / 1000).toFixed(2)} s)
          </p>
          {result.stdout && <pre>{result.stdout}</pre>}
          {result.stderr && <pre className="stderr">{result.stderr}</pre>}
          {result.truncated && <p className="muted">The output was too long and has been cut.</p>}
        </>
      )}
      {!running && !problem && !result && (
        <p className="muted">Run your program to see what it prints.</p>
      )}
    </section>
  );
}

function Hints({ hints }: { hints: Hint[] }) {
  return (
    <section className="hints" aria-label="Hints" aria-live="polite">
      <h2>Hints</h2>
      {hints.length === 0 && <p className="muted">Hints appear here when they can help you.</p>}
      <ol>
        {hints.map((h, i) => (
          <li key={i}>{h.text}</li>
        ))}
      </ol>
    </section>
  );
}

export function Workspace({ session }: { session: Session }) {
  const state = useSyncExternalStore(session.subscribe, session.getState);
  const [stdin, setStdin] = useState("");
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);

  async function finish(action: () => Promise<boolean>) {
    setBusy(true);
    setFailed("");
    if (!(await action())) setFailed("That did not work. Check your connection and try again.");
    setBusy(false);
  }

  return (
    <div className="workspace">
      <header>
        <strong>CodePulse-Py</strong>
        <span className="muted">
          {session.who.assignment} · {session.who.participant}
        </span>
        <span className={`link ${state.link}`} role="status">
          {LINK[state.link]}
        </span>
        <span className="spacer" />
        <button onClick={() => dialog.current!.showModal()} disabled={busy}>
          Withdraw and delete
        </button>
        <button onClick={() => finish(() => session.end())} disabled={busy}>
          Finish
        </button>
        <button className="primary" onClick={() => session.run(stdin)} disabled={state.running || busy}
          title="Ctrl+Enter or ⌘+Enter">
          {state.running ? "Running…" : "Run"}
        </button>
      </header>
      {failed && <p className="error banner" role="alert">{failed}</p>}
      <CodeEditor recorder={session.recorder} onRun={() => session.run(stdin)} />
      <aside>
        <Hints hints={state.hints} />
        <label className="stdin">
          Program input
          <textarea value={stdin} onChange={(e) => setStdin(e.target.value)} rows={3}
            maxLength={100_000} spellCheck={false}
            placeholder="One line for each input() in your program" />
        </label>
        <Output state={state} />
      </aside>
      <dialog ref={dialog} aria-labelledby="withdraw-title">
        <h2 id="withdraw-title">Withdraw and delete?</h2>
        <p>
          Everything recorded about your work in this session is deleted, and your code closes. This
          cannot be undone.
        </p>
        <form method="dialog">
          <button autoFocus>Keep working</button>
          <button className="danger" onClick={() => finish(() => session.withdraw())}>
            Withdraw and delete
          </button>
        </form>
      </dialog>
    </div>
  );
}
