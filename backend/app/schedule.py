"""The queue between the API and the analysis workers, in Redis (#23).

One sorted set holds each session that needs a look, by the time it is due (ms). A session is in it
at most once, so a busy student makes one job every 10 s and not one per batch.
"""

from __future__ import annotations

import os
import time
import uuid
from datetime import datetime

from redis.asyncio import Redis

DUE = "codepulse:due"
QUESTION = "codepulse:question:"
OF_SESSION = "codepulse:questions-of:"
CACHE_S = 3600
EVERY_MS = 10_000
LEASE_MS = 60_000  # a job whose worker died is taken over after this

# How fast the clock of the analysis goes: 10 when recorded sessions are streamed ten times as fast
# (docs/replay_harness.md). Always 1 for students.
SPEED = float(os.getenv("CLOCK_SPEED") or 1)
if not 1 <= SPEED <= 100:
    raise ValueError("CLOCK_SPEED must be from 1 to 100")

# Take the most overdue session and keep it, due again when the lease ends.
_CLAIM = """
local due = redis.call('ZRANGEBYSCORE', KEYS[1], '-inf', ARGV[1], 'LIMIT', 0, 1)
if not due[1] then return false end
redis.call('ZADD', KEYS[1], ARGV[2], due[1])
return due[1]
"""
# Finish a job, unless new activity has made the session due again meanwhile.
_DONE = """
if redis.call('ZSCORE', KEYS[1], ARGV[1]) ~= ARGV[2] then return 0 end
if ARGV[3] == '' then return redis.call('ZREM', KEYS[1], ARGV[1]) end
return redis.call('ZADD', KEYS[1], ARGV[3], ARGV[1])
"""


def clock_ms(at: datetime) -> int:
    return int(at.timestamp() * 1000 * SPEED)


def now_ms() -> int:
    return int(time.time() * 1000 * SPEED)


class Schedule:
    def __init__(self, url: str):
        # Short timeouts: an unreachable Redis must not hold up a student's keystrokes.
        self.redis = Redis.from_url(
            url, decode_responses=True, socket_timeout=1, socket_connect_timeout=0.5
        )

    async def active(self, session_id: uuid.UUID) -> None:
        """The student did something: look at the session within 10 s."""
        await self.redis.zadd(DUE, {str(session_id): now_ms() + EVERY_MS}, lt=True)

    async def claim(self) -> tuple[uuid.UUID, int] | None:
        """A session that is due, and the lease to give back to ``done``."""
        now = now_ms()
        lease = now + int(LEASE_MS * SPEED)  # a worker is not faster than usual
        found = await self.redis.eval(_CLAIM, 1, DUE, now, lease)
        return (uuid.UUID(found), lease) if found else None

    async def done(self, session_id: uuid.UUID, lease: int, next_ms: int | None) -> None:
        due = "" if next_ms is None else next_ms
        await self.redis.eval(_DONE, 1, DUE, str(session_id), lease, due)

    async def cached(self, key: str) -> str | None:
        """A question the model wrote for the same code before (#24)."""
        return await self.redis.get(f"{QUESTION}{key}")

    async def cache(self, session_id: uuid.UUID, key: str, question: str) -> None:
        """Keep a question. It can quote the student's code, so it is kept for one hour at most, and
        ``forget`` finds it by session."""
        async with self.redis.pipeline() as p:
            p.set(f"{QUESTION}{key}", question, ex=CACHE_S)
            p.sadd(f"{OF_SESSION}{session_id}", f"{QUESTION}{key}")
            p.expire(f"{OF_SESSION}{session_id}", CACHE_S)
            await p.execute()

    async def forget(self, session_id: uuid.UUID) -> None:
        """Delete what is kept from a session whose student withdrew."""
        mine = f"{OF_SESSION}{session_id}"
        await self.redis.delete(mine, *await self.redis.smembers(mine))
        await self.redis.zrem(DUE, str(session_id))

    async def close(self) -> None:
        await self.redis.aclose()
