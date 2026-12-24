"""Network probes: does a name resolve, can a connection be opened. Standard library only.

A connection that is refused still proves a route (the packet reached the host), so only
"no-route", "timeout" and "no-name" count as blocked.
"""

from __future__ import annotations

import concurrent.futures
import errno
import socket

BLOCKED = ("no-name", "no-route", "timeout")


def resolve(name: str) -> list[str]:
    try:
        infos = socket.getaddrinfo(name, None, socket.AF_INET, socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError, OSError):
        return []
    return sorted({info[4][0] for info in infos})


def connect(address: str, port: int, timeout: float = 1.5) -> str:
    """connected | refused | no-route | timeout, for one IPv4 address."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect((address, port))
        return "connected"
    except ConnectionRefusedError:
        return "refused"
    except socket.timeout:
        return "timeout"
    except OSError as exc:
        if exc.errno in (errno.ECONNREFUSED,):
            return "refused"
        return "no-route"
    finally:
        sock.close()


def probe(name: str, port: int, timeout: float = 1.5) -> str:
    """no-name, or the first result of connect() over the addresses of the name."""
    addresses = resolve(name)
    if not addresses:
        return "no-name"
    results = [connect(a, port, timeout) for a in addresses]
    for wanted in ("connected", "refused"):
        if wanted in results:
            return wanted
    return results[0]


def many(function, items, workers: int = 32) -> list:
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(function, items))
