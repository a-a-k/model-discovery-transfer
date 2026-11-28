"""Exercise the exact payout schedule and reporting with synthetic records."""
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from study import payout_qualification as payout


class PayoutQualificationSmoke(unittest.TestCase):
    def test_two_exact_rates_have_whole_80_20_blocks(self):
        for window, count in ((3600, 5000), (1800, 10000)):
            with self.subTest(window=window):
                schedule = payout.plan(window)
                self.assertEqual(Fraction(schedule["offered_rate_exact"])*window, 500_000)
                self.assertEqual(Fraction(schedule["offered_rate_exact"])*schedule["probe_seconds"], count)
                self.assertEqual((schedule["offered_reads"], schedule["offered_writes"]), (4*count//5, count//5))

    def test_unresolved_measurement_and_missing_job_are_distinct(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root/"payout-qualification-3600-attempt-1"
            payout.save(folder/"job.json", {"system":"fineract", "phase":"payout", "replicas":2,
                        "run_id":42, "run_attempt":1, "source_sha":"pin", "exit":0, "status":"completed"})
            stage = {"status":"unresolved", "reason":"generator_shortfall_or_missing_client_events"}
            with patch.object(payout, "EVIDENCE", folder), patch.object(payout, "Load"), \
                    patch.object(payout, "precondition"), patch.object(payout, "rung", return_value=stage) as rung:
                payout.measure(3600, int(time.time()+300))
            self.assertEqual(rung.call_args.args[1:4], (2, Fraction(1250, 9), 1))
            self.assertEqual(rung.call_args.kwargs["seconds"], 36)
            payout.collect(root, root/"report", "42", "1", "pin")
            rows = payout.read(root/"report"/"payout.json")["cells"]
            self.assertEqual([row["reason"] for row in rows], [stage["reason"], "measurement_report_missing"])
            with self.assertRaises(ValueError):
                payout.collect(root, root/"report", "43", "1", "pin")
