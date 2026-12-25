"""Run the student's program as ``python main.py`` would, and say how it ended."""

import sys
import traceback


def run(path: str) -> tuple[int, str]:
    """(exit code, name of the error). The program is already written to ``path``."""
    names = {"__name__": "__main__", "__file__": path, "__builtins__": __builtins__}
    code, error = 0, ""
    try:
        with open(path, encoding="utf-8") as f:
            source = f.read()
        exec(compile(source, path, "exec"), names)
    except SystemExit as e:
        if e.code is None or isinstance(e.code, int):
            code = (e.code or 0) & 0xFF
        else:
            print(e.code, file=sys.stderr)
            code = 1
    except BaseException as e:
        # Without this function's own line; a syntax error has no line of the program at all.
        e.__traceback__ = e.__traceback__.tb_next if e.__traceback__ else None
        if isinstance(e, SyntaxError):
            e.__traceback__ = None
        traceback.print_exception(e, chain=not isinstance(e, SyntaxError))
        code, error = 1, type(e).__name__
    for stream in (sys.stdout, sys.stderr):
        stream.flush()
    return code, error
