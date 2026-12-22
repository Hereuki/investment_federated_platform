"""Synthetic generator of reference.officers: sixty people and their ninety roles.

Two people are planted: the chief executive and the chair of Northwind Energy
SE (ISS-GL-0001). They are its only officers, and each holds no other role.

Each of the other 58 people is the chief executive of one issuer (issuers 2
to 59). Thirty of them also sit on the board of a second issuer (issuers 31
to 60), as its chair or as a director. So 59 of the 60 issuers have a chief
executive. The last one (ISS-GL-0060) has a chair only: 58 people cannot lead
59 issuers.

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
SECOND_ROLES = 30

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
_CHAIR = ("Chair of the Board", "board")
_SECOND_ROLES = (_CHAIR, ("Non-Executive Director", "board"))


def person_id(number: int) -> str:
    return f"PER-GL-{number:04d}"


def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """Write persons.jsonl and roles.jsonl. A global product: cell and region are not used."""
    rng = Stream(seed, PRODUCT)
    times = {"valid_from": dates.REFERENCE_FROM, "published_at": dates.REFERENCE_PUBLISHED}

    family_names = rng.shuffled(start + end for start in _FAMILY_STARTS for end in _FAMILY_ENDS)
    names = {ident: name for ident, name, _issuer, _title, _body in planted.OFFICERS}
    for index, number in enumerate(range(len(names) + 1, PERSON_COUNT + 1)):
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
    first = len(planted.OFFICERS) + 1
    for number in range(first, PERSON_COUNT + 1):
        # Person 3 leads issuer 2, person 4 leads issuer 3, and so on.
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
        # Thirty people also sit on the board of a second issuer (issuers 31 to 60).
        # Person n leads issuer n - 1, so the last issuer with a chief executive
        # is PERSON_COUNT - 1. An issuer after that gets a chair.
        second_issuer = number + 28
        last_led = PERSON_COUNT - 1
        title, body = rng.choice(_SECOND_ROLES) if second_issuer <= last_led else _CHAIR
        roles.append(
            {
                "person_id": person_id(number),
                "issuer_id": world.issuer_id(second_issuer),
                "role_title": title,
                "governance_body": body,
                **times,
            }
        )
    extra = [row for row in roles[len(planted.OFFICERS):] if row["issuer_id"] in planted_issuers]
    if extra:
        raise RuntimeError("a planted issuer got an officer that is not planted")
    roles.sort(key=lambda row: (row["person_id"], row["issuer_id"]))
    landing.write(out_dir, PRODUCT, "roles.jsonl", ROLES, roles)
