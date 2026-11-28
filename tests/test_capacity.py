"""Synthetic checks for the capacity contract and its four-row publication."""
import contextlib
import csv
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from study import capacity
from study.capacity_report import assemble
from study.live import save


class CapacitySmoke(unittest.TestCase):
    def test_planned_mix_and_ladder_direction(self):
        for rate in (0.25, 0.5, 1, 2, 4, 8, 16, 32, 64, 128):
            with self.subTest(rate=rate):
                seconds = capacity.duration(rate)
                self.assertGreaterEqual(seconds, 30)
                self.assertGreaterEqual(seconds*rate, 500)
                self.assertEqual(seconds*rate % 5, 0)
        with TemporaryDirectory() as tmp, patch.object(capacity, "EVIDENCE", Path(tmp)), \
                patch.object(capacity, "Load"), patch.object(capacity, "precondition"), \
                patch.object(capacity, "rung", side_effect=[{"rate":4,"status":"fail","reason":"business"},
                    {"rate":2,"status":"fail","reason":"business"},{"rate":1,"status":"pass","reason":"ok"}]) as rung, \
                contextlib.redirect_stdout(io.StringIO()):
            capacity.qualify("fineract",2,"explore",int(time.time()+100))
            self.assertEqual([call.args[2] for call in rung.call_args_list], [4,2,1])
            result = capacity.read(Path(tmp)/"explore.json")
            self.assertEqual((result["low"],result["high"]),(1,2))

    def test_stage_censors_generator_and_audit_failures(self):
        events = [{"event":"start","started_ms":1000+i*250,"scenario_start_ms":1000,
                   "planned_offset_ms":i*250} for i in range(2)]
        pace = capacity.schedule_evidence(events)
        self.assertEqual(pace["observed_start_rate"],4)
        self.assertEqual(pace["max_start_delay_ms"],0)
        block = {"started":500,"offered":500,"completed":500,"generator_dropped":0}
        operations = {"read":{"offered":400,"correct_by_2s":400,"unknown_audited_outcomes":0},
                      "write":{"offered":100,"correct_by_2s":98,"unknown_audited_outcomes":0}}
        self.assertEqual(capacity.classify_stage(block,operations,[{"ready":3}],3,True,pace)[0],"fail")
        self.assertEqual(capacity.classify_stage(block,operations,[{"ready":3}],3,False,pace)[0],"unresolved")
        self.assertEqual(capacity.classify_stage(block,operations,[{"ready":2}],3,True,pace)[0],"unresolved")
        late = {**pace,"max_start_delay_ms":2001}
        self.assertEqual(capacity.classify_stage(block,operations,[{"ready":3}],3,True,late)[0],"unresolved")
        operations["write"]["correct_by_2s"] = 99
        self.assertEqual(capacity.classify_stage(block,operations,[{"ready":3}],3,True,pace)[0],"pass")

    def test_http_timeout_and_never_started_are_separate(self):
        offered = [{"id":i,"op":"reserve"} for i in (1,2,3)]
        events = [{"event":"start","id":1},{"event":"start","id":2},
                  {"event":"finish","id":1,"elapsed_ms":2001,"status":0,"timed_out":True}]
        results = capacity.summarize(offered,events,[{"id":1,"outcome":False},{"id":2,"outcome":None},
                    {"id":3,"outcome":False}],("reserve",),30)["reserve"]
        self.assertEqual((results["offered"],results["started"],results["completed"],results["timeouts"]),(3,2,1,1))
        self.assertEqual(results["completed_by_2s"],0)

    def test_report_needs_confirmed_bracket_and_preserves_missing_rows(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)/"inputs"
            output = Path(tmp)/"out"
            good = {"rate":4,"status":"pass","reason":"pass"}
            bad = {"rate":8,"status":"fail","reason":"business"}
            for phase in ("explore","confirm"):
                save(root/f"capacity-fineract-3-{phase}"/f"{phase}.json",{"phase":phase,"system":"fineract",
                    "replicas":3,"low":4,"high":8,"status":"bracket_observed","rungs":[good,bad]})
            rows = assemble(root,output)
            with (output/"capacity.csv").open() as stream:
                self.assertEqual(len(list(csv.DictReader(stream))),4)
            self.assertEqual([row["C"] for row in rows],[None,4,None,None])
            self.assertEqual(rows[1]["candidate_withdrawal_rates"],[4,8/3])
            save(root/"capacity-fineract-3-confirm"/"confirm.json",{"phase":"confirm","system":"fineract",
                "replicas":3,"status":"passed","rungs":[good,{**good,"rate":8}]})
            rows = assemble(root,output)
            self.assertIsNone(rows[1]["C"])
            self.assertEqual(rows[1]["reason"],"confirmation_disagrees")
