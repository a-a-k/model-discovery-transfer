"""Synthetic window provenance, absolute comparison and independent SQL checks."""
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from study import rail_discovery as discovery
from study.combined_score import interval
from study.live import save


class RailDiscoverySmoke(unittest.TestCase):
    def test_inventory_retry_preserves_initial_failure(self):
        success = subprocess.CompletedProcess([], 0, '{"slots": []}', "")
        failure = subprocess.TimeoutExpired("inventory", 20, stderr=b"pod not ready")
        with patch.object(discovery.subprocess, "run", side_effect=[failure, success]), patch.object(discovery.time, "sleep"):
            inventory, proof = discovery.capture_stable(time.monotonic()+240)
        self.assertEqual(inventory, {"slots": []})
        self.assertEqual(proof, {"status": "verified", "errors_before_success": ["pod not ready"]})

    def test_registered_segment_and_absolute_percentage_point_comparisons(self):
        batch = discovery.schedule(discovery.SYSTEM, discovery.PROFILE, discovery.FOOTPRINT)
        self.assertEqual((batch["seconds"], batch["offered"], batch["writes"], batch["deadline_seconds"]), (29, 575, 115, 2))
        score = {"operations": {op: {"http": interval(.75, .75), "business": interval(.5, .6)} for op in discovery.OPS}}
        sealed = {"operations": {"search": {"pbs": {"healthy": {"availability": 1, "harm_per_1000": 0}}}},
                  "cheap_segment_a_healthy_rate": {"search": {"business": interval(.8, .9)}}}
        outcome = discovery.comparison(sealed, score)["search"]
        self.assertEqual(outcome["http"]["comparisons"]["pbs"]["observed_minus_forecast_pp"]["point"], -25)
        self.assertAlmostEqual(outcome["business"]["comparisons"]["cheap_segment_a_healthy_rate"]["observed_minus_forecast_pp"]["lo"], -40)
        self.assertIsNone(outcome["business"]["comparisons"]["graph_exact"]["forecast"])

    def test_offered_trace_denominator_retains_unmatched_attempts(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            save(root/"blocks/load-1/offered.json", [{"trace": x, "op": "search"} for x in ("match", "timeout")])
            save(root/"native-capture.json", {"source": "native", "spans": 2})
            groups = [{"op": "search", "source": "native", "spans": [{"trace_id": x}]} for x in ("match", "route-only")]
            with patch.object(discovery, "EVIDENCE", root), patch.object(discovery, "training_groups", return_value=groups):
                _, info = discovery.trace_input("native-segment-a", "native", ["load-1"])
            expected = {"offered_ids": 2, "offered_ids_with_trace": 1, "selected_groups": 2,
                        "groups_selected_by_route_without_matching_offered_trace": 1}
            self.assertEqual(info["operations"]["search"], expected)

    def test_timeout_sql_does_not_infer_commit_or_business_success(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            attempts = [{"id": value, "op": "reserve", "timed_out": True} for value in ("committed", "absent", "unseen")]
            (root/"client.jsonl").write_text("\n".join(map(json.dumps, attempts)), encoding="utf-8")
            save(root/"audit.json", {"committed": {"effect": True}, "absent": {"effect": False}})
            self.assertEqual(discovery.final_reservations(root), {"timed_out": 3, "matching_final_sql_effect": 1,
                             "no_matching_final_sql_effect": 1, "final_sql_unknown": 1})
