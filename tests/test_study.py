"""Synthetic smoke tests. No system deployment, telemetry acquisition or real load."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from study.live import classify, save
from study.report import report
from study.readiness import Registry
from study.routing import graph_delta
from study.stats import estimate_direct, paired, metric_bounds
from study.telemetry import operation_for, witnesses


class Smoke(unittest.TestCase):
    def test_readiness_uses_configured_haproxy_backend_slots(self):
        registry=Registry("fineract")
        registry.session=Mock()
        registry.session.get.return_value.text="# pxname,svname,status,\napplications,BACKEND,UP,\napplications,first,UP,\napplications,second,DOWN,\nreadiness,FRONTEND,OPEN,\n"
        self.assertEqual(registry.count(),1)

    def test_closed_form_on_forty_services_with_and_without_a_bypass(self):
        chain=[{"from":str(i),"to":str(i+1),"kind":"sync","blocking":True} for i in range(39)]
        self.assertAlmostEqual(graph_delta("0",["39"],chain,"20",.8),160)
        self.assertEqual(graph_delta("0",["39"],chain,"20",1),0)
        chain.append({"from":"19","to":"21","kind":"sync","blocking":True})
        self.assertEqual(graph_delta("0",["39"],chain,"20",.8),0)

    def test_lost_ack_duplicate_and_unknown(self):
        row={"id":"x","op":"deposit"}
        self.assertFalse(classify(row,{"ack":False},{"x":{"effect":True}}))
        self.assertFalse(classify(row,{"ack":True,"receipt":"21"},{"x":{"effect":False,"receipt":"21"}}))
        self.assertFalse(classify(row,{"ack":True,"receipt":"21"},{"x":{"effect":True,"receipt":"22"}}))
        self.assertIsNone(classify(row,{"ack":True},{}))
        self.assertIsNone(classify(row,None,{}))

    def test_paired_sign_bounds_and_denominator(self):
        def rows(vals):
            return [{"op":"reserve","outcome":v} for v in vals]
        truth=paired(rows([True,True]),rows([False,None]),["reserve"])["reserve"]
        self.assertEqual((truth["lo"],truth["hi"],truth["delta"]),(500,1000,None))
        self.assertEqual(metric_bounds(600,truth["lo"],truth["hi"]),[0,400])
        self.assertEqual(paired(rows([True]),rows([False]),["reserve"])["reserve"]["delta"],1000)

    def test_direct_stops_only_at_registered_look(self):
        pairs=[{"seed":i,"operations":{"search":{"delta":0,"lo":0,"hi":0}}} for i in range(4)]
        early=estimate_direct(pairs[:1],["search"],24)
        self.assertFalse(early["stop"])
        stopped=estimate_direct(pairs,["search"],24)
        self.assertTrue(stopped["stop"])
        self.assertFalse(stopped["operations"]["search"]["precision_certified"])
        with self.assertRaises(ValueError):
            estimate_direct(pairs+pairs,["search"],24)

    def test_witness_requires_same_trace_ancestry(self):
        self.assertEqual(operation_for("/fineract-provider/api/v1/savingsaccounts/19/transactions?command=deposit","POST"),"deposit")
        def span(sid,parent,kind,attrs):
            return dict(span_id=sid,parent_span_id=parent,service="fineract",trace_id="a",kind=kind,attributes=attrs)
        root=span("1","","server",{})
        sql=span("2","other","client",{"db.system":"postgresql"})
        group={"op":"deposit","source":"native","spans":[root,sql]}
        self.assertIsNone(witnesses([group],"deposit"))
        sql["parent_span_id"]="1"
        self.assertEqual(witnesses([group],"deposit")["source"],"native")

    def test_missing_experiments_are_visible_and_checksum_enforced(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)/"inputs"
            folder=root/"pred"; folder.mkdir(parents=True)
            p=folder/"predictions.json"
            save(p,{"system":"fineract","seed":1,"pbs":{"deposit":{"status":"unavailable"}}})
            digest=hashlib.sha256(p.read_bytes()).hexdigest()
            (folder/"predictions.sha256").write_text(digest+"  predictions.json")
            result=report(root,Path(tmp)/"out",["fineract"],[1],"pilot")
            self.assertEqual(result["registered_cases"],4)
            self.assertEqual(result["model_availability"],0)
            self.assertFalse(result["identified_validation_complete"])
            save(p,{"system":"changed"})
            with self.assertRaises(ValueError):
                report(root,Path(tmp)/"out",["fineract"],[1],"pilot")
