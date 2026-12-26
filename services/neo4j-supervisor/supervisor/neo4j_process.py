"""The Neo4j child process of a slot: its configuration, the import and the initial password
(step 1), the JVM starts (steps 2 and 5), the stop, and the emptying of the data volume
(api/neo4j-supervisor.md, sections 4 and 5).

Everything Neo4j writes is on the slot's own data volume (SLOT_DATA_DIR, uid 10001): conf/,
data/ (the database and the transaction logs), logs/, import/, run/. A freed or re-pointed slot
deletes all of it. Neo4j listens on 127.0.0.1:7687 only; nothing outside the container reaches it.

The child gets a clean environment: nothing of the supervisor's reaches it. The import's own
output and its report may hold values of bad rows; both are deleted as soon as the exit code is
read. Only the exit code is logged. The password is set with `neo4j-admin dbms
set-initial-password` (the contract's step 1) and never logged.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess

from ifp_common.logging import log_event

from .assignment import Assignment

STOP_GRACE_SECONDS = 10       # re-pointing: SIGTERM, after 10 s SIGKILL
STEP5_GRACE_SECONDS = 30      # the stop after FastRP's writes: a clean shutdown is waited for longer
SUBDIRS = ("conf", "data", "logs", "run", "import")
RUN_DIR = "/tmp/neo4j-run"    # server.directories.run (a memory file system)
IMPORT_HEAP = "512m"          # the importer's JVM (measured, branch 40: importer peak 101 MiB off-heap)
IMPORT_OFF_HEAP = "256m"
IMPORT_TIMEOUT_SECONDS = 600


class LoadError(Exception):
    """A step of the load sequence failed. `step` is its number; `detail` a short code."""

    def __init__(self, step: int, detail: str):
        super().__init__(f"step {step}: {detail}")
        self.step = step
        self.detail = detail


def processor_count() -> int:
    if hasattr(os, "sched_getaffinity"):
        return len(os.sched_getaffinity(0))
    return os.cpu_count() or 1


def cpu_list(count: int) -> str | None:
    """The processors for taskset: 4-<n-1> when the host has at least 5 (local-llm has the fixed
    set 0-3); None below that (no disjoint sets)."""
    return f"4-{count - 1}" if count >= 5 else None


class Neo4jProcess:
    """One Neo4j server for one build; at most one JVM at a time."""

    def __init__(self, *, data_dir: str, conf_template: str, heap_mb: int, pagecache_mb: int,
                 neo4j_home: str = "/var/lib/neo4j", bin_dir: str | None = None, run_dir: str = RUN_DIR,
                 processors: int | None = None):
        self.data_dir = data_dir
        self.run_dir = run_dir
        self.neo4j_home = neo4j_home
        self.bin_dir = bin_dir or os.path.join(neo4j_home, "bin")
        self.conf_template = conf_template
        self.heap_mb = heap_mb
        self.pagecache_mb = pagecache_mb
        self.cpus = cpu_list(processors if processors is not None else processor_count())
        self.process: subprocess.Popen | None = None
        self.starts = 0          # JVM starts (tests)
        self.imports = 0         # imports run (tests)
        if self.cpus is None:
            log_event("cpu_sets_shared", "warning")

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
        """The data volume emptied: the database, the transaction logs, the log files, the
        configuration copy. The volume's mount point itself stays."""
        for name in SUBDIRS:
            shutil.rmtree(self._p(name), ignore_errors=True)
        shutil.rmtree(self.run_dir, ignore_errors=True)

    def write_conf(self, *, read_only: bool) -> None:
        """The baked neo4j.conf, then the memory lines; at step 5 server.databases.read_only."""
        for name in SUBDIRS:
            os.makedirs(self._p(name), mode=0o700, exist_ok=True)
        os.makedirs(self.run_dir, mode=0o700, exist_ok=True)
        with open(self.conf_template, encoding="utf-8") as handle:
            text = handle.read()
        if self.data_dir != "/slot":
            text = text.replace("=/slot/", f"={self.data_dir}/")
        if self.run_dir != RUN_DIR:
            text = text.replace(f"server.directories.run={RUN_DIR}", f"server.directories.run={self.run_dir}")
        lines = [f"server.memory.heap.initial_size={self.heap_mb}m", f"server.memory.heap.max_size={self.heap_mb}m",
                 f"server.memory.pagecache.size={self.pagecache_mb}m"]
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
                return "\nserver.databases.read_only=neo4j" in handle.read()
        except OSError:
            return False

    def has_store(self) -> bool:
        return os.path.isdir(self._p("data", "databases", "neo4j"))

    # ------------------------------------------------------------------ step 1

    def import_command(self, a: Assignment) -> list[str]:
        """neo4j-admin database import full (measured, branch 40, NSF-09): the database name
        before the file options; always one thread (left-out 24 (a))."""
        argv = [os.path.join(self.bin_dir, "neo4j-admin"), "database", "import", "full", "neo4j",
                "--threads=1", "--overwrite-destination=true", "--id-type=string", "--array-delimiter=;",
                "--ignore-empty-strings=true", f"--max-off-heap-memory={IMPORT_OFF_HEAP}",
                f"--report-file={self._p('run', 'import.report')}"]
        argv += [f"--nodes={label}={path}" for label, path in a.files("nodes")]
        argv += [f"--relationships={typ}={path}" for typ, path in a.files("relationships")]
        return self._command(argv)

    def _run_admin(self, argv: list[str], timeout: int, out_name: str) -> int | None:
        out_path = self._p("run", out_name)
        fd = os.open(out_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            process = subprocess.Popen(argv, env=dict(self._env(), HEAP_SIZE=IMPORT_HEAP), cwd=self._p("run"),
                                       stdin=subprocess.DEVNULL, stdout=fd, stderr=subprocess.STDOUT,
                                       start_new_session=True)
        finally:
            os.close(fd)
        try:
            code = process.wait(timeout)
        except subprocess.TimeoutExpired:
            _kill_group(process)
            code = None
        try:
            os.remove(out_path)
        except OSError:
            pass
        return code

    def run_import(self, a: Assignment) -> None:
        """Step 1: the import, then the initial password."""
        self.write_conf(read_only=False)
        self.imports += 1
        code = self._run_admin(self.import_command(a), IMPORT_TIMEOUT_SECONDS, "import.out")
        try:
            os.remove(self._p("run", "import.report"))
        except OSError:
            pass
        log_event("import_finished", exit_code=code)
        if code != 0:
            raise LoadError(1, "import_failed" if code is not None else "import_timeout")
        # "--" ends the options: a base64url password may start with "-", which neo4j-admin would
        # otherwise read as an option (usage text, exit 64); about one load in 64.
        code = self._run_admin([os.path.join(self.bin_dir, "neo4j-admin"), "dbms", "set-initial-password", "--",
                                a.password], 120, "password.out")
        if code != 0:
            raise LoadError(1, "set_initial_password_failed")

    # ------------------------------------------------------------------ steps 2 and 5

    def start(self, *, read_only: bool) -> None:
        """Start the server JVM ("neo4j console", as measured and accepted). Its console output
        goes to logs/ on the data volume (emptied with it)."""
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

    def stop(self, grace: int = STOP_GRACE_SECONDS) -> None:
        """SIGTERM to the JVM's process group; SIGKILL after `grace` seconds."""
        process, self.process = self.process, None
        if process is None:
            return
        if process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.wait(grace)
            except subprocess.TimeoutExpired:
                _kill_group(process)
        log_event("child_stopped", pid=process.pid, exit_code=process.returncode)

    def kill(self) -> None:
        """A run not confirmed in time: SIGKILL at once (every transaction then ends)."""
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
