"""A console window of our own for typing a secret.

The Windows download is a windowed program, so it has no console: there is either no input
stream, or (when output is redirected) an empty one that claims to be a terminal. We open our
own window instead of attaching to the terminal's, because the shell doesn't wait for a
windowed program: it would read the same keystrokes and could keep the key in its history.
"""
import contextlib
import os
import stat
import sys


def _kernel32():
    import ctypes
    return ctypes.windll.kernel32  # type: ignore[attr-defined]


def needed(stream, platform=None, kernel32=None) -> bool:
    """True when nothing is piped in and there is no console to type into."""
    if (platform or sys.platform) != "win32":
        return False
    if stream is not None:
        try:
            mode = os.fstat(stream.fileno()).st_mode
        except (AttributeError, OSError, ValueError):
            return False  # an in-memory stream
        if not stat.S_ISCHR(mode):
            return False  # piped, or read from a file
    return not (kernel32 or _kernel32()).GetConsoleCP()


def run(job, kernel32=None, opener=open) -> int:
    """Open a window, run ``job`` with its output there, and wait for Enter before closing."""
    k32 = kernel32 or _kernel32()
    if not k32.AllocConsole():
        print("Not saved: could not open a window to type in. Pipe the value in instead.",
              file=sys.stderr)
        return 2
    try:
        k32.SetConsoleTitleW("OmniMonitor")
        with opener("CONOUT$", "w", encoding="utf-8", errors="replace") as screen, \
                contextlib.redirect_stdout(screen), contextlib.redirect_stderr(screen):
            try:
                code = job()
            except Exception as e:  # noqa: BLE001 - the window would vanish with the reason
                print("Not saved: %s" % e)
                code = 1
            print("\nPress Enter to close this window.", flush=True)
            with contextlib.suppress(OSError, KeyboardInterrupt):
                with opener("CONIN$", "r") as keys:
                    keys.readline()
        return code
    finally:
        k32.FreeConsole()
