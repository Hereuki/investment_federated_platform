"""ING-21 (branch 46): the steward reload trigger. Every batch that ends, whether its rows were
accepted or its file refused, sends pg_notify('ifp_steward_reload', <batch_id>) inside the
transaction that ends it; a batch that fails sends nothing. The notice reaching a steward role's
LISTEN on a real record server is ING-22, run by the steward route's L2
(services/neo4j-supervisor/steward/l2, case NSL-02).
"""

import contextlib

from app.store import STEWARD_RELOAD_CHANNEL, Writer


class FakeConnection:
    def __init__(self):
        self.statements = []
        self.depth = 0

    @contextlib.contextmanager
    def transaction(self):
        self.depth += 1
        try:
            yield
        finally:
            self.depth -= 1

    def execute(self, statement, params=None):
        self.statements.append((str(statement) if isinstance(statement, str) else "composed", params, self.depth))


def test_a_refused_file_ends_its_batch_with_the_notice():
    connection = FakeConnection()
    writer = Writer(connection)
    writer.refuse_file([b'{"a": 1}'], batch_id="bat_" + "1" * 32, product="ref.issuers", target_table="rec.issuer",
                       reason="ifp:schema_changed", detail="x")
    notices = [s for s in connection.statements if s[0].startswith("SELECT pg_notify")]
    assert notices == [("SELECT pg_notify(%s, %s)", (STEWARD_RELOAD_CHANNEL, "bat_" + "1" * 32), 1)]
    update = [i for i, s in enumerate(connection.statements) if s[0].startswith("UPDATE ctl.ingest_batch")]
    assert update and connection.statements.index(notices[0]) > update[0], "after the batch row, same transaction"


def test_the_channel_name():
    assert STEWARD_RELOAD_CHANNEL == "ifp_steward_reload"


def test_a_failed_batch_sends_nothing():
    connection = FakeConnection()
    Writer(connection).fail_batch("bat_" + "2" * 32, finished=None)
    assert not any(s[0].startswith("SELECT pg_notify") for s in connection.statements)
