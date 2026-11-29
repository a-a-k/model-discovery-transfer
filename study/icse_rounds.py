"""Run and resume batches of the registered ICSE random-outage series."""

import argparse
from collections import Counter
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
from statistics import mean, stdev
import subprocess
import time

import yaml

from .campaign import precondition
from .combined_campaign import date_for, frame, physical_contract, restore_connection, schedule, send_block
from .combined_faults import distinct_levels, restore, selected_ids, stop, verify_stop
from .icse_replication import PROFILES, controlled_block, measure_block, stable_inventory
from .live import EVIDENCE, OPERATIONS, Load, read_client_events, require_actions, save


ERRORS = (OSError, KeyError, RuntimeError, ValueError, subprocess.SubprocessError)
DRAW_COUNT = 25
ROUND_COUNT = 250


def read_state(path):
    with gzip.open(path, "rt", encoding="utf-8") as source:
        return json.load(source)


def write_state(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as output:
        json.dump(value, output, separators=(",", ":"), allow_nan=False)


def checkpoint(path, record):
    temporary = path.with_suffix(".tmp")
    save(temporary, record)
    temporary.replace(path)


def frame_digest(rows):
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()


def compact_mask(receipt):
    return {key: value for key, value in receipt.items() if key != "alive"} | {
        "surviving_instances": len(receipt["alive"]), "survivor_ids_sha256": frame_digest(receipt["alive"])}


def initial(system, mode, campaign, forecast_run, original, source_sha):
    profile, base_slots = PROFILES[system]
    series = {}
    for copies in (1, 3):
        model = original["receipts"][f"{system}-r{copies}-model"]
        n = base_slots+copies-1
        if model["slots"] != n or len(model["sample_frame"]) != n or not model.get("forecast"):
            raise ValueError(f"Registered model lacks the matching inventory for {system}, {copies} copies")
        for k, nominal in distinct_levels(n).items():
            condition = f"k{k}"
            operators = model["forecast"]["operations"]
            points = {op: operators[op]["pbs"][condition]["availability"] for op in OPERATIONS[system]}
            if any(point is None for point in points.values()):
                raise ValueError(f"Registered model lacks a forecast for {system}/{copies}/{condition}")
            for seed in range(1, (DRAW_COUNT if mode == "full" else 1)+1):
                label = f"{system}-r{copies}-{condition}-s{seed}"
                series[label] = {"id": label, "system": system, "profile": profile, "replicas": copies,
                    "slots": n, "frame_sha256": frame_digest(model["sample_frame"]), "condition": condition, "stopped": k,
                    "nominal_fractions": nominal, "seed": seed, "forecast": points, "rounds": [], "errors": []}
    return {"campaign": campaign, "system": system, "mode": mode, "source_sha": source_sha,
            "forecast_run": forecast_run, "forecast_results_sha256": hashlib.sha256(original["_bytes"]).hexdigest(),
            "target": ROUND_COUNT if mode == "full" else 2, "wave": 0, "series": series,
            "consecutive_stalled_waves": 0}


def planned_jobs(state):
    return [{k: row[k] for k in ("id", "system", "profile", "replicas", "slots", "frame_sha256", "condition", "seed")}
            | {"first_round": len(row["rounds"])+1, "target": state["target"]}
            for row in state["series"].values() if len(row["rounds"]) < state["target"]]


def prepare(args):
    sha = os.environ["GITHUB_SHA"]
    if args.previous:
        state = read_state(args.previous)
        if (state["system"], state["mode"], state["campaign"], state["source_sha"], state["forecast_run"]) != (
                args.system, args.mode, args.campaign, sha, args.forecast_run):
            raise ValueError("The checkpoint has different experiment inputs")
    else:
        raw = args.forecast.read_bytes()
        original = json.loads(raw)
        original["_bytes"] = raw
        state = initial(args.system, args.mode, args.campaign, args.forecast_run, original, sha)
    jobs = planned_jobs(state)
    if not jobs or len(jobs) > 256:
        raise ValueError("The checkpoint needs between 1 and 256 series")
    write_state(args.output, state)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        output.write("matrix="+json.dumps({"include": jobs}, separators=(",", ":"))+"\n")
        output.write(f"wave={state['wave']+1}\n")


def configure_retention():
    # Model acquisition is already frozen. Retain local telemetry across fault/recovery
    # without filling the runner disk during hours of traffic.
    path = Path("deploy/collector.yaml")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["exporters"]["file"]["rotation"] = {"max_megabytes": 64, "max_backups": 3}
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def availability(label, raw):
    score = measure_block(label, raw)
    if not score["complete"]:
        raise ValueError("Generator or HTTP logs did not cover the registered sequence of attempts")
    observed = score["observed"]
    folder = EVIDENCE/"blocks"/label
    counters = {op: Counter() for op in observed["operations"]}
    for event in read_client_events(folder/"client.jsonl"):
        if event.get("event") == "finish":
            key = str(event["status"]) if event["status"] else f"transport:{event.get('error_code', 0)}"
            counters[event["op"]][key] += 1
    return {"http": {op: value["http"]["point"] for op, value in observed["operations"].items()},
            "codes": {op: dict(values) for op, values in counters.items()}, "overall": observed["workload_http"]["point"],
            "attempts": observed["attempted_known"], "offered": observed["offered"],
            "http_timeout_seconds": observed["client_timeout_seconds"], "started_at": raw["started_at"],
            "ended_at": raw["ended_at"], "max_start_delay_ms": score["schedule"]["max_start_delay_ms"],
            "events_sha256": hashlib.sha256((folder/"client.jsonl").read_bytes()).hexdigest()}


def restore_round(system, replicas, inventory, chosen):
    # Bring shared state and service discovery back before the application tier
    # reconnects. The outgoing healthy probe verifies that readiness is real.
    service_by_slot = {slot["id"]: slot["service"] for slot in inventory["slots"]}
    infrastructure = [slot for slot in chosen if service_by_slot[slot] in ("db", "tsdb", "nacos", "rabbitmq")]
    rollout_timeout = 42*60 if system == "train-ticket" else 300
    if infrastructure:
        restore(inventory, infrastructure, rollout_timeout=rollout_timeout)
        if any(service_by_slot[slot] in ("db", "tsdb") for slot in infrastructure):
            until = time.monotonic()+180
            while True:
                try:
                    sql = subprocess.run(["bash", f"scripts/{system}.sh", "sql", "SELECT 1"],
                                         capture_output=True, timeout=25)
                except subprocess.TimeoutExpired:
                    if time.monotonic() >= until:
                        raise
                else:
                    if sql.returncode == 0:
                        break
                    if time.monotonic() >= until:
                        raise RuntimeError("Database did not recover before application tiers")
                time.sleep(3)
    remaining = sorted(set(chosen)-set(infrastructure))
    if remaining:
        restore(inventory, remaining, rollout_timeout=rollout_timeout)
    restore_connection(system, replicas)


def verify_health(load, number, date_index, probe_account, finish_by):
    when = date_for(load, date_index) if load.system == "train-ticket" else None
    until = min(time.monotonic()+240, finish_by)
    attempts = []
    while time.monotonic() < until:
        label = f"health-{number:03}-{len(attempts)+1:02}"
        try:
            if when is not None:
                load.fixtures.refresh_ticket_identity()
                load.fixtures.ticket_pool = [load.fixtures.register_ticket_user(label)]
            rows = load.prepare(label, 5, travel_date=when,
                                deposit_accounts=[probe_account] if probe_account is not None else None)
            raw = load.run(label, 5, 1, 60, rows, defer=True)
            client = read_client_events(EVIDENCE/"blocks"/label/"client.jsonl")
            if raw["started"] == len(client) == 5 and all(event.get("ack") is True for event in client):
                return {"requests": 5, "started_at": raw["started_at"], "ended_at": raw["ended_at"],
                        "travel_date": when, "previous_failed_probes": attempts}
            attempts.append({"statuses": dict(Counter(event["status"] for event in client))})
        except ERRORS as error:
            attempts.append({"error": type(error).__name__, "text": str(error)[:240]})
        time.sleep(min(5, max(0, until-time.monotonic())))
    raise RuntimeError(f"Application did not pass the pre-fault functional probe: {attempts[-3:]}")


def worker(cell, wave):
    require_actions()
    path = EVIDENCE/"round-worker.json"
    system, replicas = cell["system"], cell["replicas"]
    batch = schedule(system, cell["profile"], "full")
    finish_by = time.monotonic()+340*60
    result = {"id": cell["id"], "wave": wave, "source_sha": os.environ["GITHUB_SHA"], "rounds": [],
              "first_round": cell["first_round"], "active_round": cell["first_round"], "phase": "deploy",
              "runner": {"cpu": os.cpu_count(), "memory": Path("/proc/meminfo").read_text().splitlines()[0]}}
    checkpoint(path, result)
    try:
        configure_retention()
        subprocess.run(["bash", f"scripts/{system}.sh", "up", "full", str(max(2, replicas))], check=True)
        if replicas == 1:
            subprocess.run(["bash", f"scripts/{system}.sh", "one"], check=True)
        load = Load(system, cell["seed"], f"{cell['id']}-wave-{wave}")
        precondition(load)
        if system == "train-ticket":
            for i in (1, 2):
                controlled_block(load, batch, f"warm-{i}", i)
            time.sleep(60)
        rows = physical_contract(load, "healthy", batch, 3)
        bank_accounts = [row["account"] for row in rows if row["op"] == "deposit"] if system == "fineract" else None
        probe_account = load.fixtures.account("recovery-probe") if bank_accounts is not None else None
        result["baseline"] = availability("healthy", send_block(load, "healthy", batch, rows))
        checkpoint(path, result)
        cycles = []
        for number in range(cell["first_round"], cell["target"]+1):
            if finish_by-time.monotonic() < max(120, max(cycles, default=0))+60:
                break
            start = time.monotonic()
            result.update(active_round=number, phase="prepare")
            checkpoint(path, result)
            label = f"fault-{number:03}"
            # Keep dates within the tested booking horizon. Each round gets new
            # users and a separate operation ID regardless of the travel date.
            date_index = 1+(number-1)%7
            probe = verify_health(load, number, date_index, probe_account, finish_by)
            rows = (load.prepare(label, batch["offered"], deposit_accounts=bank_accounts) if bank_accounts is not None
                    else physical_contract(load, label, batch, date_index))
            inventory = stable_inventory(system, replicas, cell["slots"])
            if frame_digest(frame(inventory)) != cell["frame_sha256"]:
                raise ValueError("Physical inventory differs from the frozen forecast")
            chosen = selected_ids(inventory, cell["condition"], f"icse-rounds/{cell['seed']}/{number}")
            sample = {"round": number, "chosen": chosen, "precheck": probe}
            result.update(phase="inject", current=sample)
            checkpoint(path, result)
            sample["confirmed_before"] = compact_mask(stop(inventory, chosen))
            raw = send_block(load, label, batch, rows)
            sample["confirmed_after"] = compact_mask(verify_stop(inventory, chosen, timeout=5))
            sample["observed"] = availability(label, raw)
            result["rounds"].append(sample)
            result.pop("current")
            result["phase"] = "restore"
            checkpoint(path, result)
            restore_start = time.monotonic()
            restore_round(system, replicas, inventory, chosen)
            stable_inventory(system, replicas, cell["slots"])
            sample["restore_seconds"] = time.monotonic()-restore_start
            cycles.append(time.monotonic()-start)
            sample["cycle_seconds"] = cycles[-1]
            checkpoint(path, result)
            # All aggregate verdicts and the client-file checksum are already
            # durable in the checkpoint. Keep the first raw round on this VM.
            if number != cell["first_round"]:
                shutil.rmtree(EVIDENCE/"blocks"/label)
                for folder in (EVIDENCE/"blocks").glob(f"health-{number:03}-*"):
                    shutil.rmtree(folder)
        result["phase"] = "finished" if len(result["rounds"])+cell["first_round"]-1 == cell["target"] else "runner_budget"
    except ERRORS as error:
        result["error"] = {"type": type(error).__name__, "text": str(error)[:900]}
    finally:
        result["finished_at"] = time.time()
        checkpoint(path, result)


def merge(state, artifact_folder):
    wave = state["wave"]+1
    jobs = {row["id"]: row for row in planned_jobs(state)}
    completed = 0
    for label, cell in jobs.items():
        destination = state["series"][label]
        path = artifact_folder/f"round-{label}"/"round-worker.json"
        if not path.is_file():
            destination["errors"].append({"wave": wave, "phase": "runner", "error": "checkpoint_missing"})
            continue
        record = json.loads(path.read_bytes())
        if (record["id"], record["wave"], record["source_sha"], record["first_round"]) != (
                label, wave, state["source_sha"], cell["first_round"]):
            raise ValueError(f"Invalid checkpoint provenance for {label}")
        for index, entry in enumerate(record["rounds"], cell["first_round"]):
            if entry["round"] != index or index > state["target"]:
                raise ValueError(f"Non-contiguous round numbering for {label}")
            destination["rounds"].append({"wave": wave, **entry})
            completed += 1
        if record.get("error"):
            destination["errors"].append({k: record.get(k) for k in ("wave", "phase", "active_round", "error", "current")})
    state["wave"] = wave
    state["consecutive_stalled_waves"] = 0 if completed else state["consecutive_stalled_waves"]+1
    return completed


def publish(args):
    state = read_state(args.registration)
    new = merge(state, args.artifacts)
    write_state(args.output/"state.json.gz", state)
    groups = {}
    for series in state["series"].values():
        groups.setdefault((series["replicas"], series["condition"]), []).append(series)
    text = ["# ICSE-NIER repeated random-outage series", "",
            f"Campaign {state['campaign']}. Stage {state['mode']}. Wave {state['wave']}. New confirmed rounds {new}.",
            f"Target {state['target']} fault rounds per independent series. Source forecast run {state['forecast_run']}.",
            f"Experiment source revision `{state['source_sha']}` is pinned by `icse-rounds-source-{state['campaign']}`.", "",
            "| Replicas | Level | Finished series | Measured rounds | PBS HTTP availability | Live mean | Between-series SD |",
            "|---:|---|---:|---:|---:|---:|---:|"]
    for (copies, condition), rows in groups.items():
        finished = [mean(round_["observed"]["overall"] for round_ in row["rounds"])
                    for row in rows if len(row["rounds"]) == state["target"]]
        n = sum(len(row["rounds"]) for row in rows)
        forecast = rows[0]["forecast"]
        expect = sum(weight*forecast[op] for weight, op in zip((.8, .2), OPERATIONS[state["system"]]))
        observed = f"{mean(finished):.2%}" if finished else "—"
        spread = f"{stdev(finished):.2%}" if len(finished) > 1 else "—"
        text.append(f"| {copies} | {condition} | {len(finished)}/{len(rows)} | {n}/{len(rows)*state['target']} | "
                    f"{expect:.2%} | {observed} | {spread} |")
    pending = bool(planned_jobs(state))
    continue_ = state["mode"] == "full" and pending and state["consecutive_stalled_waves"] < 2
    save(args.output/"progress.json", {"campaign": state["campaign"], "system": state["system"],
        "wave": state["wave"], "complete": not pending, "continues": continue_, "new": new,
        "observed": sum(len(row["rounds"]) for row in state["series"].values()),
        "target": len(state["series"])*state["target"]})
    text += ["", "Live means weight completed series equally. The checkpoint includes every observed fault mask, "
             "HTTP count, restoration duration, and setup failure.", ""]
    (args.output/"README.md").write_text("\n".join(text), encoding="utf-8")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        output.write(f"continue={str(continue_).lower()}\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("prepare")
    plan.add_argument("--system", choices=PROFILES, required=True)
    plan.add_argument("--mode", choices=("pilot", "full"), required=True)
    plan.add_argument("--campaign", required=True)
    plan.add_argument("--forecast-run", required=True)
    plan.add_argument("--forecast", type=Path)
    plan.add_argument("--previous", type=Path)
    plan.add_argument("--output", type=Path, required=True)
    measure = commands.add_parser("worker")
    measure.add_argument("--cell", type=json.loads, required=True)
    measure.add_argument("--wave", type=int, required=True)
    final = commands.add_parser("publish")
    final.add_argument("--registration", type=Path, required=True)
    final.add_argument("--artifacts", type=Path, required=True)
    final.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args)
    elif args.command == "worker":
        worker(args.cell, args.wave)
    else:
        publish(args)


if __name__ == "__main__":
    main()
