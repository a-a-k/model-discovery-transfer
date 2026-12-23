"""Artificial inputs for exercising the registered gates. No live requests."""
import json
import unittest
from study.order_other_report import PLAN, RUN, REV, analyse


def fixture(name, size):
    item=dict(n=size,http=size,ack=size,codes={'200':size})
    if size==115 and name=='negative':
        item.update(http=0,ack=0,codes={'500':size})
    return item


def block(off=False):
    sql=dict(matches=0 if off else 115,confirmed=0 if off else 115,unknown=0,duplicate=0)
    return dict(start=1,first=2,end=32,search=fixture('search',460),
                reserve=fixture('negative' if off else 'positive',115),
                sql20=dict(sql,lag=21),sql150=dict(sql,lag=152))


class GateChecks(unittest.TestCase):
    def setUp(self):
        self.plan=json.loads(PLAN.read_bytes())
        self.rows={}
        for cell in self.plan['cells']:
            n=len(cell['stopped'])
            mask=dict(absent=n,alive=51-n,unready=0)
            self.rows[cell['id']]=dict(sha=REV,run=RUN,attempt='1',cell=cell,
                plan_hash='smoke',phase='complete',intact=block(),command=0,
                before=dict(mask,time=1),test=dict(block(n>0),after=dict(mask,time=33)))

    def check(self):
        return analyse(self.rows,self.plan,'smoke')

    def test_endpoints(self):
        result=self.check()
        self.assertTrue(result['complete_loss'] and result['improvement'])
        self.assertEqual(result['sign_p'],1/64)
        self.assertLess(result['population_gain_pp'],2.1)
        self.rows['mask-1']['test']['reserve']=fixture('positive',115)
        self.assertFalse(self.check()['improvement'])
        del self.rows['mask-1']
        self.assertIsNone(self.check()['population_gain_pp'])
        self.assertFalse(self.check()['improvement'])

    def test_eligibility(self):
        del self.rows['pair-1-a']
        self.assertFalse(self.check()['complete_loss'])
        self.assertIsNone(self.check()['sign_p'])
        self.rows['mask-2']['intact']['sql20']['confirmed']=113
        self.assertFalse(self.check()['improvement'])

    def test_control(self):
        self.rows['pair-5-b']['test']['search']['ack']=455
        self.assertFalse(self.check()['complete_loss'])

if __name__=='__main__':
    unittest.main()
