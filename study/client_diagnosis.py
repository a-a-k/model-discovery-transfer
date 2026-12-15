"""Narrow diagnostic of Order callers in disposable Train Ticket deployments."""
from collections import Counter
from datetime import datetime
import json
import os
from pathlib import Path
import re
from statistics import median
import subprocess
import threading
import time

from .combined_faults import capture, invoke, KUBE
from .five_capture import modern
from .five_continuous import Continuous
from .five_rail_check import CLIENTS, LOG_OPTION
from .five_validate import checked_replace, control_quality, count
from .live import read_client_events, require_actions, save
from .readiness import Registry

ORDER="ts-order-service"
OUT=Path("publication/clients.json")
SYN=re.compile(r"^(\d+\.\d+).*?\b(\d+\.\d+\.\d+\.\d+)\.(\d+) > (\d+\.\d+\.\d+\.\d+)\.12031: Flags \[S[^]]*\], seq (\d+)")


def membership(line,addresses):
    if "List of Servers for " not in line or "Filtered List" in line or ORDER not in line:
        return None
    try:
        stamp=datetime.fromisoformat(line.split()[0]).timestamp()
    except (ValueError,IndexError):
        return None
    ips=set(re.findall(r"\b\d+\.\d+\.\d+\.\d+\b",line))
    return stamp,sorted(value for ip,value in addresses.items() if ip in ips)


def connections(lines,clients,addresses):
    seen={}
    events=[]
    for line in lines:
        match=SYN.search(line)
        if not match:
            continue
        stamp,ip,port,dst,seq=match.groups()
        if ip not in clients or dst not in addresses:
            continue
        key=(ip,port,dst,seq)
        t=float(stamp)
        previous=seen.get(key)
        # The same SYN may cross several virtual interfaces. Its sequence
        # number is unchanged. No source IP, port or sequence leaves the job.
        if previous is not None and t-previous<0.01:
            continue
        events.append((t,clients[ip],addresses[dst],previous is not None))
        seen[key]=t
    return events


def pod_map():
    rows=json.loads(invoke([*KUBE,"get","pods","-o","json"]))["items"]
    names={x["metadata"]["uid"]:(x["metadata"]["labels"].get("app"),x["status"].get("podIP"))
           for x in rows if x["metadata"].get("labels",{}).get("app") in (*CLIENTS,ORDER)}
    return names


def summary(times,slot):
    gaps=[b[0]-a[0] for a,b in zip(times,times[1:])]
    return dict(events=len(times),median_gap_ms=round(median(gaps),2) if gaps else None,
                last_present_ms=max((t for t,slots in times if t<=0 and slot in slots),default=None),
                last_stale_ms=max((t for t,slots in times if t>=0 and slot in slots),default=None),
                first_exclusion_ms=min((t for t,slots in times if t>=0 and len(slots)==2 and slot not in slots),default=None))


class Probe(Continuous):
    control_start_ms=-29000

    def __init__(self,seat,booking):
        super().__init__("train-ticket","regular","continuous-01/train-ticket")
        self.fast=[c for c in CLIENTS if (seat if c=="ts-seat-service" else booking)=="short"]
        self.report=dict(seat=seat,booking=booking,run=os.environ["GITHUB_RUN_ID"],revision=os.environ["GITHUB_SHA"],
                         slot=self.slot,clients={},obi=False)
        self.stop=threading.Event()
        self.lists={c:[] for c in CLIENTS}
        self.observers=[]
        self.packets=[]
        self.registry_events=[]
        self.errors=Counter()

    def prepare(self):
        marker='        c["resources"]={"requests":{"cpu":"35m"'
        checked_replace(Path("scripts/train_manifest.py"),marker,
            '        if name in '+repr(CLIENTS)+':\n'
            '            for e in c["env"]:\n'
            '                if e["name"]=="JAVA_TOOL_OPTIONS":\n'
            '                    e["value"]+=" '+LOG_OPTION+'"\n'
            '                    if name in '+repr(self.fast)+':\n'
            '                        e["value"]+=" -Dribbon.ServerListRefreshInterval=2000"\n'+marker)
        save(OUT,self.report)

    def follow(self,args,consume):
        env={**os.environ,"KUBECONFIG":str(Path(".run/kubeconfig").resolve())}
        p=subprocess.Popen(args,text=True,stdout=subprocess.PIPE,env=env,errors="replace")
        def read():
            try:
                for line in p.stdout:
                    consume(line)
            except Exception as exc:
                self.errors[type(exc).__name__]+=1
        worker=threading.Thread(target=read,daemon=True)
        worker.start()
        self.observers.append((p,worker))

    def after_measurement(self,load):
        """Optional follow-up audit while client logs are still being collected."""

    def poll(self):
        while not self.stop.is_set():
            try:
                stamp=time.time()
                r=self.reg.session.get(self.reg.url,params={"serviceName":ORDER,"healthyOnly":"true"},timeout=2)
                r.raise_for_status()
                slots=sorted(self.addresses[h["ip"]] for h in r.json()["hosts"]
                             if h["enabled"] and h["healthy"] and h["ip"] in self.addresses)
                self.registry_events.append((stamp,time.time(),slots))
            except Exception as exc:
                self.errors[type(exc).__name__]+=1
            self.stop.wait(.2)

    def launch(self,command):
        super().launch(command)
        self.poller=threading.Thread(target=self.poll,daemon=True)
        self.poller.start()

    def modern(self,load,batch):
        state=capture(self.system,3)
        pods=pod_map()
        self.initial=pods
        self.addresses={pods[s["uid"]][1]:"abc"[int(s["id"].split("#")[1])-1]
                        for s in state["slots"] if s["service"]==ORDER}
        sources={ip:name for name,ip in pods.values() if name in CLIENTS}
        if len(self.addresses)!=3 or set(sources.values())!=set(CLIENTS):
            raise ValueError("Missing diagnostic addresses")
        self.reg=Registry(self.system)
        self.report["initial_registered"]=self.reg.count()
        for client in CLIENTS:
            def consume(line,client=client):
                item=membership(line,self.addresses)
                if item:
                    self.lists[client].append(item)
            self.follow([*KUBE,"logs","-f","deployment/"+client,"--since=120s","--timestamps=true"],consume)
        # Only initial connection headers between the three client pods and Order.
        src=" or ".join("src host "+ip for ip in sources)
        dst=" or ".join("dst host "+ip for ip in self.addresses)
        expr=f"tcp dst port 12031 and tcp[13] & 18 = 2 and ({src}) and ({dst})"
        self.follow(["sudo","tcpdump","-p","-l","-nn","-tt","-S","-s","96","-i","any",expr],self.packets.append)
        try:
            super().modern(load,batch)
            self.after_measurement(load)
        finally:
            self.stop.set()
            if hasattr(self,"poller"):
                self.poller.join(4)
            for p,worker in self.observers:
                if p.poll() is None:
                    try:
                        p.terminate()
                    except PermissionError:
                        self.errors["observer_cleanup_deferred"]+=1
                else:
                    self.errors["observer_stopped_early"]+=1
                worker.join(3)
        origin=self.timing["command"]
        def ms(t):
            return round(1000*(t-origin),3)
        after=pod_map()
        removed=[self.addresses[ip] for uid,(name,ip) in pods.items() if uid not in after and name==ORDER]
        if removed!=[self.slot]:
            raise ValueError("Removed order instance differs from the observed selection")
        registry=[(ms(t),ms(end),slots) for t,end,slots in self.registry_events]
        self.report.update(registry=registry,command_returned_ms=ms(self.timing["returned"]),
            registry_excluded_ms=next((end for t,end,s in registry if self.slot not in s and len(s)==2),None),
            errors=dict(self.errors),client_identities_unchanged=all(after.get(uid)==v for uid,v in pods.items() if v[0] in CLIENTS),
            control_quality=control_quality(self.system,self.windows["control"]["rows"]))
        save(OUT,self.report)
        starts=connections(list(self.packets),sources,self.addresses)
        for client in CLIENTS:
            times=[(ms(t),names) for t,names in self.lists[client]]
            opened=[(ms(t),slot,retry) for t,c,slot,retry in starts if c==client]
            stale=[t for t,s,repeated in opened if t>=0 and s==self.slot and not repeated]
            retries=[t for t,s,repeated in opened if t>=0 and s==self.slot and repeated]
            item=dict(summary(times,self.slot),lists=times,connections=opened,
                    control_opens=sum(self.control_start_ms<=t<self.control_start_ms+29000 and not r for t,s,r in opened),
                    opens_to_victim=len(stale),last_open_ms=max(stale,default=None),
                    retransmits=len(retries),last_retransmit_ms=max(retries,default=None))
            self.report["clients"][client]=item
            print(client,{k:v for k,v in item.items() if k not in ("lists","connections")})
        folder=Path("evidence/blocks/stream")
        audit={r["id"]:r["effect"] for r in json.loads((folder/"outcomes.json").read_text())}
        rows=[e for e in read_client_events(folder/"client.jsonl") if e["event"]=="finish"]
        for label,window in self.windows.items():
            subset=[e for e in rows if self.stream_groups[e["id"]]==label]
            timed=[audit[e["id"]] for e in subset if e["op"]=="reserve" and e["timed_out"]]
            results={op:{str(w):count(window["rows"],op,w) for w in (2000,29000)} for op in ("search","reserve")}
            self.report[label]=dict(results=results,timeout_sql=dict(Counter(str(item) for item in timed)),
                     rows=window["rows"],codes={op:dict(Counter(e["status"] for e in subset if e["op"]==op))
                                                for op in results})
            print(label,json.dumps(results))
        save(OUT,self.report)
        print("nacos",self.report["registry_excluded_ms"],"connections",len(starts),"errors",dict(self.errors))


if __name__=="__main__":
    require_actions()
    modern("train-ticket",Probe(os.environ["SEAT"],os.environ["BOOKING"]))
