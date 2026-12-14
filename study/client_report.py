"""Cross-check archived client diagnostics. All scoring stays on Actions."""
from collections import Counter
import csv
import gzip
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import subprocess

from .five_diagnosis_report import export, OUT
from .five_validate import count, control_quality
from .live import require_actions

RUN="49223342548"
INPUT=Path("results/five-systems/evidence/49144915446/healthy-train-ticket/healthy.json.gz")
TYPES=("search","reserve")
SETTINGS=("regular","short")


def routes():
    data=json.loads(gzip.decompress(INPUT.read_bytes()))
    combinations=Counter()
    for r in data["rows"]:
        if not r["complete"]:
            continue
        path=tuple(c[1].removeprefix("ts-").removesuffix("-service") for c in r["contacts"])
        combinations[(r["op"],path,len({c[2] for c in r["contacts"]}))]+=1
    return [dict(operation=op,callers=" ".join(names),different_order_instances=n,operations=total)
            for (op,names,n),total in sorted(combinations.items())]


def pull(seat,booking):
    folder=Path("inputs")/(seat+"-"+booking)
    name="clients-"+seat+"-"+booking
    subprocess.run(["gh","run","download",RUN,"-n",name,"-D",str(folder)],check=True)
    payload=(folder/"clients.json").read_bytes()
    doc=json.loads(payload)
    if (doc["run"],doc["seat"],doc["booking"],doc["obi"])!=(RUN,seat,booking,False):
        raise ValueError("Unexpected evidence")
    if doc["control_quality"]!=control_quality("train-ticket",doc["control"]["rows"]):
        raise ValueError("Control flags disagree")
    for label in ("control","fault"):
        data=doc[label]
        if Counter(r["op"] for r in data["rows"])!={"search":460,"reserve":115}:
            raise ValueError("Incomplete evidence")
        for op in TYPES:
            for w in (2000,29000):
                if count(data["rows"],op,w)!=data["results"][op][str(w)]:
                    raise ValueError("Denominator or loss mismatch")
    (OUT/(name+".json.gz")).write_bytes(gzip.compress(payload,mtime=0))
    return doc


def results(doc):
    for op,w in product(TYPES,("2000","29000")):
        c=doc["control"]["results"][op][w]
        f=doc["fault"]["results"][op][w]
        sql=doc["fault"]["timeout_sql"] if op=="reserve" and w=="29000" else {}
        starts=[r["ms"] for r in doc["fault"]["rows"] if r["op"]==op and not r["ok"] and 0<=r["ms"]<int(w)]
        yield dict(op=op,window_ms=w,control_n=c["n"],control_lost=c["lost"],control_late=c["late"],
                   control_valid=doc["control_quality"][op]["meets_objective"],fault_n=f["n"],
                   fault_lost=f["lost"],fault_late=f["late"],fault_audit_unknown=f["audit_unknown"],
                   first_loss_ms=min(starts,default=None),last_loss_ms=max(starts,default=None),
                   delta_per_1000=round(1000*(f["lost"]/f["n"]-c["lost"]/c["n"]),4) if c["n"] and f["n"] else None,
                   timeout_sql_match=sql.get("True",0) if sql else None,
                   timeout_sql_no_match=sql.get("False",0) if sql else None,
                   timeout_sql_unknown=sql.get("None",0) if sql else None)


def contacts(doc):
    for name,evidence in doc["clients"].items():
        after=[t for t,slot,retx in evidence["connections"] if not retx and t>=0]
        stale=[t for t,slot,retx in evidence["connections"] if not retx and t>=0 and slot==doc["slot"]]
        cutoff=evidence["first_exclusion_ms"]
        yield dict(caller=name,registered_before=doc["initial_registered"],
                   nacos_excluded_ms=doc["registry_excluded_ms"],client_ids_stable=doc["client_identities_unchanged"],
                   **{k:v for k,v in evidence.items() if k not in ("lists","connections")},
                   total_new_opens_post=len(after),first_attempt_to_victim_ms=min(stale,default=None),
                   attempts_after_logged_exclusion=sum(t>cutoff for t in stale) if cutoff is not None else None,
                   observer_issues=json.dumps(doc["errors"],sort_keys=True))


def timeline(doc):
    for s in range(29):
        row={"second":s}
        def inside(t):
            return s*1000<=t<(s+1)*1000
        for op in TYPES:
            sample=[r for r in doc["fault"]["rows"] if r["op"]==op and inside(r["ms"])]
            row[op+"_starts"]=len(sample)
            row[op+"_lost"]=sum(not r["ok"] for r in sample)
        for name,v in doc["clients"].items():
            events=[retry for t,slot,retry in v["connections"] if slot==doc["slot"] and inside(t)]
            row[name+"_first"]=events.count(False)
            row[name+"_repeat"]=events.count(True)
        yield row


def main():
    require_actions()
    OUT.mkdir()
    export("healthy-routes.csv",routes())
    tables={"operations":results,"clients":contacts,"seconds":timeline}
    rows={k:[] for k in tables}
    for seat,booking in product(SETTINGS,repeat=2):
        d=pull(seat,booking)
        for name,fn in tables.items():
            rows[name].extend(dict(seat=seat,booking=booking,slot=d["slot"],**r) for r in fn(d))
    for key,data in rows.items():
        export(key+".csv",data)
    (OUT/"SHA256SUMS").write_text("".join(f"{sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
                                              for p in sorted(OUT.iterdir()) if p.is_file()))
    print((OUT/"operations.csv").read_text())
    print((OUT/"clients.csv").read_text())


if __name__=="__main__":
    main()
