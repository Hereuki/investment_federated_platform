"""Network probe for the skeleton checks. Standard library only.

It runs in a container that shares the network view of one platform container
(tests/skeleton/compose.yaml): it sees the names and routes that container sees.

    docker compose -f tests/skeleton/compose.yaml up --build
    docker compose -f tests/skeleton/compose.yaml run --rm from-agent-eu deny=10.78.11.2:5432

An expectation is "allow=<host>:<port>" or "deny=<host>:<port>". The host is a service name
or an IP address.

- allow: the name must resolve and the port must accept a TCP connection.
- deny:  the connection must NOT open. A name that does not resolve, an unreachable network,
         a refused connection and a time-out all count as "closed". The line says which one
         it was. A misspelt name would also "not resolve": tests/skeleton/check.sh therefore
         checks that every name asked for is a service of the platform.

One line is printed per expectation. The exit code is 0 when every expectation holds,
1 otherwise. Nothing is sent to the other side but the TCP handshake.
"""

import socket
import sys

TIMEOUT_SECONDS = 3


def try_connect(host: str, port: int) -> tuple[bool, str]:
    """(opened, how it ended)."""
    try:
        socket.create_connection((host, port), TIMEOUT_SECONDS).close()
        return True, "connected"
    except socket.gaierror:
        return False, "name does not resolve"
    except TimeoutError:
        return False, "no answer (time-out)"
    except ConnectionRefusedError:
        return False, "connection refused"
    except OSError as error:
        return False, error.strerror or type(error).__name__


def main(arguments: list[str]) -> int:
    if not arguments:
        print("usage: netprobe.py allow=<host>:<port> deny=<host>:<port> ...")
        return 2
    wrong = 0
    for argument in arguments:
        expect, _, target = argument.partition("=")
        host, _, port = target.rpartition(":")
        if expect not in ("allow", "deny") or not host or not port.isdigit():
            print(f"FAIL  cannot read the expectation {argument!r}")
            wrong += 1
            continue
        opened, how = try_connect(host, int(port))
        holds = opened if expect == "allow" else not opened
        wrong += 0 if holds else 1
        print(f"{'ok  ' if holds else 'FAIL'}  {expect:5} {target:34} {how}")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
