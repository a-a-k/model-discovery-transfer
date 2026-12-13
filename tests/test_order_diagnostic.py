"""Offline synthetic smoke checks. No live traffic."""
import unittest

from study.order_diagnostic import connections, ORDER, OTHER, MASKS
from study.order_report import describe


class OrderEvidence(unittest.TestCase):
    def test_new_connections_are_not_retransmits_or_multiple_interfaces(self):
        syn = "1.001 eth0 In IP 10.42.0.22.35671 > 10.42.0.1.12031: Flags [S], seq 345, length 0"
        ack = "1.002 eth0 Out IP 10.42.0.1.12031 > 10.42.0.22.35671: Flags [S.], seq 231, length 0"
        slots = {"10.42.0.22": "ts-seat-service#1", "10.42.0.1": ORDER+"#2"}
        self.assertEqual(connections([syn, syn, ack], slots),
                         [{"second": 1, "from": "ts-seat-service#1", "to": ORDER+"#2", "syn_ack": True, "count": 1}])
        self.assertFalse(connections([syn], slots)[0]["syn_ack"])

    def test_only_full_seconds_and_exact_registry_identities(self):
        def window(start):
            return {"started_at": start, "ended_at": start+30,
                    "codes": {"search": {"transport:1050": 460}, "reserve": {"200": 115}},
                    "http": {"search": 0, "reserve": 1},
                    "by_second": {"0": {"search/0/1050/False": 460, "reserve/200/0/True": 115}}}

        sample = {"case": "one", "complete": True, "chosen": MASKS["one"], "removed": 100,
                  "delay": 0, "repetition": 1, "inject": 90, "unready": {},
                  "windows": {"healthy": window(10), "first": window(100.2), "late": window(225)},
                  "connections": [{"from": "ts-seat-service#1", "to": ORDER+"#2", "syn_ack": False,
                                   "second": t, "count": 3} for t in (100, 101, 130)],
                  "registry": [{"at": 102, ORDER: [ORDER+"#1", ORDER+"#3"], OTHER: [OTHER+"#1"]},
                               {"at": 103, ORDER: [ORDER+"#1", ORDER+"#2"], OTHER: [OTHER+"#1"]}]}
        _, first, late = describe(sample)
        self.assertEqual(first["order_removed_syn"], 3)
        self.assertEqual(first["order_registry_matches"], 1)
        self.assertEqual(first["reserve_ack"], 115)
        self.assertEqual(first["search_timeouts"], 460)
        self.assertEqual(late["order_removed_syn"], 0)
        sample["windows"]["first"]["codes"]["search"]["transport:1050"] -= 1
        with self.assertRaises(ValueError):
            list(describe(sample))
