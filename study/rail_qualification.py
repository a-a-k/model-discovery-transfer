"""Two scenario-based healthy Train Ticket workload qualifications."""
import argparse
from datetime import date, timedelta
from fractions import Fraction
import json
import os
from pathlib import Path
import subprocess
import time

from .campaign import precondition, read
from .capacity import DEADLINE, rung
from .fixtures import ROUTE, TRIP
from .live import EVIDENCE, Load, read_client_events, require_actions, save


REPLICAS = 2
CASES = {
    "g822-115-29s": {"seconds": 29, "writes": 115,
                     "historical": "G822: 115 short seats sold; waitlist after 29 seconds"},
    "d94-1012-60s": {"seconds": 60, "writes": 1012,
                     "historical": "D94/91: 1,012 reported seats; 10,853 interested passengers in one minute"},
}


def plan(case):
    if case not in CASES:
        raise ValueError(f"Unknown rail qualification case: {case}")
    seconds = CASES[case]["seconds"]
    writes = CASES[case]["writes"]
    offered = writes * 5
    rate = Fraction(offered, seconds)
    return {"case": case, "historical_context": CASES[case]["historical"],
            "interpretation": "scenario target; not an observed Train Ticket arrival rate",
            "seconds": seconds, "replicas": REPLICAS, "writes": writes,
            "offered": offered, "offered_reads": offered - writes,
            "offered_writes": writes, "offered_rate_exact": str(rate),
            "offered_per_second": float(rate), "mix": "80% search / 20% reservation",
            "ticket_users": writes, "deadline_seconds": DEADLINE, "correctness_threshold": 0.99}


def _trip_id(value):
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        number = value.get("number")
        prefix = value.get("type")
        if number is not None and prefix is not None:
            return f"{prefix}{number}"
    return None


def travel_date(load):
    # Match capacity.rung's separate date for load 1, excluding the precondition blocks.
    return (date.fromisoformat(load.fixtures.date) + timedelta(days=1)).isoformat()


def verify_trip_fixture(load, when, required_seats):
    """Check the exact public search route/date and economy-class inventory before load."""
    row = load.fixtures.item("search", "rail-qualification/preflight", when)
    answer = load.fixtures.ticket("POST", row["path"], row["body"])
    matches = [item for item in answer if _trip_id(item.get("tripId")) == TRIP]
    if len(matches) != 1:
        raise ValueError(f"Expected one {TRIP} result for {ROUTE} on {when}; found {len(matches)}")
    trip = matches[0]
    if trip.get("trainTypeName") != "GaoTieOne":
        raise ValueError(f"{TRIP} is not the seeded GaoTieOne train: {trip.get('trainTypeName')}")
    if (str(trip.get("startStation", "")).replace(" ", "").lower() != ROUTE["from"].replace(" ", "").lower()
            or str(trip.get("terminalStation", "")).replace(" ", "").lower() != ROUTE["to"].replace(" ", "").lower()):
        raise ValueError(f"{TRIP} search returned an unexpected route: {trip.get('startStation')} -> "
                         f"{trip.get('terminalStation')}")
    remaining = trip.get("economyClass")
    if not isinstance(remaining, int) or remaining < required_seats:
        raise ValueError(f"{TRIP} has {remaining!r} economy seats before traffic; {required_seats} required")
    return {"trip": TRIP, "train_type": trip["trainTypeName"], "route": [trip["startStation"], trip["terminalStation"]],
            "date": when, "seat_class": "economy (seatType 3)", "remaining_before": remaining,
            "required_reservations": required_seats, "verified": True}


def prewarm_evidence():
    blocks = []
    totals = {op: {"offered": 0, "started": 0, "correct": 0} for op in ("search", "reserve")}
    for label in ("startup-1", "startup-2"):
        folder = EVIDENCE / "blocks" / label
        if not (folder / "block.json").is_file():
            continue
        info = read(folder / "block.json")
        offered = read(folder / "offered.json") if (folder / "offered.json").is_file() else []
        outcomes = read(folder / "outcomes.json") if (folder / "outcomes.json").is_file() else []
        starts = {event["id"] for event in read_client_events(folder / "client.jsonl")
                  if event.get("event") == "start"}
        verdicts = {result["id"]: result.get("outcome") for result in outcomes}
        for row in offered:
            op = row["op"]
            if op in totals:
                totals[op]["offered"] += 1
                totals[op]["started"] += row["id"] in starts
                totals[op]["correct"] += verdicts.get(row["id"]) is True
        blocks.append({"label": label, "offered": info.get("offered"), "started": info.get("started")})
    return {"blocks": blocks, "operations": totals}


def measure(case, deadline_at):
    expected = plan(case)
    budget_end = time.monotonic() + deadline_at - time.time()
    report = {**expected, "status": "running", "reason": "measurement_incomplete"}
    path = EVIDENCE / "rail.json"
    save(path, report)
    reason = "fixture_or_startup_failure"
    prewarm_seconds = None
    preflight_seconds = None
    try:
        prewarm_started = time.monotonic()
        load = Load("train-ticket", 0, f"rail-qualification-{case}")
        precondition(load)
        prewarm_seconds = time.monotonic() - prewarm_started
        prewarm = prewarm_evidence()
        when = travel_date(load)
        reason = "trip_inventory_or_date_unverified"
        preflight_started = time.monotonic()
        inventory = verify_trip_fixture(load, when, expected["writes"])
        preflight_seconds = time.monotonic() - preflight_started
        reason = "fixture_generator_or_infrastructure_error"
        record = rung(load, REPLICAS, Fraction(expected["offered"], expected["seconds"]), 1,
                      budget_end, seconds=expected["seconds"], ticket_users=expected["ticket_users"])
        report.update(status=record["status"], reason=record["reason"], inventory=inventory,
                      measurement=record, prewarm_seconds=prewarm_seconds, preflight_seconds=preflight_seconds,
                      fixture_preparation_seconds=record.get("fixture_seconds"), prewarm=prewarm)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError, TimeoutError) as error:
        report.update(status="unresolved", reason=reason, prewarm_seconds=prewarm_seconds,
                      preflight_seconds=preflight_seconds, prewarm=prewarm_evidence(),
                      error_type=type(error).__name__, error=str(error)[:500])
    temporary = path.with_suffix(".tmp")
    save(temporary, report)
    temporary.replace(path)
    stage = report.get("measurement", {})
    operations = stage.get("operations", {})
    summary = "; ".join(f"{op} {v['correct_by_2s']}/{v['offered']} correct by 2s, "
                         f"starts {v['started']}/{v['offered']}, p95 {v['p95_ms']} ms"
                         for op, v in operations.items())
    print(f"{case}: {expected['offered_rate_exact']} scenario ops/s, {report['status']} ({report['reason']}); {summary}",
          flush=True)


def collect(root, output, run_id, attempt, sha):
    cases = []
    lines = ["# Train Ticket historical-context workload qualification", "",
             "The external historical report supplies context for two *scenario targets*. These are not claimed as "
             "measured arrival rates for this benchmark. Both blocks use a full two-replica Train Ticket deployment, "
             "an open 80/20 search/reservation schedule, a 2-second deadline, 99% correctness per operation, and "
             "independent SQL reconciliation of unpaid orders. Precondition traffic and fixture preparation are "
             "reported separately from timed traffic.", "",
             "| Scenario / case | Offered total | Exact scenario rate | Before-load stock check | Prewarm / preflight / fixture prep | Prewarm correctness | Search correct / offered | "
             "Reservation correct / offered | Started / offered | Result |",
             "|---|---:|---:|---|---:|---|---|---|---|---|"]
    for case in CASES:
        folder = root / f"rail-qualification-{case}-attempt-{attempt}"
        job = read(folder / "job.json") if (folder / "job.json").is_file() else None
        report = read(folder / "rail.json") if (folder / "rail.json").is_file() else None
        expected = plan(case)
        if job and (job.get("system"), job.get("replicas"), str(job.get("run_id")),
                    str(job.get("run_attempt")), job.get("source_sha")) != (
                    "train-ticket", REPLICAS, str(run_id), str(attempt), sha):
            raise ValueError(f"Unexpected workflow provenance in {folder}")
        if report and report.get("offered") is not None and any(report.get(key) != value for key, value in expected.items()):
            raise ValueError(f"Unexpected scenario schedule in {folder}")
        if not report or report.get("status") == "running":
            reason = job.get("status") if job and job.get("status") else "measurement_report_missing"
            report = {**expected, "status": "unresolved", "reason": reason}
        else:
            report = {**expected, **report}
        record = report.get("measurement", {})
        ops = record.get("operations", {})
        def cell(name):
            item = ops.get(name)
            return f"{item['correct_by_2s']}/{item['offered']} ({item['started']} started)" if item else "—"
        starts = f"{record.get('started_per_second')} ops/s" if record.get("started_per_second") is not None else "—"
        inventory = report.get("inventory", {})
        stock = f"{inventory.get('remaining_before')} >= {inventory.get('required_reservations')}" if inventory else "—"
        preparation = report.get("fixture_preparation_seconds")
        customers = record.get("ticket_users")
        prep_values = (report.get("prewarm_seconds"), report.get("preflight_seconds"), preparation)
        preparation = "/".join(f"{value:.1f}s" for value in prep_values) if all(
            isinstance(value, (float, int)) for value in prep_values) else "—"
        if isinstance(preparation, str) and preparation != "—" and customers is not None:
            preparation += f"; {customers} customers, {record.get('unique_reservation_contacts')} contacts"
        warm_ops = report.get("prewarm", {}).get("operations", {})
        warm_search, warm_reserve = warm_ops.get("search", {}), warm_ops.get("reserve", {})
        warm_result = (f"search {warm_search.get('correct', 0)}/{warm_search.get('offered', 0)}; "
                       f"reserve {warm_reserve.get('correct', 0)}/{warm_reserve.get('offered', 0)}") \
            if report.get("prewarm") else "—"
        lines.append(f"| {case}: {expected['historical_context']} | {expected['offered']} "
                     f"({expected['offered_reads']} search, {expected['offered_writes']} reserve) | "
                     f"{expected['offered_rate_exact']} ops/s | {stock} | {preparation} | {warm_result} | {cell('search')} | "
                     f"{cell('reserve')} | {starts} | {report['status']} ({report['reason'].replace('_', ' ')}) |")
        cases.append({**report, "job": job})
    lines.extend(["", "Historical context is from the operator's published response, section III: "
                  "[Beijing Government / China Railway 12306](https://www.beijing.gov.cn/fuwu/bmfw/sy/jrts/202604/t20260430_4629701.html).",
                  "The 80/20 search/reservation mix is a declared laboratory profile; the historic report does not "
                  "establish four real searches per reservation or a 1,012-sale completion for D94/91."])
    save(output / "rail.json", {"system": "train-ticket", "replicas": REPLICAS,
        "source_run": run_id, "source_sha": sha, "attempt": attempt, "cells": cases})
    (output / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    require_actions()
    parser = argparse.ArgumentParser()
    phases = parser.add_subparsers(dest="phase", required=True)
    measurement = phases.add_parser("measure")
    measurement.add_argument("--case", required=True, choices=CASES)
    measurement.add_argument("--deadline-at", required=True, type=int)
    publication = phases.add_parser("report")
    publication.add_argument("--input", required=True, type=Path)
    publication.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.phase == "measure":
        measure(args.case, args.deadline_at)
    else:
        collect(args.input, args.output, os.environ["GITHUB_RUN_ID"], os.environ["GITHUB_RUN_ATTEMPT"],
                os.environ["GITHUB_SHA"])
