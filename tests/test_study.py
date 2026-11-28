"""Synthetic smoke tests. No system deployment, telemetry acquisition or real load."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from study import campaign
from study.live import classify, save
from study.report import report
from study.readiness import Registry
from study.routing import graph_delta
from study.stats import estimate_direct, paired, metric_bounds
from study.telemetry import operation_for, witnesses


class Smoke(unittest.TestCase):
    def test_checked_steady_pair_survives_failed_validation_diagnostics(self):
        settings={"system":"train-ticket","mode":"pilot","rates":{"normal":1},"deadline":2}
        seed=3
        with TemporaryDirectory() as tmp:
            evidence=Path(tmp)

            def measure(arm,*_args):
                folder=evidence/"blocks"/arm
                ops=[{"id":f"{arm}-1","op":"search"},{"id":f"{arm}-2","op":"reserve"}]
                save(folder/"block.json",{"system":"train-ticket","seed":seed,"role":"validation-normal",
                    "block":arm,"offered":len(ops)})
                save(folder/"offered.json",ops)
                save(folder/"outcomes.json",[{**r,"outcome":True} for r in ops])

            with (
                patch.object(campaign,"EVIDENCE",evidence), patch.object(campaign,"Load") as load,
                patch.object(campaign,"precondition"), patch.object(campaign,"subject"),
                patch.object(campaign,"validate_diagnostics",side_effect=RuntimeError("artificial DB failure")),
            ):
                load.return_value.run.side_effect=measure
                with self.assertRaisesRegex(RuntimeError,"artificial DB failure"):
                    campaign.observe(settings,seed,"normal","validation")
                pair=json.loads((evidence/"pair.json").read_text())
                diagnostic=json.loads((evidence/"validation-diagnostics.json").read_text())
                self.assertEqual(pair["operations"]["reserve"]["delta"],0)
                self.assertEqual(diagnostic["status"],"failed")
                save(evidence/"blocks"/"one"/"outcomes.json",[])
                with self.assertRaisesRegex(ValueError,"Steady outcomes do not match offered attempts"):
                    campaign.save_steady_pair(settings,seed,"normal","validation")

    def test_one_forecast_is_scored_against_multiple_new_seeds(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)/"inputs"
            pred=root/"pred-fineract-1"/"predictions.json"
            ops=["deposit","read-account"]
            loads=["normal","elevated"]
            save(pred,{"system":"fineract","seed":1,
                "pbs":{op:{"status":"forecast","values":{load:{"delta":0} for load in loads}} for op in ops},
                "b0":{op:{load:{"delta":0} for load in loads} for op in ops}})
            checksum=hashlib.sha256(pred.read_bytes()).hexdigest()+"  predictions.json"
            (pred.parent/"predictions.sha256").write_text(checksum)
            for load in loads:
                direct=root/("direct-fineract-"+load)/"direct.json"
                save(direct,{"system":"fineract","load":load,"seeds":[101],"stop":True,
                    "operations":{op:{"delta":0,"first_pair":0,"direct_shrunk":0} for op in ops}})
                direct_checksum=hashlib.sha256(direct.read_bytes()).hexdigest()+"  direct.json"
                (direct.parent/"direct.sha256").write_text(direct_checksum)
                for seed in (1,2):
                    pair=root/f"val-fineract-{seed}-{load}"/"pair.json"
                    save(pair,{"system":"fineract","seed":seed,"load":load,"role":"validation",
                               "operations":{op:{"delta":100,"lo":100,"hi":100} for op in ops}})
                    (pair.parent/"predictions.sha256").write_text(checksum)
                    (pair.parent/"direct.sha256").write_text(direct_checksum)
            data=report(root,Path(tmp)/"out",["fineract"],[1,2],"confirm")
            self.assertEqual(data["unique_pbs_forecasts"],4)
            self.assertEqual(data["registered_cases"],8)
            self.assertEqual(data["groups"][0]["absolute_errors"]["pbs"]["mean"],100)
            self.assertTrue(data["cost_accuracy_decisions"]["fineract"][0]["identical_frozen_predictions"])
            self.assertEqual(data["economic_verdict"],"undetermined")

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
