"""One writer at a time in a live directory. The lock belongs to the process, so a killed run leaves none behind."""
from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path

LOCK_FILE = ".lock"


class Locked(RuntimeError):
    """Another run or copy is writing to the live directory."""


def _take(handle) -> None:
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


@contextmanager
def writing(live_dir: Path):
    live_dir = Path(live_dir)
    live_dir.mkdir(parents=True, exist_ok=True)
    with (live_dir / LOCK_FILE).open("a+b") as handle:          # closing the file releases the lock
        try:
            handle.seek(0)
            _take(handle)
        except OSError:
            raise Locked("another run is writing to the live directory; try again when it has finished") from None
        yield
