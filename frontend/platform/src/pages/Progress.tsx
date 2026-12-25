import { TITLES } from "../../../src/dashboard.ts";
import { HintCard } from "../../../src/panels.tsx";
import type { Hint } from "../../../src/session.ts";
import { call, good, type Profile, type Progress as Line, supabase } from "../api.ts";
import { Misconceptions } from "../misconceptions.tsx";
import { Show, useLoad, when } from "../ui.tsx";

export interface HintRow {
  id: number;
  label: string;
  level: number;
  line: number;
  content: Omit<Hint, "id" | "level" | "line" | "resolved">;
  created_at: string;
  resolved_at: string | null;
  helpful: boolean | null;
  sessions: { assignments: { title: string } | null };
}

/** The hints of one student, the latest first; row level security adds "in my courses". */
export async function hintsOf(student: string, course?: string): Promise<HintRow[]> {
  let q = supabase
    .from("hints")
    .select("*, sessions!inner(student_id, assignments!inner(title, course_id))")
    .eq("sessions.student_id", student);
  if (course) q = q.eq("sessions.assignments.course_id", course);
  return good(await q.order("id", { ascending: false }).limit(50)) as unknown as HintRow[];
}

export function HintList({ hints }: { hints: HintRow[] }) {
  if (hints.length === 0) return <p className="muted">No hints yet.</p>;
  return (
    <div className="history">
      {hints.map((h) => (
        <details key={h.id}>
          <summary>
            <strong>{TITLES[h.label] ?? h.label}</strong> level {h.level}
            <span className="muted">
              {h.sessions.assignments?.title}, {when(h.created_at)}
              {h.resolved_at && ", solved"}
              {h.helpful !== null && (h.helpful ? ", helpful" : ", not helpful")}
            </span>
          </summary>
          <HintCard hint={{ ...h.content, id: h.id, level: h.level, line: h.line, resolved: !!h.resolved_at }} />
        </details>
      ))}
    </div>
  );
}

export function Progress({ me }: { me: Profile }) {
  const page = useLoad(async () => {
    const [progress, hints] = await Promise.all([
      call<Line[]>("student_progress", { p_student: me.id }),
      hintsOf(me.id),
    ]);
    return { progress, hints };
  });
  return (
    <>
      <h1>My progress</h1>
      <p className="muted lead">
        Seven ideas that many people misunderstand when they learn Python. This comes from your recorded work only,
        and the checks can be wrong.
      </p>
      <Show of={page}>
        {({ progress, hints }) => (
          <>
            <Misconceptions of={progress} own />
            <h2>Hints you were given</h2>
            <HintList hints={hints} />
          </>
        )}
      </Show>
    </>
  );
}
