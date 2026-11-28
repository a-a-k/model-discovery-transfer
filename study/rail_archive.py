"""Verify and summarize preserved Train Ticket rail qualification artifacts."""
import argparse
import gzip
import json
from pathlib import Path
import tarfile

from .live import read_client_events, save
from .rail_qualification import CASES, plan


def _exact_order(audit):
    return audit.get("effect") is True and audit.get("count") == 1


def _reservation_audit(folder, offered):
    client = read_client_events(folder / "client.jsonl")
    starts = {event["id"] for event in client if event.get("event") == "start"}
    finishes = {event["id"]: event for event in client if event.get("event") != "start"}
    audit = json.loads((folder / "audit.json").read_text(encoding="utf-8")) \
        if (folder / "audit.json").is_file() else {}
    writes = {row["id"] for row in offered if row.get("op") == "reserve"}
    groups = {key: {"started": 0, "exactly_one_correct_order": 0, "zero_or_invalid": 0,
                    "multiple_orders": 0, "audit_unknown": 0}
              for key in ("timed_out", "non_timeout_finish", "started_without_finish")}
    for request_id in writes & starts:
        finish = finishes.get(request_id)
        bucket = "started_without_finish" if finish is None else (
            "timed_out" if finish.get("timed_out") is True else "non_timeout_finish")
        result = groups[bucket]
        result["started"] += 1
        proof = audit.get(request_id, {})
        if proof.get("effect") is None:
            result["audit_unknown"] += 1
        elif _exact_order(proof):
            result["exactly_one_correct_order"] += 1
        elif proof.get("count", 0) > 1:
            result["multiple_orders"] += 1
        else:
            result["zero_or_invalid"] += 1
    return {"offered_reservations": len(writes), "started_reservations": len(writes & starts),
            "unstarted_reservations": len(writes - starts), "groups": groups,
            "audit_timing": json.loads((folder / "audit-timing.json").read_text(encoding="utf-8"))
            if (folder / "audit-timing.json").is_file() else None}


def _prewarm(folder):
    blocks = []
    operations = {op: {"offered": 0, "correct": 0} for op in ("search", "reserve")}
    for label in ("startup-1", "startup-2"):
        block = folder / "blocks" / label
        if not (block / "block.json").is_file():
            continue
        info = json.loads((block / "block.json").read_text(encoding="utf-8"))
        offered = json.loads((block / "offered.json").read_text(encoding="utf-8")) \
            if (block / "offered.json").is_file() else []
        outcomes = json.loads((block / "outcomes.json").read_text(encoding="utf-8")) \
            if (block / "outcomes.json").is_file() else []
        verdicts = {row["id"]: row.get("outcome") for row in outcomes}
        for row in offered:
            op = row.get("op")
            if op in operations:
                operations[op]["offered"] += 1
                operations[op]["correct"] += verdicts.get(row["id"]) is True
        blocks.append({"label": label, "offered": info.get("offered"), "started": info.get("started"),
                       "generator_dropped": info.get("generator_dropped")})
    return {"blocks": blocks, "operations": operations}


def summarize_case(root, case):
    expected = plan(case)
    rail_file, job_file = root / "rail.json", root / "job.json"
    rail = json.loads(rail_file.read_text(encoding="utf-8")) if rail_file.is_file() else None
    job = json.loads(job_file.read_text(encoding="utf-8")) if job_file.is_file() else None
    if rail is None or job is None:
        raise ValueError(f"Original {case} artifact is missing rail.json or job.json")
    if rail.get("case") != case:
        raise ValueError(f"Unexpected scenario schedule in {case}")
    if rail.get("offered") is not None and any(rail.get(key) != value for key, value in expected.items()):
        raise ValueError(f"Unexpected scenario schedule in {case}")
    rail = {**expected, **rail}
    if (job.get("system"), job.get("phase"), job.get("replicas")) != ("train-ticket", "rail", 2):
        raise ValueError(f"Unexpected job provenance in {case}")
    folder = root / "blocks" / "load-1"
    if (folder / "offered.json").is_file():
        offered = json.loads((folder / "offered.json").read_text(encoding="utf-8"))
        events = read_client_events(folder / "client.jsonl")
        starts = [event for event in events if event.get("event") == "start"]
        write_audit = _reservation_audit(folder, offered)
        measurement = rail.get("measurement", {})
        raw = {
            "block": json.loads((folder / "block.json").read_text(encoding="utf-8"))
                if (folder / "block.json").is_file() else None,
            "operations": measurement.get("operations", {}),
            "observed_start_rate": measurement.get("schedule", {}).get("observed_start_rate"),
            "reservation_sql_exactly_once_by_client_timing": write_audit,
            "actual_started": len({event["id"] for event in starts}),
            "observed_preload": _prewarm(root),
        }
    else:
        offered, raw = [], {"block": None, "operations": {},
                            "observed_start_rate": None,
                            "reservation_sql_exactly_once_by_client_timing": None,
                            "actual_started": 0, "observed_preload": _prewarm(root)}
    measured = rail.get("measurement") or {}
    deployment_failed = rail.get("status") in ("deployment_failed", "deployment_time_budget", "setup_failed")
    return {**expected, "status": rail.get("status"), "reason": rail.get("reason"),
            "job_status": job.get("status"), "job_exit": job.get("exit"), "inventory": rail.get("inventory"),
            "prewarm_seconds": rail.get("prewarm_seconds"), "preflight_seconds": rail.get("preflight_seconds"),
            "fixture_preparation_seconds": rail.get("fixture_preparation_seconds"),
            "ticket_users": measured.get("ticket_users", 0 if deployment_failed else None),
            "unique_reservation_contacts": measured.get("unique_reservation_contacts", 0 if deployment_failed else None),
            "raw_evidence_summary": raw}


def collect(input_root, output, run_id, attempt, source_sha, artifact_index):
    cases = []
    for case in CASES:
        artifact = input_root / f"rail-qualification-{case}-attempt-{attempt}"
        data = summarize_case(artifact, case)
        data["job_provenance"] = json.loads((artifact / "job.json").read_text(encoding="utf-8"))
        cases.append(data)
    report = {"system": "train-ticket", "source_run": str(run_id), "attempt": str(attempt),
              "source_sha": source_sha, "release_tag": f"rail-{run_id}-{attempt}",
              "source_artifacts": artifact_index, "cases": cases}
    save(output / "rail.json", report)
    lines = ["# Archived Train Ticket rail qualification", "",
             f"Source run [{run_id}](https://github.com/a-a-k/model-discovery-transfer/actions/runs/{run_id}), "
             f"attempt {attempt}, source SHA `{source_sha}`. Original evidence was downloaded from the completed "
             "run and verified against both artifact digests and internal SHA256SUMS before summarizing.", "",
             "These rates are scenario targets borrowed as context from the operator's report, not measured arrival rates "
             "for the benchmark. Each measurement is the full Train Ticket deployment with a 2-second deadline, "
             "99% correctness threshold for each operation, an open 80/20 search/reservation schedule, and SQL audit "
             "of reservation effects.", "",
             "| Scenario | Status | Offered / rate | Starts / drops | Search correct / offered | "
             "Reservation correct / offered | SQL: timed-out starts with exactly one order | "
             "SQL: other starts with exactly one order | Distinct customers / contacts | Setup |",
             "|---|---|---:|---|---|---|---|---|---|---|"]
    for data in cases:
        raw = data["raw_evidence_summary"]
        block = raw.get("block") or {}
        audit = raw.get("reservation_sql_exactly_once_by_client_timing") or {}
        groups = audit.get("groups", {})
        timeout = groups.get("timed_out", {})
        other = groups.get("non_timeout_finish", {})
        operations = raw.get("operations", {})
        def outcome(name):
            item = operations.get(name)
            return f"{item['correct_by_2s']}/{item['offered']}" if item else "—"
        if block:
            observed = raw.get("observed_start_rate")
            rate = f"{observed:.4f} ops/s" if isinstance(observed, (float, int)) else "rate unavailable"
            starts = f"{block.get('started')}/{block.get('offered')} at {rate} ({block.get('generator_dropped')} drops)"
            customers = f"{data.get('ticket_users')} / {data.get('unique_reservation_contacts')}"
        elif data.get("status") in ("deployment_failed", "deployment_time_budget", "setup_failed"):
            starts, customers = "no traffic", "0 / 0"
        else:
            starts, customers = "—", "—"
        setup = "/".join("—" if not isinstance(value, (int, float)) else f"{value:.1f}s"
                          for value in (data.get("prewarm_seconds"), data.get("preflight_seconds"),
                                        data.get("fixture_preparation_seconds")))
        lines.append(f"| {data['case']} | {data['status']} ({str(data['reason']).replace('_', ' ')}) | "
                     f"{data['offered']} / {data['offered_rate_exact']} ops/s | {starts} | {outcome('search')} | "
                     f"{outcome('reserve')} | {timeout.get('exactly_one_correct_order', 0)}/"
                     f"{timeout.get('started', 0)} | {other.get('exactly_one_correct_order', 0)}/"
                     f"{other.get('started', 0)} | {customers} | {setup} |")
    lines.extend(["", "The SQL split uses final audit results keyed by distinct reservation IDs. `Timed-out` means the client "
                  "recorded a timeout after the 2-second deadline; the order may still commit later. `Other starts` are "
                  "started reservation requests that completed without a client timeout. Unstarted requests and started "
                  "requests with no finish event are preserved separately in `rail.json`. The final SQL audit timing is "
                  "included per case. Startup, inventory preflight, fixture preparation and the timed block are separate. "
                  "Startup blocks record aggregate starts; per-operation startup correctness is counted from their final "
                  "outcomes because those blocks do not emit per-operation start events.",
                  "", "Historical context: [Beijing Government / China Railway 12306, section III]"
                  "(https://www.beijing.gov.cn/fuwu/bmfw/sy/jrts/202604/t20260430_4629701.html). The report does not "
                  "establish a real 4-searches-per-reservation ratio or completion of all 1,012 D94/91 seats."])
    (output / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    with (output / "evidence.tar.gz").open("wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=6) as compressed:
            with tarfile.open(fileobj=compressed, mode="w", format=tarfile.PAX_FORMAT) as archive:
                for path in sorted(input_root.rglob("*")):
                    if path.is_file():
                        info = archive.gettarinfo(str(path), arcname=path.relative_to(input_root).as_posix())
                        info.mtime, info.uid, info.gid, info.uname, info.gname = 0, 0, 0, "", ""
                        info.pax_headers = {}
                        with path.open("rb") as stream:
                            archive.addfile(info, stream)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--run", required=True)
    parser.add_argument("--attempt", required=True)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--artifacts", required=True, type=Path)
    args = parser.parse_args()
    output = collect(args.input, args.output, args.run, args.attempt, args.source_sha,
                     json.loads(args.artifacts.read_text(encoding="utf-8")))
