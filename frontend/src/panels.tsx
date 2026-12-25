// Hints and program output, as the student sees them beside the editor.

import type { ReactNode } from "react";
import type { Hint, RunResult, State } from "./session.ts";

const STATUS: Record<RunResult["status"], string> = {
  ok: "Finished",
  error: "Stopped with an error",
  timeout: "Stopped: it ran for more than 10 seconds. Is there an endless loop?",
  output_limit: "Stopped: it printed too much. Is there an endless loop?",
  killed: "Stopped: it used too much memory or was ended by the system.",
};

export function Output({ state }: { state: Pick<State, "running" | "problem" | "result"> }) {
  const { running, problem, result } = state;
  return (
    <section className="output" aria-label="Output" aria-live="polite">
      <h2>Output</h2>
      {running && <p className="muted">Running…</p>}
      {problem && <p className="error">{problem}</p>}
      {result && (
        <>
          <p className={result.status === "ok" ? "muted" : "error"}>
            {STATUS[result.status]} ({(result.duration_ms / 1000).toFixed(2)} s)
          </p>
          {result.stdout && <pre>{result.stdout}</pre>}
          {result.stderr && <pre className="stderr">{result.stderr}</pre>}
          {result.truncated && <p className="muted">The output was too long and has been cut.</p>}
        </>
      )}
      {!running && !problem && !result && (
        <p className="muted">Run your program to see what it prints.</p>
      )}
    </section>
  );
}

/** `code` between backticks. Always text, never HTML: it can quote the student's program. */
function Text({ text }: { text: string }) {
  return <p>{text.split("`").map((part, i) => (i % 2 ? <code key={i}>{part}</code> : part))}</p>;
}

export function HintCard({ hint, children }: { hint: Hint; children?: ReactNode }) {
  return (
    <article className="hint">
      <h3>{hint.title}</h3>
      <p className="muted">
        {hint.resolved ? "✓ Solved" : `About line ${hint.line} when this was written`}
      </p>
      <Text text={hint.text} />
      {hint.diagram && <pre className="diagram">{hint.diagram}</pre>}
      {hint.code.map((c) => (
        <figure key={c.caption}>
          <figcaption>{c.caption}</figcaption>
          <pre>{c.code}</pre>
        </figure>
      ))}
      {children}
    </article>
  );
}

export function Hints({ hints, below }: { hints: Hint[]; below?: (newest: Hint) => ReactNode }) {
  const newest = hints.filter((h) => !h.resolved).at(-1);
  const earlier = hints.filter((h) => h !== newest).reverse();
  return (
    <section className="hints" aria-label="Hints">
      <h2>Hints</h2>
      <div aria-live="polite">
        {newest ? (
          <>
            <HintCard hint={newest}>{below?.(newest)}</HintCard>
            <p className="muted">Hints can be wrong. You know best what your program should do.</p>
          </>
        ) : (
          <p className="muted">Hints appear here when they may help you.</p>
        )}
      </div>
      {earlier.length > 0 && (
        <details>
          <summary>Earlier hints ({earlier.length})</summary>
          {earlier.map((h) => (
            <HintCard key={h.id} hint={h} />
          ))}
        </details>
      )}
    </section>
  );
}
