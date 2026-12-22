import assert from "node:assert/strict";
import { test } from "node:test";
import { type Ack, Outbox } from "../src/outbox.ts";
import type { StreamEvent } from "../src/recorder.ts";

const key = (id: number): StreamEvent => ({ id, t: id, file: "main.py", kind: "key", key: "a" });

/** Stores like backend/app/ingest.py. */
class FakeServer {
  ids: number[] = [];
  get last() {
    return this.ids.length;
  }
  store = async (events: StreamEvent[]): Promise<Ack> => {
    if (events[0].id > this.last + 1) return { ok: false, error: "gap", expected: this.last + 1 };
    const fresh = events.filter((e) => e.id > this.last);
    this.ids.push(...fresh.map((e) => e.id));
    return { ok: true, stored: fresh.length, last_id: this.last };
  };
}

test("events wait for the connection, then go in batches of at most 500", async () => {
  const box = new Outbox();
  const server = new FakeServer();
  for (let i = 1; i <= 1200; i++) box.add(key(i));
  await box.flush();
  assert.equal(server.last, 0);
  const sizes: number[] = [];
  box.connected(0, (e) => (sizes.push(e.length), server.store(e)));
  for (let i = 0; i < 3; i++) await box.flush();
  assert.deepEqual(sizes, [500, 500, 200]);
  assert.equal(box.pending.length, 0);
});

test("an unreliable network loses and doubles nothing", async () => {
  let seed = 3;
  const random = (n: number) => (seed = (seed * 48271) % 2147483647) % n;
  const box = new Outbox();
  const server = new FakeServer();
  const send = async (e: StreamEvent[]) => {
    const fate = random(4);
    if (fate === 0) throw new Error("request lost");
    const ack = await server.store(e);
    if (fate === 1) throw new Error("answer lost");
    if (fate === 2 && random(5) === 0) return { ok: false, error: "server_error" } as Ack;
    return ack;
  };
  let now = 0;
  for (let id = 1; id <= 1000; id++) {
    box.add(key(id));
    if (random(20) === 0) box.disconnected();
    if (random(5) === 0) box.connected(server.last, send);
    await box.flush((now += 400));
  }
  box.connected(server.last, server.store);
  for (let i = 0; i < 5; i++) await box.flush((now += 2000));
  assert.deepEqual(server.ids, Array.from({ length: 1000 }, (_, i) => i + 1));
  assert.equal(box.stopped, "");
});

test("only one batch is on its way at a time", async () => {
  const box = new Outbox([key(1)]);
  let calls = 0;
  let answer = (_: Ack) => {};
  box.connected(0, () => (calls++, new Promise<Ack>((r) => (answer = r))));
  const first = box.flush();
  box.add(key(2));
  await box.flush();
  assert.equal(calls, 1);
  answer({ ok: true, stored: 1, last_id: 1 });
  await first;
  assert.deepEqual(box.pending.map((e) => e.id), [2]);
});

test("a closed session and lost events stop the recording once", async () => {
  const reasons: string[] = [];
  const box = new Outbox([key(1)], (r) => reasons.push(r));
  box.connected(0, async () => ({ ok: false, error: "consent_withdrawn" }));
  await box.flush();
  box.add(key(2));
  assert.deepEqual([reasons, box.pending], [["consent_withdrawn"], []]);

  const other = new Outbox([key(5)], (r) => reasons.push(r));
  other.connected(2, new FakeServer().store);
  assert.equal(other.stopped, "lost_events");
});
