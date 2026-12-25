import { useState } from "react";
import { call } from "./api.ts";
import { Act } from "./ui.tsx";

// DRAFT wording: it needs approval before any real participant sees it. When the text changes,
// change VERSION here and `consent_version` in supabase/migrations with a new migration.
const VERSION = "platform-2026-12a";
const PRIVATE = "codepulse.private"; // the student chose to work without recording

export const chosePrivate = (student: string) => localStorage.getItem(PRIVATE) === student;
export const askAgain = () => localStorage.removeItem(PRIVATE);

async function giveConsent() {
  await call("give_consent", { p_version: VERSION });
  askAgain();
}

export function ConsentChoice({ student, onChoice }: { student: string; onChoice: (record: boolean) => void }) {
  const [agreed, setAgreed] = useState(false);
  return (
    <main className="page narrow">
      <p className="draft">Draft consent text. Not yet approved for use with participants.</p>
      <h1>Do you want to take part in the research?</h1>
      <p>
        CodePulse-Py is a research project about how people learn Python. If you agree, the editor records
        how you write your code. A computer program, which can include an AI model run by the project, checks
        the recording for common misunderstandings and may show you hints. Hints can be wrong.
      </p>
      <h2>What is recorded</h2>
      <ul>
        <li>Every key you press and every change you make in the editor, with the time</li>
        <li>Text you paste, and where you move the cursor</li>
        <li>When you run your program, and the type of any error</li>
        <li>What the checks found, the hints you were shown, and whether you found them helpful</li>
      </ul>
      <h2>Who can see it</h2>
      <p>
        Your instructor sees, with your name, which misunderstandings were found, which hints you got, and
        the code you hand in. Your instructor does not see your keystrokes or your drafts. The project's
        researchers can use the recording. It is stored by Supabase in Ireland (EU).
      </p>
      <h2>What is not recorded</h2>
      <p>Your program's input and output, and anything outside the editor.</p>
      <h2>Your choice</h2>
      <p>
        Taking part is voluntary and does not affect your course. Without recording you can still write, run
        and hand in your programs. Simple checks then run only in your browser. If you agree, you can withdraw
        at any time on your profile page, and everything recorded is deleted.
      </p>
      <label className="check">
        <input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} />
        I have read this and agree to take part.
      </label>
      <div className="row">
        {agreed ? (
          <Act className="primary" action={async () => { await giveConsent(); onChoice(true); }}>
            Agree and start
          </Act>
        ) : <button className="primary" disabled>Agree and start</button>}
        <button onClick={() => { localStorage.setItem(PRIVATE, student); onChoice(false); }}>
          Work without recording
        </button>
      </div>
    </main>
  );
}
