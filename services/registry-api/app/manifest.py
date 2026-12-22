"""The manifest a publish carries (data-model.md, 3.4; api/registry-api.md, 5.11).

The manifest is the builder's report that the publish tests passed: its "built_at" is the
moment they passed. check_manifest() decides whether a manifest may make a build live.

  422 validation_failed    the document does not have the shape of a manifest
  422 manifest_mismatch    it is a manifest, but not the one of this build: another build,
                           projection, wall scope, wall set, region, kind or time pair; a hash
                           that is not the hash of the document; publish tests that did not
                           pass; a "built_at" before the build was claimed or in the future;
                           for a rollback, a manifest other than the one stored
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


def manifest_sha256(manifest: dict) -> str:
    """The SHA-256 of the canonical JSON of the manifest (tokens.md, 4.1), as 64 hex."""
    return hashlib.sha256(canonical_json(manifest)).hexdigest()


def check_manifest(manifest: object, sha256: object, build: dict, now: datetime.datetime,
                   *, rollback: bool = False) -> ManifestFacts:
    """Raise IfpError unless `manifest` is the passed-tests report of the build row `build`."""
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

    return ManifestFacts(
        as_of=as_of, known_at=known_at, cutoff=cutoff, synthetic=synthetic, resident=resident,
        items_outside_view=items_outside_view, sources_left_out=list(left_out), published_at=built_at,
    )
