import { useEffect, useState, useSyncExternalStore } from "react";
import { CodeEditor } from "../../../src/CodeEditor.tsx";
import { Hints, Output } from "../../../src/panels.tsx";
import { type Assignment, call, good, supabase } from "../api.ts";
import { chosePrivate, ConsentChoice } from "../Consent.tsx";
import { Act, go, Show, useLoad, when, words } from "../ui.tsx";
import { Work, type WorkState } from "../work.ts";

const SAVED: Record<WorkState["saved"], string> = {
  saved: "Saved",
  saving: "Saving…",
  offline: "Not saved: no connection. Keep this page open.",
  none: "",
};

const EXAMPLE = `# This program should print the middle mark, but it stops with an error.
# Run it, then try to repair it. If you get stuck, a hint appears after about 30 seconds.

marks = [55, 61, 74, 80, 92]

middle = marks[len(marks) / 2]
print("The middle mark is", middle)
`;

function Workspace({ work, title, back, instructions, handedIn }: {
  work: Work;
  title: string;
  back: string;
  instructions?: string;
  handedIn?: string | null;
}) {
  const state = useSyncExternalStore(work.subscribe, work.getState);
  const [stdin, setStdin] = useState("");
  const [submitted, setSubmitted] = useState(handedIn ?? null);

  useEffect(() => {
    work.start();
    return () => void work.close();
  }, [work]);

  return (
    <div className="workspace">
      <header>
        <a href={`#${back}`}>← Back</a>
        <strong>{title}</strong>
        <span className={`link ${state.saved}`} role="status">{SAVED[state.saved]}</span>
        <span className={`link rec ${state.recorded ? "on" : ""}`}
          title={state.recorded ? "How you work is recorded for the research, as you agreed." : "How you work stays in this browser."}>
          {state.recorded ? "Recording" : "Not recorded"}
        </span>
        <span className="spacer" />
        {work.assignment && (
          <>
            {submitted && <span className="link">Handed in {when(submitted)}</span>}
            <Act action={async () => {
              await work.save();
              setSubmitted(await call<string>("submit_work", {
                p_assignment: work.assignment, p_code: work.recorder.text,
              }));
            }}>{submitted ? "Hand in again" : "Hand in"}</Act>
          </>
        )}
        <button className="primary" onClick={() => work.run(stdin)} disabled={state.running} title="Ctrl+Enter or ⌘+Enter">
          {state.running ? "Running…" : "Run"}
        </button>
      </header>
      <CodeEditor recorder={work.recorder} onRun={() => work.run(stdin)} />
      <aside>
        {instructions && (
          <details open className="task">
            <summary><h2>Task</h2></summary>
            <p className="prose">{instructions}</p>
          </details>
        )}
        <Hints hints={state.hints} below={(h) => (
          <p className="rate">
            {(["Helpful", "Not helpful"] as const).map((name, i) => (
              <button key={name} aria-pressed={"helpful" in h && h.helpful === (i === 0)}
                onClick={() => work.rate(h.id, i === 0)}>{name}</button>
            ))}
          </p>
        )} />
        {state.analysis === "off" && <p className="muted">The checks could not start in this browser, so there are no hints. Everything else works.</p>}
        <label className="stdin">
          Program input
          <textarea value={stdin} onChange={(e) => setStdin(e.target.value)} rows={3} maxLength={100_000}
            spellCheck={false} placeholder="One line for each input() in your program" />
        </label>
        <Output state={state} />
      </aside>
    </div>
  );
}

async function load(id: string) {
  const student = (await supabase.auth.getSession()).data.session!.user.id;
  const [assignment, draft, submission, consent] = await Promise.all([
    supabase.from("assignments").select("*").eq("id", id).maybeSingle(),
    supabase.from("drafts").select("code").eq("assignment_id", id).maybeSingle(),
    supabase.from("submissions").select("code, submitted_at").eq("assignment_id", id).eq("student_id", student).maybeSingle(),
    supabase.from("consents").select("id").eq("student_id", student).is("withdrawn_at", null),
  ]);
  const a = good(assignment) as Assignment | null;
  const s = good(submission) as { code: string; submitted_at: string } | null;
  const d = good(draft) as { code: string } | null;
  return { student, assignment: a, code: d?.code ?? s?.code ?? a?.starter_code ?? "",
    submitted: s?.submitted_at ?? null, consent: good(consent).length > 0 };
}

export function WorkPage({ id }: { id: string }) {
  const page = useLoad(() => load(id), id);
  const [work, setWork] = useState<Work | null>(null);
  const [asked, setAsked] = useState(false);
  const [error, setError] = useState("");
  const data = page.data;

  async function open(record: boolean) {
    setAsked(false);
    try {
      setWork(await Work.open(id, data!.code, record));
    } catch (e) {
      setError(words(e));
    }
  }
  useEffect(() => {
    if (!data?.assignment || work) return;
    if (data.consent) void open(true);
    else if (chosePrivate(data.student)) void open(false);
    else setAsked(true);
    // Once, when the data is there.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data]);

  if (asked) return <ConsentChoice student={data!.student} onChoice={(r) => void open(r)} />;
  if (work && data?.assignment)
    return <Workspace work={work} title={data.assignment.title} back="/courses"
      instructions={data.assignment.instructions} handedIn={data.submitted} />;
  return (
    <main className="page">
      {error && <><p className="error" role="alert">{error}</p><button onClick={() => go("/courses")}>Back to my courses</button></>}
      {!error && <Show of={page}>{(d) => d.assignment ? <p className="muted">Opening…</p> : (
        <><h1>This assignment is not available</h1><a href="#/courses">Back to my courses</a></>
      )}</Show>}
    </main>
  );
}

export function TryPage() {
  const [work] = useState(() => new Work(null, null, EXAMPLE, []));
  return <Workspace work={work} title="Try the editor" back="/" />;
}
