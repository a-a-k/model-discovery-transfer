import unittest
from pathlib import Path
from study.bank_probe import assignment, configure, snapshot, PROFILES, SHORT, ProbeTrial
from study.bank_probe_report import decision, safety, window


class ProbeTest(unittest.TestCase):
    def test_strict(self):
        rows=[dict(profile="regular",pair=i,complete=True,valid=True,reduction=1,
                   check_saved_ms=892,down_saved_ms=600) for i in range(6)]
        data={("regular",i,arm):dict(unconfirmed=0,excess_per_1000=1 if arm=="reference" else 0)
              for i in range(6) for arm in ("reference","short")}
        result=decision("regular",rows,data)
        self.assertTrue(result["strict"])
        self.assertEqual(result["adjusted_p"],0.03125)
        self.assertIsNone(decision("regular",rows[:-1],data)["adjusted_p"])
        data["regular",1,"short"]["unconfirmed"]=1
        self.assertFalse(decision("regular",rows,data)["strict"])
        rows[1]["reduction"]=0
        self.assertEqual(decision("regular",rows,data)["adjusted_p"],0.21875)

    def test_false_removal(self):
        def poll(t):
            return dict(end_ms=t,slots={s:dict(traffic="UP",probe="UP",failures="3",result="L7OK",
                                               duration="5") for s in ("first","second","third")})
        samples=[poll(-5),poll(5)]
        samples[1]["slots"]["first"]["traffic"]="DOWN"
        self.assertTrue(safety(samples,"first")[0])
        samples[1]["slots"]["third"]["failures"]="4"
        self.assertFalse(safety(samples,"first")[0])

    def test_unknown_write_is_not_success(self):
        row=dict(op="deposit",block="fault",ms=100,ok=True,outcome=None,timeout=False,
                 count=None,effect=None,backend="second")
        metrics=window(dict(attempts=[row],victim="first"),"fault","deposit",80)
        self.assertEqual((metrics["unknown"],metrics["bad_ack"],metrics["failed_after_down"]),(1,1,1))
        for ms,ambiguous in [(-1,0),(-0.2,1),(0,0)]:
            row["ms"]=ms
            result=window(dict(attempts=[row],victim="first"),"fault","deposit",80)
            self.assertEqual((result["ambiguous"],result["wrong_side"]),(ambiguous,int(ms<0)))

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
