import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from study.combined_score import business_outcome, compare_forecasts, http_outcome, score_block, score_pair


def write_block(root, label, rows, events, audit=None, **overrides):
    folder = root / label
    folder.mkdir()
    metadata = {"system": "fineract", "seed": 1, "role": "validation", "block": label,
                "rate": 10, "seconds": 10, "deadline": 2, "offered": len(rows),
                "started": len({e["id"] for e in events}), "generator_dropped": 0}
    metadata.update(overrides)
    for name, data in (("block.json", metadata), ("offered.json", rows), ("audit.json", audit)):
        if data is not None:
            (folder / name).write_text(json.dumps(data), encoding="utf-8")
    (folder / "client.jsonl").write_text("\n".join(json.dumps(e) for e in events), encoding="utf-8")
    return folder


def finish(row, status=200, **fields):
    return {**row, "event": "finish", "elapsed_ms": 30, "status": status, "ack": status == 200, **fields}


class CombinedBlockTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.rows = [{"id": name, "op": "read-account" if name.startswith("r") else "deposit"}
                     for name in ("r1", "r2", "d1", "d2")]

    def test_business_http_and_certified_drop_have_distinct_denominators(self):
        r1, r2, d1, d2 = self.rows
        good = {"effect": True, "receipt": "25"}
        healthy = write_block(self.root, "healthy", self.rows,
                              [finish(r, receipt="25") for r in self.rows], {"d1": good, "d2": good})
        fault = write_block(self.root, "fault", self.rows,
                            [finish(r1, 404), finish(r2, 503), finish(d1, receipt="25")],
                            {"d1": {"effect": False}}, generator_dropped=1, all_missing_certified_dropped=True)
        result = score_pair(healthy, fault)
        self.assertEqual(result["fault"]["workload_http"]["n"], 3)
        self.assertEqual(result["fault"]["workload_http"]["point"], 2 / 3)
        self.assertEqual(result["fault"]["operations"]["deposit"]["identified_drops"], 1)
        self.assertEqual(result["operations"]["deposit"]["business_harm_per_1000"]["point"], 1000)
        self.assertEqual(result["operations"]["deposit"]["http_harm_per_1000"]["point"], 0)
        self.assertEqual(result["operations"]["read-account"]["http_harm_per_1000"]["point"], 500)
        output = self.root / "scored" / "pair.json"
        subprocess.run([sys.executable, "-m", "study.combined_score", str(healthy), str(fault), str(output)],
                       check=True, cwd=Path(__file__).resolve().parents[1])
        self.assertEqual(result, json.loads(output.read_text()))

    def test_unobserved_submission_started_without_finish_and_missing_sql(self):
        r1, r2, d1, d2 = self.rows
        legacy = finish(r1)
        legacy.pop("event")
        data = score_block(write_block(self.root, "partial", self.rows,
                                       [legacy, {**r2, "event": "start"}, finish(d1, receipt="15")]))
        self.assertEqual(data["attempted_known"], 3)
        result = data["operations"]["deposit"]
        self.assertEqual(result["http"]["n_min"], 1)
        self.assertEqual(result["http"]["n_max"], 2)
        self.assertEqual((result["http"]["lo"], result["http"]["hi"]), (0.5, 1))
        self.assertEqual((result["business"]["n"], result["business"]["unknown"]), (2, 2))
        http = data["operations"]["read-account"]["http"]
        self.assertEqual((http["n"], http["unknown"], http["point"]), (2, 1, None))

    def test_partial_aggregate_drop_count_does_not_allocate_a_drop_to_an_operation(self):
        data = score_block(write_block(self.root, "partially-attributed", self.rows,
                                       [finish(self.rows[0])], generator_dropped=2))
        self.assertEqual(data["workload_http"]["n_max"], 2)
        self.assertEqual(data["workload_http"]["n_min"], 1)
        self.assertEqual(data["operations"]["read-account"]["identified_drops"], 0)
        self.assertEqual(data["operations"]["deposit"]["business"]["unknown"], 2)

    def test_all_dropped_has_undefined_http_and_determinate_business_failure(self):
        out = score_block(write_block(self.root, "no-starts", self.rows, [], generator_dropped=4,
                                      all_missing_certified_dropped=True))
        self.assertEqual(out["workload_http"]["n"], 0)
        self.assertIsNone(out["workload_http"]["hi"])
        self.assertEqual(out["operations"]["deposit"]["business"]["point"], 0)

    def test_malformed_evidence_and_incompatible_pairs_are_rejected(self):
        fine = write_block(self.root, "fine", self.rows, [])
        with self.assertRaisesRegex(ValueError, "distinct"):
            score_pair(fine, fine)
        with self.assertRaisesRegex(ValueError, "client_timeout"):
            score_pair(fine, write_block(self.root, "shorter", self.rows, [], deadline=1))
        with self.assertRaisesRegex(ValueError, "at most 2"):
            score_block(write_block(self.root, "slow", self.rows, [], deadline=4))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            score_block(write_block(self.root, "dups", self.rows, [finish(self.rows[0])] * 2))
        with self.assertRaisesRegex(ValueError, "Drop certificate"):
            score_block(write_block(self.root, "bad-drop", self.rows, [], generator_dropped=1,
                                    all_missing_certified_dropped=True))
        with self.assertRaisesRegex(ValueError, "mix"):
            score_pair(fine, write_block(self.root, "other-mix", self.rows[:1], []))

    def test_http_and_business_signals_with_timeout_and_receipt_disagreement(self):
        positive = {"ack": True, "elapsed_ms": 40, "status": 200}
        self.assertTrue(http_outcome({"status": 403}))
        self.assertFalse(http_outcome({"status": 0}))
        self.assertFalse(http_outcome({"status": 200, "timed_out": True}))
        self.assertIsNone(http_outcome({"status": None}))
        self.assertFalse(business_outcome("deposit", positive, {"effect": False}, 2000))
        self.assertIsNone(business_outcome("deposit", positive, {"effect": True}, 2000))
        self.assertFalse(business_outcome("deposit", {**positive, "receipt": "3"},
                                         {"effect": True, "receipt": "4"}, 2000))
        self.assertFalse(business_outcome("search", {**positive, "elapsed_ms": 2001}, {}, 2000))
        self.assertTrue(business_outcome("reserve", positive, {"effect": True}, 2000))


class CombinedForecastTests(unittest.TestCase):
    def test_mean_random_mask_effect_before_error_and_full_scope_coverage(self):
        observed = {"k1": [{"lo": 0, "hi": 0}] * 4 + [{"lo": 1000, "hi": 1000}]}
        data = compare_forecasts(observed, {"pbs": {"k1": 200}, "zero": {"k1": 0}, "missing": {}})
        self.assertEqual(data["methods"]["pbs"]["mae_per_1000"]["point"], 0)
        self.assertEqual(data["methods"]["zero"]["reference_minus_method_mae"]["point"], -200)
        self.assertEqual(data["methods"]["missing"]["forecast_count"], 0)
        self.assertIsNone(data["methods"]["missing"]["mae_per_1000"]["point"])

    def test_missing_campaign_and_identical_forecast_bounds(self):
        data = compare_forecasts({"k1": [{"lo": 0, "hi": 0}, None]},
                                 {"pbs": {"k1": 30}, "exact": {"k1": 30}})
        truth = data["case_business_harm_per_1000"]["k1"]
        self.assertEqual((truth["lo"], truth["hi"], truth["observed_campaigns"]), (-500, 500, 1))
        self.assertEqual(data["methods"]["pbs"]["mae_per_1000"]["hi"], 530)
        self.assertEqual(data["methods"]["exact"]["reference_minus_method_mae"]["point"], 0)


if __name__ == "__main__":
    unittest.main()
