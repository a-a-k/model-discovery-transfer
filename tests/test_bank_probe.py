import unittest
from pathlib import Path
from study.bank_probe import assignment, configure, snapshot, PROFILES, SHORT, ProbeTrial


class ProbeTest(unittest.TestCase):
    def test_all_arms(self):
        text=Path("deploy/fineract/haproxy.cfg").read_text()+"\n  http-response set-header X-Study-Replica %[srv_name]\n"
        for profile,period in PROFILES.items():
            self.assertEqual(ProbeTrial("fineract",profile,"continuous-01/fineract").slot,"a")
            for i in range(1,7):
                self.assertEqual({assignment("544",profile,i,l) for l in "ab"},{period,108})
            cfg=text.replace("inter 1s",f"inter {period}ms")
            base=configure(cfg,period,period)
            fast=configure(cfg,period,SHORT)
            self.assertEqual(base.replace(f"connect {period}ms","connect 108ms"),fast)
            app,probe=(fast+"  server third api3:8080\n").split("backend probes\n")
            self.assertEqual(app.count("track probes/"),3)
            self.assertIn("timeout connect 2s",app)
            self.assertIn("X-Study-Replica",app)
            self.assertEqual(probe.count("  server "),3)
            self.assertIn(f"inter {period}ms",probe)
            self.assertIn(f"timeout check {period}ms",probe)

    def test_separate_states(self):
        raw="# pxname,svname,status,chkfail,check_duration,check_status,\n"
        for name in ("first","second","third"):
            raw+=f"applications,{name},UP,,,,\n"
            raw+=f"probes,{name},DOWN,1,108,L4TOUT,\n"
        r=snapshot(raw,"first")
        self.assertEqual((r["status"],r["probe_status"],r["check_duration"]),("UP","DOWN","108"))
