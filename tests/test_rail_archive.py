import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from study.rail_archive import collect, summarize_case
from study.rail_qualification import plan


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value) + "\n", encoding="utf-8")


class RailArchiveTests(unittest.TestCase):
    def test_sql_exactly_once_is_split_by_timeout_for_started_writes(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            expected = plan("g822-115-29s")
            write_json(folder / "rail.json", {**expected, "status": "fail", "reason": "objective_violation",
                "prewarm_seconds": 2.0, "preflight_seconds": 0.2, "fixture_preparation_seconds": 3.0,
                "measurement": {"ticket_users": 2, "unique_reservation_contacts": 2,
                    "operations": {"search": {"correct_by_2s": 1, "offered": 4},
                                   "reserve": {"correct_by_2s": 0, "offered": 1}},
                    "schedule": {"observed_start_rate": 19.828658283819262}}})
            write_json(folder / "job.json", {"system": "train-ticket", "phase": "rail", "replicas": 2,
                "status": "completed", "run_id": 12, "run_attempt": 1, "source_sha": "a"*40, "exit": 0})
            block = folder / "blocks" / "load-1"
            offered = [{"id": "a", "op": "reserve"}, {"id": "b", "op": "reserve"}, {"id": "c", "op": "search"}]
            write_json(block / "offered.json", offered)
            (block / "client.jsonl").write_text("\n".join(json.dumps(event) for event in [
                {"event": "start", "id": "a"}, {"event": "finish", "id": "a", "timed_out": True},
                {"event": "start", "id": "b"}, {"event": "finish", "id": "b", "timed_out": False},
                {"event": "start", "id": "c"}, {"event": "finish", "id": "c", "timed_out": False}]) + "\n",
                encoding="utf-8")
            write_json(block / "audit.json", {"a": {"effect": True, "count": 1},
                                                "b": {"effect": False, "count": 0}})
            write_json(block / "audit-timing.json", {"final_completed": 123})
            write_json(block / "block.json", {"offered": 3, "started": 3, "generator_dropped": 0,
                                                "ticket_users": 2, "unique_reservation_contacts": 2})
            row = summarize_case(folder, "g822-115-29s")
            self.assertAlmostEqual(row["raw_evidence_summary"]["observed_start_rate"], 19.828658283819262)
            groups = row["raw_evidence_summary"]["reservation_sql_exactly_once_by_client_timing"]["groups"]
            self.assertEqual((groups["timed_out"]["exactly_one_correct_order"], groups["timed_out"]["started"]), (1, 1))
            self.assertEqual((groups["non_timeout_finish"]["zero_or_invalid"], groups["non_timeout_finish"]["started"]), (1, 1))

    def test_archive_keeps_deployment_failure_and_emits_repeatable_bundle(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            inputs = base / "inputs"
            artifacts = []
            for case in ("g822-115-29s", "d94-1012-60s"):
                root = inputs / f"rail-qualification-{case}-attempt-1"
                expected = plan(case)
                if case == "d94-1012-60s":
                    write_json(root / "rail.json", {"case": case, "status": "unresolved",
                                                        "reason": "deployment_failed", "job_exit": 1})
                    status, exit_code = "deployment_failed", 1
                else:
                    write_json(root / "rail.json", {**expected, "status": "fail", "reason": "objective_violation",
                        "measurement": {"ticket_users": expected["writes"],
                            "unique_reservation_contacts": expected["writes"], "operations": {}}})
                    status, exit_code = "completed", 0
                write_json(root / "job.json", {"system": "train-ticket", "phase": "rail", "replicas": 2,
                    "status": status, "exit": exit_code, "run_id": 77, "run_attempt": 1, "source_sha": "b"*40})
                (root / "SHA256SUMS").write_text("", encoding="utf-8")
                artifacts.append({"id": case, "name": root.name, "digest": "sha256:"+"c"*64, "size_in_bytes": 10})
            output = base / "publication"
            collect(inputs, output, 77, 1, "b"*40, artifacts)
            bundle = hashlib.sha256((output / "evidence.tar.gz").read_bytes()).hexdigest()
            collect(inputs, output, 77, 1, "b"*40, artifacts)
            self.assertEqual(hashlib.sha256((output / "evidence.tar.gz").read_bytes()).hexdigest(), bundle)
            archived = json.loads((output / "rail.json").read_text(encoding="utf-8"))
            self.assertEqual([case["status"] for case in archived["cases"]], ["fail", "unresolved"])
            self.assertIn("deployment failed", (output / "README.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
