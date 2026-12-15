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

from .booking_factor import assign,limits
from .client_diagnosis import Probe, OUT
from .combined_faults import KUBE,invoke
from .five_capture import modern
from .live import read_client_events,require_actions,save

# First post-command Security refresh observed in prior early and late deployments.
PHASE={"early":5.424,"late":24.189}
PERIOD=30
WINDOW=29
TAG=re.compile(r"BOOK_EVENT (\d+) ([a-zA-Z0-9_-]{16}) (lookup|create|verify) ([A-Za-z0-9_-]+)")


def token(user):
    return base64.urlsafe_b64encode(sha256(user.encode()).digest()).decode()[:16]


def assignment(run,phase,lane,pair=""):
    if phase not in PHASE or lane not in ("a","b"):
        raise ValueError("Unknown deployment")
    if pair and str(pair) not in "1 2 3 4 5 6".split():
        raise ValueError("Invalid pair number")
    first=random.Random(str(run)+"/"+phase+("/"+str(pair) if pair else "")).choice(["a","b"])
    return "stock" if lane==first else "bounded"


def scheduled_start(now,last,phase,lead=WINDOW):
    when=last+PERIOD-PHASE[phase]-lead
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


def timing_check(logs,groups,command_ms):
    by_group=defaultdict(list)
    for e in logs.values():
        by_group[groups[e["id"]]].append(e["started_ms"]-command_ms)
    return {k:dict(n=len(v),first_ms=min(v),last_ms=max(v),crossings=sum(
            t+2000>0 if k=="control" else t>=0 if k=="transition" else t<0 for t in v))
            for k,v in by_group.items()}


class Trial(Probe):
    def __init__(self):
        super().__init__("short","regular")
        self.phase=os.environ["PHASE"]
        self.arm=os.environ["BOOKING_ARM"]
        self.pair=os.getenv("BOOKING_PAIR","")
        if self.pair:
            self.guard_count=40
            self.report["pair"]=self.pair
        self.lead=WINDOW*(1+self.guard_count/575)
        self.factor=os.environ.get("BOOKING_FACTOR")=="yes"
        self.limit_log=defaultdict(set)
        run,lane=os.environ["GITHUB_RUN_ID"],os.environ["LANE"]
        self.refresh=os.getenv("BOOKING_REFRESH")=="yes"
        if self.refresh and (not self.factor or not self.pair):
            raise ValueError("Both client probes and paired allocation required")
        expected="both" if self.refresh else (assign(run,self.phase,self.pair,lane) if self.factor else assignment(run,self.phase,lane,self.pair))
        if self.arm!=expected:
            raise ValueError("Incorrect assignment")
        self.events=defaultdict(list)
        self.factory={}
        self.report.update(phase=self.phase,arm=self.arm,lane=os.environ["LANE"],
                           target_s=PHASE[self.phase],build=json.loads(Path(".run/booking/build.json").read_text()))
        if self.refresh:
            self.report["arm"]=assignment(run,self.phase,lane,self.pair)
            self.report["preserve_order_ms"]=2000 if self.report["arm"]=="bounded" else 30000
            os.environ["PRESERVE_ORDER_MS"]=str(self.report["preserve_order_ms"])

    def follow(self,args,consume):
        if "logs" not in args:
            return super().follow(args,consume)
        svc=next(s for s in args if s.startswith("deployment/")).split("/")[1]
        destinations={token(ip):slot for ip,slot in self.addresses.items()} if self.factor else {}
        def collect(line):
            if "BOOK_EVENT" in line:
                match=TAG.search(line)
                if match:
                    ms,tag,stage,event=match.groups()
                    if event.startswith("target_"):
                        event="target_"+destinations.get(event[7:],"unknown")
                    self.events[tag].append((int(ms),stage,event))
            elif "BOOK_LIMIT " in line:
                self.limit_log[svc].add(int(line.split("BOOK_LIMIT ")[1].split()[0]))
            elif "BOOK_FACTORY" in line:
                self.factory[svc]=line.strip().split()[-1]
            else:
                consume(line)
        super().follow(args,collect)

    def before_stream(self):
        for service in self.report["build"]:
            config=json.loads(invoke([*KUBE,"get","deployment",service,"-o","json"]))
            c=config["spec"]["template"]["spec"]["containers"][0]
            if self.refresh:
                props=[v for e in c["env"] if e["name"]=="JAVA_TOOL_OPTIONS"
                       for v in e["value"].split() if "ServerListRefreshInterval" in v]
                fast=service=="ts-preserve-service" and self.report["arm"]=="bounded"
                if props!=(["-Dts-order-service.ribbon.ServerListRefreshInterval=2000"] if fast else []):
                    raise ValueError("Unexpected refresh properties")
            if c["image"]!=self.report["build"][service]["image"] or not any(
                    e["name"]=="BOOKING_STUDY_ARM" and e["value"]==self.arm for e in c["env"]):
                raise ValueError("Deployment mismatch")
        if self.factor:
            budget=json.loads(Path("publication/budget.json").read_bytes())
            settings=limits(self.arm,budget["short_ms"])
            if settings!={k:v["connect_ms"] for k,v in self.report["build"].items()}:
                raise ValueError("Deployed budget mismatch")
            self.report.update(budget=budget,settings=settings)
        times=self.lists["ts-security-service"]
        limit=time.monotonic()+PERIOD+2
        while not times and time.monotonic()<limit:
            time.sleep(.2)
        if not times:
            raise RuntimeError("Security schedule unavailable")
        now=time.time()
        wait=scheduled_start(now,times[-1][0],self.phase,self.lead)-now
        self.report["phase_wait_s"]=wait
        time.sleep(wait)

    def after_measurement(self,load):
        folder=Path("evidence/blocks/stream")
        offered=json.loads((folder/"offered.json").read_text())
        logs={e["id"]:e for e in read_client_events(folder/"client.jsonl") if e["event"]=="finish"}
        if self.pair:
            times=timing_check(logs,self.stream_groups,1000*self.timing["command"])
            self.report["actual_windows"]=times
            self.control_start_ms=times["control"]["first_ms"]
            print("STARTS",times)
        first=json.loads((folder/"audit.json").read_text())
        block=json.loads((folder/"block.json").read_text())
        # Look for delayed side effects beyond the ordinary SQL audit at +20 s.
        # Bound the observation at five default discovery periods after traffic.
        horizon=block["ended_at"]+5*PERIOD
        time.sleep(max(0,horizon-time.time()))
        final=load.fixtures.audit(offered)
        self.report["audit_lag_s"]=time.time()-block["ended_at"]
        self.report["factory"]=self.factory
        if self.factor:
            self.report["observer_limits"]={k:sorted(v) for k,v in self.limit_log.items()}
            print("LIMITS",self.report["observer_limits"])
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
            data.append(dict(index=e["index"],block=self.stream_groups[e["id"]],
                             start_ms=round(e["started_ms"]-1000*self.timing["command"],3),elapsed=e["elapsed_ms"],
                             status=e["status"],ack=e["ack"],timeout=e["timed_out"],stages=stages,
                             early_match=first.get(r["id"],{}).get("effect"),match=item.get("effect"),count=item.get("count")))
        self.report["reservations"]=data
        self.report["business"]={}
        for label in self.windows:
            records=[r for r in data if r["block"]==label]
            result=analyze(records)
            self.report["business"][label]=result
            print("BUSINESS",label,json.dumps(result))
        if len(data)!=230+self.guard_count//5 or not self.events:
            raise RuntimeError("Incomplete diagnostic")
        save(OUT,self.report)


if __name__=="__main__":
    require_actions()
    modern("train-ticket",Trial())
