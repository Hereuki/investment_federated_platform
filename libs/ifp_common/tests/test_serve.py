"""The launcher python -m ifp_common.serve: a stop by SIGTERM ends with exit code 0."""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

APPLICATION = '''
import contextlib
import pathlib

import fastapi

MARK = pathlib.Path(__file__).with_name("stopped.txt")


@contextlib.asynccontextmanager
async def lifespan(app):
    yield
    MARK.write_text("the shutdown code ran")


app = fastapi.FastAPI(lifespan=lifespan)


@app.get("/healthz")
async def healthz():
    return {"status": "ok"}
'''


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _start(tmp_path, command: list[str], port: int) -> subprocess.Popen:
    (tmp_path / "served_app.py").write_text(APPLICATION)
    env = dict(os.environ, PYTHONPATH=str(tmp_path))
    process = subprocess.Popen(command, cwd=tmp_path, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 30
    while True:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2) as answer:
                assert answer.status == 200
                assert answer.headers.get("server") is None
                return process
        except OSError:
            if process.poll() is not None or time.monotonic() > deadline:
                process.kill()
                pytest.fail(f"the application did not start (exit code {process.poll()})")
            time.sleep(0.1)


def test_serve_sigterm_ends_with_exit_code_0_after_the_shutdown_code(tmp_path):
    port = _free_port()
    command = [sys.executable, "-m", "ifp_common.serve", "served_app:app", "--host", "127.0.0.1", "--port", str(port)]
    process = _start(tmp_path, command, port)
    process.send_signal(signal.SIGTERM)
    assert process.wait(timeout=30) == 0
    assert (tmp_path / "stopped.txt").read_text() == "the shutdown code ran"


def test_serve_control_the_plain_uvicorn_command_ends_as_killed(tmp_path):
    """The control: without the launcher the same application ends as killed by SIGTERM."""
    port = _free_port()
    command = [sys.executable, "-m", "uvicorn", "served_app:app", "--host", "127.0.0.1", "--port", str(port), "--no-server-header"]
    process = _start(tmp_path, command, port)
    process.send_signal(signal.SIGTERM)
    assert process.wait(timeout=30) == -signal.SIGTERM
    assert (tmp_path / "stopped.txt").read_text() == "the shutdown code ran"


def test_serve_an_application_that_cannot_be_loaded_does_not_end_with_0(tmp_path):
    env = dict(os.environ, PYTHONPATH=str(tmp_path))
    command = [sys.executable, "-m", "ifp_common.serve", "no_such_module:app", "--host", "127.0.0.1", "--port", str(_free_port())]
    done = subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, timeout=60)
    assert done.returncode != 0


def test_serve_lifespan_off_skips_the_shutdown_code(tmp_path):
    port = _free_port()
    command = [
        sys.executable, "-m", "ifp_common.serve", "served_app:app",
        "--host", "127.0.0.1", "--port", str(port), "--lifespan", "off",
    ]
    process = _start(tmp_path, command, port)
    process.send_signal(signal.SIGTERM)
    assert process.wait(timeout=30) == 0
    assert not (tmp_path / "stopped.txt").exists()
