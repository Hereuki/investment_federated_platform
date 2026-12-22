"""The Ontop child process (api/ontop-supervisor.md, section 4).

The child listens on 127.0.0.1:8080 only. Its files live in /tmp/ontop/<generation>/, mode
0600, and are deleted when it stops. The password is written to ontop.properties only.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import urllib.error
import urllib.request

from ifp_common.logging import log_event

from .assignment import GENERATED_DIR, Assignment

ONTOP_BIN = "/opt/ontop/ontop"
WORK_DIR = "/tmp/ontop"
CHILD_HOST = "127.0.0.1"
CHILD_PORT = 8080
STOP_GRACE_SECONDS = 10

PROBE = (
    'PREFIX ifp: <https://ifp.example/ontology#>\n'
    'ASK {{ ?b a ifp:Build ; ifp:buildId "{build_id}" ; ifp:buildProjection "{projection}" ;\n'
    '         ifp:buildWallScope "{wall_scope}" ; ifp:buildRegion "{region}" . }}'
)


def child_url() -> str:
    return f"http://{CHILD_HOST}:{CHILD_PORT}/sparql"


def probe_query(a: Assignment) -> str:
    # The values were checked against a strict pattern (assignment._WORD, _BUILD_ID).
    return PROBE.format(build_id=a.build_id, projection=a.projection, wall_scope=a.wall_scope, region=a.region)


def _write(path: str, text: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)


class Child:
    """One running Ontop endpoint for one generation."""

    def __init__(self, *, service: str, heap_mb: int, pool_max: int, query_timeout: int,
                 ontop_bin: str = ONTOP_BIN, work_dir: str = WORK_DIR, generated_dir: str = GENERATED_DIR):
        self.service = service
        self.heap_mb = heap_mb
        self.pool_max = pool_max
        self.query_timeout = query_timeout
        self.ontop_bin = ontop_bin
        self.work_dir = work_dir
        self.generated_dir = generated_dir
        self.process: subprocess.Popen | None = None
        self.folder: str | None = None

    def start(self, a: Assignment) -> None:
        """Write the files and start the child for a slot assignment."""
        self.stop()
        source = os.path.join(self.generated_dir, a.mapping)
        folder = os.path.join(self.work_dir, str(a.generation))
        shutil.rmtree(folder, ignore_errors=True)
        os.makedirs(folder, mode=0o700)
        self.folder = folder
        with open(os.path.join(source, "mapping.obda"), encoding="utf-8") as handle:
            mapping = handle.read().replace("__BUILD_SCHEMA__", a.db_schema)
        _write(os.path.join(folder, "mapping.obda"), mapping)
        with open(os.path.join(source, "ontology.ttl"), encoding="utf-8") as handle:
            _write(os.path.join(folder, "ontology.ttl"), handle.read())
        _write(os.path.join(folder, "ontop.properties"), "\n".join([
            f"jdbc.url=jdbc:postgresql://{a.db_host}:{a.db_port}/{a.db_name}?ApplicationName={self.service}",
            f"jdbc.user={a.db_user}",
            f"jdbc.password={a.db_password}",
            "jdbc.driver=org.postgresql.Driver",
            "jdbc.pool.initialSize=1",
            f"jdbc.pool.maxSize={self.pool_max}",
            f"ontop.query.defaultTimeout={self.query_timeout}",
            "",
        ]))
        command = [
            self.ontop_bin, "endpoint",
            f"--mapping={folder}/mapping.obda",
            f"--ontology={folder}/ontology.ttl",
            f"--properties={folder}/ontop.properties",
            f"--port={CHILD_PORT}", "--lazy", "--disable-portal-page",
        ]
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "JAVA_HOME": os.environ.get("JAVA_HOME", ""),
            "HOME": "/tmp",
            "ONTOP_JAVA_ARGS": f"-Xmx{self.heap_mb}m -Dserver.address={CHILD_HOST}",
            # Ontop's own log stays at warnings: at info and below it may print query text.
            "ONTOP_LOG_LEVEL": "warn",
        }
        self.process = subprocess.Popen(command, env=env, cwd=folder, stdin=subprocess.DEVNULL,
                                        start_new_session=True)
        log_event("child_started", generation=a.generation, build_id=a.build_id, pid=self.process.pid)

    def alive(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def stop(self) -> None:
        """SIGTERM, after 10 seconds SIGKILL; then delete the files."""
        process, self.process = self.process, None
        if process is not None and process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.wait(STOP_GRACE_SECONDS)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
            log_event("child_stopped", pid=process.pid, exit_code=process.returncode)
        if self.folder:
            shutil.rmtree(self.folder, ignore_errors=True)
            self.folder = None


def ask(query: str, timeout: float) -> bool | None:
    """Run an ASK on the child. True/False: its answer. None: no answer (not listening yet).
    Raises RuntimeError when the child answered with an error."""
    request = urllib.request.Request(
        child_url(), data=query.encode("utf-8"), method="POST",
        headers={"Content-Type": "application/sparql-query", "Accept": "application/sparql-results+json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read(65536))
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"status {error.code}") from None
    except (urllib.error.URLError, ConnectionError, TimeoutError, OSError):
        return None
    except ValueError:
        raise RuntimeError("not json") from None
    value = body.get("boolean") if isinstance(body, dict) else None
    if not isinstance(value, bool):
        raise RuntimeError("no boolean")
    return value
