"""The Neo4j server inside one steward instance: its configuration, the import, the two starts.

Neo4j listens on 127.0.0.1:7687 only (the image's neo4j.conf); only this supervisor reaches it.
Everything it writes is under the instance's data volume (SLOT_DATA_DIR, /slot): conf/, data/,
logs/; a reload deletes all three first, so nothing of an older copy stays.

The configuration is the image's file (deploy/images/neo4j-slot/neo4j.conf, as for a slot) with
four changes made here, never in the image:
  - the memory lines (heap, page cache) and db.memory.transaction.max (guard 4);
  - server.directories.plugins -> an empty folder, and the GDS procedure lists emptied: GDS is
    not loaded on a steward instance (api/neo4j-supervisor.md, section 4);
  - db.transaction.timeout = QUERY_TIMEOUT_SECONDS + RUN_MARGIN_SECONDS (guard 4, Neo4j's own stop);
  - at the second start: server.databases.read_only=neo4j (branch 40 fact 3: Community has no
    dynamic way).
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import time

BASE_CONF = "/opt/ifp/neo4j-slot/neo4j.conf"
NEO4J_ADMIN = "neo4j-admin"
NEO4J = "neo4j"
STOP_SECONDS = 30


class Neo4jFailed(Exception):
    """A step of the load sequence failed. `step` names it for the log and the status route."""

    def __init__(self, step: str, detail: str = ""):
        super().__init__(f"{step}: {detail}" if detail else step)
        self.step = step


def write_conf(base: str, target_dir: str, *, heap_mb: int, pagecache_mb: int, tx_memory_mb: int,
               timeout_seconds: int, read_only: bool, plugins_dir: str, margin_seconds: int = 5) -> str:
    """The configuration file of one start. Lines of the base whose key is set here are dropped
    (strict validation refuses a key written twice)."""
    replaced = {
        "server.directories.data": os.path.join(os.path.dirname(target_dir), "data"),
        "server.directories.logs": os.path.join(os.path.dirname(target_dir), "logs"),
        "server.directories.import": os.path.join(os.path.dirname(target_dir), "import"),
        "server.directories.plugins": plugins_dir,
        "server.memory.heap.initial_size": f"{heap_mb}m",
        "server.memory.heap.max_size": f"{heap_mb}m",
        "server.memory.pagecache.size": f"{pagecache_mb}m",
        "db.memory.transaction.max": f"{tx_memory_mb}m",
        "db.transaction.timeout": f"{timeout_seconds + margin_seconds}s",
    }
    dropped = set(replaced) | {"dbms.security.procedures.allowlist", "dbms.security.procedures.unrestricted",
                               "server.databases.read_only"}
    with open(base, encoding="utf-8") as handle:
        lines = [line.rstrip("\n") for line in handle]
    kept = [line for line in lines if line.split("=", 1)[0].strip() not in dropped]
    kept += [f"{key}={value}" for key, value in replaced.items()]
    # No plugin is loaded, so the allow-list names nothing (an empty value is refused by strict
    # validation; a name that does not exist allows nothing).
    kept.append("dbms.security.procedures.allowlist=ifp.none")
    if read_only:
        kept.append("server.databases.read_only=neo4j")
    os.makedirs(target_dir, exist_ok=True)
    path = os.path.join(target_dir, "neo4j.conf")
    with open(path + ".tmp", "w", encoding="utf-8") as handle:
        handle.write("\n".join(kept) + "\n")
    os.replace(path + ".tmp", path)
    return path


class Neo4jProcess:
    """One Neo4j server and its tools, run as child processes of the supervisor."""

    def __init__(self, data_dir: str, *, heap_mb: int, pagecache_mb: int, tx_memory_mb: int, timeout_seconds: int,
                 import_heap_mb: int, margin_seconds: int = 5, base_conf: str = BASE_CONF, neo4j_bin: str = NEO4J,
                 admin_bin: str = NEO4J_ADMIN):
        self.data_dir = data_dir
        self.conf_dir = os.path.join(data_dir, "conf")
        self.plugins_dir = os.path.join(data_dir, "no-plugins")
        self.heap_mb, self.pagecache_mb, self.tx_memory_mb = heap_mb, pagecache_mb, tx_memory_mb
        self.timeout_seconds, self.import_heap_mb, self.margin_seconds = timeout_seconds, import_heap_mb, margin_seconds
        self.base_conf, self.neo4j_bin, self.admin_bin = base_conf, neo4j_bin, admin_bin
        self.process: subprocess.Popen | None = None

    # -------------------------------------------------------------- files

    def wipe(self) -> None:
        """Delete everything of the copy before: data (and transaction logs), logs, configuration."""
        self.stop()
        for name in ("data", "logs", "conf", "import", "run"):
            shutil.rmtree(os.path.join(self.data_dir, name), ignore_errors=True)

    def _env(self) -> dict:
        os.makedirs(self.plugins_dir, exist_ok=True)
        os.makedirs(os.path.join(self.data_dir, "run"), exist_ok=True)
        env = {k: v for k, v in os.environ.items() if k in ("PATH", "JAVA_HOME", "LANG", "TZ")}
        env.update(NEO4J_CONF=self.conf_dir, HOME="/tmp", NEO4J_HOME=os.environ.get("NEO4J_HOME", "/var/lib/neo4j"))
        return env

    def configure(self, *, read_only: bool) -> None:
        write_conf(self.base_conf, self.conf_dir, heap_mb=self.heap_mb, pagecache_mb=self.pagecache_mb,
                   tx_memory_mb=self.tx_memory_mb, timeout_seconds=self.timeout_seconds, read_only=read_only,
                   plugins_dir=self.plugins_dir, margin_seconds=self.margin_seconds)

    # -------------------------------------------------------------- the steps

    def import_full(self, load_dir: str, nodes: list[tuple[str, str]], relationships: list[tuple[str, str]]) -> None:
        """Step 1: neo4j-admin database import full, one thread (fact 5), CSV sorted by id."""
        self.configure(read_only=False)
        args = [self.admin_bin, "database", "import", "full", "neo4j", "--overwrite-destination=true",
                "--id-type=string", "--array-delimiter=;", "--ignore-empty-strings=true", "--multiline-fields=true",
                "--threads=1", "--max-off-heap-memory=128m",
                f"--report-file={os.path.join(self.data_dir, 'logs', 'import.report')}"]
        args += [f"--nodes={label}={os.path.join(load_dir, name)}" for label, name in nodes]
        args += [f"--relationships={rtype}={os.path.join(load_dir, name)}" for rtype, name in relationships]
        os.makedirs(os.path.join(self.data_dir, "logs"), exist_ok=True)
        env = dict(self._env(), HEAP_SIZE=f"{self.import_heap_mb}m")
        done = subprocess.run(args, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=900, check=False)
        if done.returncode != 0:
            # The importer's output names files and lines, never a value: kept out of the log
            # anyway; the report file stays on the data volume until the next reload.
            raise Neo4jFailed("import", f"exit {done.returncode}")

    def set_password(self, password: str) -> None:
        # "--" ends the options: a base64url password may start with "-" (neo4j-admin: usage, exit 64).
        done = subprocess.run([self.admin_bin, "dbms", "set-initial-password", "--", password], env=self._env(),
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120, check=False)
        if done.returncode != 0:
            raise Neo4jFailed("password", f"exit {done.returncode}")

    def start(self, *, read_only: bool) -> None:
        self.configure(read_only=read_only)
        os.makedirs(os.path.join(self.data_dir, "logs"), exist_ok=True)
        out = open(os.path.join(self.data_dir, "logs", "console.out"), "ab")
        try:
            self.process = subprocess.Popen([self.neo4j_bin, "console"], env=self._env(), stdout=out,
                                            stderr=subprocess.STDOUT, start_new_session=True)
        finally:
            out.close()

    def alive(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def stop(self) -> None:
        if self.process is None:
            return
        if self.process.poll() is None:
            try:
                os.killpg(self.process.pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                self.process.terminate()
            try:
                self.process.wait(STOP_SECONDS)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(self.process.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    self.process.kill()
                self.process.wait(10)
        self.process = None

    def wait_until(self, ready, timeout: float) -> None:
        """Wait until ready() is true while the server runs; Neo4jFailed if it dies or is slow."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not self.alive():
                raise Neo4jFailed("start", "the server stopped")
            if ready():
                return
            time.sleep(0.5)
        raise Neo4jFailed("start", "not ready in time")
