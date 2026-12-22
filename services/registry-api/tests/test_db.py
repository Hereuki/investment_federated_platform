"""app.db.Database without a server: what happens around a connection that cannot be made."""

import asyncio
import types

import psycopg
import pytest

from ifp_common.errors import IfpError

from app import db


class Connection:
    """As much of a psycopg connection as Database uses."""

    def __init__(self):
        self.closed = False
        self.broken = False  # the server is gone, and this side does not know yet
        self.statements: list[str] = []
        self.info = types.SimpleNamespace(transaction_status=psycopg.pq.TransactionStatus.IDLE)

    async def execute(self, statement, *args):
        if self.broken:
            raise psycopg.OperationalError("the server closed the connection")
        self.statements.append(statement)

    async def close(self):
        self.closed = True


class Server:
    """A connect function that can be told to fail, and counts its calls."""

    def __init__(self):
        self.up = True
        self.hangs = False
        self.attempts = 0
        self.connections: list[Connection] = []

    async def connect(self):
        self.attempts += 1
        if self.hangs:
            await asyncio.sleep(3600)
        if not self.up:
            raise psycopg.OperationalError("connection refused; password=never-shown")
        self.connections.append(Connection())
        return self.connections[-1]


@pytest.fixture
def now(monkeypatch):
    moment = types.SimpleNamespace(value=1000.0)
    monkeypatch.setattr(db, "_monotonic", lambda: moment.value)
    return moment


async def _use(database: db.Database) -> None:
    async with database.transaction() as conn:
        await conn.execute("SELECT 1")


def _code_of(database: db.Database) -> tuple[int, str]:
    with pytest.raises(IfpError) as refused:
        asyncio.run(_use(database))
    assert "never-shown" not in refused.value.message and "refused" not in refused.value.message
    return refused.value.status, refused.value.code


def test_a_connection_is_kept_and_used_again(now):
    server = Server()
    database = db.Database(server.connect)
    asyncio.run(_use(database))
    asyncio.run(_use(database))
    assert server.attempts == 1
    assert server.connections[0].statements == ["BEGIN", "SELECT 1", "COMMIT"] * 2


def test_a_database_that_cannot_be_reached_is_registry_api_unavailable(now, capsys):
    server = Server()
    server.up = False
    database = db.Database(server.connect)
    assert _code_of(database) == (503, "registry_api_unavailable")
    assert "never-shown" not in capsys.readouterr().out  # the log line holds no message of the driver


def test_after_a_failed_attempt_the_next_calls_are_refused_at_once_without_a_new_attempt(now):
    server = Server()
    server.up = False
    database = db.Database(server.connect)
    assert _code_of(database) == (503, "registry_api_unavailable")
    assert server.attempts == 1
    for _ in range(5):
        assert _code_of(database) == (503, "registry_api_unavailable")
    assert server.attempts == 1  # no further attempt inside the waiting time
    now.value += db.RETRY_AFTER_SECONDS + 0.01
    assert _code_of(database) == (503, "registry_api_unavailable")
    assert server.attempts == 2


def test_the_service_goes_on_by_itself_when_the_database_is_back(now):
    server = Server()
    server.up = False
    database = db.Database(server.connect)
    assert _code_of(database) == (503, "registry_api_unavailable")
    server.up = True
    assert _code_of(database) == (503, "registry_api_unavailable")  # still inside the waiting time
    now.value += db.RETRY_AFTER_SECONDS + 0.01
    asyncio.run(_use(database))
    assert server.attempts == 2 and server.connections[0].statements == ["BEGIN", "SELECT 1", "COMMIT"]


def test_a_connection_attempt_that_does_not_end_is_given_up(now, monkeypatch):
    monkeypatch.setattr(db, "CONNECT_TIMEOUT_SECONDS", 0.05)
    server = Server()
    server.hangs = True
    database = db.Database(server.connect)
    assert _code_of(database) == (503, "registry_api_unavailable")
    assert server.attempts == 1


def test_a_refusal_inside_the_block_rolls_back_and_keeps_the_connection(now):
    server = Server()
    database = db.Database(server.connect)

    async def refused():
        async with database.transaction() as conn:
            await conn.execute("UPDATE something")
            raise IfpError(503, "audit_unavailable", "The audit trail cannot be written at the moment.")

    with pytest.raises(IfpError) as error:
        asyncio.run(refused())
    assert error.value.code == "audit_unavailable"
    assert server.connections[0].statements == ["BEGIN", "UPDATE something", "ROLLBACK"]
    asyncio.run(_use(database))
    assert server.attempts == 1  # the same connection again


def test_a_lost_connection_does_not_start_the_waiting_time(now):
    """Only a failed attempt to connect starts it: a lock or statement time limit, or one
    connection that broke, must not refuse the calls that follow."""
    server = Server()
    database = db.Database(server.connect)

    async def breaks():
        async with database.transaction():
            raise psycopg.OperationalError("lock timeout")

    with pytest.raises(IfpError) as error:
        asyncio.run(breaks())
    assert error.value.code == "registry_api_unavailable"
    asyncio.run(_use(database))
    assert server.attempts == 2


def test_a_read_is_one_snapshot_that_cannot_write(now):
    server = Server()
    database = db.Database(server.connect)

    async def read():
        async with database.transaction(read_only=True) as conn:
            await conn.execute("SELECT 1")

    asyncio.run(read())
    assert server.connections[0].statements[0] == "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY"


def test_a_kept_connection_that_the_server_closed_is_replaced_and_the_call_is_served(now):
    """A database restart: the kept connections are dead and look alive. The first call after
    it is served on a new connection, not refused."""
    server = Server()
    database = db.Database(server.connect)
    asyncio.run(_use(database))
    server.connections[0].broken = True
    asyncio.run(_use(database))
    assert server.attempts == 2 and server.connections[0].closed
    assert server.connections[1].statements == ["BEGIN", "SELECT 1", "COMMIT"]


def test_a_kept_connection_that_broke_while_the_database_is_away_is_registry_api_unavailable(now):
    server = Server()
    database = db.Database(server.connect)
    asyncio.run(_use(database))
    server.connections[0].broken = True
    server.up = False
    assert _code_of(database) == (503, "registry_api_unavailable")
    assert server.attempts == 2
