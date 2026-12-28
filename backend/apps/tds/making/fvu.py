"""
The department's File Validation Utility (FVU), run on this server on one return file.

It is a Java program for a desk: it opens windows, so a server without a screen needs a stand-in for one (xvfb-run), and quiet.py keeps them
off a screen that is there. It runs in a folder of its own that is gone afterwards, knows nothing of the settings of this server, cannot
reach the internet and is stopped when it takes too long. Its files stand beside the return file it was given; what is wrong is one line each
in the error file.
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path

from django.conf import settings

NAME = "RETURN"          # the utility takes 12 characters at most, with the ending
CSI_NAME = "CHALLAN.csi"
CONSO_NAME = "CONSO.tds"
MAIN = "com.tin.FVU.FVU"
LAST_WORDS = "END TIME"  # in its log, once every file is written
CLOSED = [f"-D{p}.proxy{k}" for p in ("http", "https") for k in ("Host=127.0.0.1", "Port=9")] + ["-Djava.net.useSystemProxies=false"]
MOST = 20 * 1024 * 1024
GOOD, WRONG, FAILED = "GOOD", "WRONG", "FAILED"
_ONE = threading.Lock()  # it takes a quarter of a gigabyte: never two at a time


@dataclass
class Outcome:
    state: str
    files: list[tuple[str, str, bytes]] = field(default_factory=list)  # kind of TdsFile, name, content
    errors: list[dict] = field(default_factory=list)
    said: str = ""


def missing(version: str) -> str:
    """Why the utility cannot run here. Empty: it can."""
    if not settings.CAMITRA_FVU_DIR:
        return "The checking utility (FVU) is not set up on this server."
    if not list(_folder(version).glob("*FVU*.jar")):
        return f"FVU {version} is not in the folder of the checking utility."
    if not _java():
        return "The checking utility needs Java, which is not on this server."
    if os.name != "nt" and not os.environ.get("DISPLAY") and not shutil.which("xvfb-run"):
        return "The checking utility opens a window, and this server has neither a screen nor xvfb-run."
    return ""


def _folder(version: str) -> Path:
    return Path(settings.CAMITRA_FVU_DIR) / f"v{version}"


def _java() -> str:
    given = settings.CAMITRA_JAVA
    return given if Path(given).is_file() else shutil.which(given) or ""


def run(text: str, version: str, csi: bytes | None = None, conso: bytes | None = None) -> Outcome:
    """conso: a correction is checked beside the consolidated file it started from. The utility takes only a genuine one."""
    with _ONE, tempfile.TemporaryDirectory(prefix="fvu-", ignore_cleanup_errors=True) as folder:
        at = Path(folder)
        (at / f"{NAME}.txt").write_bytes(text.encode("ascii", "replace"))
        if csi:
            (at / CSI_NAME).write_bytes(csi)
        if conso:
            (at / CONSO_NAME).write_bytes(conso)
        for own in _folder(version).glob("*.cer"):  # it looks for its certificate in the folder it runs in
            shutil.copy(own, at / own.name)
        path = lambda name: str(at / name)
        command = [_java(), "-Xmx256m", *CLOSED, f"-Djava.io.tmpdir={folder}", f"-Duser.home={folder}", "-cp", str(_folder(version) / "*"), MAIN,
                   path(f"{NAME}.txt"), path(f"{NAME}.err"), path(f"{NAME}.fvu"), "0", version, "0", path(CSI_NAME) if csi else "", *([path(CONSO_NAME)] if conso else [])]
        if os.name != "nt" and not os.environ.get("DISPLAY"):
            command = [shutil.which("xvfb-run"), "-a", *command]
        known = {k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "WINDIR", "PATH", "DISPLAY", "LANG")} | {"TEMP": folder, "TMP": folder, "TMPDIR": folder, "HOME": folder}
        seconds = settings.CAMITRA_FVU_SECONDS
        command = [sys.executable, "-I", str(Path(__file__).with_name("quiet.py")), str(seconds), path(f"{NAME}.fvu.log"), LAST_WORDS, *command]
        job = subprocess.Popen(command, cwd=folder, env=known, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=os.name != "nt")
        try:
            over = job.wait(seconds + 30)
        except subprocess.TimeoutExpired:
            _stop(job)
            over = 3
        if over == 3:
            return Outcome(FAILED, said=f"The checking utility did not finish within {seconds} seconds and was stopped.")
        return read({p.name: p.read_bytes() for p in at.iterdir() if p.is_file() and p.stat().st_size <= MOST})


def _stop(job: subprocess.Popen):
    if os.name != "nt":
        os.killpg(job.pid, signal.SIGKILL)
    job.kill()
    job.wait(10)


def read(found: dict[str, bytes]) -> Outcome:
    """What the utility left behind: run here, or by the user on their own computer."""
    kinds = [(kind, name, raw) for name, raw in sorted(found.items()) if (kind := kind_of(name))]
    errors = next((raw for kind, name, raw in kinds if kind == "ERRORS" and name.lower().endswith(".err")), b"")
    if lines := [x for x in errors.decode("latin-1").splitlines() if x.strip()]:
        return Outcome(WRONG, kinds, [error(x) for x in lines], f"The checking utility found {len(lines)} error{'' if len(lines) == 1 else 's'}.")
    if any(kind == "FVU" and raw for kind, _, raw in kinds):
        return Outcome(GOOD, kinds, said="The checking utility found no errors.")
    return Outcome(FAILED, kinds, said="The checking utility ended without a result.")


def belongs(checked: bytes, own: str) -> bool:
    """Whether a checked file (.fvu) was made of this return file. Its first two lines stay as they were, with the numbers of the utility in fields that were empty."""
    theirs, ours = checked.decode("latin-1").splitlines(), own.splitlines()
    if len(theirs) < 2 or len(ours) < 2:
        return False
    a, b = theirs[1].split("^"), ours[1].split("^")
    return len(a) == len(b) and theirs[0].split("^")[:2] == ours[0].split("^")[:2] and all(x == y for x, y in zip(a, b, strict=True) if y)


def kind_of(name: str) -> str:
    """Which of our kinds one of its files is. Its own log and what it was given are none."""
    low = name.lower()
    if low.endswith(".fvu"):
        return "FVU"
    if low.endswith(".err") or low.endswith("err.html"):
        return "ERRORS"
    if "27a" in low or low.endswith(".pdf"):
        return "CONTROL"
    if low.endswith((".html", ".htm")):
        return "STATS"
    return ""


def error(line: str) -> dict:
    """line ^ kind of statement ^ field ^ challan ^ payee ^ ... ^ code ^ what is wrong"""
    parts = [x.strip() for x in line.split("^")]
    at = parts[0] if parts and parts[0].isdigit() else ""
    said = parts[-1] if len(parts) > 1 else line.strip()
    code = parts[-2] if len(parts) > 2 else ""
    name = parts[2] if len(parts) > 3 else ""
    return {"line": int(at) if at else None, "field": "" if name == "NA" else name, "code": code, "text": said}
