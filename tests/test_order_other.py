import json
import math
import unittest
import yaml
from pathlib import Path
from study.order_other_plan import PLAN,OTHER,predict
from study.order_other import reconcile

class Tests(unittest.TestCase):
    def test_plan(self):
        p=json.loads(PLAN.read_bytes())
        rows=p['cells']
        self.assertEqual(len(rows),20)
        ids=yaml.safe_load(Path('.github/workflows/order-other.yml').read_text())['jobs']['measure']['strategy']['matrix']['id']
        self.assertEqual(ids,[row['id'] for row in rows])
        for row in rows:
            self.assertEqual(predict(p['model'],row['stopped']),row['prediction'])
            self.assertEqual(row['prediction'],[1,1,int(not row['stopped'])])
        for i in range(6):
            self.assertEqual(sorted(r['stopped'] for r in rows[2*i:2*i+2]),[[],[OTHER+'#1']])
        self.assertEqual(len({tuple(r['stopped']) for r in rows[12:] if len(r['stopped'])==6}),8)
        self.assertEqual(p['numerator'],math.comb(36,5)-math.comb(33,2)-p['excluded_disagreements'])
        self.assertEqual(p['denominator'],math.comb(51,6)-p['excluded'])

    def test_sql(self):
        w=[dict(op='reserve',id=i) for i in range(3)]
        e={i:dict(ack=i==0) for i in range(3)}
        self.assertEqual(reconcile(w,e,{i:dict(effect=True,count=1) for i in range(2)}),
                         dict(confirmed=1,matches=2,unknown=1,duplicate=0))
