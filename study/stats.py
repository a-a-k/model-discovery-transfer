"""Paired external outcomes, partial identification, and prospective direct forecasts."""
import argparse
import json
import math
from pathlib import Path
from statistics import mean, stdev

from .live import OPERATIONS, save


def fraction(rows, op):
    vals=[r["outcome"] for r in rows if r["op"]==op]
    if not vals:
        return {"n":0,"yes":0,"unknown":0,"lo":0.0,"hi":1.0}
    yes=sum(v is True for v in vals)
    unknown=sum(v is None for v in vals)
    return {"n":len(vals),"yes":yes,"unknown":unknown,"lo":yes/len(vals),"hi":(yes+unknown)/len(vals)}


def paired(two,one,ops):
    out={}
    for op in ops:
        a,b=fraction(two,op),fraction(one,op)
        lo,hi=1000*(a["lo"]-b["hi"]),1000*(a["hi"]-b["lo"])
        out[op]={"two":a,"one":b,"lo":lo,"hi":hi,"delta":lo if math.isclose(lo,hi) else None}
    return out


def estimate_direct(records, ops, maximum, final=False):
    """Three prespecified looks. Stability is a stopping heuristic tested on independent holdout."""
    records=sorted(records,key=lambda r:r["seed"])
    seeds=[r["seed"] for r in records]
    if len(seeds)!=len(set(seeds)):
        raise ValueError("Duplicate direct campaign")
    out={}
    for op in ops:
        cells=[r["operations"][op] for r in records]
        if not cells:
            out[op]={"delta":None,"identified":[-1000,1000],"stable":False}
            continue
        vals=[c["delta"] for c in cells]
        lo,hi=mean(c["lo"] for c in cells),mean(c["hi"] for c in cells)
        identified=all(v is not None for v in vals)
        n=len(cells)
        # Simultaneous independent-campaign, bounded-mean interval (2 operations, 3 looks).
        # It can be wide; selecting the cheaper stability rule confers no precision certificate.
        radius=2000*math.sqrt(math.log(2*6/0.05)/(2*n))
        cert=[max(-1000,lo-radius),min(1000,hi+radius)]
        stable=False
        shrinkage=None
        combined=None
        if identified:
            shrinkage=0.5
            if n>=2:
                # Fit against independent direct probes, before any held-out data exist.
                total=sum(vals)
                shrinkage=min((0,.25,.5,.75,1),key=lambda w:sum(
                    abs(w*(total-v)/(n-1)-v) for v in vals))
            combined=shrinkage*mean(vals)
        if identified and n>=4:
            mid=n//2
            stable=abs(mean(vals[:mid])-mean(vals[mid:]))<=20 and max(vals)-min(vals)<=40
        out[op]={"delta":mean(vals) if identified else None,"identified":[lo,hi],
            "first_pair":vals[0],"direct_shrunk":combined,"shrinkage_weight":shrinkage,
            "simultaneous_95":cert,"stable":stable,"precision_certified":(cert[1]-cert[0])<=40}
    stop=final or len(records)>=maximum or (bool(records) and all(
        v.get("precision_certified",False) or v["stable"] for v in out.values()))
    return {"seeds":seeds,"operations":out,"stop":stop,"max_campaigns":maximum,
            "stop_reason":"cap" if final or len(records)>=maximum else ("stability_or_precision" if stop else "continue")}


def metric_bounds(pred,lo,hi):
    if pred is None:
        return None
    return [max(0,lo-pred,pred-hi),max(abs(pred-lo),abs(pred-hi))]


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--system",required=True,choices=OPERATIONS)
    p.add_argument("--load",required=True,choices=["normal","elevated"])
    p.add_argument("--maximum",type=int,required=True)
    p.add_argument("--expected",type=int,required=True)
    p.add_argument("--output",required=True)
    a=p.parse_args()
    pairs=[json.loads(f.read_text()) for f in Path("inputs").rglob("pair.json")]
    pairs=[r for r in pairs if r["system"]==a.system and r["load"]==a.load and r["role"]=="direct"]
    if len(pairs)!=a.expected:
        raise ValueError(f"Expected {a.expected} independent direct calibration pairs, received {len(pairs)}")
    result=estimate_direct(pairs,OPERATIONS[a.system],a.maximum)
    result.update({"system":a.system,"load":a.load})
    save(Path(a.output),result)
    print("stop="+str(result["stop"]).lower())
