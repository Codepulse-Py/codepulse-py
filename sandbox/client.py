"""Talk to the sandbox from inside its container: the health check, and tests.

    echo '{"entry": "main.py", "files": {"main.py": "print(1)"}, "stdin": ""}' \\
        | docker compose exec -T sandbox python -m sandbox.client
"""

import socket
import sys

from sandbox import SOCKET


def ask(line: bytes) -> bytes:
    with socket.socket(socket.AF_UNIX) as s:
        s.connect(SOCKET)
        s.sendall(line.strip() + b"\n")
        with s.makefile("rb") as f:
            return f.readline()


if __name__ == "__main__":
    line = b'{"health": true}' if sys.argv[1:] == ["health"] else sys.stdin.buffer.read()
    answer = ask(line)
    sys.stdout.buffer.write(answer)
    sys.exit(0 if answer else 1)
