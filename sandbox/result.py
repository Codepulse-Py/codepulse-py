"""Turn a finished process into the result the editor and the features use."""

from __future__ import annotations

import re
import signal

MAX_STREAM = 64 * 1024  # bytes returned of stdout (its start) and of stderr (its end)

ERROR = re.compile(r"([A-Za-z_][\w.]*)(?:: (.*))?$")
FRAME = re.compile(r'^\s*File "([^"]+)", line (\d+)')


def parse_error(stderr: str, entry: str) -> dict:
    """The uncaught exception in a traceback: its type, message and last line in ``entry``."""
    found = {"error_type": "", "error_message": "", "error_line": None}
    lines = stderr.splitlines()
    frames = [i for i, line in enumerate(lines) if FRAME.match(line)]
    if not frames:
        return found
    # The exception is the first unindented line after the last frame; its message may go on.
    for line in lines[frames[-1] + 1 :]:
        if line and not line[0].isspace() and (m := ERROR.match(line)):
            found["error_type"] = m[1].rsplit(".", 1)[-1][:100]
            found["error_message"] = (m[2] or "")[:500]
            break
    else:
        return found
    # Frames of an earlier, handled exception come before the last "Traceback" header.
    start = max((i for i, x in enumerate(lines) if x.startswith("Traceback (")), default=0)
    in_entry = [m for x in lines[start:] if (m := FRAME.match(x)) and m[1] == entry]
    if in_entry:
        found["error_line"] = int(in_entry[-1][2])
    return found


def build(
    entry: str, work: str, exit_code: int, stopped: str, out: bytes, err: bytes, ms: int
) -> dict:
    """``stopped`` is why the server ended the run ("timeout", "output_limit"), or empty."""
    if not stopped and exit_code == -signal.SIGXCPU:
        stopped = "timeout"
    status = stopped or ("ok" if exit_code == 0 else "error" if exit_code > 0 else "killed")

    def text(raw: bytes) -> str:
        return raw.decode("utf-8", "replace").replace(f"{work}/", "")

    stderr = text(err[-MAX_STREAM:])
    error = parse_error(stderr if status == "error" and exit_code == 1 else "", entry)
    return {
        "status": status,
        "exit_code": exit_code,
        "stdout": text(out[:MAX_STREAM]),
        "stderr": stderr,
        "truncated": max(len(out), len(err)) > MAX_STREAM,
        "duration_ms": ms,
        **error,
    }
