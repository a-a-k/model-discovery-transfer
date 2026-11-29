"""Replay archived Train Ticket failures on their original PBS graphs."""

import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import mean
import tarfile

from .combined_model import adjacency, operation_contract, reached
from .live import OPERATIONS, save


def member(archive, suffix):
    path = f"./{suffix}"
    try:
        stream = archive.extractfile(path)
    except KeyError:
        stream = archive.extractfile(suffix)
    with stream:
        return stream.read()


def models(root):
    result = {}
    for copies in (1, 3):
        file = root/f"raw-1-train-ticket-r{copies}-model"/"evidence.tar.gz"
        with tarfile.open(file, "r:gz") as archive:
            forecast = json.loads(member(archive, "forecast.json"))
            by_op = {}
            for op in OPERATIONS["train-ticket"]:
                source = forecast["diagnostics"]["provenance"][op]["selected_source"]
                if forecast["operations"][op]["pbs"]["healthy"]["status"] != "forecast":
                    raise ValueError(f"PBS graph is missing for {copies} replicas, {op}")
                directory = f"combined-model/{source}/{op}"
                model = json.loads(member(archive, f"{directory}/random/model.json"))
                diagnostic = json.loads(member(archive, f"{directory}/diagnostics.json"))
                by_op[op] = {
                    "graph": adjacency(model["edges"]),
                    "required": set(diagnostic["mandatory_targets"]),
                    "entry": diagnostic["external_entry"],
                }
        result[copies] = {"operations": by_op, "inventory": forecast["inventory"]}
    return result


def replay(model, receipt):
    slots = dict(receipt["sample_frame"])
    model_slots = {slot["id"]: slot["service"] for slot in model["inventory"]["slots"]}
    if slots != model_slots:
        raise ValueError(f"Forecast and measured slot names disagree for {receipt['id']}")
    chosen = set(receipt["fault_mask"]["chosen"])
    alive = {service for slot, service in slots.items() if slot not in chosen}
    unavailable = set(slots.values()) - alive
    result = {}
    for op, definition in model["operations"].items():
        graph, entry, required = definition["graph"], definition["entry"], definition["required"]
        initial = reached(entry, graph)
        remaining = reached(entry, graph, unavailable)
        updated = set(operation_contract("train-ticket", op, complete_train_route=True)[3])
        if not updated <= initial:
            raise ValueError(f"The original healthy graph lacks the revised route for {receipt['id']}/{op}")
        result[op] = {"required_reachable": required <= remaining,
                      "revised_required_reachable": updated <= remaining,
                      "missing_required": sorted(required - remaining),
                      "missing_revised_required": sorted(updated - remaining),
                      "lost_observed_nodes": sorted(initial - remaining),
                      "lost_observed_nodes_outside_required": sorted((initial - remaining) - required),
                      "stopped_outside_observed_graph": sorted(unavailable - initial)}
    return result


def statuses(archive):
    totals = {op: Counter() for op in OPERATIONS["train-ticket"]}
    for line in member(archive, "blocks/fault/client.jsonl").decode().splitlines():
        if not line.strip().startswith("{"):
            continue
        event = json.loads(line)
        if event.get("event") == "start":
            continue
        status = "timeout" if event.get("timed_out") else str(event["status"])
        totals[event["op"]][status] += 1
    return {op: dict(counter) for op, counter in totals.items()}


def audit(root, input_results, output):
    original = json.loads(input_results.read_bytes())
    fitted = models(root)
    rows = []
    for receipt in original["receipts"].values():
        if receipt["kind"] != "live" or receipt["condition"] not in ("k5", "k6", "k15", "k16"):
            continue
        if receipt["status"] != "observed":
            continue
        with tarfile.open(root/f"raw-1-{receipt['id']}"/"evidence.tar.gz", "r:gz") as archive:
            measured = statuses(archive)
        operations = replay(fitted[receipt["replicas"]], receipt)
        for op, values in operations.items():
            observed = receipt["fault"]["observed"]["operations"][op]["http"]
            positive = sum(n for code, n in measured[op].items() if code.isdigit() and 100 <= int(code) < 500)
            if positive != observed["yes"] or sum(measured[op].values()) != observed["n"]:
                raise ValueError(f"Raw client counts disagree with the receipt for {receipt['id']}/{op}")
            values.update(observed=observed["point"], statuses=measured[op])
        rows.append({"id": receipt["id"], "replicas": receipt["replicas"], "condition": receipt["condition"],
                     "chosen": receipt["fault_mask"]["chosen"], "operations": operations,
                     "unready_preview": receipt["fault_mask"]["before"]["unready_survivors"],
                     "unready_completion": receipt["fault_mask"]["after"]["unready_survivors"]})
    conditions = []
    for regime, condition in ((1, "k5"), (1, "k15"), (3, "k6"), (3, "k16")):
        cohort = [row for row in rows if (row["replicas"], row["condition"]) == (regime, condition)]
        summary = {"replicas": regime, "condition": condition, "measured_masks": len(cohort), "operations": {}}
        for op in OPERATIONS["train-ticket"]:
            values = [row["operations"][op] for row in cohort]
            false_positive = [v for v in values if v["required_reachable"] and v["observed"] == 0]
            summary["operations"][op] = {"same_masks_pbs": mean(v["required_reachable"] for v in values),
                "revised_contract_same_masks": mean(v["revised_required_reachable"] for v in values),
                "measured": mean(v["observed"] for v in values), "false_positive": len(false_positive),
                "revised_false_positive": sum(v["revised_required_reachable"] and v["observed"] == 0 for v in values),
                "most_common_observed_losses_outside_required": Counter(
                    service for row in false_positive for service in row["lost_observed_nodes_outside_required"]).most_common()}
        conditions.append(summary)
    save(output/"audit.json", {"conditions": conditions, "masks": rows})
    text = ["# Train Ticket archived-mask audit", "",
            "Each recorded physical fault set was replayed on the original PBS model for that deployment configuration.",
            "The updated route contract is evaluated on the same graph and masks. This is a retrospective diagnosis.",
            "The independent HTTP score was checked against the original client events.", "",
            "| Order replicas | Level | Operation | Masks | Original PBS | Revised contract | Observed | False positives, original → revised |",
            "|---:|---|---|---:|---:|---:|---:|---:|"]
    for row in conditions:
        for op, values in row["operations"].items():
            text.append(f"| {row['replicas']} | {row['condition']} | {op} | {row['measured_masks']} | "
                        f"{values['same_masks_pbs']:.1%} | {values['revised_contract_same_masks']:.1%} | "
                        f"{values['measured']:.1%} | {values['false_positive']} → {values['revised_false_positive']} |")
    text.extend(["", "The JSON lists every mask, timed-out requests, HTTP codes, lost graph nodes and Kubernetes readiness evidence.", ""])
    (output/"README.md").write_text("\n".join(text), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", required=True, type=Path)
    parser.add_argument("--results", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    audit(args.raw, args.results, args.output)
