"""Seal independent direct predictions and report the registered combined experiment."""

import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
from statistics import correlation, mean
import time

from . import costs
from .combined_cost import assess
from .combined_score import compare_forecasts, interval
from .effort import human_effort
from .live import OPERATIONS, save
from .stats import estimate_direct


KEY = ("system", "footprint", "replicas", "profile", "condition")
STRUCTURAL = ("pbs", "historical", "graph_exact", "route_replay", "zero")
DIRECT = ("direct", "direct_shrunk", "first_pair")
HARM = (-1000, 1000)
RATE = (0, 1)
LEDGER = Path(__file__).resolve().parents[1] / "costs/human-effort.csv"
REPOSITORY = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def case_key(value):
    return tuple(value[k] for k in KEY)


def number(value, bounds=None):
    if type(value) not in (int, float) or not math.isfinite(value):
        return None
    if bounds and not bounds[0] <= value <= bounds[1]:
        raise ValueError(f"Value {value} outside {bounds}")
    return value


def qualification_open(row):
    return row.get("eligible") is not False and row.get("qualified") is not False and row.get("status") not in {
        "unqualified", "ineligible", "unresolved", "unsupported", "not_qualified", "qualification_failed",
        "qualification_missing", "missing", "no_observation"}


def registration(root):
    versions = {}
    for path in sorted(root.rglob("matrix.json")):
        doc = read(path)
        if isinstance(doc, dict) and "planned" in doc:
            versions[canonical(doc)] = doc
    if len(versions) != 1:
        raise ValueError("One unambiguous registered matrix.json is required")
    encoded, matrix = next(iter(versions.items()))
    planned = matrix["planned"]
    if not isinstance(planned, list) or not planned or len({case_key(row) for row in planned}) != len(planned):
        raise ValueError("Empty or duplicate registered conditions")
    for row in planned:
        if row["system"] not in OPERATIONS or not row["condition"]:
            raise ValueError("Invalid registered system or condition")
    for field in ("direct_seeds", "validation_seeds"):
        seeds = matrix[field]
        if not seeds or sorted(set(seeds)) != seeds or any(type(s) is not int for s in seeds):
            raise ValueError(f"Expected ordered unique campaign IDs in {field}")
    if set(matrix["direct_seeds"]) & set(matrix["validation_seeds"]):
        raise ValueError("Direct and validation seeds must be disjoint")
    return matrix, hashlib.sha256(encoded.encode()).hexdigest()


def cell_index(root, roles):
    cells = {}
    for path in sorted(root.rglob("cell.json")):
        meta = read(path)
        role = meta.get("role")
        if role not in roles:
            continue
        key = (role, case_key(meta)[:-1], None) if role == "forecast" else (role, case_key(meta), meta["seed"])
        if key in cells:
            raise ValueError(f"Duplicate or rerun campaign without separate registration: {key}")
        cells[key] = (meta, path.parent)
    return cells


def bound(value, limits):
    if not value or value.get("lo") is None or value.get("hi") is None:
        return None
    lo, hi = number(value["lo"], limits), number(value["hi"], limits)
    if lo is None or hi is None or lo > hi:
        raise ValueError("Invalid identified outcome interval")
    return interval(lo, hi)


def average(values, limits):
    """A missing deployment keeps its registered weight and the full possible interval."""
    if not values:
        return interval(None, None)
    bands = [bound(v, limits) for v in values]
    return interval(mean(v["lo"] if v else limits[0] for v in bands),
                    mean(v["hi"] if v else limits[1] for v in bands))


def read_pair(entry):
    if not entry:
        return None
    meta, folder = entry
    path = folder / "pair.json"
    if meta.get("status") != "complete" or not path.is_file():
        return None
    mask_path = folder / "mask.json"
    if not mask_path.is_file():
        return None
    mask = read(mask_path)
    chosen, condition = mask.get("chosen"), meta["condition"]
    if not isinstance(chosen, list) or not chosen or mask.get("condition") != condition or len(chosen) != len(set(chosen)):
        raise ValueError("Invalid registered fault mask for the observed campaign")
    if re.fullmatch(r"k[1-9][0-9]*", condition) and len(chosen) != int(condition[1:]):
        raise ValueError("Observed mask cardinality differs from the registered random outage")
    named = {"fineract": "api2", "train-ticket": "ts-order-service#2"}
    if condition == "withdraw" and chosen != [named[meta["system"]]]:
        raise ValueError("Observed named withdrawal removed a different physical slot")
    pair = read(path)
    for label in ("healthy", "fault"):
        block = pair[label]
        role = block.get("role", "")
        if ((block["system"], block["seed"]) != (meta["system"], meta["seed"])
                or role != meta["role"] and not role.startswith("combined-" + meta["role"] + "-")):
            raise ValueError("Pair does not belong to its registered campaign")
    if set(pair["operations"]) != set(OPERATIONS[meta["system"]]):
        raise ValueError("Incomplete operation inventory in scored pair")
    return pair


def pair_rate(pair, arm, op):
    if pair is None:
        return None
    raw = pair[arm]["workload_http"] if op == "workload" else pair[arm]["operations"][op]["http"]
    return bound(raw, RATE)


def pair_harm(pair, op):
    return bound(pair["operations"][op]["business_harm_per_1000"], HARM) if pair else None


def direct_cell(row, cells, seeds, looks, through):
    key = case_key(row)
    ops = OPERATIONS[row["system"]]
    selected, records, pairs, sources = [], [], [], []
    present = [s for s in seeds if ("direct", key, s) in cells]
    # Within a launched wave, a missing earlier job is an unknown scheduled outcome.
    # A completely absent final wave cannot be distinguished from a wave not purchased.
    exposed = max([through, *[seeds.index(s) + 1 for s in present]])
    decision = "not_qualified" if not qualification_open(row) else "continue"
    result = estimate_direct([], ops, len(seeds))
    if qualification_open(row):
        for n, seed in enumerate(seeds[:exposed], 1):
            entry = cells.get(("direct", key, seed))
            pair = read_pair(entry)
            selected.append(seed)
            pairs.append(pair)
            source = {"seed": seed, "status": entry[0]["status"] if entry else "missing"}
            if entry:
                source.update(finished_at=entry[0].get("finished_at"))
            if pair:
                source["pair_sha256"] = digest(entry[1] / "pair.json")
            sources.append(source)
            bands = {op: pair_harm(pair, op) for op in ops}
            records.append({"seed": seed, "operations": {
                op: {"lo": b["lo"] if b else HARM[0], "hi": b["hi"] if b else HARM[1],
                     "delta": b["point"] if b else None} for op, b in bands.items()}})
            if n in looks:
                result = estimate_direct(records, ops, len(seeds))
                if result["stop"]:
                    decision = result["stop_reason"]
                    break
        if len(selected) not in looks:
            result = estimate_direct(records, ops, len(seeds))
    terminal = decision != "continue"
    next_look = next((n for n in looks if n > len(selected)), len(seeds))
    operations = {}
    for op in ops:
        estimate = result["operations"][op]
        operations[op] = {**estimate, "harm_per_1000": estimate["delta"] if terminal else None,
                          "identified_harm_per_1000": interval(*estimate["identified"]),
                          "first_healthy_http": pair_rate(pairs[0], "healthy", op) if pairs else None,
                          "first_fault_http": pair_rate(pairs[0], "fault", op) if pairs else None,
                          "healthy_http": average([pair_rate(p, "healthy", op) for p in pairs], RATE),
                          "fault_http": average([pair_rate(p, "fault", op) for p in pairs], RATE)}
    return {**dict(zip(KEY, key)), "continue": not terminal, "decision": decision, "seeds": selected,
            "next_seeds": [] if terminal else seeds[len(selected):next_look], "sources": sources,
            "unneeded_but_launched": [s for s in present if s not in selected],
            "operations": operations, "workload_http": {
                arm: average([pair_rate(p, arm, "workload") for p in pairs], RATE) for arm in ("healthy", "fault")},
            "first_workload_http": {arm: pair_rate(pairs[0], arm, "workload") if pairs else None for arm in ("healthy", "fault")}}


def seal(root, out, now=None, through=0):
    root, out = Path(root), Path(out)
    matrix, matrix_sha = registration(root)
    cells = cell_index(root, {"direct"})
    seeds = matrix["direct_seeds"]
    looks = matrix.get("direct_looks", [n for n in (4, 8) if n < len(seeds)] + [len(seeds)])
    if not looks or sorted(set(looks)) != looks or looks[0] < 1 or looks[-1] != len(seeds) or len(looks) > 3:
        raise ValueError("The direct estimator requires up to three registered looks ending at the cap")
    if through not in (0, *looks):
        raise ValueError("The number of launched direct campaigns must be a registered look")
    rows = [direct_cell(row, cells, seeds, looks, through) for row in matrix["planned"]]
    when = time.time() if now is None else now
    for item in rows:
        for source in item["sources"]:
            end = number(source.get("finished_at"))
            if source.get("pair_sha256") and (end is None or end > when):
                raise ValueError("Direct evidence does not predate the seal")
    result = {"schema_version": 1, "frozen_at": when, "matrix_sha256": matrix_sha, "looks": looks,
              "continue": any(r["continue"] for r in rows), "cells": rows}
    path = out / "direct.json"
    save(path, result)
    (out / "direct.sha256").write_text(digest(path) + "  direct.json\n", encoding="ascii")
    return result


def verified(path, checksum):
    if not path.is_file() or not checksum.is_file():
        return False
    words = checksum.read_text(encoding="ascii").split()
    return len(words) in (1, 2) and words[0] == digest(path) and (len(words) == 1 or words[1] == path.name)


def find_seal(root, matrix_sha, explicit=None):
    paths = [Path(explicit)] if explicit else sorted(root.rglob("direct.json"))
    found = {}
    for path in paths:
        if not verified(path, path.with_suffix(".sha256")):
            raise ValueError("Missing or invalid checksum for the sealed direct estimate")
        doc = read(path)
        if doc["matrix_sha256"] != matrix_sha:
            raise ValueError("The sealed direct estimate uses a different registered matrix")
        found[digest(path)] = doc
    if len(found) > 1:
        raise ValueError("Multiple distinct seals: specify the prospectively chosen final --seal path")
    return next(iter(found.items()), (None, None))


def declared_registration(root, explicit=None):
    paths = [Path(explicit)] if explicit else sorted(root.rglob("declared-registration.json"))
    unique = {}
    for path in paths:
        if not verified(path, path.with_suffix(".sha256")):
            raise ValueError("Missing or invalid checksum for the declared control registration")
        unique[digest(path)] = read(path)
    if len(unique) > 1:
        raise ValueError("Multiple distinct declared-control registrations")
    if not unique:
        return None
    sha, doc = next(iter(unique.items()))
    return {"sha256": sha, "receipt": doc}


def declared_contract(registration, row, entry, first_validation, clock_known):
    from .declared_fineract import forecast

    if row["system"] != "fineract":
        return None, "outside_fineract_contract"
    doc = registration["receipt"]
    registered_at = number(doc.get("registered_at"))
    if (doc.get("schema_version") != 1 or doc.get("policy") != "declared_fineract_then_hybrid"
            or doc.get("fallback") != "hybrid" or set(doc.get("operations", [])) != {"read-account", "deposit"}
            or not re.fullmatch(r"[0-9a-f]{40}", str(doc.get("source_sha", "")))):
        return None, "unrecognized_policy_or_source"
    if not clock_known or registered_at is None or first_validation is not None and registered_at > first_validation:
        return None, "registration_not_verified_before_validation"
    if not entry:
        return None, "no_forecast_deployment_inventory"
    meta, folder = entry
    if doc["source_sha"] != meta.get("source_sha") or any(
            doc.get(k) is not None and str(doc[k]) != str(meta.get(k)) for k in ("source_run", "source_attempt")):
        return None, "frozen_source_identity_mismatch"
    end = number(meta.get("finished_at"))
    if end is None or first_validation is not None and end > first_validation:
        return None, "inventory_not_verified_before_validation"
    files = {"composition": REPOSITORY / "deploy/fineract/compose.yaml",
             "routing": REPOSITORY / "deploy/fineract/haproxy.cfg"}
    hashes = dict(doc.get("configuration_sha256") or {})
    checked = {**files, "policy": REPOSITORY / "study/declared_fineract.py"}
    hashes["policy"] = doc.get("policy_sha256")
    for name, path in checked.items():
        if not path.is_file() or hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest() != hashes.get(name):
            return None, "frozen_" + name + "_sha256_mismatch"
    inv = folder / "inventory.json"
    if not inv.is_file():
        return None, "unavailable_physical_inventory"
    try:
        value = forecast(row["system"], row["replicas"], row["condition"], **files, inventory=read(inv))
    except (TypeError, KeyError, ValueError):
        return None, "unverified_physical_inventory"
    if value is None:
        return None, "declared_contract_inapplicable"
    frozen = doc.get("predictions", {}).get(str(row["replicas"]), {}).get(row["condition"])
    if not frozen or any(frozen.get(k) != value[k] for k in ("availability", "harm_per_1000", "policy", "evidence", "status")):
        return None, "prospective_numeric_table_mismatch"
    return frozen, "declared_contract"


def outcome_summary(values, limits, family):
    identification = average(values, limits)
    n = len(values)
    # Independent deployments within a condition, bounded campaign means and a
    # simultaneous Bonferroni correction. No independence between conditions is assumed.
    radius = (limits[1] - limits[0]) * math.sqrt(math.log(2 * family / 0.05) / (2 * n))
    return {"identification": identification, "planned": n, "observed": sum(v is not None for v in values),
            "identified_campaigns": sum(v is not None and v["point"] is not None for v in values),
            "simultaneous_95": interval(max(limits[0], identification["lo"] - radius),
                                       min(limits[1], identification["hi"] + radius))}


def job_source(entry):
    if not entry:
        return {"status": "missing"}
    meta, _ = entry
    return {k: meta[k] for k in ("status", "seed", "started_at", "finished_at", "source_sha", "forecast_sha256",
                                 "direct_sha256", "source_run", "source_attempt", "error_type", "error") if k in meta}


def forecast_group(entry, first_validation, clock_known):
    if not entry:
        return {}, {"status": "missing"}
    meta, folder = entry
    source = job_source(entry)
    path = folder / "forecast.json"
    if meta.get("status") != "complete" or not path.exists():
        return {}, source
    if not verified(path, folder / "forecast.sha256"):
        return {}, {**source, "status": "unverified_forecast_checksum"}
    doc = read(path)
    if doc["system"] != meta["system"] or doc["replicas"] != meta["replicas"] or doc["seed"] != meta["seed"]:
        raise ValueError("Forecast does not belong to its deployment")
    end, produced = number(meta.get("finished_at")), number(doc.get("produced_at"))
    source["sha256"] = digest(path)
    if (end is None or produced is None or produced > end or not clock_known
            or first_validation is not None and end > first_validation):
        return {}, {**source, "status": "unverified_freeze_before_validation"}
    source.update(status="sealed", produced_at=produced, semantics=doc.get("forecast_semantics"))
    return doc, source


def healthy_baseline(entry, first_validation, clock_known):
    if not entry:
        return {}, {}
    meta, folder = entry
    path = folder / "healthy-http-baseline.json"
    if not path.is_file():
        return {}, {}
    doc = read(path)
    produced, end = number(doc.get("produced_at")), number(meta.get("finished_at"))
    if (not clock_known or end is None or produced is None or produced > end
            or first_validation is not None and end > first_validation):
        return {}, {"status": "unverified_freeze_before_validation"}
    baseline = {op: bound(doc["operations"].get(op), RATE) for op in OPERATIONS[meta["system"]]}
    return baseline, {"status": "sealed", "produced_at": produced, "sha256": digest(path)}


def campaign_observation(role, seed, key, entry):
    record = {**dict(zip(KEY, key)), "role": role, "seed": seed, **job_source(entry)}
    pair = read_pair(entry)
    if entry:
        mask_path = entry[1] / "mask.json"
        if mask_path.is_file():
            mask = read(mask_path)
            if mask["condition"] != key[-1]:
                raise ValueError("Fault mask belongs to a different registered condition")
            record.update(mask=mask.get("chosen"), arm_order=mask.get("arm_order"))
    if pair:
        record.update(pair_sha256=digest(entry[1] / "pair.json"), operations=pair["operations"])
        for arm in ("healthy", "fault"):
            record[arm] = {k: pair[arm].get(k) for k in (
                "block", "client_timeout_seconds", "offered", "attempted_known", "generator_reported_drops",
                "operations", "workload_http")}
    elif entry and record["status"] == "complete":
        record["status"] = "missing_pair_or_mask"
    return record, pair


def point_rec(harm=None, healthy=None, fault=None, **extra):
    return {"harm_per_1000": number(harm, HARM), "healthy_http": number(healthy, RATE),
            "fault_http": number(fault, RATE), **extra}


def op_predictions(model, source, op, condition, direct, direct_valid):
    forecasts = {}
    for method in STRUCTURAL:
        series = model.get("operations", {}).get(op, {}).get(method, {})
        data = series.get(condition, {})
        forecasts[method] = point_rec(
            data.get("harm_per_1000"), series.get("healthy", {}).get("availability"), data.get("availability"),
            status=data.get("status", source["status"]), reason=data.get("reason"))
    # The zero contrast is known before acquisition. Absolute HTTP availability
    # needs a timely, independently frozen healthy observation for this operation.
    baseline = bound(model.get("healthy_http_baseline", {}).get(op), RATE)
    healthy = baseline["point"] if baseline else None
    forecasts["zero"] = point_rec(0, healthy, healthy, status="registered_zero_contrast", healthy_http_interval=baseline,
                                  http_source="healthy_discovery_attempts" if healthy is not None else "unidentified")
    data = direct.get("operations", {}).get(op, {})
    ready = direct_valid and not direct.get("continue", True)
    for method, field in zip(DIRECT, ("harm_per_1000", "direct_shrunk", "first_pair")):
        label = {"direct": "", "first_pair": "first_"}.get(method)
        rates = {arm: (data.get(label + arm + "_http") or {}).get("point")
                 if ready and label is not None else None for arm in ("healthy", "fault")}
        forecasts[method] = point_rec(
            data.get(field) if ready else None, rates["healthy"], rates["fault"],
            status=direct.get("decision", "missing") if ready else "no_prospective_seal")
    # This order is fixed before held-out traffic. Choosing the best error after
    # validation would give the control information unavailable to an engineer.
    selected = next(m for m in ("route_replay", "graph_exact", "direct", "zero")
                    if forecasts[m]["harm_per_1000"] is not None)
    forecasts["hybrid"] = {**forecasts[selected], "source_method": selected}
    return forecasts


def workload_predictions(model, by_op, direct, direct_valid):
    batch = model.get("batch") or {}
    mix = batch.get("mix", {"read": 4, "write": 1})
    weights = (mix["read"], mix["write"])
    if min(weights) <= 0:
        raise ValueError("The registered HTTP mix must include both operations")
    result = {}
    hybrids = [m for m in ("hybrid", "declared_hybrid") if m in next(iter(by_op.values()))["forecasts"]]
    for method in (*STRUCTURAL, *hybrids):
        sides = {}
        for side in ("healthy_http", "fault_http"):
            rates = [record["forecasts"][method][side] for record in by_op.values()]
            sides[side] = (sum(r * w for r, w in zip(rates, weights)) / sum(weights)
                           if all(r is not None for r in rates) else None)
        result[method] = sides
    for method, field in (("direct", "workload_http"), ("first_pair", "first_workload_http")):
        pooled = direct.get(field, {}) if direct_valid and not direct.get("continue", True) else {}
        result[method] = {f"{arm}_http": (pooled.get(arm) or {}).get("point") for arm in ("healthy", "fault")}
    for method in hybrids:
        if all(data["forecasts"][method]["source_method"] == "direct" for data in by_op.values()):
            result[method] = dict(result["direct"])
    return result


def bias(prediction, live):
    return interval(prediction - live["hi"], prediction - live["lo"]) if prediction is not None else interval(None, None)


def curve_summary(rows):
    """The historical curve averages campaigns at each distinct positive k before Pearson."""
    groups = {}
    for row in rows:
        match = re.fullmatch(r"k([1-9][0-9]*)", row["condition"])
        unresolved = row["condition"].startswith("fraction-")
        if not match and not unresolved:
            continue
        records = {**row["operations"], "workload": row["workload"]}
        for op, data in records.items():
            observed = data["fault_http"]
            for method, forecast in data["forecasts"].items():
                if method == "direct_shrunk":
                    continue
                key = (*case_key(row)[:-1], op, method)
                groups.setdefault(key, []).append({
                    "condition": row["condition"], "k": int(match[1]) if match else None, "achieved_fraction": row.get("achieved_fraction"),
                    "predicted": forecast["fault_http"], "live": observed["identification"],
                    "observed_campaigns": observed["observed"],
                    "model_minus_live": bias(forecast["fault_http"], observed["identification"])})
    curves = []
    for key, points in groups.items():
        points.sort(key=lambda p: (p["k"] is None, p["k"] or 0, p["condition"]))
        usable = [(p["predicted"], p["live"]["point"]) for p in points
                  if p["k"] is not None and p["predicted"] is not None and p["live"]["point"] is not None and p["observed_campaigns"]]
        rho = None
        if len(usable) >= 3:
            x, y = zip(*usable)
            if len(set(x)) > 1 and len(set(y)) > 1:
                rho = correlation(x, y)
        curves.append({**dict(zip((*KEY[:-1], "operation", "method"), key)), "points": points,
                       "identified_points": len(usable), "registered_points": len(points),
                       "pearson_on_identified": rho,
                       "pearson_full_curve": rho if len(usable) == len(points) else None})
    return curves


def runner_costs(environment):
    run_id = environment.get("GITHUB_RUN_ID")
    if not run_id or not environment.get("GH_TOKEN") or not environment.get("GITHUB_REPOSITORY"):
        return {"status": "not_collected", "run_id": run_id, "jobs": [], "known_minutes": None}
    jobs, seen, error = [], set(), None
    try:
        for attempt in range(1, int(environment.get("GITHUB_RUN_ATTEMPT", 1)) + 1):
            for job in costs.pages(f"/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100", "jobs"):
                if job["id"] in seen:
                    continue
                seen.add(job["id"])
                minutes = (0 if job.get("conclusion") == "skipped" else
                           costs.elapsed(job.get("started_at"), job.get("completed_at")))
                name = job["name"].lower()
                if "validation" in name or "holdout" in name:
                    group = "shared_validation"
                elif "direct" in name or "seal" in name:
                    group = "direct_and_stopping"
                elif "forecast" in name or "discovery" in name:
                    group = "shared_forecast_job"
                else:
                    group = "qualification_or_workflow_overhead"
                jobs.append({"attempt": attempt, "id": job["id"], "job": job["name"], "group": group,
                             "status": job["status"], "conclusion": job.get("conclusion"), "minutes": minutes,
                             "started_at": job.get("started_at"), "completed_at": job.get("completed_at"),
                             "url": job.get("html_url")})
    except (OSError, ValueError, KeyError) as exc:
        error = type(exc).__name__
    groups = {}
    for job in jobs:
        total = groups.setdefault(job["group"], {"known_minutes": 0, "open_or_missing_durations": 0})
        if job["minutes"] is None:
            total["open_or_missing_durations"] += 1
        else:
            total["known_minutes"] += job["minutes"]
    complete = bool(jobs) and not error and all(j["minutes"] is not None for j in jobs)
    return {"status": "complete" if complete else "partial", "error": error, "run_id": run_id, "jobs": jobs,
            "known_minutes": sum(j["minutes"] for j in jobs if j["minutes"] is not None) if jobs else None,
            "groups": groups, "scope": "Current workflow including failures and stopping. An open job has unknown duration."}


def accuracy_table(rows, reference):
    campaigns, sampling = {}, {}
    first = next(iter(rows[0]["operations"].values()))["forecasts"]
    predictions = {method: {} for method in first}
    for row in rows:
        for op, data in row["operations"].items():
            case = canonical([*case_key(row), op])
            campaigns[case] = data["campaign_harm_per_1000"]
            sampling[case] = [data["business_harm_per_1000"]["simultaneous_95"]]
            if data["forecasts"].keys() != predictions.keys():
                raise ValueError("Different methods were scored on the registered portfolio")
            for method in predictions:
                predictions[method][case] = data["forecasts"][method]["harm_per_1000"]
    identified = compare_forecasts(campaigns, predictions, reference)["methods"]
    uncertainty = compare_forecasts(sampling, predictions, reference)["methods"]
    result = {}
    for method, values in identified.items():
        cases = values["case_errors"]
        paired = [k for k in cases if predictions[reference].get(k) is not None]
        result[method] = {
            "registered_operations_conditions": len(campaigns), "point_forecasts": len(cases),
            "observed_on_forecast_support": sum(any(b is not None for b in campaigns[case]) for case in cases),
            "mae_per_1000": values["mae_per_1000"],
            "mae_per_1000_simultaneous_95": uncertainty[method]["mae_per_1000"],
            "paired_with_reference": len(paired),
            "identical_points_to_reference": sum(predictions[method][k] == predictions[reference][k] for k in paired),
            "reference_minus_method_mae": values["reference_minus_method_mae"],
            "reference_minus_method_mae_simultaneous_95": uncertainty[method]["reference_minus_method_mae"]}
    return result


def group_results(rows):
    groups = {}
    for row in rows:
        groups.setdefault(case_key(row)[:-1], []).append(row)
    output = []
    for group, items in groups.items():
        planned = sum(r["planned_validation_campaigns"] for r in items)
        witnessed = sum(r["observed_validation_campaigns"] for r in items)
        output.append({**dict(zip(KEY[:-1], group)), "registered_conditions": len(items),
                       "planned_validation_campaigns": planned, "observed_validation_campaigns": witnessed,
                       "versus_direct": accuracy_table(items, "direct"), "versus_pbs": accuracy_table(items, "pbs")})
    return output


def attach_http_bias(data):
    for forecast in data["forecasts"].values():
        for arm in ("healthy", "fault"):
            field = arm + "_http"
            forecast[arm + "_model_minus_live"] = bias(forecast[field], data[field]["identification"])


def describe_report(matrix, matrix_sha, cells, sealed, sealed_sha, declared=None):
    seeds = matrix["validation_seeds"]
    starts = [number(meta.get("started_at")) for (role, _, _), (meta, _) in cells.items() if role == "validation"]
    clock_known = all(t is not None for t in starts)
    first_validation = min(starts) if starts and clock_known else None
    if declared:
        receipt = declared["receipt"]
        timestamp = number(receipt.get("registered_at"))
        if matrix.get("source_run") and str(receipt.get("source_run")) != str(matrix["source_run"]):
            raise ValueError("Declared-control registration names a different experiment")
        registered_on_time = clock_known and timestamp is not None and (first_validation is None or timestamp <= first_validation)
        declared = {**declared, "precedes_observed_validation": registered_on_time,
                    "scope": "registered_with_campaign_source" if receipt.get("registration_commit") == receipt.get("source_sha")
                    else "separate_registration_on_same_heldout_campaigns"}
    prospective = bool(sealed and clock_known and not sealed["continue"] and
                       number(sealed.get("frozen_at")) is not None and
                       (first_validation is None or sealed["frozen_at"] <= first_validation))
    direct_index = {case_key(row): row for row in sealed["cells"]} if sealed else {}
    planned = {case_key(row) for row in matrix["planned"]}
    if sealed and (set(direct_index) != planned or len(direct_index) != len(sealed["cells"])):
        raise ValueError("The direct seal does not cover exactly the registered matrix")
    groups, rows, campaigns = {}, [], []
    family = sum(3 * len(OPERATIONS[row["system"]]) + 2 for row in matrix["planned"])
    for registered in matrix["planned"]:
        key = case_key(registered)
        if key[:-1] not in groups:
            entry = cells.get(("forecast", key[:-1], None))
            model, source = forecast_group(entry, first_validation, clock_known)
            standalone, proof = healthy_baseline(entry, first_validation, clock_known)
            if standalone:
                embedded = model.get("healthy_http_baseline", {})
                if embedded and any(bound(embedded.get(op), RATE) != val for op, val in standalone.items()):
                    raise ValueError("Standalone healthy baseline differs from frozen forecast evidence")
                model["healthy_http_baseline"] = standalone
            groups[key[:-1]] = (model, {**source, "healthy_baseline": proof})
        model, model_source = groups[key[:-1]]
        direct = direct_index.get(key, {})
        direct_seeds = {s for s in matrix["direct_seeds"] if ("direct", key, s) in cells} | set(direct.get("seeds", []))
        source_by_seed = {s["seed"]: s for s in direct.get("sources", [])}
        for seed in sorted(direct_seeds):
            entry = cells.get(("direct", key, seed))
            record, _ = campaign_observation("direct", seed, key, entry)
            source = source_by_seed.get(seed, {})
            if source.get("pair_sha256") and entry and record.get("pair_sha256") != source["pair_sha256"]:
                raise ValueError("Direct campaign differs from the evidence used by its seal")
            record["used_by_stopping_rule"] = seed in direct.get("seeds", [])
            campaigns.append(record)
        observed, masks, receipts = [], set(), []
        for seed in seeds:
            rec, pair = campaign_observation("validation", seed, key, cells.get(("validation", key, seed)))
            campaigns.append(rec)
            observed.append(pair)
            if pair:
                receipts.append(rec)
            if pair and rec.get("mask") is not None:
                masks.add(tuple(sorted(rec["mask"])))
        if any(observed) and not qualification_open(registered):
            raise ValueError("An ineligible condition has observations outside the registered protocol")
        direct_valid = prospective
        if any(r.get("direct_sha256") != sealed_sha for r in receipts
               if r.get("source_run") is not None or "direct_sha256" in r):
            direct_valid = False
        if model_source.get("sha256") and any(r.get("forecast_sha256") != model_source["sha256"] for r in receipts
                                               if r.get("source_run") is not None or "forecast_sha256" in r):
            model = {"healthy_http_baseline": model.get("healthy_http_baseline", {})} if model_source.get("healthy_baseline", {}).get("status") == "sealed" else {}
            model_source = {**model_source, "status": "inconsistent_validation_forecast_checksum"}
        declared_value, declared_reason = None, None
        if declared:
            declared_value, declared_reason = declared_contract(
                declared, registered, cells.get(("forecast", key[:-1], None)), first_validation, clock_known)
            if declared_value and any(rec.get("source_sha") != declared["receipt"].get("source_sha") for rec in receipts
                                      if rec.get("source_run") is not None or rec.get("source_sha") is not None):
                declared_value, declared_reason = None, "validation_source_identity_mismatch"
        ops = {}
        for op in OPERATIONS[key[0]]:
            outcomes = [pair_harm(pair, op) for pair in observed]
            ops[op] = {"business_harm_per_1000": outcome_summary(outcomes, HARM, family),
                       "campaign_harm_per_1000": outcomes,
                       "forecasts": op_predictions(model, model_source, op, key[-1], direct, direct_valid)}
            if declared:
                if not declared["precedes_observed_validation"]:
                    numeric = point_rec(status="unverified_prevalidation_registration", source_method=None, policy_branch="not_prospective")
                elif declared_value is not None and op in ("read-account", "deposit"):
                    numeric = point_rec(declared_value["harm_per_1000"], 1, declared_value["availability"],
                                        status=declared_value["status"], source_method="declared_fineract",
                                        policy_branch="declared", policy=declared_value["policy"],
                                        evidence=declared_value["evidence"])
                else:
                    numeric = {**ops[op]["forecasts"]["hybrid"], "policy_branch": "hybrid_fallback",
                               "declaration_reason": declared_reason}
                ops[op]["forecasts"]["declared_hybrid"] = numeric
            for arm in ("healthy", "fault"):
                ops[op][arm + "_http"] = outcome_summary([pair_rate(p, arm, op) for p in observed], RATE, family)
            attach_http_bias(ops[op])
        workload = {"forecasts": workload_predictions(model, ops, direct, direct_valid)}
        for arm in ("healthy", "fault"):
            workload[arm + "_http"] = outcome_summary([pair_rate(p, arm, "workload") for p in observed], RATE, family)
        attach_http_bias(workload)
        detail = dict(model.get("conditions", {}).get(key[-1], {}))
        if re.fullmatch(r"k[1-9][0-9]*", key[-1]) and registered.get("slots"):
            k, slots = int(key[-1][1:]), registered["slots"]
            if detail and (detail.get("k", k), detail.get("total_slots", slots)) != (k, slots):
                raise ValueError("Frozen forecast and live inventory use different physical failure counts")
            detail.update(k=k, total_slots=slots, achieved_fraction=k / slots)
        rows.append({**detail, **registered, **({"declared_rule_status": declared_reason} if declared else {}),
                     "forecast_source": model_source, "direct_decision": direct.get("decision", "missing"),
                     "direct_seeds": direct.get("seeds", []), "direct_points_prospective": direct_valid and bool(direct),
                     "validation_seal_receipts": sum(r.get("direct_sha256") == sealed_sha for r in receipts if sealed_sha),
                     "planned_validation_campaigns": len(seeds), "observed_validation_campaigns": sum(p is not None for p in observed),
                     "distinct_observed_masks": len(masks), "operations": ops, "workload": workload})
    extras = []
    for role, key, seed in cells:
        if role == "forecast":
            registered = key in groups
        else:
            registered = key in planned and seed in matrix[role + "_seeds"]
        if not registered:
            extras.append({"role": role, "key": list(key), "seed": seed})
    series = matrix.get("mode", matrix.get("series", "unspecified"))
    return {"schema_version": 1, "series": series,
            "matrix_sha256": matrix_sha, "matrix": matrix, "rows": rows, "campaigns": campaigns,
            "provenance": {"sealed_direct_sha256": sealed_sha, "direct_frozen_at": sealed.get("frozen_at") if sealed else None,
                           "first_validation_at": first_validation, "validation_starts_known": clock_known,
                           "completed_direct_seal_precedes_validation": prospective, "unregistered_ignored": extras},
            "direct_seal": sealed, **({"declared_registration": declared} if declared else {}),
            "coverage_and_accuracy": group_results(rows),
            "direct_stopping": "Prespecified historical 20/40 stability heuristic. Validation uses the external 10 per 1,000 design tolerance.",
            "hybrid_selection": "By operation and condition, use the first numeric harm forecast in route_replay, graph_exact, direct, zero. Outcomes cannot select the source.",
            "portfolio_versus_direct": accuracy_table(rows, "direct"),
            "portfolio_versus_pbs": accuracy_table(rows, "pbs"), "http_curves": curve_summary(rows),
            "sampling": {"family_size": family, "confidence": 0.95,
                         "design_tolerance_per_1000": matrix.get("resolution_per_1000", 10),
                         "pilot_status": "descriptive_only_no_power_claim" if series == "pilot" else None,
                         "method": "Bonferroni-Hoeffding bounds over independent campaign means, propagated to paired errors.",
                         "identification": "Missing registered campaigns retain their full possible range. Average campaigns before absolute error."},
            "fault_ordering": {"status": "not_measured", "reason": "No predeclared release budget and independent matched edge-outage portfolio."},
            "business_scope": {"search": "This G1234 search oracle checks train presence. Correct residual seat counts are unverified.",
                               "writes": "The deadline applies to the observed client receipt. Reconciliation checks the committed effect after the window."}}


def fmt(value):
    if value is None:
        return "—"
    if isinstance(value, dict):
        if value.get("point") is not None:
            return f"{value['point']:.3f}".rstrip("0").rstrip(".")
        if value.get("lo") is not None:
            return f"[{fmt(value['lo'])}, {fmt(value['hi'])}]"
        return "—"
    return f"{value:.3f}".rstrip("0").rstrip(".")


def cost_minutes(value):
    lo, hi = value["lo"], value["hi"]
    if hi is None:
        return f"≥ {fmt(lo)} (upper unknown)"
    return fmt(lo) if lo == hi else f"[{fmt(lo)}, {fmt(hi)}]"


def write_markdown(path, doc):
    lines = ["# Combined transfer study", "", "Each campaign is one fresh deployment with matched healthy and fault windows. "
             "Business harm is the increase in incorrect or late operations per 1,000 offered. "
             "HTTP availability uses attempted requests. A zero is a numeric result. A dash indicates missing evidence.",
             "", "## Observed external outcomes", "",
             "| System / footprint | Replicas | Profile | Fault | Paired campaigns | Operation | Business harm / 1,000 | Healthy HTTP | Fault HTTP | PBS harm | Direct harm |",
             "|---|---:|---|---|---:|---|---:|---:|---:|---:|---:|"]
    for row in doc["rows"]:
        n, count = row["planned_validation_campaigns"], row["observed_validation_campaigns"]
        for op, data in row["operations"].items():
            def live(key):
                item = data[key]
                return fmt(item["identification"]) if item["observed"] else "no observation"
            lines.append(f"| {row['system']} / {row['footprint']} | {row['replicas']} | {row['profile']} | {row['condition']} "
                         f"| {count}/{n} | {op} | {live('business_harm_per_1000')} | {live('healthy_http')} | {live('fault_http')} "
                         f"| {fmt(data['forecasts']['pbs']['harm_per_1000'])} | {fmt(data['forecasts']['direct']['harm_per_1000'])} |")
    tolerance = doc["sampling"]["design_tolerance_per_1000"]
    if doc["sampling"]["pilot_status"]:
        lines += ["", "This is a pilot. Its independent validation pairs describe variation and cannot establish the power of a confirmatory comparison."]
    lines += ["", "## Forecast accuracy on the registered portfolio", "",
              "Each operation and condition has equal weight. The table gives a full-portfolio error only with complete "
              "forecast coverage. Intervals retain outcome ambiguity and missing campaigns. Sampling intervals also "
              f"allow for variation across independent deployments. The scenario uses {tolerance:g} operations per 1,000 as its design tolerance, "
              "the full laboratory SLO failure budget. This tolerance was chosen for the study.", "",
              "| Method | Numeric forecasts / planned | Live evidence on forecast support | MAE per 1,000 | Simultaneous 95% bounds | Direct minus method MAE |",
              "|---|---:|---:|---:|---:|---:|"]
    for method, item in doc["portfolio_versus_direct"].items():
        lines.append(f"| {method} | {item['point_forecasts']}/{item['registered_operations_conditions']} "
                     f"| {item['observed_on_forecast_support']} | {fmt(item['mae_per_1000'])} "
                     f"| {fmt(item['mae_per_1000_simultaneous_95'])} | {fmt(item['reference_minus_method_mae'])} |")
    if "declared_registration" in doc:
        counts = sum(data["forecasts"]["declared_hybrid"]["policy_branch"] == "declared"
                     for row in doc["rows"] for data in row["operations"].values())
        declared = doc["declared_registration"]
        lines += ["", f"The declared-control registration supplies a structural forecast in {counts} operation–condition "
                  "cells from the verified Fineract gateway, database and API contract. It uses the original hybrid in the "
                  "other cells. The deadline and committed business result are independently measured. "
                  f"Registration scope `{declared['scope']}`, timestamp check `{declared['precedes_observed_validation']}`, "
                  f"SHA-256 `{declared['sha256']}`."]
    lines += ["", "## HTTP transfer", "",
              "Random-outage curves use each distinct positive failure count once. The observed point is the mean across "
              "independent deployments at that count. Pearson correlation requires at least three identified count levels "
              "and variation in both series. Named withdrawal is evaluated separately.", "",
              "| System / footprint | Replicas | Profile | Workload forecast | Identified counts / planned | Full-curve Pearson |",
              "|---|---:|---|---|---:|---:|"]
    for curve in doc["http_curves"]:
        if curve["operation"] == "workload":
            lines.append(f"| {curve['system']} / {curve['footprint']} | {curve['replicas']} | {curve['profile']} "
                         f"| {curve['method']} | {curve['identified_points']}/{curve['registered_points']} | {fmt(curve['pearson_full_curve'])} |")
    measured = doc["cost"]["runner"]
    lines += ["", "## Effort and interpretation", "",
              f"Known runner minutes in this workflow: {fmt(measured['known_minutes'])}. Collection status: {measured['status']}. "
              f"The full economic verdict is **{doc['cost']['economic_verdict']}**. {doc['cost']['reason']}",
              "", "| Strategy | Complete runner minutes | Complete engineer minutes | Runner minutes to first forecast batch | Runner minutes for remaining batches |",
              "|---|---:|---:|---:|---:|"]
    for method, item in doc["cost"]["methods"].items():
        lines.append(f"| {method} | {cost_minutes(item['runner_minutes'])} | {cost_minutes(item['engineer_minutes'])} "
                     f"| {cost_minutes(item['first_forecast_batch']['runner_minutes'])} "
                     f"| {cost_minutes(item['remaining_forecast_batches']['runner_minutes'])} |")
    lines += ["", f"Shared validation required {cost_minutes(doc['cost']['shared_validation']['runner_minutes'])} runner minutes. "
              "One acquired batch can serve several operation and fault forecasts. Open upper bounds reflect unmeasured effort.",
              "", "The search oracle checks the presence of G1234. Remaining seat counts require a separate oracle. "
              "The write deadline applies to the client receipt. The audit checks the effect after the window. "
              "Release-test ordering has no measured outcome in this portfolio.", "",
              "The JSON contains prospective forecasts, job records, historical personnel intervals, registered denominators, "
              "per-operation HTTP curves and signed bias at each count. The CSV holds separate direct and validation campaign records. "
              "[Full results](report.json) · [Campaigns](campaigns.csv)", ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def write_campaigns(path, records):
    fields = [*KEY, "role", "seed", "status", "operation", "mask", "pair_sha256", "used_by_stopping_rule",
              "business_harm_lo", "business_harm_hi", "healthy_http_lo", "healthy_http_hi", "fault_http_lo", "fault_http_hi",
              "healthy_offered", "fault_offered", "healthy_attempted_known", "fault_attempted_known"]
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for record in records:
            for op in OPERATIONS[record["system"]]:
                row = {k: record[k] for k in fields if k in record}
                if "mask" in row:
                    row["mask"] = canonical(row["mask"])
                row["operation"] = op
                outcome = record.get("operations", {}).get(op, {}).get("business_harm_per_1000", {})
                row.update(business_harm_lo=outcome.get("lo"), business_harm_hi=outcome.get("hi"))
                for arm in ("healthy", "fault"):
                    data = record.get(arm, {}).get("operations", {}).get(op, {})
                    for end in ("lo", "hi"):
                        row[f"{arm}_http_{end}"] = data.get("http", {}).get(end)
                    for count in ("offered", "attempted_known"):
                        row[f"{arm}_{count}"] = data.get(count)
                writer.writerow(row)


def report(root, out, seal_path=None, ledger=LEDGER, environment=None, declared_path=None):
    root, out = Path(root), Path(out)
    matrix, matrix_sha = registration(root)
    cells = cell_index(root, {"forecast", "direct", "validation"})
    sealed_sha, sealed = find_seal(root, matrix_sha, seal_path)
    result = describe_report(matrix, matrix_sha, cells, sealed, sealed_sha, declared_registration(root, declared_path))
    systems = {row["system"] for row in matrix["planned"]}
    effort = human_effort(ledger, sorted(systems)) if ledger and Path(ledger).is_file() else None
    result["cost"] = assess(result, runner_costs(os.environ if environment is None else environment), effort, artifacts=root)
    out.mkdir(parents=True, exist_ok=True)
    save(out / "report.json", result)
    write_markdown(out / "report.md", result)
    write_campaigns(out / "campaigns.csv", result["campaigns"])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    freeze = commands.add_parser("seal")
    publish = commands.add_parser("report")
    for cmd in (freeze, publish):
        cmd.add_argument("--input", required=True, type=Path)
        cmd.add_argument("--out", required=True, type=Path)
    freeze.add_argument("--through", type=int, default=0, help="Registered direct look already launched, including missing sidecars")
    publish.add_argument("--seal", type=Path, help="Final direct.json when staged seals are retained")
    publish.add_argument("--ledger", type=Path, default=LEDGER)
    publish.add_argument("--declared-registration", type=Path,
                         help="Independently frozen declared-registration.json and sibling SHA-256")
    args = parser.parse_args()
    if args.command == "seal":
        result = seal(args.input, args.out, through=args.through)
        print("continue=" + str(result["continue"]).lower())
    else:
        report(args.input, args.out, args.seal, args.ledger, declared_path=args.declared_registration)


if __name__ == "__main__":
    main()
