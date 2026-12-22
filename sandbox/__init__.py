"""Isolated runner for student programs (#22); see docs/sandbox.md."""

import os

SOCKET = os.getenv("SANDBOX_SOCKET", "/run/sandbox/sandbox.sock")
SLOTS = 8  # programs at the same time; docker-compose.yml mounts one /work/<slot> for each
FIRST_UID = 20_000  # slot n runs as this + n, a user that owns nothing but /work/n
FIRST_KILLER_UID = 30_000


def work_dir(slot: int) -> str:
    return f"/work/{slot}"
