import { call, good, type Profile, supabase } from "../api.ts";
import { askAgain } from "../Consent.tsx";
import { Act, Form, Show, text, useLoad, when } from "../ui.tsx";

const ROLE = { student: "Student", instructor: "Instructor", admin: "Administrator" };

function Recording({ me }: { me: Profile }) {
  const page = useLoad(async () => {
    const [consents, sessions] = await Promise.all([
      supabase.from("consents").select("accepted_at").eq("student_id", me.id).is("withdrawn_at", null),
      supabase.from("sessions").select("id", { count: "exact", head: true }).eq("student_id", me.id),
    ]);
    if (sessions.error) good(sessions);
    return { since: good(consents)[0]?.accepted_at as string | undefined, sessions: sessions.count ?? 0 };
  });
  return (
    <section className="card">
      <h2>Recording for research</h2>
      <Show of={page}>
        {({ since, sessions }) => since ? (
          <>
            <p>
              You agreed on {when(since)}. {sessions === 1 ? "One work session is" : `${sessions} work sessions are`} stored.
            </p>
            <Act className="danger" confirm="Withdraw and delete everything that was recorded? This cannot be undone. Your programs and what you handed in stay."
              action={async () => { await call("withdraw_consent"); page.reload(); }}>
              Withdraw and delete
            </Act>
          </>
        ) : (
          <>
            <p>You are not taking part. How you work is not recorded.</p>
            <Act action={async () => { askAgain(); page.reload(); }}>
              Ask me again at the next assignment
            </Act>
          </>
        )}
      </Show>
    </section>
  );
}

export function ProfilePage({ me, onChange }: { me: Profile; onChange: () => Promise<void> }) {
  const teacher = me.role !== "student";
  const save = async (change: Partial<Profile>) => {
    good(await supabase.from("profiles").update(change).eq("id", me.id).select("id").single());
    await onChange();
  };
  return (
    <>
      <h1>{me.full_name}</h1>
      <p className="muted">{ROLE[me.role]} since {new Date(me.created_at).toLocaleDateString(undefined, { dateStyle: "long" })}</p>
      <section className="card">
        <h2>About you</h2>
        <p className="muted">
          {teacher ? "Your students see this on their course page." : "The instructors of your courses see this."}
        </p>
        <Form submit="Save" done="Saved" action={(d) => save({
          full_name: text(d, "full_name"), institution: text(d, "institution"), about: text(d, "about"),
        })}>
          <label>Name<input name="full_name" required maxLength={100} defaultValue={me.full_name} autoComplete="name" /></label>
          <label>University or school<input name="institution" maxLength={150} defaultValue={me.institution} /></label>
          <label>
            {teacher ? "About you, office hours, how to reach you" : "About you"}
            <textarea name="about" rows={3} maxLength={1000} defaultValue={me.about} />
          </label>
        </Form>
      </section>
      {!teacher && <Recording me={me} />}
      {!teacher && (
        <section className="card">
          <h2>Do you teach?</h2>
          {me.wants_instructor ? (
            <>
              <p>You asked for an instructor account. An administrator will confirm it.</p>
              <Act action={() => save({ wants_instructor: false })}>Cancel the request</Act>
            </>
          ) : <Act action={() => save({ wants_instructor: true })}>Ask for an instructor account</Act>}
        </section>
      )}
      <section className="card">
        <h2>Password</h2>
        <Form submit="Change password" done="Changed" action={async (d, form) => {
          good(await supabase.auth.updateUser({ password: String(d.get("password")) }));
          form.reset();
        }}>
          <label>
            New password
            <input name="password" type="password" required minLength={8} maxLength={72} autoComplete="new-password" />
            <small>At least 8 characters</small>
          </label>
        </Form>
      </section>
    </>
  );
}
