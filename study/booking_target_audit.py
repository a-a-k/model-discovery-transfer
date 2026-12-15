"""Post hoc link of per-booking decisions to the removed slot. No new trials."""
from collections import Counter,defaultdict
import gzip
from hashlib import sha256
import json
from pathlib import Path
from .five_diagnosis_report import export, OUT
from .live import require_actions

BASE=Path("results/booking-factor")


def selected(events,stage,victim):
    slots=[v[7:] for _,k,v in events if k==stage and v.startswith("target_")]
    if victim in slots:
        return "withdrawn"
    if not slots or "unknown" in slots:
        return "unobserved"
    return "survivor"


def main():
    require_actions()
    OUT.mkdir()
    groups=defaultdict(Counter)
    residual=[]
    for line in (BASE/"SHA256SUMS").read_text().splitlines():
        digest,name=line.split("  ")
        if not name.endswith(".gz"):
            continue
        raw=(BASE/name).read_bytes()
        if sha256(raw).hexdigest()!=digest:
            raise ValueError(name)
        doc=json.loads(gzip.decompress(raw))
        if doc["run"]!="49533088048":
            raise ValueError("Wrong series")
        for r in doc["reservations"]:
            if r["block"]!="fault":
                continue
            stages=r["stages"]
            lookup,create=[selected(stages,stage,doc["slot"]) for stage in ("lookup","create")]
            lost=not (r["ack"] and r["match"] is True)
            errors=[e for _,stage,e in stages if stage=="create" and e.startswith("error_")]
            group=groups[doc["phase"],doc["arm"],create]
            group.update(dict(n=1,lost=int(lost),timed_out=int(r["timeout"]),
                              order_without_ack=int(not r["ack"] and r["match"] is True),
                              execution_error=int(bool(errors)),lookup_withdrawn=int(lookup=="withdrawn")))
            if lost and doc["arm"]=="both":
                residual.append(dict(phase=doc["phase"],block=doc["pair"],index=r["index"],start_ms=r["start_ms"],
                                     status=r["status"],elapsed_ms=r["elapsed"],timed_out=r["timeout"],
                                     lookup_target=lookup,create_target=create,
                                     creation_started=any(k=="create" and e=="begin" for _,k,e in stages),
                                     create_exception=" ".join(errors),matching_order=r["match"],orders=r["count"]))
    if sum(g["n"] for g in groups.values())!=48*115:
        raise ValueError("Incomplete withdrawal cohorts")
    export("targets.csv",[dict(phase=p,arm=a,create_target=c,**g) for (p,a,c),g in sorted(groups.items())])
    export("residual.csv",residual)
    print((OUT/"targets.csv").read_text())
    print("RESIDUAL",Counter((r["phase"],r["create_target"],r["status"],r["create_exception"]) for r in residual))
    (OUT/"SHA256SUMS").write_text("".join(f"{sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
                                          for p in sorted(OUT.glob("*.csv"))))


if __name__=="__main__":
    main()
