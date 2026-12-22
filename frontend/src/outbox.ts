// Keeps events until the server has stored them, and sends them in order (docs/ingest.md).

import type { StreamEvent } from "./recorder.ts";

export type Ack =
  | { ok: true; stored: number; last_id: number }
  | { ok: false; error: string; expected?: number };

export type Send = (events: StreamEvent[]) => Promise<Ack>; // rejects when no answer came

export const FLUSH_MS = 100;
const MAX_BATCH = 500; // events; the server's limit
const MAX_CHARS = 200_000; // keeps a batch under the server's 1 MB per message
const RETRY_MS = 1000;

function size(e: StreamEvent): number {
  return e.kind === "edit" ? e.insert.length + e.delete.length : 0;
}

export class Outbox {
  pending: StreamEvent[];
  /** Set when recording had to stop: the server's error code, or "lost_events". */
  stopped = "";
  private send: Send | null = null;
  private busy = false;
  private retryAt = 0;
  private onStop: (reason: string) => void;

  constructor(pending: StreamEvent[] = [], onStop: (reason: string) => void = () => {}) {
    this.pending = pending;
    this.onStop = onStop;
  }

  add(event: StreamEvent): void {
    if (!this.stopped) this.pending.push(event);
  }

  /** The server is ready and has stored everything up to `lastId`. */
  connected(lastId: number, send: Send): void {
    this.stored(lastId);
    this.send = send;
    this.retryAt = 0;
  }

  disconnected(): void {
    this.send = null;
  }

  private stored(lastId: number): void {
    this.pending = this.pending.filter((e) => e.id > lastId);
    // Events the server never got and this page no longer has: later ones cannot be stored.
    if (this.pending.length && this.pending[0].id !== lastId + 1) this.stop("lost_events");
  }

  private stop(reason: string): void {
    if (this.stopped) return;
    this.stopped = reason;
    this.pending = [];
    this.onStop(reason);
  }

  private batch(): StreamEvent[] {
    let n = 0;
    let chars = 0;
    while (n < Math.min(this.pending.length, MAX_BATCH)) {
      chars += size(this.pending[n]);
      if (n > 0 && chars > MAX_CHARS) break;
      n++;
    }
    return this.pending.slice(0, n);
  }

  /** Call every FLUSH_MS. One batch at a time, so a resend can never overtake its first try. */
  async flush(now = Date.now()): Promise<void> {
    const send = this.send;
    if (!send || this.busy || this.stopped || !this.pending.length || now < this.retryAt) return;
    this.busy = true;
    try {
      const ack = await send(this.batch());
      if (ack.ok) this.stored(ack.last_id);
      else if (ack.error === "gap") this.stored((ack.expected ?? 1) - 1);
      else if (ack.error === "server_error") this.retryAt = now + RETRY_MS;
      else this.stop(ack.error);
    } catch {
      this.retryAt = now + RETRY_MS; // no answer: resend; the server skips what it already has
    } finally {
      this.busy = false;
    }
  }
}
