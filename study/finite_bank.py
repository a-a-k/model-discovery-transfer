"""Prospective four-mask Fineract follow-up using two independent five-runner cohorts."""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
from statistics import mean
import tarfile
import time

from .combined_campaign import schedule
from .combined_report import bound, cost_minutes, digest, fmt, runner_costs
from .combined_score import harm, interval
from .declared_fineract import COMPOSE, ROUTING, forecast as declared_forecast
from .finite_masks import register as register_masks
from .live import OPERATIONS, require_actions, save
from .stats import metric_bounds


SYSTEM = "fineract"
OPS = OPERATIONS[SYSTEM]
SLOTS = {"api1": "fineract", "api2": "fineract", "db": "db", "gateway": "gateway"}
SOURCE_RUN = "46161294624"
SOURCE_SHA = "9ae6dd2f15d547341106d22200d8a893fdb0cf96"
TAG = f"combined-{SOURCE_RUN}-1"
SOURCE = f"https://github.com/a-a-k/model-discovery-transfer/releases/download/{TAG}/"
ARCHIVE = "case-receipts.tar.gz"
DECLARED = "declared-registration.json"
OLD_COST = "closed-cost-46163669323-1.json"
HASHES = {ARCHIVE: "d483c2974e774a3d69c8b75c3fa846201172a522a8698d7471bf82abf6ab19dd",
          DECLARED: "d501df6d0c13b55f7a5f4bf22d4ddca7cd64d182fde280d24732d9990af12dc9",
          OLD_COST: "b0c064683ca323763a678a6438d342e75dd36e41b4417c5a0cc519556ce25920"}
FORECAST_SHA256 = "87d420a7a5206bbce35d56afa200c5ccc3aaf50d1a373984da4bc7915cb43ddf"
UNKNOWN_RATE = interval(0, 1)


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def freeze(path, doc):
    save(path, doc)
    path.with_suffix(".sha256").write_text(digest(path) + "  " + path.name + "\n", encoding="ascii")


def frozen(path):
    checksum = path.with_suffix(".sha256").read_text(encoding="ascii").split()
    if checksum != [digest(path), path.name]:
        raise ValueError(f"Invalid frozen artifact {path.name}")
    return read(path)


def validate_inventory(inv):
    slots = inv.get("slots", [])
    if ((inv.get("system"), inv.get("replicas")) != (SYSTEM, 2) or len(slots) != len(SLOTS)
            or {item["id"]: item["service"] for item in slots} != SLOTS
            or len({item.get("uid") for item in slots if item.get("uid")}) != len(SLOTS)):
        raise ValueError("Physical inventory differs from the registered two-API Fineract deployment")


def make_cells():
    frame = {"slots": [{"id": key} for key in SLOTS]}
    budgets = {role: {1: {"masks": 4, "repeats": 1}} for role in ("direct", "validation")}
    seeds = {"direct": [7101, 7102, 7103, 7104], "validation": [7201, 7202, 7203, 7204]}
    order = register_masks(frame, budgets, seeds, draw_seed=20261128, namespace="fineract-k1-independent-v1")
    cells = []
    for role, healthy_seed in (("direct", 7100), ("validation", 7200)):
        rows = [(healthy_seed, "healthy", 0), *[(r["seed"], r["chosen"][0], r["mask_order"])
                for r in order["roles"][role]["k1"]["rows"]]]
        for seed, state, rank in rows:
            cells.append({"id": f"{role}-{state}", "role": role, "state": state, "seed": seed, "mask_order": rank})
    return cells


def old_inputs(folder):
    for name, expected in HASHES.items():
        if digest(folder / name) != expected:
            raise ValueError(f"Original public evidence digest mismatch for {name}")
    prefix = "case-forecast-fineract-full-hour-r2/"
    with tarfile.open(folder / ARCHIVE, "r:gz") as archive:
        files = {m.name.removeprefix("./"): m for m in archive if m.isfile()}
        def source(name):
            return archive.extractfile(files[prefix + name]).read()
        forecast_bytes = source("forecast.json")
        if hashlib.sha256(forecast_bytes).hexdigest() != FORECAST_SHA256:
            raise ValueError("The pinned healthy model forecast digest differs")
        model = json.loads(forecast_bytes)
        cell, qualification = json.loads(source("cell.json")), json.loads(source("qualification.json"))
        inventory = json.loads(source("inventory.json"))
        validate_inventory(inventory)
        if (cell["source_sha"], str(cell["source_run"]), cell["role"], qualification["status"]) != (
                SOURCE_SHA, SOURCE_RUN, "forecast", "pass"):
            raise ValueError("The original healthy cohort, SHA or qualification differs")
        if model.get("batch") != schedule(SYSTEM, "hour", "full"):
            raise ValueError("The original healthy model and new workload do not use the same registered schedule")
    declared, costs = read(folder / DECLARED), read(folder / OLD_COST)
    if (declared["source_sha"] != SOURCE_SHA or str(declared["source_run"]) != SOURCE_RUN
            or costs["source_tag"] != TAG or costs["original_evidence_digest"] != "sha256:" + HASHES[ARCHIVE]):
        raise ValueError("Declared control or existing cost record belongs to a different source")
    check = declared_forecast(SYSTEM, 2, "k1", composition=COMPOSE, routing=ROUTING, inventory=inventory)
    if check is None or check != declared["predictions"]["2"]["k1"]:
        raise ValueError("Current configuration does not satisfy the independently frozen structural declaration")
    recorded = {}
    for op in OPS:
        recorded[op] = {}
        for method in ("pbs", "historical", "graph_exact", "route_replay"):
            predictions = model["operations"][op][method]
            fault, healthy = predictions["k1"], predictions["healthy"]
            recorded[op][method] = {"harm": fault["harm_per_1000"], "fault_http": fault["availability"],
                                     "healthy_http": healthy["availability"]}
        formula = declared["predictions"]["2"]
        recorded[op]["declared_fineract"] = {"harm": formula["k1"]["harm_per_1000"],
            "fault_http": formula["k1"]["availability"], "healthy_http": formula["healthy"]["availability"]}
        q = model.get("healthy_http_baseline", {}).get(op, {}).get("point")
        recorded[op]["zero"] = {"harm": 0, "healthy_http": q, "fault_http": q}
    ledger = costs["economic_assessment"]
    return recorded, {name: {"url": SOURCE + name, "sha256": sha} for name, sha in HASHES.items()}, {
        "original_verdict": ledger["economic_verdict"], "methods": {m: {k: v[k] for k in ("runner_minutes", "engineer_minutes")}
            for m, v in ledger["methods"].items()}, "scope": "Prior complete multi-condition portfolio, including unknown preparation. "
                                  "The source ledger retains shared validation and method-specific evidence."}


def register(inputs, out):
    require_actions()
    if os.environ["GITHUB_RUN_ATTEMPT"] != "1":
        raise ValueError("A follow-up run may purchase each of its ten registered deployments only once")
    predictions, sources, prior = old_inputs(inputs)
    plan = {"schema_version": 1, "registered_at": time.time(), "run": os.environ["GITHUB_RUN_ID"],
            "workflow_sha": os.environ["GITHUB_SHA"], "source_sha": SOURCE_SHA, "source_run": SOURCE_RUN,
            "original_forecast_sha256": FORECAST_SHA256, "sources": sources, "prior_portfolio_cost": prior,
            "batch": schedule(SYSTEM, "hour", "full"), "slots": SLOTS, "cells": make_cells(),
            "structural_forecasts": predictions, "tolerance_per_1000": 10,
            "direct_rule": "First mask, full census, and preregistered stability comparator. Stop after two masks only if "
                           "both operations' two identified business success fractions differ by at most 0.020; otherwise use four. "
                           "Stability is a budget heuristic validated on independent deployments.",
            "estimand": "Each physical single-slot outage has weight 1/4. Healthy business success minus mean fault business "
                        "success per 1,000 offered. Each cohort has exactly one common healthy observation and four fresh fault deployments.",
            "uncertainty": "A census removes mask-selection sampling error. One deployment per arm cannot estimate within-mask or healthy deployment variance."}
    freeze(out / "registration.json", plan)
    env_file = os.getenv("GITHUB_OUTPUT")
    if env_file:
        with open(env_file, "a", encoding="utf-8") as stream:
            for role in ("direct", "validation"):
                include = [c for c in plan["cells"] if c["role"] == role]
                stream.write(role + "=" + json.dumps({"include": include}, separators=(",", ":")) + "\n")


def planned_cell(plan, cell_id):
    cells = [c for c in plan["cells"] if c["id"] == cell_id]
    if len(cells) != 1 or cells[0] not in make_cells():
        raise ValueError("Arm absent from the registered single-outage census")
    return cells[0]


def read_observations(inputs, plan, role, plan_hash, direct_hash=None, after=None):
    cells = [c for c in plan["cells"] if c["role"] == role]
    rows, fingerprints = [], set()
    for cell in cells:
        path = inputs / ("arm-" + cell["id"]) / "result.json"
        datum = {"cell": cell, "status": "missing", "score": None}
        if path.is_file():
            result = read(path)
            if (result.get("cell") != cell or result.get("registration_sha256") != plan_hash
                    or str(result.get("run")) != plan["run"] or result.get("workflow_sha") != plan["workflow_sha"]):
                raise ValueError("An arm receipt is inconsistent with its registered campaign")
            if result.get("started_at", 0) < (after or plan["registered_at"]) or (
                    role == "validation" and result.get("direct_sha256") != direct_hash):
                raise ValueError("Arm started with an unverified prospective freeze")
            score, fingerprint = result.get("score"), result.get("deployment_fingerprint")
            if fingerprint:
                if fingerprint in fingerprints:
                    raise ValueError("A deployment supplied multiple supposedly independent arms")
                fingerprints.add(fingerprint)
            if score and (not fingerprint or score["system"] != SYSTEM or score["seed"] != cell["seed"]
                          or score["role"] != "finite-bank-" + cell["id"] or score["block"] != "measurement"
                          or score["client_timeout_seconds"] != 2 or score["offered"] != plan["batch"]["offered"]
                          or score["seconds"] != plan["batch"]["seconds"]
                          or score["rate"] != plan["batch"]["offered"]/plan["batch"]["seconds"]):
                raise ValueError("Scored observation differs from the registered workload or deployment")
            if score and (result.get("mask") != ([] if cell["state"] == "healthy" else [cell["state"]])
                          or [score["operations"][op]["offered"] for op in OPS] !=
                          [plan["batch"]["offered"]-plan["batch"]["writes"], plan["batch"]["writes"]]):
                raise ValueError("Scored mask or offered operation mix differs from registration")
            datum = {**result, "result_sha256": digest(path)}
        rows.append(datum)
    return rows


def rates(record, op, metric):
    score = record.get("score")
    if not score:
        return None
    value = score["workload_http"] if op == "workload" else score["operations"][op][metric]
    return bound(value, (0, 1))


def mean_bounds(values):
    if not values:
        return interval(None, None)
    values = [v or UNKNOWN_RATE for v in values]
    return interval(mean(v["lo"] for v in values), mean(v["hi"] for v in values))


def condition_estimates(healthy, fault):
    result = {}
    for op in (*OPS, "workload"):
        metrics = ("http",) if op == "workload" else ("business", "http")
        result[op] = {}
        for metric in metrics:
            h = rates(healthy, op, metric) or UNKNOWN_RATE
            measured = [rates(r, op, metric) for r in fault]
            f = mean_bounds(measured)
            # When all four masks have run, these bounds concern the actual measured cohort.
            coverage = mean_bounds([*measured, *[None] * (len(SLOTS) - len(fault))])
            result[op][metric] = {"healthy": h, "fault": f, "harm_per_1000": harm(h, f),
                                  "finite_population_harm_bounds": harm(h, coverage), "observed_masks": sum(v is not None for v in measured)}
    return result


def prospective_direct(records, structural):
    healthy = next(r for r in records if r["cell"]["state"] == "healthy")
    fault = sorted((r for r in records if r["cell"]["state"] != "healthy"), key=lambda r: r["cell"]["mask_order"])
    stable = True
    for op in OPS:
        first = [rates(r, op, "business") for r in fault[:2]]
        stable &= all(x and x["point"] is not None for x in first) and abs(first[0]["point"] - first[1]["point"]) <= .020
    estimates, purchases = {}, {}
    for method, n in (("direct_one_mask", 1), ("direct_stopped", 2 if stable else 4), ("direct_census", 4)):
        data = condition_estimates(healthy, fault[:n])
        estimates[method] = {}
        for op, outcomes in data.items():
            estimates[method][op] = {"fault_http": outcomes["http"]["fault"]["point"], "healthy_http": outcomes["http"]["healthy"]["point"]}
            if op in OPS:
                delta = outcomes["business"]["harm_per_1000"]
                estimates[method][op].update(harm=delta["point"], harm_bounds=delta,
                    all_mask_harm_bounds=outcomes["business"]["finite_population_harm_bounds"])
        purchases[method] = [r["cell"]["id"] for r in [healthy, *fault[:n]]]
    estimates["healthy_scaled_declaration"] = {}
    for op in (*OPS, "workload"):
        a = structural[OPS[0] if op == "workload" else op]["declared_fineract"]["fault_http"]
        h = (rates(healthy, op, "http") or UNKNOWN_RATE)["point"]
        pred = {"healthy_http": h, "fault_http": h*a if h is not None else None}
        if op in OPS:
            b = (rates(healthy, op, "business") or UNKNOWN_RATE)["point"]
            pred["harm"] = 1000*b*(1-a) if b is not None else None
        estimates["healthy_scaled_declaration"][op] = pred
    purchases["healthy_scaled_declaration"] = [healthy["cell"]["id"]]
    return estimates, purchases


def seal_direct(inputs, registration, out):
    plan = frozen(registration)
    records = read_observations(inputs, plan, "direct", digest(registration))
    forecasts, purchases = prospective_direct(records, plan["structural_forecasts"])
    when = time.time()
    if any(record.get("finished_at", 0) > when for record in records):
        raise ValueError("Direct evidence postdates the seal")
    freeze(out / "direct.json", {"run": plan["run"], "registration_sha256": digest(registration), "frozen_at": when,
           "forecasts": forecasts, "purchased_arm_ids": purchases, "evidence": [{k: r[k] for k in
            ("cell", "status", "deployment_fingerprint", "result_sha256") if k in r} for r in records]})


def job_minutes(runner, arm_ids):
    matched = {arm: [] for arm in arm_ids}
    for job in runner.get("jobs", []):
        name = job["job"].rsplit("/", 1)[-1].strip()
        for arm in arm_ids:
            if name == "finite-bank-" + arm and job["conclusion"] != "skipped":
                matched[arm].append(job)
    paid = [j for bucket in matched.values() for j in bucket]
    lower = sum(j["minutes"] for j in paid if j["minutes"] is not None)
    known = all(matched.values()) and all(j["minutes"] is not None for j in paid)
    return {"lo": lower, "hi": lower if known else None, "arms": arm_ids,
            "jobs": [j["id"] for j in paid]}


def study_cost(plan, purchases, environment):
    runner = runner_costs(environment)
    validation = [c["id"] for c in plan["cells"] if c["role"] == "validation"]
    direct = [c["id"] for c in plan["cells"] if c["role"] == "direct"]
    controls = {method: job_minutes(runner, ids) for method, ids in purchases.items()}
    def overhead(label):
        paid = [j for j in runner.get("jobs", []) if j["job"].strip() == label and j["conclusion"] != "skipped"]
        return sum(j["minutes"] for j in paid) if paid and all(j["minutes"] is not None for j in paid) else None
    registration, stopping = overhead("register"), overhead("seal")
    incremental = {}
    for method in (*plan["structural_forecasts"][OPS[0]], *purchases):
        measurement = controls.get(method, {"lo": 0, "hi": 0})
        joint = [registration] + ([stopping] if method in purchases else [])
        upper = measurement["hi"] + sum(joint) if measurement["hi"] is not None and all(x is not None for x in joint) else None
        incremental[method] = {"runner_minutes": {"lo": measurement["lo"], "hi": upper},
                               "engineer_minutes": {"lo": 0, "hi": None},
                               "purchased_measurements": len(purchases.get(method, []))}
    return {"source_portfolio": plan["prior_portfolio_cost"], "runner": runner,
            "shared_validation_measurement_minutes": job_minutes(runner, validation),
            "actual_direct_measurement_minutes": job_minutes(runner, direct),
            "counterfactual_purchased_measurement_minutes": controls,
            "additional_forecast_effort": incremental,
            "shared_registration_minutes": registration, "direct_sealing_and_stop_minutes": stopping,
            "reused_forecast_new_measurement_minutes": 0, "additional_engineer_minutes": {"lo": 0, "hi": None},
            "scope": "The current ten scientific jobs are charged once. A prefix strategy pays for its common healthy "
                     "runner and the named fault runners it would have used. Incremental forecast upper bounds include "
                     "the entire shared registration job and the entire direct sealing job for methods using new measurements. "
                     "Unisolated preparation stages receive zero lower credit. Human costs have open upper bounds. "
                     "Historical full-portfolio charges are listed separately from marginal reuse."}


def forecast_table(plan, direct):
    models = {}
    for op in OPS:
        for method, record in plan["structural_forecasts"][op].items():
            models.setdefault(method, {})[op] = dict(record)
    for table in models.values():
        result = {}
        for metric in ("healthy_http", "fault_http"):
            a, b = (table[op][metric] for op in OPS)
            result[metric] = (4*a+b)/5 if a is not None and b is not None else None
        table["workload"] = result
    return {**models, **direct["forecasts"]}


def contrasts(predicted, validation):
    output = {}
    for method, table in predicted.items():
        errors = {}
        operations = {}
        for op, forecast in table.items():
            data = validation[op]
            operations[op] = {"forecast": forecast}
            for side in ("healthy", "fault"):
                truth = data["http"][side]
                p = forecast[side+"_http"]
                operations[op][side+"_http_bias"] = interval(p-truth["hi"], p-truth["lo"]) if p is not None else interval(None, None)
            if op in OPS:
                truth = data["business"]["harm_per_1000"]
                errors[op] = metric_bounds(forecast["harm"], truth["lo"], truth["hi"])
                operations[op]["business_absolute_error"] = interval(*errors[op]) if errors[op] else interval(None, None)
        id_error = interval(mean(e[0] for e in errors.values()), mean(e[1] for e in errors.values())) if all(errors.values()) else interval(None, None)
        output[method] = {"operations": operations, "equal_operation_mae_per_1000": id_error,
                          "numeric_business_forecasts": sum(e is not None for e in errors.values())}
    return output


def summarize(plan, direct, records):
    healthy = next(r for r in records if r["cell"]["state"] == "healthy")
    faults = [r for r in records if r["cell"]["state"] != "healthy"]
    measured = condition_estimates(healthy, faults)
    for op in OPS:
        observed = measured[op]["business"]["harm_per_1000"]
        # One independent healthy mean (weight 1) and four fault means (weight 1/4).
        # Two contrasts in the family. The common baseline is counted once.
        radius = 1000 * math.sqrt((1 + 4*(1/4)**2) * math.log(2*len(OPS)/.05)/2)
        measured[op]["business"]["simultaneous_deployment_95"] = interval(
            max(-1000, observed["lo"]-radius), min(1000, observed["hi"]+radius))
    return {"equal_mask_observations": measured, "by_mask": {
        r["cell"]["state"]: condition_estimates(healthy, [r]) for r in faults},
        "methods": contrasts(forecast_table(plan, direct), measured),
        "complete_fault_masks": sum(bool(r.get("score")) for r in faults),
        "healthy_observed": bool(healthy.get("score")), "within_mask_or_healthy_variance": None,
        "maximum_possible_pbs_vs_declaration_absolute_error_gap_per_1000": max(
            abs(rows["pbs"]["harm"] - rows["declared_fineract"]["harm"]) for rows in plan["structural_forecasts"].values()),
        "economic_verdict": "undetermined",
        "inference": "One deployment per mask and one common healthy deployment measure the registered finite cohort. "
                     "They cannot identify within-mask deployment variance or establish the 10 per 1,000 accuracy tolerance for future deployments."}


def write_report(path, doc):
    actual = doc["validation_summary"]
    rows = ["# Fineract single-instance outage census", "",
            "Two initially healthy API instances share a gateway and a database. Each fresh hosted runner was assigned "
            "one 36-second window of 4,000 balance reads and 1,000 deposits at 138.89 offered operations/s. The direct "
            "and validation cohorts each registered one healthy runner and one runner for each of four physical outages.",
            "", f"Independent validation recorded {actual['complete_fault_masks']}/4 fault masks. "
            f"Healthy baseline observed: {actual['healthy_observed']}.", "",
            "| Operation | Healthy success | Equal-mask fault success | Additional incorrect or late per 1,000 | Healthy HTTP | Equal-mask fault HTTP |",
            "|---|---:|---:|---:|---:|---:|"]
    for op in OPS:
        data = actual["equal_mask_observations"][op]
        b, h = data["business"], data["http"]
        rows.append(f"| {op} | {fmt(b['healthy'])} | {fmt(b['fault'])} | {fmt(b['harm_per_1000'])} | {fmt(h['healthy'])} | {fmt(h['fault'])} |")
    rows += ["", "| Failed instance | Additional incorrect reads / 1,000 | Additional incorrect deposits / 1,000 |", "|---|---:|---:|"]
    for slot, data in actual["by_mask"].items():
        values = [fmt(data[op]["business"]["harm_per_1000"]) for op in OPS]
        rows.append(f"| {slot} | {values[0]} | {values[1]} |")
    rows += ["", "| Frozen method | Read forecast / 1,000 | Deposit forecast / 1,000 | Equal-operation MAE / 1,000 |",
             "|---|---:|---:|---:|"]
    for method, data in actual["methods"].items():
        ops = data["operations"]
        rows.append(f"| {method} | {fmt(ops[OPS[0]]['forecast']['harm'])} | {fmt(ops[OPS[1]]['forecast']['harm'])} "
                    f"| {fmt(data['equal_operation_mae_per_1000'])} |")
    costs = doc["cost"]
    rows += ["", f"The largest possible absolute-error difference between the reused PBS and declared forecasts on these operations is "
             f"{fmt(actual['maximum_possible_pbs_vs_declaration_absolute_error_gap_per_1000'])} per 1,000, for any observed outcome.",
             "", "One healthy deployment is shared by the four validation contrasts. Enumerating the four masks removes "
             "variation from which mask was selected. Each mask was measured on one deployment. The complete economic "
             "verdict remains undetermined. The previous multi-condition study retains its own report.", "",
             f"Recorded direct measurement minutes: {cost_minutes(costs['actual_direct_measurement_minutes'])}. "
             f"Shared validation measurement minutes: {cost_minutes(costs['shared_validation_measurement_minutes'])}.",
             "", "| Strategy | New scientific measurements | Incremental runner minutes including allocated overhead |",
             "|---|---:|---:|"]
    for method, record in costs["additional_forecast_effort"].items():
        rows.append(f"| {method} | {record['purchased_measurements']} | {cost_minutes(record['runner_minutes'])} |")
    rows += ["", "The JSON provides the frozen inputs, individual arm evidence, direct stopping purchases, historical costs "
             "and the bounds from missing observations. A closed-runner cost ledger can be regenerated from the same receipts.",
             f"[Original pilot](https://github.com/a-a-k/model-discovery-transfer/releases/tag/{TAG}) · [Follow-up results](report.json)", ""]
    path.write_text("\n".join(rows), encoding="utf-8")


def report(inputs, registration, direct_path, out):
    plan, direct = frozen(registration), frozen(direct_path)
    p_hash, d_hash = digest(registration), digest(direct_path)
    if direct["run"] != plan["run"] or direct["registration_sha256"] != p_hash:
        raise ValueError("Frozen direct forecasts belong to a different registration")
    first = read_observations(inputs, plan, "direct", p_hash)
    second = read_observations(inputs, plan, "validation", p_hash, d_hash, direct["frozen_at"])
    for record, ref in zip(first, direct["evidence"], strict=True):
        if record["cell"] != ref["cell"] or record.get("result_sha256") != ref.get("result_sha256"):
            raise ValueError("Underlying direct receipt differs from the sealed evidence")
    fingerprints = [r["deployment_fingerprint"] for r in first + second if r.get("deployment_fingerprint")]
    if len(fingerprints) != len(set(fingerprints)):
        raise ValueError("The direct and validation roles reused a deployment")
    doc = {"registration_sha256": p_hash, "direct_sha256": d_hash, "registration": plan, "sealed_direct": direct,
           "validation_summary": summarize(plan, direct, second), "arm_receipts": first + second,
           "cost": study_cost(plan, direct["purchased_arm_ids"], os.environ)}
    save(out / "report.json", doc)
    write_report(out / "report.md", doc)
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    for name in ("register", "seal", "report"):
        command = subs.add_parser(name)
        command.add_argument("--input", type=Path, required=True)
        command.add_argument("--out", type=Path, required=True)
        if name != "register":
            command.add_argument("--registration", type=Path, required=True)
        if name == "report":
            command.add_argument("--direct", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "register":
        register(args.input, args.out)
    elif args.action == "seal":
        seal_direct(args.input, args.registration, args.out)
    else:
        report(args.input, args.registration, args.direct, args.out)


if __name__ == "__main__":
    main()
