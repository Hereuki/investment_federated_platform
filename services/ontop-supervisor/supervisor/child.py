"""The Ontop child process (api/ontop-supervisor.md, section 4).

The child listens on 127.0.0.1:8080 only (-Dserver.address=127.0.0.1). Its files live in
/tmp/ontop/<generation>/, mode 0600 in a folder of mode 0700, and are deleted when it stops.
The password is written to ontop.properties only, never to a log or a command line.

The child gets a clean environment: nothing of the supervisor's (no ONTOP_DEV_MODE, no
password, no ONTOP_DB_* override) reaches it. Development mode stays off.
"""

from __future__ import annotations

import dataclasses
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
SCHEMA_TOKEN = "__BUILD_SCHEMA__"
# Ontop's own log stays at warnings: at info and below it may print query text.
CHILD_LOG_LEVEL = "warn"

SLOT_PROBE = (
    "PREFIX ifp: <https://ifp.example/ontology#>\n"
    'ASK {{ ?b a ifp:Build ; ifp:buildId "{build_id}" ; ifp:buildProjection "{projection}" ;\n'
    '         ifp:buildWallScope "{wall_scope}" ; ifp:buildRegion "{region}" . }}'
)
STEWARD_PROBE = "ASK { ?s ?p ?o }"


@dataclasses.dataclass(frozen=True)
class Target:
    """What one child serves: a slot's build, or the steward views of the record database."""

    generation: int
    mapping_dir: str                # a folder of generated/ontop/
    schema: str | None              # replaces __BUILD_SCHEMA__ in the mapping (slot mode)
    lenses: bool                    # steward modes load lenses.json
    jdbc_url: str
    user: str
    password: str = dataclasses.field(repr=False)
    probe: str = STEWARD_PROBE
    build_id: str | None = None


def slot_target(a: Assignment, *, service: str, generated_dir: str = GENERATED_DIR) -> Target:
    # The values of the probe were checked against strict patterns (assignment._WORD, _BUILD_ID).
    probe = SLOT_PROBE.format(build_id=a.build_id, projection=a.projection, wall_scope=a.wall_scope, region=a.region)
    return Target(
        generation=a.generation, mapping_dir=os.path.join(generated_dir, a.mapping), schema=a.db_schema,
        lenses=False, jdbc_url=f"jdbc:postgresql://{a.db_host}:{a.db_port}/{a.db_name}?ApplicationName={service}",
        user=a.db_user, password=a.db_password, probe=probe, build_id=a.build_id,
    )


def steward_target(*, service: str, host: str, port: int, name: str, user: str, password: str,
                   generated_dir: str = GENERATED_DIR) -> Target:
    return Target(
        generation=1, mapping_dir=os.path.join(generated_dir, "steward"), schema=None, lenses=True,
        jdbc_url=f"jdbc:postgresql://{host}:{port}/{name}?ApplicationName={service}",
        user=user, password=password, probe=STEWARD_PROBE,
    )


def _write(path: str, text: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as handle:
        return handle.read()


class Child:
    """One running Ontop endpoint for one generation."""

    def __init__(self, *, heap_mb: int, pool_max: int, query_timeout: int, ontop_bin: str = ONTOP_BIN,
                 work_dir: str = WORK_DIR, port: int = CHILD_PORT):
        self.heap_mb = heap_mb
        self.pool_max = pool_max
        self.query_timeout = query_timeout
        self.ontop_bin = ontop_bin
        self.work_dir = work_dir
        self.port = port
        self.process: subprocess.Popen | None = None
        self.folder: str | None = None
        self.starts = 0  # how many children were started (tests)

    @property
    def url(self) -> str:
        return f"http://{CHILD_HOST}:{self.port}/sparql"

    def files(self, target: Target) -> dict[str, str]:
        """The files of section 4, as name -> text."""
        mapping = _read(os.path.join(target.mapping_dir, "mapping.obda"))
        if target.schema is not None:
            mapping = mapping.replace(SCHEMA_TOKEN, target.schema)
        out = {
            "mapping.obda": mapping,
            "ontology.ttl": _read(os.path.join(target.mapping_dir, "ontology.ttl")),
            "ontop.properties": "\n".join([
                f"jdbc.url={target.jdbc_url}",
                f"jdbc.user={target.user}",
                f"jdbc.password={target.password}",
                "jdbc.driver=org.postgresql.Driver",
                "jdbc.pool.initialSize=1",
                f"jdbc.pool.maxSize={self.pool_max}",
                f"ontop.query.defaultTimeout={self.query_timeout}",
                "",
            ]),
        }
        if target.lenses:
            out["lenses.json"] = _read(os.path.join(target.mapping_dir, "lenses.json"))
        return out

    def command(self, folder: str, target: Target) -> list[str]:
        command = [
            self.ontop_bin, "endpoint",
            f"--mapping={folder}/mapping.obda",
            f"--ontology={folder}/ontology.ttl",
            f"--properties={folder}/ontop.properties",
            f"--port={self.port}", "--lazy", "--disable-portal-page",
        ]
        if target.lenses:
            command.append(f"--lenses={folder}/lenses.json")
        return command

    def start(self, target: Target) -> None:
        """Write the files and start the child. Any running child is stopped first."""
        self.stop()
        os.makedirs(self.work_dir, mode=0o700, exist_ok=True)
        folder = os.path.join(self.work_dir, str(target.generation))
        shutil.rmtree(folder, ignore_errors=True)
        os.makedirs(folder, mode=0o700)
        self.folder = folder
        for name, text in self.files(target).items():
            _write(os.path.join(folder, name), text)
        env = {
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "JAVA_HOME": os.environ.get("JAVA_HOME", ""),
            "HOME": "/tmp",
            "LANG": "C.UTF-8",
            "ONTOP_JAVA_ARGS": f"-Xmx{self.heap_mb}m -Dserver.address={CHILD_HOST}",
            "ONTOP_LOG_LEVEL": CHILD_LOG_LEVEL,
        }
        # Ontop's own output goes to a file next to its other files (deleted with them), not to
        # the container log: its messages may hold SQL.
        log_fd = os.open(os.path.join(folder, "child.log"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            self.process = subprocess.Popen(
                self.command(folder, target), env=env, cwd=folder, stdin=subprocess.DEVNULL,
                stdout=log_fd, stderr=subprocess.STDOUT, start_new_session=True,
            )
        finally:
            os.close(log_fd)
        self.starts += 1
        log_event("child_started", generation=target.generation, build_id=target.build_id, pid=self.process.pid)

    def alive(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def exit_code(self) -> int | None:
        return None if self.process is None else self.process.poll()

    def stop(self) -> None:
        """SIGTERM to the child's process group, after 10 seconds SIGKILL; then delete the files."""
        process, self.process = self.process, None
        if process is not None:
            if process.poll() is None:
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

    def ask(self, query: str, timeout: float) -> bool | None:
        """Run an ASK on the child. True/False: its answer. None: no answer (not listening yet).
        Raises RuntimeError when the child answered with an error."""
        request = urllib.request.Request(
            self.url, data=query.encode("utf-8"), method="POST",
            headers={"Content-Type": "application/sparql-query", "Accept": "application/sparql-results+json"},
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never a proxy
        try:
            with opener.open(request, timeout=timeout) as response:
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
