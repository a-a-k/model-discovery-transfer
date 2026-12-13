"""Fresh matched operations, with interventions confined to an isolated Actions job."""
from collections import Counter, defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import random
import sys
import threading
import time

from .combined_campaign import physical_contract, send_block
from .combined_faults import capture, invoke, stop, verify_stop, KUBE
from .five_capture import LEGACY, legacy, modern
from .five_model import DEADLINE, INTERVAL, MODES, OPS, SLOTS
from .icse_rounds import availability
from .live import read_client_events, require_actions, save


def count(rows,op,window):
    chosen=[r for r in rows if r["op"]==op and 0<=r["ms"]<window and not r.get("outside")]
    return dict(n=len(chosen),lost=sum(not r["ok"] for r in chosen),
                late=sum(r["late"] for r in chosen),audit_unknown=sum(r["audit"] is None for r in chosen),
                audit_failed=sum(r["audit"] is False for r in chosen))


def control_quality(system,rows):
    # Flag weak controls against the existing two-second, 99% objective.
    # Preserve all rows and all scores, including unknown SQL outcomes.
    result={}
    for op in OPS[system]:
        group=[r for r in rows if r["op"]==op and not r.get("outside")]
        unknown=sum(r["audit"] is None for r in group)
        passed=sum(r["audit"] is True for r in group)
        result[op]=dict(n=len(group),correct=passed,unknown=unknown,
                        meets_objective=None if not group or unknown else 100*passed>=99*len(group))
    return result


def score(prediction,period,windows):
    result=[]
    for op,forecast in prediction["operations"].items():
        if forecast["status"]!="conditional":
            raise ValueError("missing forecast")
        for expected in forecast["profiles"]:
            if expected["period_ms"]!=period:
                continue
            w=expected["window_ms"]
            control=count(windows["control"]["rows"],op,w)
            fault=count(windows["fault"]["rows"],op,w)
            row=dict(operation=op,window_ms=w,control=control,fault=fault,
                     expected={m:expected[m]*1000 for m in (*MODES,"direct","M3_independent")})
            if control["n"] and fault["n"]:
                row["delta"]=1000*(fault["lost"]/fault["n"]-control["lost"]/control["n"])
                row["absolute_error"]={m:abs(x-row["delta"]) for m,x in row["expected"].items()}
            result.append(row)
    return result


def switch_server(apply):
    # k6 setup runs after VU initialization. Never put its startup in the exposure interval.
    class Switch(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path!="/start" or self.server.used:
                self.send_error(409)
                return
            self.server.used=True
            apply()
            self.send_response(204)
            self.end_headers()
    server=HTTPServer(("127.0.0.1",18839),Switch)
    server.used=False
    return server


def checked_replace(path,old,new):
    text=path.read_text()
    if old not in text:
        raise ValueError(f"Unrecognized configuration in {path}")
    path.write_text(text.replace(old,new))


class Validation:
    def __init__(self,system,profile,seed):
        self.system=system
        self.period={"regular":INTERVAL[system],"deadline":DEADLINE}[profile]
        self.slot=random.Random(seed).choice(SLOTS[system])
        self.windows={}

    def configure(self,cfg):
        checked_replace(cfg,"inter 500ms fall 1",f"inter {self.period}ms fall 1")

    def legacy(self,a,config,rc,profile,runtime,path,namespace,fixture,duration,settings):
        from telemetry_availability.publication_stochastic_live import _execute_request
        if f"inter {self.period}ms fall 1" not in (path.parent/"haproxy.cfg").read_text():
            raise ValueError("HAProxy interval mismatch")
        services=profile.replica_services
        def running():
            return {k:invoke(["docker","compose","-f",str(path),"ps","-q",v]) for k,v in services.items()}
        ids=running()
        if set(ids)!={"a","b"} or not all(ids.values()) or len(set(ids.values()))!=2:
            raise ValueError("Missing healthy replicas")
        identity=dict(profile=profile.id,placement="split",failure_law="N",repetition=0)
        rate=config.request_rate_per_second
        ops=a._operation_order(runtime,duration*rate,settings["main_seed"])
        for seq,label in enumerate(("control","fault")):
            with ThreadPoolExecutor(max_workers=config.request_workers) as pool:
                if running()!=ids:
                    raise ValueError("Unstable replicas")
                command_at=time.time()
                if seq:
                    container=ids[self.slot]
                    invoke(["docker","update","--restart=no",container])
                    command_at=time.time()
                    invoke(["docker","kill",container])
                started=time.monotonic()
                origin=time.time()
                pending=[]
                for i,op in enumerate(ops):
                    offset=i/rate
                    a._sleep_until(started+offset)
                    if fixture is not None:
                        f=pool.submit(a.request,config,rc,profile,runtime,identity,label,i,op,offset,namespace,fixture)
                    else:
                        f=pool.submit(_execute_request,config,profile,runtime,"split","N",0,label,i,
                                      i+seq*len(ops),op,offset,namespace)
                    pending.append(f)
                rows=[f.result() if fixture is not None else f.result()[0] for f in pending]
            if running()!=({**ids,self.slot:""} if seq else ids):
                raise ValueError("Unexpected replica change")
            if seq:
                ended=invoke(["docker","inspect","--format","{{.State.FinishedAt}}",container])
                origin=datetime.fromisoformat(ended).timestamp()
            if fixture is not None:
                persisted=a.db_records(path)
                for r in rows:
                    if r["operation"]=="create_visit":
                        a.finalize_write(r,persisted.get(r["marker"],[]),fixture)
            observations=[]
            for r in rows:
                ok=bool(r["semantic_success"]) and not r["timed_out"]
                observations.append(dict(op=r["operation"],ms=1000*(datetime.fromisoformat(r["started_at"]).timestamp()-origin),
                                         ok=ok,late=bool(r["timed_out"]),audit=ok))
            self.record(label,observations,origin,command_at)

    def prepare(self):
        if self.system=="fineract":
            checked_replace(Path("deploy/fineract/haproxy.cfg"),"inter 1s fall 1",f"inter {self.period}ms fall 1")
        elif self.period==DEADLINE:
            # Request the client refresh setting. The effective address lifetime remains unobserved.
            checked_replace(Path("scripts/train_manifest.py"),'        c["resources"]={"requests":{"cpu":"35m"',
                            '        if name in ("ts-seat-service","ts-security-service","ts-preserve-service"):\n'
                            '            for option in c["env"]:\n'
                            '                if option["name"]=="JAVA_TOOL_OPTIONS":\n'
                            '                    option["value"]+=" -Dribbon.ServerListRefreshInterval=2000"\n'
                            '        c["resources"]={"requests":{"cpu":"35m"')

    def modern(self,load,batch):
        checked_replace(Path("study/load.js"),"export const options = {",
                        """export function setup() {
  if (http.post("http://127.0.0.1:18839/start", null, {timeout:'140s'}).status !== 204) throw new Error('setup failed');
}
export const options = { setupTimeout:'150s',""")

        if self.system=="train-ticket" and self.period==DEADLINE:
            for client in ("ts-seat-service","ts-security-service","ts-preserve-service"):
                spec=json.loads(invoke([*KUBE,"get","deployment",client,"-o","json"]))
                env=spec["spec"]["template"]["spec"]["containers"][0]["env"]
                if not any(e["name"]=="JAVA_TOOL_OPTIONS" and "-Dribbon.ServerListRefreshInterval=2000" in
                           e["value"] for e in env):
                    raise ValueError("Missing requested property "+client)
        prepared={label:physical_contract(load,label,batch,i) for i,label in enumerate(("control","fault"),3)}
        buckets=defaultdict(deque)
        for r in prepared["fault"]:
            buckets[r["op"]].append(r)
        prepared["fault"]=[buckets[r["op"]].popleft() for r in prepared["control"]]
        inv=capture(self.system,3)
        index=SLOTS[self.system].index(self.slot)+1
        chosen=[f"api{index}" if self.system=="fineract" else f"ts-order-service#{index}"]
        for label,rows in prepared.items():
            timing={}
            def apply():
                timing["command"]=time.time()
                if label=="fault":
                    status=stop(inv,chosen)
                    timing["origin"]=status["observed_at"]
                    if self.system=="fineract":
                        ident=next(v["uid"] for v in inv["slots"] if v["id"]==chosen[0])
                        finished=invoke(["docker","inspect","--format","{{.State.FinishedAt}}",ident])
                        timing["origin"]=datetime.fromisoformat(finished).timestamp()
                else:
                    timing["origin"]=time.time()
            with switch_server(apply) as server:
                worker=threading.Thread(target=server.serve_forever,daemon=True)
                worker.start()
                try:
                    raw=send_block(load,label,batch,rows)
                finally:
                    server.shutdown()
                    worker.join()
            availability(label,raw)
            verify_stop(inv,chosen if label=="fault" else [],timeout=5)
            audit={r["id"]:r["outcome"] for r in load.reconcile(label)}
            events=read_client_events(Path("evidence/blocks")/label/"client.jsonl")
            observations=[dict(op=e["op"],ms=e["started_ms"]-1000*timing["origin"],ok=bool(e["ack"]),
                               late=bool(e["timed_out"]),audit=audit[e["id"]])
                          for e in events if e.get("event")=="finish"]
            self.record(label,observations,timing["origin"],timing["command"])

    def record(self,label,rows,origin,command):
        first=min(r["ms"] for r in rows)
        if first < -2 or set(r["op"] for r in rows)!=set(OPS[self.system]):
            raise ValueError("Time reference or operation vocabulary mismatch")
        self.windows[label]=dict(rows=rows,first_ms=first,command_to_origin_ms=1000*(origin-command))
        print(label,len(rows),"first_ms",first,"failed",dict(Counter(r["op"] for r in rows if not r["ok"])),flush=True)


def main(implementation=Validation):
    require_actions()
    system,profile=sys.argv[1:]
    payload=Path("inputs/publication/forecast.json").read_bytes()
    forecast=json.loads(payload)
    if forecast["system"]!=system or set(forecast["operations"])!=set(OPS[system]):
        raise ValueError("Mismatched forecast")
    seed=f"{os.environ.get('DRAW_ID',os.environ['GITHUB_RUN_ID'])}/{system}"
    validation=implementation(system,profile,seed)
    root=Path.cwd()
    start=time.time()
    if system in LEGACY:
        os.chdir(".run/reference")
        try:
            legacy(system,validation)
        finally:
            os.chdir(root)
    else:
        modern(system,validation)
    cells=score(forecast,validation.period,validation.windows)
    if len(cells)!=2*len(OPS[system]):
        raise ValueError("Profile coverage mismatch")
    quality=control_quality(system,validation.windows["control"]["rows"])
    print("control quality",quality,flush=True)
    report=dict(system=system,profile=profile,slot=validation.slot,seed=seed,period_ms=validation.period,
                control_quality=quality,obi_started_in_validation=False,
                alignment=getattr(validation,"alignment","absence"),timing=getattr(validation,"timing",{}),
                revision=os.environ["GITHUB_SHA"],run=os.environ["GITHUB_RUN_ID"],elapsed=time.time()-start,
                forecast_sha256=hashlib.sha256(payload).hexdigest(),windows=validation.windows,cells=cells)
    save(Path("publication/validation.json"),report)
    for cell in cells:
        print(cell["operation"],cell["window_ms"],cell["control"]["n"],cell["fault"]["n"],cell.get("delta"))


if __name__=="__main__":
    main()
