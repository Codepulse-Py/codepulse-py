import { type Dashboard, percent, rows, step } from "./dashboard.ts";
import "./heatmap.css";

export function Heatmap({ data }: { data: Pick<Dashboard, "students" | "assignments" | "cells"> }) {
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
              {data.assignments.map((a) => <th scope="col" key={a.name}>{a.title ?? a.name}</th>)}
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
