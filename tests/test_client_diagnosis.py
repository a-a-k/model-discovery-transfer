import unittest
from study.client_diagnosis import connections, membership, summary


class DiagnosticTest(unittest.TestCase):
    def test_distinguish_missing_exclusion(self):
        line="2026-10-01T00:00:00Z List of Servers for ts-order-service obtained from Discovery client: [10.1.2.3:12031]"
        self.assertEqual(membership(line,{"10.1.2.3":"a"})[1],["a"])
        self.assertIsNone(membership(line.replace("List","Filtered List"),{}))
        self.assertIsNone(summary([(1,[])],"a")["first_exclusion_ms"])
        result=summary([(-10,["a","b","c"]),(5,["a","b","c"]),(20,["a","b"])],"c")
        self.assertEqual(result["last_stale_ms"],5)
        self.assertEqual(result["first_exclusion_ms"],20)

    def test_same_syn_on_two_interfaces(self):
        def line(t,n):
            return f"{t} veth In IP 10.1.2.3.55555 > 10.1.2.4.12031: Flags [S], seq {n}, win 1"
        seq=[line(1.1,1),line(1.10001,1),line(2.11,1),line(2.12,2)]
        self.assertEqual(connections(seq,{"10.1.2.3":"seat"},{"10.1.2.4":"a"}),
                         [(1.1,"seat","a",False),(2.11,"seat","a",True),(2.12,"seat","a",False)])
