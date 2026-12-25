"""A synthetic build at build_row_cap, shaped like the largest projection (Risk).

Branch 40, the measuring run. The Risk projection (agents/risk/projection.yaml) has the most
classes (10) and relations (9). Only its n_ and e_ tables are imported into Neo4j (drawing 07:
d_, score, reach_, chunk and tick_slice stay in staging), so the largest graph a build can bring
is 50,000 rows of n_ and e_ tables together (BUILD_ROW_CAP, projection-builder.md). This file
writes exactly that: 17,978 nodes and 32,022 relationships, plus the one :Build node (not a row),
as neo4j-admin import CSV files sorted by id, each with the staging tag columns (walls,
residency, valid_from, valid_to, known_at, source) and decimals as scaled integers.

The same seed gives the same bytes (fact 5 imports the same files three times).

    python gen_build.py --out /slot/import
"""

from __future__ import annotations

import argparse
import csv
import json
import pathlib
import random

SEED = 20261225
BUILD_ID = "b_" + "40" * 16
WALL = "M-EU-001"

# class -> (count, id prefix). The counts add up, with the relations below, to 50,000 rows.
NODES = {
    "Issuer": (1500, "eu-iss"),
    "Instrument": (3000, "eu-ins"),
    "Portfolio": (300, "eu-pf"),
    "Fund": (150, "eu-fd"),
    "Mandate": (150, "eu-mdt"),
    "Benchmark": (20, "eu-bm"),
    "RiskFactor": (30, "eu-rf"),
    "MacroIndicator": (42, "eu-mi"),
    "Holding": (9786, "eu-hld"),
    "FactorExposure": (3000, "eu-fx"),
}
EXPOSURES_PER_PORTFOLIO = 10
SENSITIVITIES_PER_ISSUER = 2


def zipf_weights(n: int, s: float = 0.8) -> list[float]:
    return [1.0 / (rank ** s) for rank in range(1, n + 1)]


def make(out: pathlib.Path) -> dict:
    rnd = random.Random(SEED)
    ids = {cls: [f"{prefix}-{i:06d}" for i in range(1, count + 1)] for cls, (count, prefix) in NODES.items()}
    tag_header = ["walls:string[]", "residency", "valid_from:date", "valid_to:date", "known_at:datetime", "source"]

    def tags(walled: bool, day: int) -> list[str]:
        return [WALL if walled else "", "EU" if walled else "GLOBAL", f"2026-{1 + day % 12:02d}-{1 + day % 28:02d}", "",
                f"2026-12-{1 + day % 24:02d}T06:00:00Z", "internal.holdings" if walled else "reference.security_master"]

    nodes: dict[str, tuple[list[str], list[list[str]]]] = {}
    words = ["Alpha", "Borealis", "Cobalt", "Delta", "Emerald", "Fjord", "Granite", "Halcyon", "Iris", "Juniper"]

    def name(i: int) -> str:
        return f"{words[i % 10]} {words[(i // 10) % 10]} {i}"

    nodes["Issuer"] = (["id:ID", "name", "country", "lei"],
                       [[x, name(i) + " AG", ["DE", "FR", "NL", "SE", "IT"][i % 5], f"LEI{i:017d}"] for i, x in enumerate(ids["Issuer"])])
    issuer_w = zipf_weights(len(ids["Issuer"]))
    ins_issuer = rnd.choices(ids["Issuer"], weights=issuer_w, k=len(ids["Instrument"]))
    nodes["Instrument"] = (["id:ID", "name", "instrumentType", "currency"],
                           [[x, name(i) + " 2031", ["bond", "equity", "future"][i % 3], ["EUR", "USD", "GBP"][i % 3]]
                            for i, x in enumerate(ids["Instrument"])])
    nodes["Portfolio"] = (["id:ID", "name", "currency"], [[x, "Portfolio " + name(i), "EUR"] for i, x in enumerate(ids["Portfolio"])])
    nodes["Fund"] = (["id:ID", "name"], [[x, "Fund " + name(i)] for i, x in enumerate(ids["Fund"])])
    nodes["Mandate"] = (["id:ID", "name", "objective"],
                        [[x, "Mandate " + name(i), "Long-term capital growth within the agreed risk budget, ESG screened, "
                          "benchmark-aware, rebalanced quarterly."] for i, x in enumerate(ids["Mandate"])])
    nodes["Benchmark"] = (["id:ID", "name"], [[x, "Index " + name(i)] for i, x in enumerate(ids["Benchmark"])])
    nodes["RiskFactor"] = (["id:ID", "name", "code"], [[x, "Factor " + name(i), f"RF{i:03d}"] for i, x in enumerate(ids["RiskFactor"])])
    nodes["MacroIndicator"] = (["id:ID", "name", "unit"], [[x, "Indicator " + name(i), "pct"] for i, x in enumerate(ids["MacroIndicator"])])
    # Decimals as scaled integers (drawing 07): quantity at scale 2, weightPct at scale 4.
    nodes["Holding"] = (["id:ID", "quantity:long", "weightPct:long"],
                        [[x, str(rnd.randint(100, 5_000_000) * 100 + rnd.randint(0, 99)), str(rnd.randint(1, 99_999))]
                         for x in ids["Holding"]])
    nodes["FactorExposure"] = (["id:ID", "exposure:long", "asOf:date"],
                               [[x, str(rnd.randint(-250_000, 250_000)), "2026-12-18"] for x in ids["FactorExposure"]])

    rels: dict[str, list[tuple[str, str, float, bool]]] = {k: [] for k in (
        "ISSUED_BY", "HAS_PORTFOLIO", "HAS_MANDATE_PORTFOLIO", "BENCHMARKED_AGAINST", "SENSITIVE_TO",
        "HELD_IN", "HOLDS_INSTRUMENT", "EXPOSURE_OF", "TO_FACTOR")}
    for ins, iss in zip(ids["Instrument"], ins_issuer):
        rels["ISSUED_BY"].append((ins, iss, 1.0, False))
    for i, fd in enumerate(ids["Fund"]):
        rels["HAS_PORTFOLIO"].append((fd, ids["Portfolio"][i], 1.0, False))
    for i, md in enumerate(ids["Mandate"]):
        rels["HAS_MANDATE_PORTFOLIO"].append((md, ids["Portfolio"][150 + i], 1.0, True))
        rels["BENCHMARKED_AGAINST"].append((md, ids["Benchmark"][i % 20], 1.0, True))
    for iss in ids["Issuer"]:
        for mi in rnd.sample(ids["MacroIndicator"], SENSITIVITIES_PER_ISSUER):
            rels["SENSITIVE_TO"].append((iss, mi, 1.0, False))
    ins_w = zipf_weights(len(ids["Instrument"]), 0.6)
    pf_of_holding = rnd.choices(ids["Portfolio"], k=len(ids["Holding"]))
    ins_of_holding = rnd.choices(ids["Instrument"], weights=ins_w, k=len(ids["Holding"]))
    for hld, pf, ins in zip(ids["Holding"], pf_of_holding, ins_of_holding):
        walled = ids["Portfolio"].index(pf) >= 150
        rels["HELD_IN"].append((hld, pf, 1.0, walled))
        rels["HOLDS_INSTRUMENT"].append((hld, ins, rnd.randint(1, 99_999) / 1e6, walled))
    k = 0
    for pf in ids["Portfolio"]:
        for rf in rnd.sample(ids["RiskFactor"], EXPOSURES_PER_PORTFOLIO):
            fx = ids["FactorExposure"][k]
            k += 1
            rels["EXPOSURE_OF"].append((fx, pf, 1.0, True))
            rels["TO_FACTOR"].append((fx, rf, 1.0, True))

    out.mkdir(parents=True, exist_ok=True)
    walled_nodes = {r[0] for r in rels["HELD_IN"] if r[3]} | set(ids["Portfolio"][150:]) | set(ids["Mandate"]) | set(ids["FactorExposure"])
    args = []
    for cls, (header, rows) in nodes.items():
        path = out / f"n_{cls.lower()}.csv"
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(header + tag_header)
            for i, row in enumerate(sorted(rows)):
                w.writerow(row + tags(row[0] in walled_nodes, i))
        args.append(f"--nodes={cls}={path}")
    for typ, rows in rels.items():
        path = out / f"e_{typ.lower()}.csv"
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow([":START_ID", ":END_ID", "weight:double"] + tag_header)
            for i, (s, d, weight, walled) in enumerate(sorted(rows)):
                w.writerow([s, d, repr(weight)] + tags(walled, i))
        args.append(f"--relationships={typ}={path}")
    path = out / "n_build.csv"
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["id:ID", "buildId", "projection", "wallScope", "region", "asOf:date", "knownAt:datetime"])
        w.writerow([BUILD_ID, BUILD_ID, "risk", "eu-m001", "EU", "2026-12-24", "2026-12-24T18:00:00Z"])
    args.append(f"--nodes=Build={path}")

    n_nodes = sum(len(v[1]) for v in nodes.values())
    n_rels = sum(len(v) for v in rels.values())
    manifest = {"kind": "slot", "build_id": BUILD_ID, "projection_shape": "risk", "rows": n_nodes + n_rels,
                "nodes": n_nodes, "relationships": n_rels, "labels": sorted(nodes), "types": sorted(rels),
                "per_label": {c: len(v[1]) for c, v in nodes.items()}, "per_type": {t: len(v) for t, v in rels.items()},
                "deny_sample": sorted(rnd.sample(ids["Issuer"], 100) + rnd.sample(ids["Holding"], 150)),
                "import_args": args, "seed": SEED}
    assert manifest["rows"] == 50_000, manifest["rows"]
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    m = make(pathlib.Path(parser.parse_args().out))
    print(json.dumps({k: m[k] for k in ("rows", "nodes", "relationships", "per_label", "per_type")}))
