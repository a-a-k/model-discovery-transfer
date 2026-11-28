import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from study.combined_campaign import schedule
from study.combined_faults import selected_ids
from study.combined_grid import cell, read, register, subjects
from study.live import save


class Registration(unittest.TestCase):
    def test_profiles_and_open_arrival_schedules(self):
        expected = {"hour": (5000, 36), "half-hour": (10000, 36), "segment": (575, 29), "train": (5060, 60)}
        for subject in subjects("both", "all", "2", "full"):
            batch = schedule(subject["system"], subject["profile"], "full")
            self.assertEqual((batch["offered"], batch["seconds"]), expected[subject["profile"]])
            self.assertEqual(batch["offered"], 5 * batch["writes"])

    def test_duplicate_outage_sizes_and_missing_forecasts_keep_their_rows(self):
        with tempfile.TemporaryDirectory() as tmp, patch("study.combined_grid.emit") as output:
            root = Path(tmp)
            s1, s2 = subjects("fineract", "hour", "both", "full")
            forecast = root / cell(s2, "forecast", "healthy", 9001)["artifact"]
            save(forecast / "inventory.json", {"slots": [{"id": s} for s in ("api1", "api2", "db", "gateway")]})
            save(forecast / "qualification.json", {"status": "pass", "reason": "qualified"})
            register([s1, s2], root, root / "out", "pilot", 0, 0, "")
            matrix = read(root / "out/matrix.json")
            qualified = [r["condition"] for r in matrix["planned"] if r["status"] == "qualified"]
            self.assertEqual(qualified, ["k1", "k2", "k3", "k4", "withdraw"])
            self.assertEqual(sum(r["status"] == "unresolved" for r in matrix["planned"]), 5)
            self.assertEqual(len(output.call_args_list[0].args[1]), 5)
            self.assertEqual(len(output.call_args_list[1].args[1]), 10)

    def test_named_and_random_masks(self):
        inv = {"system": "fineract", "replicas": 2, "slots": [{"id": s} for s in ("api1", "api2", "db", "gateway")]}
        self.assertEqual(selected_ids(inv, "withdraw", 1), ["api2"])
        for seed in (1, 2, 101):
            a = selected_ids(inv, "k2", seed)
            self.assertEqual(len(a), 2)
            self.assertTrue(set(a) < set(selected_ids(inv, "k3", seed)))
