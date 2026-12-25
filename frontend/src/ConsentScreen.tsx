import { type FormEvent, useState } from "react";
import { Session } from "./session.ts";

const CODE = "[A-Za-z0-9_\\-]{1,64}"; // as in backend/app/schemas.py

// DRAFT wording: it needs approval before any real participant sees it. When the text changes,
// change CONSENT_VERSION here and in backend/app/schemas.py.
export function ConsentScreen({ onStart }: { onStart: (s: Session) => void }) {
  const [agreed, setAgreed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    setBusy(true);
    setError("");
    try {
      onStart(await Session.start(String(form.get("participant")), String(form.get("assignment"))));
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  const assignment = new URLSearchParams(location.search).get("assignment") ?? "";
  return (
    <main className="consent">
      <p className="draft">Draft consent text. Not yet approved for use with participants.</p>
      <h1>Before you start</h1>
      <p>
        CodePulse-Py is a research project about how people learn Python. While you work in this
        editor, it records how you write your code. A computer program, including an AI model run by
        the project, checks the recording for common misunderstandings and may show you hints. Hints can be wrong.
      </p>
      <h2>What is recorded</h2>
      <ul>
        <li>Every key you press and every change you make in the editor, with the time</li>
        <li>Text you paste, and where you move the cursor</li>
        <li>When you run your program, and the type of any error</li>
        <li>What the checks found, and the hints you were shown</li>
      </ul>
      <h2>Who can see it</h2>
      <p>
        The instructor can see, by participant code, which misunderstandings were found and how much
        help you were given. The instructor's page does not show your code.
      </p>
      <h2>What is not recorded</h2>
      <ul>
        <li>Your name or e-mail address. Do not type them in your code.</li>
        <li>Anything outside this editor</li>
        <li>Your program's input and output</li>
      </ul>
      <h2>Your choice</h2>
      <p>
        Taking part is voluntary. While your session is open you can choose{" "}
        <strong>Withdraw and delete</strong>. Everything recorded about your work in it is then
        deleted. Only your participant code, the assignment, and when you agreed and withdrew are
        kept.
      </p>
      <form onSubmit={submit}>
        <label>
          Participant code
          <input name="participant" required pattern={CODE} autoComplete="off" spellCheck={false}
            title="Letters, numbers, - and _ only" />
          <small>The code you were given. Not your name or student number.</small>
        </label>
        <label>
          Assignment code
          <input name="assignment" required pattern={CODE} defaultValue={assignment}
            autoComplete="off" spellCheck={false} title="Letters, numbers, - and _ only" />
        </label>
        <label className="check">
          <input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} />
          I have read this and agree to take part.
        </label>
        {error && <p className="error" role="alert">{error}</p>}
        <button className="primary" disabled={!agreed || busy}>
          {busy ? "Starting…" : "Start"}
        </button>
      </form>
    </main>
  );
}
