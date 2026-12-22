// Turns what happens in the editor into the event stream of docs/ingest.md.
// No dependencies, so `npm test` can check it against the server's replay rule.

export type StreamEvent = { id: number; t: number; file: string } & (
  | { kind: "edit"; offset: number; insert: string; delete: string; pasted: boolean }
  | { kind: "key"; key: string }
  | { kind: "cursor"; offset: number }
  | { kind: "run_start" }
  | { kind: "run_end"; exit_code: number; error_type: string }
);

// The fields used of Monaco's IModelContentChange. Offsets count UTF-16 units.
export interface Change {
  rangeOffset: number;
  rangeLength: number;
  text: string;
}

type Body = StreamEvent extends infer E
  ? E extends StreamEvent
    ? Omit<E, "id" | "t" | "file">
    : never
  : never;

export const MAX_TEXT = 100_000; // code points in one insert or delete

/** Characters PostgreSQL or UTF-8 cannot hold become U+FFFD, which has the same length. */
export function storable(text: string): string {
  return text.toWellFormed().replaceAll("\0", "\uFFFD");
}

/** Number of Unicode characters (code points), which is how Python counts. */
export function countChars(text: string): number {
  let n = text.length;
  for (let i = 0; i < text.length - 1; i++) {
    if (text.codePointAt(i)! > 0xffff) {
      n--;
      i++;
    }
  }
  return n;
}

function chunks(text: string): string[] {
  if (text.length <= MAX_TEXT) return text ? [text] : [];
  const chars = Array.from(text);
  const out: string[] = [];
  for (let i = 0; i < chars.length; i += MAX_TEXT) out.push(chars.slice(i, i + MAX_TEXT).join(""));
  return out;
}

export class Recorder {
  readonly file: string;
  /** The file as the server will rebuild it. */
  text: string;
  nextId: number;
  private emit: (event: StreamEvent) => void;
  private now: () => number;

  constructor(
    emit: (event: StreamEvent) => void,
    { file = "main.py", text = "", nextId = 1, now = Date.now } = {},
  ) {
    this.emit = emit;
    this.file = file;
    this.text = text;
    this.nextId = nextId;
    this.now = now;
  }

  private add(body: Body, t = this.now()): number {
    const id = this.nextId++;
    this.emit({ id, t, file: this.file, ...body } as StreamEvent);
    return id;
  }

  /**
   * One Monaco content change. With several cursors it holds several changes whose offsets all
   * refer to the text before it, so they are applied from the end of the file backwards.
   */
  edits(changes: readonly Change[], pasted = false): void {
    const t = this.now();
    for (const c of [...changes].sort((a, b) => b.rangeOffset - a.rangeOffset)) {
      const before = this.text.slice(0, c.rangeOffset);
      const removed = this.text.slice(c.rangeOffset, c.rangeOffset + c.rangeLength);
      const added = storable(c.text);
      this.text = before + added + this.text.slice(c.rangeOffset + c.rangeLength);

      const start = countChars(before);
      const gone = chunks(removed);
      const come = chunks(added);
      // Normally one event; text over the server's limit is split.
      const [first = "", ...restGone] = gone;
      const [insert = "", ...restCome] = restGone.length ? ["", ...come] : come;
      if (!first && !insert) continue;
      const edit = (offset: number, del: string, ins: string) =>
        this.add({ kind: "edit", offset, insert: ins, delete: del, pasted }, t);
      edit(start, first, insert);
      for (const part of restGone) edit(start, part, "");
      let at = start + countChars(insert);
      for (const part of restCome) {
        edit(at, "", part);
        at += countChars(part);
      }
    }
  }

  key(key: string): void {
    if (key) this.add({ kind: "key", key: storable(key).slice(0, 32).toWellFormed() });
  }

  /** `offset` in UTF-16 units, as Monaco gives it. */
  cursor(offset: number): void {
    this.add({ kind: "cursor", offset: countChars(this.text.slice(0, offset)) });
  }

  runStart(): number {
    return this.add({ kind: "run_start" });
  }

  runEnd(exitCode: number, errorType: string): void {
    this.add({ kind: "run_end", exit_code: exitCode, error_type: errorType });
  }
}
