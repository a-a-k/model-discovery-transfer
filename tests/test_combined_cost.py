"""Synthetic complete and incomplete cases for the prospective cost comparison."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from study import combined_cost as cost
from study.live import save


GROUP = {"system": "fineract", "footprint": "full", "replicas": 2, "profile": "hour"}
IDENTITY = "fineract-full-hour-r2"


def row(condition, source):
    return {**GROUP, "condition": condition, "status": "qualified",
            "operations": {"read-account": {"forecasts": {"hybrid": {"source_method": source}}}}}


def accuracy(n, *, value=2, identical=True):
    return {"registered_operations_conditions": n, "point_forecasts": n, "observed_on_forecast_support": n,
            "paired_with_reference": n, "identical_points_to_reference": n if identical else 0,
            "mae_per_1000_simultaneous_95": {"lo": 0, "hi": value},
            "reference_minus_method_mae_simultaneous_95": {"lo": 0, "hi": 0}}


def person(*methods):
    return {"rows": [{"subject": "all", "method": method, "stage": "timed", "interval": [0, 0], "evidence": "synthetic log"}
                     for method in methods]}


def info(name, minutes, group, *, job_id=1, verdict="success"):
    return {"job": name, "minutes": minutes, "group": group, "status": "completed", "conclusion": verdict, "id": job_id}


def forecast_fixture(root):
    folder = root/("case-forecast-"+IDENTITY)
    save(folder/"cell.json", {**GROUP, "role": "forecast", "started_at": 100})
    save(folder/"acquisition-timing.json", {"qualification_started": 160, "qualification_ended": 280,
         "pbs_install_started": 280, "pbs_install_ended": 310, "native_capture_started": 310, "native_capture_ended": 340})
    return info("forecast / case-forecast-"+IDENTITY, 6, "shared_forecast_job")


class CostSmoke(unittest.TestCase):
    def test_identified_savings_and_pilot_gate(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            jobs = [forecast_fixture(root), info(f"direct / case-direct-{IDENTITY}-k1-s101", 8, "direct_and_stopping", job_id=2),
                    info(f"direct / case-direct-{IDENTITY}-k1-s101", 2, "direct_and_stopping", job_id=3, verdict="failure"),
                    info("seal wave / seal", 1, "direct_and_stopping", job_id=4),
                    info(f"validation / case-validation-{IDENTITY}-k1-s1", 90, "shared_validation", job_id=5)]
            doc = {"matrix": {"mode": "confirm", "resolution_per_1000": 10, "direct_seeds": [101]},
                   "rows": [row("k1", "route_replay")], "portfolio_versus_pbs": {m: accuracy(1) for m in ("pbs", "direct")},
                   "direct_seal": {"cells": [{**GROUP, "condition": "k1", "seeds": [101]}]}}
            effort = person("common", "pbs", "direct")
            result = cost.assess(doc, {"jobs": jobs}, effort, artifacts=root, history=[])
            self.assertEqual(result["economic_verdict"], "supported_on_registered_portfolio")
            self.assertEqual(result["methods"]["pbs"]["runner_minutes"], {"lo": 4, "hi": 6})
            self.assertEqual(result["methods"]["direct"]["runner_minutes"], {"lo": 14, "hi": 17})
            self.assertEqual(result["shared_validation"]["runner_minutes"], {"lo": 90, "hi": 90})
            doc["matrix"]["mode"] = "pilot"
            self.assertEqual(cost.assess(doc, {"jobs": jobs}, effort, artifacts=root, history=[])["economic_verdict"], "undetermined")

    def test_hybrid_pays_for_abstained_direct_and_gathers_shared_data_once(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            jobs = [forecast_fixture(root), info(f"direct / case-direct-{IDENTITY}-k1-s101", 15, "direct_and_stopping", job_id=2),
                    info(f"direct / case-direct-{IDENTITY}-k2-s101", 8, "direct_and_stopping", job_id=3, verdict="failure"),
                    info("seal wave / seal", 1, "direct_and_stopping", job_id=4)]
            doc = {"matrix": {"mode": "confirm", "direct_seeds": [101]},
                   "rows": [row("k1", "route_replay"), row("k2", "zero")],
                   "portfolio_versus_pbs": {m: accuracy(2) for m in ("pbs", "hybrid")},
                   "direct_seal": {"cells": [{**GROUP, "condition": condition, "seeds": [101]} for condition in ("k1", "k2")]}}
            result = cost.assess(doc, {"jobs": jobs}, person("common", "pbs", "routing", "graph_exact", "direct"), artifacts=root, history=[])
        hybrid = result["methods"]["hybrid"]
        self.assertEqual(len(hybrid["acquisition_batches"]), 2)
        self.assertEqual([job["id"] for unit in hybrid["acquisition_batches"] for job in unit["jobs"]], [1, 3])
        self.assertEqual(hybrid["runner_minutes"], {"lo": 12, "hi": 15})
        self.assertEqual(hybrid["direct_stopping_runner_minutes"]["hi"], 1)

    def test_equal_external_accuracy_and_cheaper_zero_rule_out_advantage(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            jobs = [forecast_fixture(root)]
            doc = {"matrix": {"mode": "confirm"}, "rows": [row("k1", "zero")],
                   "portfolio_versus_pbs": {m: accuracy(1) for m in ("pbs", "zero")}}
            effort = person("common", "pbs")
            result = cost.assess(doc, {"jobs": jobs}, effort, artifacts=root, history=[])
            self.assertEqual(result["economic_verdict"], "no_pbs_advantage")
            self.assertEqual(result["methods"]["zero"]["runner_minutes"], {"lo": 0, "hi": 0})
            self.assertEqual(result["methods"]["zero"]["optional_absolute_http_baseline"]["runner_minutes"], {"lo": 3, "hi": 6})
            unknown = [{"subject": "all", "method": "common", "phase": "unrecorded", "lo": 0, "hi": None}]
            result = cost.assess(doc, {"jobs": jobs}, effort, artifacts=root, history=unknown)
        self.assertEqual(result["economic_verdict"], "undetermined")
        self.assertEqual(result["comparisons"]["zero"]["reason"], "unbounded_comparable_preparation_or_execution_cost")

    def test_latency_budget_and_accuracy_can_win_without_cost_saving(self):
        cost_by_method = {method: {"runner_minutes": cost.band(10, 10), "engineer_minutes": cost.band(1, 1)}
                          for method in ("pbs", "direct")}
        acc = {"pbs": accuracy(1), "direct": accuracy(1, value=32, identical=False)}
        acc["direct"]["reference_minus_method_mae_simultaneous_95"] = {"lo": -28, "hi": -14}
        outcome = cost.compare(cost_by_method, acc, 10, {}, "confirm")["direct"]
        self.assertEqual(outcome["reason"], "meaningfully_better_at_comparable_complete_effort")
