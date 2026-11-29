"""Run one prospectively identified cell of the combined transfer study on GitHub."""
import argparse
from datetime import date, timedelta
from fractions import Fraction
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import time

from .campaign import precondition, training_groups
from .capacity import rung
from .combined_faults import capture, named_slot, restore, selected_ids, stop, verify_stop
from .combined_score import score_block, score_pair
from .live import EVIDENCE, RUNTIME, Load, require_actions, save
from .payout_qualification import plan as payout
from .readiness import wait


PROFILES = {"fineract": ("hour", "half-hour"), "train-ticket": ("segment", "train")}


def schedule(system, profile, footprint):
    if profile not in PROFILES[system]:
        raise ValueError(f"Unknown {system} workload {profile}")
    if system == "fineract":
        row = payout(3600 if profile == "hour" else 1800)
        seconds = row["probe_seconds"]
    else:
        from .rail_qualification import plan
        row = plan("g822-115-29s" if profile == "segment" else "d94-1012-60s")
        seconds = row["seconds"]
    rate = Fraction(row["offered_rate_exact"])
    return {"system": system, "footprint": footprint, "profile": profile, "seconds": seconds,
            "rate": {"numerator": rate.numerator, "denominator": rate.denominator},
            "offered": row["offered"], "writes": row["offered_writes"], "deadline_seconds": 2,
            "mix": {"read": 4, "write": 1}}


def date_for(load, index):
    return (date.fromisoformat(load.fixtures.date) + timedelta(days=index)).isoformat()


def physical_contract(load, label, batch, index):
    when = None
    if load.system == "train-ticket":
        from .rail_qualification import verify_trip_fixture
        when = date_for(load, index)
        save(EVIDENCE / f"stock-{label}.json", verify_trip_fixture(load, when, batch["writes"]))
        load.fixtures.ticket_pool = [load.fixtures.register_ticket_user(f"{label}/{i}")
                                     for i in range(batch["writes"])]
    return load.prepare(label, batch["offered"], travel_date=when)


def send_block(load, label, batch, rows, *, endpoint=None):
    rate = batch["offered"] / batch["seconds"]
    vus = max(12, math.ceil(2.5 * rate))
    instrumentation = {"record_starts": True, "preallocated": vus, "max_vus": vus}
    if endpoint is not None:
        instrumentation["base"] = endpoint
    return load.run(label, batch["seconds"], rate, batch["deadline_seconds"], rows,
                    defer=True, instrumentation=instrumentation)


def forecast(load, batch, inventory):
    from .combined_model import acquire
    timing = {}

    def mark(point):
        timing[point] = time.time()
        save(EVIDENCE / "acquisition-timing.json", timing)

    replicas, rate = inventory["replicas"], Fraction(**batch["rate"])
    mark("qualification_started")
    if load.system == "train-ticket":
        from .rail_qualification import verify_trip_fixture
        save(EVIDENCE / "stock-discovery.json", verify_trip_fixture(load, date_for(load, 1), batch["writes"]))
    # This healthy cell also tests the independently deployed starting configuration.
    until = time.monotonic() + 45 * 60
    extra = {"ticket_users": batch["writes"]} if load.system == "train-ticket" else {}
    stage = rung(load, replicas, rate, 1, until, seconds=batch["seconds"], **extra)
    mark("qualification_ended")
    stage["finished_at"] = time.time()
    save(EVIDENCE / "qualification.json", stage)
    if stage["status"] != "pass":
        return "unqualified"
    scored = score_block(EVIDENCE / "blocks" / stage["block"])
    baseline = {op: {k: item["http"][k] for k in ("lo", "hi", "point")}
                for op, item in scored["operations"].items()}
    save(EVIDENCE / "healthy-http-baseline.json", {"produced_at": time.time(), "operations": baseline})
    mark("pbs_install_started")
    subprocess.run(["bash", "scripts/pbs.sh"], check=True)
    mark("pbs_install_ended")
    mark("native_capture_started")
    time.sleep(7)
    native = training_groups(load.system, [stage["block"]], "native")
    mark("native_capture_ended")

    def supplement():
        process = subprocess.run(["bash", "scripts/obi.sh", load.system], capture_output=True,
                                 text=True, timeout=200)
        save(EVIDENCE / "obi-start.json", {"exit": process.returncode, "diagnostic": process.stderr[-700:]})
        if process.returncode != 0:
            return []
        label = "supplement"
        rows = physical_contract(load, label, batch, 2)
        block = send_block(load, label, batch, rows)
        load.reconcile(label)
        if block["started"] != batch["offered"] or block["generator_exit"]:
            raise RuntimeError("The supplemental acquisition did not deliver the scheduled requests")
        time.sleep(7)
        return training_groups(load.system, [label], "obi")

    mark("model_started")
    results = acquire(load.system, load.seed, replicas, inventory, native, supplement,
                      withdrawal_slot=named_slot(load.system) if replicas == 2 else None, batch=batch)
    mark("model_ended")
    results["healthy_http_baseline"] = baseline
    results["produced_at"] = time.time()
    path = EVIDENCE / "forecast.json"
    save(path, results)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    (EVIDENCE / "forecast.sha256").write_text(digest + "  forecast.json\n")
    return "complete"


def restore_connection(system, replicas):
    if system == "train-ticket":
        # A port-forward follows one pod, not a Service after that pod has been replaced.
        env = {**os.environ, "KUBECONFIG": str((RUNTIME / "kubeconfig").resolve())}
        port = subprocess.check_output(["kubectl", "-n", "transfer", "get", "svc", "ts-gateway-service",
                                       "-o", "jsonpath={.spec.ports[0].port}"], text=True, env=env).strip()
        import socket
        try:
            with socket.create_connection(("127.0.0.1", 18080), timeout=2):
                pass
        except OSError:
            with (RUNTIME / "forward-restored.log").open("a") as log:
                subprocess.Popen(["kubectl", "-n", "transfer", "port-forward", "svc/ts-gateway-service",
                                  f"18080:{port}"], env=env, stdout=log, stderr=log)
    wait(system, replicas, timeout=240)
    # Readiness for Fineract covers the API tier. SQL also has to be back before auditing a database outage.
    until = time.monotonic() + 150
    while time.monotonic() < until:
        try:
            q = subprocess.run(["bash", f"scripts/{system}.sh", "sql", "SELECT 1"], capture_output=True, timeout=30)
        except subprocess.TimeoutExpired:
            continue
        if q.returncode == 0:
            return
        time.sleep(2)
    raise RuntimeError("Storage did not recover for independent reconciliation")


def frame(inventory):
    return sorted((s["id"], s["service"]) for s in inventory["slots"])


def measure(load, batch, inventory, condition, registered):
    if frame(inventory) != frame(registered):
        raise ValueError("Fresh physical inventory differs from the registered sampling frame")
    chosen = selected_ids(inventory, condition, load.seed)
    hit_first = load.seed % 2 == 0
    order = ("fault", "healthy") if hit_first else ("healthy", "fault")
    rows = {label: physical_contract(load, label, batch, index) for index, label in enumerate(order, 1)}
    mask = {"condition": condition, "chosen": chosen, "arm_order": order, "registered_at": time.time()}
    save(EVIDENCE / "mask.json", mask)
    for label in order:
        if label == "healthy":
            send_block(load, label, batch, rows[label])
            load.reconcile(label)
            continue
        try:
            mask["action_started_at"] = time.time()
            mask["before_traffic"] = stop(inventory, chosen)
            if condition == "withdraw":
                wait(load.system, 1, timeout=180)
            send_block(load, label, batch, rows[label])
            mask["after_traffic"] = verify_stop(inventory, chosen, timeout=2)
        finally:
            save(EVIDENCE / "mask.json", mask)
            restore(inventory, chosen)
            restore_connection(load.system, inventory["replicas"])
        load.reconcile(label)
    pair = score_pair(EVIDENCE / "blocks/healthy", EVIDENCE / "blocks/fault")
    save(EVIDENCE / "pair.json", pair)


def main():
    require_actions()
    parser = argparse.ArgumentParser()
    parser.add_argument("--cell", required=True, type=json.loads)
    args = parser.parse_args()
    cell = args.cell
    system, replicas, profile, role = (cell[k] for k in ("system", "replicas", "profile", "role"))
    batch = schedule(system, profile, cell["footprint"])
    path = EVIDENCE / "cell.json"
    receipt = {**cell, "status": "starting", "started_at": time.time(), "batch": batch,
               "source_sha": os.environ["GITHUB_SHA"], "source_run": os.environ["GITHUB_RUN_ID"],
               "source_attempt": os.environ["GITHUB_RUN_ATTEMPT"]}
    save(path, receipt)
    try:
        for key, sealed in (("forecast_sha256", Path("reference/forecast.json")),
                            ("direct_sha256", Path("reference/direct/direct.json"))):
            if sealed.is_file():
                receipt[key] = hashlib.sha256(sealed.read_bytes()).hexdigest()
        # Both subjects can bring up the published two-instance configuration. Establish
        # the one-instance deployment before measuring its healthy state or preparing data.
        subprocess.run(["bash", f"scripts/{system}.sh", "up", cell["footprint"], "2"], check=True)
        if replicas == 1:
            subprocess.run(["bash", f"scripts/{system}.sh", "one"], check=True)
        receipt["deployed_at"] = time.time()
        load = Load(system, cell["seed"], f"combined-{role}-{profile}-{replicas}-{cell['condition']}")
        precondition(load)
        receipt["preconditioned_at"] = time.time()
        inventory = capture(system, replicas)
        save(EVIDENCE / "inventory.json", inventory)
        if role == "forecast":
            receipt["status"] = forecast(load, batch, inventory)
        else:
            registered = json.loads(Path("reference/inventory.json").read_text())
            measure(load, batch, inventory, cell["condition"], registered)
            receipt["status"] = "complete"
    except Exception as error:
        receipt.update(status="unresolved", error_type=type(error).__name__, error=str(error)[:750])
        raise
    finally:
        receipt["finished_at"] = time.time()
        save(path, receipt)


if __name__ == "__main__":
    main()
