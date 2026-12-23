"""llm-egress: the one way out of a cell (docs/contracts/api/llm-egress.md).

A small asyncio server, not a FastAPI application: a web framework cannot answer CONNECT. It
listens on port 8000, lets llm-gateway-<cell> reach the one host and port of EGRESS_ALLOW and
refuses every other destination (app.proxy).

Started with: python -m app.main
Exit codes: 0 on SIGTERM or SIGINT; 2 for an EGRESS_ALLOW that is not one host:port pair
(log event egress.config_invalid); 1 for another missing or wrong setting.

Importing this module starts nothing: main() reads the settings and serves.
"""

from __future__ import annotations

import asyncio
import signal
import sys

from ifp_common.logging import log_event, setup_logging

from app.config import load_settings, parse_allow
from app.proxy import MAX_HEAD_BYTES, Proxy

HOST = "0.0.0.0"
PORT = 8000


def make_proxy(settings) -> Proxy:
    host, port = parse_allow(settings.egress_allow)
    return Proxy(allow_host=host, allow_port=port, connect_timeout=settings.egress_connect_timeout_seconds,
                 idle_timeout=settings.egress_idle_timeout_seconds,
                 max_connections=settings.egress_max_connections, cell=settings.ifp_cell)


async def serve(proxy: Proxy, host: str = HOST, port: int = PORT, stop: asyncio.Event | None = None) -> None:
    """Serve until `stop` is set (or SIGTERM / SIGINT when it is None), then close every open
    connection and return."""
    stop = stop or asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(signum, stop.set)
        except (NotImplementedError, RuntimeError):  # pragma: no cover - not the main thread
            pass
    server = await asyncio.start_server(proxy.handle, host, port, limit=MAX_HEAD_BYTES)
    log_event("service.started", allow_port=proxy.allow_port, max_connections=proxy.max_connections)
    try:
        await stop.wait()
    finally:
        server.close()
        for task in list(proxy.tasks):
            task.cancel()
        await asyncio.gather(*list(proxy.tasks), return_exceptions=True)
        await server.wait_closed()
        log_event("service.stopped")


def main() -> int:
    settings = load_settings()  # exit code 2 (EGRESS_ALLOW) or 1 (another setting) on a broken setting
    setup_logging()
    asyncio.run(serve(make_proxy(settings)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
