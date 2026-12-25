import { lazy, type ReactNode, Suspense, useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { good, type Profile, supabase } from "./api.ts";
import { Admin } from "./pages/Admin.tsx";
import { ForgotPassword, NewPassword, SignIn, SignUp } from "./pages/Auth.tsx";
import { Landing } from "./pages/Landing.tsx";
import { ProfilePage } from "./pages/ProfilePage.tsx";
import { Student } from "./pages/Student.tsx";
import { Progress } from "./pages/Progress.tsx";
import { Teach } from "./pages/Teach.tsx";
import { TeachCourse } from "./pages/TeachCourse.tsx";
import { Brand, go, useRoute, words } from "./ui.tsx";
import "../../src/style.css";
import "./platform.css";

// The editor is most of this site's size, so it is loaded when it is needed.
const TryPage = lazy(async () => ({ default: (await import("./pages/WorkPage.tsx")).TryPage }));
const WorkPage = lazy(async () => ({ default: (await import("./pages/WorkPage.tsx")).WorkPage }));

const HOME = { student: "/courses", instructor: "/teach", admin: "/admin" };

function Shell({ me, route, children }: { me: Profile; route: string[]; children: ReactNode }) {
  const teacher = me.role !== "student";
  const links: [string, string][] = [
    ...(me.role === "admin" ? [["admin", "Administration"] as [string, string]] : []),
    ...(teacher ? [["teach", "Teaching"] as [string, string]] : []),
    ...(teacher ? [] : ([["courses", "My courses"], ["progress", "My progress"]] as [string, string][])),
  ];
  return (
    <>
      <header className="top">
        <Brand />
        <nav aria-label="Main">
          {links.map(([path, name]) => (
            <a key={path} href={`#/${path}`} aria-current={route[0] === path ? "page" : undefined}>{name}</a>
          ))}
        </nav>
        <span className="spacer" />
        <a href="#/profile" aria-current={route[0] === "profile" ? "page" : undefined}>{me.full_name}</a>
        <button onClick={() => void supabase.auth.signOut({ scope: "local" })}>Sign out</button>
      </header>
      <main className="page">{children}</main>
    </>
  );
}

function App() {
  const route = useRoute();
  const [user, setUser] = useState<string | null | undefined>(undefined); // undefined: not known yet
  const [me, setMe] = useState<Profile | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const { data } = supabase.auth.onAuthStateChange((event, session) => {
      setUser(session?.user.id ?? null);
      if (event === "PASSWORD_RECOVERY") go("/new-password");
      if (event === "SIGNED_OUT") go("/");
    });
    return () => data.subscription.unsubscribe();
  }, []);

  const loadMe = useCallback(async () => {
    if (!user) return setMe(null);
    setError("");
    try {
      const mine = good(await supabase.from("profiles").select("*").eq("id", user).maybeSingle());
      if (mine) setMe(mine as Profile);
      else await supabase.auth.signOut({ scope: "local" }); // the account was deleted
    } catch (e) {
      setError(words(e));
    }
  }, [user]);
  useEffect(() => void loadMe(), [loadMe]);

  const [page, a, b, c] = route;
  useEffect(() => {
    if (me && me.id === user && [undefined, "signin", "signup"].includes(page)) go(HOME[me.role]);
  }, [me, user, page]);

  if (page === "try") return <TryPage />;
  if (user === undefined) return <p className="page muted">Loading…</p>;
  if (!user) {
    if (page === "signin") return <SignIn />;
    if (page === "signup") return <SignUp />;
    if (page === "forgot") return <ForgotPassword />;
    return <Landing />;
  }
  if (page === "new-password") return <NewPassword />;
  if (!me || me.id !== user)
    return error ? (
      <main className="page">
        <p className="error" role="alert">{error}</p>
        <button onClick={() => void loadMe()}>Try again</button>{" "}
        <button onClick={() => void supabase.auth.signOut({ scope: "local" })}>Sign out</button>
      </main>
    ) : <p className="page muted">Loading…</p>;
  if (page === "work" && a) return <WorkPage key={a} id={a} />;

  const teacher = me.role !== "student";
  return (
    <Shell me={me} route={route}>
      {page === "profile" ? <ProfilePage me={me} onChange={loadMe} />
        : page === "admin" && me.role === "admin" ? <Admin tab={a ?? ""} me={me} />
        : page === "teach" && teacher ? (a ? <TeachCourse id={a} tab={b ?? ""} item={c} /> : <Teach />)
        : page === "courses" && !teacher ? <Student />
        : page === "progress" && !teacher ? <Progress me={me} />
        : <><h1>This page does not exist</h1><a href={`#${HOME[me.role]}`}>Go to your start page</a></>}
    </Shell>
  );
}

createRoot(document.getElementById("root")!).render(
  <Suspense fallback={<p className="page muted">Loading…</p>}><App /></Suspense>,
);
