"""The Neo4j child process of a slot: its configuration, the import (step 1), the JVM starts
(steps 2 and 5), the stop, and the wipe of a freed slot (drawing 07, "Inside one slot").

Everything Neo4j writes is on the slot's own data volume (SLOT_DATA_DIR, uid 10001): conf/,
data/ (the store and the transaction logs), logs/, run/. A freed or re-pointed slot deletes all
of it. Neo4j listens on 127.0.0.1:7687 only (neo4j.conf); nothing outside the container can
reach it.

The Neo4j password never appears on a command line or in the child's environment: the import
and the starts get none, and the first start sets it over Bolt (graph.Graph.set_password).
The child gets a clean environment: nothing of the supervisor's reaches it.

The import's own output and its report may hold values of bad rows; both are deleted as soon as
the exit code is read. Only the exit code is logged.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess

from ifp_common.logging import log_event

from .assignment import Assignment

STOP_GRACE_SECONDS = 60      # a stop with an open connection took 10.6 s (branch 40, NSM-01)
SUBDIRS = ("conf", "data", "logs", "run", "import")
RUN_DIR = "/tmp/neo4j-run"   # server.directories.run (a memory file system)


class LoadError(Exception):
    """A step of the load sequence failed. `step` is its number; `detail` a short code."""

    def __init__(self, step: int, detail: str):
        super().__init__(f"step {step}: {detail}")
        self.step = step
        self.detail = detail


def cpu_list(setting: str, count: int | None = None) -> str | None:
    """The CPU list for taskset, or None for no pinning. "auto": 4-<n-1> when the container sees
    5 CPUs or more (local-llm has the fixed set 0-3; branch 40, fact NSF-10); below that there
    are no disjoint sets and Java runs unpinned (logged)."""
    if setting == "off":
        return None
    if setting != "auto":
        return setting
    count = count if count is not None else len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1
    if count < 5:
        return None
    return f"4-{count - 1}"


class Neo4jProcess:
    """One Neo4j server for one build; at most one JVM at a time."""

    def __init__(self, *, data_dir: str, neo4j_home: str, conf_template: str, heap_mb: int,
                 pagecache_mb: int, import_heap_mb: int, import_off_heap_mb: int, cpuset: str,
                 import_timeout: int, bin_dir: str | None = None, run_dir: str = RUN_DIR):
        self.data_dir = data_dir
        self.run_dir = run_dir
        self.neo4j_home = neo4j_home
        self.bin_dir = bin_dir or os.path.join(neo4j_home, "bin")
        self.conf_template = conf_template
        self.heap_mb = heap_mb
        self.pagecache_mb = pagecache_mb
        self.import_heap_mb = import_heap_mb
        self.import_off_heap_mb = import_off_heap_mb
        self.import_timeout = import_timeout
        self.cpus = cpu_list(cpuset)
        self.process: subprocess.Popen | None = None
        self.starts = 0          # JVM starts (tests)
        self.imports = 0         # imports run (tests)
        if cpuset == "auto" and self.cpus is None:
            log_event("cpu_pinning_off", "warning", reason="fewer_than_5_cpus")

    # ------------------------------------------------------------------ paths

    def _p(self, *parts: str) -> str:
        return os.path.join(self.data_dir, *parts)

    @property
    def conf_file(self) -> str:
        return self._p("conf", "neo4j.conf")

    def _env(self) -> dict:
        return {
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "JAVA_HOME": os.environ.get("JAVA_HOME", ""),
            "NEO4J_HOME": self.neo4j_home,
            "NEO4J_CONF": self._p("conf"),
            "HOME": "/tmp",
            "LANG": "C.UTF-8",
        }

    def _command(self, argv: list[str]) -> list[str]:
        return (["taskset", "-c", self.cpus] if self.cpus else []) + argv

    # ------------------------------------------------------------------ files

    def wipe(self) -> None:
        """A freed or re-pointed slot: the store, the transaction logs, the log files, the
        configuration and the run folder are deleted. The volume's mount point itself stays."""
        for name in SUBDIRS:
            shutil.rmtree(self._p(name), ignore_errors=True)
        shutil.rmtree(self.run_dir, ignore_errors=True)
        log_event("slot_data_deleted")

    def write_conf(self, *, read_only: bool) -> None:
        """The baked neo4j.conf with the slot's paths, then the memory lines; at step 5 also
        server.databases.read_only=neo4j (Community: only by restart; branch 40, fact NSF-03)."""
        for name in SUBDIRS:
            os.makedirs(self._p(name), mode=0o700, exist_ok=True)
        os.makedirs(self.run_dir, mode=0o700, exist_ok=True)
        with open(self.conf_template, encoding="utf-8") as handle:
            text = handle.read()
        if self.data_dir != "/slot":
            text = text.replace("=/slot/", f"={self.data_dir}/")
        if self.run_dir != RUN_DIR:
            text = text.replace(f"server.directories.run={RUN_DIR}", f"server.directories.run={self.run_dir}")
        lines = [
            f"server.memory.heap.initial_size={self.heap_mb}m",
            f"server.memory.heap.max_size={self.heap_mb}m",
            f"server.memory.pagecache.size={self.pagecache_mb}m",
        ]
        if read_only:
            lines.append("server.databases.read_only=neo4j")
        temporary = self.conf_file + ".tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            handle.write(text.rstrip("\n") + "\n\n# ---- this slot (written by the supervisor)\n" + "\n".join(lines) + "\n")
        os.chmod(temporary, 0o600)
        os.replace(temporary, self.conf_file)

    def is_read_only_conf(self) -> bool:
        try:
            with open(self.conf_file, encoding="utf-8") as handle:
                return "server.databases.read_only=neo4j" in handle.read()
        except OSError:
            return False

    def has_store(self) -> bool:
        return os.path.isdir(self._p("data", "databases", "neo4j"))

    # ------------------------------------------------------------------ step 1

    def import_command(self, a: Assignment) -> list[str]:
        """neo4j-admin database import full (branch 40, fact NSF-09): the database name before
        the file options; one thread (fact NSF-05: equal ids, vectors and partitions)."""
        argv = [
            os.path.join(self.bin_dir, "neo4j-admin"), "database", "import", "full", "neo4j",
            "--overwrite-destination=true", "--id-type=string", "--array-delimiter=;",
            "--ignore-empty-strings=true", "--threads=1",
            f"--max-off-heap-memory={self.import_off_heap_mb}m",
            f"--report-file={self._p('run', 'import.report')}",
        ]
        argv += [f"--nodes={label}={','.join(files)}" for label, files in a.nodes]
        argv += [f"--relationships={typ}={','.join(files)}" for typ, files in a.relationships]
        return self._command(argv)

    def run_import(self, a: Assignment) -> None:
        self.write_conf(read_only=False)
        out_path = self._p("run", "import.out")
        env = dict(self._env(), HEAP_SIZE=f"{self.import_heap_mb}m")
        fd = os.open(out_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        self.imports += 1
        try:
            process = subprocess.Popen(self.import_command(a), env=env, cwd=self._p("run"), stdin=subprocess.DEVNULL,
                                       stdout=fd, stderr=subprocess.STDOUT, start_new_session=True)
        finally:
            os.close(fd)
        try:
            code = process.wait(self.import_timeout)
        except subprocess.TimeoutExpired:
            _kill_group(process)
            code = None
        for name in ("import.out", "import.report"):
            try:
                os.remove(self._p("run", name))
            except OSError:
                pass
        log_event("import_finished", exit_code=code)
        if code != 0:
            raise LoadError(1, "import_failed" if code is not None else "import_timeout")

    # ------------------------------------------------------------------ steps 2 and 5

    def start(self, *, read_only: bool) -> None:
        """Start the server JVM ("neo4j console", as measured). Any running one is stopped
        first. Its console output goes to logs/ on the data volume (deleted with it)."""
        self.stop()
        self.write_conf(read_only=read_only)
        fd = os.open(self._p("logs", "console.out"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            self.process = subprocess.Popen(
                self._command([os.path.join(self.bin_dir, "neo4j"), "console"]), env=self._env(),
                cwd=self.data_dir, stdin=subprocess.DEVNULL, stdout=fd, stderr=subprocess.STDOUT,
                start_new_session=True)
        finally:
            os.close(fd)
        self.starts += 1
        log_event("child_started", read_only=read_only, pid=self.process.pid, cpus=self.cpus)

    def alive(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def exit_code(self) -> int | None:
        return None if self.process is None else self.process.poll()

    def stop(self) -> None:
        """SIGTERM to the JVM's process group; SIGKILL after STOP_GRACE_SECONDS."""
        process, self.process = self.process, None
        if process is None:
            return
        if process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.wait(STOP_GRACE_SECONDS)
            except subprocess.TimeoutExpired:
                _kill_group(process)
        log_event("child_stopped", pid=process.pid, exit_code=process.returncode)

    def kill(self) -> None:
        """The last resort when a transaction cannot be confirmed ended: SIGKILL at once."""
        process, self.process = self.process, None
        if process is not None:
            _kill_group(process)
            log_event("child_killed", pid=process.pid)


def _kill_group(process: subprocess.Popen) -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    try:
        process.wait(10)
    except subprocess.TimeoutExpired:
        pass
