"""Settings of llm-egress: environment variables only.

Names, defaults and rules: docs/contracts/api/llm-egress.md, section 3, and
docs/contracts/topology.yaml, service llm-egress-<cell>.

A missing or wrong common setting stops the start with exit code 1 and a plain message.
An empty or malformed EGRESS_ALLOW stops it with exit code 2 and the log event
"egress.config_invalid": a proxy that does not know its one destination must not run.
"""

import os
import re
import sys

from pydantic import Field, field_validator

from ifp_common import settings as ifp_settings
from ifp_common.logging import log_event
from ifp_common.settings import BaseSettings

IFP_SERVICE = "llm-egress"
EXIT_CONFIG_INVALID = 2

_DNS_NAME = re.compile(r"^(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$")
_IPV4 = re.compile(r"^(25[0-5]|2[0-4]\d|1?\d?\d)(\.(25[0-5]|2[0-4]\d|1?\d?\d)){3}$")


class AllowError(ValueError):
    """EGRESS_ALLOW is not exactly one host:port pair."""


def parse_allow(value: str) -> tuple[str, int]:
    """The one permitted destination as (host, port). Refuses anything else: no pair, two
    pairs, a wildcard, a scheme, a path, an upper-case letter, a port out of range."""
    if value != value.strip() or not value:
        raise AllowError("is empty or has spaces around it")
    host, separator, port = value.rpartition(":")
    if not separator or not host or not port:
        raise AllowError("must be written host:port")
    if not port.isascii() or not port.isdigit() or not 1 <= int(port) <= 65535:
        raise AllowError("the port must be a number from 1 to 65535")
    if not (_DNS_NAME.match(host) or _IPV4.match(host)):
        raise AllowError("the host must be one DNS name in lower case (no wildcard, no address with a path)")
    return host, int(port)


class Settings(BaseSettings):
    # EGRESS_ALLOW: The one host and port the proxy lets through, written host:port.
    egress_allow: str = "api.anthropic.com:443"
    # EGRESS_CONNECT_TIMEOUT_SECONDS: time allowed to reach the destination. Not used by the stub.
    egress_connect_timeout_seconds: int = Field(default=10, ge=1)
    # EGRESS_IDLE_TIMEOUT_SECONDS: a silent tunnel is closed after this long. Not used by the stub.
    egress_idle_timeout_seconds: int = Field(default=300, ge=1)
    # EGRESS_MAX_CONNECTIONS: open connections at one time. Not used by the stub.
    egress_max_connections: int = Field(default=32, ge=1)

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value


def load_settings() -> Settings:
    settings = ifp_settings.load(Settings)
    # An EGRESS_ALLOW that is set but empty is not "use the default": it is a broken setting.
    given = os.environ.get("EGRESS_ALLOW")
    value = settings.egress_allow if given is None else given
    try:
        parse_allow(value)
    except AllowError as error:
        log_event("egress.config_invalid", "error", setting="EGRESS_ALLOW")
        print(
            f"llm-egress cannot start: EGRESS_ALLOW {error}. It names the one destination the proxy "
            "lets through, for example api.anthropic.com:443.",
            file=sys.stderr, flush=True,
        )
        raise SystemExit(EXIT_CONFIG_INVALID) from None
    return settings
