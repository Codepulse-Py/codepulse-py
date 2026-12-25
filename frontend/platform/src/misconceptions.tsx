import { HELP, TITLES } from "../../src/dashboard.ts";
import type { Progress } from "./api.ts";
import { when } from "./ui.tsx";

const MEANING: Record<string, string> = {
  mutable_default: "A default value such as [] is made once, when the function is defined, and then shared by all calls.",
  aliasing: "b = a gives the same list a second name. It does not make a copy.",
  identity_literal: "is asks whether two names mean the same object. == asks whether the values are equal.",
  indentation_scope: "The indentation decides which lines belong to a loop, a condition or a function.",
  global_local: "Assigning to a name inside a function makes a new local variable there.",
  self_confusion: "A method gets its object as the first parameter, self.",
  int_division: "/ always gives a float. // gives a whole number, as an index or range() needs.",
};

/** What is known about one student, for the student and for the instructor. */
export function Misconceptions({ of, own }: { of: Progress[]; own: boolean }) {
  const known = new Map(of.map((p) => [p.label, p]));
  const rank = (label: string) => {
    const p = known.get(label);
    return !p ? 0 : p.level ? 10 + p.level : 1;
  };
  const labels = Object.keys(TITLES).sort((a, b) => rank(b) - rank(a));
  return (
    <ul className="known">
      {labels.map((label) => {
        const p = known.get(label);
        const state = !p ? "none" : p.level ? "open" : "past";
        return (
          <li key={label} className={state}>
            <div>
              <h3>{TITLES[label]}</h3>
              <p className="muted">{MEANING[label]}</p>
            </div>
            <div className="facts">
              <strong>
                {state === "open" ? "Working on it" : state === "past" ? "Not seen lately" : "Not seen"}
              </strong>
              {p && (
                <span className="muted">
                  {p.level > 0 && <>Last help: {HELP[p.level].toLowerCase()} ({p.level} of 5)<br /></>}
                  Seen {p.detections === 1 ? "once" : `${p.detections} times`}, last {when(p.last_seen)}
                </span>
              )}
            </div>
          </li>
        );
      })}
      {own && of.length === 0 && (
        <li className="none"><p className="muted">Nothing has been found in your programs so far.</p></li>
      )}
    </ul>
  );
}
