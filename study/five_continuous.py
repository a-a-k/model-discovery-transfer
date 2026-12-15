"""Keep an open arrival stream across the withdrawal command, on a new runner."""
from collections import Counter, defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from pathlib import Path
import random
import threading
import time

from .combined_campaign import physical_contract, send_block
from .combined_faults import KUBE, capture, invoke, verify_stop
from .five_validate import Validation, checked_replace, main, switch_server
from .icse_rounds import availability
from .live import read_client_events


def balanced(operations,seed):
    # Permute each complete set of operations, preserving the qualified equal mix.
    counts=Counter(operations)
    if len(set(counts.values()))!=1:
        raise ValueError("Expected the original three equal-mix workloads")
    rng=random.Random(seed)
    return [op for _ in range(min(counts.values())) for op in rng.sample(sorted(counts),len(counts))]


class Continuous(Validation):
    alignment="command"
    guard_count=0
    def __init__(self,system,profile,seed):
        super().__init__(system,profile,seed)
        self.seed=seed
        self.timing={}

    def record(self,label,rows,origin,command):
        # Save any boundary-crossing starts. They are excluded from the respective time window.
        if label=="control":
            for r in rows:
                if origin+r["ms"]/1000>=self.timing["command"]:
                    r["outside"]=True
        self.windows[label]=dict(rows=rows,first_ms=min(r["ms"] for r in rows),command_to_origin_ms=0)
        print(label,len(rows),"first_ms",self.windows[label]["first_ms"],"failed",
              dict(Counter(r["op"] for r in rows if not r["ok"])),flush=True)

    def before_stream(self):
        """Hook for a separate timed reproduction. Default schedule is unchanged."""

    def launch(self,command):
        # Return as soon as the isolated runner starts the command. The worker
        # waits for the actual exit while the request generator continues.
        if self.timing:
            raise ValueError("Duplicate withdrawal")
        event=threading.Event()
        def execute():
            self.timing["command"]=time.time()
            event.set()
            invoke(command)
            self.timing["returned"]=time.time()
        self.worker=ThreadPoolExecutor(max_workers=1)
        self.future=self.worker.submit(execute)
        if not event.wait(5):
            raise RuntimeError("No command start")

    def finish(self,container=None):
        self.worker.shutdown()
        self.future.result()
        if container:
            stamp=invoke(["docker","inspect","--format","{{.State.FinishedAt}}",container])
            self.timing["exit"]=datetime.fromisoformat(stamp).timestamp()
        print("intervention",self.timing,flush=True)

    def legacy(self,a,config,rc,profile,runtime,path,namespace,fixture,duration,settings):
        from telemetry_availability.publication_stochastic_live import _execute_request
        if f"inter {self.period}ms fall 1" not in (path.parent/"haproxy.cfg").read_text():
            raise ValueError("HAProxy interval mismatch")
        def running():
            return {k:invoke(["docker","compose","-f",str(path),"ps","-q",v])
                    for k,v in profile.replica_services.items()}
        ids=running()
        if set(ids)!={"a","b"} or not all(ids.values()) or len(set(ids.values()))!=2:
            raise ValueError("Missing healthy replicas")
        container=ids[self.slot]
        invoke(["docker","update","--restart=no",container])
        identity=dict(profile=profile.id,placement="split",failure_law="N",repetition=0)
        rate=config.request_rate_per_second
        ops=balanced(a._operation_order(runtime,duration*rate,settings["main_seed"]),self.seed)
        with ThreadPoolExecutor(max_workers=config.request_workers) as pool:
            start=time.monotonic()
            origin=time.time()
            pending=[]
            for i,op in enumerate(ops+ops):
                a._sleep_until(start+i/rate)
                label="control" if i<len(ops) else "fault"
                if i==len(ops):
                    self.launch(["docker","kill",container])
                index=i%len(ops)
                if fixture is not None:
                    f=pool.submit(a.request,config,rc,profile,runtime,identity,label,index,op,index/rate,namespace,fixture)
                else:
                    f=pool.submit(_execute_request,config,profile,runtime,"split","N",0,label,index,i,op,index/rate,namespace)
                pending.append(f)
            rows=[f.result() if fixture is not None else f.result()[0] for f in pending]
        self.finish(container)
        if running()!={**ids,self.slot:""}:
            raise ValueError("Unexpected replica change")
        if fixture is not None:
            persisted=a.db_records(path)
            for r in rows:
                if r["operation"]=="create_visit":
                    a.finalize_write(r,persisted.get(r["marker"],[]),fixture)
        for label,t,subset in (("control",origin,rows[:len(ops)]),("fault",self.timing["command"],rows[len(ops):])):
            observations=[]
            for r in subset:
                ok=bool(r["semantic_success"]) and not r["timed_out"]
                observations.append(dict(op=r["operation"],ms=1000*(datetime.fromisoformat(r["started_at"]).timestamp()-t),
                                         ok=ok,late=bool(r["timed_out"]),audit=ok))
            self.record(label,observations,t,t)

    def modern(self,load,batch):
        bank=self.system=="fineract"
        if not bank and self.period==2000:
            for client in ("ts-seat-service","ts-security-service","ts-preserve-service"):
                spec=json.loads(invoke([*KUBE,"get","deployment",client,"-o","json"]))
                env=spec["spec"]["template"]["spec"]["containers"][0]["env"]
                if not any(e["name"]=="JAVA_TOOL_OPTIONS" and "-Dribbon.ServerListRefreshInterval=2000" in
                           e["value"] for e in env):
                    raise ValueError("Missing requested property "+client)
        # The marker precedes the first fault-window request. Only the booking
        # replication inserts a separate cohort to protect control deadlines.
        boundary=batch["offered"]+self.guard_count
        checked_replace(Path("study/load.js"),"  const start = Date.now();",
                        """  if (i === BOUNDARY) {
    if (http.post("http://127.0.0.1:18839/start",null).status !== 204) throw new Error('no command');
  }
  const start = Date.now();""".replace("BOUNDARY",str(boundary)))
        prepared={label:physical_contract(load,label,batch,i) for i,label in enumerate(("control","fault"),3)}
        buckets=defaultdict(deque)
        for r in prepared["fault"]:
            buckets[r["op"]].append(r)
        prepared["fault"]=[buckets[r["op"]].popleft() for r in prepared["control"]]
        guard=[]
        if self.guard_count:
            if bank or self.guard_count%5:
                raise ValueError("Expected full groups of five Train Ticket arrivals")
            guard=physical_contract(load,"transition",dict(batch,offered=self.guard_count,writes=self.guard_count//5),5)
            prepared["transition"]=guard
        inv=capture(self.system,3)
        index="abc".index(self.slot)+1
        victim=f"api{index}" if bank else f"ts-order-service#{index}"
        uid=next(s["uid"] for s in inv["slots"] if s["id"]==victim)
        if bank:
            invoke(["docker","update","--restart=no",uid])
            command=["docker","kill",uid]
        else:
            for s in inv["slots"]:
                if s["service"]=="ts-order-service":
                    cost="-1000" if s["id"]==victim else "1000"
                    invoke([*KUBE,"annotate","pod",s["pod"],"controller.kubernetes.io/pod-deletion-cost="+cost,"--overwrite"])
            command=[*KUBE,"scale","deployment/ts-order-service","--replicas=2"]
        with switch_server(lambda:self.launch(command)) as server:
            worker=threading.Thread(target=server.serve_forever,daemon=True)
            worker.start()
            try:
                self.before_stream()
                rows=prepared["control"]+guard+prepared["fault"]
                duration=batch["seconds"]*len(rows)/batch["offered"] if guard else batch["seconds"]*2
                raw=send_block(load,"stream",dict(batch,seconds=duration,offered=len(rows)),rows)
            finally:
                server.shutdown()
                worker.join()
        self.finish(uid if bank else None)
        self.timing["verified_after_block"]=verify_stop(inv,[victim])["observed_at"]
        availability("stream",raw)
        audit={r["id"]:r["outcome"] for r in load.reconcile("stream")}
        events=read_client_events(Path("evidence/blocks/stream/client.jsonl"))
        first=min(e["started_ms"] for e in events)/1000
        self.stream_groups={r["id"]:label for label,group in prepared.items() for r in group}
        for label in prepared:
            t=first if label=="control" else self.timing["command"]
            ids={r["id"] for r in prepared[label]}
            observations=[dict(op=e["op"],ms=e["started_ms"]-round(1000*t) if label=="control" else e["started_ms"]-1000*t,ok=bool(e["ack"]),
                               late=bool(e["timed_out"]),audit=audit[e["id"]])
                          for e in events if e.get("event")=="finish" and e["id"] in ids]
            self.record(label,observations,t,t)


if __name__=="__main__":
    main(Continuous)
