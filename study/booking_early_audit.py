"""Post hoc explanation of the registered early-refresh result on frozen inputs."""
from collections import Counter
import csv
import gzip
from hashlib import sha256
from itertools import product
import json
from pathlib import Path

from .live import require_actions
from .five_diagnosis_report import export, OUT

BASE=Path("results/booking-repeat")
ARMS=("stock","bounded")


def stage(events,name):
    steps=[(t,e) for t,k,e in events if k==name]
    start=[t for t,e in steps if e=="begin"]
    finish=[(t,e) for t,e in steps if e=="response" or e.startswith("error_")]
    if len(start)!=1 or len(finish)!=1 or finish[0][0]<start[0]:
        raise ValueError(f"Missing or ambiguous stage {name}")
    return {name+"_ms":start[0],name+"_duration":finish[0][0]-start[0],
            name+"_end":finish[0][1],name+"_connect":any(e=="connect" for t,e in steps),
            name+"_lease":any(e=="lease" for t,e in steps)}


def describe(r,cutoff):
    item=dict(index=r["index"],start_ms=r["start_ms"],after_update=r["start_ms"]>=cutoff,
              lost=not (r["ack"] and r["match"] is True),status=r["status"],timeout=r["timeout"],
              client_ms=r["elapsed"],order_20s=r["early_match"],order_150s=r["match"])
    for k in ("verify","lookup","create"):
        item.update(stage(r["stages"],k))
    return item


def differences(left,right):
    a={r["index"] for r in left if r["lost"]}
    b={r["index"] for r in right if r["lost"]}
    if [r["index"] for r in left]!=[r["index"] for r in right]:
        raise ValueError("Different offered booking positions")
    return dict(both_lost=len(a&b),only_stock_lost=len(a-b),only_bounded_lost=len(b-a),
                neither_lost=len(left)-len(a|b),reduction=len(a)-len(b))


def main():
    require_actions()
    OUT.mkdir()
    for line in (BASE/"SHA256SUMS").read_text().splitlines():
        digest,name=line.split("  ")
        if digest!=sha256((BASE/name).read_bytes()).hexdigest():
            raise ValueError(name)
    with (BASE/"pairs.csv").open() as f:
        expected={r["pair"]:r for r in csv.DictReader(f) if r["phase"]=="early"}
    table=[]
    contrast=[]
    focus=[]
    for pair in sorted(expected):
        rows={}
        for lane in "ab":
            d=json.loads(gzip.decompress((BASE/f"repeat-{pair}-early-{lane}.json.gz").read_bytes()))
            arm=d["arm"]
            if (d["phase"],d["pair"],d["lane"],d["run"])!=("early",pair,lane,"49524184922"):
                raise ValueError("Wrong subject")
            clients=d["clients"]
            cutoff=max(c["first_exclusion_ms"] for c in clients.values())
            security=clients["ts-security-service"]
            group=[describe(r,cutoff) for r in d["reservations"] if r["block"]=="fault"]
            if len({r["index"] for r in group})!=115 or len(group)!=115:
                raise ValueError("Missing or duplicate bookings")
            rows[arm]=sorted(group,key=lambda r:r["index"])
            lost=[r for r in group if r["lost"]]
            if len(lost)!=int(expected[pair][arm+"_fault"]):
                raise ValueError("Disagrees with registered result")
            table.append(dict(pair=pair,arm=arm,lost=len(lost),
                security_update_ms=security["first_exclusion_ms"],all_updated_ms=cutoff,
                security_opens_to_removed=security["opens_to_victim"],
                security_retransmits=security["retransmits"],
                lookup_longest_ms=max(r["lookup_duration"] for r in group),
                lookup_over_2s=sum(r["lookup_duration"]>2000 for r in group),
                verify_pool_wait=sum(r["verify_lease"] for r in group),
                create_after_deadline=sum(r["create_ms"]>2000 for r in group),
                create_errors=sum(r["create_end"].startswith("error_") for r in group),
                lost_with_order=sum(r["order_150s"] is True for r in lost),
                after_n=sum(r["after_update"] for r in group),after_lost=sum(r["after_update"] for r in lost)))
            if pair=="2":
                focus.extend(dict(arm=arm,**r) for r in rows[arm])
        result=differences(*(rows[k] for k in ARMS))
        contrast.append(dict(pair=pair,**result))
        if result["reduction"]!=int(expected[pair]["reduction"]):
            raise ValueError("Not the same excess-loss contrast")
    wins=sum(c["reduction"]>0 for c in contrast)
    signs=Counter(sum(s) for s in product((0,1),repeat=6))
    tail=sum(n for k,n in signs.items() if k>=wins)
    print("Sign test",wins,tail,64,tail/64,min(1,2*tail/64))
    with (BASE/"phases.csv").open() as f:
        registered=next(r for r in csv.DictReader(f) if r["phase"]=="early")
    if float(registered["adjusted_p"])!=min(1,2*tail/64):
        raise ValueError("Sign test mismatch")
    export("by-deployment.csv",table)
    export("positions.csv",contrast)
    export("pair-2.csv",focus)
    print((OUT/"positions.csv").read_text())
    print((OUT/"by-deployment.csv").read_text())
    for r in focus:
        if r["lost"]:
            print("MISS",r["arm"],r["index"],r["start_ms"],r["status"],r["order_150s"],
                  r["lookup_duration"],r["create_ms"],r["create_duration"],r["create_end"])
    (OUT/"SHA256SUMS").write_text("".join(f"{sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
                                            for p in sorted(OUT.glob("*.csv"))))


if __name__=="__main__":
    main()
