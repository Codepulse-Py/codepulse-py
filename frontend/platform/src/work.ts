// One stretch of work on one program: running, recording, looking for misconceptions, hints.
//
// recorded: the student agreed. Events, detections and hints are stored, and the model that the
//           administrator chose decides about the patterns.
// private:  nothing about how the student works leaves this page. The rule checks decide, and hints
//           are gone when the page closes.

import { type Ack, Outbox } from "../../src/outbox.ts";
import { Recorder, type StreamEvent } from "../../src/recorder.ts";
import type { Hint, RunResult } from "../../src/session.ts";
import { ApiError, call, classify, good, supabase } from "./api.ts";
import { Analyst, type Candidate, type Detection, type Given, Runner } from "./python.ts";

const LOOK_MS = 10_000; // one window stride (docs/pipeline.md)
const SEND_MS = 3_000;
const SAVE_MS = 2_000;

export interface WorkState {
  recorded: boolean;
  saved: "saved" | "saving" | "offline" | "none";
  running: boolean;
  result: RunResult | null;
  problem: string;
  hints: (Hint & { label: string; helpful?: boolean | null })[];
  analysis: "starting" | "on" | "off";
}

interface StoredHint {
  id: number;
  session_id: string;
  label: string;
  level: number;
  at_ms: number;
  line: number;
  content: Omit<Hint, "id" | "level" | "line" | "resolved">;
  resolved_at: string | null;
  helpful: boolean | null;
}

export class Work {
  readonly recorder: Recorder;
  readonly assignment: string | null; // null: only trying the editor
  state: WorkState;
  private runner = new Runner();
  private analyst = new Analyst();
  private outbox: Outbox | null = null;
  private session = "";
  private unread: StreamEvent[] = []; // by the analysis
  private detections: Detection[] = [];
  private given: (Given & { session: string })[] = []; // open hints, for the private mode
  private looking = false;
  private active = false; // something happened since the last look
  private nextLook: number | null = null;
  private savedText: string;
  private savingDraft = false;
  private runs = 0;
  private timers: ReturnType<typeof setInterval>[] = [];
  private listeners = new Set<() => void>();
  private closed = false;

  /** `session`: the recording's id, or null to work privately. */
  constructor(assignment: string | null, session: string | null, text: string, hints: StoredHint[]) {
    this.assignment = assignment;
    this.session = session ?? "";
    this.savedText = text;
    this.state = {
      recorded: session !== null,
      saved: assignment ? "saved" : "none",
      running: false,
      result: null,
      problem: "",
      hints: hints.map(shown),
      analysis: "starting",
    };
    if (session) {
      this.outbox = new Outbox([], () => this.stopRecording());
      this.outbox.connected(0, (events) => this.send(events));
    }
    this.recorder = new Recorder((e) => {
      this.unread.push(e);
      this.outbox?.add(e);
      this.active = true;
    });
    // The recording begins with an empty file, so what is already there is its first change.
    if (text) this.recorder.edits([{ rangeOffset: 0, rangeLength: 0, text }], true);
  }

  static async open(assignment: string, text: string, record: boolean): Promise<Work> {
    const session = record ? await call<string>("start_session", { p_assignment: assignment }) : null;
    const hints = record
      ? good(
          await supabase
            .from("hints")
            .select("*, sessions!inner(assignment_id, student_id)")
            .eq("sessions.assignment_id", assignment)
            .eq("sessions.student_id", (await supabase.auth.getSession()).data.session!.user.id)
            .order("id"),
        )
      : [];
    return new Work(assignment, session, text, hints as StoredHint[]);
  }

  /** Called when the page shows the editor. */
  start(): void {
    this.closed = false;
    void this.runner.prepare().catch(() => {});
    this.timers = [
      setInterval(() => void this.look(), LOOK_MS),
      setInterval(() => void this.outbox?.flush(), SEND_MS),
      setInterval(() => void this.save(), SAVE_MS),
    ];
    document.addEventListener("visibilitychange", this.leaving);
  }

  async close(): Promise<void> {
    this.closed = true;
    this.timers.forEach(clearInterval);
    document.removeEventListener("visibilitychange", this.leaving);
    this.runner.close();
    this.analyst.close();
    await Promise.allSettled([this.save(), this.outbox?.flush()]);
    if (this.outbox && !this.outbox.pending.length)
      await call("end_session", { p_session: this.session }).catch(() => {});
  }

  private leaving = () => {
    if (document.visibilityState === "hidden") {
      void this.save();
      void this.outbox?.flush();
    }
  };

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };
  getState = (): WorkState => this.state;
  private set(change: Partial<WorkState>): void {
    this.state = { ...this.state, ...change };
    for (const l of this.listeners) l();
  }

  // ---------------------------------------------------------------- saving

  /** The student's own copy of the code. This has nothing to do with the recording. */
  async save(): Promise<void> {
    const text = this.recorder.text;
    if (!this.assignment || text === this.savedText || this.savingDraft) return;
    this.savingDraft = true;
    if (this.state.saved !== "offline") this.set({ saved: "saving" });
    const { error } = await supabase
      .from("drafts")
      .upsert({ assignment_id: this.assignment, code: text, updated_at: new Date().toISOString() });
    this.savingDraft = false;
    if (!error) this.savedText = text;
    this.set({ saved: error ? "offline" : this.recorder.text === text ? "saved" : "saving" });
  }

  private async send(events: StreamEvent[]): Promise<Ack> {
    try {
      return await call<Ack>("store_events", {
        p_session: this.session,
        p_first: events[0].id,
        p_file: events[0].file,
        p_events: events.map(({ id: _id, file: _file, ...rest }) => rest),
      });
    } catch (e) {
      const code = (e as ApiError).code;
      // "unauthorized": consent was withdrawn, perhaps in another tab, and the session is deleted.
      if (["unauthorized", "session_ended", "invalid"].includes(code)) return { ok: false, error: code };
      throw e; // sent again
    }
  }

  private stopRecording(): void {
    this.outbox = null;
    this.set({ recorded: false });
  }

  // ---------------------------------------------------------------- running

  async run(stdin: string): Promise<void> {
    if (this.state.running) return;
    const source = this.recorder.text;
    const id = this.recorder.runStart();
    this.runs = id;
    this.set({ running: true, problem: "", result: null });
    try {
      const outcome = await this.runner.run(source, stdin);
      if (this.runs !== id || this.closed) return;
      this.recorder.runEnd(outcome.exit_code, outcome.error_type);
      this.set({ running: false, result: { id, ok: true, ...outcome } });
    } catch (e) {
      this.set({ running: false, problem: (e as Error).message });
    }
  }

  // ---------------------------------------------------------------- looking for misconceptions

  private async look(): Promise<void> {
    const waiting = this.detections.some((d) => d.status === "waiting");
    const due = this.nextLook !== null && Date.now() >= this.nextLook;
    if (this.looking || !(this.active || waiting || due || this.state.analysis === "starting")) return;
    this.looking = true;
    this.active = false;
    try {
      const events = this.unread;
      this.unread = [];
      await this.analyst.feed(events);
      if (this.state.analysis === "starting") this.set({ analysis: "on" });
      const now = Date.now();
      const { ready, next_ms } = await this.analyst.look(now, this.detections);
      this.nextLook = next_ms;
      if (this.closed) return;
      if (!this.state.recorded) this.detections.push(...ready.map(ruled));
      else if (ready.length || waiting) this.detections = await classify(this.session, ready);
      await this.help(now);
    } catch (e) {
      if (!(e instanceof ApiError)) {
        // The detectors failed or could not be loaded. The student can go on without hints.
        console.error("the analysis stopped", e);
        this.timers.slice(0, 1).forEach(clearInterval);
        this.set({ analysis: "off" });
      } else this.active = true; // no connection: look again
    } finally {
      this.looking = false;
    }
  }

  private async help(now: number): Promise<void> {
    const recorded = this.state.recorded;
    const open = recorded
      ? await call<{ session_id: string; label: string; level: number; at_ms: number }[]>("open_hints")
      : this.given.map((g) => ({ ...g, session_id: g.session, at_ms: g.at_ms! }));
    const given = open.map((h) => ({
      label: h.label,
      level: h.level,
      at_ms: h.session_id === this.session ? h.at_ms : null,
    }));
    const { resolved, hint } = await this.analyst.help(now, this.detections, given);
    if (resolved.length) {
      if (recorded) await call("resolve_hints", { p_labels: resolved });
      this.given = this.given.filter((g) => !resolved.includes(g.label));
      this.set({
        hints: this.state.hints.map((h) => (resolved.includes(h.label) ? { ...h, resolved: true } : h)),
      });
    }
    if (!hint || this.closed) return;
    let id: number | null = Date.now();
    if (recorded) {
      id = await call<number | null>("give_hint", {
        p_session: this.session,
        p_detection: hint.detection,
        p_at_ms: hint.at_ms,
        p_line: hint.line,
        p_content: hint.content,
        p_by_model: hint.by_model,
      });
      if (id === null) return;
    } else {
      this.given.push({ label: hint.label, level: hint.level, at_ms: hint.at_ms, session: this.session });
    }
    const { label, level, line, content } = hint;
    this.set({ hints: [...this.state.hints, { id, label, level, line, resolved: false, ...content }] });
  }

  rate(id: number, helpful: boolean): void {
    this.set({ hints: this.state.hints.map((h) => (h.id === id ? { ...h, helpful } : h)) });
    if (this.state.recorded)
      void call("rate_hint", { p_hint: id, p_helpful: helpful }).catch(() => {});
  }
}

const shown = (h: StoredHint) => ({
  id: h.id,
  label: h.label,
  level: h.level,
  line: h.line,
  resolved: h.resolved_at !== null,
  helpful: h.helpful,
  ...h.content,
});

let ids = 0;
/** The answer of the rule checks: the detector is right. For indentation there is a better rule. */
function ruled({ probs, prompt: _prompt, ...c }: Candidate): Detection {
  const yes = !probs || probs[c.detector] > (probs.NONE ?? 0);
  return {
    ...c,
    id: ++ids,
    status: "answered",
    label: yes ? c.detector : "NONE",
    flagged: yes,
    question: null,
    model: "rules",
  };
}
