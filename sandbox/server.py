"""Run student programs one per slot, over a Unix socket (stdlib only, Linux only) (#22).

One JSON line in, one JSON line out. The container has no network, so the socket file, which only
root can open, is the one way in. See docs/sandbox.md.
"""

import contextlib
import json
import os
import queue
import selectors
import socketserver
import subprocess
import sys
import time

from sandbox import FIRST_UID, SLOTS, SOCKET, result, work_dir

SECONDS = float(os.getenv("SANDBOX_SECONDS", "10"))  # wall time per run
MAX_OUTPUT = 1024 * 1024  # a program that prints more than this is stopped

HERE = os.path.dirname(os.path.abspath(__file__))
free: queue.Queue[int] = queue.Queue()


def cleanup(action: str, slot: int) -> None:
    subprocess.run(
        [sys.executable, "-m", "sandbox.cleanup", action, str(slot)],
        cwd=os.path.dirname(HERE),
        check=True,
        timeout=15,
    )


def execute(request: dict, slot: int) -> dict:
    uid, work = FIRST_UID + slot, work_dir(slot)
    began = time.monotonic()
    proc = subprocess.Popen(
        [sys.executable, "-I", "-S", os.path.join(HERE, "runner.py"), work],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        user=uid,
        group=uid,
        extra_groups=[],
        env={},
        cwd="/",
        start_new_session=True,
    )
    output = {proc.stdout: bytearray(), proc.stderr: bytearray()}
    pidfd = os.pidfd_open(proc.pid)
    try:
        with proc.stdin as f:
            f.write(json.dumps(request | {"seconds": SECONDS}).encode())
        stopped = _watch(output, pidfd, began + SECONDS)
        ms = round((time.monotonic() - began) * 1000)
    finally:
        os.close(pidfd)
        cleanup("kill", slot)  # also whatever the program left running
        exit_code = proc.wait()
    for pipe, data in output.items():
        with pipe:  # every writer is dead, so this ends
            data += pipe.read()
    out, err = (bytes(x) for x in output.values())
    return result.build(request["entry"], work, exit_code, stopped, out, err, ms)


def _watch(output: dict, pidfd: int, deadline: float) -> str:
    """Collect output until the program ends or has to be stopped; returns why, if so."""
    with selectors.DefaultSelector() as sel:
        sel.register(pidfd, selectors.EVENT_READ)
        for pipe in output:
            sel.register(pipe, selectors.EVENT_READ)
        while (left := deadline - time.monotonic()) > 0:
            for key, _ in sel.select(left):
                if key.fileobj == pidfd:
                    return ""
                data = os.read(key.fd, 65536)
                if not data:
                    sel.unregister(key.fileobj)
                output[key.fileobj] += data
                if sum(map(len, output.values())) > MAX_OUTPUT:
                    return "output_limit"
    return "timeout"


class Handler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        request = json.loads(self.rfile.readline())
        if request.get("health"):
            self._reply({"status": "ok", "service": "sandbox"})
            return
        slot = free.get()
        try:
            self._reply(execute(request, slot))
        finally:
            try:
                cleanup("wipe", slot)
            except Exception as e:
                # The next program must not meet this one's leftovers: restart the container.
                print(f"slot {slot} could not be cleaned: {e!r}", file=sys.stderr)
                os._exit(1)
            free.put(slot)

    def _reply(self, body: dict) -> None:
        with contextlib.suppress(BrokenPipeError):  # the API stopped waiting
            self.wfile.write(json.dumps(body).encode() + b"\n")


class Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True
    request_queue_size = 128


def main() -> None:
    if os.path.exists(SOCKET):
        os.unlink(SOCKET)
    os.umask(0o177)  # the socket is for root only
    server = Server(SOCKET, Handler)
    os.umask(0o022)
    for slot in range(SLOTS):
        free.put(slot)
    server.serve_forever()


if __name__ == "__main__":
    main()
