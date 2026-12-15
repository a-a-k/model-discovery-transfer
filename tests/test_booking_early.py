import unittest
from study.booking_early_audit import stage,differences


class Audit(unittest.TestCase):
    def test_event_types(self):
        s=stage([[9,"create","begin"],[901,"create","connect"],[2010,"create","error_Timeout"]],"create")
        self.assertEqual(s["create_duration"],2001)
        self.assertEqual(s["create_end"],"error_Timeout")
        self.assertTrue(s["create_connect"])
        with self.assertRaises(ValueError):
            stage([[1,"lookup","begin"]],"lookup")

    def test_positions(self):
        def rows(bits):
            return [dict(index=i,lost=b) for i,b in enumerate(bits)]
        d=differences(rows([0,0,1,1,1]),rows([1,0,1,0,0]))
        self.assertEqual(d,dict(both_lost=1,only_stock_lost=2,only_bounded_lost=1,neither_lost=1,reduction=1))
        with self.assertRaises(ValueError):
            differences(rows([1]),rows([0,0]))
