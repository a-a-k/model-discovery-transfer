import hashlib
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import yaml

from study import finite_bank as fb
from study.combined_score import interval
from study.finite_bank_run import check_window
from study.live import save


def frame():
    return {"system": "fineract", "replicas": 2, "slots": [{"id": k, "service": v, "uid": k+"-uid"} for k, v in fb.SLOTS.items()]}


def plan():
    structural = {op: {"pbs": {"harm": 510, "healthy_http": 1, "fault_http": .49},
                       "graph_exact": {"harm": 500, "healthy_http": 1, "fault_http": .5},
                       "declared_fineract": {"harm": 500, "healthy_http": 1, "fault_http": .5}} for op in fb.OPS}
    return {"run": "7", "workflow_sha": "code", "registered_at": 1, "cells": fb.make_cells(),
            "batch": fb.schedule("fineract", "hour", "full"), "structural_forecasts": structural, "prior_portfolio_cost": {}}


def record(cell, value, *, h=None):
    q = interval(*value) if isinstance(value, tuple) else interval(value, value)
    http = q if h is None else interval(h, h)
    return {"cell": cell, "deployment_fingerprint": "fresh-"+cell["id"], "status": "measured",
            "mask": [] if cell["state"] == "healthy" else [cell["state"]],
            "score": {"system": "fineract", "seed": cell["seed"], "role": "finite-bank-"+cell["id"],
                      "block": "measurement", "offered": 5000, "seconds": 36, "client_timeout_seconds": 2,
                      "rate": 5000/36, "workload_http": http, "operations": {
                          op: {"business": q, "http": http, "offered": count} for op, count in zip(fb.OPS, [4000, 1000])}}}


class BankCensusTests(unittest.TestCase):
    def test_design_uses_ten_independent_runners_and_ready_frame(self):
        cells = fb.make_cells()
        self.assertEqual(cells, fb.make_cells())
        self.assertEqual(len({r["seed"] for r in cells}), 10)
        self.assertEqual(len({r["id"] for r in cells}), 10)
        for role in ("direct", "validation"):
            phase = [c for c in cells if c["role"] == role]
            self.assertEqual({c["state"] for c in phase}, {"healthy", *fb.SLOTS})
            self.assertEqual({c["mask_order"] for c in phase}, set(range(5)))
        cert = {"absent": ["api2-uid"], "alive": ["api1-uid", "gateway-uid", "db-uid"]}
        check_window(frame(), ["api2"], {**cert, "observed_at": 1}, {"started_at": 2, "ended_at": 3}, {**cert, "observed_at": 3})
        with self.assertRaisesRegex(ValueError, "physical mask"):
            check_window(frame(), ["db"], {**cert, "observed_at": 1}, {"started_at": 2, "ended_at": 3}, {**cert, "observed_at": 4})
        workflows = Path(__file__).resolve().parents[1] / ".github/workflows"
        flow = yaml.load((workflows / "finite-bank.yml").read_text(), Loader=yaml.BaseLoader)
        arm = yaml.load((workflows / "finite-bank-arm.yml").read_text(), Loader=yaml.BaseLoader)
        self.assertEqual(set(flow["jobs"]), {"register", "direct", "seal", "validation", "publish"})
        self.assertEqual(flow["jobs"]["validation"]["needs"], ["register", "seal"])
        self.assertIn("ubuntu", arm["jobs"]["measure"]["runs-on"])

    def test_stopping_uses_only_predeclared_prefix_and_counts_the_healthy_runner_once(self):
        p = plan()
        first = [record(c, 1 if c["mask_order"] < 3 else 0) for c in p["cells"] if c["role"] == "direct"]
        estimates, bought = fb.prospective_direct(first, p["structural_forecasts"])
        self.assertEqual(len(bought["direct_one_mask"]), 2)
        self.assertEqual(len(bought["direct_stopped"]), 3)
        self.assertEqual(len(bought["direct_census"]), 5)
        self.assertEqual(bought["healthy_scaled_declaration"], ["direct-healthy"])
        op = fb.OPS[0]
        self.assertEqual(estimates["direct_stopped"][op]["harm"], 0)
        self.assertEqual(estimates["direct_stopped"][op]["all_mask_harm_bounds"], interval(0, 500))
        self.assertEqual(estimates["direct_census"][op]["harm"], 500)
        self.assertEqual(estimates["healthy_scaled_declaration"][op]["harm"], 500)
        first[1]["score"] = None
        estimates, bought = fb.prospective_direct(first, p["structural_forecasts"])
        self.assertEqual(len(bought["direct_stopped"]), 5)
        self.assertIsNone(estimates["direct_census"][op]["harm"])
        self.assertEqual(estimates["direct_census"][op]["harm_bounds"], interval(500, 750))

    def test_common_healthy_uncertainty_and_incomplete_mask_are_propagated(self):
        cells = [c for c in plan()["cells"] if c["role"] == "validation"]
        healthy = record(cells[0], (.8, 1), h=1)
        faults = [record(c, 1 if c["state"].startswith("api") else 0) for c in cells[1:]]
        data = fb.condition_estimates(healthy, faults)[fb.OPS[0]]
        self.assertAlmostEqual(data["business"]["harm_per_1000"]["lo"], 300)
        self.assertEqual(data["business"]["harm_per_1000"]["hi"], 500)
        self.assertEqual(data["http"]["harm_per_1000"]["point"], 500)
        healthy["score"] = None
        data = fb.condition_estimates(healthy, faults)[fb.OPS[0]]["business"]
        self.assertEqual(data["harm_per_1000"], interval(-500, 500))
        # The four masks do not create four new healthy observations.
        self.assertEqual(data["healthy"], interval(0, 1))

    def test_registration_rejects_source_substitution(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inventory = frame()
            expected = fb.declared_forecast("fineract", 2, "k1", composition=fb.COMPOSE, routing=fb.ROUTING, inventory=inventory)
            healthy = dict(expected, availability=1, harm_per_1000=0)
            model = {"batch": fb.schedule("fineract", "hour", "full"), "operations": {op: {method: {"healthy": healthy, "k1": expected}
                     for method in ("pbs", "historical", "graph_exact", "route_replay")} for op in fb.OPS}}
            raw = json.dumps(model).encode()
            with tarfile.open(root / fb.ARCHIVE, "w:gz") as stream:
                for name, value in {"forecast.json": raw, "inventory.json": json.dumps(inventory).encode(),
                                    "cell.json": json.dumps({"source_sha": fb.SOURCE_SHA, "source_run": fb.SOURCE_RUN, "role": "forecast"}).encode(),
                                    "qualification.json": b'{"status":"pass"}'}.items():
                    item = tarfile.TarInfo("./case-forecast-fineract-full-hour-r2/"+name)
                    item.size = len(value)
                    stream.addfile(item, io.BytesIO(value))
            save(root / fb.DECLARED, {"source_sha": fb.SOURCE_SHA, "source_run": fb.SOURCE_RUN, "predictions": {"2": {"healthy": healthy, "k1": expected}}})
            save(root / fb.OLD_COST, {"source_tag": fb.TAG, "original_evidence_digest": "sha256:"+fb.digest(root / fb.ARCHIVE),
                 "economic_assessment": {"economic_verdict": "undetermined", "methods": {}}})
            hashes = {n: fb.digest(root/n) for n in fb.HASHES}
            with patch.object(fb, "HASHES", hashes), patch.object(fb, "FORECAST_SHA256", hashlib.sha256(raw).hexdigest()):
                self.assertEqual(fb.old_inputs(root)[0]["deposit"]["declared_fineract"]["harm"], 500)
                (root / fb.DECLARED).write_text("{}")
                with self.assertRaisesRegex(ValueError, "digest mismatch"):
                    fb.old_inputs(root)

    def test_seal_precedes_validation_and_hashes_tie_every_arm_to_the_same_forecasts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p = plan()
            registration = root / "frozen/registration.json"
            fb.freeze(registration, p)
            for c in p["cells"]:
                if c["role"] == "direct":
                    save(root / ("arm-"+c["id"])/"result.json", {**record(c, 1), "run": "7", "workflow_sha": "code",
                         "registration_sha256": fb.digest(registration), "started_at": 2, "finished_at": 3})
            direct = root / "sealed/direct.json"
            with patch("study.finite_bank.time.time", return_value=4):
                fb.seal_direct(root, registration, direct.parent)
            for c in p["cells"]:
                if c["role"] == "validation":
                    val = 1 if c["state"] in ("healthy", "api1", "api2") else 0
                    save(root / ("arm-"+c["id"])/"result.json", {**record(c, val), "run": "7", "workflow_sha": "code",
                         "registration_sha256": fb.digest(registration), "direct_sha256": fb.digest(direct), "started_at": 5, "finished_at": 6})
            with patch.object(fb, "runner_costs", return_value={"jobs": []}):
                result = fb.report(root, registration, direct, root / "output")
            self.assertEqual(result["validation_summary"]["methods"]["graph_exact"]["equal_operation_mae_per_1000"]["point"], 0)
            self.assertEqual(result["validation_summary"]["methods"]["direct_census"]["equal_operation_mae_per_1000"]["point"], 500)
            self.assertEqual(result["validation_summary"]["complete_fault_masks"], 4)
            self.assertIsNone(result["cost"]["actual_direct_measurement_minutes"]["hi"])
            self.assertIn("Independent validation recorded 4/4", (root / "output/report.md").read_text(encoding="utf-8"))
            case = root / "arm-validation-db/result.json"
            actual = fb.read(case)
            save(case, {**actual, "started_at": 3})
            with self.assertRaisesRegex(ValueError, "prospective freeze"):
                fb.report(root, registration, direct, root / "other")
            save(case, {**actual, "deployment_fingerprint": "fresh-direct-db"})
            with self.assertRaisesRegex(ValueError, "reused a deployment"):
                fb.report(root, registration, direct, root / "other")

    def test_job_costs_include_failed_arms_and_charge_only_registered_prefix_once(self):
        runner = {"jobs": [{"job": "direct (random) / finite-bank-direct-healthy", "conclusion": "success", "minutes": 3, "id": 1},
                           {"job": "direct (random) / finite-bank-direct-api1", "conclusion": "failure", "minutes": 2, "id": 2},
                           {"job": "direct (random) / finite-bank-direct-db", "conclusion": "success", "minutes": 9, "id": 3}]}
        cost = fb.job_minutes(runner, ["direct-healthy", "direct-api1"])
        self.assertEqual((cost["lo"], cost["hi"], cost["jobs"]), (5, 5, [1, 2]))
        self.assertIsNone(fb.job_minutes(runner, ["direct-healthy", "direct-gateway"])["hi"])


if __name__ == "__main__":
    unittest.main()
