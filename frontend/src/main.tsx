import { useSyncExternalStore, useState } from "react";
import { createRoot } from "react-dom/client";
import { ConsentScreen } from "./ConsentScreen.tsx";
import { Session } from "./session.ts";
import { Workspace } from "./Workspace.tsx";
import "./style.css";

const MESSAGE: Record<string, string> = {
  ended: "Your session has ended and your work is saved. Thank you.",
  withdrawn: "Your consent is withdrawn and everything recorded about your work in this session is deleted.",
  session_ended: "This session had already ended, so nothing more is recorded.",
  consent_withdrawn: "Consent for this session was withdrawn, so nothing more is recorded.",
};

function Open({ session, onNew }: { session: Session; onNew: () => void }) {
  const { stopped } = useSyncExternalStore(session.subscribe, session.getState);
  if (!stopped) return <Workspace session={session} />;
  const withdrawn = stopped === "withdrawn" || stopped === "consent_withdrawn";
  return (
    <main className="consent">
      <h1>Session closed</h1>
      <p>{MESSAGE[stopped] ?? `Recording stopped because of a problem (${stopped}). Please tell your instructor.`}</p>
      {!withdrawn && session.recorder.text && (
        <>
          <p>Your code, if you want to copy it:</p>
          <pre className="final">{session.recorder.text}</pre>
        </>
      )}
      <button onClick={onNew}>Start a new session</button>
    </main>
  );
}

function App({ restored }: { restored: Session | null }) {
  const [session, setSession] = useState(restored);
  return session ? (
    <Open session={session} onNew={() => setSession(null)} />
  ) : (
    <ConsentScreen onStart={setSession} />
  );
}

const restored = await Session.restore().catch(() => null);
createRoot(document.getElementById("root")!).render(<App restored={restored} />);
