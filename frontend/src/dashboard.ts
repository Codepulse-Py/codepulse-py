// The data of the instructor dashboard, and what the heatmap makes of it (docs/dashboard.md).

export interface Dashboard {
  students: number;
  assignments: { name: string; title?: string; students: number }[]; // `name` identifies it
  cells: { assignment: string | null; label: string; students: number }[]; // null: whole course
  at_risk: {
    participant: string;
    open: { label: string; level: number; since: string }[];
    last_active: string;
  }[];
  models: string[];
}

export const TITLES: Record<string, string> = {
  mutable_default: "Mutable default argument",
  aliasing: "Variable aliasing",
  identity_literal: "Identity vs equality",
  indentation_scope: "Indentation scope",
  global_local: "Global vs local scope",
  self_confusion: "Confusion about self",
  int_division: "Int vs float division",
};

export const HELP = ["", "Question", "Diagram", "Worked example", "Side by side", "Explanation"];

/** Upper limits of the colour steps, as shares of the students. Step 0 is "nobody". */
export const STEPS = [0, 0.1, 0.25, 0.5, 1];

export const step = (n: number, of: number): number =>
  n <= 0 || of <= 0 ? 0 : STEPS.findIndex((limit) => n / of <= limit);

/** Never "0%" for somebody, or "100%" when somebody is missing. */
export function percent(n: number, of: number): string {
  if (n <= 0 || of <= 0) return "0%";
  if (n >= of) return "100%";
  return `${Math.min(99, Math.max(1, Math.round((100 * n) / of)))}%`;
}

export interface Row {
  label: string;
  title: string;
  counts: { key: string; n: number; of: number }[]; // the whole course, then each assignment
}

/** One row for each misconception, the most common in the course first. */
export function rows(d: Pick<Dashboard, "students" | "assignments" | "cells">): Row[] {
  const found = new Map(d.cells.map((c) => [JSON.stringify([c.assignment, c.label]), c.students]));
  const columns = [{ name: null, students: d.students }, ...d.assignments];
  return Object.entries(TITLES)
    .map(([label, title]) => ({
      label,
      title,
      counts: columns.map((c) => ({
        key: JSON.stringify(c.name),
        n: found.get(JSON.stringify([c.name, label])) ?? 0,
        of: c.students,
      })),
    }))
    .sort((a, b) => b.counts[0].n - a.counts[0].n);
}
