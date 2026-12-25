import { type Assignment, call, type Course, good, type Profile, supabase } from "../api.ts";
import { Act, Form, Show, text, useLoad, when } from "../ui.tsx";

type Joined = Course & { assignments: Assignment[]; teacher: Profile | undefined };

async function load() {
  const [courses, assignments, people, drafts, submissions] = await Promise.all([
    supabase.from("courses").select("*").order("created_at"),
    supabase.from("assignments").select("*").order("created_at"),
    supabase.from("profiles").select("*"),
    supabase.from("drafts").select("assignment_id"),
    supabase.from("submissions").select("assignment_id, submitted_at"),
  ]);
  const work = good(assignments) as Assignment[];
  const teachers = good(people) as Profile[];
  return {
    courses: (good(courses) as Course[]).map((c): Joined => ({
      ...c,
      assignments: work.filter((a) => a.course_id === c.id),
      teacher: teachers.find((p) => p.id === c.owner),
    })),
    drafts: new Set(good(drafts).map((d) => d.assignment_id as string)),
    submitted: new Map(good(submissions).map((s) => [s.assignment_id as string, s.submitted_at as string])),
  };
}

function Due({ a, done }: { a: Assignment; done: boolean }) {
  if (!a.due_at) return <span className="muted">No date</span>;
  const late = !done && new Date(a.due_at) < new Date();
  return <span className={late ? "error" : ""}>{when(a.due_at)}{late && " (past)"}</span>;
}

export function Student() {
  const page = useLoad(load);
  return (
    <>
      <h1>My courses</h1>
      <Show of={page}>
        {({ courses, drafts, submitted }) => (
          <>
            {courses.length === 0 && <p>You are not in a course yet. Enter the code that your instructor gave you.</p>}
            {courses.map((c) => (
              <section className="card" key={c.id}>
                <h2>{c.name}{c.archived && <span className="chip">Over</span>}</h2>
                {c.description && <p className="prose">{c.description}</p>}
                {c.teacher && (
                  <p className="muted">
                    Instructor: {c.teacher.full_name}{c.teacher.institution && `, ${c.teacher.institution}`}
                    {c.teacher.about && <><br />{c.teacher.about}</>}
                  </p>
                )}
                {c.assignments.length === 0 ? <p className="muted">There are no assignments yet.</p> : (
                  <div className="scroll">
                    <table className="list">
                      <thead><tr><th>Assignment</th><th>Due</th><th>Your work</th><th /></tr></thead>
                      <tbody>
                        {c.assignments.map((a) => (
                          <tr key={a.id}>
                            <th scope="row">{a.title}</th>
                            <td><Due a={a} done={submitted.has(a.id)} /></td>
                            <td>
                              {submitted.has(a.id) ? `Handed in ${when(submitted.get(a.id)!)}`
                                : drafts.has(a.id) ? "Started" : "Not started"}
                            </td>
                            <td className="end">
                              {!c.archived && (
                                <a className="button" href={`#/work/${a.id}`}>
                                  {drafts.has(a.id) || submitted.has(a.id) ? "Continue" : "Start"}
                                </a>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
                <Act className="quiet" confirm={`Leave ${c.name}? What you handed in stays with the instructor.`}
                  action={async () => {
                    const id = (await supabase.auth.getSession()).data.session!.user.id;
                    good(await supabase.from("enrollments").delete().eq("course_id", c.id).eq("student_id", id).select());
                    page.reload();
                  }}>Leave this course</Act>
              </section>
            ))}
            <section className="card">
              <h2>Join a course</h2>
              <Form className="inline" submit="Join" action={async (d, form) => {
                await call("join_course", { p_code: text(d, "code") });
                form.reset();
                page.reload();
              }}>
                <label>Course code<input name="code" required maxLength={12} autoComplete="off" spellCheck={false} /></label>
              </Form>
            </section>
          </>
        )}
      </Show>
    </>
  );
}
