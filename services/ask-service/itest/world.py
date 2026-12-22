"""The planted values the fakes answer with (docs/contracts/demo-world.md, 4 and 7.3)."""

import datetime

BUILD_ID = "b_" + "5d" * 16
MANIFEST = "sha256:" + "1f" * 32
VERSIONS = {"contract": "1.0.0", "ontology": "1.0.0", "mapping": "sha256:" + "aa" * 32,
            "policy": "sha256:" + "bb" * 32, "release": "sha256:" + "cc" * 32}
# Projections with a live standing build per wall scope (the slice needs eu-m001 / risk).
LIVE = {"eu-m001": ["risk", "client", "trading"], "eu-m002": ["risk", "client"], "eu-public": ["research", "ops"]}
FACTOR_NAMES = {"VALUE": "Value", "MOMENTUM": "Momentum", "SIZE": "Size", "QUALITY": "Quality",
                "LOWVOL": "Low Volatility", "GROWTH": "Growth", "CARRY": "Carry", "TERM": "Term"}
# PRT-<R>-M001: factor, value on 2026-12-11, value on 2026-12-18, weekly change; place by size of change.
CHANGES_M001 = [("MOMENTUM", "-0.19", "-0.31", "-0.12"), ("SIZE", "0.10", "0.18", "0.08"),
                ("VALUE", "0.37", "0.42", "0.05"), ("GROWTH", "0.13", "0.09", "-0.04"),
                ("QUALITY", "0.04", "0.07", "0.03"), ("LOWVOL", "-0.03", "-0.05", "-0.02"),
                ("CARRY", "0.02", "0.03", "0.01"), ("TERM", "-0.02", "-0.02", "0.00")]


def published_at() -> str:
    """The view was published an hour ago (fresh enough for max_build_age_hours 168)."""
    at = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0) - datetime.timedelta(hours=1)
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")
