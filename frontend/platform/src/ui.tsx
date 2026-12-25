// Small shared pieces: routing, loading, messages, forms.

import { type FormEvent, type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "./api.ts";

// ---------------------------------------------------------------- routing: #/courses/123

const read = () => location.hash.replace(/^#\/?/, "").split("/").filter(Boolean).map(decodeURIComponent);

export function useRoute(): string[] {
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const change = () => {
      setRoute(read());
      scrollTo(0, 0);
    };
    addEventListener("hashchange", change);
    return () => removeEventListener("hashchange", change);
  }, []);
  return route;
}

export const go = (path: string) => (location.hash = path);

// ---------------------------------------------------------------- loading

export interface Loaded<T> {
  data: T | null;
  error: string;
  reload: () => void;
}

/** Load when the page opens, when `key` changes, and again every `every` ms. */
export function useLoad<T>(load: () => Promise<T>, key = "", every = 0): Loaded<T> {
  const [state, setState] = useState<{ key: string; data: T | null; error: string }>({
    key, data: null, error: "",
  });
  const [turn, setTurn] = useState(0);
  const latest = useRef(load);
  latest.current = load;
  useEffect(() => {
    let gone = false;
    let timer: ReturnType<typeof setTimeout>;
    const look = async () => {
      try {
        const data = await latest.current();
        if (!gone) setState({ key, data, error: "" });
      } catch (e) {
        if (!gone) setState((s) => ({ key, data: s.key === key ? s.data : null, error: words(e) }));
      }
      if (every && !gone) timer = setTimeout(look, every);
    };
    void look();
    return () => {
      gone = true;
      clearTimeout(timer);
    };
  }, [key, every, turn]);
  const reload = useCallback(() => setTurn((t) => t + 1), []);
  const current = state.key === key ? state : { data: null, error: "" };
  return { data: current.data, error: current.error, reload };
}

export function words(e: unknown): string {
  if (e instanceof ApiError) return e.message;
  console.error(e);
  return "Something went wrong. Try again.";
}

export function Show<T>({ of, children }: { of: Loaded<T>; children: (data: T) => ReactNode }) {
  return (
    <>
      {of.error && (
        <p className="error" role="alert">
          {of.error} <button onClick={of.reload}>Try again</button>
        </p>
      )}
      {of.data === null ? !of.error && <p className="muted">Loading…</p> : children(of.data)}
    </>
  );
}

// ---------------------------------------------------------------- forms

/** A form that waits for its action and shows what went wrong, or `done`. */
export function Form({ action, submit, done = "", children, extra, className = "" }: {
  action: (data: FormData, form: HTMLFormElement) => Promise<unknown>;
  submit: string;
  done?: string;
  children: ReactNode;
  extra?: ReactNode;
  className?: string;
}) {
  const [state, setState] = useState<"" | "busy" | "done">("");
  const [error, setError] = useState("");
  async function send(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    setState("busy");
    setError("");
    try {
      await action(new FormData(form), form);
      setState("done");
    } catch (e) {
      setError(words(e));
      setState("");
    }
  }
  return (
    <form className={`form ${className}`} onSubmit={send} onChange={() => state === "done" && setState("")}>
      {children}
      {error && <p className="error" role="alert">{error}</p>}
      <div className="row">
        <button className="primary" disabled={state === "busy"}>{submit}</button>
        {extra}
        {state === "done" && done && <span className="muted" role="status">✓ {done}</span>}
      </div>
    </form>
  );
}

export const text = (data: FormData, name: string) => String(data.get(name) ?? "").trim();

/** A button whose action can fail. With `confirm`, it asks first. */
export function Act({ action, children, confirm: question, className = "", title }: {
  action: () => Promise<unknown>;
  children: ReactNode;
  confirm?: string;
  className?: string;
  title?: string;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function act() {
    if (question && !window.confirm(question)) return;
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (e) {
      setError(words(e));
    }
    setBusy(false);
  }
  return (
    <>
      <button type="button" className={className} title={title} disabled={busy} onClick={act}>
        {children}
      </button>
      {error && <span className="error" role="alert">{error}</span>}
    </>
  );
}

export function Tabs({ base, tabs, now }: { base: string; tabs: [string, string][]; now: string }) {
  return (
    <nav className="tabs" aria-label="Sections">
      {tabs.map(([path, name]) => (
        <a key={path} href={`#${base}${path ? `/${path}` : ""}`} aria-current={path === now ? "page" : undefined}>
          {name}
        </a>
      ))}
    </nav>
  );
}

export function Tiles({ of }: { of: [string, ReactNode][] }) {
  return (
    <dl className="tiles">
      {of.map(([name, value]) => (
        <div key={name}>
          <dt>{name}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export const when = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "–";

export function Brand() {
  return (
    <a className="brand" href="#/">
      <svg viewBox="0 0 34 20" width="34" height="20" aria-hidden="true">
        <path d="M1 11h8l3-8 6 15 3.5-7H33" fill="none" stroke="currentColor" strokeWidth="2.6"
          strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      CodePulse-Py
    </a>
  );
}
