"""Synthetic checks of the archived k4 evidence contract."""
import unittest

from study.combined_recover import check
from study.combined_score import business_outcome


class RecoverySmoke(unittest.TestCase):
    def test_exact_mask_and_audit_horizon_must_bracket_both_windows(self):
        chosen = ["api1", "api2", "db", "gateway"]
        inventory = {"system": "fineract", "replicas": 2, "slots": [{"id": name, "uid": str(i)} for i, name in enumerate(chosen)]}
        proof = {"absent": ["0", "1", "2", "3"], "alive": [], "unready_survivors": []}
        mask = {"condition": "k4", "chosen": chosen, "arm_order": ["healthy", "fault"], "registered_at": 1,
                "action_started_at": 29, "before_traffic": {**proof, "observed_at": 30},
                "after_traffic": {**proof, "observed_at": 39}}
        batch = {"offered": 5, "seconds": 5, "deadline_seconds": 2, "rate": {"numerator": 1, "denominator": 1}}
        block = {"system": "fineract", "seed": 1, "offered": 5, "seconds": 5, "deadline": 2, "rate": 1,
                 "generator_exit": 0, "started": 5, "completed": 5, "instrumentation": {"record_starts": True}}
        healthy = {**block, "block": "healthy", "started_at": 2, "ended_at": 7}
        fault = {**block, "block": "fault", "started_at": 31, "ended_at": 36}
        audit = {"final_started": 27, "final_completed": 28}
        check(mask, inventory, batch, healthy, fault, audit)
        with self.assertRaises(ValueError):
            check({**mask, "after_traffic": {**proof, "observed_at": 35}}, inventory, batch, healthy, fault, audit)
        with self.assertRaises(ValueError):
            check({**mask, "after_traffic": {**proof, "alive": ["0"], "observed_at": 39}}, inventory, batch, healthy, fault, audit)
        with self.assertRaises(ValueError):
            check(mask, inventory, batch, healthy, fault, {**audit, "final_started": 26})

    def test_fault_timeout_is_false_while_timely_unaudited_credit_is_unknown(self):
        self.assertIs(business_outcome("deposit", {"status": 0, "timed_out": True, "elapsed_ms": 2001}, {}, 2000), False)
        self.assertIsNone(business_outcome("deposit", {"status": 200, "ack": True, "elapsed_ms": 30, "receipt": "70"}, {}, 2000))
