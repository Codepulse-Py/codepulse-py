"""Leave nothing of a run behind: ``cleanup.py kill <slot>``, then ``cleanup.py wipe <slot>``.

Started by server.py as root, but gives that up before touching anything of the student's.
"""

import os
import shutil
import signal
import sys
import time

from sandbox import FIRST_KILLER_UID, FIRST_UID, work_dir


def kill_all(slot: int) -> None:
    """Kill every process of the slot's user at once, so a fork bomb cannot outrun it.

    The effective user is the slot's, which allows signalling its processes. The real and saved
    user is one no program runs as, so those processes cannot signal back.
    """
    killer = FIRST_KILLER_UID + slot
    os.setresgid(killer, killer, killer)
    os.setresuid(killer, FIRST_UID + slot, killer)
    os.kill(-1, signal.SIGKILL)


def alive(uid: int) -> bool:
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{pid}/status") as f:
                status = dict(line.split(":", 1) for line in f if ":" in line)
        except OSError:
            continue  # it ended meanwhile
        zombie = status["State"].strip().startswith("Z")
        if not zombie and str(uid) in status["Uid"].split() and int(pid) != os.getpid():
            return True
    return False


def wipe(slot: int) -> None:
    uid, work = FIRST_UID + slot, work_dir(slot)
    deadline = time.monotonic() + 5
    while alive(uid):
        if time.monotonic() > deadline:
            sys.exit("processes are still running")
        time.sleep(0.005)
    os.setresgid(uid, uid, uid)
    os.setresuid(uid, uid, uid)
    os.chmod(work, 0o700)
    for folder, dirs, _ in os.walk(work):  # top down: make each folder readable, then enter it
        for d in dirs:
            path = os.path.join(folder, d)
            if not os.path.islink(path):
                os.chmod(path, 0o700)
    for entry in os.scandir(work):
        if entry.is_dir(follow_symlinks=False):
            shutil.rmtree(entry.path)
        else:
            os.unlink(entry.path)


if __name__ == "__main__":
    {"kill": kill_all, "wipe": wipe}[sys.argv[1]](int(sys.argv[2]))
