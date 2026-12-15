import unittest

from study.booking_replication_report import PAIRS, match, phase_result, sign_tail


def dataset():
    return {("early",i,arm):dict(security_ms=5400,checks_ok=True,pre_lost=1,
        post_lost=n+1,excess=n,pool_wait=n,search_lost=3,extra_search_losses=2,
        no_ack_order=n,extra_no_ack_order=n) for i in PAIRS for arm,n in (("stock",100),("bounded",10))}


def check(d):
    return phase_result("early",[match("early",i,d) for i in PAIRS],d)


class Replication(unittest.TestCase):
    def test_minimum(self):
        self.assertEqual(sign_tail(6),1/64)
        self.assertEqual(sign_tail(5),7/64)
        results=check(dataset())
        self.assertTrue(results["strict_result"])
        self.assertEqual(results["median_reduction"],90)
        self.assertEqual(results["adjusted_p"],2/64)

    def test_no_substitution(self):
        d=dataset()
        d["early","4","bounded"]["checks_ok"]=False
        self.assertFalse(check(d)["strict_result"])
        self.assertEqual(check(d)["wins"],6)
        del d["early","4","bounded"]
        result=check(d)
        self.assertIsNone(result["one_sided_p"])
        self.assertFalse(result["strict_result"])
        self.assertEqual(result["complete_pairs"],5)

    def test_tie(self):
        d=dataset()
        d["early","1","bounded"]["excess"]=100
        self.assertFalse(check(d)["strict_result"])
        self.assertEqual(check(d)["wins"],5)

    def test_phase_and_regression(self):
        for key in ("security_ms","search_lost","extra_search_losses","no_ack_order","extra_no_ack_order"):
            d=dataset()
            d["early","1","bounded"][key]=10000
            self.assertFalse(check(d)["strict_result"],key)

    def test_figure_with_missing_pair_and_negative_delta(self):
        from xml.etree import ElementTree
        from study.booking_plot import render
        d=dataset()
        d["early","4","stock"]["excess"]=-40
        rows=[match(phase,pair,d) for phase in ("early","late") for pair in PAIRS]
        svg=render(rows)
        ElementTree.fromstring(svg)
        self.assertIn("-40",svg)
        self.assertIn("Incomplete deployment pair",svg)

    def test_incomplete_pair_descriptive_only(self):
        from study.booking_replication_report import observed
        data=dataset()
        del data["early","2","stock"]
        for d in data.values():
            d.update(new_match=0,after_n=None,after_lost=None,after_wait_timeout_order=None)
        pairs=[match("early",i,data) for i in PAIRS]
        rows=list(observed("early",pairs,data))
        self.assertEqual([r["bookings_per_window"] for r in rows],[575,575])
        self.assertEqual(rows[1]["excess"],50)
        self.assertIsNone(rows[0]["after_n"])

    def test_repeat_setup(self):
        from study.booking_replication_report import setup_summary
        rows=[dict(mode="serial",block=k,requested=n,prepared=n,incidents=[],seconds=1) for k,n in
              (("startup-1",1),("warm-1",115),("warm-2",115),("control",115),("transition",8),("fault",115))]
        rows[2]["incidents"]=[{"index":14,"replacement":"ready"}]
        result=setup_summary(rows,True)
        self.assertEqual((result["prepared"],result["replacements"]),(469,1))
        self.assertEqual(setup_summary(rows[:2],False)["prepared"],116)
        with self.assertRaises(ValueError):
            setup_summary(rows[:2],True)
        rows[2]["incidents"][0]["replacement"]="incomplete"
        with self.assertRaises(ValueError):
            setup_summary(rows,True)
