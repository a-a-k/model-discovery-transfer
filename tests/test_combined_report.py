import csv
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from study.combined_report import REPOSITORY, digest, read, read_pair, registration, report, runner_costs, seal
from study.combined_score import interval
from study.declared_fineract import forecast as from_manifest
from study.live import OPERATIONS, save


OPS = OPERATIONS["fineract"]


class CombinedReportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "artifacts"
        self.out = Path(tmp.name) / "publication"
        self.row = {"system": "fineract", "footprint": "full", "replicas": 2, "profile": "hour"}
        history = patch("study.combined_cost.historical_run", return_value=({"lo": 0, "hi": None}, []))
        history.start()
        self.addCleanup(history.stop)

    def plan(self, conditions=("k1",), direct=(101,), validation=(1, 2), extra=()):
        rows = [{**self.row, "condition": c} for c in conditions] + list(extra)
        save(self.root / "plan/matrix.json", {"mode": "pilot", "planned": rows, "samples": len(validation),
                                               "direct_seeds": list(direct), "validation_seeds": list(validation)})

    def add_pair(self, role, seed, condition, harms, start=None, finish=10):
        folder = self.root / f"{role}-{seed}-{condition}"
        meta = {**self.row, "condition": condition, "role": role, "seed": seed, "status": "complete",
                "started_at": start if start is not None else 4 if role == "direct" else 30, "finished_at": finish}
        if role == "validation":
            meta["finished_at"] = meta["started_at"] + 2
        save(folder / "cell.json", meta)
        selected = ["api2"] if condition == "withdraw" else [f"slot-{seed}-{i}" for i in range(int(condition[1:]))]
        save(folder / "mask.json", {"condition": condition, "chosen": selected, "arm_order": ["healthy", "fault"]})
        pair = {"operations": {}}
        for op in OPS:
            lo, hi = harms if isinstance(harms, tuple) else (harms, harms)
            pair["operations"][op] = {"business_harm_per_1000": interval(lo, hi)}
        for arm in ("healthy", "fault"):
            val = interval(1, 1) if arm == "healthy" else interval(1 - hi / 1000, 1 - lo / 1000)
            pair[arm] = {"system": "fineract", "seed": seed, "role": f"combined-{role}-hour-2-{condition}",
                         "block": arm, "workload_http": val, "operations": {op: {"http": val} for op in OPS}}
        save(folder / "pair.json", pair)
        return folder

    def forecast(self, by_condition, finish=15):
        folder = self.root / "forecast"
        save(folder / "cell.json", {**self.row, "condition": "all", "role": "forecast", "seed": 1, "status": "complete",
                                    "started_at": 3, "finished_at": finish})
        conditions = {"healthy": {"k": 0}, **{c: {} for c in by_condition}}
        values = {"healthy": {"status": "forecast", "availability": 1, "harm_per_1000": 0}}
        for c, h in by_condition.items():
            values[c] = {"status": "forecast", "availability": 1 - h / 1000, "harm_per_1000": h}
        file = folder / "forecast.json"
        save(file, {**self.row, "conditions": conditions, "seed": 1, "produced_at": finish - 1,
                    "operations": {op: {"pbs": values, "graph_exact": values} for op in OPS}})
        (folder / "forecast.sha256").write_text(digest(file) + "  forecast.json\n")
        return file

    def report(self, explicit=None):
        return report(self.root, self.out, explicit, environment={})

    def declared(self, when=12, change=None):
        paths = {"composition": REPOSITORY / "deploy/fineract/compose.yaml", "routing": REPOSITORY / "deploy/fineract/haproxy.cfg"}
        def lf_hash(path):
            return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        doc = {"schema_version": 1, "registered_at": when, "source_sha": "a" * 40, "registration_commit": "b" * 40,
               "source_run": "7", "source_attempt": 1, "policy": "declared_fineract_then_hybrid", "fallback": "hybrid",
               "operations": ["deposit", "read-account"], "policy_sha256": lf_hash(REPOSITORY / "study/declared_fineract.py"),
               "configuration_sha256": {k: lf_hash(p) for k, p in paths.items()},
               "predictions": {"2": {"k1": from_manifest("fineract", 2, "k1", **paths)}}}
        if change:
            change(doc)
        file = self.root / "control/declared-registration.json"
        save(file, doc)
        file.with_suffix(".sha256").write_text(digest(file) + "  declared-registration.json\n")
        return file

    def test_blind_seal_reuses_one_forecast_and_averages_masks_before_error(self):
        self.plan()
        self.forecast({"k1": 500})
        self.add_pair("direct", 101, "k1", 100)
        self.add_pair("validation", 1, "k1", 0)
        self.add_pair("validation", 2, "k1", 1000)
        with patch("study.combined_report.read_pair", wraps=read_pair) as seen:
            frozen = seal(self.root, self.root / "direct", now=20, through=1)
        self.assertFalse(frozen["continue"])
        self.assertEqual([call.args[0][0]["role"] for call in seen.call_args_list], ["direct"])
        result = self.report()
        single = result["rows"][0]["operations"][OPS[0]]
        self.assertEqual(single["business_harm_per_1000"]["identification"]["point"], 500)
        self.assertEqual(single["forecasts"]["pbs"]["harm_per_1000"], 500)
        self.assertEqual(single["forecasts"]["direct"]["harm_per_1000"], 100)
        self.assertEqual(result["rows"][0]["distinct_observed_masks"], 2)
        table = result["portfolio_versus_direct"]
        self.assertEqual(table["pbs"]["mae_per_1000"]["point"], 0)
        self.assertEqual(table["direct"]["mae_per_1000"]["point"], 400)
        self.assertEqual(table["pbs"]["reference_minus_method_mae"]["point"], 400)
        self.assertEqual(single["forecasts"]["hybrid"]["source_method"], "graph_exact")
        self.assertEqual(result["portfolio_versus_pbs"]["graph_exact"]["reference_minus_method_mae_simultaneous_95"]["point"], 0)
        self.assertEqual(result["cost"]["economic_verdict"], "undetermined")
        self.assertEqual(result["sampling"]["pilot_status"], "descriptive_only_no_power_claim")
        self.assertTrue(result["provenance"]["completed_direct_seal_precedes_validation"])
        with (self.out / "campaigns.csv").open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 6)
        self.assertEqual({row["role"] for row in rows}, {"direct", "validation"})
        self.assertEqual(read(self.out / "report.json")["matrix"], result["matrix"])

    def test_unqualified_and_missing_campaigns_remain_in_all_denominators(self):
        missing = {**self.row, "footprint": "unqualified-full", "condition": "unknown_curve", "status": "unqualified"}
        self.plan(extra=[missing])
        self.add_pair("direct", 101, "k1", (100, 200))
        self.add_pair("validation", 1, "k1", 100)
        frozen = seal(self.root, self.root / "direct", now=20)
        self.assertIsNone(frozen["cells"][0]["operations"][OPS[0]]["harm_per_1000"])
        self.assertEqual(frozen["cells"][1]["decision"], "not_qualified")
        result = self.report()
        a, b = result["rows"]
        self.assertEqual(a["operations"][OPS[0]]["business_harm_per_1000"]["identification"], interval(-450, 550))
        self.assertEqual(b["observed_validation_campaigns"], 0)
        self.assertEqual(b["operations"][OPS[0]]["business_harm_per_1000"]["identification"], interval(-1000, 1000))
        self.assertEqual(result["portfolio_versus_direct"]["zero"]["point_forecasts"], 4)
        self.assertEqual(result["portfolio_versus_direct"]["zero"]["observed_on_forecast_support"], 2)
        self.assertEqual(result["portfolio_versus_direct"]["pbs"]["registered_operations_conditions"], 4)
        self.assertIsNone(result["portfolio_versus_direct"]["pbs"]["mae_per_1000"]["lo"])
        self.assertIn("no observation", (self.out / "report.md").read_text(encoding="utf-8"))

    def test_legal_stopping_looks_and_missing_last_job_do_not_create_a_point(self):
        direct = list(range(101, 110))
        self.plan(direct=direct)
        for seed in direct[:3]:
            self.add_pair("direct", seed, "k1", 100)
        decision = seal(self.root, self.root / "next", now=20)
        self.assertTrue(decision["continue"])
        self.assertEqual(decision["cells"][0]["next_seeds"], [104])
        unknown = seal(self.root, self.root / "all", now=20, through=9)
        self.assertFalse(unknown["continue"])
        self.assertIsNone(unknown["cells"][0]["operations"][OPS[0]]["harm_per_1000"])
        for seed in direct[3:]:
            self.add_pair("direct", seed, "k1", 100 if seed == 104 else 500)
        early = seal(self.root, self.root / "final", now=20, through=9)["cells"][0]
        self.assertFalse(early["continue"])
        self.assertEqual(early["seeds"], direct[:4])
        self.assertEqual(early["unneeded_but_launched"], direct[4:])

    def test_prior_freeze_hash_and_campaign_independence(self):
        self.plan()
        self.add_pair("direct", 101, "k1", 100)
        self.add_pair("validation", 1, "k1", 100, start=16)
        self.forecast({"k1": 200}, finish=17)
        file = self.root / "direct/direct.json"
        seal(self.root, file.parent, now=20)
        result = self.report()
        row = result["rows"][0]
        self.assertEqual(row["forecast_source"]["status"], "unverified_freeze_before_validation")
        self.assertIsNone(row["operations"][OPS[0]]["forecasts"]["direct"]["harm_per_1000"])
        self.assertEqual(row["operations"][OPS[0]]["forecasts"]["zero"]["harm_per_1000"], 0)
        self.assertEqual(row["observed_validation_campaigns"], 1)
        file.write_bytes(file.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.report()
        self.plan(direct=[1])
        with self.assertRaisesRegex(ValueError, "disjoint"):
            registration(self.root)

    def test_pearson_only_for_three_distinct_nonconstant_random_outages(self):
        values = {"k1": 100, "k2": 500, "k3": 900, "withdraw": 0}
        self.plan(conditions=values)
        self.forecast(values)
        for c, h in values.items():
            self.add_pair("direct", 101, c, h)
            for seed in (1, 2):
                self.add_pair("validation", seed, c, h)
        seal(self.root, self.root / "direct", now=20)
        curves = {(c["operation"], c["method"]): c for c in self.report()["http_curves"]}
        self.assertAlmostEqual(curves["workload", "pbs"]["pearson_full_curve"], 1)
        self.assertEqual([p["k"] for p in curves["workload", "pbs"]["points"]], [1, 2, 3])
        self.assertIsNone(curves["workload", "zero"]["pearson_full_curve"])
        self.assertTrue(all(p["model_minus_live"]["point"] == 0 for p in curves["workload", "pbs"]["points"]))

    def test_unverified_file_and_curve_with_two_levels(self):
        self.plan(conditions=["k1", "k2"])
        forecast = self.forecast({"k1": 100, "k2": 300})
        for c, value in (("k1", 100), ("k2", 300)):
            self.add_pair("direct", 101, c, value)
            for seed in (1, 2):
                self.add_pair("validation", seed, c, value)
        seal(self.root, self.root / "direct", now=20)
        self.assertTrue(all(c["pearson_full_curve"] is None for c in self.report()["http_curves"]))
        forecast.write_bytes(forecast.read_bytes() + b" ")
        self.assertEqual(self.report()["rows"][0]["forecast_source"]["status"], "unverified_forecast_checksum")

    def test_healthy_rate_survives_pbs_failure_and_unknown_inventory_stays_visible(self):
        self.plan(conditions=["fraction-10", "fraction-30"])
        folder = self.root / "forecast"
        save(folder / "cell.json", {**self.row, "condition": "healthy", "role": "forecast", "seed": 9001,
                                    "status": "unresolved", "started_at": 2, "finished_at": 10})
        save(folder / "healthy-http-baseline.json", {"produced_at": 4, "operations": {
            OPS[0]: interval(0.99, 0.99), OPS[1]: interval(0.95, 0.98)}})
        result = self.report()
        row = result["rows"][0]
        healthy = row["operations"][OPS[0]]["forecasts"]["zero"]
        self.assertEqual((healthy["healthy_http"], healthy["fault_http"], healthy["harm_per_1000"]), (.99, .99, 0))
        self.assertIsNone(row["operations"][OPS[1]]["forecasts"]["zero"]["fault_http"])
        self.assertEqual(row["operations"][OPS[1]]["forecasts"]["zero"]["healthy_http_interval"], interval(.95, .98))
        self.assertIsNone(row["workload"]["forecasts"]["zero"]["fault_http"])
        curve = next(c for c in result["http_curves"] if c["operation"] == OPS[0] and c["method"] == "zero")
        self.assertEqual((curve["registered_points"], curve["identified_points"]), (2, 0))
        self.assertTrue(all(p["k"] is None for p in curve["points"]))

    def test_hybrid_source_is_prospective_and_inconsistent_validation_receipts_are_visible(self):
        self.plan()
        self.add_pair("direct", 101, "k1", 200)
        validation = self.add_pair("validation", 1, "k1", 0)
        self.add_pair("validation", 2, "k1", 0)
        file = self.forecast({"k1": 500})
        doc = read(file)
        doc["operations"][OPS[0]]["route_replay"] = doc["operations"][OPS[0]]["pbs"]
        del doc["operations"][OPS[1]]["graph_exact"]
        save(file, doc)
        (file.parent / "forecast.sha256").write_text(digest(file) + "  forecast.json\n")
        seal(self.root, self.root / "direct", now=20)
        data = self.report()["rows"][0]["operations"]
        self.assertEqual(data[OPS[0]]["forecasts"]["hybrid"]["source_method"], "route_replay")
        self.assertEqual(data[OPS[1]]["forecasts"]["hybrid"]["source_method"], "direct")
        meta = read(validation / "cell.json")
        save(validation / "cell.json", {**meta, "direct_sha256": "wrong", "forecast_sha256": "wrong"})
        affected = self.report()["rows"][0]
        self.assertEqual(affected["observed_validation_campaigns"], 2)
        self.assertFalse(affected["direct_points_prospective"])
        self.assertEqual(affected["forecast_source"]["status"], "inconsistent_validation_forecast_checksum")
        self.assertEqual(affected["operations"][OPS[0]]["forecasts"]["hybrid"]["source_method"], "zero")

    def test_registered_manifest_control_is_scored_without_a_pbs_acquisition(self):
        self.plan()
        folder = self.root / "technical-forecast"
        save(folder / "cell.json", {**self.row, "condition": "healthy", "seed": 9001, "role": "forecast", "status": "unresolved",
                                    "started_at": 1, "finished_at": 10, "source_sha": "a" * 40, "source_run": "7", "source_attempt": "1"})
        slots = [{"id": key, "service": name} for key, name in
                 [("api1", "fineract"), ("api2", "fineract"), ("gateway", "gateway"), ("db", "db")]]
        save(folder / "inventory.json", {**self.row, "slots": slots})
        self.add_pair("validation", 1, "k1", 500)
        self.add_pair("validation", 2, "k1", 500)
        self.assertNotIn("declared_hybrid", self.report()["portfolio_versus_pbs"])
        self.declared()
        result = self.report()
        methods = result["rows"][0]["operations"][OPS[0]]["forecasts"]
        self.assertEqual(methods["declared_hybrid"]["source_method"], "declared_fineract")
        self.assertEqual((methods["declared_hybrid"]["healthy_http"], methods["declared_hybrid"]["fault_http"],
                          methods["declared_hybrid"]["harm_per_1000"]), (1, .5, 500))
        self.assertIsNone(methods["pbs"]["harm_per_1000"])
        self.assertEqual(result["rows"][0]["workload"]["forecasts"]["declared_hybrid"]["fault_http"], .5)
        self.assertEqual(result["portfolio_versus_pbs"]["declared_hybrid"]["mae_per_1000"]["point"], 0)
        self.assertEqual(result["declared_registration"]["scope"], "separate_registration_on_same_heldout_campaigns")
        for alter, reason in [
            (lambda d: d["configuration_sha256"].update(routing="bad"), "frozen_routing_sha256_mismatch"),
            (lambda d: d.update(source_attempt=2), "frozen_source_identity_mismatch"),
            (lambda d: d["predictions"]["2"]["k1"].update(availability=.99), "prospective_numeric_table_mismatch"),
        ]:
            self.declared(change=alter)
            candidate = self.report()["rows"][0]["operations"][OPS[0]]["forecasts"]["declared_hybrid"]
            self.assertEqual((candidate["source_method"], candidate["declaration_reason"]), ("zero", reason))
        self.declared(when=35)
        late = self.report()
        self.assertEqual(late["portfolio_versus_pbs"]["declared_hybrid"]["point_forecasts"], 0)
        self.assertFalse(late["declared_registration"]["precedes_observed_validation"])

    def test_separately_frozen_policy_uses_the_original_hybrid_on_train_ticket(self):
        train = {**self.row, "system": "train-ticket", "profile": "segment", "condition": "k1", "status": "unresolved"}
        self.plan(conditions=[], extra=[train])
        self.declared()
        row = self.report()["rows"][0]
        for data in row["operations"].values():
            base, other = (data["forecasts"][m] for m in ("hybrid", "declared_hybrid"))
            self.assertEqual(other["source_method"], base["source_method"])
            self.assertEqual(other["harm_per_1000"], base["harm_per_1000"])
            self.assertEqual(other["policy_branch"], "hybrid_fallback")

    def test_job_minutes_include_failures_and_leave_open_durations_unknown(self):
        jobs = [{"id": 1, "name": "direct (1)", "status": "completed", "conclusion": "failure",
                 "started_at": "2026-01-01T00:00:00Z", "completed_at": "2026-01-01T00:03:00Z"},
                {"id": 2, "name": "validation (1)", "status": "completed", "conclusion": "skipped"},
                {"id": 3, "name": "report", "status": "in_progress", "started_at": "2026-01-01T00:00:00Z"}]
        env = {"GH_TOKEN": "synthetic", "GITHUB_RUN_ID": "7", "GITHUB_REPOSITORY": "test/synthetic", "GITHUB_RUN_ATTEMPT": "2"}
        with patch("study.combined_report.costs.pages", side_effect=[jobs[:1], jobs[1:]]) as pages:
            measured = runner_costs(env)
        self.assertEqual(pages.call_count, 2)
        self.assertEqual(measured["known_minutes"], 3)
        self.assertEqual(measured["status"], "partial")
        self.assertEqual(measured["groups"]["direct_and_stopping"]["known_minutes"], 3)
        self.assertEqual(measured["groups"]["qualification_or_workflow_overhead"]["open_or_missing_durations"], 1)


if __name__ == "__main__":
    unittest.main()
