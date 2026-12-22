"""Synthetic generator of internal.engagements: the stand-in ESG topics and six engagements of a cell.

The rows are resident in the cell's region and sit behind no wall, by the
named approval in product.yaml. The source does not say when a row became
available, so there is no availability column.

Three landing files, written in this order (docs/contracts/demo-world.md,
7.8):

- esg_topics.jsonl: the 12 nodes of the invented stand-in ESG framework
  (ontology/taxonomies/esg-standin.ttl), the same in both cells;
- esg_topic_hierarchy.jsonl: the 9 links of a topic to its pillar;
- engagements.jsonl: six engagements, each with one issuer and one topic.

The summary of an engagement has the form "Dialogue with <issuer name> on
<subject>.", and the subject decides the topic (seedlib.planted). The first
engagement is planted: it is held with Halcyon Robotics AG, the issuer a
test restricts later. The other five are held with issuers the demo world
does not name (seedlib.planted.named_issuers). A summary names the issuer of
its own row and no other issuer or instrument.
"""

from __future__ import annotations

import datetime
import pathlib

from seedlib import Stream, dates, landing, planted, standin, world

PRODUCT = "internal.engagements"

ESG_TOPICS = ("topic_id", "code", "name", "hierarchy_level", "valid_from")
ESG_TOPIC_HIERARCHY = ("topic_id", "parent_topic_id", "valid_from")
ENGAGEMENTS = (
    "engagement_id",
    "issuer_id",
    "topic_id",
    "summary",
    "engagement_status",
    "engagement_date",
    "valid_from",
)

COUNT = 6

# A generated engagement starts on a weekday from 5 January to 2 November 2026.
_FIRST_DAY = datetime.date(2026, 1, 5)
_DAY_SPAN = 300


def engagement_id(region: str, number: int) -> str:
    return f"ENG-{region}-{number:04d}"


def _topic_of(subject: str) -> str:
    """The id of the level-2 topic a subject belongs to."""
    code = planted.ENGAGEMENT_SUBJECTS[subject]
    levels = {node["code"]: node["level"] for node in standin.ESG_TOPICS}
    if levels.get(code) != 2:
        raise ValueError(f"{code} is not a topic of level 2 of the stand-in ESG framework")
    return standin.topic_id(code)


def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """Write esg_topics.jsonl, esg_topic_hierarchy.jsonl and engagements.jsonl for one cell."""
    if cell not in planted.CELLS or planted.CELLS[cell] != region:
        raise ValueError(f"{PRODUCT} is generated per cell; got cell {cell!r}, region {region!r}")

    topics = [
        {
            "topic_id": standin.topic_id(node["code"]),
            "code": node["code"],
            "name": node["name"],
            "hierarchy_level": node["level"],
            "valid_from": dates.REFERENCE_FROM,
        }
        for node in standin.ESG_TOPICS
    ]
    landing.write(out_dir, PRODUCT, "esg_topics.jsonl", ESG_TOPICS, topics)

    hierarchy = [
        {
            "topic_id": standin.topic_id(node["code"]),
            "parent_topic_id": standin.topic_id(node["parent"]),
            "valid_from": dates.REFERENCE_FROM,
        }
        for node in standin.ESG_TOPICS
        if node["parent"] is not None
    ]
    landing.write(out_dir, PRODUCT, "esg_topic_hierarchy.jsonl", ESG_TOPIC_HIERARCHY, hierarchy)

    fixed = planted.ENGAGEMENT
    rows = [
        {
            "engagement_id": engagement_id(region, fixed["number"]),
            "issuer_id": fixed["issuer"],
            "topic_id": _topic_of(fixed["subject"]),
            "summary": planted.engagement_summary(world.issuer(seed, fixed["issuer"])["name"], fixed["subject"]),
            "engagement_status": fixed["status"],
            "engagement_date": fixed["date"],
            "valid_from": fixed["date"],
        }
    ]
    rng = Stream(seed, PRODUCT, cell)
    named = planted.named_issuers()
    free = [issuer for issuer in world.issuers(seed) if issuer["id"] not in named]
    # Each generated engagement has a subject of its own, and none repeats the planted one.
    subjects = [subject for subject in planted.ENGAGEMENT_SUBJECTS if subject != fixed["subject"]]
    generated = COUNT - len(rows)
    for number, (issuer, subject) in enumerate(
        zip(rng.sample(free, generated), rng.sample(subjects, generated)), start=fixed["number"] + 1
    ):
        day = dates.iso(dates.next_weekday(dates.add_days(_FIRST_DAY, rng.between(0, _DAY_SPAN))))
        rows.append(
            {
                "engagement_id": engagement_id(region, number),
                "issuer_id": issuer["id"],
                "topic_id": _topic_of(subject),
                "summary": planted.engagement_summary(issuer["name"], subject),
                "engagement_status": rng.choice(("open", "open", "closed")),
                "engagement_date": day,
                "valid_from": day,
            }
        )
    landing.write(out_dir, PRODUCT, "engagements.jsonl", ENGAGEMENTS, rows)
