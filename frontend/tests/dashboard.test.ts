import assert from "node:assert/strict";
import { test } from "node:test";
import { type Dashboard, percent, rows, step, TITLES } from "../src/dashboard.ts";

const data: Dashboard = {
  students: 4,
  assignments: [{ name: "Lab1", students: 4 }, { name: "null", students: 2 }],
  cells: [
    { assignment: null, label: "int_division", students: 3 },
    { assignment: "Lab1", label: "int_division", students: 3 },
    { assignment: null, label: "aliasing", students: 1 },
    { assignment: "null", label: "aliasing", students: 1 },
  ],
  at_risk: [],
  models: [],
};

test("there is a row for every misconception, the most common first", () => {
  const all = rows(data);
  assert.equal(all.length, Object.keys(TITLES).length);
  assert.deepEqual(all.slice(0, 2).map((r) => r.label), ["int_division", "aliasing"]);
  assert.deepEqual(all[0].counts.map((c) => [c.n, c.of]), [[3, 4], [3, 4], [0, 2]]);
});

test("an assignment called null is not the whole course", () => {
  assert.deepEqual(rows(data)[1].counts.map((c) => c.n), [1, 0, 1]);
});

test("the colour steps include their upper limit", () => {
  const steps = [[0, 10], [1, 100], [1, 10], [11, 100], [1, 4], [1, 2], [51, 100], [4, 4], [0, 0]];
  assert.deepEqual(steps.map(([n, of]) => step(n, of)), [0, 1, 1, 2, 2, 3, 4, 4, 0]);
});

test("rounding never hides a student", () => {
  assert.deepEqual([percent(1, 500), percent(499, 500), percent(5, 5), percent(0, 5)], ["1%", "99%", "100%", "0%"]);
});
