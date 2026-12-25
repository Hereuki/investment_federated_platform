"""Request bodies of registry-api (api/registry-api.md, section 5).

Every body is strict: an unknown field, a number where a text is expected, or "true" where
true is expected is 422 validation_failed. Times are the strings of the contracts
("2026-12-21T09:15:02Z", "2026-12-21") and nothing else.
"""

from __future__ import annotations

import datetime
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.views import parse_date, parse_timestamp

NAME = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")  # a projection, a wall scope id
CODE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
PERSON = re.compile(r"^person:[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
SERVICE = re.compile(r"^service:[a-z][a-z0-9-]{0,62}$")
ONTOLOGY_TERM = re.compile(r"^[a-z][a-z0-9]{0,31}:[A-Za-z][A-Za-z0-9_]{0,127}$")
BUSINESS_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/@+=,#-]{0,199}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")

BUILD_STATUSES = ("building", "testing", "live", "previous", "retired", "failed")
REQUEST_STATUSES = ("queued", "claimed", "done", "failed", "refused")
KINDS = ("standing", "requested")
STANDING_REASONS = ("first_start", "age", "new_data", "manual", "repair")
REQUESTED_REASON = "question"
# tokens.md, section 5.2
REASON_CODES = ("inside_information", "client_instruction", "regulatory_request", "data_subject_request",
                "investigation", "correction")
FAIL_STEPS = ("policy", "select", "weight", "augment", "embed", "publish", "test")
MAX_ENTITIES = 50
MAX_MEMBERSHIP_IDS = 50000  # caps.build_row_cap: a build holds at most this many rows
MAX_BUILDS_PER_MEMBERSHIP_QUESTION = 50
BUILD_ID = re.compile(r"^b_[0-9a-f]{32}$")


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Empty(Body):
    """The body {} of the builder steps that take no value."""


class TimePair(Body):
    mode: Literal["latest", "fixed"]
    as_of: str | None = None
    known_at: str | None = None

    @model_validator(mode="after")
    def _fits_the_mode(self) -> "TimePair":
        if self.mode == "latest":
            # The token's pair for "latest" is { "mode": "latest" } and nothing else.
            if self.as_of is not None or self.known_at is not None:
                raise ValueError("a latest time pair has no times")
        else:
            parse_date(self.as_of)
            parse_timestamp(self.known_at)
        return self

    def as_values(self) -> dict:
        if self.mode == "latest":
            return {"mode": "latest"}
        return {"mode": "fixed", "as_of": parse_date(self.as_of), "known_at": parse_timestamp(self.known_at)}


class ResolveBody(Body):
    projection: str
    wall_scope: str
    time_pair: TimePair


class BuildRequestBody(Body):
    projection: str
    wall_scope: str
    kind: Literal["standing", "requested"]
    time_mode: Literal["latest", "fixed"]
    as_of: str | None = None
    known_at: str | None = None
    requested_by: str
    reason: str | None = None
    only_if_no_live_build: bool = False
    rebuild_if_older_than_seconds: int | None = None

    @model_validator(mode="after")
    def _is_one_of_the_two_kinds(self) -> "BuildRequestBody":
        if self.kind == "standing":
            if self.time_mode != "latest" or self.as_of is not None or self.known_at is not None:
                raise ValueError("a standing build is for the latest time")
            if not SERVICE.fullmatch(self.requested_by):
                raise ValueError("a standing build is asked for by a service")
            if self.reason not in STANDING_REASONS:
                raise ValueError("a standing build needs one of the known reasons")
            if self.rebuild_if_older_than_seconds is not None and self.rebuild_if_older_than_seconds < 1:
                raise ValueError("rebuild_if_older_than_seconds is a number of seconds above 0")
        else:
            if self.time_mode != "fixed":
                raise ValueError("a requested build is for a fixed time pair")
            parse_date(self.as_of)
            parse_timestamp(self.known_at)
            if not PERSON.fullmatch(self.requested_by):
                raise ValueError("a requested build is asked for by a person")
            if self.reason not in (None, REQUESTED_REASON):
                raise ValueError("the reason of a requested build is set by the registry")
            if self.only_if_no_live_build or self.rebuild_if_older_than_seconds is not None:
                raise ValueError("these two fields are for standing builds only")
        return self

    def times(self) -> tuple[datetime.date | None, datetime.datetime | None]:
        if self.kind == "standing":
            return None, None
        return parse_date(self.as_of), parse_timestamp(self.known_at)


class RefuseBody(Body):
    refusal_code: str
    decision_id: str | None = Field(default=None, max_length=200)

    @field_validator("refusal_code")
    @classmethod
    def _is_a_code(cls, value: str) -> str:
        if not CODE.fullmatch(value):
            raise ValueError("a refusal code is snake_case")
        return value


class FailBody(Body):
    failure_code: str
    step: Literal["policy", "select", "weight", "augment", "embed", "publish", "test"]

    @field_validator("failure_code")
    @classmethod
    def _is_a_code(cls, value: str) -> str:
        if not CODE.fullmatch(value):
            raise ValueError("a failure code is snake_case")
        return value


class PublishBody(Body):
    manifest: dict
    manifest_sha256: str
    rollback: bool = False

    @field_validator("manifest_sha256")
    @classmethod
    def _is_a_hash(cls, value: str) -> str:
        if not SHA256.fullmatch(value):
            raise ValueError("manifest_sha256 is 64 hex characters")
        return value


class Entity(Body):
    # "class" is a Python word, so the field has another name here and its own in JSON.
    model_config = ConfigDict(extra="forbid", strict=True, populate_by_name=False)

    class_: str = Field(alias="class")
    id: str

    @model_validator(mode="after")
    def _is_an_entity(self) -> "Entity":
        if not ONTOLOGY_TERM.fullmatch(self.class_):
            raise ValueError("class is an ontology term such as ifp:Issuer")
        if not BUSINESS_ID.fullmatch(self.id):
            raise ValueError("id is a business id")
        return self

    def as_json(self) -> dict:
        return {"class": self.class_, "id": self.id}


class RestrictionBody(Body):
    entities: list[Entity] = Field(min_length=1, max_length=MAX_ENTITIES)
    reason_code: Literal["inside_information", "client_instruction", "regulatory_request", "data_subject_request",
                         "investigation", "correction"]

    def entity_list(self) -> list[dict]:
        """The entities in the order given, each once."""
        seen: set[tuple[str, str]] = set()
        out = []
        for entity in self.entities:
            key = (entity.class_, entity.id)
            if key not in seen:
                seen.add(key)
                out.append(entity.as_json())
        return out


class ReserveBody(Body):
    """5.10: the pool of the slot; without it, the Ontop pool (as before drawing 07)."""

    pool: Literal["ontop", "neo4j"] = "ontop"


class MembershipBody(Body):
    """5.16 (drawing 07): the build's entity ids, sorted and unique, with their count and hash."""

    entity_ids: list[str] = Field(max_length=MAX_MEMBERSHIP_IDS)
    count: int = Field(ge=0)
    sha256: str

    @field_validator("entity_ids")
    @classmethod
    def _are_business_ids(cls, value: list[str]) -> list[str]:
        if not all(BUSINESS_ID.fullmatch(item) for item in value):
            raise ValueError("each item is a business id")
        return value

    @field_validator("sha256")
    @classmethod
    def _is_a_hash(cls, value: str) -> str:
        if not SHA256.fullmatch(value):
            raise ValueError("sha256 is 64 hex characters")
        return value


class RestrictedMembershipBody(Body):
    """Drawing 07: which of these builds hold a currently restricted entity (yes or no only)."""

    build_ids: list[str] = Field(min_length=1, max_length=MAX_BUILDS_PER_MEMBERSHIP_QUESTION)

    @field_validator("build_ids")
    @classmethod
    def _are_build_ids(cls, value: list[str]) -> list[str]:
        if not all(BUILD_ID.fullmatch(item) for item in value):
            raise ValueError("each item is a build id, b_ + 32 hex")
        return value
