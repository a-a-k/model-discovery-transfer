"""Repeat the ICSE-NIER random-outage availability experiment on two systems."""

import argparse
import hashlib
import json
import os
from pathlib import Path
from statistics import correlation, mean, stdev
import subprocess
import time

from .campaign import precondition, training_groups
from .capacity import schedule_evidence
from .combined_campaign import date_for, frame, physical_contract, schedule, send_block
from .combined_faults import capture, distinct_levels, selected_ids, stop, verify_stop
from .combined_model import acquire
from .combined_score import score_block
from .live import EVIDENCE, OPERATIONS, Load, read_client_events, require_actions, save


PROFILES = {"fineract": ("hour", 3), "train-ticket": ("segment", 49)}


def cells(system, draws, seed_base=1):
    result = []
    for name, (profile, singleton_slots) in PROFILES.items():
        if system not in ("both", name):
            continue
        for replicas in (1, 3):
            n = singleton_slots + replicas - 1
            subject = {"system": name, "profile": profile, "replicas": replicas, "slots": n}
            key = f"{name}-r{replicas}"
            result.append({**subject, "id": f"{key}-model", "kind": "model", "seed": 9001})
            for k, fractions in distinct_levels(n).items():
                for seed in range(seed_base, seed_base+draws):
                    result.append({**subject, "id": f"{key}-k{k}-s{seed}", "kind": "live", "seed": seed,
                                   "condition": f"k{k}", "nominal_fractions": fractions, "stopped": k})
    if len(result) > 256:
        raise ValueError("Run the two systems separately when their combined matrix exceeds 256 jobs")
    return result


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def controlled_block(load, batch, label, index):
    rows = physical_contract(load, label, batch, index)
    return send_block(load, label, batch, rows)


def measure_block(label, raw):
    folder = EVIDENCE/"blocks"/label
    result = score_block(folder)
    timing = schedule_evidence(read_client_events(folder/"client.jsonl"))
    complete = (not raw["generator_exit"] and not raw["generator_dropped"]
                and raw["started"] == raw["completed"] == raw["offered"]
                and timing["max_start_delay_ms"] is not None and timing["max_start_delay_ms"] <= 2000
                and result["workload_http"]["point"] is not None)
    return {"complete": complete, "client": raw, "schedule": timing, "observed": result}


def stable_inventory(system, replicas, slots):
    until = time.monotonic()+75
    while True:
        try:
            inventory = capture(system, replicas)
            if len(inventory["slots"]) != slots:
                raise ValueError("Running deployment differs from the registered slot count")
            return inventory
        except (OSError, ValueError, subprocess.SubprocessError):
            if time.monotonic() >= until:
                raise
            time.sleep(3)


def emit_forecast(load, batch, inventory, healthy):
    subprocess.run(["bash", "scripts/pbs.sh"], check=True, timeout=180)
    time.sleep(7)
    native = training_groups(load.system, [healthy], "native")

    def supplement():
        subprocess.run(["bash", "scripts/obi.sh", load.system], check=True, timeout=180)
        labels = ["discovery-obi"]
        short = "discovery-obi-short"
        if load.system == "train-ticket":
            # A short trace also supplies successful operations when the full-rate window is slow.
            rows = load.prepare(short, 5, travel_date=date_for(load, 5))
        else:
            # Exercise first reads as well as repeated reads of a single account.
            rows = load.prepare(short, 5)
            for i, row in enumerate(rows):
                if row["op"] == "read-account":
                    account = load.fixtures.account(f"{short}/account/{i}")
                    row.update(account=account, expected_balance=0,
                               path=f"{row['path'].rsplit('/', 1)[0]}/{account}")
        load.run(short, 20, .25, 60, rows, defer=True)
        labels.append(short)
        controlled_block(load, batch, labels[0], 6)
        time.sleep(7)
        return training_groups(load.system, labels, "obi")

    outcome = acquire(load.system, load.seed, inventory["replicas"], inventory, native, supplement,
                      batch=batch, pbs_only=True)
    result = EVIDENCE/"forecast.json"
    save(result, outcome)
    return {"operations": outcome["operations"], "sha256": hashlib.sha256(result.read_bytes()).hexdigest()}


def execute(cell):
    require_actions()
    system, replicas = cell["system"], cell["replicas"]
    batch = schedule(system, cell["profile"], "full")
    receipt = {**cell, "batch": batch, "status": "unresolved", "source_sha": os.environ["GITHUB_SHA"]}
    path = EVIDENCE/"receipt.json"
    save(path, receipt)
    try:
        initial_replicas = max(2, replicas)
        subprocess.run(["bash", f"scripts/{system}.sh", "up", "full", str(initial_replicas)], check=True)
        if replicas == 1:
            subprocess.run(["bash", f"scripts/{system}.sh", "one"], check=True)
        load = Load(system, cell["seed"], cell["id"])
        precondition(load)
        if system == "train-ticket":
            # Repeat the two full-rate windows and rest used by the previous passing reference.
            for index in (1, 2):
                controlled_block(load, batch, f"warm-{index}", index)
            time.sleep(60)
        inventory = stable_inventory(system, replicas, cell["slots"])
        save(EVIDENCE/"inventory.json", inventory)
        receipt["sample_frame"] = [list(slot) for slot in frame(inventory)]
        healthy_rows = physical_contract(load, "healthy", batch, 3)
        fault_rows = physical_contract(load, "fault", batch, 4) if cell["kind"] == "live" else None
        receipt["healthy"] = measure_block("healthy", send_block(load, "healthy", batch, healthy_rows))
        if cell["kind"] == "model":
            receipt["forecast"] = emit_forecast(load, batch, inventory, "healthy")
            receipt["status"] = "observed"
            return

        # Both cohorts are ready. Recheck the slots immediately before injection.
        inventory = stable_inventory(system, replicas, cell["slots"])
        if [list(slot) for slot in frame(inventory)] != receipt["sample_frame"]:
            raise ValueError("Eligible physical slots changed during the healthy window")
        chosen = selected_ids(inventory, cell["condition"], cell["seed"])
        receipt["fault_mask"] = {"slots": [slot["id"] for slot in inventory["slots"]], "chosen": chosen,
                                 "registered_at": time.time()}
        save(path, receipt)
        receipt["fault_mask"]["before"] = stop(inventory, chosen)
        raw = send_block(load, "fault", batch, fault_rows)
        receipt["fault_mask"]["after"] = verify_stop(inventory, chosen, timeout=5)
        receipt["fault"] = measure_block("fault", raw)
        receipt["status"] = "observed" if receipt["fault"]["complete"] else "unresolved"
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as error:
        receipt["error"] = {"type": type(error).__name__, "text": str(error)[:850]}
    finally:
        save(path, receipt)


def points(cell, forecast):
    if not forecast:
        return None
    values = [forecast["operations"][op]["pbs"][cell["condition"]]["availability"]
              for op in OPERATIONS[cell["system"]]]
    return None if None in values else sum(weight*value for weight, value in zip((.8, .2), values))


def summarize(registration, receipts):
    models = {(x["system"], x["replicas"]): receipts.get(x["id"], {})
                   for x in registration if x["kind"] == "model"}
    groups = {}
    for cell in registration:
        if cell["kind"] != "live":
            continue
        key = (cell["system"], cell["replicas"], cell["condition"])
        if key not in groups:
            groups[key] = {k: cell[k] for k in ("system", "replicas", "condition", "slots", "nominal_fractions", "stopped")}
            groups[key].update(pbs=points(cell, models[key[:2]].get("forecast")), planned=0, observed=[])
        group = groups[key]
        group["planned"] += 1
        receipt = receipts.get(cell["id"], {})
        fault = receipt.get("fault", {})
        if receipt.get("status") == "observed" and fault.get("complete"):
            if models[key[:2]].get("forecast") and receipt["sample_frame"] != models[key[:2]].get("sample_frame"):
                raise ValueError(f"Physical sampling frame disagrees with the forecast for {cell['id']}")
            group["observed"].append({"seed": cell["seed"], "victims": receipt["fault_mask"]["chosen"],
                "fault": fault["observed"]["workload_http"]["point"],
                "healthy": receipt["healthy"]["observed"]["workload_http"]["point"]})
    for group in groups.values():
        values = [x["fault"] for x in group["observed"]]
        group["live_mean"] = mean(values) if values else None
        group["live_sd"] = stdev(values) if len(values) > 1 else None
        group["bias"] = group["pbs"]-group["live_mean"] if values and group["pbs"] is not None else None
    matched = [(g["pbs"], g["live_mean"]) for g in groups.values() if g["bias"] is not None]
    curve_r = None
    if len(matched) >= 3 and all(len(set(axis)) > 1 for axis in zip(*matched)):
        curve_r = correlation(*zip(*matched))
    return {"conditions": list(groups.values()), "paired_conditions": len(matched), "pearson_paired_conditions": curve_r,
            "receipts": receipts}


def report(registration, inputs, output):
    receipts = {}
    for expected in registration:
        file = inputs/expected["id"]/"receipt.json"
        if not file.is_file():
            continue
        receipt = read(file)
        if any(receipt.get(k) != v for k, v in expected.items()) or receipt.get("source_sha") != os.environ["GITHUB_SHA"]:
            raise ValueError(f"Receipt disagrees with registration for {expected['id']}")
        forecast = receipt.get("forecast")
        if forecast and hashlib.sha256((file.parent/"forecast.json").read_bytes()).hexdigest() != forecast["sha256"]:
            raise ValueError(f"Forecast checksum disagrees for {expected['id']}")
        receipts[expected["id"]] = receipt
    summary = summarize(registration, receipts)
    save(output/"results.json", summary)

    def pct(value):
        return "—" if value is None else f"{100*value:.2f}"

    text = ["# ICSE-NIER replication on Fineract and Train Ticket", "",
            "Availability counts HTTP 5xx, transport errors and timeouts on attempted requests. Each live draw uses a fresh deployment.",
            "Fractions that select the same physical count share observations. Workload rates and operation mix are documented in the repository.", "",
            "| System | Target replicas | Nominal fractions | Stopped / eligible | Draws | PBS % | Live % | Bias pp |",
            "|---|---:|---|---:|---:|---:|---:|---:|"]
    for row in summary["conditions"]:
        fractions = ", ".join(f"{ratio:.0%}" for ratio in row["nominal_fractions"])
        text.append(f"| {row['system']} | {row['replicas']} | {fractions} | {row['stopped']}/{row['slots']} | "
                    f"{len(row['observed'])}/{row['planned']} | {pct(row['pbs'])} | {pct(row['live_mean'])} | {pct(row['bias'])} |")
    text += ["", f"Paired conditions {summary['paired_conditions']}/{len(summary['conditions'])}. "
             f"Descriptive Pearson r {summary['pearson_paired_conditions']}.", "",
             "Per-draw healthy and fault rates, masks, missing results and reference hashes are in results.json.", ""]
    (output/"README.md").write_text("\n".join(text), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("matrix")
    build.add_argument("--system", choices=(*PROFILES, "both"), required=True)
    build.add_argument("--draws", choices=(2, 25), type=int, required=True)
    build.add_argument("--seed-base", type=int, default=1)
    build.add_argument("--output", type=Path, required=True)
    measure = commands.add_parser("execute")
    measure.add_argument("--cell", type=json.loads, required=True)
    publication = commands.add_parser("report")
    publication.add_argument("--registration", type=Path, required=True)
    publication.add_argument("--inputs", type=Path, required=True)
    publication.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "matrix":
        if args.seed_base < 1:
            parser.error("--seed-base must be positive")
        registration = cells(args.system, args.draws, args.seed_base)
        save(args.output, registration)
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write(f"matrix={json.dumps({'include': registration}, separators=(',', ':'))}\n")
    elif args.command == "execute":
        execute(args.cell)
    else:
        report(read(args.registration), args.inputs, args.output)


if __name__ == "__main__":
    main()
