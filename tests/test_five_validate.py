"""Offline validation of the score contract. No live workloads."""
import unittest
from study.five_validate import count, score, MODES


class TestWithdrawal(unittest.TestCase):
    def test_boundary_and_missing(self):
        rows=[dict(op="reserve",ms=2000,ok=False,late=True,audit=None),
              dict(op="reserve",ms=0,ok=True,late=False,audit=True)]
        self.assertEqual(count(rows,"reserve",2000),dict(n=1,lost=0,late=0,audit_unknown=0,audit_failed=0))
        report={"operations":{"reserve":dict(status="conditional",profiles=[
            dict(window_ms=w,period_ms=2000,direct=0,M3_independent=0,**dict.fromkeys(MODES,0))
            for w in (2000,29000)])}}
        cells=score(report,2000,dict(control=dict(rows=rows[1:]),fault=dict(rows=rows[:1])))
        self.assertNotIn("delta",cells[0])
        self.assertEqual(cells[1]["delta"],1000)
        self.assertEqual(cells[1]["fault"]["audit_unknown"],1)

    def test_signed_difference(self):
        op="search"
        def window(ok):
            return dict(rows=[dict(op=op,ms=10,ok=ok,late=False,audit=ok)])
        report={"operations":{op:dict(status="conditional",profiles=[
            dict(window_ms=2000,period_ms=2000,direct=0,M3_independent=0,**dict.fromkeys(MODES,0))])}}
        cell,=score(report,2000,dict(control=window(False),fault=window(True)))
        self.assertEqual(cell["delta"],-1000)
        self.assertEqual(cell["absolute_error"]["M3"],1000)
