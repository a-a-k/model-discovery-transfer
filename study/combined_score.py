"""Score a healthy/fault pair from the combined experiment's raw block directories.

HTTP uses attempted requests; business success uses all offered logical operations.
An interval has lo, hi and point (null unless identified). Rates are fractions and
healthy-minus-fault contrasts are in operations per 1,000. The CLI writes one
paired observation, not an estimate over the population of random failure sets.
"""

import argparse
import json
import math
from pathlib import Path
from statistics import mean

from .live import OPERATIONS, read_client_events, save
from .stats import metric_bounds


def interval(lo, hi):
    return {"lo": lo, "hi": hi, "point": lo if lo is not None and lo == hi else None}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def http_outcome(finish):
    if finish is None:
        return None
    if finish.get("timed_out") is True or finish.get("transport_error") is True:
        return False
    status = finish.get("status")
    if type(status) is not int:
        return None
    if status == 0 or 500 <= status <= 599:
        return False
    return True if 100 <= status < 500 else None


def business_outcome(op, finish, proof, deadline_ms):
    effect = proof.get("effect") if op in ("deposit", "reserve") else None
    transport = http_outcome(finish)
    if effect is False or transport is False:
        return False
    if finish is None:
        return None
    if transport is True and not 200 <= finish["status"] < 300:
        return False
    ack = finish.get("ack")
    elapsed = finish.get("elapsed_ms")
    valid_time = type(elapsed) in (int, float) and math.isfinite(elapsed) and elapsed >= 0
    if ack is False or (valid_time and elapsed > deadline_ms):
        return False
    if ack is not True or not valid_time or transport is not True:
        return None
    if op == "deposit" and effect is True:
        receipt, stored = finish.get("receipt"), proof.get("receipt")
        if receipt in (None, "") or stored in (None, ""):
            return None
        return str(receipt) == str(stored)
    if op in ("deposit", "reserve"):
        return True if effect is True else None
    return True


def counts(yes, no, unknown, unconfirmed=0):
    known_n = yes + no + unknown
    upper_n = known_n + unconfirmed
    result = interval(yes / upper_n, (yes + unknown + unconfirmed) / upper_n) if upper_n else interval(None, None)
    return {"n": known_n if not unconfirmed else None, "n_min": known_n, "n_max": upper_n,
            "yes": yes, "no": no, "unknown": unknown, "unconfirmed_attempts": unconfirmed, **result}


def score_block(directory):
    directory = Path(directory)
    block = read_json(directory / "block.json")
    offered = read_json(directory / "offered.json")
    audit_path = directory / "audit.json"
    audit = read_json(audit_path) if audit_path.is_file() else {}
    system = block["system"]
    operations = OPERATIONS[system]
    deadline = block["deadline"]
    if type(deadline) not in (float, int) or not 0 < deadline <= 2:
        raise ValueError("A compatible client timeout greater than zero and at most 2 seconds is required")
    instrumentation = block.get("instrumentation", {})
    if instrumentation.get("deadline", deadline) != deadline:
        raise ValueError("Logged client timeout disagrees with generator configuration")
    rows = {r["id"]: r["op"] for r in offered}
    if (not rows or len(rows) != len(offered) or block["offered"] != len(rows)
            or any(op not in operations for op in rows.values())):
        raise ValueError("Invalid offered operation inventory")

    starts, finishes = {}, {}
    for event in read_client_events(directory / "client.jsonl"):
        key = event["id"]
        kind = event.get("event", "finish")
        if kind not in ("start", "finish") or key not in rows or event.get("op") != rows[key]:
            raise ValueError("Client event does not match the offered operation inventory")
        group = starts if kind == "start" else finishes
        if key in group:
            raise ValueError("Duplicate client event for a logical operation")
        group[key] = event
    attempted = starts.keys() | finishes.keys()
    missing = len(rows) - len(attempted)
    reported_drops = block.get("generator_dropped")
    if reported_drops is not None and (type(reported_drops) is not int or not 0 <= reported_drops <= missing):
        raise ValueError("Generator drop count contradicts client events")
    certified = block.get("all_missing_certified_dropped") is True
    if certified and (reported_drops != missing or block.get("started") != len(attempted)):
        raise ValueError("Drop certificate contradicts the offered inventory or client events")

    per_op = {}
    for op in operations:
        ids = [key for key, operation in rows.items() if operation == op]
        sent = [key for key in ids if key in attempted]
        unobserved = len(ids) - len(sent)
        http = [http_outcome(finishes.get(key)) for key in sent]
        business = [False if certified and key not in attempted else
                    business_outcome(op, finishes.get(key), audit.get(key, {}), deadline * 1000) for key in ids]
        per_op[op] = {"offered": len(ids), "attempted_known": len(sent),
                      "identified_drops": unobserved if certified else 0,
                      "submission_unknown": 0 if certified else unobserved,
                      "http": counts(http.count(True), http.count(False), http.count(None), 0 if certified else unobserved),
                      "business": counts(business.count(True), business.count(False), business.count(None))}
    pooled = [op["http"] for op in per_op.values()]
    http_total = counts(sum(p["yes"] for p in pooled), sum(p["no"] for p in pooled),
                        sum(p["unknown"] for p in pooled), missing - (reported_drops or 0))
    return {"system": system, "seed": block["seed"], "role": block["role"], "block": block["block"],
            "rate": block["rate"], "seconds": block["seconds"], "client_timeout_seconds": deadline,
            "offered": len(rows), "attempted_known": len(attempted), "generator_reported_drops": reported_drops,
            "operations": per_op, "workload_http": http_total}


def harm(healthy, fault):
    if healthy["lo"] is None or fault["lo"] is None:
        return interval(None, None)
    return interval(1000 * (healthy["lo"] - fault["hi"]), 1000 * (healthy["hi"] - fault["lo"]))


def score_pair(healthy_dir, fault_dir):
    healthy, fault = score_block(healthy_dir), score_block(fault_dir)
    for field in ("system", "seed", "role", "client_timeout_seconds", "rate"):
        if healthy[field] != fault[field]:
            raise ValueError(f"Incompatible healthy/fault {field}")
    if healthy["block"] == fault["block"] or Path(healthy_dir).resolve() == Path(fault_dir).resolve():
        raise ValueError("A healthy/fault pair requires distinct physical blocks")
    operations = {}
    for op in OPERATIONS[healthy["system"]]:
        a, b = healthy["operations"][op], fault["operations"][op]
        if a["offered"] * fault["offered"] != b["offered"] * healthy["offered"]:
            raise ValueError("Healthy and fault blocks have different planned operation mixes")
        operations[op] = {metric + "_harm_per_1000": harm(a[metric], b[metric]) for metric in ("http", "business")}
    return {"schema_version": 1, "healthy": healthy, "fault": fault, "operations": operations,
            "workload_http_harm_per_1000": harm(healthy["workload_http"], fault["workload_http"])}


def compare_forecasts(campaigns, forecasts, reference="pbs"):
    """Compare per-condition business-harm forecasts to mean independent campaign contrasts.

    campaigns maps each registered condition to its planned list of intervals or None
    for missing validation. forecasts maps method -> {condition: point or None}.
    Each condition has equal weight. Missing campaigns retain the full feasible
    range. Only full forecast coverage yields a portfolio MAE interval. Paired
    error differences are reference minus control, and reuse the same unknown truth.
    These identification bounds do not quantify sampling error between campaigns.
    """
    if not campaigns or reference not in forecasts:
        raise ValueError("A registered portfolio and reference forecasts are required")
    truth = {}
    for case, observations in campaigns.items():
        if not observations:
            raise ValueError("Every registered condition needs at least one planned campaign")
        bands = []
        observed = 0
        for value in observations:
            if value is None or value["lo"] is None or value["hi"] is None:
                bands.append((-1000, 1000))
                continue
            lo, hi = value["lo"], value["hi"]
            if not -1000 <= lo <= hi <= 1000:
                raise ValueError("Invalid business-harm interval")
            bands.append((lo, hi))
            observed += 1
        truth[case] = {**interval(mean(v[0] for v in bands), mean(v[1] for v in bands)),
                       "planned_campaigns": len(bands), "observed_campaigns": observed}

    results = {}
    for method, points in forecasts.items():
        if set(points) - set(campaigns) or any(p is not None and not -1000 <= p <= 1000 for p in points.values()):
            raise ValueError("Forecast is outside the registered portfolio or outcome range")
        errors = {}
        differences = {}
        for case, target in truth.items():
            prediction, ref = points.get(case), forecasts[reference].get(case)
            if prediction is None:
                continue
            errors[case] = metric_bounds(prediction, target["lo"], target["hi"])
            if ref is not None:
                gap = [abs(ref - x) - abs(prediction - x) for x in (target["lo"], target["hi"])]
                differences[case] = [min(gap), max(gap)]

        def portfolio(values):
            if len(values) != len(truth):
                return interval(None, None)
            return interval(mean(b[0] for b in values.values()), mean(b[1] for b in values.values()))

        results[method] = {"forecast_count": len(errors), "planned_count": len(truth), "case_errors": errors,
                           "mae_per_1000": portfolio(errors), "paired_case_count": len(differences),
                           "reference_minus_method_mae": portfolio(differences)}
    return {"case_business_harm_per_1000": truth, "reference": reference, "methods": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("healthy_dir", type=Path)
    parser.add_argument("fault_dir", type=Path)
    parser.add_argument("out_json", type=Path)
    args = parser.parse_args()
    save(args.out_json, score_pair(args.healthy_dir, args.fault_dir))


if __name__ == "__main__":
    main()
