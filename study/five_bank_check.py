"""Measure HAProxy's actual withdrawal boundary using a disposable GitHub deployment."""
from collections import Counter
import csv
import io
import json
import os
from pathlib import Path
import re
import sys
import threading
import time

from .combined_faults import compose_state, invoke
from .five_capture import modern
from .five_continuous import Continuous
from .five_validate import checked_replace
from .live import read_client_events, require_actions, save
from .readiness import Registry

NAMES={"a":"first","b":"second","c":"third"}
# No URLs, credentials, account or request IDs in the exported records.
PATTERN=re.compile(r"five-route \{([0-9a-f]{32})\} (\S+) (\d+) (-?\d+) (-?\d+) (\+?-?\d+) (\S+)")


def routes(log):
    output={}
    for line in log.splitlines():
        m=PATTERN.search(line)
        if not m:
            continue
        key,slot,status,connect,reply,total,state=m.groups()
        if key in output:
            raise ValueError("Multiple gateway records for one attempt")
        output[key]=dict(slot=slot if slot in NAMES.values() else "other",status=int(status),
                         connect_ms=int(connect),response_ms=int(reply),total_ms=int(total),state=state)
    return output


def boundary(observations):
    for i,r in enumerate(observations):
        if r["status"].startswith("DOWN"):
            earlier=[s["begin_ms"] for s in observations[:i] if s["status"].startswith("UP")]
            return [max(earlier) if earlier else None,r["end_ms"]]
    return [None,None]


def describe(rows,period,name,exit_ms,down):
    failed=[r for r in rows if not r["ok"]]
    stale=[r for r in failed if r["backend"]==name]
    return dict(n=len(rows),failed=len(failed),timeouts=sum(r["timeout"] for r in failed),
                logged=sum(r["backend"]!="unknown" for r in rows),failed_to_victim=len(stale),
                failed_to_survivors=sum(r["backend"] in NAMES.values() and r["backend"]!=name for r in failed),
                last_failed_start_ms=max((r["ms"] for r in failed),default=None),
                last_victim_start_ms=max((r["ms"] for r in rows if r["backend"]==name),default=None),
                failed_after_period=sum(r["ms"]>=period for r in failed),
                failed_after_exit_plus_period=sum(r["ms"]>=exit_ms+period for r in failed),
                failed_after_down=sum(r["ms"]>=down for r in failed) if down is not None else None,
                failed_states=dict(Counter(r["gateway"].get("state","unmatched") for r in failed)),
                late_committed=sum(r["timeout"] and r["effect"] is True for r in rows))


class Study(Continuous):
    def prepare(self):
        super().prepare()
        cfg=Path("deploy/fineract/haproxy.cfg")
        checked_replace(cfg,"global\n","global\n  log stdout format raw local0\n")
        checked_replace(cfg,"frontend api\n",'''frontend api
  log global
  http-request capture req.hdr(X-Experiment-Request-Id) len 64
  log-format "five-route %hr %s %ST %Tc %Tr %Ta %tsc"
''')

    def sample(self):
        begin=time.time()
        res=self.registry.session.get(self.registry.url,timeout=2)
        res.raise_for_status()
        end=time.time()
        data=csv.DictReader(io.StringIO(res.text.lstrip("# ")))
        records=[r for r in data if r["pxname"]=="applications" and r["svname"]==NAMES[self.slot]]
        row,=records
        self.samples.append(dict(begin=begin,end=end,**{k:row.get(k) for k in
                              ("status","check_status","check_duration","check_code","chkfail","qcur","scur","econ")}))

    def monitor(self):
        while not self.done.wait(.05):
            try:
                self.sample()
            except Exception as e:
                self.issues.append(type(e).__name__)

    def launch(self,command):
        # Poll at 1/20 of the shortest check period, beginning at the command.
        super().launch(command)
        self.observer=threading.Thread(target=self.monitor,daemon=True)
        self.observer.start()

    def modern(self,load,batch):
        self.registry=Registry("fineract")
        self.samples=[]
        self.issues=[]
        self.done=threading.Event()
        gateway=compose_state(3)["gateway"]
        self.sample()
        try:
            super().modern(load,batch)
        finally:
            self.done.set()
            if hasattr(self,"observer"):
                self.observer.join()
        t=self.timing["command"]
        exit_ms=round(1000*(self.timing["exit"]-t),3)
        for row in self.samples:
            for k in ("begin","end"):
                row[k+"_ms"]=round((row.pop(k)-t)*1000,3)
        down=boundary(self.samples)
        folder=Path("evidence/blocks/stream")
        events=read_client_events(folder/"client.jsonl")
        matches=routes(invoke(["docker","logs",gateway]))
        effects={r["id"]:r["effect"] for r in json.loads((folder/"outcomes.json").read_text())}
        output=dict(profile=sys.argv[1],victim=NAMES[self.slot],period_ms=self.period,
                    run=os.environ["GITHUB_RUN_ID"],revision=os.environ["GITHUB_SHA"],
                    exit_ms=exit_ms,down_bounds_ms=down,stats=self.samples,issues=self.issues,summary={},attempts=[])
        for e in events:
            if e["event"]!="finish":
                continue
            route=matches.get(e["id"],{})
            offset=round(e["started_ms"]-t*1000,3)
            output["attempts"].append(dict(op=e["op"],ms=offset,backend=route.get("slot","unknown"),
                elapsed_ms=e["elapsed_ms"],ok=e["ack"],timeout=e["timed_out"],effect=effects[e["id"]],
                gateway=route,block="control" if e["index"]<batch["offered"] else "fault"))
        for op in ("read-account","deposit"):
            for block in ("control","fault"):
                group=[r for r in output["attempts"] if r["op"]==op and r["block"]==block]
                output["summary"][block+"/"+op]=describe(group,self.period,NAMES[self.slot],exit_ms,down[1])
        save(Path("publication/diagnosis.json"),output)
        print("exit_ms",exit_ms,"down_bounds_ms",down,"issues",len(self.issues))
        print("summary",json.dumps(output["summary"]))
        if down[0] is None or not matches:
            raise RuntimeError("No measured transition or gateway records")


if __name__=="__main__":
    require_actions()
    check=Study("fineract",sys.argv[1],"continuous-01/fineract")
    modern("fineract",check)
