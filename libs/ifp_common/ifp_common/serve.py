"""The start of every in-house HTTP service: python -m ifp_common.serve app.main:app

Why not the command `uvicorn`: after its clean shutdown Uvicorn puts back the signal handlers it
found and sends itself the signal again. With Python's default handler the process then ends as
"killed by SIGTERM" (exit code 143), although nothing went wrong. A stop of the platform must
look clean: exit code 0 after the application's own shutdown code has run.

serve() sets its own SIGTERM handler first. Uvicorn finds it, shuts down, puts it back and sends
the signal again; the handler ends the process with exit code 0.

    python -m ifp_common.serve app.main:app
    python -m ifp_common.serve portal.asgi:application --lifespan off
"""

from __future__ import annotations

import argparse
import signal
import sys
from types import FrameType

import uvicorn

HOST = "0.0.0.0"
PORT = 8000


def _clean_exit(signum: int, frame: FrameType | None) -> None:
    sys.exit(0)


def serve(application: str, *, host: str = HOST, port: int = PORT, lifespan: str = "auto") -> None:
    """Serve the ASGI application named as "module:attribute" until SIGTERM; then exit code 0.

    No access log and no Server header, as every in-house service is started.
    A start that fails ends with Uvicorn's own exit code (3) or with the error of the import.
    """
    signal.signal(signal.SIGTERM, _clean_exit)
    uvicorn.run(
        application,
        host=host,
        port=port,
        access_log=False,
        server_header=False,
        lifespan=lifespan,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m ifp_common.serve",
        description="Serve an ASGI application; end with exit code 0 on SIGTERM.",
    )
    parser.add_argument("application", help='the application as "module:attribute", for example app.main:app')
    parser.add_argument("--host", default=HOST)
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--lifespan", choices=("auto", "on", "off"), default="auto")
    args = parser.parse_args(argv)
    serve(args.application, host=args.host, port=args.port, lifespan=args.lifespan)
    return 0


if __name__ == "__main__":
    sys.exit(main())
