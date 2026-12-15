"""Isolate HAProxy's health-check connection budget from live traffic."""
import csv
import io
import json
import os
from pathlib import Path
import random
import sys
import threading
import time

from .combined_faults import compose_state, invoke
from .five_bank_check import Study, NAMES
from .five_capture import modern
from .five_continuous import Continuous
from .live import read_client_events, require_actions, save

PROFILES={"regular":1000,"deadline":2000}
SHORT=36000*3//1000
OUT=Path("publication/diagnosis.json")


def assignment(run,profile,pair,lane):
    if profile not in PROFILES or str(pair) not in tuple("123456") or lane not in ("a","b"):
        raise ValueError("Unknown cell")
    short=random.Random(f"bank-probe/{run}/{profile}/{pair}").choice("ab")
    return SHORT if lane==short else PROFILES[profile]


def configure(text,period,limit):
    head,body=text.rsplit("backend applications\n",1)
    if ("timeout connect 2s" not in head or f"inter {period}ms fall 1 rise 1" not in body
            or "timeout check" in text or limit not in (SHORT,period)):
        raise ValueError("Unexpected HAProxy config")
    checks,servers=body.split("  server first ")
    if not servers.startswith("api1:8080\n  server second api2:8080\n"):
        raise ValueError("Unexpected servers")
    # The existing capacity script appends the third checked server at EOF.
    tracked="".join(f"  server {name} api{i}:8080 track probes/{name} resolvers docker init-addr libc,none\n"
                    for i,name in enumerate(NAMES.values(),1))
    headers=servers.split("  server second api2:8080\n")[1].strip()
    return (head+"backend applications\n  balance roundrobin\n  "+headers+"\n"+tracked+
            "backend probes\n"+f"  timeout connect {limit}ms\n  timeout check {period}ms\n"+
            checks+"  server first api1:8080\n  server second api2:8080\n")


def snapshot(raw,victim):
    rows={(r["pxname"],r["svname"]):r for r in csv.DictReader(io.StringIO(raw.lstrip("# ")))
          if r["svname"] in NAMES.values() and r["pxname"] in ("applications","probes")}
    states={}
    for slot in NAMES.values():
        app,probe=rows["applications",slot],rows["probes",slot]
        states[slot]=dict(traffic=app["status"],probe=probe["status"],failures=probe["chkfail"],
                          duration=probe["check_duration"],result=probe["check_status"])
    selected=states[victim]
    return dict(status=selected["traffic"],probe_status=selected["probe"],
                check_status=selected["result"],check_duration=selected["duration"],slots=states)


class ProbeTrial(Study):
    def prepare(self):
        super().prepare()
        self.pair=os.environ["PAIR"]
        self.lane=os.environ["LANE"]
        self.limit=assignment(os.environ["GITHUB_RUN_ID"],sys.argv[1],self.pair,self.lane)
        cfg=Path("deploy/fineract/haproxy.cfg")
        self.cfg=configure(cfg.read_text(),self.period,self.limit)
        cfg.write_text(self.cfg)

    def sample(self):
        start=time.time()
        r=self.registry.session.get(self.registry.url,timeout=2)
        r.raise_for_status()
        self.samples.append(dict(begin=start,end=time.time(),**snapshot(r.text,NAMES[self.slot])))

    def before_stream(self):
        self.samples.clear()
        self.sample()
        self.observer=threading.Thread(target=self.monitor,daemon=True)
        self.observer.start()

    def launch(self,command):
        Continuous.launch(self,command)

    def modern(self,load,batch):
        gateway=compose_state(3)["gateway"]
        cfg=invoke(["docker","exec",gateway,"cat","/usr/local/etc/haproxy/haproxy.cfg"])
        if cfg!=(self.cfg+"  server third api3:8080\n").strip() or NAMES[self.slot]!="first":
            raise ValueError("Unexpected mounted config or victim")
        version=invoke(["docker","exec",gateway,"haproxy","-v"]).splitlines()[0]
        print("PROBE",self.pair,self.lane,self.period,self.limit,version,flush=True)
        super().modern(load,batch)
        data=json.loads(OUT.read_bytes())
        folder=Path("evidence/blocks/stream")
        audit=json.loads((folder/"audit.json").read_bytes())
        timing=json.loads((folder/"audit-timing.json").read_bytes())
        outcomes={r["id"]:r["outcome"] for r in json.loads((folder/"outcomes.json").read_bytes())}
        events=[e for e in read_client_events(folder/"client.jsonl") if e["event"]=="finish"]
        for row,event in zip(data["attempts"],events,strict=True):
            key=event["id"]
            if self.stream_groups[key]!=row["block"] or event["op"]!=row["op"]:
                raise ValueError("Cohort mismatch")
            row.update(outcome=outcomes[key],count=audit.get(key,{}).get("count"))
        data.update(pair=self.pair,lane=self.lane,limit_ms=self.limit,haproxy=version,
                    audit_lag=timing["final_started"]-timing["block_ended"])
        save(OUT,data)


if __name__=="__main__":
    require_actions()
    modern("fineract",ProbeTrial("fineract",sys.argv[1],"continuous-01/fineract"))
