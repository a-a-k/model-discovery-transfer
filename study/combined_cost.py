"""Bound complete, comparable acquisition costs on the registered forecast portfolio."""
from collections import defaultdict
import csv
import json
import math
import os
from pathlib import Path
import re

from .costs import elapsed, pages


KEY = ("system", "footprint", "replicas", "profile")
DIRECT = frozenset(("direct", "direct_shrunk", "first_pair"))
HEALTHY = frozenset(("healthy_no_change", "healthy_unchanged", "calibrated_healthy", "b0"))
SAME_GRAPH = frozenset(("graph_exact", "historical"))
LEDGER = Path(__file__).resolve().parents[1]/"costs/combined-preparation.csv"


def band(lo=0, hi=None):
    if not math.isfinite(lo) or lo < 0 or hi is not None and (not math.isfinite(hi) or hi < lo):
        raise ValueError("Invalid cost interval")
    return {"lo": lo, "hi": hi}


def total(items):
    items = list(items)
    return band(sum(item["lo"] for item in items), sum(item["hi"] for item in items)
                if all(item["hi"] is not None for item in items) else None)


def details(label, interval, evidence):
    return {"phase": label, **interval, "evidence": evidence}


def read(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def key(row):
    return tuple(row[field] for field in KEY)


def prefix(group):
    subject, footprint, replicas, profile = group
    return f"{subject}-{footprint}-{profile}-r{replicas}"


def index_artifacts(root):
    forecasts = {}
    for path in Path(root).rglob("cell.json"):
        receipt = read(path)
        if receipt.get("role") == "forecast":
            group = key(receipt)
            if group in forecasts:
                raise ValueError(f"Duplicate forecast acquisition cost evidence for {group}")
            forecasts[group] = (receipt, path.parent)
    return forecasts


def matches(job, identity):
    return re.search(r"(?<![a-zA-Z0-9-])"+re.escape(identity)+r"(?![a-zA-Z0-9-])", job.get("job", "")) is not None


def paid(job):
    return job.get("conclusion") != "skipped" and job.get("status") != "queued"


def job_cost(jobs, *, expected=True):
    rows = [job for job in jobs if paid(job)]
    if not rows:
        return band() if expected else band(0, 0)
    return total(band(job["minutes"], job["minutes"]) if job.get("minutes") is not None else band() for job in rows)


def job_refs(jobs):
    return [{k: job.get(k) for k in ("id", "attempt", "job", "minutes", "conclusion", "url")} for job in jobs if paid(job)]


def historical_run(run):
    """Fetch published runner job durations only inside the hosted report environment."""
    if os.environ.get("GITHUB_ACTIONS") != "true" or not all(os.environ.get(var) for var in ("GH_TOKEN", "GITHUB_REPOSITORY")):
        return band(), []
    jobs = []
    try:
        current = pages(f"/actions/runs/{run}/jobs?filter=all&per_page=100", "jobs")
        jobs = [{"id": item["id"], "attempt": item.get("run_attempt"), "job": item["name"],
                 "status": item["status"], "conclusion": item["conclusion"], "url": item["html_url"],
                 "minutes": elapsed(item.get("started_at"), item.get("completed_at"))} for item in current]
        cost = job_cost(jobs)
        if any(item["status"] != "completed" for item in jobs):
            cost = band(cost["lo"])
        return cost, job_refs(jobs)
    except (OSError, ValueError, KeyError):
        return band(), []


def historical_ledger(path=LEDGER):
    with Path(path).open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    runs = {}
    result = []
    for row in rows:
        minimum, maximum, run = row["min_minutes"], row["max_minutes"], row["run_id"]
        jobs = []
        if run:
            if run not in runs:
                runs[run] = historical_run(run)
            interval, jobs = runs[run]
        else:
            interval = band(float(minimum or "0"), float(maximum) if maximum else None)
        result.append({**row, **interval, "source_jobs": jobs})
    return result


def historical_personnel(methods, effort, subjects):
    mappings = {"historical": "graph_exact", "route_replay": "routing", "direct_shrunk": "direct",
                "first_pair": "direct", **dict.fromkeys(HEALTHY, "b0")}
    which = {mappings.get(item, item) for item in methods}
    selected = []
    for row in (effort or {}).get("rows", []):
        if row["subject"] in {"all", *subjects} and row["method"] in {"common", *which}:
            selected.append({"phase": row["stage"], "category": row["method"], "subject": row["subject"],
                             **band(*row["interval"]), "evidence": row["evidence"]})
    missing = ({"common", *which}-{"zero"}) - {row["category"] for row in selected}
    for category in sorted(missing):
        selected.append({"subject": "all", "category": category,
                        **details("unmeasured_strategy_personnel", band(), "No complete human preparation record")})
    return selected


def phase_minutes(timing, phase):
    start, end = timing.get(phase+"_started"), timing.get(phase+"_ended")
    if type(start) not in (float, int) or type(end) not in (float, int) or not 0 < start <= end:
        return 0
    return (end-start)/60


def model_minutes(model, method):
    durations = defaultdict(float)
    diagnostics = model.get("diagnostics", {})
    used_supplement = False
    for op, evidence in diagnostics.get("provenance", {}).items():
        selected = evidence.get("selected", {})
        stages = [evidence.get("native", {})]
        if evidence.get("selected_source") == "supplement":
            stages.append(selected)
            if model.get("operations", {}).get(op, {}).get(method, {}).get("healthy", {}).get("status") == "forecast":
                used_supplement = True
        for receipt in stages:
            if method == "route_replay":
                durations["raw_route_replay"] += receipt.get("trace_replay", {}).get("seconds", 0)/60
            else:
                for phase in ("bering_trace_discovery", "observed_edge_union"):
                    durations[phase] += receipt.get(phase+"_seconds", 0)/60
            if method == "pbs":
                for phase in ("procrustes_preflight", "fixed_slot_forecast", "withdrawal_forecast"):
                    durations[phase] += receipt.get(phase+"_seconds", 0)/60
            if method in SAME_GRAPH:
                durations["graph_evaluation"] += receipt.get("controls", {}).get("graph_exact_seconds", 0)/60
    if (used_supplement or method == "pbs") and diagnostics.get("supplement", {}).get("requested"):
        durations["optional_obi_acquisition"] += diagnostics["supplement"].get("seconds", 0)/60
    return durations


def forecast_unit(group, artifact, jobs, methods):
    identity = "case-forecast-"+prefix(group)
    jobs = [job for job in jobs if matches(job, identity)]
    ceiling = job_cost(jobs)
    receipt, directory = artifact if artifact else ({}, None)
    timing = read(directory/"acquisition-timing.json") if directory else {}
    qualification = phase_minutes(timing, "qualification")
    setup_start, setup_end = receipt.get("started_at"), timing.get("qualification_started")
    setup = (setup_end-setup_start)/60 if type(setup_start) in (int, float) and type(setup_end) in (int, float) and setup_end >= setup_start else 0
    if not qualification and directory:
        record = read(directory/"qualification.json")
        qualification = (record.get("fixture_seconds", 0)+record.get("seconds", 0))/60
    phases = {"deployment_and_precondition": setup, "healthy_qualification_and_scheduled_training": qualification}
    model = read(directory/"forecast.json") if directory else {}
    if set(methods)-HEALTHY:
        phases["native_capture"] = phase_minutes(timing, "native_capture")
        if set(methods)-HEALTHY-{"route_replay"}:
            phases["pinned_toolchain_install"] = phase_minutes(timing, "pbs_install")
        for method in set(methods)-HEALTHY:
            for name, duration in model_minutes(model, method).items():
                phases[name] = max(duration, phases.get(name, 0))
    lower = sum(phases.values())
    upper = ceiling["hi"]
    # Repository timestamps and API job durations have different clock precision. In the
    # event of a material conflict, keep the raw ledger and refuse a finite upper bound.
    clock_conflict = upper is not None and lower > upper + .05
    if clock_conflict:
        upper = None
    elif upper is not None:
        lower = min(lower, upper)
    return {"unit": identity, "interval": band(lower, upper), "measured_stage_minutes": phases,
            "jobs": job_refs(jobs), "clock_conflict": clock_conflict, "receipt_present": bool(receipt)}


def direct_units(rows, sealed, matrix, jobs, method):
    all_seeds = matrix.get("direct_seeds", [])
    by_case = {(*key(r), r["condition"]): r for r in sealed.get("cells", [])}
    units = []
    eligible = [row for row in rows if row.get("status") == "qualified"]
    for row in eligible:
        case = (*key(row), row["condition"])
        chosen = by_case.get(case, {})
        seeds = list(all_seeds[:1]) if method == "first_pair" else list(chosen.get("seeds", []))
        attempts = []
        missing = []
        observed_seeds = all_seeds[:1] if method == "first_pair" else all_seeds
        for seed in observed_seeds:
            identity = f"case-direct-{prefix(case[:-1])}-{case[-1]}-s{seed}"
            matching = [job for job in jobs if matches(job, identity) and paid(job)]
            attempts.extend(matching)
            if seed in seeds and not matching:
                missing.append(seed)
        interval = job_cost(attempts, expected=bool(seeds) or not chosen)
        if missing or method != "first_pair" and not chosen:
            interval = band(interval["lo"])
        units.append({"unit": f"{prefix(case[:-1])}-{case[-1]}", "interval": interval,
                      "planned_through_stop": seeds, "missing_job_seeds": missing, "jobs": job_refs(attempts),
                      "launched_beyond_stop": chosen.get("unneeded_but_launched", []) if method != "first_pair" else []})
    return units


def supports(costs, alternative, tolerance, *, strict=False):
    axes = ("runner_minutes", "engineer_minutes")
    if any(costs[axis]["hi"] is None or alternative[axis]["hi"] is None for axis in axes):
        return False
    limits = {axis: 0 if strict else tolerance.get(axis, 0) for axis in axes}
    no_more = all(costs[axis]["hi"] <= alternative[axis]["lo"]+limits[axis] for axis in axes)
    less = any(costs[axis]["hi"] < alternative[axis]["lo"] for axis in axes)
    return no_more and (less if strict else True)


def compare(methods, accuracy, tolerance, budget, mode):
    primary = accuracy.get("pbs", {})
    cases = primary.get("registered_operations_conditions", 0)
    primary_error = primary.get("mae_per_1000_simultaneous_95", {})
    comparisons = {}
    for method, cost in methods.items():
        if method == "pbs":
            continue
        control = accuracy.get(method, {})
        paired = control.get("reference_minus_method_mae_simultaneous_95", {})
        control_error = control.get("mae_per_1000_simultaneous_95", {})
        same_support = bool(cases and primary.get("point_forecasts") == control.get("point_forecasts") ==
            primary.get("observed_on_forecast_support") == control.get("observed_on_forecast_support") ==
            control.get("paired_with_reference") == cases)
        identical = same_support and control.get("identical_points_to_reference") == cases
        pbs_good = primary_error.get("hi") is not None and primary_error["hi"] <= tolerance
        control_good = control_error.get("hi") is not None and control_error["hi"] <= tolerance
        pbs_better = paired.get("hi") is not None and paired["hi"] <= -tolerance
        control_better = paired.get("lo") is not None and paired["lo"] >= tolerance
        bounds_known = all(item[axis]["hi"] is not None for item in (cost, methods["pbs"])
                           for axis in ("runner_minutes", "engineer_minutes"))
        verdict, reason = "undetermined", "cost_intervals_overlap_or_show_a_resource_tradeoff"
        if mode == "pilot":
            reason = "pilot_descriptive_only"
        elif mode != "confirm":
            reason = "unregistered_confirmatory_mode"
        elif not same_support:
            reason = "unequal_or_incomplete_forecast_or_validation_coverage"
        elif not bounds_known:
            reason = "unbounded_comparable_preparation_or_execution_cost"
        elif pbs_good and control_good and supports(methods["pbs"], cost, budget, strict=True):
            verdict, reason = "pbs_supported", "both_meet_tolerance_at_lower_complete_effort"
        elif pbs_good and pbs_better and supports(methods["pbs"], cost, budget):
            verdict, reason = "pbs_supported", "meaningfully_better_at_comparable_complete_effort"
        elif control_good and pbs_good and supports(cost, methods["pbs"], budget, strict=True):
            verdict, reason = "control_dominates", "both_meet_tolerance_and_control_uses_less_complete_effort"
        elif control_good and control_better and supports(cost, methods["pbs"], budget):
            verdict, reason = "control_dominates", "control_meaningfully_better_at_comparable_complete_effort"
        elif identical and supports(cost, methods["pbs"], {}):
            verdict, reason = "no_pbs_advantage", "identical_predictions_with_control_cost_no_greater"
        elif not (pbs_good or control_good):
            reason = "no_strategy_has_identified_accuracy_within_tolerance"
        differences = {axis: {"lo": methods["pbs"][axis]["lo"]-cost[axis]["hi"] if cost[axis]["hi"] is not None else None,
                              "hi": methods["pbs"][axis]["hi"]-cost[axis]["lo"] if methods["pbs"][axis]["hi"] is not None else None}
                       for axis in ("runner_minutes", "engineer_minutes")}
        tradeoff = (any(d["hi"] is not None and d["hi"] < 0 for d in differences.values()) and
                    any(d["lo"] is not None and d["lo"] > 0 for d in differences.values()))
        comparisons[method] = {"verdict": verdict, "reason": reason, "full_comparable_coverage": same_support,
                               "identical_on_registered_support": identical, "finite_resource_bounds": bounds_known,
                               "pbs_meets_tolerance": pbs_good, "control_meets_tolerance": control_good,
                               "pbs_minus_control_mae_simultaneous_95": paired,
                               "pbs_minus_control_cost_minutes": differences, "identified_resource_tradeoff": tradeoff}
    return comparisons


def hybrid_cost_scope(rows, groups):
    graph_groups, direct_rows, unassigned = set(), [], 0
    for row in rows:
        sources = [item["forecasts"].get("hybrid", {}).get("source_method") for item in row["operations"].values()]
        unassigned += sources.count(None)
        if any(source != "route_replay" for source in sources):
            graph_groups.add(key(row))
        if any(source in ("direct", "zero", None) for source in sources):
            direct_rows.append(row)
    scope = {group: {"route_replay", "graph_exact"} if group in graph_groups else {"route_replay"} for group in groups}
    return scope, direct_rows, unassigned


def strategy_cost(method, rows, groups, forecasts, jobs, matrix, seal, effort, history, registration, stopping):
    subjects = {group[0] for group in groups}
    scope = {group: {method} for group in groups}
    direct = []
    prerequisite = []
    setup_methods = {method}
    missing_hybrid_source = 0
    if method == "zero":
        units = []
    elif method in DIRECT:
        direct = direct_units(rows, seal, matrix, jobs, method)
        prerequisite = [forecast_unit(group, forecasts.get(group), jobs, {"b0"}) for group in groups]
        units = direct
    elif method == "hybrid":
        scope, required_rows, missing_hybrid_source = hybrid_cost_scope(rows, groups)
        direct = direct_units(required_rows, seal, matrix, jobs, "direct")
        setup_methods = {item for items in scope.values() for item in items}
        if direct:
            setup_methods.add("direct")
        units = [forecast_unit(group, forecasts.get(group), jobs, scope[group]) for group in scope]+direct
    else:
        units = [forecast_unit(group, forecasts.get(group), jobs, scope[group]) for group in scope]

    aliases = {"historical": "graph_exact", "route_replay": "routing", "direct_shrunk": "direct",
               "first_pair": "direct", **dict.fromkeys(HEALTHY, "b0")}
    classifications = {"common", *setup_methods, *(aliases[m] for m in setup_methods if m in aliases)}
    historical = [row for row in history if row["subject"] in {"all", *subjects} and row["method"] in classifications]
    people = historical_personnel(setup_methods, effort, subjects)
    common_runner = [*historical, details("preregistered_workflow_setup", job_cost(registration, expected=False), job_refs(registration))]
    stopping_cost = band(0, 0)
    if direct and method != "first_pair":
        measured = job_cost(stopping, expected=True)
        stopping_cost = band(0, measured["hi"]) if method == "hybrid" and len(direct) < sum(row.get("status") == "qualified" for row in rows) else measured
    complete = total([*common_runner, *(unit["interval"] for unit in (*units, *prerequisite)), stopping_cost])
    if missing_hybrid_source:
        complete = band(complete["lo"])

    # Acquisition is shared by every numeric output of a physical job. First and
    # remaining refer to the prospectively ordered batches, without per-output proration.
    first_unit = units[:1]
    first_subject = groups[0][0] if groups else None
    first_history = [row for row in historical if row["subject"] in ("all", first_subject)]
    remaining_history = [row for row in historical if row["subject"] not in ("all", first_subject)]
    first_qualification = prerequisite[:1]
    if len(units) <= 1:
        first_stopping, remaining_stopping = stopping_cost, band(0, 0)
    else:
        first_stopping = remaining_stopping = band(0, stopping_cost["hi"])
    first_runner = total([*first_history, common_runner[-1], *(unit["interval"] for unit in (*first_unit, *first_qualification)), first_stopping])
    remaining_runner = total([*remaining_history, *(unit["interval"] for unit in (*units[1:], *prerequisite[1:])), remaining_stopping])
    first_people = total(row for row in people if row["subject"] in ("all", first_subject))
    remaining_people = total(row for row in people if row["subject"] not in ("all", first_subject))
    return {"runner_minutes": complete, "engineer_minutes": total(people), "historical_runner_stages": historical,
            "engineer_stages": people, "acquisition_batches": units, "shared_scope_registration_runner_minutes": common_runner[-1],
            "healthy_qualification_prerequisites": prerequisite,
            "direct_stopping_runner_minutes": {**stopping_cost, "jobs": job_refs(stopping) if direct and method != "first_pair" else []},
            "first_forecast_batch": {"unit": first_unit[0]["unit"] if first_unit else None,
                                     "runner_minutes": first_runner, "engineer_minutes": first_people},
            "remaining_forecast_batches": {"runner_minutes": remaining_runner, "engineer_minutes": remaining_people},
            "hybrid_sources_unavailable": missing_hybrid_source}


def assess(doc, runner, effort, *, artifacts, history=None):
    matrix = doc["matrix"]
    rows = doc["rows"]
    groups = list(dict.fromkeys(key(row) for row in rows))
    jobs = runner.get("jobs", [])
    accuracy = doc["portfolio_versus_pbs"]
    if "pbs" not in accuracy:
        raise ValueError("Economic evaluation requires the registered PBS reference")
    mode = matrix.get("mode", doc.get("series"))
    tolerance = matrix.get("resolution_per_1000", doc.get("sampling", {}).get("design_tolerance_per_1000", 10))
    if type(tolerance) not in (int, float) or not 0 < tolerance <= 1000:
        raise ValueError("A finite positive accuracy tolerance must be registered")
    budget = matrix.get("economic_cost_tolerance_minutes", {})
    if any(axis not in ("runner_minutes", "engineer_minutes") or type(value) not in (float, int) or not math.isfinite(value) or value < 0
           for axis, value in budget.items()):
        raise ValueError("Cost tolerance must be a finite non-negative minute limit on a recognized resource axis")
    history = historical_ledger() if history is None else history
    indexed = index_artifacts(artifacts)
    stopping = [job for job in jobs if job.get("group") == "direct_and_stopping" and "case-direct-" not in job.get("job", "")]
    validation = [job for job in jobs if job.get("group") == "shared_validation" or "case-validation-" in job.get("job", "")]
    registration = [job for job in jobs if job.get("group") == "qualification_or_workflow_overhead"
                    and re.search(r"\b(plan|register|registration)\b", job.get("job", ""), re.I)]
    planning_and_reporting = [job for job in jobs if job.get("group") == "qualification_or_workflow_overhead" and job not in registration]
    seal = doc.get("direct_seal") or {}
    methods = {method: strategy_cost(method, rows, groups, indexed, jobs, matrix, seal, effort, history, registration, stopping)
               for method in accuracy}
    if "zero" in methods:
        http_baseline = [forecast_unit(group, indexed.get(group), jobs, {"b0"}) for group in groups]
        methods["zero"]["optional_absolute_http_baseline"] = {"runner_minutes": total(unit["interval"] for unit in http_baseline),
                                                              "batches": http_baseline, "charged_to_business_forecast": False}
    comparisons = compare(methods, accuracy, tolerance, budget, mode)
    reasons = {control: item["reason"] for control, item in comparisons.items() if item["verdict"] == "undetermined"}
    verdict = "undetermined"
    if mode == "pilot":
        reason = "This pilot measures cost and coverage descriptively. Its validation does not support a confirmatory economic verdict."
    elif any(item["verdict"] in ("control_dominates", "no_pbs_advantage") for item in comparisons.values()):
        verdict = "no_pbs_advantage"
        reason = "At least one applicable control conclusively matches or exceeds the registered external result at no greater complete effort."
    elif comparisons and all(item["verdict"] == "pbs_supported" for item in comparisons.values()):
        verdict = "supported_on_registered_portfolio"
        reason = "PBS met the prespecified external tolerance and the complete two-resource comparison against every registered control."
    else:
        grounds = ", ".join(sorted(set(reason.replace("_", " ") for reason in reasons.values()))) or "no comparable control evaluated"
        reason = f"A complete comparison remains unresolved because of {grounds}."
    return {"economic_verdict": verdict, "reason": reason, "methods": methods, "comparisons": comparisons,
            "runner": runner, "historical_human_effort": effort, "historical_runner_ledger": history,
            "shared_validation": {"runner_minutes": job_cost(validation, expected=any(row.get("status") == "qualified" for row in rows)),
                                  "jobs": job_refs(validation), "charged_to_strategies": False},
            "shared_scientific_workflow_overhead": {"runner_minutes": job_cost(planning_and_reporting, expected=False),
                                                   "jobs": job_refs(planning_and_reporting)},
            "accuracy_tolerance_per_1000": tolerance, "cost_tolerance_minutes": budget,
            "scope": "Historic setup and actual method acquisition are charged once. The first observable output is a batch. "
                     "Stopping overhead is recorded once in the total. When several batches share a stopping job, their allocated bounds do not add. "
                     "Validation and reporting are measured separately from competing forecast preparation."}
