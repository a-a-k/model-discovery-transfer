"""Exercise the exact payout schedule and reporting with synthetic records."""
from fractions import Fraction
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from study import payout_qualification as payout
from study.fixtures import Fixtures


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

    def test_publish_bounds_from_original_attempt_and_keep_sql_unresolved(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root/"payout-qualification-1800-attempt-1"
            block = folder/"blocks/load-1"
            payout.save(folder/"job.json", {"system": "fineract", "phase": "payout", "replicas": 2,
                        "run_id": 42, "run_attempt": 1, "source_sha": "pin", "exit": 0, "status": "completed"})
            operation = {"offered": 2, "p95_ms": 2000, "timeouts": 1, "client_status": {"0": 1, "200": 1}}
            payout.save(folder/"payout.json", {**payout.plan(1800), "status": "unresolved",
                        "reason": "sql_or_read_fixture_unverified", "measurement": {"block": "load-1",
                        "operations": {"deposit": operation}}})
            payout.save(block/"block.json", {"system": "fineract", "seed": 0, "role": "test", "block": "load-1",
                        "rate": 1, "seconds": 2, "offered": 2, "started": 2, "deadline": 2, "generator_dropped": 0})
            payout.save(block/"offered.json", [{"id": "a", "op": "deposit"}, {"id": "b", "op": "deposit"}])
            payout.save(block/"audit.json", {})
            replies = [{"id": "a", "op": "deposit", "status": 200, "ack": True, "elapsed_ms": 250, "receipt": "31"},
                       {"id": "b", "op": "deposit", "status": 0, "ack": False, "elapsed_ms": 2000, "timed_out": True}]
            (block/"client.jsonl").write_text("\n".join(map(json.dumps, replies)), encoding="utf-8")
            diagnostics = root/"postgresql-diagnostics/1800.log"
            diagnostics.parent.mkdir()
            diagnostics.write_text("remaining connection slots are reserved", encoding="utf-8")
            payout.collect(root, root/"report", "42", "1", "pin")
            row = payout.read(root/"report"/"payout.json")["cells"][1]
            self.assertEqual(row["status"], "unresolved")
            self.assertEqual(row["objective_evidence"], "observed objective violation")
            self.assertEqual(row["business_bounds"]["deposit"]["correct_upper"], 1)
            self.assertTrue(row["postgresql_connection_slot_exhaustion_witnessed"])

    def test_audit_preserves_connection_diagnostics_on_success_and_failure(self):
        fixture = object.__new__(Fixtures)
        fixture.system = "fineract"
        rows = [{"id": "a", "op": "deposit", "account": 123}]
        results = [subprocess.CompletedProcess([], 2, "", "retry exhausted"),
                   subprocess.CompletedProcess([], 0, "123\t1\t17\t17\t99\n", "attempt 2 completed")]
        with patch("study.fixtures.subprocess.run", side_effect=results):
            diagnostics = {}
            with self.assertRaises(subprocess.CalledProcessError):
                fixture.audit(rows, diagnostics=diagnostics)
            self.assertEqual(diagnostics["stderr"], "retry exhausted")
            proof = fixture.audit(rows, diagnostics=diagnostics)
        self.assertEqual(diagnostics["stdout_rows"], 1)
        self.assertEqual(diagnostics["connection"], "local_bootstrap_role_read_only")
        self.assertTrue(proof["a"]["effect"])
