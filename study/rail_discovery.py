"""Check discovery and a qualified planned withdrawal on one full Train Ticket deployment."""
import argparse
from contextlib import contextmanager
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from .campaign import precondition, read, training_groups
from .capacity import rung, schedule_evidence
from .combined_campaign import date_for, physical_contract, restore_connection, schedule, send_block
from .combined_faults import capture, named_slot, restore, stop, verify_stop
from .combined_model import METHODS, acquire
from .combined_score import interval, score_block, score_pair
from .live import EVIDENCE, OPERATIONS, Load, read_client_events, require_actions, save
from .rail_qualification import prewarm_evidence, verify_trip_fixture
from .readiness import wait


SYSTEM = "train-ticket"
PROFILE = "segment"
FOOTPRINT = "full"
REPLICAS = 2
SEED = 4401
REST_SECONDS = 60
BUDGET_MINUTES = 70
OPS = OPERATIONS[SYSTEM]
ERRORS = (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError)


def error_details(error):
    return {"status": "unresolved", "error_type": type(error).__name__, "error": str(error)[:600]}


def trace_input(label, source, windows):
    groups = training_groups(SYSTEM, windows, source) if windows else []
    folder = EVIDENCE/"telemetry-inputs"
    counts = read(EVIDENCE/f"{source}-capture.json") if windows else {"source": source, "spans": 0, "services": {}}
    offered = [row for window in windows for row in read(EVIDENCE/"blocks"/window/"offered.json")]
    ids = {(row["op"], row["trace"]) for row in offered}
    trace_ids = {(group["op"], span["trace_id"]) for group in groups for span in group["spans"]}
    info = {"source": source, "windows": windows, "capture": counts, "operations": {op: {
        "offered_ids": sum(name == op for name, _ in ids),
        "offered_ids_with_trace": sum(name == op for name, _ in ids & trace_ids),
        "selected_groups": sum(group["op"] == op for group in groups),
        "groups_selected_by_route_without_matching_offered_trace": sum(
            group["op"] == op and not any((op, span["trace_id"]) in ids for span in group["spans"]) for group in groups),
    } for op in OPS}}
    save(folder/f"{label}-capture.json", info)
    save(folder/f"{label}-traces.json", groups)
    return groups, info


def final_reservations(block):
    audit_file = block/"audit.json"
    proof = read(audit_file) if audit_file.is_file() else {}
    counts = {"timed_out": 0, "matching_final_sql_effect": 0, "no_matching_final_sql_effect": 0, "final_sql_unknown": 0}
    for event in read_client_events(block/"client.jsonl"):
        if event.get("op") != "reserve" or event.get("timed_out") is not True:
            continue
        counts["timed_out"] += 1
        effect = proof.get(event["id"], {}).get("effect")
        key = "matching_final_sql_effect" if effect is True else "no_matching_final_sql_effect" if effect is False else "final_sql_unknown"
        counts[key] += 1
    return counts


def segment(load, batch, index, until):
    when = date_for(load, index)
    label = f"load-{index}"
    stock = verify_trip_fixture(load, when, batch["writes"])
    save(EVIDENCE/f"stock-{label}.json", stock)
    record = rung(load, REPLICAS, Fraction(**batch["rate"]), index, until, seconds=batch["seconds"], ticket_users=batch["writes"])
    folder = EVIDENCE/"blocks"/label
    metrics = score_block(folder) if (folder/"block.json").is_file() else None
    return {"target_qualification": record, "stock": stock, "score": metrics,
            "reservation_timeouts_sql": final_reservations(folder) if metrics else None, "block": label}


def comparison(forecast, measured):
    """Compute absolute evaluation minus pre-window forecasts in percentage points."""
    def compare(observed, reference):
        if observed["lo"] is None or reference is None or reference["lo"] is None:
            return interval(None, None)
        return interval(100*(observed["lo"]-reference["hi"]), 100*(observed["hi"]-reference["lo"]))

    output = {}
    for op in OPS:
        output[op] = {}
        for metric in ("http", "business"):
            observed = measured["operations"][op][metric]
            history = forecast.get("cheap_segment_a_healthy_rate", {}).get(op, {}).get(metric)
            references = {"cheap_segment_a_healthy_rate": history}
            for method in METHODS:
                item = forecast.get("operations", {}).get(op, {}).get(method, {}).get("healthy", {})
                availability = item.get("availability")
                references[method] = interval(availability, availability) if availability is not None else None
            output[op][metric] = {"absolute": observed, "comparisons": {name: {"forecast": ref,
                 "observed_minus_forecast_pp": compare(observed, ref)} for name, ref in references.items()}}
    return output


def stop_observers():
    receipts = {}
    for name in ("transfer-obi", "transfer-obi-export"):
        with (EVIDENCE/(name+".log")).open("w", encoding="utf-8") as log:
            subprocess.run(["docker", "logs", "--tail", "45", name], stdout=log, stderr=subprocess.STDOUT, timeout=15)
        result = subprocess.run(["docker", "rm", "-f", name], capture_output=True, text=True, timeout=15)
        if result.returncode and "No such container" not in result.stderr:
            raise RuntimeError(f"Unable to stop supplemental observer {name}: {result.stderr[-400:]}")
        receipts[name] = {"exit": result.returncode, "status": "removed" if not result.returncode else "absent"}
    return receipts


def capture_stable(until):
    deadline = min(until-120, time.monotonic()+60)
    errors = []
    while deadline-time.monotonic() >= 1:
        try:
            result = subprocess.run([sys.executable, "-m", "study.rail_discovery", "inventory"], capture_output=True,
                                    text=True, check=True, timeout=min(20, deadline-time.monotonic()))
            return json.loads(result.stdout), {"status": "verified", "errors_before_success": errors}
        except ERRORS as error:
            detail = getattr(error, "stderr", None) or str(error)
            if isinstance(detail, bytes):
                detail = detail.decode(errors="replace")
            errors.append(detail[-500:])
            time.sleep(max(0, min(3, deadline-time.monotonic())))
    return None, {"status": "unverified", "errors": errors}


def measure_withdrawal(load, batch, until, inventory, healthy, result, receipt):
    chosen = [named_slot(SYSTEM)]
    label = "withdrawal"
    receipt.update(status="incomplete", chosen=chosen, stage="prepare_while_healthy", registered_at=time.time())
    path = EVIDENCE/"withdrawal-mask.json"
    save(path, receipt)
    rows = physical_contract(load, label, batch, 5)
    if until-time.monotonic() < batch["seconds"]+180:
        receipt.update(status="skipped", reason="runner_time_budget")
        save(path, receipt)
        return
    receipt["stage"] = "stop_replica"
    try:
        receipt["before_traffic"] = stop(inventory, chosen)
        wait(SYSTEM, REPLICAS-1, timeout=180)
        receipt["stage"] = "offer_customer_operations"
        block = send_block(load, label, batch, rows)
        receipt["after_traffic"] = verify_stop(inventory, chosen, timeout=5)
        fault_dir = EVIDENCE/"blocks"/label
        starts = schedule_evidence(read_client_events(fault_dir/"client.jsonl"))
        receipt["window"] = {"block": block, "schedule": starts}
        receipt["stage"] = "sql_reconciliation"
        load.reconcile(label)
        receipt["window"]["reservation_timeouts_sql"] = final_reservations(fault_dir)
        if (block["started"] == block["completed"] == block["offered"] == batch["offered"]
                and not block["generator_dropped"] and not block["generator_exit"]
                and starts["max_start_delay_ms"] is not None and starts["max_start_delay_ms"] <= 2000):
            healthy_dir = EVIDENCE/"blocks"/healthy["block"]
            pair = score_pair(healthy_dir, fault_dir)
            receipt["window"]["score"] = pair["fault"]
            receipt["outcomes"] = pair["operations"]
            receipt["forecast_harm_per_1000"] = {
                op: {method: result["operations"][op][method]["withdraw"].get("harm_per_1000")
                     for method in METHODS} for op in OPS}
            receipt["status"] = "observed"
        else:
            receipt["reason"] = "generator_did_not_deliver_the_registered_schedule"
    finally:
        save(path, receipt)
        restore(inventory, chosen)
        restore_connection(SYSTEM, REPLICAS)
        receipt["restored"] = True
        save(path, receipt)


def measure():
    batch = schedule(SYSTEM, PROFILE, FOOTPRINT)
    until = time.monotonic()+60*BUDGET_MINUTES
    report = {"scope": "supplemental_observability_and_planned_withdrawal", "status": "starting", "single_shared_deployment": True,
              "primary_qualification_unchanged": True, "seed": SEED, "batch": batch, "timing": {}, "trace_inputs": {},
              "registered_rest_seconds": REST_SECONDS, "source_run": os.environ["GITHUB_RUN_ID"],
              "source_attempt": os.environ["GITHUB_RUN_ATTEMPT"], "source_sha": os.environ["GITHUB_SHA"]}

    def checkpoint():
        pending = EVIDENCE/"discovery.tmp"
        save(pending, report)
        pending.replace(EVIDENCE/"discovery.json")

    @contextmanager
    def phase(name):
        report["active_phase"] = name
        report["timing"][name] = {"started_at": time.time()}
        checkpoint()
        try:
            yield
        finally:
            report["timing"][name]["ended_at"] = time.time()
            checkpoint()

    checkpoint()
    observer_attempted = False
    try:
        with phase("full_deployment"):
            subprocess.run(["bash", "scripts/train-ticket.sh", "up", FOOTPRINT, str(REPLICAS)],
                           check=True, timeout=max(1, until-time.monotonic()-120))
        with phase("native_short_prewarm"):
            load = Load(SYSTEM, SEED, "rail-discovery-shared-deployment")
            precondition(load)
            report["prewarm"] = prewarm_evidence()
            successful = []
            for block in report["prewarm"]["blocks"]:
                outcomes = read(EVIDENCE/"blocks"/block["label"]/"outcomes.json")
                if outcomes and all(row["outcome"] is True for row in outcomes):
                    successful.append(block["label"])
            report["successful_native_short_prewarm_labels"] = successful
            time.sleep(7)
            _, report["trace_inputs"]["native_short_prewarm"] = trace_input("native-prewarm", "native", successful)
        with phase("native_fixed_rate_segment_a"):
            report["segment_a"] = segment(load, batch, 1, until)
            time.sleep(7)
            windows = [report["segment_a"]["block"]] if report["segment_a"]["score"] is not None else []
            native, report["trace_inputs"]["native_segment_a"] = trace_input("native-segment-a", "native", windows)

        def supplement():
            nonlocal observer_attempted
            observer_attempted = True
            with phase("optional_obi_acquisition"):
                if until-time.monotonic() < 420:
                    report["obi"] = {"status": "runner_budget_for_supplement_unavailable"}
                    return []
                agent = subprocess.run(["bash", "scripts/obi.sh", SYSTEM], capture_output=True, text=True, timeout=150)
                report["obi"] = {"startup_exit": agent.returncode, "startup_stderr": agent.stderr[-1000:]}
                if agent.returncode:
                    return []
                short = []
                try:
                    with phase("optional_obi_short_diagnostic"):
                        label = "obi-diagnostic"
                        when = date_for(load, 2)
                        stock = verify_trip_fixture(load, when, 1)
                        save(EVIDENCE/f"stock-{label}.json", stock)
                        load.fixtures.ticket_pool = [load.fixtures.register_ticket_user(label+"/0")]
                        rows = load.prepare(label, 5, travel_date=when, until=until-240)
                        load.run(label, 20, .25, 60, rows)
                        outcomes = read(EVIDENCE/"blocks"/label/"outcomes.json")
                        report["obi"]["short_diagnostic"] = {"offered_per_second": .25, "deadline_seconds": 60,
                            "correct": sum(item["outcome"] is True for item in outcomes), "offered": 5, "date": when}
                        time.sleep(7)
                        short, report["trace_inputs"]["obi_short_diagnostic"] = trace_input("obi-short", "obi", [label])
                except ERRORS as error:
                    report["obi"]["short_diagnostic"] = error_details(error)
                high = []
                try:
                    with phase("optional_obi_fixed_rate_segment_a"):
                        report["segment_a_obi"] = segment(load, batch, 3, until-180)
                        time.sleep(7)
                        windows = [report["segment_a_obi"]["block"]] if report["segment_a_obi"]["score"] is not None else []
                        high, report["trace_inputs"]["obi_segment_a"] = trace_input("obi-segment-a", "obi", windows)
                except ERRORS as error:
                    report["obi"]["segment_a"] = error_details(error)
                return high+short

        inventory = None
        try:
            with phase("verify_full_inventory"):
                inventory, report["initial_full_inventory"] = capture_stable(until)
            if inventory is None:
                try:
                    supplement()
                except ERRORS as error:
                    report["obi"] = {**report.get("obi", {}), "acquisition_error": error_details(error)}
                raise ValueError("Full data-plane inventory is unverified. Structural forecasts abstain.")
            save(EVIDENCE/"inventory.json", inventory)
            with phase("pbs_install"):
                subprocess.run(["bash", "scripts/pbs.sh"], check=True, timeout=150)
            with phase("combined_model"):
                result = acquire(SYSTEM, SEED, REPLICAS, inventory, native, supplement,
                                 withdrawal_slot=named_slot(SYSTEM), batch=batch)
        except ERRORS as error:
            report["model_error"] = error_details(error)
            result = {"system": SYSTEM, "replicas": REPLICAS, "seed": SEED, "batch": batch, "operations": {},
                      "diagnostics": {"model_error": report["model_error"]}}
        result["cheap_segment_a_healthy_rate"] = {
            op: {metric: interval(value[metric]["lo"], value[metric]["hi"]) for metric in ("http", "business")}
            for op, value in (report["segment_a"]["score"] or {}).get("operations", {}).items()}
        result["produced_at"] = time.time()
        result["intended_use"] = "structural predictions and measured segment A reference"
        result["model_input_windows"] = {"native": ["native_segment_a"],
            "obi_when_acquired": ["obi_segment_a", "obi_short_diagnostic"]}
        result["trace_inputs"] = report["trace_inputs"]
        forecast = EVIDENCE/"forecast.json"
        save(forecast, result)
        digest = hashlib.sha256(forecast.read_bytes()).hexdigest()
        (EVIDENCE/"forecast.sha256").write_text(digest+"  forecast.json\n", encoding="ascii")
        report["forecast_sha256"] = digest
        report["model_coverage"] = result.get("diagnostics", {}).get("provenance", {})
        target_sources = ("native_segment_a", "obi_segment_a")
        target_coverage = {op: {source: report["trace_inputs"][source]["operations"][op]
                               for source in target_sources if source in report["trace_inputs"]} for op in OPS}
        report["target_rate_trace_coverage"] = target_coverage

        if observer_attempted:
            with phase("remove_obi_before_evaluation"):
                report["observer_cleanup"] = stop_observers()
        with phase("rest_on_same_deployment"):
            time.sleep(REST_SECONDS)
            wait(SYSTEM, REPLICAS, timeout=90)
            before_b, report["evaluation_full_inventory"] = capture_stable(until)
            if before_b:
                save(EVIDENCE/"inventory-before-b.json", before_b)
            same_frame = False
            if inventory and before_b:
                initial = {slot["id"]: (slot["service"], slot["uid"]) for slot in inventory["slots"]}
                current = {slot["id"]: (slot["service"], slot["uid"]) for slot in before_b["slots"]}
                same_frame = ({key: value[0] for key, value in current.items()}
                              == {key: value[0] for key, value in initial.items()}
                              and inventory.get("mysql_service") == before_b.get("mysql_service"))
                report["slots_with_new_runtime_identity_before_b"] = sorted(key for key in initial if initial[key] != current.get(key))
            report["evaluation_frame_matches_forecast"] = same_frame
        with phase("fresh_fixed_rate_segment_b"):
            report["segment_b"] = segment(load, batch, 4, until)
            observed = report["segment_b"]["score"]
            if observed:
                start = read(EVIDENCE/"blocks"/report["segment_b"]["block"]/"block.json")["started_at"]
                if start <= result["produced_at"]:
                    raise ValueError("Evaluation began before forecast seal")
                report["absolute_same_deployment_comparison"] = comparison(result if same_frame else {**result, "operations": {}}, observed)
        modeled = all(
            result.get("operations", {}).get(op, {}).get("pbs", {}).get("healthy", {}).get("status") == "forecast"
            and any(evidence["selected_groups"] for evidence in target_coverage[op].values()) for op in OPS)
        report["withdrawal"] = {"status": "skipped", "reason": "forecast_or_qualified_healthy_reference_missing"}
        if same_frame and modeled and report["segment_b"]["target_qualification"]["status"] == "pass":
            with phase("planned_order_replica_withdrawal"):
                current, proof = capture_stable(until)
                if current and current == before_b:
                    report["withdrawal"] = {}
                    measure_withdrawal(load, batch, until, current, report["segment_b"], result, report["withdrawal"])
                else:
                    report["withdrawal"] = {"status": "skipped", "reason": "evaluation_instances_changed", "inventory": proof}
        report["status"] = "complete" if report["withdrawal"]["status"] == "observed" else "partial"
    except ERRORS as error:
        report["failure"] = {"phase": report.get("active_phase"), **error_details(error)}
        report["status"] = "partial"
    finally:
        if "prewarm" not in report:
            report["prewarm"] = prewarm_evidence()
        report["finished_at"] = time.time()
        checkpoint()


def render(report):
    def fmt(value, scale=1):
        if not value or value["lo"] is None:
            return "—"
        return f"{scale*value['lo']:.3g}" if value["lo"] == value["hi"] else f"[{scale*value['lo']:.3g}, {scale*value['hi']:.3g}]"

    out = ["# Supplemental Train Ticket observability and planned withdrawal", "",
           "A single full deployment used two order-service replicas. The segment schedule offered 575 attempts in 29 seconds "
           "at 575/29 operations per second, with 460 searches and 115 reservations. The client deadline was 2 seconds.", "",
           "The short prewarm and short eBPF diagnostic use a lower rate and a 60-second diagnostic deadline. "
           "When the native model has an acquisition gap, the eBPF fallback also repeats the full segment schedule with fresh users and date. "
           "Segment B is a fresh cohort and travel date on the same deployment after rest. The original qualification remains unchanged.", "",
           f"Diagnostic status: **{report['status']}**.", "",
           "| Window | Qualification status | HTTP search | HTTP reserve | Business search | Business reserve |",
           "|---|---|---:|---:|---:|---:|"]
    for label in ("segment_a", "segment_a_obi", "segment_b"):
        block = report.get(label, {})
        measures = (block.get("score") or {}).get("operations", {})
        values = [fmt(measures.get(op, {}).get(metric), 100) for metric in ("http", "business") for op in OPS]
        out.append(f"| {label.replace('_', ' ').title()} | {block.get('target_qualification', {}).get('status', 'unavailable')} | "
                   +" | ".join(values)+" |")
    out += ["", "Rates are percentages. The JSON includes per-operation differences in percentage points from each eligible "
            "frozen zero-fault structural prediction and the simple measured Segment A baseline. SQL effects after client timeouts "
            "are recorded separately. An effect after the deadline does not make a timed-out reservation timely. "
            "The native model uses segment A only. Short eBPF traces may support a supplemental structural forecast. "
            "The segment capture counts describe observability at 575/29 operations per second.", ""]
    for op in OPS:
        coverage = report.get("model_coverage", {}).get(op, {}).get("selected", {})
        high = report.get("target_rate_trace_coverage", {}).get(op, {})
        for source, data in high.items():
            out.append(f"- **{op}, {source.replace('_', ' ')}**. {data['offered_ids_with_trace']}/{data['offered_ids']} "
                       f"offered trace IDs matched; {data['selected_groups']} route or trace groups.")
        if coverage:
            missing = ", ".join(coverage["missing_paths"]) or "none" if "missing_paths" in coverage else "unestablished"
            out.append(f"- **{op}**. {coverage['status']}. Matching roots {coverage.get('matched_roots', 0)}. "
                       f"Reachable services {', '.join(coverage.get('reachable_services', [])) or 'unestablished'}. "
                       f"Missing required paths {missing}. "
                       f"Required targets {', '.join(coverage.get('mandatory_targets', [])) or 'unavailable'}. "
                       f"Reason {coverage.get('reason', 'unavailable').replace('_', ' ')}.")
    for name in ("failure", "model_error"):
        if name in report:
            out.append(f"- **{name.replace('_', ' ')}**. {report[name]['error_type']}. {report[name]['error']}")
    if report.get("evaluation_frame_matches_forecast") is False:
        out.append("- The evaluation full frame could not be matched to the forecast frame. Absolute observations and the measured-rate reference remain available where recorded.")
    withdrawal = report.get("withdrawal", {})
    if withdrawal:
        out += ["", "## Planned order replica withdrawal", "",
                "The withdrawal uses the same deployment as segment B and applies after a passing healthy window. "
                "The figures describe the stable one-replica window. A separate campaign would be needed to estimate variation across deployments.", "",
                f"Status **{withdrawal['status']}**. {withdrawal.get('reason', '').replace('_', ' ')}"]
        for op, outcomes in withdrawal.get("outcomes", {}).items():
            predicted = withdrawal["forecast_harm_per_1000"][op]["pbs"]
            out.append(f"- **{op}**. Actual additional late or incorrect operations per 1,000 "
                       f"{fmt(outcomes['business_harm_per_1000'])}. PBS forecast {predicted}.")
    return "\n".join(out)+"\n"


def main():
    require_actions()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("measure", "report", "inventory"))
    parser.add_argument("--input", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.phase == "measure":
        measure()
    elif args.phase == "inventory":
        print(json.dumps(capture(SYSTEM, REPLICAS)))
    else:
        path = args.input/"discovery.json"
        report = read(path) if path.is_file() else {"status": "partial", "reason": "measurement_report_missing"}
        if report.get("status") == "starting":
            report.update(status="partial", reason="measurement_did_not_complete")
        expected = {"source_run": os.environ["GITHUB_RUN_ID"], "source_attempt": os.environ["GITHUB_RUN_ATTEMPT"],
                    "source_sha": os.environ["GITHUB_SHA"]}
        if path.is_file() and any(report.get(key) != value for key, value in expected.items()):
            raise ValueError("Rail diagnostic provenance mismatch")
        save(args.output/"rail-discovery.json", {**report, **expected})
        (args.output/"README.md").write_text(render(report), encoding="utf-8")


if __name__ == "__main__":
    main()
