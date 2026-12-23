"""One short-lived process per run (api/agent-runtime.md, section 7).

The server holds no run's memory: it starts `python -m app.worker` for each run, hands it the
start (with the session token) on stdin, and turns the event lines the process writes into the
run's Server-Sent Events, after checking each against the four event shapes (app.events). It
keeps only what it needs to watch the run: its id, the session id (for cancel), the process.

The server enforces what a run process cannot be trusted to: the time limit
(AGENT_RUN_TIMEOUT_SECONDS), cancel, a dropped stream (the process is stopped), and a process
that ends without `done` (`error` with agent_error, `done` with failed). At most
AGENT_MAX_CONCURRENT_RUNS processes run at once; a run id is started once per container.
"""

from __future__ import annotations

import asyncio
import collections
import json
import os
import signal
import sys
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from ifp_common.logging import log_event

from app import events

STARTED_KEEP = 10_000  # run ids remembered for run_already_started
STOP_GRACE_SECONDS = 2.0
KEEP_ALIVE_SECONDS = 15.0
MAX_LINE = 64 * 1024


@dataclass
class RunProcess:
    run_id: str
    sid: str
    request_id: str
    process: asyncio.subprocess.Process | None = None
    started: float = field(default_factory=time.monotonic)
    cancelled: bool = False
    finished: bool = False
    steps: int = 0
    operations: int = 0


class Busy(Exception):
    pass


class AlreadyStarted(Exception):
    pass


class Supervisor:
    def __init__(self, *, max_runs: int, timeout_seconds: float, operations: frozenset[str],
                 command: list[str] | None = None, env: dict | None = None):
        self.max_runs = max_runs
        self.timeout_seconds = timeout_seconds
        self.operations = operations  # tool names of the contract: the only names a tool event may carry
        self.command = command or [sys.executable, "-m", "app.worker"]
        self.env = env
        self.active: dict[str, RunProcess] = {}
        self._started: collections.OrderedDict[str, None] = collections.OrderedDict()

    # ---------------------------------------------------------------- admission

    def reserve(self, run_id: str, sid: str, request_id: str) -> RunProcess:
        """Admit a run, or refuse it: AlreadyStarted (409), Busy (429). No await in here, so two
        requests can never both take the last place."""
        if run_id in self._started:
            raise AlreadyStarted()
        if len(self.active) >= self.max_runs:
            raise Busy()
        self._started[run_id] = None
        while len(self._started) > STARTED_KEEP:
            self._started.popitem(last=False)
        run = RunProcess(run_id=run_id, sid=sid, request_id=request_id)
        self.active[run_id] = run
        return run

    async def launch(self, run: RunProcess, start: dict) -> None:
        """Start the run's process and hand it the start. The start (and its token) is not kept."""
        run.process = await asyncio.create_subprocess_exec(
            *self.command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=None,
            env=self.env, cwd="/app" if os.path.isdir("/app/app") else None, limit=MAX_LINE,
        )
        run.process.stdin.write(json.dumps(start, separators=(",", ":")).encode("utf-8") + b"\n")
        await run.process.stdin.drain()
        run.process.stdin.close()
        log_event("run_started", ids={"run_id": run.run_id, "request_id": run.request_id, "session_id": run.sid},
                  pid=run.process.pid)

    # ---------------------------------------------------------------- cancel and stop

    def find(self, run_id: str) -> RunProcess | None:
        run = self.active.get(run_id)
        return None if run is None or run.finished else run

    async def cancel(self, run: RunProcess) -> None:
        run.cancelled = True
        await self._stop(run)

    async def _stop(self, run: RunProcess) -> None:
        process = run.process
        if process is None or process.returncode is not None:
            return
        try:
            process.send_signal(signal.SIGTERM)
        except ProcessLookupError:
            return
        try:
            await asyncio.wait_for(process.wait(), STOP_GRACE_SECONDS)
        except asyncio.TimeoutError:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()

    async def stop_all(self) -> None:
        for run in list(self.active.values()):
            run.cancelled = True
            await self._stop(run)

    # ---------------------------------------------------------------- the stream

    async def stream(self, run: RunProcess) -> AsyncIterator[str]:
        """The run's Server-Sent Events, until `done`. Ends the process when it ends."""
        number = 0
        outcome = None

        def sse(name: str, data: dict) -> str:
            nonlocal number
            number += 1
            return events.sse(number, name, data)

        deadline = run.started + self.timeout_seconds
        reader = run.process.stdout
        pending: asyncio.Task | None = None
        try:
            while True:
                left = deadline - time.monotonic()
                if left <= 0:
                    await self._stop(run)
                    yield sse("error", events.error(run.run_id, "agent_timeout"))
                    outcome = "failed"
                    await self._end(run, outcome)
                    yield sse("done", events.done(run.run_id, outcome, run.steps, run.operations))
                    return
                if pending is None:
                    pending = asyncio.ensure_future(reader.readline())
                finished, _ = await asyncio.wait({pending}, timeout=min(KEEP_ALIVE_SECONDS, left))
                if not finished:
                    if time.monotonic() < deadline:
                        yield events.KEEP_ALIVE
                    continue
                try:
                    line = pending.result()
                except (ValueError, asyncio.LimitOverrunError):
                    line = b"{}\n"  # a line longer than any event: dropped below
                pending = None
                if not line:  # the process ended
                    await run.process.wait()
                    if run.cancelled:
                        outcome = "cancelled"
                    else:
                        outcome = "failed"
                        yield sse("error", events.error(run.run_id, "agent_error"))
                    await self._end(run, outcome)
                    yield sse("done", events.done(run.run_id, outcome, run.steps, run.operations))
                    return
                item = self._read(run, line)
                if item is None:
                    continue
                name, data = item
                if name == "tool":
                    log_event("operation_called", ids={"run_id": run.run_id, "request_id": run.request_id},
                              operation=data["operation"], outcome=data["outcome"], error_code=data["error_code"],
                              fact_count=data["fact_count"])
                if name == "done":
                    if run.cancelled:
                        data = events.done(run.run_id, "cancelled", run.steps, run.operations)
                    outcome = data["outcome"]
                    await self._end(run, outcome)
                    yield sse(name, data)
                    return
                yield sse(name, data)
        finally:
            if pending is not None and not pending.done():
                pending.cancel()
            # a dropped stream stops the run
            await self._end(run, outcome or ("cancelled" if run.cancelled else "dropped"))

    async def _end(self, run: RunProcess, outcome: str) -> None:
        """The run is over: its process is stopped, its place is free, one line run_done.

        Called BEFORE the last event (`done`) is handed out, and again (doing nothing) when the
        stream ends. A consumer may stop reading at `done` and close the connection (ask-service
        does): the server then never asks this generator for another item, its `finally` does not
        run until the generator is collected, and the place would stay taken (429 agent_busy for
        every later run of the container)."""
        run.finished = True
        await self._stop(run)
        if self.active.pop(run.run_id, None) is not None:
            log_event("run_done", ids={"run_id": run.run_id, "request_id": run.request_id},
                      outcome=outcome, steps=run.steps, operations=run.operations,
                      seconds=round(time.monotonic() - run.started, 1))

    def _read(self, run: RunProcess, line: bytes) -> tuple[str, dict] | None:
        """One event line of the run process, checked; None for anything else (dropped)."""
        try:
            item = json.loads(line)
            name, data = item["event"], item["data"]
            steps, operations = item["steps"], item["operations"]
        except Exception:  # noqa: BLE001
            log_event("run_line_dropped", "warning", ids={"run_id": run.run_id})
            return None
        if not events.check(name, data, run.run_id, self.operations):
            log_event("run_line_dropped", "warning", ids={"run_id": run.run_id})
            return None
        if isinstance(steps, int) and isinstance(operations, int) and steps >= run.steps and operations >= run.operations:
            run.steps, run.operations = steps, operations
        if name == "done":
            data = events.done(run.run_id, data["outcome"], run.steps, run.operations)
        return name, data
