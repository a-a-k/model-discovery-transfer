import unittest
from study.booking_investigation import PHASE, TAG, analyze, assignment, scheduled_start, token


class BookingTests(unittest.TestCase):
    def test_match(self):
        self.assertEqual(token("abc"),"ungWv48Bz-pBQUDe")
        line="2026-12-10T00:00:00Z BOOK_EVENT 1234 "+token("abc")+" lookup error_SocketTimeoutException"
        self.assertEqual(TAG.search(line).groups(),("1234",token("abc"),"lookup","error_SocketTimeoutException"))

    def test_schedule(self):
        for phase,target in PHASE.items():
            for now in (100,113.2,129,193):
                t=scheduled_start(now,100,phase)
                self.assertTrue(now<=t<now+30)
                self.assertAlmostEqual((t+29+target-100)/30,round((t+29+target-100)/30))
            self.assertEqual({assignment("999",phase,l) for l in "ab"},{"stock","bounded"})

    def test_counts(self):
        rows=[dict(ack=a,match=m,count=n,timeout=not a,stages=[[30,"lookup","begin"],[50,"lookup","lease"]])
              for a,m,n in [(True,True,1),(True,False,2),(False,True,1),(False,None,None)]]
        r=analyze(rows)
        for k in ("useful","unacknowledged_commit","bad_ack","audit_unknown","duplicates"):
            self.assertEqual(r[k],1)
        self.assertEqual(r["stage_samples"],{"lookup/lease":4})
        self.assertEqual(r["linked_lookup"],4)
