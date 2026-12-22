"""The manifest a publish carries (data-model.md, 3.4; api/registry-api.md, 5.11).

The manifest is the builder's report that the publish tests passed: its "built_at" is the
moment they passed. check_manifest() decides whether a manifest may make a build live.

  422 validation_failed    the document does not have the shape of a manifest
  422 manifest_mismatch    it is a manifest, but not the one of this build: another build,
                           projection, wall scope, wall set, region, kind or time pair; a hash
                           that is not the hash of the document; publish tests that did not
                           pass; a "built_at" before the build was claimed or in the future;
                           for a rollback, a manifest other than the one stored
  422 row_cap_exceeded     the manifest counts more rows than the platform allows in one
                           build (caps.build_row_cap of the policy data)

The row cap is decided by the builder with the policy engine, before and while it builds
(api/projection-builder.md). The check here is the last one before a build answers questions:
a build that the builder should never have finished does not go live.
"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import re
from dataclasses import dataclass

from ifp_common.envelope import canonical_json
from ifp_common.errors import VALIDATION_FAILED_MESSAGE, IfpError

from app.views import parse_date, parse_timestamp

MISMATCH_MESSAGE = "The manifest does not belong to this build, or does not report passed publish tests."
ROW_CAP_MESSAGE = "The build holds more rows than the row cap of the platform (caps.build_row_cap) allows."
# The tables whose rows count towards the cap (data-model.md, 3.3).
CAPPED_TABLE_PREFIXES = ("n_", "e_", "d_", "reach_")
CAPPED_TABLES = ("chunk", "tick_slice")
CLOCK_LEEWAY = datetime.timedelta(seconds=5)
MAX_MANIFEST_BYTES = 256 * 1024
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_PRODUCT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
PUBLISH_TEST_MODE_OF_KIND = {"standing": "full", "requested": "structural"}


@dataclass(frozen=True)
class ManifestFacts:
    """What the registry row takes from a checked manifest."""

    as_of: datetime.date
    known_at: datetime.datetime
    cutoff: datetime.datetime
    synthetic: bool
    resident: bool
    items_outside_view: int
    sources_left_out: list[str]
    published_at: datetime.datetime


def _invalid() -> IfpError:
    return IfpError(422, "validation_failed", VALIDATION_FAILED_MESSAGE)


def _mismatch() -> IfpError:
    return IfpError(422, "manifest_mismatch", MISMATCH_MESSAGE)


def _count(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise _invalid()
    return value


def _text(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise _invalid()
    return value


def capped_rows(row_counts: object) -> int:
    """The rows of a build that count towards the row cap: the sum over the n_, e_, d_ and
    reach_ tables, chunk and tick_slice. `row_counts` is the manifest's object of table name
    -> number of rows; anything else is 422 validation_failed."""
    if not isinstance(row_counts, dict):
        raise _invalid()
    total = 0
    for table, rows in row_counts.items():
        if not isinstance(table, str) or not table:
            raise _invalid()
        if table.startswith(CAPPED_TABLE_PREFIXES) or table in CAPPED_TABLES:
            total += _count(rows)
        else:
            _count(rows)
    return total


def manifest_sha256(manifest: dict) -> str:
    """The SHA-256 of the canonical JSON of the manifest (tokens.md, 4.1), as 64 hex."""
    return hashlib.sha256(canonical_json(manifest)).hexdigest()


def check_manifest(manifest: object, sha256: object, build: dict, now: datetime.datetime,
                   *, rollback: bool = False, row_cap: int | None = None) -> ManifestFacts:
    """Raise IfpError unless `manifest` is the passed-tests report of the build row `build`.
    `row_cap`: the platform cap on the rows of one build; None: not checked."""
    if not isinstance(manifest, dict) or not isinstance(sha256, str) or not _SHA256.fullmatch(sha256):
        raise _invalid()
    try:
        canonical = canonical_json(manifest)
    except (TypeError, ValueError, RecursionError):
        raise _invalid() from None  # a floating-point number, a text that is not Unicode
    if len(canonical) > MAX_MANIFEST_BYTES:
        raise _invalid()

    # --- shape
    try:
        for name in ("build_id", "projection", "wall_scope", "region", "kind"):
            _text(manifest[name])
        walls = manifest["walls"]
        if not isinstance(walls, list) or not all(isinstance(wall, str) and wall for wall in walls):
            raise _invalid()
        time_pair = manifest["time_pair"]
        if not isinstance(time_pair, dict):
            raise _invalid()
        mode = _text(time_pair["mode"])
        as_of = parse_date(time_pair["as_of"])
        known_at = parse_timestamp(time_pair["known_at"])
        cutoff = parse_timestamp(manifest["data_cutoff"])
        built_at = parse_timestamp(manifest["built_at"])
        synthetic, resident = manifest["synthetic"], manifest["resident"]
        if not isinstance(synthetic, bool) or not isinstance(resident, bool):
            raise _invalid()
        items_outside_view = _count(manifest["items_outside_view"])
        left_out = manifest["sources_left_out"]
        if not isinstance(left_out, list) or not all(
            isinstance(item, str) and _PRODUCT.fullmatch(item) for item in left_out
        ):
            raise _invalid()
        tests = manifest["publish_tests"]
        if not isinstance(tests, dict):
            raise _invalid()
        tests_mode = _text(tests["mode"])
        passed, failed = _count(tests["passed"]), _count(tests["failed"])
        rows = capped_rows(manifest["row_counts"])
    except (KeyError, ValueError):
        raise _invalid() from None

    # --- the manifest of THIS build
    if (
        manifest["build_id"] != build["build_id"]
        or manifest["projection"] != build["projection"]
        or manifest["wall_scope"] != build["wall_scope"]
        or len(set(walls)) != len(walls)
        or set(walls) != set(build["walls"])
        or manifest["region"] != build["region"]
        or manifest["kind"] != build["kind"]
        or mode != build["time_mode"]
    ):
        raise _mismatch()
    if not hmac.compare_digest(hashlib.sha256(canonical).hexdigest(), sha256):
        raise _mismatch()
    if build["time_mode"] == "fixed" and (as_of != build["as_of"] or known_at != build["known_at"]):
        raise _mismatch()  # a build for an earlier date is published for exactly the pair asked for
    # --- "tests passed": none failed, at least one ran, of the kind this build needs
    if failed != 0 or passed < 1 or tests_mode != PUBLISH_TEST_MODE_OF_KIND[build["kind"]]:
        raise _mismatch()
    # --- the tests passed after the build was claimed, and not in the future
    if built_at > now + CLOCK_LEEWAY or built_at < build["created_at"] - CLOCK_LEEWAY - datetime.timedelta(seconds=1):
        raise _mismatch()
    if cutoff > built_at + CLOCK_LEEWAY:
        raise _mismatch()
    if rollback and build["manifest_sha256"] != sha256:
        raise _mismatch()  # a previous build goes live again with the manifest it had
    # --- the row cap, last: only the manifest of this build, with passed tests, is measured
    if row_cap is not None and rows > row_cap:
        raise IfpError(422, "row_cap_exceeded", ROW_CAP_MESSAGE)

    return ManifestFacts(
        as_of=as_of, known_at=known_at, cutoff=cutoff, synthetic=synthetic, resident=resident,
        items_outside_view=items_outside_view, sources_left_out=list(left_out), published_at=built_at,
    )
