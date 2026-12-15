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
