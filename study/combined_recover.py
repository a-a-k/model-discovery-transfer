"""A separate sensitivity analysis of the archived Fineract k4/s1 measurement."""
import argparse
from copy import deepcopy
from fractions import Fraction
from pathlib import Path

from .combined_report import RATE, HARM, accuracy_table, attach_http_bias, case_key, curve_summary, digest, outcome_summary, read
from .combined_score import score_pair
from .live import require_actions, save


CASE = ("fineract", "full", 2, "hour", "k4")
SEED = 1
SOURCE_RUN = "46161294624"
SOURCE_ATTEMPT = "1"
SOURCE_SHA = "9ae6dd2f15d547341106d22200d8a893fdb0cf96"
ORIGINAL_RELEASE = f"https://github.com/a-a-k/model-discovery-transfer/releases/tag/combined-{SOURCE_RUN}-{SOURCE_ATTEMPT}"


def check(mask, inventory, batch, healthy, fault, healthy_audit):
    slots = {entry["id"]: entry["uid"] for entry in inventory["slots"]}
    expected = sorted(slots.values())
    if (inventory["system"], inventory["replicas"]) != ("fineract", 2) or set(slots) != {"api1", "api2", "db", "gateway"} or len(set(expected)) != 4:
        raise ValueError("The original inventory is not the registered four-slot deployment")
    if mask["condition"] != "k4" or mask["chosen"] != sorted(slots) or mask["arm_order"] != ["healthy", "fault"]:
        raise ValueError("The archived intervention does not match the registered k4 campaign")
    for label in ("before_traffic", "after_traffic"):
        proof = mask[label]
        if sorted(proof["absent"]) != expected or proof["alive"] or proof["unready_survivors"]:
            raise ValueError(f"The original {label} check did not confirm the exact physical mask")
    if not (mask["registered_at"] <= healthy["started_at"] < healthy["ended_at"] <= healthy_audit["final_completed"]
            <= mask["action_started_at"] <= mask["before_traffic"]["observed_at"] <= fault["started_at"]
            < fault["ended_at"] <= mask["after_traffic"]["observed_at"]):
        raise ValueError("The archived timing does not place both windows inside their verified conditions")
    if not healthy_audit["final_started"] >= healthy["ended_at"]+20:
        raise ValueError("The healthy SQL audit did not reach the registered reconciliation horizon")
    for label, block in (("healthy", healthy), ("fault", fault)):
        rate = float(Fraction(**batch["rate"]))
        if (block["system"], block["seed"], block["block"], block["offered"], block["seconds"], block["deadline"], block["rate"]) != (
                "fineract", SEED, label, batch["offered"], batch["seconds"], batch["deadline_seconds"], rate):
            raise ValueError("Archived workload differs from the registered payout block")
        if (block["generator_exit"] or not block["instrumentation"]["record_starts"]
                or not 0 <= block["completed"] <= block["started"] <= block["offered"]):
            raise ValueError("The original generator window is incomplete or uninstrumented")


def recovered_pair(raw, receipt_dir, forecast_dir, seal_dir, original):
    receipt = read(raw/"cell.json")
    for name in ("cell.json", "inventory.json", "mask.json"):
        if digest(raw/name) != digest(receipt_dir/name):
            raise ValueError(f"Raw and small original artifact differ for {name}")
    if (case_key(receipt), receipt["seed"], receipt["source_run"], receipt["source_attempt"], receipt["source_sha"], receipt["role"]) != (
            CASE, SEED, SOURCE_RUN, SOURCE_ATTEMPT, SOURCE_SHA, "validation"):
        raise ValueError("Wrong source campaign")
    if (receipt["status"], receipt["error_type"], receipt["error"]) != (
            "unresolved", "RuntimeError", "Routing layer did not report 2 ready replicas; last observation 1"):
        raise ValueError("The original error is not the registered post-measurement recovery failure")
    if (raw/"pair.json").exists() or (receipt_dir/"pair.json").exists():
        raise ValueError("The incident already has an original scored pair")
    row, = [row for row in original["rows"] if case_key(row) == CASE]
    if (row["forecast_source"]["sha256"] != receipt["forecast_sha256"]
            or original["provenance"]["sealed_direct_sha256"] != receipt["direct_sha256"]
            or digest(forecast_dir/"forecast.json") != receipt["forecast_sha256"]
            or digest(seal_dir/"direct.json") != receipt["direct_sha256"]
            or not original["provenance"]["completed_direct_seal_precedes_validation"]):
        raise ValueError("The prospective models or direct seal do not match the original report")
    forecast = read(forecast_dir/"forecast.json")
    if not forecast["produced_at"] < receipt["started_at"] or not read(seal_dir/"direct.json")["frozen_at"] < receipt["started_at"]:
        raise ValueError("The forecast or direct seal is later than the measured campaign")
    mask = read(raw/"mask.json")
    healthy, fault = raw/"blocks/healthy", raw/"blocks/fault"
    check(mask, read(raw/"inventory.json"), receipt["batch"], read(healthy/"block.json"), read(fault/"block.json"),
          read(healthy/"audit-timing.json"))
    batch = receipt["batch"]
    writes = {item["id"] for item in read(healthy/"offered.json") if item["op"] == "deposit"}
    audit = read(healthy/"audit.json")
    if len(writes) != batch["writes"] or set(audit) != writes or any(type(item.get("effect")) is not bool for item in audit.values()):
        raise ValueError("A complete independent healthy write audit is required")
    pair = score_pair(healthy, fault)
    for scored, folder in ((pair["healthy"], healthy), (pair["fault"], fault)):
        meta = read(folder/"block.json")
        http = scored["workload_http"]
        if (scored["attempted_known"] != meta["started"] or http["yes"]+http["no"] > meta["completed"]
                or meta["offered"]-meta["started"] < meta["generator_dropped"]):
            raise ValueError("Parsed evidence contradicts the original generator accounting")
    return receipt, mask, pair


def sensitivity(original, pair):
    rows = deepcopy(original["rows"])
    before = sum(row["observed_validation_campaigns"] for row in rows)
    planned = sum(row["planned_validation_campaigns"] for row in rows)
    if (before, planned) != (15, 16):
        raise ValueError("The original pilot must retain its registered 15/16 scored pairs")
    target, = [row for row in rows if case_key(row) == CASE]
    seeds = original["matrix"]["validation_seeds"]
    receipts = {item["seed"]: item for item in original["campaigns"]
                if item["role"] == "validation" and case_key(item) == CASE}
    if set(receipts) != set(seeds) or receipts[SEED]["status"] != "unresolved" or target["observed_validation_campaigns"] != 1:
        raise ValueError("The published row is not the expected single unresolved campaign")
    family = original["sampling"]["family_size"]
    for op, effects in target["operations"].items():
        effects["campaign_harm_per_1000"][seeds.index(SEED)] = pair["operations"][op]["business_harm_per_1000"]
        effects["business_harm_per_1000"] = outcome_summary(effects["campaign_harm_per_1000"], HARM, family)
    for op, effects in {**target["operations"], "workload": target["workload"]}.items():
        for arm in ("healthy", "fault"):
            observed = []
            for seed in seeds:
                datum = pair[arm] if seed == SEED else receipts[seed].get(arm, {})
                value = datum.get("workload_http") if op == "workload" else datum.get("operations", {}).get(op, {}).get("http")
                if value is None:
                    raise ValueError("The remaining original campaign has incomplete HTTP evidence")
                observed.append(value)
            effects[arm+"_http"] = outcome_summary(observed, RATE, family)
        attach_http_bias(effects)
    target["sensitivity_campaigns_with_numeric_or_interval_evidence"] = len(seeds)
    return {"original_scored_campaigns": before, "original_planned_campaigns": planned,
            "sensitivity_campaigns_with_numeric_or_interval_evidence": before+1,
            "recovered_condition": target,
            "portfolio_versus_pbs": accuracy_table(rows, "pbs"),
            "portfolio_versus_direct": accuracy_table(rows, "direct"),
            "http_curves": curve_summary(rows)}


def render(result):
    def fmt(record):
        return f"{record['point']:g}" if record["point"] is not None else f"[{record['lo']:g}, {record['hi']:g}]"

    pair = result["recovered_pair"]
    rows = ["# Fineract k4/s1 recovery sensitivity", "",
            "The original pilot scored 15 of 16 registered campaigns. Both windows of the remaining campaign were archived. "
            "The campaign still has its original unresolved status because routing recovered only one of two API replicas.", "",
            "| Operation | Healthy business success | Fault business success | Business harm / 1,000 |",
            "|---|---:|---:|---:|"]
    for op, contrast in pair["operations"].items():
        rows.append(f"| {op} | {fmt(pair['healthy']['operations'][op]['business'])} | "
                    f"{fmt(pair['fault']['operations'][op]['business'])} | {fmt(contrast['business_harm_per_1000'])} |")
    rows += ["", "The healthy write audit is complete. The fault window has no SQL audit. Transport failures are failed "
             "business operations at the registered deadline. Any otherwise successful timely credit acknowledgement "
             "without SQL proof remains unknown.", "",
             "The sensitivity analysis adds this archived pair to the original prospective forecasts. "
             "The original job status, cost, and registered report are retained. The pilot remains descriptive.", "",
             f"[Original pilot report and evidence]({ORIGINAL_RELEASE})", ""]
    return "\n".join(rows)


def main():
    require_actions()
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("raw", "receipt", "forecast", "seal", "original", "out"):
        parser.add_argument("--"+name, required=True, type=Path)
    args = parser.parse_args()
    original = read(args.original)
    receipt, mask, pair = recovered_pair(args.raw, args.receipt, args.forecast, args.seal, original)
    result = {"schema_version": 1, "scope": "descriptive_sensitivity_only", "original_release": ORIGINAL_RELEASE,
              "original_report_sha256": digest(args.original), "original_receipt": receipt, "original_mask_confirmation": mask,
              "fault_sql_audit_present": (args.raw/"blocks/fault/audit.json").is_file(), "recovered_pair": pair,
              "sensitivity": sensitivity(original, pair)}
    save(args.out/"recovery.json", result)
    (args.out/"README.md").write_text(render(result), encoding="utf-8")


if __name__ == "__main__":
    main()
