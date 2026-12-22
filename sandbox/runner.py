"""Become the student's program: write its files, set the limits, then exec Python on it.

Started by server.py as the slot's own user, with the request as JSON on stdin. No student code
has run yet when this does.
"""

import json
import os
import resource
import sys

MB = 1024 * 1024
LIMITS = {
    resource.RLIMIT_AS: 256 * MB,  # memory per process; Python raises MemoryError
    resource.RLIMIT_NPROC: 16,  # processes and threads
    resource.RLIMIT_NOFILE: 64,
    resource.RLIMIT_FSIZE: 8 * MB,  # one file
    resource.RLIMIT_CORE: 0,
    resource.RLIMIT_MSGQUEUE: 0,
}


def main() -> None:
    work = sys.argv[1]
    request = json.load(sys.stdin.buffer)
    os.umask(0o077)
    os.chdir(work)
    for name, text in request["files"].items():
        if os.path.dirname(name):
            os.makedirs(os.path.dirname(name), exist_ok=True)
        with open(name, "w", encoding="utf-8", newline="") as f:
            f.write(text)

    # The program's own stdin: the given text, then end of file.
    fd = os.memfd_create("stdin")
    os.write(fd, request["stdin"].encode())
    os.lseek(fd, 0, os.SEEK_SET)
    os.dup2(fd, 0)

    # If the container runs out of memory, the kernel should pick this process, not the server.
    with open("/proc/self/oom_score_adj", "w") as f:
        f.write("1000")
    cpu = int(request["seconds"]) + 1  # a backstop; the server stops the run on wall time
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
    for what, limit in LIMITS.items():
        resource.setrlimit(what, (limit, limit))

    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": work, "LANG": "C.UTF-8"}
    os.execve(sys.executable, [sys.executable, "-u", "-B", request["entry"]], env)


if __name__ == "__main__":
    main()
