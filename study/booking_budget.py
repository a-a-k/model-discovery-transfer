"""Select one timeout from intact archived windows only."""
import gzip
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
from .booking_early_audit import stage
from .live import require_actions,save

BASE=Path("results/booking-repeat")
STAGES=("verify","lookup","create")


def budget(records):
    peaks={name:0 for name in STAGES}
    elapsed=[]
    for row in records:
        if row["block"]!="control":
            continue
        if not row["ack"] or row["match"] is not True:
            raise ValueError("Unexpected unsuccessful control booking")
        elapsed.append(row["elapsed"])
        for name in STAGES:
            span=stage(row["stages"],name)
            if span[name+"_end"]!="response":
                raise ValueError("Missing response")
            peaks[name]=max(peaks[name],span[name+"_duration"])
    short=max(peaks.values())+1
    if not 0<short<2000:
        raise ValueError("Candidate not shorter")
    return dict(controls=len(elapsed),longest_ms=peaks,short_ms=short,
                max_booking_ms=max(elapsed),remaining_ms=2000-2*short,
                within_budget=sum(e+2*short<=2000 for e in elapsed))


def derive():
    checks={name:h for h,name in (s.split("  ") for s in (BASE/"SHA256SUMS").read_text().splitlines())}
    records=[]
    for pair,phase,lane in product("123456",("early","late"),"ab"):
        path=BASE/f"repeat-{pair}-{phase}-{lane}.json.gz"
        payload=path.read_bytes()
        if sha256(payload).hexdigest()!=checks[path.name]:
            raise ValueError("Archive mismatch")
        d=json.loads(gzip.decompress(payload))
        if (d["run"],d["pair"],d["phase"],d["lane"])!=("49524184922",pair,phase,lane):
            raise ValueError("Unregistered source")
        cohort=[r for r in d["reservations"] if r["block"]=="control"]
        if len(cohort)!=115 or len({r["index"] for r in cohort})!=115:
            raise ValueError("Incomplete cohort")
        records.extend(cohort)
    return budget(records)


if __name__=="__main__":
    require_actions()
    selected=derive()
    print("BUDGET",json.dumps(selected))
    save(Path("publication/budget.json"),selected)
