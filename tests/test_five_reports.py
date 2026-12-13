import unittest
from collections import Counter
from study.five_model import Contact
from study.five_continuous import balanced
from study.five_report import contrasts
from study.five_cost import batch, cached_direct
from study.five_validate import count


class ReportTest(unittest.TestCase):
    def test_balanced_permutation(self):
        ops=["visit","list","detail","vets"]*60
        order=balanced(ops,"case")
        self.assertEqual(Counter(order),Counter(ops))
        self.assertEqual(set(order[:4]),set(ops))

    def test_boundary(self):
        self.assertEqual(count([dict(ms=1,op="visit",outside=True)],"visit",2000)["n"],0)

    def test_same_cost_question(self):
        cases=Counter({tuple(Contact(i,"uv"[i%2],s) for i,s in enumerate("abcabc")):4,():1})
        for period in (2,5,30000):
            a,b=[method(cases,"abc")(period,(2,29)) for method in (batch,cached_direct)]
            for left,right in zip(a,b,strict=True):
                self.assertAlmostEqual(left,right)

    def test_change_by_operation(self):
        def cell(profile,fact,m3):
            return dict(system="otel",op="checkout",alignment="command",window_ms=2000,profile=profile,
                        observed_per_1000=fact,M0=0,M1=1000,M2=m3/2,M3=m3,direct=m3,M3_independent=m3,
                        error_M3=0,error_M2=3,error_M1=5,error_M0=8,error_direct=0)
        normal,changed=cell("regular",1,3),cell("deadline",5,4)
        c,=contrasts([normal,changed])
        self.assertEqual(c["observed_change"],4)
        self.assertEqual(c["M3_change_error"],3)
        self.assertEqual(c["changed_error_M3_minus_M2"],-3)
        normal["observed_per_1000"]=None
        c,=contrasts([normal,changed])
        self.assertIsNone(c["M3_change_error"])
