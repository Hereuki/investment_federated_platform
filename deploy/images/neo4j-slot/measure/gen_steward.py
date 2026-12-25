"""The demo record as a steward copy (the all-walls one), as neo4j-admin import CSV files.

Branch 40, the steward measurement. It runs the repository's own seeded generators
(data-products/, the runner seedlib, seed 20261221: the same as seed-data and ref-publish) for the
GLOBAL products and for the EU cell, then turns every landing line into record rows with the
products' own mapping.yaml (entities -> nodes, relations -> relationships, the time columns, the
wall and residency rules of product.yaml), and keeps the current slice per entity and per pair
(the rule of the stw views: the newest valid_from, then the newest known_at; closed rows left
out). It reaches no database: it does not read ifp-main's record.

What it does not do, so the copy is a faithful equivalent and not the record itself: ingest's
checks (the planted bad lines are loaded, not quarantined: a few rows more, no quarantine rows),
and the series of schema ts (the steward lenses have none). This is the all-walls copy, the
larger of the two (data stewards' copy: the rows behind no wall only).

    python gen_steward.py --out /slot/import --products /app/data-products
"""

from __future__ import annotations

import argparse
import csv
import json
import pathlib
import re
import sys
import tempfile

import yaml

SEED = 20261221


def snake_upper(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).upper()


def fill(template: str, row: dict) -> str | None:
    try:
        return template.format(**{k: ("" if v is None else v) for k, v in row.items()})
    except KeyError:
        return None


def make(out: pathlib.Path, products: pathlib.Path) -> dict:
    sys.path.insert(0, str(products / "_lib"))
    from seedlib import runner  # the repository's generator runner

    landing = pathlib.Path(tempfile.mkdtemp(prefix="landing-"))
    assert runner.run(scope="global", cell=None, region=None, seed=SEED, out_dir=str(landing / "global"), products_dir=str(products), log=lambda *a, **k: None) == 0
    assert runner.run(scope="cell", cell="eu", region="EU", seed=SEED, out_dir=str(landing / "eu"),
                      products_dir=str(products), log=lambda *a, **k: None) == 0

    entities: dict[tuple[str, str], dict] = {}
    relations: dict[tuple[str, str, str], dict] = {}
    lines = 0
    for scope_dir in sorted(landing.iterdir()):
        for product_dir in sorted(p for p in scope_dir.iterdir() if p.is_dir()):
            family, name = product_dir.name.split(".", 1)
            spec_dir = products / family / name
            mapping = yaml.safe_load((spec_dir / "mapping.yaml").read_text(encoding="utf-8"))
            product = yaml.safe_load((spec_dir / "product.yaml").read_text(encoding="utf-8"))
            walls_rule, res_rule = product["walls"], product["residency"]
            for obj, ospec in mapping["objects"].items():
                path = product_dir / f"{obj}.jsonl"
                if not path.exists():
                    continue
                for raw in path.read_text(encoding="utf-8").splitlines():
                    if not raw.strip():
                        continue
                    lines += 1
                    row = json.loads(raw)
                    if walls_rule["kind"] == "column":
                        walls = [row[walls_rule["column"]]] if row.get(walls_rule["column"]) else []
                    elif walls_rule["kind"] == "rows":
                        walls = sorted(row.get(walls_rule["column"]) or [])
                    else:
                        walls = []
                    if res_rule["kind"] == "global":
                        residency = "GLOBAL"
                    elif res_rule["kind"] == "column":
                        residency = row.get(res_rule["column"]) or "EU"
                    else:
                        residency = "EU"
                    t = ospec["time"]
                    tags = {"walls": walls, "residency": residency, "valid_from": str(row.get(t["valid_from"]) or "2026-01-01"),
                            "valid_to": str(row.get(t["valid_to"]) or "") if t.get("valid_to") else "",
                            "known_at": str(row.get(t["known_at"]) or "2026-01-01T00:00:00Z"), "source": product["product"]}
                    key_time = (tags["valid_from"], tags["known_at"])
                    for e in ospec.get("entities") or []:
                        ident = fill(e["id"], row)
                        if not ident:
                            continue
                        label = e["class"].split(":", 1)[1]
                        props = {p: row.get(col) for p, col in (e.get("properties") or {}).items()}
                        old = entities.get((label, ident))
                        if old is None or key_time >= old["_t"]:
                            entities[(label, ident)] = {"id": ident, **props, **tags, "_t": key_time}
                    for r in ospec.get("relations") or []:
                        src, dst = fill(r["from"]["id"], row), fill(r["to"]["id"], row)
                        if not src or not dst:
                            continue
                        rtype = snake_upper(r["relation"].split(":", 1)[1])
                        attrs = {a: row.get(col) for a, col in (r.get("attributes") or {}).items()}
                        old = relations.get((rtype, src, dst))
                        if old is None or key_time >= old["_t"]:
                            relations[(rtype, src, dst)] = {"src": src, "dst": dst, "src_label": r["from"]["class"].split(":", 1)[1],
                                                            "dst_label": r["to"]["class"].split(":", 1)[1], **attrs, **tags, "_t": key_time}

    today = "2026-12-25"
    entities = {k: v for k, v in entities.items() if not v["valid_to"] or v["valid_to"] > today}
    relations = {k: v for k, v in relations.items() if not v["valid_to"] or v["valid_to"] > today}
    # A relationship needs both ends; a reference to an entity no product describes gets a bare node.
    for rel in relations.values():
        for end, label in ((rel["src"], rel["src_label"]), (rel["dst"], rel["dst_label"])):
            if not any(k[1] == end for k in ((label, end),) if k in entities):
                entities.setdefault((label, end), {"id": end, "walls": [], "residency": "GLOBAL", "valid_from": "2026-01-01",
                                                   "valid_to": "", "known_at": "2026-01-01T00:00:00Z", "source": "(referenced)",
                                                   "_t": ("", "")})
    # One id space: an id names one node (the record's ids are unique per class; the copy keeps
    # the class as the label and prefixes nothing, so a clash would fail the import loudly).
    out.mkdir(parents=True, exist_ok=True)
    args = []
    tag_cols = ["walls:string[]", "residency", "valid_from:date", "valid_to:date", "known_at:datetime", "source"]

    def tag_values(v: dict) -> list[str]:
        return [";".join(v["walls"]), v["residency"], v["valid_from"][:10], v["valid_to"][:10], v["known_at"], v["source"]]

    by_label: dict[str, list[dict]] = {}
    for (label, _), v in entities.items():
        by_label.setdefault(label, []).append(v)
    for label, rows in sorted(by_label.items()):
        props = sorted({k for r in rows for k in r} - {"id", "walls", "residency", "valid_from", "valid_to", "known_at", "source", "_t"})
        path = out / f"n_{label.lower()}.csv"
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(["id:ID"] + props + tag_cols)
            for r in sorted(rows, key=lambda x: x["id"]):
                w.writerow([r["id"]] + ["" if r.get(p) is None else str(r.get(p)) for p in props] + tag_values(r))
        args.append(f"--nodes={label}={path}")
    by_type: dict[str, list[dict]] = {}
    for (rtype, _, _), v in relations.items():
        by_type.setdefault(rtype, []).append(v)
    for rtype, rows in sorted(by_type.items()):
        attrs = sorted({k for r in rows for k in r} - {"src", "dst", "src_label", "dst_label", "walls", "residency", "valid_from",
                                                       "valid_to", "known_at", "source", "_t"})
        path = out / f"e_{rtype.lower()}.csv"
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow([":START_ID", ":END_ID"] + attrs + tag_cols)
            for r in sorted(rows, key=lambda x: (x["src"], x["dst"])):
                w.writerow([r["src"], r["dst"]] + ["" if r.get(a) is None else str(r.get(a)) for a in attrs] + tag_values(r))
        args.append(f"--relationships={rtype}={path}")
    path = out / "n_loadstamp.csv"
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["id:ID", "role", "loadedAt:datetime"])
        w.writerow(["load-stamp", "steward_allwalls", "2026-12-25T12:00:00Z"])
    args.append(f"--nodes=LoadStamp={path}")
    manifest = {"kind": "steward", "landing_lines": lines, "nodes": len(entities), "relationships": len(relations),
                "rows": len(entities) + len(relations), "per_label": {k: len(v) for k, v in sorted(by_label.items())},
                "per_type": {k: len(v) for k, v in sorted(by_type.items())}, "import_args": args, "seed": SEED}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--products", default="/app/data-products")
    a = parser.parse_args()
    m = make(pathlib.Path(a.out), pathlib.Path(a.products))
    print(json.dumps({k: m[k] for k in ("landing_lines", "rows", "nodes", "relationships")}))
