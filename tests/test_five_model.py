"""Small offline fixtures only. No application or external traffic."""
from collections import Counter
from itertools import product
import unittest

from study.five_model import (Contact, MODES, compressed, conditional_batch, direct, direct_sweep,
                              evaluate, independent_area, route, shared_area)


class RouteTest(unittest.TestCase):
    def test_six_calls_are_not_six_independent_draws(self):
        calls=tuple(Contact(i,"seat",slot) for i,slot in enumerate("abcabc"))
        result=conditional_batch(calls,"abc",[(1,{"seat":10})])
        self.assertEqual(result, dict(M0=0,M1=1,M2=1/3,M3=1))
        self.assertEqual(conditional_batch(calls,"abc",[(1,{"seat":2})])["M3"],2/3)

    def test_joint_phase_and_short_circuit(self):
        phases=[(.4,{"u":1,"v":3}),(.6,{"u":4,"v":0})]
        for labels in product("abc",repeat=3):
            calls=tuple(Contact(i,"uvu"[i],slot) for i,slot in enumerate(labels))
            for start in (0,1,4):
                result=conditional_batch(calls,"abc",phases,start)
                for m in MODES:
                    ref=sum(w*direct(calls,k,u,start,m) for w,u in phases for k in "abc")/3
                    self.assertAlmostEqual(result[m],ref)

    def test_joint_law_matters(self):
        calls=(Contact(0,"u","a"),Contact(0,"v","a"))
        shared=[(.5,{"u":1,"v":1}),(.5,{"u":0,"v":0})]
        opposite=[(.5,{"u":1,"v":0}),(.5,{"u":0,"v":1})]
        self.assertEqual(conditional_batch(calls,"ab",shared)["M3"],.25)
        self.assertEqual(conditional_batch(calls,"ab",opposite)["M3"],.5)
        self.assertAlmostEqual(independent_area([0,0],1,1),2/3)
        self.assertAlmostEqual(shared_area(0,1,1),.5)

    def test_closed_form_against_direct_sweep(self):
        paths=Counter({(Contact(0,"u","a"),Contact(4,"u","b"),Contact(7,"v","a")):3,():1})
        p,w=[2,4,8,100],[2,12]
        reference=direct_sweep(paths,"ab",p,w)
        for value,row in zip(reference,compressed(paths,"ab",p,w),strict=True):
            self.assertAlmostEqual(row["M3"],value)
            self.assertLessEqual(row["M3"],row["M3_independent"]+1e-12)

    def test_missing_is_not_a_control(self):
        sample={"system":"otel","rows":[dict(op="checkout",expected=3,complete=False,contacts=[],ok=True)]}
        self.assertEqual(evaluate(sample,"checkout")["status"],"missing")
        with self.assertRaises(ValueError):
            route(sample["rows"][0],"ab")
        with self.assertRaises(ValueError):
            conditional_batch([Contact(1,"u","a")],"ab",[(1,{})])
        self.assertEqual(conditional_batch([],"ab",[(1,{})]),dict.fromkeys(MODES,0))
