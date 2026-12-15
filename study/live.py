"""A GitHub-only, open-arrival workload and its independent audit."""
import argparse
import concurrent.futures
import datetime as dt
import json
import math
import os
from pathlib import Path
import random
import subprocess
import time

from .fixtures import BASE, Fixtures, key

EVIDENCE = Path("evidence")
RUNTIME = Path(".run")
OPERATIONS = {"fineract": ("read-account","deposit"), "train-ticket": ("search","reserve")}


def save(path, value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,indent=2,allow_nan=False)+"\n",encoding="utf-8")


def require_actions():
    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise SystemExit("Live observations are collected only in GitHub Actions.")


def classify(row, measured, audit):
    if measured is None:
        return None
    if not measured["ack"]:
        return False
    if row["op"] not in ("deposit","reserve"):
        return True
    proof=audit.get(row["id"],{})
    effect=proof.get("effect")
    if effect is None:
        return None
    if row["op"] == "deposit" and proof.get("receipt") != measured.get("receipt"):
        return False
    return effect


class Load:
    def __init__(self, system, seed, role):
        require_actions()
        self.system, self.seed, self.role = system, seed, role
        subprocess.run(["bash","scripts/tools.sh"],check=True)
        label=f"{system}/{seed}/{role}/{os.getenv('GITHUB_RUN_ID')}/{os.getenv('GITHUB_RUN_ATTEMPT')}"
        self.namespace=key(label)
        self.fixtures=Fixtures(system,self.namespace)

    def prepare(self, block, count, *, travel_date=None, until=None, deposit_accounts=None):
        read,write=OPERATIONS[self.system]
        ops=[write if i%5==4 else read for i in range(count)]
        random.Random(f"{self.seed}/{block}").shuffle(ops)
        if travel_date is None and self.system=="train-ticket" and block in ("two","one"):
            offset=(int(block=="one")+(self.seed//2)%2)%2
            travel_date=(dt.date.fromisoformat(self.fixtures.date)+dt.timedelta(days=offset)).isoformat()
        elif travel_date is None and self.system=="train-ticket" and block.startswith("startup-"):
            travel_date=(dt.date.fromisoformat(self.fixtures.date)+dt.timedelta(days=10)).isoformat()
        pool_users=getattr(self.fixtures,"ticket_pool",[])
        customers={i:pool_users[n%len(pool_users)] for n,i in enumerate(i for i,op in enumerate(ops) if op==write)} if pool_users else {}
        accounts = {}
        if deposit_accounts is not None:
            writes = [i for i, op in enumerate(ops) if op == write]
            if self.system != "fineract" or len(writes) != len(deposit_accounts) or len(set(deposit_accounts)) != len(writes):
                raise ValueError("A reused Fineract cohort needs one distinct account per deposit")
            accounts = dict(zip(writes, deposit_accounts))
        def build(pair):
            i,op=pair
            if until is not None and time.monotonic()>=until:
                raise TimeoutError("Fixture preparation exhausted its time budget")
            options = {"deposit_account": accounts[i]} if i in accounts else {}
            return self.fixtures.item(op,f"{self.namespace}/{block}/{i}",travel_date,customers.get(i),**options)
        if self.system=="train-ticket" and os.getenv("BOOKING_FIXTURES")=="serial":
            from .booking_setup import prepare_contacts
            return prepare_contacts(self.fixtures,block,ops,build,travel_date,customers)
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            return list(pool.map(build,enumerate(ops)))

    def run(self, block, seconds, rate, deadline, rows=None, defer=False, *, instrumentation=None):
        count=max(5, round(seconds*rate))
        rows=self.prepare(block,count) if rows is None else rows
        folder=EVIDENCE/"blocks"/block
        folder.mkdir(parents=True,exist_ok=False)
        config=RUNTIME/f"{block}.json"
        save(config,{"rows":rows,"settings":{"base":BASE,"headers":self.fixtures.headers,
            "seconds":seconds,"deadline":deadline,**(instrumentation or {})}})
        public=[{k:v for k,v in r.items() if k not in ("body","path","headers")} for r in rows]
        save(folder/"offered.json",public)
        log=(folder/"client.jsonl").resolve()
        summary=folder/"k6-summary.json"
        start=time.time()
        try:
            job=subprocess.run([str((RUNTIME/"k6").resolve()),"run","--quiet","--log-format","raw",
                "--console-output",str(log),"--summary-export",str(summary),"-e",f"INPUT={config.resolve()}",
                "study/load.js"],capture_output=True,text=True,timeout=seconds+deadline+45)
        finally:
            config.unlink(missing_ok=True)
        if job.returncode and not instrumentation:
            raise RuntimeError(f"k6 failed ({job.returncode}): {job.stderr[-1800:]}")
        events=read_client_events(log)
        entries=[e for e in events if e.get("event")!="start"]
        starts=[e for e in events if e.get("event")=="start"] if instrumentation else entries
        by_id={e["id"]:e for e in entries}
        start_ids={e["id"] for e in starts}
        if (len(by_id)!=len(entries) or len(start_ids)!=len(starts) or set(by_id)-start_ids
                or start_ids-{r["id"] for r in rows}):
            raise ValueError("Unexpected or duplicate logical attempt")
        metrics=json.loads(summary.read_text()).get("metrics",{}) if summary.is_file() or not instrumentation else {}
        dropped=int(metrics.get("dropped_iterations",{}).get("count",0))
        certified_drop=dropped>0 and dropped==len(rows)-len(starts)
        info={"system":self.system,"seed":self.seed,"role":self.role,"block":block,"rate":rate,
            "seconds":seconds,"started_at":start,"ended_at":time.time(),"deadline":deadline,
            "offered":len(rows),"started":len(starts),"generator_dropped":dropped,
            "all_missing_certified_dropped":certified_drop}
        if instrumentation:
            info.update(completed=len(entries),vus=metrics.get("vus",{}),vus_max=metrics.get("vus_max",{}),
                        instrumentation=instrumentation,generator_exit=job.returncode)
            if job.returncode:
                (folder/"generator-error.txt").write_text(job.stderr[-1800:],encoding="utf-8")
        save(folder/"block.json",info)
        if not defer:
            self.reconcile(block)
        return info

    def reconcile(self, block):
        folder=EVIDENCE/"blocks"/block
        rows=json.loads((folder/"offered.json").read_text())
        events=read_client_events(folder/"client.jsonl")
        entries={e["id"]:e for e in events if e.get("event")!="start"}
        starts={e["id"] for e in events if e.get("event")=="start"}
        meta=json.loads((folder/"block.json").read_text())
        def capture(label):
            details = {"started_at": time.time()}
            try:
                return self.fixtures.audit(rows, diagnostics=details)
            except (subprocess.SubprocessError, OSError, ValueError) as exc:
                details["error_type"] = type(exc).__name__
                stderr = getattr(exc, "stderr", None)
                if stderr and "stderr" not in details:
                    details["stderr"] = stderr.decode(errors="replace")[-4000:] if isinstance(stderr, bytes) else stderr[-4000:]
                error = details.get("stderr") or str(exc)[:500]
                (folder/("audit-error-"+label+".txt")).write_text(type(exc).__name__+": "+error, encoding="utf-8")
                return {}
            finally:
                details["completed_at"] = time.time()
                save(folder/("audit-diagnostics-"+label+".json"), details)
        first_at=time.time()
        first=capture("first")
        save(folder/"audit-first.json",first)
        horizon=meta["ended_at"]+20
        time.sleep(max(0,horizon-time.time()))
        final_at=time.time()
        audit=capture("final")
        save(folder/"audit-timing.json",{"block_ended":meta["ended_at"],"first_started":first_at,
            "minimum_final_time":horizon,"final_started":final_at,"final_completed":time.time()})
        save(folder/"audit.json",audit)
        results=[{"id":r["id"],"op":r["op"],
            "outcome":False if r["id"] not in entries and r["id"] not in starts and meta.get("all_missing_certified_dropped") else classify(r,entries.get(r["id"]),audit),
            "ack":entries.get(r["id"],{}).get("ack"),"effect":audit.get(r["id"],{}).get("effect"),
            "elapsed_ms":entries.get(r["id"],{}).get("elapsed_ms")} for r in rows]
        save(folder/"outcomes.json",results)
        return results


def read_client_events(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip().startswith("{")] if path.exists() else []


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("action",choices=["qualify"])
    parser.add_argument("--system",required=True,choices=OPERATIONS)
    args=parser.parse_args()
    test=Load(args.system,0,"qualification")
    test.run("qualification",10,1,10)
    results=json.loads((EVIDENCE/"blocks/qualification/outcomes.json").read_text())
    if not all(r["outcome"] is True for r in results):
        raise SystemExit("Healthy operation qualification failed; see public client and SQL evidence")
