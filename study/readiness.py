"""Read the registry used by the routing layer without issuing business requests."""
import argparse
import csv
import io
import os
from pathlib import Path
import subprocess
import time

import requests


class Registry:
    def __init__(self, system):
        self.system=system
        self.session=requests.Session()
        self.session.trust_env=False
        self.url="http://127.0.0.1:18081/stats;csv"
        if system=="train-ticket":
            env={**os.environ,"KUBECONFIG":str(Path(".run/kubeconfig").resolve())}
            ip=subprocess.check_output(["kubectl","-n","transfer","get","service","nacos","-o",
                "jsonpath={.spec.clusterIP}"],text=True,env=env,timeout=10).strip()
            self.url=f"http://{ip}:8848/nacos/v1/ns/instance/list"

    def fineract_slots(self):
        response=self.session.get(self.url,timeout=3)
        response.raise_for_status()
        records=csv.DictReader(io.StringIO(response.text.lstrip("# ")))
        slots={r["svname"]:r["status"] for r in records if r["pxname"]=="applications" and r["svname"] in ("first","second","third")}
        if not {"first","second"} <= slots.keys():
            raise ValueError("HAProxy statistics are missing configured API slots")
        return slots

    def count(self):
        if self.system=="fineract":
            return sum(s.split()[0]=="UP" for s in self.fineract_slots().values())
        response=self.session.get(self.url,params={"serviceName":"ts-order-service","healthyOnly":"true"},timeout=5)
        response.raise_for_status()
        hosts=response.json()["hosts"]
        return len({(h["ip"],h["port"]) for h in hosts if h.get("enabled") and h.get("healthy")})


def wait(system,expected,timeout=120):
    registry=Registry(system)
    deadline=time.monotonic()+timeout
    seen=0
    last=None
    while time.monotonic()<deadline:
        try:
            last=registry.count()
            seen=seen+1 if last==expected else 0
        except (requests.RequestException,ValueError,KeyError) as error:
            seen=0
            last=str(error)[:250]
        if seen>=2:
            return
        time.sleep(1)
    raise RuntimeError(f"Routing layer did not report {expected} ready replicas; last observation {last}")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("system",choices=["fineract","train-ticket"])
    parser.add_argument("count",type=int)
    args=parser.parse_args()
    wait(args.system,args.count)
