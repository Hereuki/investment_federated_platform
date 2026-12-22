"""Database session, schema ses: migrations at start, rows of ses.session."""

from __future__ import annotations

import psycopg
from psycopg.rows import dict_row

from ifp_common.errors import IfpError
from ifp_common.migrate import apply_migrations

MIGRATIONS = "/app/migrations"
LOCK_KEY = 7203


def migrate(settings) -> list:
    return apply_migrations(
        host=settings.platform_db_host, port=settings.platform_db_port, dbname=settings.db_name,
        user="session_owner", password=settings.ifp_pw_session_owner.get_secret_value(),
        folder=MIGRATIONS, lock_key=LOCK_KEY, schema="ses",
    )


async def connect(settings) -> psycopg.AsyncConnection:
    try:
        return await psycopg.AsyncConnection.connect(
            host=settings.platform_db_host, port=settings.platform_db_port, dbname=settings.db_name,
            user="session_app", password=settings.ifp_pw_session_app.get_secret_value(),
            connect_timeout=5, row_factory=dict_row, application_name="session-service",
        )
    except psycopg.Error:
        raise IfpError(503, "platform_db_unavailable", "The platform database cannot be reached.") from None


INSERT = """
INSERT INTO ses.session (sid, kind, sub, agent, projection, contract, holder, wall_scope, all_walls,
    purpose, run_id, conversation_id, turn_id, approval_id, policy_decision_id, issued_at, expires_at)
VALUES (%(sid)s, %(kind)s, %(sub)s, %(agent)s, %(projection)s, %(contract)s, %(holder)s, %(wall_scope)s,
    %(all_walls)s, %(purpose)s, %(run_id)s, %(conversation_id)s, %(turn_id)s, NULL, %(pdi)s,
    to_timestamp(%(iat)s), to_timestamp(%(exp)s))
"""

STATE = """
SELECT sid, kind, expires_at, closed_at, close_reason,
       (closed_at IS NULL AND expires_at > now()) AS open
FROM ses.session WHERE sid = %s
"""

CLOSE = """
UPDATE ses.session SET closed_at = now(), close_reason = %s
WHERE sid = %s AND closed_at IS NULL
RETURNING sid
"""
