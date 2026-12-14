"""Matched application checks. This module does not change or fit PBS."""
import base64
from collections import Counter,defaultdict
from hashlib import sha256
import json
import os
from pathlib import Path
import random
import re
import time

from .client_diagnosis import Probe, OUT
from .combined_faults import KUBE,invoke
from .five_capture import modern
from .live import read_client_events,require_actions,save

# First post-command Security refresh observed in prior early and late deployments.
PHASE={"early":5.424,"late":24.189}
PERIOD=30
WINDOW=29
TAG=re.compile(r"BOOK_EVENT (\d+) ([a-zA-Z0-9_-]{16}) (lookup|create|verify) ([A-Za-z0-9_]+)")


def token(user):
    return base64.urlsafe_b64encode(sha256(user.encode()).digest()).decode()[:16]


def assignment(run,phase,lane):
    if phase not in PHASE or lane not in ("a","b"):
        raise ValueError("Unknown deployment")
    first=random.Random(str(run)+"/"+phase).choice(["a","b"])
    return "stock" if lane==first else "bounded"


def scheduled_start(now,last,phase):
    when=last+PERIOD-PHASE[phase]-WINDOW
    while when<now:
        when+=PERIOD
    return when


def analyze(records):
    return dict(n=len(records),confirmed=sum(r["ack"] for r in records),
        useful=sum(r["ack"] and r["match"] is True for r in records),
        late=sum(r["timeout"] for r in records),
        unacknowledged_commit=sum(not r["ack"] and r["match"] is True for r in records),
        bad_ack=sum(r["ack"] and r["match"] is False for r in records),
        audit_unknown=sum(r["match"] is None for r in records),
        duplicates=sum((r["count"] or 0)>1 for r in records),
        linked_lookup=sum(any(e[1]=="lookup" and e[2]=="begin" for e in r["stages"]) for r in records),
        stage_samples=dict(Counter(stage+"/"+event for r in records for _,stage,event in r["stages"]
                       if event in ("connect","lease","read") or event.startswith("error_"))))


class Trial(Probe):
    def __init__(self):
        super().__init__("short","regular")
        self.phase=os.environ["PHASE"]
        self.arm=os.environ["BOOKING_ARM"]
        if self.arm!=assignment(os.environ["GITHUB_RUN_ID"],self.phase,os.environ["LANE"]):
            raise ValueError("Incorrect assignment")
        self.events=defaultdict(list)
        self.factory={}
        self.report.update(phase=self.phase,arm=self.arm,lane=os.environ["LANE"],
                           target_s=PHASE[self.phase],build=json.loads(Path(".run/booking/build.json").read_text()))

    def follow(self,args,consume):
        if "logs" not in args:
            return super().follow(args,consume)
        svc=next(s for s in args if s.startswith("deployment/")).split("/")[1]
        def collect(line):
            if "BOOK_EVENT" in line:
                match=TAG.search(line)
                if match:
                    ms,tag,stage,event=match.groups()
                    self.events[tag].append((int(ms),stage,event))
            elif "BOOK_FACTORY" in line:
                self.factory[svc]=line.strip().split()[-1]
            else:
                consume(line)
        super().follow(args,collect)

    def before_stream(self):
        for service in self.report["build"]:
            config=json.loads(invoke([*KUBE,"get","deployment",service,"-o","json"]))
            c=config["spec"]["template"]["spec"]["containers"][0]
            if c["image"]!=self.report["build"][service]["image"] or not any(
                    e["name"]=="BOOKING_STUDY_ARM" and e["value"]==self.arm for e in c["env"]):
                raise ValueError("Deployment mismatch")
        times=self.lists["ts-security-service"]
        limit=time.monotonic()+PERIOD+2
        while not times and time.monotonic()<limit:
            time.sleep(.2)
        if not times:
            raise RuntimeError("Security schedule unavailable")
        now=time.time()
        wait=scheduled_start(now,times[-1][0],self.phase)-now
        self.report["phase_wait_s"]=wait
        time.sleep(wait)

    def after_measurement(self,load):
        folder=Path("evidence/blocks/stream")
        offered=json.loads((folder/"offered.json").read_text())
        logs={e["id"]:e for e in read_client_events(folder/"client.jsonl") if e["event"]=="finish"}
        first=json.loads((folder/"audit.json").read_text())
        block=json.loads((folder/"block.json").read_text())
        # Look for delayed side effects beyond the ordinary SQL audit at +20 s.
        # Bound the observation at five default discovery periods after traffic.
        horizon=block["ended_at"]+5*PERIOD
        time.sleep(max(0,horizon-time.time()))
        final=load.fixtures.audit(offered)
        self.report["audit_lag_s"]=time.time()-block["ended_at"]
        self.report["factory"]=self.factory
        data=[]
        seen=set()
        for r in offered:
            if r["op"]!="reserve":
                continue
            key=token(r["user"])
            if key in seen:
                raise ValueError("Nonunique reservation identity")
            seen.add(key)
            e=logs[r["id"]]
            item=final.get(r["id"],{})
            stages=sorted([ts-e["started_ms"],stage,ev] for ts,stage,ev in self.events[key])
            data.append(dict(index=e["index"],block="control" if e["index"]<575 else "fault",
                             start_ms=round(e["started_ms"]-1000*self.timing["command"],3),elapsed=e["elapsed_ms"],
                             status=e["status"],ack=e["ack"],timeout=e["timed_out"],stages=stages,
                             early_match=first.get(r["id"],{}).get("effect"),match=item.get("effect"),count=item.get("count")))
        self.report["reservations"]=data
        self.report["business"]={}
        for label in ("control","fault"):
            records=[r for r in data if r["block"]==label]
            result=analyze(records)
            self.report["business"][label]=result
            print("BUSINESS",label,json.dumps(result))
        if len(data)!=230 or not self.events:
            raise RuntimeError("Incomplete diagnostic")
        save(OUT,self.report)


if __name__=="__main__":
    require_actions()
    modern("train-ticket",Trial())
