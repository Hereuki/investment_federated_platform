"""Synthetic generator of reference.officers: sixty people and their ninety roles.

Every issuer has exactly one chief executive (docs/contracts/demo-world.md,
7.1). Two people are planted: Ingrid Solberg leads Northwind Energy SE
(ISS-GL-0001); Henrik Daalgaard chairs its board and leads ISS-GL-0060. They
are the only officers of ISS-GL-0001, and ISS-GL-0060 has no other officer.

Each of the other 58 people leads one issuer (ISS-GL-0002 to ISS-GL-0059).
Twenty-nine of them also hold one seat on the board of a second issuer, as
its chair or as a director. With the planted chair that makes 30 board seats
and 90 roles. A person has at most one role at one issuer.

Every name is invented: a common first name and a family name built from
made-up syllables. No real person is meant.
"""

from __future__ import annotations

import pathlib

from seedlib import Stream, dates, landing, planted, world

PRODUCT = "reference.officers"

PERSONS = ("person_id", "name", "valid_from", "published_at")
ROLES = ("person_id", "issuer_id", "role_title", "governance_body", "valid_from", "published_at")

PERSON_COUNT = 60
ROLE_COUNT = 90
# Board seats of generated people. The thirtieth board seat is the planted chair.
SECOND_ROLES = 29

_FIRST_NAMES = (
    "Anna", "Bruno", "Carla", "Dmitri", "Elena", "Farid", "Greta", "Hugo", "Irene", "Jonas",
    "Katja", "Lars", "Mira", "Nils", "Odile", "Pavel", "Rosa", "Stefan", "Tilda", "Umar",
    "Vera", "Wim", "Xenia", "Yusuf", "Zoe", "Amara", "Bjorn", "Chiara", "Dara", "Emil",
)
_FAMILY_STARTS = (
    "Arv", "Belt", "Cav", "Dru", "Eld", "Fenn", "Gorv", "Hyl", "Isk", "Jarn", "Kvel", "Lorv",
    "Myr", "Nesk", "Orv", "Pesk", "Rhov", "Skel", "Tarn", "Ulv", "Vorn", "Wyl", "Ysk", "Zeld",
)
# No ending that makes a family name people really have (-and, -ing, -ton, -son).
_FAMILY_ENDS = ("usk", "ane", "aro", "eby", "egg", "elm", "eth", "ymm", "oft", "ord", "une", "yck")

# (title, governance body). The first role of every generated person.
_FIRST_ROLE = ("Chief Executive Officer", "executive")
# A second role is a seat on the board of another issuer.
_SECOND_ROLES = (("Chair of the Board", "board"), ("Non-Executive Director", "board"))


def person_id(number: int) -> str:
    return f"PER-GL-{number:04d}"


def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """Write persons.jsonl and roles.jsonl. A global product: cell and region are not used."""
    rng = Stream(seed, PRODUCT)
    times = {"valid_from": dates.REFERENCE_FROM, "published_at": dates.REFERENCE_PUBLISHED}

    family_names = rng.shuffled(start + end for start in _FAMILY_STARTS for end in _FAMILY_ENDS)
    # A planted person may hold more than one planted role; a name is kept once.
    names = {ident: name for ident, name, _issuer, _title, _body in planted.OFFICERS}
    first = len(names) + 1
    for index, number in enumerate(range(first, PERSON_COUNT + 1)):
        names[person_id(number)] = f"{rng.choice(_FIRST_NAMES)} {family_names[index]}"
    if len(set(names.values())) != PERSON_COUNT:
        raise RuntimeError("two people got the same name")
    persons = [{"person_id": ident, "name": name, **times} for ident, name in names.items()]
    landing.write(out_dir, PRODUCT, "persons.jsonl", PERSONS, persons)

    roles = [
        {"person_id": ident, "issuer_id": issuer, "role_title": title, "governance_body": body, **times}
        for ident, _name, issuer, title, body in planted.OFFICERS
    ]
    planted_issuers = {issuer for _ident, _name, issuer, _title, _body in planted.OFFICERS}
    for number in range(first, PERSON_COUNT + 1):
        # Person 3 leads issuer 2, person 4 leads issuer 3, and so on up to
        # person 60, who leads issuer 59. Issuers 1 and 60 have planted leaders.
        title, body = _FIRST_ROLE
        roles.append(
            {
                "person_id": person_id(number),
                "issuer_id": world.issuer_id(number - 1),
                "role_title": title,
                "governance_body": body,
                **times,
            }
        )
    for number in range(first, first + SECOND_ROLES):
        # Twenty-nine people also sit on the board of a second issuer: person 3
        # at issuer 31, and so on up to person 31 at issuer 59. So an issuer
        # gets one such seat at most, and nobody sits where they lead.
        title, body = rng.choice(_SECOND_ROLES)
        roles.append(
            {
                "person_id": person_id(number),
                "issuer_id": world.issuer_id(number + 28),
                "role_title": title,
                "governance_body": body,
                **times,
            }
        )
    extra = [row for row in roles[len(planted.OFFICERS):] if row["issuer_id"] in planted_issuers]
    if extra:
        raise RuntimeError("a planted issuer got an officer that is not planted")
    pairs = [(row["person_id"], row["issuer_id"]) for row in roles]
    if len(set(pairs)) != len(pairs):
        raise RuntimeError("a person got two roles at one issuer")
    chiefs = sorted(row["issuer_id"] for row in roles if (row["role_title"], row["governance_body"]) == _FIRST_ROLE)
    if chiefs != [world.issuer_id(number) for number in range(1, world.ISSUER_COUNT + 1)]:
        raise RuntimeError("every issuer must have exactly one chief executive")
    if len(roles) != ROLE_COUNT:
        raise RuntimeError(f"{len(roles)} roles; the demo world has {ROLE_COUNT}")
    roles.sort(key=lambda row: (row["person_id"], row["issuer_id"]))
    landing.write(out_dir, PRODUCT, "roles.jsonl", ROLES, roles)
