import { useState } from "react";
import { type Dashboard, HELP, TITLES } from "../../../src/dashboard.ts";
import { Heatmap } from "../../../src/Heatmap.tsx";
import { type Assignment, call, type Course, good, type Profile, type Progress, supabase } from "../api.ts";
import { Misconceptions } from "../misconceptions.tsx";
import { Act, Form, go, Show, Tabs, text, Tiles, useLoad, when } from "../ui.tsx";
import { HintList, hintsOf } from "./Progress.tsx";

type Overview = Omit<Dashboard, "at_risk"> & {
  enrolled: number;
  submissions: number;
  at_risk: (Dashboard["at_risk"][number] & { id: string })[];
};

function OverviewTab({ course }: { course: Course }) {
  const page = useLoad(() => call<Overview>("course_dashboard", { p_course: course.id }), course.id, 30_000);
  return (
    <Show of={page}>
      {(d) => (
        <>
          <Tiles of={[["Enrolled", d.enrolled], ["Recorded work from", `${d.students} of ${d.enrolled}`],
            ["Handed in", d.submissions], ["May need help", d.at_risk.length]]} />
          {d.students === 0 ? (
            <p>
              Results appear here when students work on a published assignment. Only work of students who agreed to the
              recording is counted.
            </p>
          ) : (
            <>
              {d.models.some((m) => /^rule checks$/i.test(m)) && (
                <p className="draft">
                  Some of these results come from the rule checks, without a model. They show code patterns, not
                  confirmed misconceptions.
                </p>
              )}
              <Heatmap data={d} />
              <section>
                <h2>Students who may need help</h2>
                <p className="muted">
                  A misconception is still open after a question and a diagram, or two or more are open at once. This is
                  a reason to talk to the student, not a grade or a prediction.
                </p>
                {d.at_risk.length === 0 ? <p>Nobody at the moment.</p> : (
                  <div className="scroll">
                    <table className="list">
                      <thead><tr><th>Student</th><th>Open, with the last help given</th><th>Last active</th></tr></thead>
                      <tbody>
                        {d.at_risk.map((s) => (
                          <tr key={s.id}>
                            <th scope="row"><a href={`#/teach/${course.id}/students/${s.id}`}>{s.participant}</a></th>
                            <td>{s.open.map((o) => (
                              <div key={o.label}>{TITLES[o.label]} <span className="muted">{HELP[o.level].toLowerCase()}, level {o.level} of 5</span></div>
                            ))}</td>
                            <td>{when(s.last_active)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            </>
          )}
        </>
      )}
    </Show>
  );
}

const local = (iso: string | null) => {
  if (!iso) return "";
  const d = new Date(iso);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
};

function AssignmentForm({ course, a, onDone }: { course: Course; a?: Assignment; onDone: () => void }) {
  return (
    <Form submit={a ? "Save" : "Add assignment"} done="Saved"
      extra={a && <Act className="danger" confirm={`Delete ${a.title}?`} action={async () => {
        good(await supabase.from("assignments").delete().eq("id", a.id).select("id").single());
        onDone();
      }}>Delete</Act>}
      action={async (d, form) => {
        const due = text(d, "due_at");
        const values = {
          title: text(d, "title"), instructions: text(d, "instructions"),
          starter_code: String(d.get("starter_code")).replaceAll("\r\n", "\n"),
          due_at: due ? new Date(due).toISOString() : null, published: d.get("published") === "on",
        };
        good(a
          ? await supabase.from("assignments").update(values).eq("id", a.id).select("id").single()
          : await supabase.from("assignments").insert({ ...values, course_id: course.id }).select("id").single());
        if (!a) form.reset();
        onDone();
      }}>
      <label>Title<input name="title" required maxLength={120} defaultValue={a?.title} /></label>
      <label>Task<textarea name="instructions" rows={5} maxLength={20_000} defaultValue={a?.instructions} /></label>
      <label>
        Code to start with
        <textarea name="starter_code" className="mono" rows={5} maxLength={50_000} spellCheck={false} defaultValue={a?.starter_code} />
      </label>
      <label>Due<input name="due_at" type="datetime-local" defaultValue={local(a?.due_at ?? null)} /></label>
      <label className="check"><input name="published" type="checkbox" defaultChecked={a?.published ?? true} />Students can see it</label>
    </Form>
  );
}

function AssignmentsTab({ course }: { course: Course }) {
  const page = useLoad(async () => good(await supabase.from("assignments").select("*, submissions(count)")
    .eq("course_id", course.id).order("created_at")) as (Assignment & { submissions: { count: number }[] })[], course.id);
  return (
    <Show of={page}>
      {(all) => (
        <>
          {all.map((a) => (
            <details className="card" key={a.id}>
              <summary>
                <h2>{a.title}{!a.published && <span className="chip">Hidden</span>}</h2>
                <span className="muted">{a.due_at ? `Due ${when(a.due_at)}` : "No date"}</span>
                <a href={`#/teach/${course.id}/work/${a.id}`}>{a.submissions[0].count} handed in</a>
              </summary>
              <AssignmentForm course={course} a={a} onDone={page.reload} />
            </details>
          ))}
          <section className="card">
            <h2>New assignment</h2>
            <AssignmentForm course={course} onDone={page.reload} />
          </section>
        </>
      )}
    </Show>
  );
}

function HandedIn({ course, id }: { course: Course; id: string }) {
  const page = useLoad(async () => {
    const [a, work, people] = await Promise.all([
      supabase.from("assignments").select("title").eq("id", id).single(),
      supabase.from("submissions").select("student_id, code, submitted_at").eq("assignment_id", id).order("submitted_at"),
      supabase.from("profiles").select("id, full_name"),
    ]);
    const names = new Map(good(people).map((p) => [p.id, p.full_name]));
    return { title: good(a).title as string, work: good(work).map((w) => ({ ...w, name: names.get(w.student_id) ?? "Left the course" })) };
  }, id);
  return (
    <>
      <p><a href={`#/teach/${course.id}/assignments`}>← Assignments</a></p>
      <Show of={page}>
        {({ title, work }) => (
          <>
            <h2>{title}: handed in</h2>
            {work.length === 0 && <p>Nobody has handed in yet.</p>}
            {work.map((w) => (
              <details className="card" key={w.student_id}>
                <summary><h3>{w.name}</h3><span className="muted">{when(w.submitted_at)}</span></summary>
                <pre className="code">{w.code || "(empty)"}</pre>
              </details>
            ))}
          </>
        )}
      </Show>
    </>
  );
}

interface Row {
  id: string;
  full_name: string;
  joined_at: string;
  last_active: string | null;
  submissions: number;
  open: number;
  at_risk: boolean;
}

function StudentsTab({ course }: { course: Course }) {
  const page = useLoad(() => call<Row[]>("course_students", { p_course: course.id }), course.id);
  return (
    <Show of={page}>
      {(all) => all.length === 0 ? <p>No students yet. Share the course code <strong className="mono">{course.join_code}</strong> with them.</p> : (
        <div className="scroll">
          <table className="list">
            <thead><tr><th>Student</th><th>Open misconceptions</th><th>Handed in</th><th>Last recorded work</th></tr></thead>
            <tbody>
              {all.map((s) => (
                <tr key={s.id}>
                  <th scope="row"><a href={`#/teach/${course.id}/students/${s.id}`}>{s.full_name}</a></th>
                  <td>{s.open}{s.at_risk && <span className="chip warn">May need help</span>}</td>
                  <td>{s.submissions}</td>
                  <td>{s.last_active ? when(s.last_active) : "None"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Show>
  );
}

function StudentPage({ course, id }: { course: Course; id: string }) {
  const page = useLoad(async () => {
    const [profile, progress, hints, work] = await Promise.all([
      supabase.from("profiles").select("*").eq("id", id).maybeSingle(),
      call<Progress[]>("student_progress", { p_student: id }),
      hintsOf(id, course.id),
      supabase.from("submissions").select("assignment_id, code, submitted_at, assignments!inner(title, course_id)")
        .eq("student_id", id).eq("assignments.course_id", course.id).order("submitted_at"),
    ]);
    return { profile: good(profile) as Profile | null, progress, hints,
      work: good(work) as unknown as { assignment_id: string; code: string; submitted_at: string; assignments: { title: string } }[] };
  }, id);
  return (
    <>
      <p><a href={`#/teach/${course.id}/students`}>← Students</a></p>
      <Show of={page}>
        {({ profile, progress, hints, work }) => (
          <>
            <h2 className="big">{profile?.full_name ?? "This student left the course"}</h2>
            {profile && (profile.institution || profile.about) && (
              <p className="muted">{[profile.institution, profile.about].filter(Boolean).join(". ")}</p>
            )}
            <p className="muted lead">
              From recorded work in your courses. The checks can be wrong: use this to start a conversation, not to grade.
            </p>
            <Misconceptions of={progress} own={false} />
            <h2>Hints given</h2>
            <HintList hints={hints} />
            <h2>Handed in</h2>
            {work.length === 0 && <p className="muted">Nothing yet.</p>}
            {work.map((w) => (
              <details className="card" key={w.assignment_id}>
                <summary><h3>{w.assignments.title}</h3><span className="muted">{when(w.submitted_at)}</span></summary>
                <pre className="code">{w.code || "(empty)"}</pre>
              </details>
            ))}
            {profile && (
              <Act className="quiet" confirm={`Remove ${profile.full_name} from ${course.name}?`} action={async () => {
                good(await supabase.from("enrollments").delete().eq("course_id", course.id).eq("student_id", id).select());
                go(`/teach/${course.id}/students`);
              }}>Remove from the course</Act>
            )}
          </>
        )}
      </Show>
    </>
  );
}

function SettingsTab({ course, onChange }: { course: Course; onChange: () => void }) {
  const save = async (values: Partial<Course>) => {
    good(await supabase.from("courses").update(values).eq("id", course.id).select("id").single());
    onChange();
  };
  return (
    <>
      <section className="card">
        <h2>Course</h2>
        <Form submit="Save" done="Saved" action={(d) => save({ name: text(d, "name"), description: text(d, "description") })}>
          <label>Name<input name="name" required maxLength={120} defaultValue={course.name} /></label>
          <label>Description<textarea name="description" rows={3} maxLength={2000} defaultValue={course.description} /></label>
        </Form>
      </section>
      <section className="card">
        <h2>{course.archived ? "This course is over" : "End the course"}</h2>
        <p>When a course is over, students can still see it but cannot work on it, and nobody can join.</p>
        <Act action={() => save({ archived: !course.archived })}>{course.archived ? "Open it again" : "End the course"}</Act>
      </section>
    </>
  );
}

export function TeachCourse({ id, tab, item }: { id: string; tab: string; item?: string }) {
  const page = useLoad(async () => good(await supabase.from("courses").select("*").eq("id", id).maybeSingle()) as Course | null, id);
  const [copied, setCopied] = useState(false);
  return (
    <Show of={page}>
      {(course) => course && (
        <>
          <p><a href="#/teach">← Teaching</a></p>
          <div className="title">
            <h1>{course.name}</h1>
            <button onClick={() => void navigator.clipboard.writeText(course.join_code).then(() => setCopied(true))}>
              Course code <strong className="mono">{course.join_code}</strong> {copied ? "✓ copied" : ""}
            </button>
          </div>
          <Tabs base={`/teach/${id}`} now={tab === "work" ? "assignments" : tab}
            tabs={[["", "Overview"], ["assignments", "Assignments"], ["students", "Students"], ["settings", "Settings"]]} />
          {tab === "assignments" ? <AssignmentsTab course={course} />
            : tab === "work" && item ? <HandedIn course={course} id={item} />
            : tab === "students" ? (item ? <StudentPage course={course} id={item} /> : <StudentsTab course={course} />)
            : tab === "settings" ? <SettingsTab course={course} onChange={page.reload} />
            : <OverviewTab course={course} />}
        </>
      )}
    </Show>
  );
}
