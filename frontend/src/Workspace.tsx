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

/** `code` between backticks. Always text, never HTML: it can quote the student's program. */
function Text({ text }: { text: string }) {
  return <p>{text.split("`").map((part, i) => (i % 2 ? <code key={i}>{part}</code> : part))}</p>;
}

function HintCard({ hint }: { hint: Hint }) {
  return (
    <article className="hint">
      <h3>{hint.title}</h3>
      <p className="muted">
        {hint.resolved ? "✓ Solved" : `About line ${hint.line} when this was written`}
      </p>
      <Text text={hint.text} />
      {hint.diagram && <pre className="diagram">{hint.diagram}</pre>}
      {hint.code.map((c) => (
        <figure key={c.caption}>
          <figcaption>{c.caption}</figcaption>
          <pre>{c.code}</pre>
        </figure>
      ))}
    </article>
  );
}

function Hints({ hints }: { hints: Hint[] }) {
  const newest = hints.filter((h) => !h.resolved).at(-1);
  const earlier = hints.filter((h) => h !== newest).reverse();
  return (
    <section className="hints" aria-label="Hints">
      <h2>Hints</h2>
      <div aria-live="polite">
        {newest ? (
          <>
            <HintCard hint={newest} />
            <p className="muted">Hints can be wrong. You know best what your program should do.</p>
          </>
        ) : (
          <p className="muted">Hints appear here when they may help you.</p>
        )}
      </div>
      {earlier.length > 0 && (
        <details>
          <summary>Earlier hints ({earlier.length})</summary>
          {earlier.map((h) => (
            <HintCard key={h.id} hint={h} />
          ))}
        </details>
      )}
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
