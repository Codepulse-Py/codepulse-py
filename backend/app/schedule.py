"""The queue between the API and the analysis workers, in Redis (#23).

One sorted set holds each session that needs a look, by the time it is due (ms). A session is in it
at most once, so a busy student makes one job every 10 s and not one per batch.
"""

from __future__ import annotations

import time
import uuid

from redis.asyncio import Redis

DUE = "codepulse:due"
FLAGS = "codepulse:flags"  # stream of flags for the intervention engine (#24)
EVERY_MS = 10_000
LEASE_MS = 60_000  # a job whose worker died is taken over after this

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


def now_ms() -> int:
    return time.time_ns() // 1_000_000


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
        lease = now + LEASE_MS
        found = await self.redis.eval(_CLAIM, 1, DUE, now, lease)
        return (uuid.UUID(found), lease) if found else None

    async def done(self, session_id: uuid.UUID, lease: int, next_ms: int | None) -> None:
        due = "" if next_ms is None else next_ms
        await self.redis.eval(_DONE, 1, DUE, str(session_id), lease, due)

    async def publish(self, detection_id: int, session_id: uuid.UUID) -> None:
        """Announce a flag. Only its ids: the rest is in the database, where a student who
        withdraws has it deleted."""
        flag = {"detection_id": detection_id, "session_id": str(session_id)}
        await self.redis.xadd(FLAGS, flag, maxlen=10_000, approximate=True)

    async def close(self) -> None:
        await self.redis.aclose()
