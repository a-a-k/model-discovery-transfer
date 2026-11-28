"""Collect a single Fineract arm on an isolated, disposable Actions runner."""

import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import time

from .campaign import precondition
from .combined_campaign import physical_contract, send_block
from .combined_faults import capture, restore, stop, verify_stop
from .combined_score import score_block
from .finite_bank import SYSTEM, digest, frozen, planned_cell, read, validate_inventory
from .live import EVIDENCE, Load, require_actions, save


def check_window(inventory, chosen, before, block, after):
    validate_inventory(inventory)
    ids = {s["id"]: s["uid"] for s in inventory["slots"]}
    expected = {ids[s] for s in chosen}
    for receipt in (before, after):
        if set(receipt["absent"]) != expected or set(receipt["alive"]) != set(ids.values()) - expected:
            raise ValueError("The requested physical mask did not bracket the traffic")
    if not before["observed_at"] <= block["started_at"] < block["ended_at"] <= after["observed_at"]:
        raise ValueError("Traffic falls outside the independently checked mask window")


def collect(registration, cell_id, direct=None):
    require_actions()
    plan = frozen(registration)
    cell = planned_cell(plan, cell_id)
    if (plan["run"] != os.environ["GITHUB_RUN_ID"] or plan["workflow_sha"] != os.environ["GITHUB_SHA"]
            or os.environ["GITHUB_RUN_ATTEMPT"] != "1" or (cell["role"] == "validation") != bool(direct)):
        raise ValueError("The requested arm does not belong to this prospectively registered run")
    receipt = {"run": plan["run"], "workflow_sha": plan["workflow_sha"], "cell": cell,
               "registration_sha256": digest(registration), "started_at": time.time(), "status": "starting", "score": None}
    if direct:
        direct_seal = frozen(direct)
        if (direct_seal["registration_sha256"] != digest(registration) or direct_seal["run"] != plan["run"]
                or direct_seal["frozen_at"] > receipt["started_at"]):
            raise ValueError("Direct forecast must be sealed before validation")
        receipt["direct_sha256"] = digest(direct)
    path = EVIDENCE / "result.json"
    save(path, receipt)
    try:
        subprocess.run(["bash", "scripts/fineract.sh", "up", "full", "2"], check=True)
        load = Load(SYSTEM, cell["seed"], "finite-bank-" + cell["id"])
        precondition(load)
        inventory = capture(SYSTEM, 2)
        validate_inventory(inventory)
        save(EVIDENCE / "inventory.json", inventory)
        identity = "\n".join(sorted(s["uid"] for s in inventory["slots"]))
        receipt["deployment_fingerprint"] = hashlib.sha256(identity.encode()).hexdigest()
        receipt["cohort"] = load.namespace
        rows = physical_contract(load, "measurement", plan["batch"], 1)
        chosen = [] if cell["state"] == "healthy" else [cell["state"]]
        proof = {"slots": chosen, "registered_at": time.time()}
        try:
            proof["before"] = stop(inventory, chosen) if chosen else verify_stop(inventory, [])
            block = send_block(load, "measurement", plan["batch"], rows)
            proof["after"] = verify_stop(inventory, chosen, timeout=2)
            check_window(inventory, chosen, proof["before"], block, proof["after"])
        finally:
            save(EVIDENCE / "mask.json", proof)
            if chosen:
                try:
                    restore(inventory, chosen)
                except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
                    receipt["restore_error"] = str(exc)[:500]
        # The matched healthy arm lives on a separate runner. Only SQL access is
        # needed for post-window reconciliation; API recovery cannot select observations.
        if cell["state"] == "db":
            until = time.monotonic() + 120
            while time.monotonic() < until:
                try:
                    query = subprocess.run(["bash", "scripts/fineract.sh", "sql", "SELECT 1"],
                                           capture_output=True, text=True, timeout=20)
                    if query.returncode == 0 and query.stdout.strip() == "1":
                        break
                except subprocess.TimeoutExpired:
                    pass
                time.sleep(2)
        try:
            load.reconcile("measurement")
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            receipt["audit_error"] = str(exc)[:500]
        folder = EVIDENCE / "blocks/measurement"
        score = score_block(folder)
        receipt.update(score=score, status="measured", mask=chosen, audit_entries=len(read(folder / "audit.json"))
                       if (folder / "audit.json").is_file() else 0, generator_exit=block.get("generator_exit"),
                       timing={k: block[k] for k in ("started_at", "ended_at")})
    except Exception as exc:
        receipt.update(status="unresolved", error_type=type(exc).__name__, error=str(exc)[:600])
        raise
    finally:
        receipt["finished_at"] = time.time()
        save(path, receipt)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registration", required=True, type=Path)
    parser.add_argument("--cell", required=True)
    parser.add_argument("--direct", type=Path)
    args = parser.parse_args()
    collect(args.registration, args.cell, args.direct)
