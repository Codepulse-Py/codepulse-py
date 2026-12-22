import assert from "node:assert/strict";
import { test } from "node:test";
import { type Change, countChars, MAX_TEXT, Recorder, type StreamEvent } from "../src/recorder.ts";

/** replay/engine.py: delete at the offset, then insert there; offsets count characters. */
function replay(events: StreamEvent[]): string {
  let text: string[] = [];
  for (const e of events) {
    if (e.kind !== "edit") continue;
    const del = Array.from(e.delete);
    assert.deepEqual(text.slice(e.offset, e.offset + del.length), del, "delete must match");
    text = [...text.slice(0, e.offset), ...Array.from(e.insert), ...text.slice(e.offset + del.length)];
  }
  return text.join("");
}

function recorder() {
  const events: StreamEvent[] = [];
  return { events, rec: new Recorder((e) => events.push(e), { now: () => 1000 }) };
}

test("typing, replacing and deleting", () => {
  const { events, rec } = recorder();
  rec.edits([{ rangeOffset: 0, rangeLength: 0, text: "abc" }]);
  rec.edits([{ rangeOffset: 1, rangeLength: 1, text: "XY" }]);
  rec.edits([{ rangeOffset: 0, rangeLength: 1, text: "" }]);
  assert.equal(replay(events), "XYc");
  assert.deepEqual(events[1], {
    id: 2, t: 1000, file: "main.py", kind: "edit", offset: 1, insert: "XY", delete: "b", pasted: false,
  });
});

test("offsets after an emoji count characters, not UTF-16 units", () => {
  const { events, rec } = recorder();
  rec.edits([{ rangeOffset: 0, rangeLength: 0, text: "😀" }]);
  rec.edits([{ rangeOffset: 2, rangeLength: 0, text: "a" }]);
  rec.cursor(3);
  assert.equal((events[1] as { offset: number }).offset, 1);
  assert.equal((events[2] as { offset: number }).offset, 2);
});

test("several cursors in one change", () => {
  const { events, rec } = recorder();
  rec.edits([{ rangeOffset: 0, rangeLength: 0, text: "a\na\na" }]);
  rec.edits([0, 2, 4].map((rangeOffset) => ({ rangeOffset, rangeLength: 1, text: "bb" })));
  assert.equal(replay(events), "bb\nbb\nbb");
});

test("text the server cannot store is replaced without moving anything", () => {
  const { events, rec } = recorder();
  rec.edits([{ rangeOffset: 0, rangeLength: 0, text: "a\0b\ud800c" }]);
  rec.edits([{ rangeOffset: 4, rangeLength: 1, text: "d" }]);
  assert.equal(replay(events), "a\uFFFDb\uFFFDd");
});

test("edits over the server's limit are split", () => {
  const { events, rec } = recorder();
  const big = "😀".repeat(MAX_TEXT) + "y".repeat(10);
  rec.edits([{ rangeOffset: 0, rangeLength: 0, text: big }]);
  rec.edits([{ rangeOffset: 0, rangeLength: big.length, text: "z" }]);
  assert.equal(replay(events), "z");
  for (const e of events) {
    assert.ok(e.kind === "edit" && countChars(e.insert) <= MAX_TEXT && countChars(e.delete) <= MAX_TEXT);
    assert.ok(e.insert || e.delete);
  }
  assert.deepEqual(events.map((e) => e.id), events.map((_, i) => i + 1));
});

test("2,000 random edits rebuild the editor's text", () => {
  let seed = 7;
  const random = (n: number) => (seed = (seed * 48271) % 2147483647) % n;
  const { events, rec } = recorder();
  const words = ["x", "\n", "    ", "print(1)", "é", "😀", "👩‍💻", ""];
  let editor = "";
  for (let i = 0; i < 2000; i++) {
    // Up to three separate ranges, on character boundaries, as Monaco makes them.
    const at = [0];
    for (const ch of editor) at.push(at[at.length - 1] + ch.length);
    const cuts = Array.from({ length: 2 * (1 + random(3)) }, () => at[random(at.length)]);
    cuts.sort((a, b) => a - b);
    const changes: Change[] = [];
    for (let k = 0; k < cuts.length; k += 2) {
      if (k && cuts[k] <= cuts[k - 1]) continue;
      const end = random(3) ? cuts[k] : Math.min(cuts[k + 1], at[Math.min(at.indexOf(cuts[k]) + 6, at.length - 1)]);
      changes.push({ rangeOffset: cuts[k], rangeLength: end - cuts[k], text: words[random(words.length)] });
    }
    rec.edits(changes);
    for (const c of [...changes].reverse())
      editor = editor.slice(0, c.rangeOffset) + c.text + editor.slice(c.rangeOffset + c.rangeLength);
  }
  assert.ok(editor.length > 500);
  assert.equal(rec.text, editor);
  assert.equal(replay(events), editor);
});
