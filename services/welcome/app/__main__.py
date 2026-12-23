"""welcome: the last job of a start. Run with: python -m app

Contract: docs/contracts/api/jobs.md, section 6, and docs/contracts/demo-world.md, section 9.

It waits until the three doors answer (at most WELCOME_TIMEOUT_SECONDS), then prints the
banner: the addresses, every demo login, the build status of each cell and the model routes.
If a door never answers, the banner is still printed, with a WARNING as its first line.

The banner is the only thing written to stdout, in one write. The JSON log lines go to stderr.

Exit codes: 0 the banner was printed (with or without the warning); 1 a setting is missing or
wrong (message of ifp_common.settings), which the Compose files never cause.
"""

from __future__ import annotations

import sys
import urllib.parse

from ifp_common import settings as ifp_settings
from ifp_common.logging import log_event, setup_logging
from ifp_common.settings import BaseSettings
from pydantic import field_validator

from app import banner, probe, status, users

IFP_SERVICE = "welcome"
STATUS_FILES = {"eu": "/status/eu/first-builds.json", "us": "/status/us/first-builds.json"}


class Settings(BaseSettings):
    # WELCOME_PROBE_EU / _US / _SIGNIN: the addresses polled until they answer with HTTP 200.
    welcome_probe_eu: str = "http://edge:8080/api/readyz"
    welcome_probe_us: str = "http://edge:8081/api/readyz"
    welcome_probe_signin: str = "http://edge:8082/realms/ifp/.well-known/openid-configuration"
    # WELCOME_TIMEOUT_SECONDS: the longest time to wait for the doors.
    welcome_timeout_seconds: int = 1200
    # WELCOME_POLL_SECONDS: the pause between two rounds of asking the doors.
    welcome_poll_seconds: int = probe.POLL_SECONDS
    # WELCOME_HOSTED_ROUTE: "on" when a key for the hosted model was given at start, else empty.
    # The key itself never reaches this job.
    welcome_hosted_route: str = ""
    # WELCOME_LOCAL_ROUTE: the backend of the gateways' local route, as Compose starts it
    # (${IFP_LOCAL_ROUTE:-llama}): "llama" (the local model) or "stub" (fixed stand-in answers).
    welcome_local_route: str = "llama"

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value

    @field_validator("welcome_probe_eu", "welcome_probe_us", "welcome_probe_signin")
    @classmethod
    def _is_a_plain_http_address(cls, value: str) -> str:
        parts = urllib.parse.urlsplit(value)
        if parts.scheme != "http" or not parts.hostname or parts.username or parts.password:
            raise ValueError("must be an http address inside the Compose network")
        return value

    @field_validator("welcome_timeout_seconds")
    @classmethod
    def _timeout_in_range(cls, value: int) -> int:
        if not 0 <= value <= 86_400:
            raise ValueError("must be a whole number of seconds from 0 to 86400")
        return value

    @field_validator("welcome_poll_seconds")
    @classmethod
    def _pause_in_range(cls, value: int) -> int:
        if not 1 <= value <= 600:
            raise ValueError("must be a whole number of seconds from 1 to 600")
        return value

    @field_validator("welcome_hosted_route")
    @classmethod
    def _on_or_empty(cls, value: str) -> str:
        if value not in ("", "on"):
            raise ValueError('must be "on" or empty')
        return value

    @field_validator("welcome_local_route")
    @classmethod
    def _llama_or_stub(cls, value: str) -> str:
        if value not in ("llama", "stub"):
            raise ValueError('must be "llama" or "stub"')
        return value


PORTAL_OF_CELL = {"eu": "EU portal", "us": "US portal"}


def run(settings: Settings, *, status_files: dict[str, str] = STATUS_FILES, users_file: str = users.USERS_FILE,
        scopes_file: str = users.SCOPES_FILE, realm_file: str = users.REALM_FILE, out=None,
        **wait_options) -> int:
    out = out if out is not None else sys.stdout
    people = users.load_users(users_file, scopes_file, realm_file)
    doors = {
        "EU portal": settings.welcome_probe_eu,
        "US portal": settings.welcome_probe_us,
        "Sign-in": settings.welcome_probe_signin,
    }
    log_event("waiting", doors=len(doors), timeout_seconds=settings.welcome_timeout_seconds)
    options = {
        "poll_seconds": settings.welcome_poll_seconds,
        "report": lambda waiting, seconds: log_event("still_waiting", waiting_for=waiting, seconds=seconds),
    }
    options.update(wait_options)
    not_ready, answers = probe.wait_for_doors(doors, settings.welcome_timeout_seconds, **options)
    # The local model of a cell is ready when the last answer of its portal says so.
    local_model_not_ready = [
        cell for cell, door in PORTAL_OF_CELL.items()
        if ((answers.get(door) or {}).get("checks") or {}).get("local_model") is not True
    ]
    cells = [status.read_builds(cell, path) for cell, path in status_files.items()]
    log_event(
        "banner",
        "warning" if not_ready else "info",
        not_ready=not_ready,
        users=len(people),
        hosted_route=settings.welcome_hosted_route == "on",
        local_route=settings.welcome_local_route,
        local_model_not_ready=local_model_not_ready,
        **{f"{builds.cell}_live": builds.live if builds.known else None for builds in cells},
        # The reason of each failed build (the registry's code), for whoever reads the log
        # lines; the banner names the failed builds.
        failed_builds=[f"{builds.cell.upper()} {reason}" for builds in cells for reason in builds.failure_reasons],
    )
    text = banner.render(
        people,
        cells,
        hosted_route=settings.welcome_hosted_route == "on",
        not_ready=not_ready,
        waited_seconds=settings.welcome_timeout_seconds,
        local_model_not_ready=local_model_not_ready,
        local_route=settings.welcome_local_route,
    )
    out.write(text)  # one write: the banner is not mixed with anything else
    out.flush()
    return 0


def main() -> int:
    # The log lines of ifp_common go to sys.stdout. Here stdout belongs to the banner alone,
    # so the logs are pointed at stderr before the first line is written.
    banner_out = sys.stdout
    sys.stdout = sys.stderr
    settings = ifp_settings.load(Settings)
    setup_logging()
    return run(settings, out=banner_out)


if __name__ == "__main__":
    sys.exit(main())
