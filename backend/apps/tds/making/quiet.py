"""
Runs one program that belongs on a desk, on a server: python quiet.py SECONDS LOG WORD program arguments...

It is started by fvu.py as a process of its own and imports nothing of CA Mitra. The checking utility shows a message and waits for a click
when it found errors, and opens the folder when it found none. On Windows it gets a desktop that nobody sees, so no window comes up on the
screen; everywhere it is stopped once it has written WORD into its LOG and nothing in the folder changes any more, or when the time is over.
Exit 0: finished. 3: the time was over.
"""
import os
import subprocess
import sys
import time

CALM = 2.0


def unseen():
    """A window station of our own: what is started from here belongs to it."""
    import ctypes
    from ctypes import wintypes
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.CreateWindowStationW.restype = user.CreateDesktopW.restype = wintypes.HANDLE
    user.CreateWindowStationW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
    user.CreateDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
    user.SetProcessWindowStation.argtypes = user.SetThreadDesktop.argtypes = [wintypes.HANDLE]
    everything = 0x10000000
    station = user.CreateWindowStationW(None, 0, everything, None)
    if station and user.SetProcessWindowStation(station):
        desk = user.CreateDesktopW("default", None, None, 0, everything, None)
        if desk:
            user.SetThreadDesktop(desk)


def finished(log: str, word: str, since: dict) -> bool:
    try:
        with open(log, encoding="latin-1") as f:
            if word not in f.read():
                return False
        now = {e.name: (e.stat().st_size, e.stat().st_mtime) for e in os.scandir(os.path.dirname(log)) if e.is_file()}
    except OSError:
        return False
    if now != since.get("files"):
        since["files"], since["at"] = now, time.monotonic()
        return False
    return time.monotonic() - since["at"] >= CALM


def main(seconds: float, log: str, word: str, command: list[str]) -> int:
    if os.name == "nt":
        unseen()
    job = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    end, since = time.monotonic() + seconds, {}
    try:
        while time.monotonic() < end:
            if job.poll() is not None or finished(log, word, since):
                return 0
            time.sleep(0.25)
        return 3
    finally:
        if job.poll() is None:
            job.kill()
            job.wait(10)


if __name__ == "__main__":
    sys.exit(main(float(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4:]))
