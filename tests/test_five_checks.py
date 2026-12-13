"""Tiny local smoke fixtures only."""
from unittest import TestCase
from unittest.mock import Mock, patch
from study.five_capture import modern
from study.five_validate import control_quality

from study.five_bank_check import boundary, describe, routes
from study.five_rail_check import refresh, stats


class MechanismChecks(TestCase):
    def test_first_down_has_bounds(self):
        rows=[dict(begin_ms=8,end_ms=10,status="UP"),dict(begin_ms=60,end_ms=61,status="DOWN")]
        self.assertEqual(boundary(rows),[8,61])
        self.assertEqual(boundary(rows[:1]),[None,None])
        self.assertEqual(boundary(rows[-1:]),[None,61])

    def test_one_gateway_event_per_offer(self):
        line="five-route {"+"9"*32+"} third 503 -1 -1 2000 sC--"
        event=routes(line)["9"*32]
        self.assertEqual(event["slot"],"third")
        self.assertEqual(event["connect_ms"],-1)
        with self.assertRaises(ValueError):
            routes(line+"\n"+line)

    def test_timeout_with_effect(self):
        attempt=dict(ok=False,timeout=True,backend="first",effect=True,gateway={"state":"sD--"},ms=1010)
        stats=describe([attempt],1000,"second",20,1200)
        self.assertEqual(stats["failed_to_survivors"],1)
        self.assertEqual(stats["failed_after_period"],1)
        self.assertEqual(stats["failed_after_exit_plus_period"],0)
        self.assertEqual(stats["failed_after_down"],0)
        self.assertEqual(stats["late_committed"],1)

    def test_discovery_log_filter(self):
        rows=["2026-12-01T00:00:00Z List of Servers for ts-order-service obtained from Discovery client",
              "2026-12-01T00:00:00Z Filtered List of Servers for ts-order-service obtained from Discovery client",
              "2026-12-01T00:00:01Z List of Servers for ts-other-service obtained from Discovery client",
              "2026-12-01T00:00:02Z List of Servers for ts-order-service obtained from Discovery client"]
        self.assertEqual(refresh(rows)["intervals_ms"],[2000])
        self.assertIsNone(refresh([])["median_ms"])
        self.assertIsNone(stats([])["p95_ms"])


class Separation(TestCase):
    def test_preserve_weak_and_unknown_controls(self):
        rows=[dict(op="search",audit=True)]*98+[dict(op="search",audit=False)]*2
        rows.append(dict(op="reserve",audit=None))
        stats=control_quality("train-ticket",rows)
        self.assertFalse(stats["search"]["meets_objective"])
        self.assertEqual(stats["search"]["n"],100)
        self.assertIsNone(stats["reserve"]["meets_objective"])

    def test_validation_does_not_start_obi(self):
        with patch("study.five_capture.Load"), patch("study.five_capture.precondition"), \
                patch("study.five_capture.time.sleep"), patch("study.icse_replication.controlled_block"), \
                patch("study.five_capture.subprocess.run") as run:
            subject=Mock()
            modern("train-ticket",subject)
            subject.modern.assert_called_once()
            run.assert_called_once_with(["bash","scripts/train-ticket.sh","up","full","3"],check=True)

    def test_discovery_still_starts_obi(self):
        with patch("study.five_capture.Load"), patch("study.five_capture.precondition"), \
                patch("study.five_capture.time.sleep"), patch("study.icse_replication.controlled_block"), \
                patch("study.five_capture.subprocess.run") as run, \
                patch("study.five_capture.physical_contract",side_effect=StopIteration):
            with self.assertRaises(StopIteration):
                modern("train-ticket")
            run.assert_called_with(["bash","scripts/obi.sh","train-ticket"],check=True)
