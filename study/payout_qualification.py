"""Short, GitHub-only checks of the two exact synthetic Fineract payout rates."""
import argparse
from fractions import Fraction
import os
from pathlib import Path
import subprocess
import time

from .campaign import precondition, read
from .capacity import DEADLINE, rung
from .combined_score import score_block
from .live import EVIDENCE, OPERATIONS, Load, require_actions, save


WINDOWS = (3600, 1800)
BATCH_OPERATIONS = 500_000
SECONDS = 36
REPLICAS = 2


def plan(window):
    rate = Fraction(BATCH_OPERATIONS, window)
    count = int(rate*SECONDS)
    return {"payout_window_seconds": window, "probe_seconds": SECONDS,
            "offered_rate_exact": str(rate), "offered_per_second": float(rate),
            "offered": count, "offered_reads": 4*count//5, "offered_writes": count//5}


def measure(window, deadline_at):
    budget_end = time.monotonic()+deadline_at-time.time()
    rate = Fraction(BATCH_OPERATIONS, window)
    report = {**plan(window), "status": "running", "reason": "measurement_incomplete"}
    path = EVIDENCE/"payout.json"
    save(path, report)
    reason = "fixture_or_startup_failure"
    try:
        load = Load("fineract", 0, f"payout-qualification-{window}")
        precondition(load)
        reason = "fixture_generator_or_infrastructure_error"
        record = rung(load, REPLICAS, rate, 1, budget_end, seconds=SECONDS)
        report.update(status=record["status"], reason=record["reason"], measurement=record)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        report.update(status="unresolved", reason=reason, error_type=type(error).__name__, error=str(error)[:500])
    temporary = path.with_suffix(".tmp")
    save(temporary, report)
    temporary.replace(path)
    stage = report.get("measurement", {})
    observed = stage.get("schedule", {}).get("observed_start_rate")
    correctness = ", ".join(f"{op} {v['correct_by_2s']}/{v['offered']}, p95 {v['p95_ms']} ms"
                            for op, v in stage.get("operations", {}).items())
    print(f"Fineract {window}s payout, {rate} offered ops/s, {observed} observed starts/s: "
          f"{report['status']} ({report['reason']}); {correctness}", flush=True)


def collect(root, output, run_id, run_attempt, source_sha):
    results = []
    summary = ["# Fineract short payout qualification", "",
               "Each independent deployment had a target of two healthy API replicas. The 36-second probe "
               "uses the exact synthetic payout rates. A pass requires at least 99% correct for each class "
               "within 2 seconds, with write effects verified by SQL. The probe covers 36 seconds of each modeled window.", "",
               "| Modeled window | Offered ops/s | Observed starts/s | Reads correct / offered, p95 | "
               "Credits correct / offered, p95 | Recorded status and objective evidence |",
               "|---:|---:|---:|---|---|---|"]
    for window in WINDOWS:
        folder = root/f"payout-qualification-{window}-attempt-{run_attempt}"
        job = read(folder/"job.json") if (folder/"job.json").is_file() else None
        expected = plan(window)
        report = read(folder/"payout.json") if (folder/"payout.json").is_file() else None
        if job and (job["system"], job["phase"], job["replicas"], str(job["run_id"]), str(job["run_attempt"]),
                    job["source_sha"]) != ("fineract", "payout", REPLICAS, run_id, run_attempt, source_sha):
            raise ValueError(f"Unexpected workflow provenance in {folder}")
        if report and any(report.get(key) != value for key, value in expected.items()):
            raise ValueError(f"Unexpected payout schedule in {folder}")
        if not job or not report or report["status"] == "running":
            reason = job["status"] if job and job["exit"] else "measurement_report_missing"
            report = {**expected, "status": "unresolved", "reason": reason}
        stage = report.get("measurement", {})
        block = folder/"blocks"/stage.get("block", "load-1")
        outcomes = score_block(block)["operations"] if (block/"block.json").is_file() else {}
        bounds = {op: {"correct_lower": outcome["business"]["yes"],
                       "correct_upper": outcome["business"]["yes"]+outcome["business"]["unknown"],
                       "offered": outcome["offered"],
                       "fraction_lower": outcome["business"]["lo"], "fraction_upper": outcome["business"]["hi"]}
                  for op, outcome in outcomes.items()}
        evidence = "indeterminate"
        if any(row["fraction_upper"] is not None and row["fraction_upper"] < .99 for row in bounds.values()):
            evidence = "observed objective violation"
        elif report["status"] == "pass" and bounds and all(row["fraction_lower"] is not None and row["fraction_lower"] >= .99 for row in bounds.values()):
            evidence = "objective met in this probe"
        database_log = root/"postgresql-diagnostics"/f"{window}.log"
        db_connection_exhaustion = database_log.is_file() and "remaining connection slots are reserved" in database_log.read_text(encoding="utf-8")
        results.append({**report, "job": job, "business_bounds": bounds, "objective_evidence": evidence,
                        "postgresql_connection_slot_exhaustion_witnessed": db_connection_exhaustion})
        observed = stage.get("schedule", {}).get("observed_start_rate")
        actual = f"{observed:.2f}" if observed is not None else "—"
        operations = stage.get("operations", {})
        cells = []
        for op in OPERATIONS["fineract"]:
            data = operations.get(op)
            if data:
                p95 = f"{data['p95_ms']} ms" if data["p95_ms"] is not None else "—"
                bound = bounds.get(op)
                if bound:
                    lower, upper = bound["correct_lower"], bound["correct_upper"]
                    count = str(lower) if lower == upper else f"{lower}–{upper}"
                    fraction = "" if lower == upper else f" ({100*lower/data['offered']:.2f}–{100*upper/data['offered']:.2f}%)"
                    cells.append(f"{count}/{data['offered']}{fraction}, {p95}")
                else:
                    cells.append(f"bounds unavailable, {p95}")
            else:
                cells.append("—")
        status = f"{report['status']} ({report['reason'].replace('_', ' ')})"
        offered = f"{expected['offered_per_second']:.2f} ({expected['offered_rate_exact']} exact)"
        summary.append(f"| {window//60} min | {offered} | {actual} | {cells[0]} | {cells[1]} | {status}. {evidence}. |")
    summary += ["", "The original cell status and evidence are retained. The credit upper bound includes valid, timely "
                "acknowledgements that lack audit proof. The lower bound counts credits with verified audit proof. "
                "Read counts describe observed, timely responses matching the expected fixture. A failed post-load SQL fixture check "
                "remains recorded in the cell status.", ""]
    if any(row["postgresql_connection_slot_exhaustion_witnessed"] for row in results):
        summary += ["PostgreSQL reported only reserved connection slots remaining during the failed audit. The release contains the "
                    "original diagnostics and number of unknown credits.", ""]
        for row in results:
            credit = row.get("measurement", {}).get("operations", {}).get("deposit")
            proof = row["business_bounds"].get("deposit")
            if row["postgresql_connection_slot_exhaustion_witnessed"] and credit and proof:
                unknown = proof["correct_upper"]-proof["correct_lower"]
                summary += [f"In the {row['payout_window_seconds']//60}-minute profile, {credit['timeouts']:,} credit requests "
                            f"timed out and {credit['client_status'].get('500', 0):,} returned HTTP 500. "
                            f"The audit could not verify {unknown:,} otherwise timely credit acknowledgements.", ""]
    save(output/"payout.json", {"system": "fineract", "replicas": REPLICAS, "batch_operations": BATCH_OPERATIONS,
                               "deadline_seconds": DEADLINE, "correctness_threshold": .99, "source_run": run_id,
                               "source_sha": source_sha, "attempt": run_attempt, "cells": results})
    (output/"README.md").write_text("\n".join(summary)+"\n", encoding="utf-8")


if __name__ == "__main__":
    require_actions()
    parser = argparse.ArgumentParser()
    phases = parser.add_subparsers(dest="phase", required=True)
    measurement = phases.add_parser("measure")
    measurement.add_argument("--window", required=True, type=int, choices=WINDOWS)
    measurement.add_argument("--deadline-at", required=True, type=int)
    publication = phases.add_parser("report")
    publication.add_argument("--input", required=True, type=Path)
    publication.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.phase == "measure":
        measure(args.window, args.deadline_at)
    else:
        collect(args.input, args.output, os.environ["GITHUB_RUN_ID"], os.environ["GITHUB_RUN_ATTEMPT"], os.environ["GITHUB_SHA"])
