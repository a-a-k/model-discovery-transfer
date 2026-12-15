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

    def test_after_exclusion_and_stages(self):
        from study.booking_report import exclusion, outcomes, waiting
        row=dict(block="fault",start_ms=3100,ack=False,timeout=True,match=True,early_match=False,count=1,
                 stages=[[15,"lookup","begin"],[30,"lookup","connect"],[1030,"lookup","connect"],
                         [3100,"lookup","error_Timeout"]])
        doc=dict(slot="c",clients={"x":dict(first_exclusion_ms=3000,lists=[[3000,["a","b"]]])},
                 reservations=[row,dict(row,start_ms=2800)],audit_lag_s=151,control={"rows":[]},
                 fault={"rows":[]},factory={})
        self.assertEqual(exclusion(doc),3000)
        early,all_rows,after=list(outcomes(doc))
        self.assertEqual((early["bookings"],all_rows["lost"],after["no_ack_match_150s"]),(0,2,1))
        lookup=list(waiting(doc))[-2]
        self.assertEqual((lookup["connect"],lookup["error"],lookup["over_2s"]),(1,1,1))
        doc["clients"]["x"]["lists"].append([4100,["a","b","c"]])
        self.assertIsNone(exclusion(doc))
        self.assertEqual(len(list(outcomes(doc))),2)

    def test_replication_assignment(self):
        for phase in PHASE:
            for i in range(1,7):
                self.assertEqual({assignment("417",phase,lane,str(i)) for lane in "ab"},{"stock","bounded"})
            lead=29*615/575
            start=scheduled_start(123.5,100,phase,lead)
            self.assertAlmostEqual((start+lead+PHASE[phase]-100)/30,round((start+lead+PHASE[phase]-100)/30))

    def test_protected_control(self):
        from study.booking_investigation import timing_check
        group={0:"control",1:"control",2:"transition",3:"fault"}
        logs={i:dict(started_ms=t,id=i) for i,t in enumerate([1000,1001,2850,3001])}
        result=timing_check(logs,group,3000)
        self.assertEqual(result["control"]["crossings"],1)
        self.assertEqual(result["transition"]["crossings"],0)
        self.assertEqual(result["fault"]["crossings"],0)
