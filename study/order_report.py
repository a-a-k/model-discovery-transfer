"""Check receipts and export per-window observations for the separate routing checks."""
import argparse
from collections import Counter
import csv
from itertools import product
import json
import math
from pathlib import Path

from .order_diagnostic import MASKS, ORDER, OTHER


def describe(case):
    if not case["complete"] or case["chosen"] != MASKS[case["case"]]:
        raise ValueError("Incomplete deployment or different intervention")
    removed = case["removed"]
    for label, offset in [("healthy", None), ("first", case["delay"]), ("late", 125)]:
        window = case["windows"][label]
        start, end = window["started_at"], window["ended_at"]
        if (offset is None and end > case["inject"]) or (offset is not None and start < removed+offset-.01):
            raise ValueError("Window precedes the requested delay or overlaps injection")
        # Omit both boundary seconds because connection timestamps are rounded down.
        traffic = [x for x in case["connections"] if math.ceil(start) <= x["second"] < math.floor(end)]
        registry = [s for s in case["registry"] if start <= s["at"] <= end]
        removed_slots = set(case["chosen"])
        row = dict(case=case["case"], delay=case["delay"], repetition=case["repetition"], window=label,
                   start_from_removal_s=round(start-removed, 3),
                   unready="|".join(case["unready"].get(label, [])), registry_samples=len(registry))
        for op, n in (("search", 460), ("reserve", 115)):
            codes = window["codes"][op]
            counts = Counter()
            for second in window["by_second"].values():
                for key, count in second.items():
                    kind, status, error, ack = key.split("/")
                    if kind == op:
                        counts[status if status != "0" else "transport:"+error] += count
                        if ack == "True":
                            counts["ack"] += count
            n_ack = counts.pop("ack", 0)
            if sum(codes.values()) != n or dict(counts) != codes:
                raise ValueError(f"Client event mismatch in {row}")
            row[op+"_http_pct"] = round(100*window["http"][op], 3)
            row[op+"_ack"] = n_ack
            row[op+"_timeouts"] = codes.get("transport:1050", 0)
        for service, key in [(ORDER, "order"), (OTHER, "other")]:
            correct = {f"{service}#{i}" for i in range(1, 4 if service == ORDER else 2)}
            if offset is not None:
                correct -= removed_slots
            row[key+"_registry_matches"] = sum(isinstance(s[service], list) and set(s[service]) == correct
                                               for s in registry)
            opens = [x for x in traffic if x["to"].split("#")[0] == service]
            row[key+"_live_syn_ack"] = sum(x["count"] for x in opens if x["to"] in correct and x["syn_ack"])
            lost = [x for x in opens if x["to"] not in correct]
            row[key+"_removed_syn"] = sum(x["count"] for x in lost)
            row[key+"_removed_syn_ack"] = sum(x["count"] for x in lost if x["syn_ack"])
            row[key+"_removed_sources"] = "|".join(sorted({x["from"] for x in lost}))
            # Keep the ambiguous opening second separate, including its preceding registry snapshot.
            edge = [x for x in case["connections"] if x["second"] == math.floor(start)
                    and x["to"].split("#")[0] == service and x["to"] not in correct]
            row[key+"_opening_second_removed_syn"] = sum(x["count"] for x in edge)
            row[key+"_opening_second_removed_sources"] = "|".join(sorted({x["from"] for x in edge}))
            before = [r for r in case["registry"] if r["at"] < math.floor(start)]
            if before:
                latest = before[-1]
                row[key+"_prior_match"] = int(isinstance(latest[service], list) and set(latest[service]) == correct)
                row[key+"_prior_age_s"] = round(start-latest["at"], 3)
            else:
                row[key+"_prior_match"] = row[key+"_prior_age_s"] = None
        yield row


def report(root, output, partial):
    expected = set(product(MASKS, (0, 65), range(1, 5)))
    rows = []
    for path in sorted(root.glob("*/order-diagnostic.json")):
        case = json.loads(path.read_bytes())
        if partial and not case["complete"]:
            continue
        expected.remove((case["case"], case["delay"], case["repetition"]))
        rows.extend(describe(case))
    if not rows or (expected and not partial):
        raise ValueError(f"Missing deployments {sorted(expected)}")
    with output.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)//3} complete deployments. Missing {sorted(expected)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--partial", action="store_true")
    args = parser.parse_args()
    report(args.root, args.output, args.partial)
