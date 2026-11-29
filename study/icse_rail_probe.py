"""Isolate suspected Train Ticket dependencies and the port-forward measurement path."""

import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import time

from .campaign import precondition
from .combined_campaign import physical_contract, schedule, send_block
from .combined_faults import KUBE, invoke, stop, verify_stop
from .icse_replication import controlled_block, measure_block, stable_inventory
from .live import EVIDENCE, OPERATIONS, Load, read_client_events, require_actions, save
from .readiness import Registry

SYSTEM = "train-ticket"
CASES = {
    "route-only": (1, ["ts-route-service#1"]),
    "config-only": (1, ["ts-config-service#1"]),
    "archived-r3-k6-s15": (3, ["ts-assurance-service#1", "ts-consign-price-service#1", "ts-news-service#1",
                             "ts-order-service#2", "ts-route-plan-service#1", "ts-ticket-office-service#1"]),
    "sham-r3": (3, []),
}


def gateway_address():
    document = json.loads(invoke([*KUBE, "get", "service", "ts-gateway-service", "-o", "json"]))
    spec = document["spec"]
    address, port = spec["clusterIP"], spec["ports"][0]["port"]
    return f"http://{address}:{port}"


def outcome(label, raw):
    measurement = measure_block(label, raw)
    kinds = {op: Counter() for op in OPERATIONS[SYSTEM]}
    for event in read_client_events(EVIDENCE/"blocks"/label/"client.jsonl"):
        if event.get("event") != "start":
            key = str(event["status"]) if event["status"] else f"transport:{event.get('error_code', 0)}"
            kinds[event["op"]][key] += 1
    return {**measurement, "http_and_transport_codes": {op: dict(counts) for op, counts in kinds.items()}}


def registered_orders():
    try:
        return Registry(SYSTEM).count()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        return {"error": type(error).__name__}


def execute(case, direct_first):
    require_actions()
    replicas, chosen = CASES[case]
    batch = schedule(SYSTEM, "segment", "full")
    path = EVIDENCE/"probe.json"
    targets = ("direct", "forwarded") if direct_first else ("forwarded", "direct")
    receipt = {"case": case, "replicas": replicas, "chosen": chosen, "path_order": targets,
               "status": "incomplete", "windows": {}}
    save(path, receipt)
    try:
        subprocess.run(["bash", "scripts/train-ticket.sh", "up", "full", str(max(2, replicas))], check=True)
        if replicas == 1:
            subprocess.run(["bash", "scripts/train-ticket.sh", "one"], check=True)
        load = Load(SYSTEM, 801 + int(direct_first), f"rail-probe-{case}")
        precondition(load)
        for i in (1, 2):
            controlled_block(load, batch, f"warm-{i}", i)
        time.sleep(60)
        direct = gateway_address()
        labels = ("healthy", *targets)
        rows = {label: physical_contract(load, label, batch, i) for i, label in enumerate(labels, 3)}
        receipt["healthy"] = outcome("healthy", send_block(load, "healthy", batch, rows["healthy"]))
        inventory = stable_inventory(SYSTEM, replicas, 48+replicas)
        receipt["healthy_order_registry"] = registered_orders()
        receipt["fault_before"] = stop(inventory, chosen) if chosen else verify_stop(inventory, chosen)
        for label in targets:
            receipt["registry_before_"+label] = registered_orders()
            raw = send_block(load, label, batch, rows[label], endpoint=direct if label == "direct" else None)
            receipt["windows"][label] = outcome(label, raw)
            receipt["verified_after_"+label] = verify_stop(inventory, chosen, timeout=5)
            save(path, receipt)
        receipt["status"] = "observed" if all(w["complete"] for w in receipt["windows"].values()) else "incomplete"
    except (OSError, KeyError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        receipt["error"] = {"type": type(error).__name__, "text": str(error)[:500]}
    finally:
        save(path, receipt)


def report(folder, output):
    receipts = [json.loads(path.read_bytes()) for path in sorted(folder.glob("*/probe.json"))]
    save(output/"probes.json", receipts)

    def availability(window):
        value = window.get("observed", {}).get("workload_http", {}).get("point")
        return "—" if value is None else f"{value:.1%}"

    text = ["# Train Ticket dependency and transport probes", "",
            "Each row is a fresh full deployment. Both routes offer the same load with separate cohorts.",
            "The two jobs for each condition reverse the order of the routes.", "",
            "| Condition | First route | Before faults | Via port-forward | Via Service IP |",
            "|---|---|---:|---:|---:|"]
    for p in receipts:
        text.append(f"| {p['case']} | {p['path_order'][0]} | {availability(p.get('healthy', {}))} | "
                    f"{availability(p.get('windows', {}).get('forwarded', {}))} | "
                    f"{availability(p.get('windows', {}).get('direct', {}))} |")
    (output/"README.md").write_text("\n".join(text)+"\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASES)
    parser.add_argument("--direct-first", action="store_true")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.report:
        report(args.report, args.output)
    else:
        execute(args.case, args.direct_first)
