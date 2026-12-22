"""Measure ingest latency: many students sending a batch every 100 ms (#20).

    python scripts/bench_ingest.py --clients 50 --seconds 15

Needs a running API (``docker compose up``). Reports the time from sending a batch to its
acknowledgement, i.e. until PostgreSQL has committed it. Its sessions are withdrawn at the end,
so their events are deleted.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
import urllib.request

import socketio


def _post(url: str, body: dict | None = None, token: str = "") -> dict:
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {token}"}
    req = urllib.request.Request(url, json.dumps(body or {}).encode(), headers, method="POST")
    with urllib.request.urlopen(req) as r:
        return json.load(r)


async def student(base: str, n: int, seconds: float, per_batch: int, begin: float) -> list[float]:
    new = {
        "participant": f"bench-{n}",
        "assignment": "bench",
        "consent": {"accepted": True, "version": "2026-12b"},
    }
    s = await asyncio.to_thread(_post, f"{base}/api/sessions", new)
    sio = socketio.AsyncClient()
    await sio.connect(
        base, auth={k: s[k] for k in ("session_id", "token")}, transports=["websocket"]
    )
    took, event_id = [], 0
    due = begin + 0.1 * (n % 10) / 10  # spread the clients over the 100 ms
    try:
        while due < begin + seconds:
            await asyncio.sleep(max(0, due - time.perf_counter()))
            events = []
            for _ in range(per_batch):
                event_id += 1
                events.append({"id": event_id, "t": int(time.time() * 1000), "file": "main.py",
                               "kind": "edit", "offset": event_id - 1, "insert": "x"})  # fmt: skip
            sent = time.perf_counter()
            ack = await sio.call("events", {"events": events})
            if not ack["ok"]:
                raise RuntimeError(ack)
            took.append((time.perf_counter() - sent) * 1000)
            due += 0.1
    finally:
        await sio.disconnect()
        url = f"{base}/api/sessions/{s['session_id']}/withdraw"
        await asyncio.to_thread(_post, url, None, s["token"])
    return took


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--clients", type=int, default=50)
    ap.add_argument("--seconds", type=float, default=15)
    ap.add_argument("--events", type=int, default=2, help="events per batch")
    a = ap.parse_args()
    begin = time.perf_counter() + 3  # let everyone connect first
    runs = await asyncio.gather(
        *(student(a.url, n, a.seconds, a.events, begin) for n in range(a.clients))
    )
    took = sorted(x for r in runs for x in r)
    q = statistics.quantiles(took, n=100)
    print(f"{a.clients} clients, {len(took)} batches ({len(took) / a.seconds:.0f}/s of "
          f"{a.clients * 10}/s offered)")  # fmt: skip
    print(f"ack latency ms: p50 {q[49]:.1f}  p95 {q[94]:.1f}  p99 {q[98]:.1f}  max {took[-1]:.1f}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
