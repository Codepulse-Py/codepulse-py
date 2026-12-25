import { useRef, useState, useSyncExternalStore } from "react";
import { CodeEditor } from "./CodeEditor.tsx";
import { Hints, Output } from "./panels.tsx";
import type { Session } from "./session.ts";

const LINK = { saved: "Saved", saving: "Saving…", offline: "Offline. Your work is kept here." };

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
