import os
import unittest
from unittest.mock import patch

from study.booking_investigation import Trial


class Refresh(unittest.TestCase):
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
