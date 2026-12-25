import { type Course, good, supabase } from "../api.ts";
import { Form, go, Show, text, useLoad } from "../ui.tsx";

export function Teach() {
  const page = useLoad(async () => {
    const id = (await supabase.auth.getSession()).data.session!.user.id;
    return good(await supabase.from("courses").select("*, enrollments(count), assignments(count)")
      .eq("owner", id).order("archived").order("created_at")) as (Course & Record<"enrollments" | "assignments", { count: number }[]>)[];
  });
  return (
    <>
      <h1>Teaching</h1>
      <Show of={page}>
        {(courses) => (
          <>
            {courses.length === 0 && <p>You have no course yet. Create one, then share its code with your students.</p>}
            <div className="cards">
              {courses.map((c) => (
                <a className="card" key={c.id} href={`#/teach/${c.id}`}>
                  <h2>{c.name}{c.archived && <span className="chip">Over</span>}</h2>
                  <p className="muted">
                    {c.enrollments[0].count} {c.enrollments[0].count === 1 ? "student" : "students"},{" "}
                    {c.assignments[0].count} {c.assignments[0].count === 1 ? "assignment" : "assignments"}
                  </p>
                </a>
              ))}
            </div>
            <section className="card">
              <h2>New course</h2>
              <Form submit="Create course" action={async (d) => {
                const c = good(await supabase.from("courses")
                  .insert({ name: text(d, "name"), description: text(d, "description") }).select("id").single());
                go(`/teach/${c.id}/assignments`);
              }}>
                <label>Name<input name="name" required maxLength={120} placeholder="Introduction to Python, group 2" /></label>
                <label>Description<textarea name="description" rows={2} maxLength={2000} /></label>
              </Form>
            </section>
          </>
        )}
      </Show>
    </>
  );
}
