// One recording session: consent, connection, sending, running programs, ending.
// It lives outside React; components read `state` through `subscribe`.

import { io, type Socket } from "socket.io-client";
import { type Ack, FLUSH_MS, Outbox } from "./outbox.ts";
import { Recorder, type StreamEvent } from "./recorder.ts";

export const CONSENT_VERSION = "2026-12d"; // the server refuses any other
const SAVED = "codepulse.session";
const ACK_MS = 5000;

interface Credentials {
  session_id: string;
  token: string;
  participant: string;
  assignment: string;
}

interface Saved extends Credentials {
  text: string;
  nextId: number;
  pending: StreamEvent[];
}

export interface RunResult {
  id: number;
  ok: boolean;
  error?: string;
  status: "ok" | "error" | "timeout" | "output_limit" | "killed";
  exit_code: number;
  stdout: string;
  stderr: string;
  truncated: boolean;
  error_type: string;
  duration_ms: number;
}

/** Help from the server (docs/interventions.md). `text` marks code with backticks. */
export interface Hint {
  id: number;
  level: number;
  line: number; // when the hint was written
  resolved: boolean;
  title: string;
  text: string;
  diagram: string;
  code: { caption: string; code: string }[];
}

export interface State {
  link: "saved" | "saving" | "offline";
  running: boolean;
  result: RunResult | null;
  problem: string; // why a run did not happen
  hints: Hint[];
  stopped: string; // why recording stopped for good
}

async function post(path: string, body?: object, token?: string): Promise<Response> {
  return fetch(`/api/sessions${path}`, {
    method: "POST",
    headers: {
      ...(body && { "Content-Type": "application/json" }),
      ...(token && { Authorization: `Bearer ${token}` }),
    },
    body: body && JSON.stringify(body),
  });
}

export class Session {
  readonly who: Credentials;
  readonly recorder: Recorder;
  state: State = {
    link: "offline",
    running: false,
    result: null,
    problem: "",
    hints: [],
    stopped: "",
  };
  private outbox: Outbox;
  private socket: Socket;
  private timer: ReturnType<typeof setInterval>;
  private listeners = new Set<() => void>();
  private runId = 0;
  private dirty = true;
  private releaseLock: () => void;

  /** Record the consent and open a session. Throws an Error whose message can be shown. */
  static async start(participant: string, assignment: string): Promise<Session> {
    const consent = { accepted: true, version: CONSENT_VERSION };
    let r: Response;
    try {
      r = await post("", { participant, assignment, consent });
    } catch {
      throw new Error("The server cannot be reached. Check your connection and try again.");
    }
    if (r.status === 422) throw new Error("The server did not accept these codes.");
    if (!r.ok) throw new Error("The server is not ready. Try again in a moment.");
    const { session_id, token } = await r.json();
    const release = await lock(session_id);
    const saved = { session_id, token, participant, assignment, text: "", nextId: 1, pending: [] };
    return new Session(saved, release ?? (() => {}));
  }

  /** The session this tab had before a reload, if any. */
  static async restore(): Promise<Session | null> {
    const raw = sessionStorage.getItem(SAVED);
    if (!raw) return null;
    const saved = JSON.parse(raw) as Saved;
    const release = await lock(saved.session_id);
    if (!release) {
      // "Duplicate tab" copies the storage. Two editors must not write to one session.
      sessionStorage.removeItem(SAVED);
      return null;
    }
    return new Session(saved, release);
  }

  private constructor(saved: Saved, releaseLock: () => void) {
    const { text, nextId, pending, ...who } = saved;
    this.who = who;
    this.releaseLock = releaseLock;
    this.outbox = new Outbox(pending, (reason) => this.close(reason));
    this.recorder = new Recorder(
      (e) => {
        this.outbox.add(e);
        this.dirty = true;
      },
      { text, nextId },
    );
    this.socket = io({
      auth: { session_id: who.session_id, token: who.token },
      transports: ["websocket", "polling"],
    });
    this.socket.on("ready", ({ last_id }: { last_id: number }) => {
      this.outbox.connected(last_id, (events) =>
        this.socket.timeout(ACK_MS).emitWithAck("events", { events }) as Promise<Ack>,
      );
      this.refresh();
    });
    this.socket.on("disconnect", () => {
      this.outbox.disconnected();
      if (this.state.running) this.ranNot("The connection was lost during the run. Run it again.");
      this.refresh();
    });
    this.socket.on("connect_error", (e) => {
      if (this.socket.active) return; // a network problem; it retries by itself
      if (e.message === "unavailable") setTimeout(() => this.socket.connect(), 2000);
      else this.close(e.message);
    });
    this.socket.on("run_end", (r: RunResult) => this.ran(r));
    this.socket.on("hints", (hints: Hint[], received: () => void) => {
      this.set({ hints }); // always the whole list
      received();
    });
    this.timer = setInterval(() => this.tick(), FLUSH_MS);
    window.addEventListener("pagehide", this.save);
    this.save();
  }

  // ---------------------------------------------------------------- state

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };
  getState = (): State => this.state;

  private set(change: Partial<State>): void {
    this.state = { ...this.state, ...change };
    for (const l of this.listeners) l();
  }

  private refresh(): void {
    const link = !this.socket.connected
      ? "offline"
      : this.outbox.pending.length
        ? "saving"
        : "saved";
    if (link !== this.state.link) this.set({ link });
  }

  // ---------------------------------------------------------------- recording

  private tick(): void {
    // Save before sending, so that a reload never forgets an event the server has.
    if (this.dirty) this.save();
    void this.outbox.flush().then(() => this.refresh());
  }

  private save = (): void => {
    if (this.state.stopped) return;
    const saved: Saved = {
      ...this.who,
      text: this.recorder.text,
      nextId: this.recorder.nextId,
      pending: this.outbox.pending,
    };
    try {
      sessionStorage.setItem(SAVED, JSON.stringify(saved));
      this.dirty = false;
    } catch {
      // Storage is full or blocked. Recording goes on; only a reload would lose the text.
    }
  };

  /** Recording is over; `reason` is a server error code, "ended" or "withdrawn". */
  private close(reason: string): void {
    if (this.state.stopped) return;
    clearInterval(this.timer);
    window.removeEventListener("pagehide", this.save);
    sessionStorage.removeItem(SAVED);
    this.socket.disconnect();
    this.releaseLock();
    this.set({ stopped: reason, running: false });
  }

  // ---------------------------------------------------------------- running

  async run(stdin: string): Promise<void> {
    if (this.state.running || this.state.stopped) return;
    if (!this.socket.connected) {
      this.set({ problem: "You are offline. Your program can run when the connection is back." });
      return;
    }
    const { file, text } = this.recorder;
    const id = this.recorder.runStart();
    this.runId = id;
    this.set({ running: true, problem: "", result: null });
    let ack: { ok: boolean; error?: string };
    try {
      ack = await this.socket
        .timeout(ACK_MS)
        .emitWithAck("run", { id, entry: file, files: { [file]: text }, stdin });
    } catch {
      ack = { ok: false, error: "no_answer" };
    }
    if (ack.ok || this.runId !== id) return; // the result comes as `run_end`
    this.ranNot(
      ack.error === "already_running"
        ? "Your last program is still running. Try again in a few seconds."
        : ack.error === "invalid"
          ? "This program or its input is too large to run."
          : "The program could not be started. Try again.",
    );
  }

  private ran(r: RunResult): void {
    if (r.id !== this.runId) return;
    if (!r.ok) return this.ranNot("The program could not be run right now. Try again.");
    this.runId = 0;
    this.recorder.runEnd(r.exit_code, r.error_type);
    this.set({ running: false, result: r });
  }

  private ranNot(problem: string): void {
    this.runId = 0;
    this.set({ running: false, problem });
  }

  // ---------------------------------------------------------------- finishing

  /** Send what is left, then end the session. False if that did not work; it can be repeated. */
  async end(): Promise<boolean> {
    const deadline = Date.now() + ACK_MS;
    while (this.outbox.pending.length && !this.state.stopped) {
      if (Date.now() > deadline) return false;
      await new Promise((r) => setTimeout(r, FLUSH_MS));
    }
    return this.finish("end", "ended");
  }

  /** Withdraw consent: the server deletes everything recorded in this session. */
  withdraw(): Promise<boolean> {
    return this.finish("withdraw", "withdrawn");
  }

  private async finish(action: "end" | "withdraw", reason: string): Promise<boolean> {
    if (this.state.stopped) return true;
    try {
      const r = await post(`/${this.who.session_id}/${action}`, undefined, this.who.token);
      if (!r.ok) return false;
    } catch {
      return false;
    }
    this.close(reason);
    return true;
  }
}

/** Hold the session for this tab. Null if another tab has it. */
async function lock(name: string): Promise<(() => void) | null> {
  if (!navigator.locks) return () => {}; // only on pages without HTTPS
  return new Promise((resolve) => {
    // After a reload the old page may need a moment to let go.
    navigator.locks
      .request(name, { signal: AbortSignal.timeout(1000) }, () => {
        return new Promise<void>((release) => resolve(release));
      })
      .catch(() => resolve(null));
  });
}
