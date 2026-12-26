"""The launcher the Windows scheduled tasks use so that they open no console window."""

import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows scheduled-task launcher")

LAUNCHER = Path(__file__).resolve().parents[1] / "scripts" / "run_hidden.py"


def _launch(code, *args):
    return [sys.executable, str(LAUNCHER), sys.executable, "-c", code, *args]


def _wait_for(condition, seconds=20):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.1)


def _running(pid):
    listing = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, check=True)
    return str(pid) in listing.stdout.split()


def test_exit_code_of_the_command_is_passed_on():
    assert subprocess.run(_launch("raise SystemExit(3)"), timeout=60).returncode == 3


def test_command_runs_without_a_console_window(tmp_path):
    out = tmp_path / "window.txt"
    code = ("import ctypes, sys; k = ctypes.windll.kernel32; u = ctypes.windll.user32; "
            "h = k.GetConsoleWindow(); open(sys.argv[1], 'w').write(str(bool(h and u.IsWindowVisible(h))))")
    subprocess.run(_launch(code, str(out)), timeout=60, check=True)
    assert out.read_text() == "False"


def test_ending_the_launcher_ends_what_it_started(tmp_path):
    pid_file = tmp_path / "pid.txt"
    code = "import os, sys, time; open(sys.argv[1], 'w').write(str(os.getpid())); time.sleep(120)"
    launcher = subprocess.Popen(_launch(code, str(pid_file)))
    try:
        _wait_for(lambda: pid_file.exists() and pid_file.read_text())
        pid = int(pid_file.read_text())
        assert _running(pid)
        launcher.kill()
        launcher.wait(timeout=20)
        _wait_for(lambda: not _running(pid))
    finally:
        launcher.kill()
