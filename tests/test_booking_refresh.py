import os
import unittest
from unittest.mock import patch

from study.booking_investigation import Trial
from study.booking_refresh_report import timing, aggregate, cadence, PRESERVE


class Refresh(unittest.TestCase):
    def test_verify_to_create_gap(self):
        from study.booking_refresh_audit import gap
        events=[[55,"verify","response"],[2100,"create","begin"]]
        self.assertEqual(gap({"stages":events}),2045)
        self.assertIsNone(gap({"stages":events[:1]}))
        self.assertIsNone(gap({"stages":events*2}))

    def test_choice_crosses_registry_boundary(self):
        doc = dict(slot="c",registry_excluded_ms=900,clients={PRESERVE:dict(first_exclusion_ms=1800)})
        doc["reservations"] = [
            dict(block="fault",start_ms=800,ack=False,match=False,stages=[[115,"create","target_c"]]),
            dict(block="fault",start_ms=950,ack=True,match=True,stages=[[110,"create","target_a"]]),
            dict(block="fault",start_ms=1600,ack=False,match=False,stages=[]),
            dict(block="fault",start_ms=1750,ack=True,match=True,stages=[[50,"create","target_b"]]),
            dict(block="control")]
        rows = list(timing(doc))
        by = {(r["origin"],r["period"]):r for r in rows}
        self.assertEqual(by["start","before_registry"]["withdrawn"],1)
        self.assertEqual(by["choice","between"]["withdrawn_lost"],1)
        self.assertEqual(by["choice","between"]["n"],2)
        self.assertEqual(by["choice","unknown"]["unknown_target"],1)
        self.assertEqual(by["choice","after_preserve"]["n"],1)
        self.assertEqual([r["n"] for r in aggregate(rows,("origin",))],[4,4])

    def test_ignored_setting(self):
        self.assertTrue(cadence(2000.6,2000))
        self.assertTrue(cadence(30000.1,30000))
        self.assertFalse(cadence(30000,2000))
        self.assertFalse(cadence(None,2000))

    @patch("study.booking_investigation.Path.read_text", return_value="{}")
    def test_paired_assignment_same_binary(self, _):
        for phase in ("early", "late"):
            for pair in "123456":
                arms = {}
                for lane in "ab":
                    with patch.dict(os.environ, BOOKING_REFRESH="yes", BOOKING_FACTOR="yes",
                                    BOOKING_ARM="both", BOOKING_PAIR=pair, GITHUB_RUN_ID="100",
                                    GITHUB_SHA="abc", PHASE=phase, LANE=lane):
                        trial = Trial()
                        self.assertEqual(trial.arm, "both")
                        arms[trial.report["arm"]] = os.environ["PRESERVE_ORDER_MS"]
                self.assertEqual(arms, {"stock": "30000", "bounded": "2000"})
