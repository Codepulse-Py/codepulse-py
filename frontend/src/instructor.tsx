import { type FormEvent, useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { type Dashboard, HELP, percent, rows, step, TITLES } from "./dashboard.ts";
import "./style.css";
import "./instructor.css";

const SAVED = "codepulse.instructor";
const EVERY_MS = 30_000;

class Refused extends Error {}

async function load(token: string): Promise<Dashboard> {
  let r: Response;
  try {
    r = await fetch("/api/dashboard", {
      // Only visible ASCII can be in a header; anything else is a wrong code anyway.
      headers: { Authorization: `Bearer ${encodeURI(token)}` },
    });
  } catch {
    throw new Error("The server cannot be reached.");
  }
  if (r.status === 401) throw new Refused("This access code is not correct.");
  if (r.status === 403) throw new Refused("The dashboard is switched off on this server.");
  if (!r.ok) throw new Error("The server is not ready.");
  return r.json();
}

function SignIn({ error, onToken }: { error: string; onToken: (t: string) => void }) {
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    onToken(String(new FormData(e.currentTarget).get("token")).trim());
  }
  return (
    <main className="consent">
      <h1>Instructor dashboard</h1>
      <form onSubmit={submit}>
        <label>
          Access code
          <input name="token" type="password" required autoComplete="off" />
        </label>
        {error && <p className="error" role="alert">{error}</p>}
        <button className="primary">Open</button>
      </form>
    </main>
  );
}

const when = (iso: string) =>
  new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

function Heatmap({ data }: { data: Dashboard }) {
  return (
    <section>
      <h2>Misconceptions by assignment</h2>
      <p className="muted">
        Share of the students who worked on the assignment and showed the misconception at least once.
      </p>
      <div className="scroll" tabIndex={0} role="region" aria-label="Misconceptions by assignment">
        <table className="heatmap">
          <thead>
            <tr>
              <th scope="col">Misconception</th>
              <th scope="col">Whole course</th>
              {data.assignments.map((a) => <th scope="col" key={a.name}>{a.name}</th>)}
            </tr>
          </thead>
          <tbody>
            {rows(data).map((r) => (
              <tr key={r.label}>
                <th scope="row">{r.title}</th>
                {r.counts.map((c) => (
                  <td key={c.key} className={`s${step(c.n, c.of)}`}>
                    <strong>{percent(c.n, c.of)}</strong>
                    <span>{c.n} of {c.of}</span>
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ul className="key" aria-label="Colours">
        {["Nobody", "Up to 10%", "Up to 25%", "Up to 50%", "More than 50%"].map((t, i) => (
          <li key={t}><i className={`s${i}`} />{t}</li>
        ))}
      </ul>
    </section>
  );
}

function AtRisk({ data }: { data: Dashboard }) {
  return (
    <section>
      <h2>Students who may need help ({data.at_risk.length})</h2>
      <p className="muted">
        A misconception is still open after a question and a diagram, or two or more are open at
        once. This is a reason to talk to the student, not a grade or a prediction.
      </p>
      {data.at_risk.length === 0 ? (
        <p>Nobody at the moment.</p>
      ) : (
        <div className="scroll" tabIndex={0} role="region" aria-label="Students who may need help">
          <table className="risk">
            <thead>
              <tr>
                <th scope="col">Participant</th>
                <th scope="col">Open misconceptions and the last help given</th>
                <th scope="col">Last active</th>
              </tr>
            </thead>
            <tbody>
              {data.at_risk.map((s) => (
                <tr key={s.participant}>
                  <th scope="row">{s.participant}</th>
                  <td>
                    <ul>
                      {s.open.map((o) => (
                        <li key={o.label}>
                          {TITLES[o.label] ?? o.label}{" "}
                          <span className="muted">
                            level {o.level} of 5 ({HELP[o.level]}), since {when(o.since)}
                          </span>
                        </li>
                      ))}
                    </ul>
                  </td>
                  <td>{when(s.last_active)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function App() {
  const [token, setToken] = useState(() => sessionStorage.getItem(SAVED) ?? "");
  const [data, setData] = useState<Dashboard | null>(null);
  const [at, setAt] = useState<Date | null>(null);
  const [error, setError] = useState("");

  const leave = useCallback((why = "") => {
    sessionStorage.removeItem(SAVED);
    setToken("");
    setData(null);
    setError(why);
  }, []);

  useEffect(() => {
    if (!token) return;
    let gone = false;
    let timer: ReturnType<typeof setTimeout>;
    async function look() {
      try {
        const d = await load(token);
        if (gone) return;
        sessionStorage.setItem(SAVED, token);
        setData(d);
        setAt(new Date());
        setError("");
      } catch (e) {
        if (gone) return;
        if (e instanceof Refused) return leave(e.message);
        setError((e as Error).message);
      }
      timer = setTimeout(look, EVERY_MS);
    }
    void look();
    return () => {
      gone = true;
      clearTimeout(timer);
    };
  }, [token, leave]);

  if (!token) return <SignIn error={error} onToken={setToken} />;
  return (
    <main className="dashboard">
      <header>
        <h1>Instructor dashboard</h1>
        <button onClick={() => leave()}>Sign out</button>
      </header>
      {error && <p className="error" role="alert">{error} Trying again every 30 seconds.</p>}
      {!data ? (
        !error && <p>Loading…</p>
      ) : (
        <>
          <p className="muted">
            {data.students} {data.students === 1 ? "student has" : "students have"} taken part.
            {at && ` Updated at ${at.toLocaleTimeString()}.`}
          </p>
          {data.models.some((m) => m.includes("stub")) && (
            <p className="draft">
              Some of these results come from the stand-in for the model. It accepts whatever the code
              checks find, so they show code patterns, not confirmed misconceptions.
            </p>
          )}
          {data.students === 0 ? (
            <p>Results appear here when students start to work.</p>
          ) : (
            <>
              <Heatmap data={data} />
              <AtRisk data={data} />
            </>
          )}
        </>
      )}
    </main>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
