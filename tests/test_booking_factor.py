import unittest
from study.booking_factor import assign,limits,LANES,ARMS
from study.booking_budget import budget


class Factor(unittest.TestCase):
    def test_all_combinations(self):
        for phase in ("early","late"):
            for block in "123456":
                self.assertEqual({assign("900",phase,block,l) for l in LANES},set(ARMS))
        self.assertEqual({tuple(limits(a,175).values()) for a in ARMS},
                         {(2000,2000),(175,2000),(2000,175),(175,175)})

    def test_no_outcome_leakage(self):
        stages=[[ms,k,e] for k in ("verify","lookup","create") for ms,e in ((10,"begin"),(100,"response"))]
        rows=[dict(ack=True,match=True,elapsed=t,stages=stages,block="control") for t in (300,1899)]
        r=budget(rows+[dict(block="fault",elapsed=2000)])
        self.assertEqual((r["short_ms"],r["controls"],r["within_budget"]),(91,2,1))

    def test_client_target(self):
        from collections import defaultdict
        from unittest.mock import patch
        from study.booking_investigation import Trial,token,Probe
        obj=object.__new__(Trial)
        obj.factor=True
        obj.addresses={"example.invalid":"c"}
        obj.events=defaultdict(list)
        obj.limit_log=defaultdict(set)
        def consume(args,fn):
            fn("BOOK_EVENT 99 "+token("customer")+" lookup target_"+token("example.invalid"))
            fn("BOOK_LIMIT 191")
        with patch.object(Probe,"follow",side_effect=consume):
            obj.follow(["logs","deployment/ts-security-service"],None)
        self.assertEqual(obj.events[token("customer")],[(99,"lookup","target_c")])
        self.assertEqual(obj.limit_log["ts-security-service"],{191})

    def test_interaction(self):
        from study.booking_factor_report import effects,contrast
        d={("late","2",a):dict(excess=n,checks_ok=True,security_ms=24000,pre_lost=0,post_lost=n,
                                extra_no_ack_order=0,extra_search_losses=0,late_create=0)
           for a,n in zip(ARMS,[14,10,11,5])}
        r=effects("late","2",d)
        self.assertEqual([r[k] for k in ("security_effect","preserve_effect","interaction")],[5,4,2])
        del d["late","2","security"]
        self.assertFalse(effects("late","2",d)["complete"])
        self.assertEqual(contrast("late","2",d,"neither","both")["reduction"],9)

    def test_route_coverage_and_late_order(self):
        from study.booking_factor_report import diagnose
        r=dict(ack=False,match=True,stages=[[20,"lookup","target_c"],[2015,"create","begin"],
                                          [2016,"create","target_a"]])
        group=diagnose([r,dict(r,stages=[[0,"lookup","target_unknown"]])])
        self.assertEqual(group["both_routes_observed"],1)
        self.assertEqual(group["late_create_unconfirmed"],1)
        self.assertEqual(group["either_to_removed"],1)
        self.assertEqual(group["unconfirmed"],2)

    def test_chart(self):
        from xml.etree import ElementTree
        from study.booking_factor_plot import render
        chart=render({("early","1","both"):dict(post_lost=5,checks_ok=False)},191)
        ElementTree.fromstring(chart)
        self.assertIn("5*",chart)
        self.assertIn("No measurement",chart)

    def test_milestones(self):
        from study.booking_factor_report import deadline_counts
        def r(ms):
            return dict(timeout=True,stages=[[10,"verify","begin"],[100,"verify","response"],
                                             [ms,"create","begin"],[2300,"create","error_Timeout"]])
        summary=deadline_counts([r(1800),r(2100),dict(timeout=True,stages=[]),dict(timeout=False)])
        self.assertEqual([summary[k] for k in ("timeouts","in_create","between_calls","unclear")],[3,1,1,1])
