// The page's side of the two Python workers.

import type { RunResult } from "../../src/session.ts";
import type { StreamEvent } from "../../src/recorder.ts";
import type { FromRunner } from "./runner.worker.ts";

const indexURL = () => new URL("pyodide/", document.baseURI).href;
const RUN_MS = 10_000;
const LOAD_MS = 60_000;
const MAX_OUTPUT = 100_000; // characters

export type Outcome = Omit<RunResult, "id" | "ok">;

/** Runs programs. The next interpreter is started early, so that a run begins at once. */
export class Runner {
  private next: Promise<Worker> | null = null;
  private stop: (() => void) | null = null;

  prepare(): Promise<Worker> {
    this.next ??= new Promise<Worker>((resolve, reject) => {
      const w = new Worker(new URL("./runner.worker.ts", import.meta.url), { type: "module" });
      const fail = () => {
        this.next = null;
        w.terminate();
        reject(new Error("Python could not be started."));
      };
      const timer = setTimeout(fail, LOAD_MS);
      w.onerror = fail;
      w.onmessage = () => {
        clearTimeout(timer);
        resolve(w);
      };
      w.postMessage({ indexURL: indexURL() });
    });
    return this.next;
  }

  async run(source: string, stdin: string): Promise<Outcome> {
    const w = await this.prepare();
    this.next = null; // every run gets a fresh interpreter, as with `python main.py`
    const began = performance.now();
    const out = { stdout: "", stderr: "" };
    const end = await new Promise<Pick<Outcome, "status" | "exit_code" | "error_type">>((resolve) => {
      const stopped = (status: Outcome["status"]) =>
        resolve({ status, exit_code: -1, error_type: "" });
      const timer = setTimeout(() => stopped("timeout"), RUN_MS);
      this.stop = () => stopped("killed");
      w.onerror = () => stopped("killed"); // out of memory, for example
      w.onmessage = ({ data }: MessageEvent<FromRunner>) => {
        if (data.type === "out") {
          out[data.stream] += data.text;
          if (out.stdout.length + out.stderr.length > MAX_OUTPUT) stopped("output_limit");
        } else if (data.type === "end") {
          clearTimeout(timer);
          resolve({
            status: data.code === 0 ? "ok" : "error",
            exit_code: data.code,
            error_type: data.error,
          });
        }
      };
      w.postMessage({ source, stdin });
    });
    w.terminate();
    this.stop = null;
    void this.prepare().catch(() => {}); // tried again at the next run
    const cut = (s: string) => s.slice(0, MAX_OUTPUT);
    return {
      ...end,
      stdout: cut(out.stdout),
      stderr: cut(out.stderr),
      truncated: end.status === "output_limit",
      duration_ms: Math.round(performance.now() - began),
    };
  }

  close(): void {
    this.stop?.();
    this.next?.then((w) => w.terminate(), () => {});
    this.next = null;
  }
}

export interface Candidate {
  start_ms: number;
  file: string;
  detector: string;
  rule: string;
  line: number;
  present: boolean;
  probs: Record<string, number> | null;
  prompt: unknown;
}

export interface Detection extends Omit<Candidate, "probs" | "prompt"> {
  id: number;
  status: "waiting" | "answered";
  label: string | null;
  flagged: boolean;
  question: string | null;
  model: string | null;
}

export interface Given {
  label: string;
  level: number;
  at_ms: number | null;
}

export interface NewHint {
  detection: number;
  label: string;
  level: number;
  at_ms: number;
  line: number;
  content: { title: string; text: string; diagram: string; code: { caption: string; code: string }[] };
  by_model: boolean;
}

/** The detectors and the hint ladder for one session. */
export class Analyst {
  private worker = new Worker(new URL("./analysis.worker.ts", import.meta.url), { type: "module" });
  private waiting = new Map<number, { resolve: (v: string) => void; reject: (e: Error) => void }>();
  private last = 0;
  private ready: Promise<void>;

  constructor() {
    this.ready = new Promise((resolve, reject) => {
      this.worker.onerror = () => {
        const e = new Error("the analysis stopped");
        reject(e);
        for (const w of this.waiting.values()) w.reject(e);
      };
      this.worker.onmessage = ({ data }) => {
        if (data.id === 0) return resolve();
        const w = this.waiting.get(data.id);
        this.waiting.delete(data.id);
        if ("error" in data) w?.reject(new Error(data.error));
        else w?.resolve(data.value);
      };
    });
    this.ready.catch(() => {}); // reported by the first call
    this.worker.postMessage({ indexURL: indexURL() });
  }

  private async call(method: string, ...args: (string | number)[]): Promise<string> {
    await this.ready;
    return new Promise((resolve, reject) => {
      const id = ++this.last;
      this.waiting.set(id, { resolve, reject });
      this.worker.postMessage({ id, method, args });
    });
  }

  async feed(events: StreamEvent[]): Promise<void> {
    if (events.length) await this.call("feed", JSON.stringify(events));
  }

  async look(now: number, d: Detection[]): Promise<{ ready: Candidate[]; next_ms: number | null }> {
    return JSON.parse(await this.call("look", now, JSON.stringify(d)));
  }

  async help(
    now: number,
    d: Detection[],
    given: Given[],
  ): Promise<{ resolved: string[]; hint: NewHint | null }> {
    return JSON.parse(await this.call("help", now, JSON.stringify(d), JSON.stringify(given)));
  }

  close(): void {
    this.worker.terminate();
  }
}
