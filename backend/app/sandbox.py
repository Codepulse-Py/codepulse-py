"""Client for the code sandbox (#22): one JSON line each way over its Unix socket."""

from __future__ import annotations

import asyncio
import json
import os

from backend.app.schemas import RunIn

WAIT_S = 60  # the run itself, plus waiting for a free slot when many students run at once
MAX_REPLY = 4 * 1024 * 1024


class SandboxError(Exception):
    """The sandbox could not run the program. Not a problem in the student's code."""


async def run(request: RunIn) -> dict:
    path = os.getenv("SANDBOX_SOCKET")
    if not path:
        raise SandboxError("no sandbox configured")
    try:
        async with asyncio.timeout(WAIT_S):
            reader, writer = await asyncio.open_unix_connection(path, limit=MAX_REPLY)
            try:
                writer.write(request.model_dump_json(exclude={"id"}).encode() + b"\n")
                await writer.drain()
                return json.loads(await reader.readline())
            finally:
                writer.close()
    except (OSError, ValueError) as e:  # TimeoutError is an OSError
        raise SandboxError(type(e).__name__) from e
